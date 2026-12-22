import json
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from stocksage.workbench.chat import answer
from stocksage.analysis.network import build_network
from stocksage.workbench.server import make_handler
from stocksage.workbench.views import normalize


class ChatTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).parents[1] / "configs/example_market.json"
        self.data = normalize(json.loads(path.read_text("utf8")))
        self.ctx = dict(page="events", aid="contract-1", code="EX1", period=5)
        self.payload = dict(question="量比怎么算？", context=self.ctx)

    def test_window_and_citations(self):
        result = answer(self.data, self.payload)
        self.assertIn("未配置模型", result["mode"])
        for value in ("2026-01-12", "2026-01-16", "+4.76%", "1.029 倍", "采购方"):
            self.assertIn(value, result["answer"])
        self.assertEqual(result["sources"][0]["href"], "/research?code=EX1&aid=contract-1")
        self.ctx.update(page="research", date="2026-01-12", mode="price")
        text = answer(self.data, dict(question="后 1 日变化", context=self.ctx))["answer"]
        self.assertIn("+0.95%", text)
        self.assertIn("收盘 10.60", text)

    def test_indirect(self):
        self.ctx["code"] = "EX3"
        result = answer(self.data, dict(question="为什么间接关联？", context=self.ctx))
        self.assertIn("示例乙", result["answer"])
        self.assertIn("不能证明因果", result["answer"])
        self.assertTrue(any("EX3" in r["href"] for r in result["sources"]))

    def test_global_edge_and_filter(self):
        e = next(e for e in build_network(self.data)["edges"] if e["label"] == "采购方")
        ctx = dict(page="global", edges=[[e["a"], e["b"], e["label"]]])
        payload = dict(question="解释这条关系", context=ctx)
        result = answer(self.data, payload)
        self.assertEqual(len(result["sources"]), 1)
        self.assertIn("采购方", result["answer"])
        ctx["start"] = "2026-02-01"
        self.assertFalse(answer(self.data, payload)["sources"])

    def test_comparison_and_topic(self):
        ctx = dict(page="compare", codes=["EX1", "EX2"], focus="news:contract-1",
                   start="2026-01-09", date="2026-01-12")
        result = answer(self.data, dict(question="对比", context=ctx))
        self.assertIn("+0.95%", result["answer"])
        self.assertIn("-0.95%", result["answer"])
        self.assertEqual(len(result["sources"]), 2)
        ctx = dict(page="topics", topic="机器人", code="EX2")
        result = answer(self.data, dict(question="等权", context=ctx))
        self.assertIn("算术平均", result["answer"])
        self.assertTrue(all("contract-1" not in r["href"] for r in result["sources"]))

    def test_model_by_default_and_fallback(self):
        self.payload["history"] = [dict(question=str(i), answer="已答") for i in range(3)]
        model = Mock(return_value="模拟解读 [1]")
        result = answer(self.data, self.payload, model)
        self.assertEqual(result["answer"], "模拟解读 [1]")
        body = json.loads(model.call_args.args[0][1]["content"])
        self.assertEqual(body["history"], self.payload["history"][-2:])
        self.assertEqual(body["question"], self.payload["question"])
        self.assertIn("采购方", body["evidence"][0]["relation"])
        self.assertNotIn("href", body["evidence"][0])
        for bad in (None, Mock(return_value="无效引用 [99]"), Mock(side_effect=TimeoutError)):
            result = answer(self.data, self.payload, bad)
            self.assertIn("本地查询", result["mode"])
            self.assertIn("1.029", result["answer"])

    @patch("stocksage.workbench.chat.configured_model")
    def test_post(self, configured_model):
        model = configured_model.return_value
        model.return_value = "模拟回答 [1]"
        with ThreadingHTTPServer(("127.0.0.1", 0), make_handler(None, self.data)) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host = f"http://127.0.0.1:{server.server_port}"

            def post(origin=host, revision="local"):
                req = Request(host + "/api/chat?dataset=local&revision=" + revision,
                              data=json.dumps(self.payload).encode(),
                              headers={"Origin": origin, "Content-Type": "application/json"})
                with urlopen(req, timeout=5) as response:
                    return json.load(response)

            try:
                self.assertEqual(post()["answer"], "模拟回答 [1]")
                self.payload["ai"] = False
                with self.assertRaises(HTTPError) as err:
                    post()
                self.assertEqual(err.exception.code, 409)
                del self.payload["ai"]
                for kwargs, code in [({"revision": "old"}, 409), ({"origin": "https://example.org"}, 403)]:
                    with self.assertRaises(HTTPError) as err:
                        post(**kwargs)
                    self.assertEqual(err.exception.code, code)
                self.payload["question"] = " "
                with self.assertRaises(HTTPError) as err:
                    post()
                self.assertEqual(err.exception.code, 400)
                model.assert_called_once()
            finally:
                server.shutdown()
                thread.join(timeout=2)
