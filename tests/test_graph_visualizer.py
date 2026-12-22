"""可视化输入兼容与零抽取结果检查。"""
import hashlib
import sqlite3
import tempfile
import unittest
from contextlib import closing
from importlib.util import find_spec
from pathlib import Path

from stocksage import visualization

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT/"output/fresh_energy_20261108/report.json"


class GraphVisualizerTests(unittest.TestCase):
    @unittest.skipUnless(REPORT.exists(), "需要当前新数据报告")
    def test_current_report_keeps_structural_edges_with_zero_extracted_triples(self):
        tool=visualization
        graph=tool.select_graph(tool.load_graph(report_path=REPORT))
        self.assertEqual((len(graph["nodes"]),len(graph["edges"])),(46,52))
        self.assertEqual(graph["extracted_relations"],0)
        self.assertEqual(sum(n["kind"]=="news" for n in graph["nodes"]),15)
        selected=tool.load_graph(report_path=REPORT,symbol="300750.SZ")
        self.assertEqual((len(selected["nodes"]),len(selected["edges"])),(23,26))
        with self.assertRaisesRegex(ValueError,"没有证券"):
            tool.load_graph(report_path=REPORT,symbol="UNKNOWN")

    @unittest.skipUnless(REPORT.exists(), "需要当前新数据报告")
    def test_main_database_is_read_only_and_matches_report(self):
        tool=visualization
        database=REPORT.parent/"stocksage.sqlite3"
        before=hashlib.sha256(database.read_bytes()).hexdigest()
        graph=tool.load_graph(db_path=database)
        self.assertEqual(graph,tool.load_graph(report_path=REPORT))
        self.assertEqual(before,hashlib.sha256(database.read_bytes()).hexdigest())

    def test_legacy_triples_database_remains_supported(self):
        with tempfile.TemporaryDirectory() as folder:
            database=Path(folder)/"legacy.sqlite3"
            with closing(sqlite3.connect(database)) as conn, conn:
                conn.execute("CREATE TABLE triples(subject,predicate,object,confidence,article_id,extractor)")
                conn.execute("INSERT INTO triples VALUES ('Alpha','acquired','Beta',0.8,'N1','rule')")
            graph=visualization.load_graph(db_path=database,extractor="rule")
            self.assertEqual((len(graph["nodes"]),len(graph["edges"])),(2,1))
            self.assertEqual(graph["extracted_relations"],1)

    @unittest.skipUnless(REPORT.exists(), "需要当前新数据报告")
    @unittest.skipUnless(find_spec("pyvis"), "可选 PyVis 未安装")
    def test_html_is_utf8_offline_and_labels_actual_extraction_count(self):
        tool=visualization
        with tempfile.TemporaryDirectory() as folder:
            graph=tool.select_graph(tool.load_graph(report_path=REPORT))
            path=tool.render_graph(graph,Path(folder)/"graph.html")
            content=path.read_text(encoding="utf-8")
            self.assertIn("抽取候选关系 0 条",content)
            self.assertIn("fresh-energy-2026-jul-nov",content)
            self.assertNotRegex(content,r'<script[^>]+src=')
            self.assertNotIn('href="https://cdn',content)


if __name__ == "__main__":
    unittest.main()
