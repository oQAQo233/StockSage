from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from stocksage.workbench.views import normalize
from .freeze import DEFAULT, readonly
from .fuse import backfill_request, publish


class FusionTest(unittest.TestCase):
    def test_request_only_missing_symbols(self):
        complete = dict(observations=[{}] * 11)
        incomplete = dict(observations=[{}] * 6)
        dates = {"a": "2026-11-05T18:00:00Z"}
        self.assertIsNone(backfill_request({("a", "000001.SZ"): complete}, dates))
        request = backfill_request({("a", "000001.SZ"): complete, ("a", "600000.SH"): incomplete}, dates)
        self.assertEqual(request["scope"].symbols, ("600000.SH",))
        self.assertEqual(request["start_date"], "2026-10-23")

    @unittest.skipUnless((DEFAULT / "offline/graph.sqlite3").exists(), "requires local DBpedia snapshot")
    def test_offline_export_and_ontology_isolation(self):
        graph = DEFAULT / "offline/graph.sqlite3"
        with TemporaryDirectory() as temp:
            out = Path(temp) / "fusion"
            cache = Path(temp) / "missing.sqlite3"
            with patch("experiments.dbpedia.fuse.collect_daily_data") as collect:
                report = publish(graph, cache, out)
                collect.assert_not_called()
            self.assertFalse(cache.exists())
            self.assertEqual(report["before_backfill"], report["after_backfill"])
            with self.assertRaises(FileExistsError):
                publish(graph, cache, out)
            view = normalize(json.loads((out / "workbench.json").read_text("utf-8")))
            with closing(readonly(out / "graph.sqlite3")) as db, closing(readonly(graph)) as original:
                for table in ("term", "hierarchy", "restriction", "entity", "alignment", "mapping", "edge"):
                    sql = "SELECT * FROM " + table + " ORDER BY rowid"
                    self.assertEqual(list(db.execute(sql)), list(original.execute(sql)))
                pairs = {(n["ids"][0], s["code"]): n["anchor"] for s in view["stocks"] for n in s["news"]}
                self.assertEqual(pairs, {(a, c): day for a, c, day in db.execute(
                    "SELECT article_id,code,anchor_date FROM price_window")})
                for status, payload in db.execute("SELECT status,payload FROM event_lead"):
                    event = json.loads(payload)
                    self.assertEqual(status, "needs_review")
                    body, = db.execute("SELECT body FROM article WHERE article_id=?", (event["article_id"],)).fetchone()
                    self.assertIn(event["quote"], body)
                    for member in event["participants"]:
                        if member["code"]:
                            self.assertIn((event["article_id"], member["code"]), pairs)
