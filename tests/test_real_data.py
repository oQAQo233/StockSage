"""真实快照、外部单位映射、时间资格和持久化的回归测试；不访问外网。"""
import csv
import hashlib
import json
import math
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from stocksage.collect import normalize, parse_tencent
from stocksage.contracts import publication_bound
from stocksage.data import load_dataset, write_csv
from stocksage.pipeline import run_pipeline

SAMPLE = Path(__file__).resolve().parents[1] / "data" / "real_sample"


def change_csv(directory, filename, mutation):
    path = directory / filename
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fields, rows = reader.fieldnames, list(reader)
    mutation(rows)
    write_csv(path, fields, rows)
    metadata_path = directory / "metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["sha256"][filename] = hashlib.sha256(path.read_bytes()).hexdigest()
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")


@unittest.skipUnless(SAMPLE.exists(), "需要本地真实快照 data/real_sample")
class RealDataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def sample_copy(self):
        directory = self.root / "data"
        shutil.copytree(SAMPLE, directory)
        return directory

    def test_real_snapshot_full_pipeline_and_provenance(self):
        before = {p.relative_to(SAMPLE): p.read_bytes() for p in SAMPLE.rglob("*") if p.is_file()}
        result = run_pipeline(SAMPLE, self.root / "report")
        self.assertIs(result["dataset"]["synthetic"], False)
        self.assertEqual((result["quality"]["stocks"], result["quality"]["price_rows"], result["quality"]["news_rows"]), (2, 156, 5))
        self.assertFalse(any("虚构合成" in text for text in result["limitations"]))
        with closing(sqlite3.connect(self.root / "report" / "stocksage.sqlite3")) as connection:
            metadata = json.loads(connection.execute("SELECT metadata_json FROM dataset_metadata").fetchone()[0])
            self.assertEqual(metadata, result["dataset"])
            self.assertEqual(connection.execute("SELECT count(*) FROM calendar_sessions").fetchone()[0], 156)
            record = json.loads(connection.execute("SELECT attributes_json FROM news WHERE id=?", ("NEWS-799c230eb8b4d3bb",)).fetchone()[0])
            self.assertIn("回购", record["event_evidence"])
            self.assertEqual(record["link_method"], "manual_verified")
            self.assertTrue(record["raw_ref"])
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        for analysis in result["reports"].values():
            self.assertEqual(len(analysis["prices"]), 78)
            self.assertEqual(len(analysis["features"]), 73)
            self.assertEqual(analysis["pending_news"], [])
            self.assertTrue(math.isfinite(analysis["forecast"]["next_return"]))
            self.assertEqual(analysis["forecast"]["test_samples"], 29)
            self.assertEqual({m["samples"] for m in analysis["forecast"]["metrics"].values()}, {29})
            self.assertTrue(all(t["train_label_end"] <= t["date"] < t["target_date"] for t in analysis["forecast"]["backtest"]))
        news = {n["id"]: n for a in result["reports"].values() for n in a["news"]}
        self.assertEqual(news["NEWS-8c04e979735fbde3"]["effective_date"], "2025-04-28")
        self.assertEqual(news["NEWS-0f10f9ca26c920bf"]["effective_date"], "2025-04-30")
        self.assertEqual(news["NEWS-c9ada0182ff414e8"]["effective_date"], "2025-03-26")
        self.assertEqual(before, {p.relative_to(SAMPLE): p.read_bytes() for p in SAMPLE.rglob("*") if p.is_file()})
        self.assertTrue((self.root / "report" / "features.csv").exists())
        self.assertTrue((self.root / "report" / "aligned_news.csv").exists())

    def test_provider_column_order_units_and_calendar_holidays(self):
        _, prices, _, _ = load_dataset(SAMPLE)
        raw = parse_tencent((SAMPLE / "raw" / "sh600519.json").read_bytes(), "sh600519")
        first = next(p for p in prices if p["symbol"] == "600519.SH")
        self.assertEqual(first["close"], float(raw[0][2]))
        self.assertEqual(first["high"], float(raw[0][3]))
        self.assertEqual(first["volume"], 5002900)
        dates = {p["date"] for p in prices}
        self.assertNotIn("2025-01-01", dates)
        self.assertNotIn("2025-01-29", dates)
        self.assertNotIn("2025-04-04", dates)

    def test_offline_replay_is_identical_and_refuses_overwrite(self):
        with patch("stocksage.collect.urlopen", side_effect=AssertionError("不应访问网络")):
            normalize(SAMPLE / "raw", self.root / "replayed")
        for path in SAMPLE.rglob("*"):
            if path.is_file():
                self.assertEqual(path.read_bytes(), (self.root / "replayed" / path.relative_to(SAMPLE)).read_bytes(), str(path))
        with self.assertRaisesRegex(ValueError, "非空"):
            normalize(SAMPLE / "raw", self.root / "replayed")

    def test_tampered_raw_fails_before_analysis(self):
        directory = self.sample_copy()
        path = directory / "raw" / "sh600519.json"
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "SHA256 不匹配"):
            load_dataset(directory)

    def test_unit_basis_duplicate_and_unknown_symbol_rejections(self):
        cases = [
            ("prices.csv", lambda rows: rows[0].update(price_basis="unadjusted"), "复权"),
            ("prices.csv", lambda rows: rows[0].update(volume="0.5"), "整数股"),
            ("prices.csv", lambda rows: rows[0].update(fetched_at="2025-01-02T14:00:00+08:00"), "早于该日收盘"),
            ("prices.csv", lambda rows: rows[0].update(fetched_at="2030-01-01T10:00:00+08:00"), "复权快照截止"),
            ("news.csv", lambda rows: rows[0].update(symbols="000001.SH"), "未知"),
            ("news.csv", lambda rows: rows[1].update(url=rows[0]["url"]), "重复新闻"),
            ("prices.csv", lambda rows: rows.append(dict(rows[0])), "日期重复"),
        ]
        for index, (filename, mutation, expected) in enumerate(cases):
            with self.subTest(filename=filename, error=expected):
                directory = self.root / str(index)
                shutil.copytree(SAMPLE, directory)
                change_csv(directory, filename, mutation)
                with self.assertRaisesRegex(ValueError, expected):
                    load_dataset(directory)

    def test_date_precision_never_enters_same_day_close(self):
        directory = self.sample_copy()
        def change(rows):
            row = rows[0]
            row["published_at"], row["published_precision"] = "2025-02-06", "date"
            row["available_at"] = (publication_bound(row) + timedelta(minutes=5)).isoformat()
        change_csv(directory, "news.csv", change)
        report = run_pipeline(directory, self.root / "date_precision")
        item = next(n for n in report["reports"]["600519.SH"]["news"] if n["id"] == "NEWS-799c230eb8b4d3bb")
        self.assertEqual(item["effective_date"], "2025-02-07")
        change_csv(directory, "news.csv", lambda rows: rows[0].update(available_at="2025-02-06T14:00:00+08:00"))
        with self.assertRaisesRegex(ValueError, "可用时间早于"):
            load_dataset(directory)

    def test_observed_history_received_today_cannot_enter_historical_features(self):
        directory = self.sample_copy()
        def observe(rows):
            for row in rows:
                row.update(availability_basis="observed", first_seen_at=row["fetched_at"], available_at=row["fetched_at"])
        change_csv(directory, "news.csv", observe)
        path = directory / "metadata.json"
        metadata = json.loads(path.read_text(encoding="utf-8"))
        metadata["news_time_mode"] = "observed"
        path.write_text(json.dumps(metadata), encoding="utf-8")
        report = run_pipeline(directory, self.root / "observed")
        for analysis in report["reports"].values():
            self.assertEqual(analysis["news"], [])
            self.assertTrue(analysis["pending_news"])
            self.assertTrue(all(row["features"][5] == 0 for row in analysis["features"]))

    def test_missing_provenance_calendar_and_manifest_paths_rejected(self):
        directory = self.sample_copy()
        change_csv(directory, "prices.csv", lambda rows: rows[0].update(source_url=""))
        with self.assertRaisesRegex(ValueError, "source_url"):
            load_dataset(directory)
        shutil.copyfile(SAMPLE / "prices.csv", directory / "prices.csv")
        change_csv(directory, "prices.csv", lambda rows: None)
        change_csv(directory, "calendar.csv", lambda rows: rows.pop(0))
        with self.assertRaisesRegex(ValueError, "不在交易日历"):
            load_dataset(directory)
        path = directory / "metadata.json"
        metadata = json.loads(path.read_text(encoding="utf-8"))
        metadata["sha256"]["../outside.json"] = "0" * 64
        path.write_text(json.dumps(metadata), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "越出"):
            load_dataset(directory)


if __name__ == "__main__":
    unittest.main()
