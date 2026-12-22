"""知识接入的真实快照、时点边界与持久化回归；不访问外网或付费模型。"""
import csv
import hashlib
import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen

from stocksage.data import generate_demo, load_dataset, write_csv
from stocksage.knowledge import extract_news, link_symbols, make_extractor, normalize_news
from stocksage.news import collect_news
from stocksage.pipeline import run_pipeline
from stocksage.workbench.server import make_handler

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "real_sample"


def news_item(identifier="N1", available="2025-01-07T10:05:00+08:00", symbols=None):
    return dict(id=identifier, title="Alpha Corp acquired Beta Ltd.", body="Alpha Corp acquired Beta Ltd.",
                source="synthetic test", url=f"https://example.org/{identifier}", published_at="2025-01-07T10:00:00+08:00",
                available_at=available, fetched_at="2026-11-08T10:00:00+08:00", symbols=symbols or ["DEMO01"],
                event_type="未分类")


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def demo_with_relation(self):
        folder = self.root / "demo"
        generate_demo(folder)
        with (folder / "news.csv").open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            fields, rows = reader.fieldnames, list(reader)
        row = rows[0]
        row["title"] = row["body"] = "Alpha Corp acquired Beta Ltd."
        row.update(published_at="2025-06-06T10:00:00+08:00", available_at="2025-06-06T10:05:00+08:00")
        write_csv(folder / "news.csv", fields, rows)
        return folder, row["id"]

    def snapshot(self, items):
        folder = self.root / "snapshot"
        folder.mkdir()
        path = folder / "documents.json"
        path.write_text(json.dumps(items), encoding="utf-8")
        manifest = folder / "manifest.json"
        manifest.write_text(json.dumps(dict(documents_ref="documents.json",
                                            documents_sha256=hashlib.sha256(path.read_bytes()).hexdigest(), records=[])), encoding="utf-8")
        return manifest

    def test_original_rule_is_reused_and_relationship_has_evidence(self):
        self.assertEqual(type(make_extractor("rule")).__module__, "stocksage.news_knowledge.kg.rule")
        result = extract_news([news_item()])[0]
        self.assertEqual(result["extraction"]["status"], "completed")
        self.assertEqual(len(result["triples"]), 1)
        triple = result["triples"][0]
        self.assertEqual((triple["subject"], triple["predicate"], triple["object"]), ("Alpha Corp", "acquired", "Beta Ltd"))
        self.assertEqual(triple["evidence_id"], "N1")
        self.assertIn("acquired", triple["evidence_text"])

    def test_duplicate_news_does_not_backfill_later_security_links(self):
        first = news_item("first")
        later = news_item("later", "2025-01-07T11:00:00+08:00", ["DEMO02"])
        following_day = news_item("next", "2025-01-08T10:00:00+08:00")
        following_day["published_at"] = "2025-01-08T09:00:00+08:00"
        normalized, duplicates = normalize_news([later, following_day, first])
        self.assertEqual([n["id"] for n in normalized], ["first", "next"])
        self.assertEqual(normalized[0]["symbols"], ["DEMO01"])
        self.assertEqual(duplicates[0]["duplicate_of"], "first")

    def test_alias_ambiguity_and_unlinked_articles_are_not_forced(self):
        stocks = [dict(symbol="600001.SH", company="甲公司", aliases="共同简称"),
                  dict(symbol="600002.SH", company="乙公司", aliases="共同简称")]
        symbols, _, ambiguous = link_symbols(dict(title="共同简称公布报告", body=""), stocks)
        self.assertEqual(symbols, [])
        self.assertTrue(ambiguous)
        symbols, evidence, _ = link_symbols(dict(title="600001公布报告", body=""), stocks)
        self.assertEqual(symbols, ["600001.SH"])
        self.assertEqual(evidence[0]["method"], "exact_code")

    def test_rule_function_fragments_are_rejected_even_when_in_original_text(self):
        item = news_item()
        item["title"] = item["body"] = "通过股份回购可以让投资人看到贵州茅台对未来发展的信心。"
        result = extract_news([item])[0]
        self.assertFalse(result["triples"])
        self.assertGreater(result["extraction"]["rejected"], 0)

    def test_pipeline_persists_relations_and_serves_real_graph(self):
        folder, identifier = self.demo_with_relation()
        output = self.root / "result"
        report = run_pipeline(folder, output)
        graph = report["reports"]["DEMO01"]["graph"]
        # 最新新闻的关系必须同时出现在股票 knowledge、图谱和关系表中。
        all_triples = report["reports"]["DEMO01"]["knowledge"]["triples"]
        self.assertTrue(any(t["evidence_id"] == identifier for t in all_triples))
        self.assertTrue(any(t["evidence_id"] == identifier for t in graph["triples"]))
        self.assertTrue(any(edge.get("triple_id") for edge in graph["edges"]))
        with closing(sqlite3.connect(output / "stocksage.sqlite3")) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM knowledge_triples").fetchone()[0], 1)
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertTrue((output / "knowledge_graph.json").exists())
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(report))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urlopen(f"http://127.0.0.1:{server.server_port}/api/graph?symbol=DEMO01", timeout=5) as response:
                self.assertEqual(json.load(response), graph)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_future_relationship_cannot_enter_stock_graph_features_or_brief(self):
        folder, identifier = self.demo_with_relation()
        path = folder / "news.csv"
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            fields, rows = reader.fieldnames, list(reader)
        rows[0]["available_at"] = "2030-01-01T10:00:00+08:00"
        write_csv(path, fields, rows)
        report = run_pipeline(folder, self.root / "future")
        analysis = report["reports"]["DEMO01"]
        self.assertEqual(report["knowledge"]["triples"], 1)
        self.assertEqual(report["knowledge"]["visible_triples"], 0)
        self.assertFalse(analysis["knowledge"]["triples"])
        self.assertFalse(any(n["kind"] == "entity" for n in analysis["graph"]["nodes"]))
        self.assertNotIn(identifier, analysis["report"]["evidence_ids"])
        self.assertTrue(all(identifier not in row["evidence_ids"] for row in analysis["features"]))

    @unittest.skipUnless(SAMPLE.exists(), "需要本地真实快照 data/real_sample")
    def test_snapshot_observed_and_explicit_historical_modes(self):
        _, _, news, _ = load_dataset(SAMPLE)
        self.check_snapshot_modes(SAMPLE, {**news[0], "body": "贵州茅台公司收购测试公司。"})

    def test_demo_snapshot_modes(self):
        self.check_snapshot_modes(None, {**news_item(), "body": "星河科技收购测试公司。"})

    def check_snapshot_modes(self, dataset, item):
        manifest = self.snapshot([item])
        observed = run_pipeline(dataset, self.root / "observed", news_source="snapshot", news_snapshot=manifest)
        self.assertEqual(observed["knowledge"]["visible_articles"], 0)
        historical = run_pipeline(dataset, self.root / "historical", news_source="snapshot", news_snapshot=manifest,
                                  news_time_mode="historical_assumption")
        self.assertEqual(historical["knowledge"]["visible_articles"], 1)
        self.assertEqual(historical["dataset"]["news_time_mode"], "historical_assumption")
        self.assertTrue(any("当前取得" in text for text in historical["quality"]["warnings"]))

    def test_snapshot_tampering_and_path_escape_are_rejected(self):
        stocks = []
        manifest = self.snapshot([news_item()])
        documents = manifest.parent / "documents.json"
        documents.write_bytes(documents.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "SHA256"):
            collect_news(stocks, [], self.root / "out", source="snapshot", snapshot=manifest)
        data = json.loads(manifest.read_text())
        data["documents_ref"] = "../outside.json"
        manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "越出"):
            collect_news(stocks, [], self.root / "out", source="snapshot", snapshot=manifest)

    def test_real_frozen_corpus_runs_without_optional_dependencies(self):
        with patch("stocksage.news_knowledge.convert", None, create=True):
            report = run_pipeline(None, self.root / "corpus", news_source="corpus", news_limit=126)
        self.assertGreater(report["knowledge"]["articles"], 100)
        self.assertGreater(report["knowledge"]["triples"], 0)
        self.assertGreater(report["knowledge"]["unlinked_articles"], 0)
        self.assertEqual(report["knowledge"]["visible_articles"], 0)
        self.assertTrue(all(not r["news"] for r in report["reports"].values()))

    def test_backend_failure_is_explicit_and_never_treated_as_empty_success(self):
        class Broken:
            def extract(self, article):
                raise RuntimeError("stub service unavailable")
        with patch("stocksage.knowledge.make_extractor", return_value=Broken()):
            with self.assertRaisesRegex(ValueError, "抽取失败"):
                extract_news([news_item()], "llm")

    @unittest.skipUnless(find_spec("requests"), "本地 LLM 协议测试需要 requests")
    def test_optional_llm_http_protocol_with_local_stub(self):
        from stocksage.news_knowledge.kg import llm as module
        class Stub(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.server.captured = request
                relations = [{"subject":"Alpha Corp", "predicate":"acquired", "object":"Beta Ltd"},
                             {"subject":"Invented Corp", "predicate":"acquired", "object":"Beta Ltd"}]
                payload = json.dumps({"choices":[{"message":{"content":json.dumps({"relations":relations})}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length",str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
        server = ThreadingHTTPServer(("127.0.0.1",0), Stub)
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            extractor = module.LLMExtractor(base_url=f"http://127.0.0.1:{server.server_port}/v1",model="local-test")
            with patch("stocksage.knowledge.make_extractor",return_value=extractor):
                result = extract_news([news_item()], "llm")[0]
            self.assertEqual(len(result["triples"]),1)
            self.assertEqual(result["extraction"]["rejected"],1)
            self.assertEqual(server.captured["model"],"local-test")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
