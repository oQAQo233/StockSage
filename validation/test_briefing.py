import json
import unittest

from stocksage.workbench.chat import answer
from validation.test_fusion_reports import sample


class BriefingTests(unittest.TestCase):
    def article(self, title, lines):
        from stocksage.analysis.fusion_reports import evidence_passages
        self.index["articles"]["b"].update(title=title, excerpt=" ".join(lines)[:360],
            passages=evidence_passages(lines,title))
        self.payload.update(context=dict(page="reports",aid="b"),question="分析当前新闻的金融事件")
        return answer(self.data,self.payload)

    def test_unlinked_organization_uses_late_passages(self):
        lines = ["有消息称，甲公司正在推动产研融合。", "有关背景。"*80,
                 "跨职能打绩效是可能情况。", "若能由AI实现也可以独立交付，需负责人同意。目前部分部门响应。",
                 "此前已在局部试点，目前旅游、机票等部门响应。", "截至发稿，甲公司暂未得到回复。"]
        result = self.article("甲公司被曝推动产研融合", lines)
        text = result["answer"]
        for fragment in ("若能由AI实现", "局部试点", "尚待核实", "可能安排", "缺陷率", "反向风险"):
            self.assertIn(fragment, text)
        self.assertEqual(text.count("没有直接匹配证券"), 1)
        self.assertNotIn("原文摘录", text)
        self.assertNotIn("财报", text)
        self.assertEqual(len(result["sources"]), len(lines))
        for ref in result["sources"]:
            self.assertEqual(ref["quote"], lines[ref["paragraph"]-1])

    def test_denial_confirmation_and_non_business_article(self):
        title = "甲公司组织架构调整"
        verified = self.article(title, ["甲公司正式确认将于近期开展试点。"])["answer"]
        self.assertIn("报道所引确认", verified)
        self.assertNotIn("已实施", verified)
        denied = self.article(title, ["甲公司否认已经开始局部试点。"])["answer"]
        self.assertIn("报道所载否认", denied)
        self.assertNotIn("经营影响假设", denied)
        ordinary = self.article("周末观星指南", ["本周末可在郊外观看流星雨。"])["answer"]
        self.assertNotIn("经营", ordinary)
        self.assertNotIn("行情窗口", ordinary)
        school = self.article("教育辟谣平台回应智慧教室争议", ["学校回应学生隐私问题。"])["answer"]
        self.assertNotIn("交付进度", school)
        financing = self.article("甲公司完成新一轮融资", ["甲公司宣布完成新一轮融资。"])["answer"]
        self.assertIn("实际到账额", financing)
        self.assertIn("反向风险", financing)

    def test_article_model_checks_source_and_separates_inference(self):
        lead = "甲公司此前已在局部试点。"
        local = self.article("甲公司推动产研融合", [lead, "官方尚未回复。"])
        proposed = dict(source=1, premise=lead, hypothesis="若沟通成本下降，响应可能加快。",
                        risk="若职责交叉，验收可能变慢。", metric="需求验收耗时")
        def run(**changes):
            return answer(self.data, self.payload, lambda _: json.dumps({**proposed, **changes}))["answer"]
        self.assertIn("需求验收耗时", run())
        self.assertIn("尚待核实", run())
        for changes in [dict(source=2), dict(source=99), dict(premise="公司全面完成改革。"),
                        dict(metric="交付成本下降20%"),dict(hypothesis="已全面实施改革。")]:
            self.assertEqual(run(**changes), local["answer"])

    def test_evidence_budget_preserves_late_response_and_scope(self):
        from stocksage.analysis.fusion_reports import evidence_passages
        lines = ["# 测试", "某公司宣布改革。", "其他背景。" * 70, "目前部分部门参与试点。",
                 "截至发稿，官方未回复。", "截至发稿，官方未回复。"]
        selected = evidence_passages(lines, "测试", budget=60)
        self.assertEqual([p["paragraph"] for p in selected], [2, 4, 5])
        for p in selected:
            self.assertEqual(p["quote"], lines[p["paragraph"]-1])

    def setUp(self):
        self.data = {"fusion": sample()}
        self.index = self.data["fusion"]
        self.doc = self.index["articles"]["a"]
        self.payload = dict(context=dict(page="reports", code="A"), question="分析关联股票与行情")
        self.doc["windows"]["A"] = dict(anchor_date="2026-11-02", baseline_date="2026-10-30",
            post_close_change_pct={"1": 0, "3": -1.5, "5": None}, anchor_volume_ratio_to_prior_5=None,
            gaps=["intraday_publication_pre_news_activity_included"])

    def test_same_window_and_cooperation_are_grouped(self):
        self.doc.update(title="甲公司与乙方签署战略合作协议", excerpt="甲公司正式宣布合作。")
        self.index["articles"]["b"] = dict(self.doc, article_id="b", title="乙方 与甲公司达成战略合作")
        self.index["stocks"]["A"]["articles"].append("b")
        result = answer(self.data, self.payload)
        text = result["answer"]
        self.assertEqual(text.count("正式宣布合作"), 1)
        self.assertEqual(text.count("-1.50%"), 1)
        self.assertIn("| 1 日 | 3 日 | 5 日 | 量比 |", text)
        self.assertIn("| +0.00% | -1.50% | 缺失 | 缺失 |", text)
        self.assertIn("2 篇共享", text)
        self.assertIn("经营假设与后续验证", text)
        self.assertIn("盘中发布", text)
        self.assertIn("[1][2]", text)
        self.assertEqual(len(result["sources"]), 2)
        self.assertNotIn("about", text)

    def test_prior_employer_and_unconfirmed_news(self):
        self.doc.update(title="乙公司负责人被曝离职", excerpt="消息称乙公司张某近期离职。乙公司暂无回应。")
        self.doc["claims"][0].update(subject="张某", predicate="离职", object="甲公司",
                                     quote="今年上半年，张某从甲公司离职。")
        text = answer(self.data, self.payload)["answer"]
        self.assertIn("乙公司张某近期离职", text)
        self.assertIn("今年上半年", text)
        self.assertIn("尚待确认", text)
        self.assertNotIn("张某 → 离职", text)

    def test_unrelated_lead_and_no_window(self):
        self.doc.update(title="甲公司新产品上市", excerpt="2005年其他产品正式上市。", windows={"A": {}})
        text = answer(self.data, self.payload)["answer"]
        self.assertNotIn("2005", text)
        self.assertIn("甲公司新产品上市", text)
        self.assertIn("缺少可用行情", text)
        self.payload["context"] = dict(page="reports", aid="b")
        self.assertIn("没有直接匹配证券", answer(self.data, self.payload)["answer"])

    def test_interpretation_cannot_replace_numbers(self):
        self.payload["context"] = dict(page="research", code="A", aid="b")
        result = answer(self.data, self.payload, lambda _: "仍须核对业务关系[1]。")
        self.assertIn("仍须核对业务关系", result["answer"])
        self.assertIn("-1.50%", result["answer"])
        for bad in ("没有引用。", "推断[9]。", "增长88%[1]。", "截断[1]", "无引用。推断[1]。"):
            fallback = answer(self.data, self.payload, lambda _: bad)
            self.assertNotIn(bad, fallback["answer"])
            self.assertIn("-1.50%", fallback["answer"])
            self.assertIn("本地查询", fallback["mode"])

    def test_launch_reports_are_not_disclosures(self):
        claim = dict(self.doc["claims"][0], subject="全新星光 07", subject_type="ProductModel",
                     quote="今晚上市的甲公司星光 07，采用新电池。")
        self.doc.update(title="甲公司星光 07 上市", claims=[claim], excerpt=claim["quote"])
        later = dict(claim, subject="第二代星光07", quote="11月1日，甲公司第二代星光07正式上市。")
        self.index["articles"]["b"] = dict(self.doc, article_id="b", title="甲公司第二代星光07正式上市",
            published_at="2026-11-05T09:00:00Z", claims=[later], excerpt=later["quote"],
            windows={"A":dict(self.doc["windows"]["A"], anchor_date="2026-11-06", baseline_date="2026-11-05")})
        self.index["stocks"]["A"]["articles"].append("b")
        text = answer(self.data, self.payload)["answer"]
        self.assertEqual(text.count("报道所述发生日 2026-11-01"), 1)
        self.assertIn("首次公开披露时间未核实", text)
        self.assertIn("2026-11-05 17:00 后续报道", text)
        self.assertIn("2026-11-06", text)
        self.assertIn("后续报道 [2] | 2026-11-06 | 2026-11-05", text)
        self.assertIn("当日报道 [1] | 2026-11-02 | 2026-10-30", text)
        self.assertIn("订单", text)
        self.assertIn("毛利率", text)
        self.assertLess(text.index("3 日累计下跌"), text.index("事件与行情对照"))

    def test_aggregate_counts_distinct_windows_with_data(self):
        self.index["articles"]["b"] = dict(self.doc, article_id="b", title="甲公司否认供应传言",
            windows={"A":dict(self.doc["windows"]["A"], anchor_date="2026-11-04",
                              baseline_date="2026-11-03", post_close_change_pct={"3":None})})
        self.index["stocks"]["A"]["articles"].append("b")
        text = answer(self.data, self.payload)["answer"]
        self.assertIn("1 个可计算的对齐日", text)
        self.assertIn("传言澄清 [2]", text)
        self.assertIn("交付进度", text)
        self.assertIn("缺失 | 缺失 | 缺失", text)

    def test_uncertain_launch_is_not_dated(self):
        from datetime import date
        from stocksage.analysis.event_timing import launch_evidence
        self.doc.update(title="甲公司星光07上市", claims=[dict(subject_type="ProductModel",subject="星光07",quote="")])
        for excerpt in ["星光07预计11月1日上市", "星光07于11月9日上市", "2月30日星光07上市",
                        "昨天星光07上市", "11月1日星光07上市。11月2日星光07上市。"]:
            self.doc["excerpt"] = excerpt
            self.assertIsNone(launch_evidence(self.doc, "甲公司", date(2026,11,5)))
