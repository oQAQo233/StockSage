import unittest
from stocksage.analysis.fusion_reports import catalog, index_graph


def sample():
    date = "2026-11-01T08:00:00Z"
    claim = dict(subject="电池", predicate="属于", object="甲公司", triple_id="t", paragraphs=[1],
                 disposition="property", relation_class="about", reverse=True,
                 subject_type="Product", object_type="Corporation", securities={"object": ["A"]})
    article = dict(article_id="a", published_at=date, title="甲公司电池", claims=[claim],
                   technology_topics=["新能源"], duplicate_of=None, windows={"A": {}}, indirect_candidates=[],
                   source="test", url="", leads=[], topics={}, ambiguous_names=[], name_candidates=[], topic_neighbors=[])
    other = dict(article, article_id="b", title="材料", claims=[], windows={})
    export = dict(as_of=date, run_id="r", snapshot_hash="h", documents=[
        article, other, dict(other, article_id="c", duplicate_of="b"),
        dict(other, article_id="future", published_at="2027-01-01T00:00:00Z")])
    graph = dict(bodies={"a": "电池属于甲公司"}, remap=dict(relations={"t": dict(source="甲公司", target="电池")}))
    return index_graph(export, graph, {"A": "甲公司", "B": "乙公司"}, {})


class FusionReports(unittest.TestCase):
    def test_catalog_and_direction(self):
        index = sample()
        self.assertEqual(len(catalog(index)["articles"]), 3)
        self.assertEqual(index["stocks"]["A"]["articles"], ["a"])
        claim = index["articles"]["a"]["claims"][0]
        self.assertEqual((claim["source"], claim["subject"], claim["quote"]), ("甲公司", "电池", "电池属于甲公司"))
        self.assertEqual(index["stocks"]["B"]["articles"], [])

    def test_reports_do_not_promote_hints(self):
        from stocksage.analysis.fusion_reports import report, markdown
        index = sample()
        path = dict(term="电池", ts_codes=["A"], source=dict(article_id="a", predicate="制造", issuer="甲公司", triple_id="t"))
        index["articles"]["b"]["indirect_candidates"] = [path]
        index["stocks"]["A"]["indirect"] = ["b"]
        value = report(index, code="A")
        self.assertIn("电池属于甲公司", markdown(value))
        self.assertEqual(len(value["references"]), 1)
        self.assertEqual(value["paths"][0]["source_aid"], "a")
        other = report(index, aid="b")
        self.assertEqual(other["codes"], [])
        self.assertFalse(other["market"])
        self.assertEqual(report(index, code="B")["claims"], [])
        with self.assertRaises(ValueError):
            report(index, aid="b", code="B")

    def test_paths_and_chat_citations(self):
        from stocksage.analysis.graph_query import find_path
        from stocksage.workbench.chat import answer
        index = sample()
        claims = index["articles"]["a"]["claims"]
        claims.append(dict(claims[0], subject="电池", predicate="包含", object="材料", triple_id="t2",
                           source=None, target=None, securities={}))
        self.assertFalse(find_path(claims, "甲公司", "材料", 1))
        self.assertEqual(find_path(claims, "甲公司", "材料"), claims)
        payload = dict(context=dict(page="reports", aid="a"), question="甲公司和材料的关系路径")
        result = answer({"fusion":index}, payload)
        self.assertIn("电池 → 属于 → 甲公司", result["answer"])
        self.assertEqual(len(result["sources"]), 2)
        self.assertEqual(result["sources"][0]["href"], "/reports?aid=a")
        payload["context"]["aid"] = "b"
        self.assertNotIn("属于", answer({"fusion":index}, payload)["answer"])

    def test_registered_tool_scope(self):
        from unittest.mock import Mock, patch
        from stocksage.agent_app.tools import build_tools
        repo = Mock()
        repo.config.max_documents = 5
        session = dict(id="s", scope=dict(symbols=["000001.SZ"], start_date="2026-11-01",
                       end_date="2026-11-02", as_of="2026-11-03T00:00:00Z"))
        graph = dict(articles=[sample()["articles"]["a"]], remap={}, bodies={"a":"电池属于甲公司"})
        row = dict(status="matched", ts_codes=["000001.SZ"], article_id="a", published_at=graph["articles"][0]["published_at"])
        loaded = (session["scope"]["as_of"], dict(run_status="complete", run_id="r"), dict(graph=graph), [row])
        tools = build_tools(repo,None)
        with patch("stocksage.knowledge_processing.discovery.load_linking_snapshot", return_value=loaded), \
             patch("stocksage.knowledge_processing.event_candidates.article_candidates",return_value=graph["articles"][0]):
            result = tools.execute("query_news_graph", dict(query="电池"), session)
            self.assertTrue(result["ok"], result)
            self.assertEqual(len(result["result"]["articles"]), 1)
            self.assertEqual(result["result"]["articles"][0]["passages"], [dict(paragraph=1,quote="电池属于甲公司")])
            row["ts_codes"] = ["B"]
            self.assertEqual(tools.execute("query_news_graph", {}, session)["result"]["articles"], [])

    def test_global_search_excludes_duplicates_and_article_context(self):
        from stocksage.workbench.report_chat import retrieve_report
        facts, refs = retrieve_report(sample(), {"aid": "b"}, "全图检索 电池")
        self.assertIn("1 篇", facts[0])
        self.assertIn("甲公司", facts[1])
        self.assertEqual(refs[0]["href"], "/reports?aid=a")
