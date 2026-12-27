"""Group report evidence by article and observed market window, never by inferred cause."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import re

from .fusion_reports import relation_text
from .event_timing import launch_evidence


def _sentence(text, term):
    return next((s.strip() for s in re.split(r"(?<=[。！？])", text) if term in s), "")


def _history(claims):
    for c in claims:
        if c["predicate"] not in {"离职", "离开", "辞职", "辞任", "曾任职于"}:
            continue
        sentence = _sentence(c["quote"], c["predicate"])
        if c["object"] in sentence and re.search("此前|早年|曾任|上半年|去年|早期|先后", sentence):
            return sentence
    return ""


def _percent(value):
    return "缺失" if value is None else f"{value:+.2f}%"


def briefing(index, value):
    articles, stocks = index["articles"], index["stocks"]
    code, aid = value["code"], value["aid"]
    grouped = defaultdict(list)
    for c in value["claims"]:
        grouped[c["aid"]].append(c)
    sources, events, history, hints = [], {}, [], []
    issuer = stocks[code]["name"] if code else ""
    dated = defaultdict(list)
    windows = defaultdict(list)
    missing = set()
    intraday = False

    def cite(key, kind, text, quote):
        doc = articles[key]
        sources.append(dict(title=doc["title"], kind=kind, relation=text, quote=quote[:500],
                            href="/reports?aid="+key))
        return f"[{len(sources)}]"

    for item in value["references"]:
        key = item["aid"]
        doc, claims = articles[key], grouped[key]
        title = doc["title"] or "无标题报道"
        published = datetime.fromisoformat(doc["published_at"]).astimezone(timezone(timedelta(hours=8)))
        day = published.date()
        past = _history(claims)
        detail = "；".join(dict.fromkeys(relation_text(c) for c in claims[:3]))
        excerpt = doc["excerpt"]
        lead = ""
        for s in re.split(r"(?<=[。！？])", excerpt.removeprefix("# "+title).strip()):
            if not 8 <= len(s.strip()) <= 110:
                continue
            if past:
                if not re.search("近期|近日|日前", s) or not re.search("离职|辞任|辞职", s):
                    continue
            elif issuer not in s or not re.search("上市|发布|合作|签署|回应|宣布", s):
                continue
            lead = s.strip()
            break
        ref = cite(key, "新闻图谱", f"发稿 {published:%Y-%m-%d %H:%M} 北京时间 · {len(claims)} 条关系 · {detail}",
                   (lead or excerpt[:220]) + "\n" + (past or next((c["quote"] for c in claims if c["quote"]), "")))
        company = issuer or (stocks[value["codes"][0]]["name"] if len(value["codes"]) == 1 else "")
        launch = launch_evidence(doc, company, day)
        if launch:
            model, occurred, quote = launch
            sources[-1]["quote"] = quote
            dated[model, occurred].append((published, ref, title))
        elif past:
            pending = "消息尚待确认。" if re.search("暂无回应|尚未回应|据市场消息|被曝", excerpt+title) else ""
            history.append(f"{day} 报道「{lead or title}」{ref} {pending}履历原文「{past}」{ref} 过往离职不计作当期变动。")
        else:
            named = not code or issuer in title
            # Same-day cooperation stories need the same named parties and a shared action.
            parties = re.search(r"([\w·]+)与([\w·]+?)(?:正式)?(?:达成|签署)战略合作", re.sub(r"\s", "", title))
            event_key = (day, tuple(sorted(parties.groups()))) if parties else (day, title)
            text = lead or title
            if not named and not lead:
                sentences = (_sentence(c["quote"], issuer) for c in claims)
                text = next((s for s in sentences if 0 < len(s) <= 100), "")
                if text:
                    sources[-1]["quote"] = text
                text = "背景提及 · " + (text or title)
            event = events.setdefault(event_key, dict(named=named, day=day, text=text, refs=[]))
            event["refs"].append(ref)
        for symbol, window in doc["windows"].items():
            if code and symbol != code:
                continue
            if not window.get("anchor_date"):
                missing.add(symbol)
                continue
            intraday |= "intraday_publication_pre_news_activity_included" in window.get("gaps", [])
            windows[symbol, window["anchor_date"]].append((window, ref))

    ranked = sorted(events.values(), key=lambda row: not row["named"])
    lines = []
    for (symbol, date), items in sorted(windows.items(), key=lambda x:x[0][1], reverse=True):
        window = items[0][0]
        changes = window["post_close_change_pct"]
        ratio = window.get("anchor_volume_ratio_to_prior_5")
        volume = "缺失" if ratio is None else f"{ratio:.2f} 倍"
        returns = " / ".join(_percent(changes.get(str(n))) for n in (1, 3, 5))
        refs = "".join(ref for _, ref in items)
        lines.append(f"{stocks[symbol]['name']} {date}（基准 {window['baseline_date']}）{returns}，量比 {volume} {refs}")

    heading = value["title"]
    if dated:
        heading += "。报道涉及" + "、".join(dict.fromkeys(model+"上市" for model, _ in dated))
    elif ranked and code:
        first = ranked[0]
        heading += f"。{first['day']} 报道「{first['text']}」" + "".join(first["refs"])
    if not code and value["codes"]:
        heading += "。直接关联 " + "、".join(stocks[k]["name"]+" "+k for k in value["codes"])
    if not code:
        heading += " [1]"
    if lines:
        heading += "。最近对齐行情（1/3/5 个观测交易日）为 " + lines[0]
    else:
        heading += "。暂无可对齐的直接证券行情。"
    facts = [heading]
    if code:
        bars = stocks[code]["bars"]
        facts.extend(value["market"][:min(2,len(bars))])
        if not bars:
            facts.append("本快照未覆盖该证券行情。")
        if not value["references"]:
            facts.append("本快照没有直接匹配该证券的新闻。")
    elif articles[aid]["duplicate_of"]:
        facts.append("重复稿，不重复计入个股报告。")
    elif not history and not dated:
        facts.append("**原文摘录**　" + (articles[aid]["excerpt"] or "暂无正文") + " [1]")
    for (model, occurred), reports in dated.items():
        rows = [f"**{model}上市**　报道所述发生日 {occurred}，首次公开披露时间未核实。"]
        for published, ref, title in sorted(reports):
            phase = "后续报道" if published.date() > occurred else "当日报道"
            rows.append(f"- {published:%Y-%m-%d %H:%M} {phase} · {title} {ref}")
        facts.append("\n".join(rows))
    if lines:
        facts.append("**报道与行情**　按北京时间发布后首个可见收盘日对齐，以前一收盘为基准。依次列未复权 1/3/5 日累计变化，量比为当日成交量相对前五日均量。")
        facts.extend("- " + line for line in lines[1:])
        if intraday:
            facts.append("盘中发布的报道包含当日发布前的交易。")
    if missing:
        facts.append("部分报道缺少可用行情窗口：" + "、".join(sorted(missing)))
    start = 0 if dated else 1
    if len(ranked)>start:
        facts.append("**其他报道**　日期为发稿日，同一事项的多篇报道不视为独立印证。")
        for event in ranked[start:]:
            facts.append(f"- {event['day']} · {event['text']} " + "".join(event["refs"]))
    if history:
        facts.extend(["**履历与当期消息**", *history])

    for path in value["paths"][:3]:
        term = path["term"]
        src = articles[path["source_aid"]]
        c = next(c for c in src["claims"] if c["triple_id"] == path["triple_id"])
        quote = _sentence(path["quote"], term)
        first = cite(path["aid"], "间接报道", "提及 "+term, path["quote"])
        second = cite(path["source_aid"], "关联来源", "待核查 · "+relation_text(c), c["quote"])
        evidence = f"「{quote}」" if quote else "缺少可定位原句"
        if quote and re.search("搭载|配备|采用", quote) and not re.search("未|不|传闻|否认|拟|或将", quote):
            evidence += " 支持产品应用线索。"
        hints.append(f"- {stocks[path['code']]['name']} · {term} {first}{second}　{evidence}")
    if hints:
        facts.extend(["**间接线索**　仅由同名技术或产品连接，不能据此确认供应、研发归属或新增订单。", *hints])
    if not code and not value["codes"]:
        facts.append("该文没有直接匹配证券。")
    if lines:
        moves = [items[0][0]["post_close_change_pct"].get("3") for items in windows.values()]
        valid = [v for v in moves if v is not None]
        if code and valid:
            facts.append(f"**综合观察**　{len(valid)} 个可计算的对齐日中，3 日累计下跌 {sum(v<0 for v in valid)} 次，上涨 {sum(v>0 for v in valid)} 次。同日只计一次，窗口可能重叠。")
    facts.append("缺少行业基准与财报，不能据此判定超额收益、股价成因或盈利变化。")
    return facts, sources
