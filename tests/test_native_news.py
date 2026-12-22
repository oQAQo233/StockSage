"""原项目移入后的正文采集、快照和可选后端失败行为。"""
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from stocksage.data import generate_demo, load_dataset
from stocksage.knowledge import extract_news
from stocksage.news import collect_news
from stocksage.news_knowledge.kg.kggen import KGGenExtractor

requires_news = unittest.skipUnless(find_spec("trafilatura") and find_spec("requests"),
                                    "需要正文依赖 trafilatura 和 requests")


class NativeNewsTests(unittest.TestCase):
    def test_kggen_failure_is_not_reported_as_zero_relations(self):
        extractor = KGGenExtractor.__new__(KGGenExtractor)
        def unavailable(**kwargs):
            raise RuntimeError("local stub unavailable")
        extractor._kg = SimpleNamespace(generate=unavailable)
        item = dict(id="N1", title="Alpha acquired Beta", body="Alpha acquired Beta",
                    source="test", published_at="2026-11-01T10:00:00+08:00")
        with patch("stocksage.knowledge.make_extractor", return_value=extractor):
            with self.assertRaisesRegex(ValueError, "local stub unavailable"):
                extract_news([item], "kggen")

    @requires_news
    def test_native_html_fetch_and_snapshot_replay(self):
        from stocksage.news_knowledge import convert
        title = "贵州茅台公司发布经营研究报告"
        paragraphs = "".join(f"<p>贵州茅台公司公布第{i}项经营研究结果，报告讨论产品销售、渠道建设和行业需求变化，说明研究方法与证据来源。</p>" for i in range(8))
        html = f"<html><head><title>{title}</title></head><body><article><h1>{title}</h1>{paragraphs}</article></body></html>".encode()
        class Page(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as folder:
                target = Path(folder)
                generate_demo(target / "demo")
                stocks, _, news, _ = load_dataset(target / "demo")
                original = {**news[0], "url": f"http://127.0.0.1:{server.server_port}/article"}
                fetched, diagnostics = collect_news(stocks, [original], target/"live", source="urls")
                self.assertEqual(len(fetched), 1)
                self.assertIn("行业需求变化", fetched[0]["body"])
                self.assertFalse(diagnostics["failures"])
                with patch.object(convert, "fetch_html", side_effect=AssertionError("重放不应联网")):
                    replayed, _ = collect_news(stocks, [original], target/"replayed", source="snapshot",
                                               snapshot=target/"live/news_inputs/manifest.json")
                self.assertEqual(fetched, replayed)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    @requires_news
    def test_native_fixtures_are_explicitly_offline(self):
        from stocksage.news_knowledge import convert
        with tempfile.TemporaryDirectory() as folder:
            generate_demo(Path(folder) / "demo")
            stocks, _, _, _ = load_dataset(Path(folder) / "demo")
            with patch.object(convert, "fetch_html", side_effect=AssertionError("离线样例不得请求网络")):
                news, diagnostics = collect_news(stocks, [], Path(folder), source="fixtures", limit=1, days=3650)
            self.assertEqual(len(news), 1)
            self.assertIn("合成", news[0]["license"])
            self.assertFalse(diagnostics["failures"])


if __name__ == "__main__":
    unittest.main()
