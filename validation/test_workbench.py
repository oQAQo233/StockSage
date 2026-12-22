import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from stocksage.workbench.data import load_batches
from stocksage.workbench.views import from_dashboard
from stocksage.pipeline import run_pipeline


class WorkbenchTests(unittest.TestCase):
    def test_shared_article_preserves_per_stock_relations_and_cutoff(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "batches").mkdir()
            db = root / "graph.db"
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE ss_entity_links(run_id, processed_at, payload)")
            cutoff = "2026-11-30T00:00:00+00:00"
            companies = [dict(ts_code=c, name=c, news=1) for c in "AB"]
            (root / "summary.json").write_text(json.dumps(dict(as_of=cutoff, companies=companies)))
            for code in "AB":
                article = dict(news_id=code, article_ids=["shared"], title="Shared", source="test",
                               url=None, evidence=[], accepted_events=[])
                window = dict(news_id=code, published_local=cutoff, anchor_date=None,
                              post_close_change_pct={}, observations=[])
                batch = dict(as_of=cutoff, ts_code=code, news=[article], windows=[window],
                             linking_run=dict(run_id="current"))
                (root / "batches" / f"{code}.json").write_text(json.dumps(batch))
                for run, date, status in [("current", cutoff, "matched"), ("other", cutoff, "matched"),
                                          ("current", cutoff, "ambiguous"),
                                          ("current", "2026-12-01T00:00:00+00:00", "matched")]:
                    payload = dict(article_id="shared", status=status, ts_codes=[code],
                                   triples=[dict(subject=code, predicate="owns", object="X")])
                    conn.execute("INSERT INTO ss_entity_links VALUES (?,?,?)", (run, date, json.dumps(payload)))
            conn.commit()
            conn.close()
            a, b = [s["news"][0] for s in load_batches(root, db)["stocks"]]
            self.assertEqual(a["ids"], b["ids"])
            self.assertEqual([r["subject"] for r in a["relations"]], ["A"])
            self.assertEqual([r["subject"] for r in b["relations"]], ["B"])

    def test_demo(self):
        with TemporaryDirectory() as folder:
            data = from_dashboard(run_pipeline(output_dir=Path(folder)))
        self.assertTrue(data["stocks"][0]["bars"])
        self.assertTrue(data["stocks"][0]["news"])

    def test_snapshot(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "batches").mkdir()
            company = dict(ts_code="A", name="Example", news=1)
            summary = dict(as_of="2026-11-30", companies=[company])
            (root / "summary.json").write_text(json.dumps(summary))
            article = dict(news_id="id", title="Title", source="test", url=None,
                           evidence=[dict(quote="quote")], accepted_events=[])
            window = dict(news_id="id", published_local="2026-11-09", anchor_date="2026-11-10",
                          post_close_change_pct={"1": 3.8}, observations=[
                              dict(trade_date="2026-11-10", close=10, volume_shares=42)])
            batch = dict(as_of=summary["as_of"], ts_code="A", news=[article], windows=[window])
            path = root / "batches" / "A.json"
            path.write_text(json.dumps(batch))
            stock = load_batches(root)["stocks"][0]
            self.assertEqual(stock["bars"], [["2026-11-10", 10, 42]])
            self.assertEqual(stock["news"][0]["quotes"], ["quote"])
            self.assertFalse(stock["news"][0]["reviewed"])
            batch["as_of"] = "2026-12-01"
            path.write_text(json.dumps(batch))
            with self.assertRaises(ValueError):
                load_batches(root)
