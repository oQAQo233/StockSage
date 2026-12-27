"""Article-specific evidence and conditional operating questions, independent of ticker coverage."""
import re


def article_findings(doc, passages):
    """References follow the source paragraph order used by the briefing."""
    sentences = [(i, s.strip()) for i, p in enumerate(passages, 1)
                 for s in re.split(r"(?<=[。！？])", p["quote"]) if s.strip()]
    title = doc["title"] or ""
    facts = []
    used = set()

    def locate(pattern):
        return next(((i,s) for i,s in sentences if re.search(pattern,s)), (None,""))

    def note(label, i, text):
        if i and text and text not in used:
            facts.append(f"- {label}　{text} [{i}]")
            used.add(text)

    # A response to the report is distinct from a claim made by an unnamed source.
    pending, _ = locate("未得到回复|暂无回应|尚未回应|未予回复|未作回应|未回复|尚未回复|未获回应")
    denied, denial = locate("(?:公司|官方|发言人).{0,12}(?:否认|辟谣|回应称.{0,8}不实)")
    confirmed, statement = locate("(?:公司|官方|发言人)(?:已|正式|公开)?(?:确认|公告称|证实)")
    if re.search("未经|尚未|等待|待.{0,8}确认|能否|是否", statement):
        confirmed = None
    rumor, _ = locate("消息称|知情人士|据传|被曝")
    unverified = pending or rumor or re.search("被曝|传闻|网传|据传", title)
    if denied:
        note("报道所载否认", denied, denial)
    elif pending:
        note("消息状态", pending, "截至发稿未获回应，以下进展为报道说法，尚待核实。")
    elif confirmed:
        note("报道所引确认", confirmed, statement)
    elif unverified:
        note("消息状态", rumor or 1, "报道转述消息，尚无足够证据确认。")

    plan, proposal = locate("拟于|计划于|拟推行|计划推行|拟实施|计划实施")
    scope, progress = locate("此前已.{0,12}试点|局部试点|部分团队试行|已在.{0,20}试行")
    coverage, units = locate("已有.{0,12}部门|部门响应")
    org = bool(re.search("产研融合|组织架构调整|跨职能协作|组织重组|研发流程改革", title))
    financing = "融资" in title and re.search("轮融资|完成.{0,15}融资|获.{0,15}融资",title)
    if not denied:
        note("计划", plan, proposal)
        note("报道所述进度", scope, progress)
        note("报道所述范围", coverage, units)
        if org:
            owner, _ = locate("直接负责人制|项目负责人牵头")
            if owner:
                note("协作方式", owner, "报道将这一安排描述为由项目负责人牵头的跨职能协作。")
            delivery, condition = locate("AI.{0,30}独立交付|独立交付.{0,20}AI")
            note("交付条件", delivery, condition)
            possible, scenario = locate("绩效.{0,40}可能|可能.{0,40}绩效")
            if possible:
                note("可能情形", possible, "文中把跨职能绩效考核列为可能安排，不能认定已实际执行。")
        if not scope and not coverage and not plan and not confirmed:
            i, lead = next(((i,s) for i,s in sentences if 8 <= len(s) <= 140 and s != title), (None,""))
            if not facts or (unverified and not org):
                note("报道内容", i, lead)
    if not facts:
        facts.append("正文中没有足够的可定位信息，暂不判断实施进度。")

    hypotheses = []
    if org and not denied and (scope or plan or confirmed or re.search("推行|推动|推广|宣布", title)):
        hypotheses = [
            "**经营影响假设**　若团队能减少需求交接和等待，交付周期可能缩短。现有报道不足以证明成本已下降或效率已提升。",
            "**反向风险**　若跨专业考核缺少统一标准，或独立交付绕过质量复核，返工可能抵消节省的时间。",
            "**如何验证**　先核对实际试点部门和上线时间，再对比试点前后与未试点团队同类需求的交付周期、返工率和上线后缺陷率。"
        ]
    elif financing and not denied:
        hypotheses = [
            "**经营影响假设**　若资金按计划到账，可增加研发或扩产的资金缓冲。融资金额不计作营业收入。",
            "**反向风险**　若资金消耗快于项目进展，仍可能需要追加融资。股权融资还可能稀释原有股东权益。",
            "**如何验证**　核对融资工具、实际到账额与用途，再观察现金消耗速度、研发里程碑及后续订单。"
        ]
    return facts, hypotheses
