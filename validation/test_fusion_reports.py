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
