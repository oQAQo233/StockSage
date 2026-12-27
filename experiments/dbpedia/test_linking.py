import unittest

from .linking import decide, paragraphs


class LinkingTest(unittest.TestCase):
    def test_corporate_evidence_and_ownership_direction(self):
        def check(line, claims=()):
            return decide("甲集团", None, None, "000001.SZ", "review", True, claims, [line])

        self.assertEqual(check("甲集团一季度营收增长"), ("company_context", 1))
        self.assertEqual(check("甲集团、乙公司等10家汽车企业"), ("company_context", 1))
        self.assertIsNone(check("甲集团、乙公司等龙头企业")[1])
        claims = [("subject", "属于", "母公司")]
        self.assertEqual(check("母公司旗下的甲集团", claims), ("business_context", 1))
        self.assertIsNone(check("甲集团旗下的母公司", claims)[1])

    def test_short_name_requires_article_evidence(self):
        lines = paragraphs("---\ntitle: 测试科技\n---\n# 测试科技\n某公司发布产品")
        self.assertEqual(decide("测试科技", "Company", None, "000001.SZ", "review",
                                True, [], lines), ("missing_text", None))
        self.assertEqual(decide("测试科技", "Company", None, "000001.SZ", "review",
                                True, [], ["测试科技发布产品"]), ("company_name", 1))
        self.assertEqual(decide("测试科技", "Company", None, "000001.SZ", "review",
                                True, [], ["测试科技分公司发布产品"])[1], None)

    def test_same_name_conflicts_stay_in_review(self):
        for name, kind, sense in [("机器人", "Device", None), ("太平洋", "Ocean", None),
                                  ("太阳能", None, None), ("甲集团", "Company", "未决")]:
            with self.subTest(name=name):
                self.assertIsNone(decide(name, kind, sense, "000001.SZ", "review", True,
                                         [("object", "展示", "企业")], ["企业展示" + name])[1])
        self.assertIsNone(decide("甲集团", "Company", None, "000001.SZ", "review", False,
                                 [], ["甲集团融资"])[1])

    def test_ticker_conflicts_and_direction(self):
        def check(line, claims=()):
            return decide("甲集团", None, None, "000001.SZ", "review", True, claims, [line])

        self.assertEqual(check("甲集团（000001.SZ）"), ("explicit_code", 1))
        self.assertEqual(check("甲集团（000002.SZ）"), ("code_conflict", None))
        self.assertEqual(check("张某任职于甲集团", [("object", "任职于", "张某")]),
                         ("business_context", 1))
        self.assertIsNone(check("张某任职于甲集团", [("subject", "任职于", "张某")])[1])
        self.assertIsNone(check("甲集团投资乙方", [("subject", "投资", "丙方")])[1])
