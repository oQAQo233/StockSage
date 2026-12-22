import unittest
from stocksage.analysis.topics import build_topics, clusters, keyword_hits


class TopicTests(unittest.TestCase):
    def test_keywords(self):
        self.assertEqual(keyword_hits(["AI", "航天"], "Sand.ai 航天桥"), [])
        self.assertEqual(keyword_hits(["AI", "6G"], "物理ＡＩ与6g"), ["AI","6G"])

    def test_clusters(self):
        docs = {"a":"智能驾驶 智能汽车", "b":"智能驾驶 智能汽车", "c":"医疗诊断"}
        self.assertEqual(clusters(docs), [["a","b"],["c"]])
        self.assertEqual(clusters(dict(reversed(list(docs.items())))), clusters(docs))

    def test_evidence_is_stock_specific(self):
        def company(code, relations):
            return dict(code=code, news=[dict(ids=["shared"],title="机器人融资",time="2026-11-05",
                quotes=[],relations=relations,events=[])])
        data = build_topics(dict(label="test", stocks=[
            company("A",[dict(subject="A",predicate="生产",object="机器人")]),company("B",[])]))
        self.assertEqual((data["covered"],data["articles"]),(1,1))
        topics={t["name"]:t for t in data["topics"]}
        self.assertIn("投融资",topics)
        robot=topics["机器人"]
        self.assertEqual(robot["clusters"],[["shared"]])
        self.assertEqual([r["evidence"][0]["source"] for r in robot["matches"]],["抽取关系","标题"])

    def test_empty(self):
        self.assertEqual(build_topics(dict(label="test", stocks=[]))["topics"],[])
