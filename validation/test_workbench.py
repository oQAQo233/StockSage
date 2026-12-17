import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from stocksage.workbench import load_batches, from_dashboard
from stocksage.pipeline import run_pipeline


class WorkbenchTests(unittest.TestCase):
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
