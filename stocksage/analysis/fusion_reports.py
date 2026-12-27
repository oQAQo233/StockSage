"""Evidence-backed workbench queries over one immutable linking snapshot."""
import re

from ..domain import utc


def evidence_passages(paragraphs, title, budget=2400):
    """Keep source numbering and complete passages. Prioritize status over boilerplate."""
    items = []
    seen = set()
    for n, line in enumerate(paragraphs, 1):
        line = line.strip()
        if line.startswith(("海量资讯、精准解读", "责任编辑：", "## VIP课程推荐")):
            break
        if not line or line.lstrip("# ").strip() == title:
            continue
        parts = [line] if len(line)<=600 else re.split(r"(?<=[。！？])", line)
        for part in parts:
            if not part or part in seen or len(part)>budget:
                continue
            seen.add(part)
            score = 5 if not items else 0
            if re.search("截至发稿|尚未回应|未回复|官方确认|公司回应|否认|澄清", part):
                score += 6
            if re.search("试点|试行|范围|部门|可能|目前|正式实施|计划", part):
                score += 3
            if re.search(r"\d+月\d+日|此前|宣布|消息称", part):
                score += 1
            items.append((score, n, part))
    selected = []
    for i, (_, n, part) in sorted(enumerate(items), key=lambda x:-x[1][0]):
        if len(part) <= budget:
            selected.append((i,n,part))
            budget -= len(part)
    return [dict(paragraph=n, quote=part) for _, n, part in sorted(selected)]


def index_graph(export, graph, names, bars):
    articles = {}
    definitions = {s["sense_id"]: {k:s[k] for k in ("label","definition") if s.get(k)}
                   for s in graph.get("entity_sense", [])}
    senses = {}
    for item in graph.get("triple_sense", []):
        sid = item["sense_id"]
        senses.setdefault(item["triple_id"], {})[item["role"]] = dict(id=sid, **definitions.get(sid, {}))
    stocks = {code: dict(code=code, name=name, articles=[], indirect=[], bars=sorted(bars.get(code, [])))
              for code, name in names.items()}
    for doc in sorted(export["documents"], key=lambda d: d["published_at"] or "", reverse=True):
        if not doc["published_at"] or utc(doc["published_at"]) > utc(export["as_of"]):
            continue
        aid = doc["article_id"]
        paragraphs = re.findall(r"[^\n]+", graph["bodies"].get(aid, ""))
        claims = []
        for claim in doc["claims"]:
            mapping = graph["remap"]["relations"][claim["triple_id"]]
            paragraph = next(iter(claim["paragraphs"]), None)
            claims.append(dict(**claim, source=mapping.get("source"), target=mapping.get("target"),
                               quote=paragraphs[paragraph-1] if paragraph else ""))
        hints = []
        for path in doc["indirect_candidates"]:
            term = path["term"].casefold()
            quote = next((line for line in [doc["title"] or "", *paragraphs] if term in line.casefold()), "")
            hints.append(dict(path, quote=quote))
        articles[aid] = {**doc, "claims": claims, "body": graph["bodies"].get(aid,""),
                         "excerpt": " ".join(paragraphs)[:360],
                         "passages": evidence_passages(paragraphs, doc["title"]),
                         "indirect_candidates": hints}
        if doc["duplicate_of"]:
            continue
        for code in doc["windows"]:
            stocks[code]["articles"].append(aid)
        for code in {c for path in doc["indirect_candidates"] for c in path["ts_codes"]}:
            stocks[code]["indirect"].append(aid)
    return dict(articles=articles, stocks=stocks, as_of=export["as_of"], run_id=export["run_id"],
                senses=senses, remap=graph["remap"],
                snapshot_hash=export["snapshot_hash"])


def catalog(index):
    stocks = sorted(index["stocks"].values(), key=lambda s: (-len(s["articles"]), s["code"]))
    return dict(stocks=[dict(code=s["code"], name=s["name"], count=len(s["articles"])) for s in stocks],
                articles=[dict(aid=aid, title=a["title"], date=a["published_at"][:10],
                               entities=sorted({c[k] for c in a["claims"] for k in ("subject", "object")}),
                               topics=a["technology_topics"], codes=list(a["windows"]), duplicate=a["duplicate_of"])
                          for aid, a in index["articles"].items()])


def relation_text(c):
    raw = f"{c['subject']} → {c['predicate']} → {c['object']}"
    if c.get("source") and c.get("target"):
        return f"{raw} ｜ 映射 {c['source']} → {c['relation_class']} → {c['target']}"
    if c.get("subject_role"):
        return f"{raw} ｜ {c['relation_class']} · 主语 {c['subject_role']} / 宾语 {c['object_role']}"
    return raw


def market_text(window):
    if not window.get("anchor_date"):
        return "缺少可对齐行情"
    changes = window["post_close_change_pct"]
    values = "，".join(f"{n} 根 {v:+.2f}%" if v is not None else f"{n} 根缺失" for n, v in changes.items())
    ratio = window["anchor_volume_ratio_to_prior_5"]
    volume = f"成交量为前五根均量的 {ratio:.2f} 倍" if ratio is not None else "量比缺失"
    return f"{window['anchor_date']} 起，较 {window['baseline_date']} 收盘，{values}，{volume}"


