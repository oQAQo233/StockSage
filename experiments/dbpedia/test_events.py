import unittest

from .events import article_events


def events(text, *claims):
    rows = [dict(triple_id=str(i), subject=s, subject_id=s, predicate=p, object=o,
                 object_id=o, published_at="2026-11-04") for i, (s, p, o) in enumerate(claims)]
    return list(article_events("news", text, rows, {"甲公司": "000001.SZ"}))


class EventTest(unittest.TestCase):
    def test_total_not_cumulative_or_individual(self):
        leads = events("乙方宣布完成2亿美元A+轮融资。累计融资3亿美元。甲公司领投，丙方参投。",
                       ("甲公司", "领投", "乙方"), ("丙方", "参投", "A+轮融资"))
        self.assertEqual(len(leads), 1)
        event = leads[0]
        self.assertEqual((event["round"], event["event_total"]), ("A+轮融资", "2亿美元"))
        self.assertEqual([p["role"] for p in event["participants"]],
                         ["investor", "financing_recipient", "investor"])
        self.assertTrue(all("amount" not in p for p in event["participants"]))

    def test_historical_and_current(self):
        leads = events("乙方完成Pre-A轮融资，甲公司投资。\n此前，甲公司出现在丙方的近亿元融资名单中。",
                       ("甲公司", "投资", "乙方"), ("甲公司", "投资", "丙方"))
        self.assertEqual([(e["state"], e["event_total"]) for e in leads],
                         [("reported", None), ("historical", "近亿元")])

    def test_ambiguity_negation_and_role(self):
        claim = ("甲公司", "投资", "乙方")
        for text in ["甲公司否认投资乙方", "甲公司投资乙方A轮融资和B轮融资", "甲公司投资丙方"]:
            self.assertEqual(events(text, claim), [])
        self.assertEqual(events("甲公司出席，乙方与丙方合作", ("乙方", "合作", "丙方")), [])
        proposed, = events("甲公司拟与乙方共同设立合资公司", ("甲公司", "共同设立合资公司", "乙方"))
        self.assertEqual((proposed["state"], proposed["status"]), ("proposed", "needs_review"))
