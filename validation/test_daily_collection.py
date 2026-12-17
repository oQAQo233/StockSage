"""120-point acquisition uses only daily, with durable evidence and honest gaps."""
from contextlib import closing, redirect_stderr, redirect_stdout
from dataclasses import replace
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from stocksage.agent_app import application
from stocksage.domain import DataScope
from stocksage.foundation import AppConfig
from stocksage.foundation.jobs import JobService
from stocksage.tushare import (MarketKnowledgeBase, StockScope, TushareClient,
    collect_daily_data, collect_market_data, import_securities)
from stocksage.tushare.__main__ import main as market_cli
from stocksage.research import main as research_cli


class DailyOnlyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "shared.sqlite3"
        self.calls, self.failed = [], set()
        self.empty = False
        self.bad = None
        self.close = 11
        self.client = TushareClient("LOCAL-TEST-SECRET", cache_dir=self.root / "raw",
            min_interval=0, retries=0, transport=self.transport)

    def transport(self, payload):
        self.calls.append(payload)
        self.assertEqual(payload["api_name"], "daily", "No higher-permission API may be called")
        params = payload["params"]
        code = params["ts_code"]
        if code in self.failed:
            return dict(code=40203, msg="无权限 LOCAL-TEST-SECRET")
        rows = [dict(ts_code=code, trade_date=d, open=10, high=13, low=9,
                     close=self.close, vol=1.23, amount=2.5, pre_close=10, pct_chg=10)
                for d in ("20260102", "20260105")]
        if self.bad == "ohlc":
            rows[-1]["high"] = 8
        elif self.bad == "code":
            rows[-1]["ts_code"] = "600000.SH"
        elif self.bad == "date":
            rows[-1]["trade_date"] = "20260106"
        elif self.bad == "conflict":
            rows[-1]["trade_date"] = rows[0]["trade_date"]
            rows[-1]["close"] = 12
        rows = [] if self.empty else rows
        rows = rows[params.get("offset", 0):params.get("offset", 0) + params.get("limit", 1000)]
        fields = list(rows[0]) if rows else []
        return dict(code=0, data=dict(fields=fields, items=[[r[k] for k in fields] for r in rows]))

    def collect(self, **overrides):
        args = dict(scope=StockScope(symbols=("000001.SZ",)), start_date="2026-01-02",
                    end_date="2026-01-05", db_path=self.db, client=self.client)
        return collect_daily_data(**{**args, **overrides})

    def manifest(self, name="测试甲"):
        path = self.root / "securities.json"
        path.write_text(json.dumps(dict(source="fictional local catalog", securities=[
            dict(ts_code="000001.SZ", name=name)]), ensure_ascii=False), encoding="utf-8")
        return path

    def invoke_market(self, args):
        out, err = io.StringIO(), io.StringIO()
        with patch("stocksage.tushare.__main__.TushareClient", return_value=self.client), redirect_stdout(out), redirect_stderr(err):
            try:
                code = market_cli(args)
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_only_daily_units_provenance_and_unknown_coverage(self):
        result = self.collect()
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["counts"], {"price": 2})
        self.assertEqual(result["requested_apis"], ["daily"])
        coverage = result["coverage"]["000001.SZ"]
        self.assertIsNone(coverage["expected_sessions"])
        self.assertIsNone(coverage["missing_price_dates"])
        self.assertEqual(coverage["completeness"], "unverified")
        kb = MarketKnowledgeBase(self.db)
        context = kb.stock_context("000001.SZ")
        self.assertEqual(context["securities"], [])  # no invented catalog/name/company
        self.assertEqual(context["prices"][0]["volume_shares"], 123)
        self.assertEqual(context["prices"][0]["turnover_cny"], 2500)
        self.assertEqual(kb.verify_raw()["status"], "passed")
        self.assertEqual(kb.records("price", as_of="2026-01-01T00:00:00+00:00"), [])
        saved = self.db.parent / "tushare_runs" / (result["run_id"] + ".json")
        self.assertEqual(json.loads(saved.read_text(encoding="utf-8")), json.loads(json.dumps(result)))
        self.assertNotIn("LOCAL-TEST-SECRET", saved.read_text(encoding="utf-8"))

    def test_legacy_python_entry_dispatches_daily_only(self):
        result = collect_market_data(scope=StockScope(symbols=("000001.SZ",)),
            start_date="20260102", end_date="20260105", db_path=self.db,
            client=self.client, daily_only=True)
        self.assertEqual(result["config"]["market_mode"], "daily-only")
        self.assertEqual(result["status"], "success")

    def test_cached_replay_has_no_new_observations_or_network(self):
        first = self.collect()
        rows = MarketKnowledgeBase(self.db).records("price")
        count = len(self.calls)
        self.client.resume = True
        second = self.collect(resume=True)
        self.assertEqual(len(self.calls), count)
        self.assertEqual(second["tasks"][0]["records_written"], 0)
        self.assertNotEqual(first["run_id"], second["run_id"])
        self.assertEqual(MarketKnowledgeBase(self.db).records("price"), rows)

    def test_refresh_appends_price_revision_without_deleting_evidence(self):
        self.collect()
        old = MarketKnowledgeBase(self.db).records("price")[0]["_provenance"]["request_id"]
        self.close = 12
        self.collect()
        kb = MarketKnowledgeBase(self.db)
        self.assertEqual(kb.records("price")[0]["close"], 12)
        with closing(kb.connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM kb_records WHERE kind='price'").fetchone()[0], 4)
            self.assertIsNotNone(db.execute("SELECT * FROM kb_requests WHERE request_id=?", (old,)).fetchone())
        self.assertEqual(kb.verify_raw()["status"], "passed")

    def test_partial_failure_retains_success_and_resume_recovers(self):
        self.failed.add("600000.SH")
        scope = StockScope(symbols=("000001.SZ", "600000.SH"))
        first = self.collect(scope=scope)
        self.assertEqual(first["status"], "partial")
        self.assertEqual(first["counts"]["price"], 2)
        self.assertNotIn("LOCAL-TEST-SECRET", json.dumps(first))
        self.failed.clear()
        self.client.resume = True
        second = self.collect(scope=scope, resume=True)
        self.assertEqual(second["status"], "success")
        self.assertEqual([r["records_written"] for r in second["tasks"]], [0, 2])

    def test_permission_failure_is_failed_not_empty(self):
        self.failed.add("000001.SZ")
        result = self.collect()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["tasks"][0]["status"], "failed")
        self.assertIn("40203", result["tasks"][0]["error"])
        self.assertEqual(len(self.calls), 1)

    def test_empty_response_is_partial_and_strict_retains_run(self):
        self.empty = True
        result = self.collect()
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["tasks"][0]["status"], "empty")
        self.assertTrue(result["warnings"])
        with self.assertRaises(RuntimeError):
            self.collect(strict=True)
        self.assertEqual(len(MarketKnowledgeBase(self.db).runs()), 2)

    def test_bad_rows_are_atomic_and_keep_raw_evidence(self):
        for bad in ("ohlc", "code", "date", "conflict"):
            with self.subTest(bad=bad):
                self.bad = bad
                result = self.collect()
                self.assertEqual(result["status"], "failed")
                self.assertEqual(result["counts"], {})
                self.assertEqual(result["coverage"]["000001.SZ"]["price_sessions"], 0)
        self.assertEqual(MarketKnowledgeBase(self.db).verify_raw()["status"], "passed")

    def test_directory_filters_are_rejected_before_database_or_network(self):
        scopes = [StockScope(), StockScope(exchanges=("SZSE",), symbols=("000001.SZ",)),
            StockScope(industries=("银行",), symbols=("000001.SZ",)),
            StockScope(code_start="000001", symbols=("000001.SZ",)),
            StockScope(statuses=("L",), symbols=("000001.SZ",))]
        for scope in scopes:
            with self.subTest(scope=scope), self.assertRaises(ValueError):
                self.collect(scope=scope)
        with self.assertRaises(ValueError):
            self.collect(start_date="2026-01-06")
        self.assertFalse(self.db.exists())
        self.assertFalse(self.calls)

    def test_cli_daily_only_and_invalid_filters(self):
        args = ["collect", "--daily-only", "--symbols", "000001.SZ", "--start", "20260102",
                "--end", "20260105", "--db", str(self.db)]
        code, out, _ = self.invoke_market(args)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["status"], "success")
        for extra in (["--all"], ["--industry", "银行"], ["--statuses", "L"]):
            code, _, err = self.invoke_market(args + extra)
            self.assertEqual(code, 2)
            self.assertNotIn("Traceback", err)
        self.empty = True
        code, out, _ = self.invoke_market(args)
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["status"], "partial")

    def test_import_names_is_offline_evidenced_and_idempotent(self):
        manifest = self.manifest()
        first = import_securities(manifest, db_path=self.db)
        kb = MarketKnowledgeBase(self.db)
        row = kb.records("security")[0]
        self.assertEqual(row["security_name"], "测试甲")
        self.assertIsNone(row["list_status"])
        self.assertEqual(row["verification"], "user_supplied_unverified")
        self.assertEqual(Path(first["raw_ref"]).read_bytes(), manifest.read_bytes())
        self.assertEqual(kb.records("security", as_of="2026-01-01T00:00:00+00:00"), [])
        again = import_securities(manifest, db_path=self.db)
        self.assertEqual(again["records_written"], 0)
        self.assertEqual(again["observed_at"], first["observed_at"])
        self.assertEqual(kb.verify_raw()["status"], "passed")
        self.assertFalse(self.calls)
        self.assertEqual(kb.records("company"), [])

    def test_import_validation_and_integrity(self):
        path = self.manifest()
        original = json.loads(path.read_text(encoding="utf-8"))
        cases = [{**original, "observed_at": "2000-01-01"},
            {**original, "securities": [dict(ts_code="000001", name="甲")]},
            {**original, "securities": [dict(ts_code="000001.SZ", name="甲"), dict(ts_code="000001.SZ", name="乙")]},
            {**original, "securities": [dict(ts_code="000001.SZ", name="甲", list_status="L")]}]
        for case in cases:
            path.write_text(json.dumps(case), encoding="utf-8")
            with self.assertRaises(ValueError):
                import_securities(path, db_path=self.db)
        self.assertFalse(self.db.exists())
        path = self.manifest()
        imported = import_securities(path, db_path=self.db)
        Path(imported["raw_ref"]).write_text("tampered", encoding="utf-8")
        self.assertEqual(MarketKnowledgeBase(self.db).verify_raw()["status"], "failed")
        with self.assertRaisesRegex(ValueError, "校验失败"):
            import_securities(path, db_path=self.db)

    def test_cli_import_needs_no_token_or_network(self):
        code, out, _ = self.invoke_market(["import-securities", str(self.manifest()), "--db", str(self.db)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["securities"], 1)
        self.assertFalse(self.calls)

    def test_research_job_report_and_restart_keep_daily_only_mode(self):
        import_securities(self.manifest(), db_path=self.db)
        config = AppConfig(database=self.db, market_mode="daily-only")
        app = application(config, market_client=self.client)
        app.repo.ingest_document(source="fictional", url="fixture://daily-mode", title="回购样本",
            body="测试甲拟回购100万元。", raw="测试甲拟回购100万元。", disclosed_at="2026-01-02T09:00:00+08:00")
        session = app.create("000001.SZ", "2026-01-02", "2026-01-05")
        waiting = app.run(session["id"])
        self.assertEqual(waiting["status"], "waiting")
        job = app.jobs.status(waiting["job_id"])
        self.assertEqual(job["market_mode"], "daily-only")
        restarted = application(config, market_client=self.client)
        finished = restarted.jobs.run(job["id"])
        self.assertEqual(finished["checkpoint"]["market"]["status"], "success")
        report = restarted.run(session["id"])
        self.assertEqual(report["status"], "success")
        self.assertEqual(report["report"]["coverage"]["price_rows"], 2)
        self.assertTrue(report["report"]["facts"])
        self.assertTrue(report["report"]["coverage"]["missing_calendar_dates"])

    def test_wrong_worker_mode_cannot_reinterpret_existing_job(self):
        config = AppConfig(database=self.db, market_mode="daily-only")
        app = application(config, market_client=self.client)
        scope = DataScope(("000001.SZ",), "2026-01-02", "2026-01-05", app.repo.time())
        job = app.jobs.submit(scope, components=("market",))
        wrong = application(replace(config, market_mode="full"), market_client=self.client)
        failed = wrong.jobs.run(job["id"])
        self.assertEqual(failed["status"], "failed")
        self.assertIn("market_mode_mismatch", str(failed["gaps"]))
        self.assertFalse(self.calls)
        self.assertEqual(app.jobs.run(job["id"])["status"], "success")
        new = wrong.jobs.submit(scope, components=("market",))
        self.assertNotEqual(new["id"], job["id"])

    def test_research_cli_forwards_mode_to_application(self):
        config = AppConfig(database=self.db, market_mode="daily-only")
        app = application(config, market_client=self.client)
        scope = DataScope(("000001.SZ",), "2026-01-02", "2026-01-05", app.repo.time())
        job = app.jobs.submit(scope, components=("market",))
        with patch("stocksage.research.AppConfig.from_env", return_value=config) as make_config, \
             patch("stocksage.research.application", return_value=app), redirect_stdout(io.StringIO()):
            result = research_cli(["--market", "--market-mode", "daily-only", "run-job", job["id"]])
        make_config.assert_called_once_with(market_mode="daily-only")
        self.assertEqual(result["status"], "success")


if __name__ == "__main__":
    unittest.main()
