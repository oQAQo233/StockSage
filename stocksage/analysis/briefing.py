"""Group report evidence by article and observed market window, never by inferred cause."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import re

from .fusion_reports import relation_text
from .event_timing import launch_evidence
from .news_event import article_findings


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


def _business_question(title, lead, parties):
    """Describe what to measure, without attributing realized results to news."""
    if re.search("早报|晚报|新闻汇总|一周回顾", title):
        return "", ""
    if re.search("澄清|辟谣|不实|否认", title):
        if re.search("供应|交付|生产|产能|智驾|停产|订单", title):
            return "传言澄清", "若实际供应或交付未受影响，后续公告、生产计划和交付进度应相互吻合。"
        return "", ""
    provisional = bool(re.search("拟|将于|计划|或将|据传|被曝", title))
    if parties:
        name = "与".join(parties.groups())
        if provisional:
            return name+"合作待核实", "若双方正式确认合作，再核对协议范围、执行节点与实际订单。"
        if re.search("车机|智驾|手车|座舱", title+lead):
            return name+"智能化合作", "若合作从协议走向应用，可跟踪上线功能、适配车型数量和用户使用率。"
        return name+"战略合作", "若协议转化为业务，后续应能看到具体项目、订单或交付披露。"
    if (re.search("海外|中东|出海|国际市场", title+lead) and re.search("发布|亮相|首发|上市", title+lead)
            and re.search("车型|轿车|汽车|新车|定金|售价|预售|产品", title+lead)):
        if provisional:
            return "海外发布待核实", "若公司确认发布计划，需核对当地渠道、预售和交付进度。"
        return "海外发布", "若当地渠道能承接需求，可对照海外销量、平均售价和渠道覆盖，检验高端产品的接受度。"
    return "", ""


def briefing(index, value):
    articles, stocks = index["articles"], index["stocks"]
    code, aid = value["code"], value["aid"]
    grouped = defaultdict(list)
    for c in value["claims"]:
        grouped[c["aid"]].append(c)
    sources, events, history, hints = [], {}, [], []
    issuer = stocks[code]["name"] if code else ""
    company = issuer or (stocks[value["codes"][0]]["name"] if len(value["codes"]) == 1 else "")
    dated = defaultdict(list)
    observations = {}
    labels = {}
    windows = defaultdict(list)
    missing = set()
    intraday = False
    findings, hypotheses = [], []

    def cite(key, kind, text, quote, **location):
        doc = articles[key]
        sources.append(dict(title=doc["title"], kind=kind, relation=text,
                            quote=quote if location else quote[:500], href="/reports?aid="+key, **location))
        return f"[{len(sources)}]"

    for item in value["references"]:
        key = item["aid"]
        doc, claims = articles[key], grouped[key]
        title = doc["title"] or "无标题报道"
        published = datetime.fromisoformat(doc["published_at"]).astimezone(timezone(timedelta(hours=8)))
        day = published.date()
        past = _history(claims)
        detail = "；".join(dict.fromkeys(relation_text(c) for c in claims[:3]))
        passages = doc.get("passages", []) if aid else []
        excerpt = " ".join(p["quote"] for p in passages) or doc["excerpt"]
        lead = ""
        for s in re.split(r"(?<=[。！？])", excerpt.removeprefix("# "+title).strip()):
            if not 8 <= len(s.strip()) <= 110:
                continue
            if past:
                if not re.search("近期|近日|日前", s) or not re.search("离职|辞任|辞职", s):
                    continue
            elif not company or company not in s or not re.search("上市|发布|合作|签署|回应|宣布", s):
                continue
            lead = s.strip()
            break
        if passages:
            for passage in passages:
                location = f"{doc['source']} · {published:%Y-%m-%d %H:%M} 北京时间 · 正文第 {passage['paragraph']} 段"
                cite(key, "新闻原文", location, passage["quote"], paragraph=passage["paragraph"])
            ref = "[1]"
            findings, hypotheses = article_findings(doc, passages)
        else:
            quote = past or next((c["quote"] for c in claims if c["quote"]), "")
            ref = cite(key, "新闻图谱", f"发稿 {published:%Y-%m-%d %H:%M} 北京时间 · {len(claims)} 条关系 · {detail}",
                       "\n".join(dict.fromkeys(filter(None, (lead, quote)))) or title)
        launch = launch_evidence(doc, company, day)
        if launch and passages and not any(launch[2] in p["quote"] for p in passages):
            launch = None
        if launch:
            model, occurred, quote = launch
            if passages:
                ref = next((f"[{i}]" for i,p in enumerate(passages,1) if quote in p["quote"]), ref)
            else:
                sources[-1]["quote"] = quote
            dated[model, occurred].append((published, ref, title))
            phase = "后续报道" if day > occurred else "当日报道"
            labels[ref] = f"{model}上市·{phase}"
            metric = ("若定价带动需求，可跟踪订单、销量和交付；若折扣加深，还需结合单车毛利率判断增量质量。"
                      if re.search("车型|轿车|汽车|新车|座驾|SUV", title+excerpt)
                      else "若定价提升竞争力，可跟踪订单、实际销量与产品毛利率是否同步改善。")
            observations.setdefault(model+"上市", metric)
        elif past:
            labels[ref] = "人事消息·历史任职"
            pending = "消息尚待确认。" if re.search("暂无回应|尚未回应|据市场消息|被曝", excerpt+title) else ""
            history.append(f"{day} 报道「{lead or title}」{ref} {pending}履历原文「{past}」{ref} 过往离职不计作当期变动。")
        else:
            named = not code or issuer in title
            # Same-day cooperation stories need the same named parties and a shared action.
            parties = re.search(r"([\w·]+)与([\w·]+?)(?:正式)?(?:达成|签署)战略合作", re.sub(r"\s", "", title))
            event_key = (day, tuple(sorted(parties.groups()))) if parties else (day, title)
            text = lead or title
            label, metric = _business_question(title, lead, parties) if named else ("", "")
            if label == "海外发布":
                products = [c[side] for c in doc["claims"] for side in ("subject","object")
                            if c.get(side+"_type")=="ProductModel" and c[side] in title]
                label = max(products, key=len, default="") + label
            if label == "传言澄清" and re.search("智驾|驾驶", title):
                label = "智驾传言澄清"
            if metric:
                observations[label] = metric
                if len(text)>56:
                    text = title
            labels[ref] = label or (title.split("，")[0][:28] if named else "背景提及")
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
        returns = " | ".join(_percent(changes.get(str(n))) for n in (1, 3, 5))
        by_label = defaultdict(list)
        for _, ref in items:
            by_label[labels[ref]].append(ref)
        label = "、".join(name+" "+"".join(ids) for name, ids in by_label.items())
        if len(items)>1:
            label += f"（{len(items)} 篇共享）"
        if not code:
            label = stocks[symbol]["name"]+" · "+label
        label = label.replace("|", "｜").replace("\n"," ")
        lines.append(f"| {label} | {date} | {window['baseline_date']} | {returns} | {volume} |")

    heading = "**核心结论**　"+value["title"]
    if code:
        if observations:
            heading += "。重点关注" + "、".join(observations) + "。"
        elif ranked:
            heading += "。近期报道涉及「"+ranked[0]["text"]+"」"+"".join(ranked[0]["refs"])+"。"
        bars = stocks[code]["bars"]
        if len(bars)>1:
            heading = heading.rstrip("。") + "。" + value["market"][1]
        moves = [items[0][0]["post_close_change_pct"].get("3") for items in windows.values()]
        valid = [v for v in moves if v is not None]
        if valid:
            heading += (f"{len(valid)} 个可计算的对齐日中，3 日累计下跌 {sum(v<0 for v in valid)} 次，"
                        f"上涨 {sum(v>0 for v in valid)} 次，持平 {valid.count(0)} 次。窗口可能重叠，不能分离单条新闻的影响。")
    else:
        heading += " [1]"
        if value["codes"]:
            heading += "。直接关联 " + "、".join(stocks[k]["name"]+" "+k for k in value["codes"])
    if not lines and code:
        heading = heading.rstrip("。")+"。暂无可对齐的直接证券行情。"
    facts = [heading]
    if code:
        facts.extend(value["market"][:min(1,len(bars))])
        if not bars:
            facts.append("本快照未覆盖该证券行情。")
        if not value["references"]:
            facts.append("本快照没有直接匹配该证券的新闻。")
    elif articles[aid]["duplicate_of"]:
        facts.append("重复稿，不重复计入个股报告。")
    elif not history and not dated and findings:
        facts.append("**报道与确认程度**\n" + "\n".join(findings))
    if dated or history or (code and any(e["named"] for e in ranked)):
        facts.append("**重要事件与报道**　日期默认指北京时间发稿日。未列明的发生日、首次披露时间均未核实。")
    for (model, occurred), reports in dated.items():
        rows = [f"**{model}上市**　报道所述发生日 {occurred}，首次公开披露时间未核实。"]
        for published, ref, title in sorted(reports):
            phase = "后续报道" if published.date() > occurred else "当日报道"
            rows.append(f"- {published:%Y-%m-%d %H:%M} {phase} · {title} {ref}")
        facts.append("\n".join(rows))
    if code:
        for event in (ranked if observations else ranked[1:]):
            if event["named"]:
                facts.append(f"- {event['day']} · {event['text']} " + "".join(event["refs"]))
    if history:
        facts.extend(history)
    if lines:
        facts.append("**事件与行情对照**　按发稿后首个可见收盘日对齐，后续报道窗口不能代表首次披露反应。")
        facts.append("\n".join(["| 报道与证据 | 对齐日 | 基准日 | 1 日 | 3 日 | 5 日 | 量比 |",
                                "|---|---|---|---:|---:|---:|---:|", *lines]))
        facts.append("相对前一收盘计算未复权累计变化，按有观测的日线计数。量比为对齐日成交量除以前五根日线均量。")
        if intraday:
            facts.append("盘中发布的报道包含当日发布前的交易。")
    if missing:
        facts.append("部分报道缺少可用行情窗口：" + "、".join(sorted(missing)))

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
        facts.append("当前目录没有直接匹配证券，未附个股行情。")
    facts.extend(hypotheses)
    if observations:
        facts.append("**经营假设与后续验证**　以下指标尚未核实。")
        for label, metric in observations.items():
            facts.append(f"- {label} · {metric}")
    if lines:
        facts.append("缺少行业基准与财报，不能据此判定超额收益、股价成因或盈利变化。")
    if aid and sources and sources[0].get("paragraph"):
        sources[0]["has_operating_context"] = bool(hypotheses or observations)
    return facts, sources
