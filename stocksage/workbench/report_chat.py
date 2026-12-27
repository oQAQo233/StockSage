"""Retrieve bounded report facts and cited relations for the workbench assistant."""
import json
import re
from urllib.parse import urlencode

from ..analysis.fusion_reports import report, relation_text
from ..analysis.graph_query import find_path
from ..analysis.briefing import briefing


def wants_briefing(question):
    return (not question.startswith("全图检索") and "路径" not in question
            and bool(re.search("分析|金融事件|经营风险|行情|报告|股价|涨跌|成交|量比|表现|影响|离职|履历|任职|首次披露|首次公开|上市时间|何时上市|什么时候上市|经营假设|跟踪指标", question)))


def supported_format(text, refs):
    """Structural guard only. It cannot determine semantic entailment."""
    if not text or len(text) > 420 or not text.endswith(("。", "！", "？")):
        return False
    for sentence in re.split(r"[。！？\n]", text):
        if not sentence.strip():
            continue
        ids = re.findall(r"\[(\d+)\]", sentence)
        if not ids or any(not 1 <= int(i) <= len(refs) for i in ids):
            return False
        # Financial numbers are rendered directly by the calculation layer.
        if re.search(r"\d|[%％]", re.sub(r"\[\d+\]", "", sentence)):
            return False
    return True


def article_interpretation(text, refs):
    """Verify the premise against the actual passage. Inferences remain explicitly tentative."""
    try:
        value = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(value, dict) or set(value) != {"source","premise","hypothesis","risk","metric"}:
        return None
    source = value["source"]
    if type(source) is not int or not 1 <= source <= len(refs):
        return None
    ref = refs[source-1]
    premise = value["premise"]
    if (not ref.get("paragraph") or not isinstance(premise, str) or not 8 <= len(premise) <= 160
            or premise not in ref["quote"]):
        return None
    for key in ("hypothesis","risk","metric"):
        part = value[key]
        if (not isinstance(part, str) or not 4 <= len(part) <= 100
                or re.search(r"[\d%％\[\]\n<>]|已实现|已降低|已提升|已全面|已经|必然|确定会|买入|卖出", part)):
            return None
    if not all(value[k].startswith(("若","如果")) for k in ("hypothesis","risk")):
        return None
    return (f"**模型补充 · 待验证**　仅据原文第 {ref['paragraph']} 段提出问题 [{source}]，以下为推断。\n\n"
            f"- 经营假设　{value['hypothesis']}\n- 反向风险　{value['risk']}\n- 建议跟踪　{value['metric']}")


def search_graph(index, term):
    """Search the full corpus without attributing every mention to its issuers."""
    facts, refs, codes = [], [], set()
    needle = term.casefold()
    total = 0
    for aid, doc in index["articles"].items():
        if doc["duplicate_of"]:
            continue
        hits = [c for c in doc["claims"] if any(needle in c[k].casefold() for k in ("subject","object"))]
        if not hits and not any(needle in t.casefold() for t in [doc["title"] or "", *doc["technology_topics"]]):
            continue
        total += 1
        bound = {code for c in hits for values in c["securities"].values() for code in values}
        codes.update(bound)
        if len(refs) >= 6:
            continue
        claim = next((c for c in hits if c["securities"]), next(iter(hits), None))
        text = relation_text(claim) if claim else doc["title"]
        refs.append(dict(title=doc["title"], relation=text, kind="全图检索",
                         quote=claim["quote"][:360] if claim else doc["excerpt"],
                         href="/reports?"+urlencode(dict(aid=aid))))
        facts.append(f"{text} [{len(refs)}]")
    names = "、".join(index["stocks"][c]["name"]+" "+c for c in sorted(codes))
    return [f"“{term}”命中 {total} 篇去重报道，最多列出 6 篇。",
            "命中关系中直接匹配的证券：" + (names or "未找到"),
            "同名提及不代表同一实体，关联不能证明股价因果。", *facts], refs


def retrieve_report(index, ctx, question):
    search = re.fullmatch(r"全图检索[：:\s]+(.{1,80})", question)
    if search:
        return search_graph(index, search[1].strip())
    articles = index["articles"]
    stocks = index["stocks"]
    aid, code = ctx.get("aid"), ctx.get("code")
    # A full article ID or security code explicitly changes the question's focus.
    for token in re.findall(r"[0-9a-fA-F]{16,64}|[0-9]{6}\.[a-zA-Z]{2}", question):
        if token.lower() in articles:
            aid, code = token.lower(), None
        elif token.upper() in stocks:
            code, aid = token.upper(), None
    value = report(index, aid=aid, code=code)
    if wants_briefing(question):
        return briefing(index, value)
    facts = [value["title"], *value["overview"]]
    if value["codes"]:
        facts.append("直接证券：" + "、".join(stocks[k]["name"]+" "+k for k in value["codes"]))
    if re.search("行情|收盘|股价|成交|量比|变化|涨跌|表现|分析|报告", question):
        facts.extend(value["market"][:6] or ["没有可展示的直接证券行情。"])
    if re.search("财报|财务|利润|营收|估值", question):
        facts.append("当前数据没有财报指标。")
    refs = []
    def cite(article_id, relation, quote):
        article = articles[article_id]
        refs.append(dict(title=article["title"], relation=relation, quote=quote[:360],
                         kind="新闻图谱", href="/reports?"+urlencode(dict(aid=article_id))))

    if re.search("关联|股票|路径|影响|间接|分析", question):
        for path in value["paths"][:2]:
            src = articles[path["source_aid"]]
            c = next(c for c in src["claims"] if c["triple_id"] == path["triple_id"])
            cite(path["aid"], "相关报道提及 " + path["term"], path["quote"])
            cite(path["source_aid"], relation_text(c), c["quote"])
            facts.append(f"间接候选，待核查：{path['text']} [{len(refs)-1}][{len(refs)}]")
    claims = value["claims"]
    if "路径" in question or "关系" in question:
        for item in value["references"]:
            local = articles[item["aid"]]["claims"]
            names = {c[k] for c in local for k in ("subject","object") if len(c[k]) >= 2 and c[k] in question}
            names = sorted((n for n in names if not any(n != m and n in m for m in names)), key=question.index)
            if len(names) == 2:
                path = find_path(local, *names)
                if path:
                    facts.append("同篇图谱路径（按连通性查找，保留每条原始方向）")
                    for c in path:
                        cite(item["aid"], relation_text(c), c["quote"])
                        facts.append(f"{relation_text(c)} [{len(refs)}]")
                    claims = []
                    break
        else:
            if "路径" in question:
                facts.append("未找到两个指定实体间三跳以内的同篇路径。")
    def relevance(c):
        return sum(len(c[k]) for k in ("subject", "object", "predicate") if c[k] in question)
    for c in sorted(claims, key=relevance, reverse=True)[:max(0, 6-len(refs))]:
        cite(c["aid"], c["text"], c["quote"])
        facts.append(f"{c['text']} [{len(refs)}]")
    if not refs and aid:
        cite(aid, "报道摘要", articles[aid]["excerpt"])
        facts.append("可核对新闻原文 [1]。")
    facts.append(value["gaps"][-1])
    return facts, refs
