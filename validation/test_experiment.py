"""Offline replay must depend only on frozen inputs and explicit parameters."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from stocksage.data import generate_demo
from stocksage.experiment import run, verify


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.archive = self.root / "first"

    def test_replay_after_move_without_source_and_no_overwrite(self):
        data = self.root / "data"
        generate_demo(data)
        (data / ".env").write_text("private")
        first = run(self.archive, data_dir=data, backend="none")
        self.assertFalse((self.archive / "inputs/dataset/.env").exists())
        (data / "news.csv").write_text("changed")
        moved = self.archive.rename(self.root / "moved")
        with self.assertRaises(FileExistsError):
            run(moved)
        with self.assertRaises(ValueError):
            run(moved / "nested", original=moved)
        replay = run(self.root / "second", original=moved)
        self.assertTrue(replay["matched"])
        self.assertEqual(replay["replay_of"], first["manifest_sha256"])
        self.assertEqual(replay["config"], first["config"])
        self.assertEqual(replay["data_version"], first["data_version"])
        self.assertEqual(verify(moved), first)

    def test_corruption_stops_replay_before_computation(self):
        run(self.archive)
        for name in ("inputs/dataset/prices.csv", "results/features.csv", "experiment.json"):
            with self.subTest(name=name):
                path = self.archive / name
                original = path.read_bytes()
                path.write_bytes(b"{}" if name == "experiment.json" else original + b" ")
                with self.assertRaises(ValueError):
                    run(self.root / "replay", original=self.archive)
                self.assertFalse((self.root / "replay").exists())
                path.write_bytes(original)

    def test_news_snapshot_replays_without_original_path(self):
        news = self.root / "documents.json"
        news.write_text(json.dumps([dict(id="N", title="星河科技", body="星河科技收购测试公司。",
            source="fixture", published_at="2025-01-08T10:00:00+08:00",
            fetched_at="2026-01-01T10:00:00+08:00")]), encoding="utf-8")
        manifest = self.root / "manifest.json"
        manifest.write_text(json.dumps(dict(documents_ref=news.name, records=[],
            documents_sha256=hashlib.sha256(news.read_bytes()).hexdigest())))
        first = run(self.archive, snapshot=manifest, time_mode="historical_assumption", limit=1)
        news.write_text("unavailable")
        observed = run(self.root / "observed", snapshot=self.archive / "inputs/news/manifest.json")
        self.assertEqual(observed["data_version"], first["data_version"])
        self.assertNotEqual(observed["config_sha256"], first["config_sha256"])
        self.assertNotEqual(observed["result_sha256"], first["result_sha256"])
        self.assertTrue(run(self.root / "replay", original=self.archive)["matched"])

    def test_changed_analysis_fails_but_preserves_both_reports(self):
        from stocksage.agents import ForecastAgent
        first = run(self.archive)
        new = self.root / "replay"
        forecast = ForecastAgent.run

        def changed(agent, analysis):
            return dict(forecast(agent, analysis), next_return=123)

        with patch.object(ForecastAgent, "run", changed), self.assertRaisesRegex(ValueError, "结果不同"):
            run(new, original=self.archive)
        self.assertFalse(verify(new)["matched"])
        self.assertEqual(verify(self.archive), first)
