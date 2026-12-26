from unittest import TestCase
from unittest.mock import Mock, patch

from stocksage.knowledge_processing.event_candidates import event_candidates
from stocksage.knowledge_processing.news_scope import annotate_scope, render_scope


class NewsScopeTests(TestCase):
    @patch("stocksage.knowledge_processing.event_candidates.load_linking_snapshot")
    def test_all_articles_even_without_triples(self, load):
        repo = Mock()
        date = "2026-01-01T00:00:00Z"
        articles = [dict(article_id=i, title="机器人", published_at=date, duplicate_of=dup)
                    for i, dup in [("a", None), ("b", "a"), ("c", None)]]
        articles[2]["title"] = "其他新闻"
        graph = dict(articles=articles, bodies={"a": "第一段\n芯片", "b": "芯片", "c": "日常"},
                     triples=[], remap={})
        catalog = dict(security=[dict(ts_code="300024.SZ", security_name="机器人")])
        load.return_value = date, dict(run_status="complete", snapshot_hash="h"), dict(graph=graph, catalog=catalog), []
        result = event_candidates(repo, "run")
        first = result["documents"][0]
        self.assertEqual(first["topics"]["算力与半导体"][0]["paragraph"], 2)
        self.assertTrue(first["ambiguous_names"])
        self.assertFalse(first["name_candidates"])
        self.assertEqual(result["counts"]["technology_hits"], 1)
        self.assertEqual(result["counts"]["no_triples"], 2)
        self.assertEqual(len(result["documents"]), 3)
        self.assertIn("重复稿", render_scope(result))
        repo.market.records.assert_not_called()

    def test_only_earlier_issuer_actions_supply_hints(self):
        docs = [dict(article_id=str(i), title="机器人与甲型芯片", published_at=f"2026-01-0{i}T00:00:00Z",
                     duplicate_of=None, windows={}, claims=[]) for i in (1, 2, 3)]
        docs[1]["claims"] = [dict(subject="甲公司", securities={"subject": ["A"]}, disposition="action",
                                  paragraphs=[1], object_type="Product", object=term, predicate="发布",
                                  triple_id=term, reverse=False) for term in ("机器人", "甲型芯片")]
        docs[1]["windows"] = {"A": {}}
        annotate_scope(docs, {"bodies": {}}, {"security": []}, docs[-1]["published_at"])
        self.assertFalse(docs[0]["indirect_candidates"])
        self.assertEqual([c["term"] for c in docs[2]["indirect_candidates"]], ["甲型芯片"])
        self.assertEqual(docs[2]["topic_neighbors"][0]["term"], "机器人")
        self.assertFalse(docs[2]["windows"])
