"""Native multi-tool responses execute serially with durable bounded checkpoints."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from stocksage.agent_app.runtime import ResearchRuntime
from stocksage.foundation import AppConfig, ModelConfig, Repository
from stocksage.foundation.jobs import JobService
from stocksage.llm import ModelClient


def call(name, args="{}", identity="one"):
    return dict(id=identity, type="function", function=dict(name=name, arguments=args))


class ModelToolBatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = AppConfig(database=Path(self.temp.name)/"test.sqlite3", max_usage_tokens=200000,
            model=ModelConfig(base_url="http://127.0.0.1:9/v1", model="fictional", tool_calling=True, retries=0))
        self.repo = Repository(self.config)
        self.transport = Mock()
        self.client = ModelClient(self.repo, self.transport)
        self.jobs = JobService(self.repo)
        self.app = ResearchRuntime(self.repo, self.jobs, self.client)
        self.session = self.app.create("688012.SH", "2026-11-18", "2026-11-18", mode="model")

    def response(self, calls):
        self.transport.return_value = dict(choices=[dict(message=dict(role="assistant", content="",
            reasoning_content="fixture reasoning", tool_calls=calls))], usage=dict(total_tokens=100))

    def test_two_tools_are_serial_and_second_survives_restart_without_model_call(self):
        self.response([call("search_securities", '{"query":"688012.SH"}'), call("get_market_context", identity="two")])
        first = self.app.step(self.session["id"])
        self.assertEqual(first["status"], "ready")
        self.assertEqual(first["rounds"], 1)
        self.assertEqual(len(first["pending_tool_calls"]), 1)
        restarted = ResearchRuntime(self.repo, self.jobs, self.client)
        second = restarted.step(self.session["id"])
        self.assertEqual(second["status"], "ready")
        self.assertEqual(second["rounds"], 2)
        self.assertEqual(second["pending_tool_calls"], [])
        self.assertEqual(second["usage"], first["usage"])
        self.transport.assert_called_once()
        self.assertEqual([m["role"] for m in second["messages"]], ["system", "assistant", "tool", "tool"])
        self.assertEqual([m["tool_call_id"] for m in second["messages"] if m["role"] == "tool"], ["one", "two"])

    def test_invalid_later_arguments_do_not_execute_earlier_tool(self):
        self.response([call("get_market_context"), call("search_securities", "bad-json", "two")])
        result = self.app.step(self.session["id"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["rounds"], 0)
        self.assertIn("valid JSON", result["gaps"][-1]["detail"])
        self.assertEqual(result["messages"][-1]["role"], "system")

    def test_duplicate_call_ids_fail_before_dispatch(self):
        self.response([call("get_market_context"), call("get_stock_knowledge")])
        result = self.app.step(self.session["id"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["rounds"], 0)
        self.assertIn("duplicate", result["gaps"][-1]["detail"])

    def test_round_budget_also_bounds_pending_tools(self):
        repo = Repository(replace(self.config, max_rounds=2))
        app = ResearchRuntime(repo, JobService(repo), self.client)
        session = app.get(self.session["id"])
        session["rounds"] = 1
        repo.save_session(session)
        self.response([call("get_market_context"), call("get_stock_knowledge", identity="two")])
        first = app.step(session["id"])
        self.assertEqual(first["rounds"], 2)
        second = app.step(session["id"])
        self.assertEqual(second["status"], "budget_exhausted")
        self.assertEqual(second["rounds"], 2)
        self.assertEqual(len(second["pending_tool_calls"]), 1)
        self.transport.assert_called_once()

    def test_job_wait_defers_remaining_tools_and_keeps_protocol_message_order(self):
        market = Mock()
        market.acquire.return_value = dict(status="success")
        self.jobs.market = market
        self.response([call("submit_data_job", '{"components":["market"]}'), call("get_market_context", identity="two")])
        first = self.app.step(self.session["id"])
        self.assertEqual(first["status"], "waiting")
        waiting = self.app.step(first["id"])
        self.assertEqual(waiting["rounds"], 1)
        self.jobs.run(waiting["job_id"])
        resumed = self.app.step(first["id"])
        self.assertEqual(resumed["status"], "ready")
        self.assertEqual(resumed["pending_tool_calls"], [])
        self.assertEqual([m["role"] for m in resumed["messages"]], ["system", "assistant", "tool", "tool", "user"])
        self.assertNotIn("worker_notice", resumed)
        self.transport.assert_called_once()

    def test_unknown_tool_is_rejected_by_registry_without_losing_other_results(self):
        self.response([call("get_market_context"), call("shell", identity="two")])
        self.app.step(self.session["id"])
        result = self.app.step(self.session["id"])
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["rounds"], 2)
        self.assertEqual(result["gaps"][-1], dict(tool="shell", error="PolicyError"))
        self.assertIn("Unknown tool", result["messages"][-1]["content"])

    def test_crash_before_first_tool_preserves_entire_native_batch(self):
        self.response([call("get_market_context"), call("get_stock_knowledge", identity="two")])
        with patch.object(self.app, "_execute", side_effect=KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):
                self.app.step(self.session["id"])
        checkpoint = self.app.get(self.session["id"])
        self.assertEqual(len(checkpoint["pending_tool_calls"]), 2)
        self.assertEqual(checkpoint["rounds"], 0)
        self.assertEqual(checkpoint["messages"][-1]["role"], "assistant")
        recovered = ResearchRuntime(self.repo, self.jobs, self.client).step(self.session["id"])
        self.assertEqual(recovered["rounds"], 1)
        self.transport.assert_called_once()

    def test_plain_text_is_not_treated_as_tool_call(self):
        self.response([])
        result = self.app.step(self.session["id"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("native tool_calls", result["gaps"][-1]["detail"])
        self.assertEqual(result["rounds"], 0)

    def test_finish_cannot_discard_later_pending_calls(self):
        self.response([call("finish_research"), call("get_market_context", identity="two")])
        result = self.app.step(self.session["id"])
        self.assertEqual(result["status"], "ready")
        self.assertEqual(len(result["pending_tool_calls"]), 1)
        self.assertIn("pending tools", result["messages"][-1]["content"])
        self.assertNotIn("report", result)


if __name__ == "__main__":
    unittest.main()
