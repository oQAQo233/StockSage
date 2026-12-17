"""News-first discovery tests with synthetic identities and source evidence."""
from contextlib import closing, redirect_stdout
import io
import json
import sqlite3
import unittest
from unittest.mock import patch

from stocksage.knowledge_processing.discovery import discover_stocks, review_links
from validation import test_entity_linking as fixtures


class NewsDiscoveryTests(unittest.TestCase):
    setUp = fixtures.EntityLinkingTests.setUp
    seed = fixtures.EntityLinkingTests.seed
    article = fixtures.EntityLinkingTests.article
    start = fixtures.EntityLinkingTests.start
    finish = fixtures.EntityLinkingTests.finish

    def search(self, query=None, **kwargs):
        return discover_stocks(self.repo, query, **kwargs)

    def test_keyword_relation_and_article_comention_are_distinct(self):
        self.seed()
        self.article(body="测试甲宣布与某合作方合作。\n机器人行业发展迅速。")
        self.finish()
        related = self.search("某合作方")
        self.assertEqual(related["stock_total"],1)
        self.assertEqual(related["stocks"][0]["strongest_association"],"graph_relation")
        hit = related["stocks"][0]["evidence"][0]
        self.assertEqual(hit["graph_paths"][0]["subject"],"测试甲")
        self.repo.evidence(hit["identity_evidence"],self.current)
        self.repo.evidence(hit["query_evidence"],self.current)
        robot = self.search("机器人")
        self.assertEqual(robot["stocks"][0]["strongest_association"],"article_co_mention")
        self.assertEqual(robot["stocks"][0]["evidence"][0]["query_evidence"]["paragraph"],2)
        self.assertEqual(self.search("机器人",include_co_mentions=False)["stock_total"],0)
        self.assertEqual(self.search("测试甲")["stocks"][0]["strongest_association"],"entity_name")

    def test_graph_only_term_does_not_fabricate_text_evidence(self):
        self.seed()
        self.article(body="测试甲宣布新项目。")
        self.finish()
        hit = self.search("某合作方")["stocks"][0]["evidence"][0]
        self.assertIsNone(hit["query_evidence"])
        self.assertEqual(hit["graph_path_verification"],"extracted_relation_not_verified")

    def test_article_selection_and_no_cross_article_propagation(self):
        self.seed()
        self.article(body="测试甲宣布合作。")
        self.article(entity="不在目录的公司",body="不在目录的公司研究机器人。",aid="bbbbbbbb")
        self.finish()
        self.assertEqual(self.search("机器人")["stock_total"],0)
        self.assertEqual(self.search("机器人")["article_total"],1)
        value = self.search(article_id="aaaaaaaa")
        self.assertEqual(value["stock_total"],1)
        self.assertEqual(value["stocks"][0]["strongest_association"],"article_selection")
        self.assertEqual(self.search("机器人",article_id="aaaaaaaa")["stock_total"],0)
        self.assertIn("article_id_not_in_snapshot",self.search(article_id="cccccccc")["gaps"])

    def test_review_candidates_never_promoted_and_queue_read_only(self):
        self.seed()
        self.article(entity="测试甲有限公司",body="测试甲有限公司生产机器人。")
        self.finish()
        before = self.config.database.read_bytes()
        value = self.search("机器人")
        self.assertEqual(value["stock_total"],0)
        self.assertEqual(value["review_total"],1)
        review = review_links(self.repo,query="测试甲有限公司")
        self.assertEqual(review["total"],1)
        self.assertEqual(review["items"][0]["status"],"needs_review")
        self.assertEqual(self.config.database.read_bytes(),before)

    def test_duplicate_articles_and_multiple_senses_count_once(self):
        self.seed()
        self.article()
        self.article(aid="bbbbbbbb",duplicate="aaaaaaaa")
        with closing(sqlite3.connect(self.graph)) as db, db:
            db.execute("INSERT INTO triples VALUES (?,?,?,?,?)",("another","测试甲","合作","某合作方","aaaaaaaa"))
            db.execute("INSERT INTO entity_sense VALUES (?,?,?)",("测试甲","one","公司"))
            db.execute("INSERT INTO triple_sense VALUES (?,?,?,?)",("another","测试甲","subject","one"))
        self.finish()
        value = self.search("测试甲")
        self.assertEqual(value["article_total"],1)
        self.assertEqual(value["stocks"][0]["article_count"],1)
        self.assertEqual(value["stocks"][0]["link_count"],2)
        self.assertEqual(len(value["stocks"][0]["evidence"]),1)

    def test_cutoff_no_future_links_or_completion(self):
        self.seed()
        self.article()
        run = self.start()
        earlier = self.current
        self.current = "2026-11-25T01:00:00+00:00"
        self.agent.run(run["id"])
        value = self.search("测试甲",as_of=earlier)
        self.assertEqual(value["stock_total"],0)
        self.assertEqual(value["run"]["run_status"],"partial")
        self.assertEqual(review_links(self.repo,statuses=["matched"],as_of=earlier)["total"],0)
        self.assertEqual(self.search("测试甲")["stock_total"],1)
        self.assertIsNone(self.search("测试甲",as_of="2026-11-01T00:00:00Z")["run"])

    def test_publication_date_is_shanghai_day(self):
        self.seed()
        self.article(date="2026-11-03T23:00:00Z")
        self.finish()
        self.assertEqual(self.search("测试甲",start_date="2026-11-04",end_date="2026-11-04")["stock_total"],1)
        self.assertEqual(self.search("测试甲",end_date="2026-11-03")["stock_total"],0)
        self.assertEqual(review_links(self.repo,statuses=["matched"],end_date="2026-11-03")["total"],0)

    def test_future_and_undated_news_not_searchable(self):
        self.seed()
        self.article(date="2027-01-01T00:00:00Z")
        self.article(aid="bbbbbbbb",date=None)
        self.finish()
        self.assertEqual(self.search("测试甲")["stock_total"],0)
        self.assertEqual(self.search("测试甲")["review_total"],0)
        self.assertEqual(review_links(self.repo)["total"],1)  # Unknown date is visible for repair.

    def test_frozen_body_and_catalog_names_and_integrity(self):
        self.seed()
        self.article(body="测试甲研究机器人。")
        run = self.finish()
        (self.docs/"aaaaaaaa.md").write_text("修改后的正文",encoding="utf-8")
        self.current = "2026-11-25T01:00:00+00:00"
        self.seed(name="新的名称")
        value = self.search("机器人",run_id=run["id"])
        self.assertEqual(value["stocks"][0]["security_name"],"测试甲")
        from pathlib import Path
        Path(run["snapshot_ref"]).write_text("tampered",encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"integrity"):
            self.search("机器人")

    def test_limits_pagination_and_literal_query(self):
        self.seed()
        self.article(body="测试甲研究机器人和[AI]。")
        self.seed(name="测试乙",code="000002.SZ",company="测试乙股份有限公司")
        self.article(entity="测试乙",aid="bbbbbbbb",body="测试乙研究机器人和[AI]。")
        self.finish()
        self.assertEqual(self.search("[AI]")["stock_total"],2)
        one = self.search("机器人",limit=1)
        two = self.search("机器人",limit=1,offset=1)
        self.assertEqual(one["stock_total"],2)
        self.assertNotEqual(one["stocks"][0]["ts_code"],two["stocks"][0]["ts_code"])
        for kwargs in [dict(query=""),dict(query="x"*121),dict(query="机器人",limit=0),dict(query="机器人",offset=-1),dict(article_id="../bad"),dict(query="机器人",evidence_limit=0)]:
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):
                self.search(**kwargs)

    def test_cli_search_review_and_exports(self):
        from stocksage.research import main
        self.seed()
        self.article(body="测试甲研究机器人。")
        self.finish()
        path = self.root/"exports"/"机器人.json"
        output = io.StringIO()
        with patch("stocksage.research.AppConfig.from_env",return_value=self.config),redirect_stdout(output):
            result = main(["news-stocks","机器人","--out",str(path)])
            summary = json.loads(output.getvalue().encode("utf-8").decode("cp936"))
            self.assertEqual(summary["output"],str(path.resolve()))
            output.seek(0)
            output.truncate()
            review = main(["review-links","--status","matched","--query","测试甲"])
        self.assertEqual(review,json.loads(output.getvalue().encode("utf-8").decode("cp936")))
        self.assertEqual(result,json.loads(path.read_text(encoding="utf-8")))
        self.assertIn("测试甲",path.read_text(encoding="utf-8"))
        self.assertEqual(result["stock_total"],1)
        self.assertEqual(review["total"],1)

    def test_empty_catalog_and_missing_run_are_explicit(self):
        self.article()
        self.finish()
        value = self.search("测试甲")
        self.assertEqual(value["run"]["run_status"],"blocked_catalog")
        self.assertEqual(value["stock_total"],0)
        self.assertTrue(value["gaps"])
        self.assertIn("no_linking_run_at_cutoff",self.search("测试甲",run_id="unknown")["gaps"])


if __name__ == "__main__":
    unittest.main()