def report(index, *, code=None, aid=None):
    if bool(code) == bool(aid):
        raise ValueError("Specify exactly one stock or article")
    stocks, articles = index["stocks"], index["articles"]
    stock = stocks[code] if code else None
    docs = [articles[i] for i in stock["articles"]] if stock else [articles[aid]]
    title = f"{stock['name']} · {code}" if stock else docs[0]["title"]
    overview, market, paths, gaps, claims, references = [], [], [], [], [], []
    if stock:
        bars = stock["bars"]
        overview.append(f"直接关联 {len(docs)} 篇，间接候选 {len(stock['indirect'])} 篇。")
        if bars:
            date, last, volume = bars[-1]
            market.append(f"{date} 收盘 {last:.2f} 元，成交量 {volume:,.0f} 股。")
            if len(bars) > 1:
                market.append(f"{bars[0][0]} 至 {date} 共 {len(bars)} 根未复权日线，区间变化 {(last/bars[0][1]-1)*100:+.2f}%。")
        else:
            gaps.append("本快照未覆盖该证券行情。")
        if not docs:
            gaps.append("本快照没有直接匹配该证券的新闻。")
    else:
        doc = docs[0]
        overview.extend([f"{doc['published_at']} · {doc['source']}", doc["excerpt"]])
        if doc["duplicate_of"]:
            gaps.append(f"重复报道，原稿 {doc['duplicate_of']}，不重复计入个股报告。")
        if not doc["windows"]:
            gaps.append("没有直接证券匹配，未归入个股行情。")
        if not doc["claims"]:
            gaps.append("本篇无三元组，仅提供文本与主题。")
        for key, label in [("name_candidates", "全称或代码待查"), ("ambiguous_names", "简称有歧义")]:
            if doc[key]:
                gaps.append(label + " · " + "、".join(x["name"] for x in doc[key]))
    topics = sorted({t for a in docs for t in a["technology_topics"]})
    if topics:
        overview.append("报道涉及 " + "、".join(topics))
    for a in docs:
        ident = a["article_id"]
        references.append(dict(aid=ident, title=a["title"], date=a["published_at"][:10], url=a["url"]))
        for symbol, window in a["windows"].items():
            if not code or symbol == code:
                market.append(f"{stocks[symbol]['name']} {symbol} · {market_text(window)} [{ident}]")
        for c in a["claims"]:
            if code and not any(code in codes for codes in c["securities"].values()):
                continue
            claims.append(dict(c, aid=ident, text=relation_text(c)))
    claims.sort(key=lambda c: (not c["securities"], c["disposition"] != "action"))
    actions = [c for c in claims if c["disposition"] == "action"]
    overview.append(f"共 {len(claims)} 条抽取关系，其中 {len(actions)} 条动作，尚未逐条复核。")
    for a in ([articles[i] for i in stock["indirect"]] if stock else docs):
        for path in a["indirect_candidates"]:
            src = path["source"]
            for symbol in path["ts_codes"]:
                if code and symbol != code:
                    continue
                paths.append(dict(aid=a["article_id"], source_aid=src["article_id"], code=symbol,
                                  triple_id=src["triple_id"], term=path["term"], quote=path.get("quote",""),
                                  text=f"{a['title']} → 提及 {path['term']} ← {src['predicate']} ← {src['issuer']} ({symbol})"))
    gaps.append("未接入财报。共现、候选路径和同期涨跌不能证明业务关系或因果。")
    return dict(title=title, code=code, aid=aid, overview=overview, market=market, paths=paths,
                claims=claims, references=references, gaps=gaps, topics=topics,
                codes=[code] if stock else list(docs[0]["windows"]), as_of=index["as_of"],
                run_id=index["run_id"], snapshot_hash=index["snapshot_hash"])


def markdown(value):
    def plain(text):
        return re.sub(r"([\\*_\[\]<>#\x60])", r"\\\1", " ".join(text.splitlines()))
    lines = ["# " + plain(value["title"]), "", "数据截止 " + value["as_of"]]
    for name, rows in [
        ("概览", value["overview"]), ("行情观察", value["market"]),
        ("间接线索 · 待核查", [f"{p['text']} [{p['aid']} / {p['source_aid']} / {p['triple_id']}]" for p in value["paths"]]),
        ("图谱关系", [f"{c['text']} [{c['aid']} / {c['triple_id']}] {c['quote']}" for c in value["claims"]]),
        ("数据边界", value["gaps"]),
        ("新闻来源", [f"{r['date']} {r['title']} [{r['aid']}] {r['url'] or ''}" for r in value["references"]]),
    ]:
        if rows:
            lines.extend(["", "## " + name, ""] + ["- " + plain(row) for row in rows])
    return "\n".join(lines + ["", "图谱批次 " + value["run_id"], "快照 " + value["snapshot_hash"], ""])
