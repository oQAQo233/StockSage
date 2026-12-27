import json
import unittest
from unittest.mock import Mock

from stocksage.workbench.chat import answer
from validation.test_fusion_reports import sample


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.index = sample()
        self.data = dict(fusion=self.index)
        self.payload = dict(context=dict(page="reports", code="A"), question="甲公司有哪些关联？")
        self.model = Mock(return_value="模拟回答 [1]")
        original = self.index["articles"]["a"]
        for i in range(1, 9):
            key = str(i)
            self.index["stocks"]["A"]["articles"].append(key)
            row = dict(original["claims"][0], triple_id=key)
            other = dict(row, subject="供应商", object="配件", predicate="提供", triple_id="o"+key,
                         disposition="other", securities={})
            self.index["remap"]["relations"][key] = dict(source="甲公司", target="电池", reverse=True)
            self.index["remap"]["relations"]["o"+key] = dict(disposition="other",reverse=False)
            self.index["articles"][key] = dict(original, article_id=key, claims=[row,other],
                                               body="产品"*1300+"\\n原文末段"+key)
        self.index["senses"]["o8"] = {"object":dict(id="配件#1")}

    def capture(self):
        answer(self.data,self.payload,self.model)
        return json.loads(self.model.call_args.args[0][1]["content"])

    def test_full_selected_subgraphs(self):
        for question in ("甲公司有哪些关联？","分析关联股票与行情","甲公司在每篇报道中的角色分别是？"):
            self.payload["question"] = question
            docs = self.capture()["articles"]
            self.assertEqual([d["article_id"] for d in docs],self.index["stocks"]["A"]["articles"])
            self.assertEqual(len({c["triple_id"] for d in docs for c in d["claims"]}),17)
            self.assertTrue(docs[-1]["body"].endswith("原文末段8"))
            self.assertNotIn("quote", docs[-1]["claims"][0])
            self.assertTrue(docs[-1]["claims"][0]["reverse"])
            self.assertEqual(docs[-1]["claims"][1]["senses"]["object"]["id"],"配件#1")
            self.assertEqual(docs[-1]["claims"][1]["predicate"],"提供")

    def test_search_and_unlinked_article(self):
        self.payload["question"] = "全图检索 供应商"
        self.assertEqual(len(self.capture()["articles"]),8)
        self.payload.update(context=dict(page="reports", aid="b"),question="分析新闻")
        articles = self.capture()["articles"]
        self.assertEqual([a["article_id"] for a in articles],["b"])
        self.assertEqual(articles[0]["body"],self.index["articles"]["b"]["body"])

    def test_each_article_rejects_omissions_duplicates_and_foreign_evidence(self):
        self.payload.update(context=dict(page="research",code="A",aid="a"),question="分析甲公司在每个新闻的角色")
        for key in ("1","2","3","4"):
            self.index["articles"][key]["body"] = "甲公司生产电池"+key
        row = dict(article_id="1",role="制造方",quote="甲公司生产电池1",triple_id="1")
        repeated = dict(row,article_id="2",triple_id="2",quote="甲公司生产电池2")
        self.model.return_value = json.dumps([row,repeated,repeated,dict(row,article_id="3",triple_id="3"),
                                              dict(row,article_id="4",quote="甲公司生产电池4")])
        result = answer(self.data,self.payload,self.model)
        self.assertIn("1/9",result["answer"])
        self.assertEqual(result["answer"].count("本地补齐"),8)
        self.assertEqual([s["article_id"] for s in result["sources"]],self.index["stocks"]["A"]["articles"])

    def test_cooperation_and_historical_employment(self):
        self.payload["question"] = "甲公司每篇报道分别是什么角色"
        a = self.index["articles"]["a"]
        a["body"] = "乙方与甲公司正式签署战略合作协议。"
        a["claims"][0].update(predicate="签订",securities={"subject":["A"]})
        self.index["articles"]["1"]["claims"][0].update(predicate="离职",quote="去年张某从甲公司离职。")
        text = answer(self.data,self.payload)["answer"]
        self.assertIn("合作签约方",text)
        self.assertIn("历史雇主",text)
