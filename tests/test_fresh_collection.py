"""新采集器的口径、独立性与离线复现检查，不访问外网。"""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from stocksage.collect_fresh import article_record, normalize, price_rows
from stocksage.data import load_dataset, timestamp

ROOT = Path(__file__).resolve().parents[1]
FRESH = ROOT / "data" / "fresh_energy_20261108"
RAW = ROOT / "data" / "fresh_energy_20261108_raw"


class FreshCollectorTests(unittest.TestCase):
    def test_unadjusted_request_must_not_silently_use_adjusted_prices(self):
        payload = json.dumps({"code":0,"data":{"sz300750":{"qfqday":[["2026-11-06","1","2","3","1","100"]]}}}).encode()
        with self.assertRaisesRegex(ValueError, "不回退"):
            price_rows(payload, "sz300750", "unadjusted")
        self.assertEqual(price_rows(payload,"sz300750","qfq_snapshot")[0][2],"2")

    def test_new_config_has_no_old_securities_or_news_links(self):
        from stocksage.collect import ARTICLES, STOCKS
        config = json.loads((ROOT/"configs/fresh_energy_20261108.json").read_text(encoding="utf-8"))
        self.assertFalse({s["symbol"] for s in config["stocks"]} & {s["symbol"] for s in STOCKS})
        self.assertFalse({n["url"] for n in config["articles"]} & {n["url"] for n in ARTICLES})
        self.assertGreater(config["start"], "2025-04-30")

    def test_news_time_is_read_from_page_and_never_invented_from_url(self):
        spec = dict(url="https://example.org/20261105/news.html", symbols=["300750.SZ"], source="测试")
        stocks = [dict(symbol="300750.SZ",company="宁德时代新能源科技股份有限公司",aliases="宁德时代")]
        converter = SimpleNamespace(extract_article=lambda *a,**k:SimpleNamespace(body_text="宁德时代发布研究记录。"*8,engine="stub"))
        without_time = '<html><head><title>宁德时代测试</title></head></html>'
        with patch("stocksage.news_knowledge.convert",converter,create=True):
            with self.assertRaisesRegex(ValueError,"发布时间"):
                article_record(without_time.encode(),"utf-8",spec,stocks,"2026-11-08T02:00:00+00:00")
            html=without_time.replace('</head>','<meta name="publishtime" content="2026-11-05 16:23:45"></head>')
            item=article_record(html.encode(),"utf-8",spec,stocks,"2026-11-08T02:00:00+00:00")
            self.assertEqual(item["published_at"],"2026-11-05T16:23:45+08:00")
            self.assertIn("宁德时代",item["link_evidence"])

    @unittest.skipUnless(FRESH.exists() and RAW.exists(), "需要本次新采集的原始快照")
    def test_downloaded_dataset_has_complete_new_prices_and_provenance(self):
        stocks, prices, news, metadata=load_dataset(FRESH)
        self.assertEqual(len(stocks),3)
        self.assertEqual(len(prices),261)
        self.assertEqual(len(news),15)
        self.assertTrue(all(p["date"]>="2026-07-01" for p in prices))
        self.assertTrue(all(p["price_basis"]=="unadjusted" for p in prices))
        self.assertTrue(all(n["body"] and n["id"].startswith("FRESH-") for n in news))
        self.assertFalse(metadata["collection_failures"])
        manifest=json.loads((RAW/"manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(len(manifest["requests"]),19)
        self.assertEqual({p["symbol"]:p["close"] for p in prices if p["date"]=="2026-11-06"},
                         {"300750.SZ":254.22,"002594.SZ":85.23,"300014.SZ":52.02})

    @unittest.skipUnless(FRESH.exists() and RAW.exists(), "需要本次新采集的原始快照")
    def test_same_download_replays_identically_without_network(self):
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/"replayed"
            with patch("stocksage.collect_fresh.fetch",side_effect=AssertionError("不应联网")):
                normalize(RAW,target,"historical_assumption")
            for name in ("stocks.csv","prices.csv","news.csv","calendar.csv","metadata.json"):
                self.assertEqual((FRESH/name).read_bytes(),(target/name).read_bytes(),name)
            with self.assertRaisesRegex(ValueError,"非空"):
                normalize(RAW,target,"observed")

    @unittest.skipUnless(RAW.exists(), "需要本次新采集的原始快照")
    def test_observed_replay_preserves_real_receipt_times(self):
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/"observed"
            normalize(RAW,target,"observed")
            _,_,news,metadata=load_dataset(target)
            self.assertEqual(metadata["news_time_mode"],"observed")
            self.assertTrue(all(timestamp(n["available_at"])==timestamp(n["fetched_at"]) for n in news))
            self.assertTrue(all(n["first_seen_at"]==n["fetched_at"] for n in news))


if __name__ == "__main__":
    unittest.main()
