"""Offline, article-first topic retrieval. Evidence paths are not issuer decisions."""
from collections import Counter, defaultdict
import re

from stocksage.analysis.topics import TOPICS, keyword_hits
from stocksage.domain import utc


# Extend the existing topic dictionary locally. A broad healthcare or financing
# hit alone is insufficient to mark a story as a technology lead.
EXTRA = {
    "人工智能": "算力中心 数据中心 机器学习 深度学习 多模态 AI眼镜",
    "算力与半导体": "光刻 光模块 光互连 硅光 存储器 光芯片",
    "智能汽车": "车机 手车互联 飞行汽车 智能座舱",
    "新能源": "锂电池 固态电池 刀片电池 燃料电池",
    "通信网络": "网络切片 卫星互联网 光通信",
    "航空航天": "火箭 无人机",
    "数字技术": "互联网 云计算 网络安全 区块链 数据要素 操作系统 软件开发",
    "智能终端": "智能手机 智能终端 智能眼镜 可穿戴 手机芯片 智能手表",
    "生物医药与医疗技术": "创新药 医疗器械 基因测序 生物技术 医疗机器人 数字病理",
    "先进材料与制造": "超硬材料 金刚石 散热材料 单晶 3D打印 增材制造 智能制造",
    "前沿科学": "量子 超导 核聚变 可控聚变",
}
TERMS = {name: (TOPICS.get(name, "") + " " + EXTRA.get(name, "")).split()
         for name in dict.fromkeys([*TOPICS, *EXTRA])}
TECH = set(TERMS) - {"投融资", "医疗健康"}
TOPIC_WORDS = {term for topic in TECH for term in TERMS[topic]}


def article_topics(title, body):
    # Retain the first literal hit per term and source for reproducible inspection.
    fields = [("title", 0, title), *(("body", i, text) for i, text in
                                    enumerate(re.findall(r"[^\n]+", body), 1))]
    topics = {}
    hits_by_source = {}
    for source, text in (("title", title), ("body", body)):
        hits_by_source[source] = set(keyword_hits({t for terms in TERMS.values() for t in terms}, text))
    for topic, terms in TERMS.items():
        hits = []
        for source, found in hits_by_source.items():
            for term in terms:
                if term not in found:
                    continue
                paragraph = next(i for kind, i, part in fields if kind == source and keyword_hits([term], part))
                hits.append(dict(term=term, source=source, paragraph=paragraph))
        if hits:
            topics[topic] = hits
    return topics


def annotate_scope(documents, graph, catalog, cutoff):
    """Index direct issuer actions first, then retrieve older matching technical objects."""
    names = defaultdict(set)
    short_names = set()
    for stock in catalog["security"]:
        short_names.add(stock["security_name"])
        for name in (stock["ts_code"], stock["security_name"], (stock.get("source_fields") or {}).get("fullname")):
            if name:
                names[name].add(stock["ts_code"])
    prefixes = defaultdict(list)
    for name in names:
        prefixes[name[:2]].append(name)
    single = [n for n in names if len(n) == 1]
    anchors = defaultdict(list)
    for doc in documents:
        aid = doc["article_id"]
        body = graph["bodies"].get(aid, "")
        title = doc["title"] or ""
        doc["topics"] = article_topics(title, body)
        doc["technology_topics"] = sorted(TECH.intersection(doc["topics"]))
        direct = set(doc["windows"])
        doc["name_candidates"] = []
        doc["ambiguous_names"] = []
        text = title + "\n" + body
        candidates = set(single)
        for i in range(len(text)-1):
            candidates.update(prefixes.get(text[i:i+2], ()))
        for name in sorted(candidates):
            if name not in title and name not in body:
                continue
            codes = names[name]
            if codes - direct:
                key = "ambiguous_names" if name in short_names else "name_candidates"
                doc[key].append(dict(name=name, ts_codes=sorted(codes - direct)))
        if doc["duplicate_of"] or not doc["published_at"] or utc(doc["published_at"]) > cutoff:
            continue
        for claim in doc["claims"]:
            codes = claim["securities"].get("subject")
            if not codes or claim["reverse"] or claim["disposition"] != "action" or not claim["paragraphs"]:
                continue
            if claim["object_type"] not in {"DefinedTerm", "Product", "ProductModel", "SoftwareApplication", "Service"}:
                continue
            term = claim["object"]
            if not any(keyword_hits(TERMS[topic], term) for topic in doc["technology_topics"]):
                continue
            anchors[term].append(dict(article_id=aid, published_at=doc["published_at"],
                                      triple_id=claim["triple_id"], ts_codes=codes, issuer=claim["subject"],
                                      predicate=claim["predicate"], paragraph=claim["paragraphs"][0]))
    totals: Counter[str] = Counter()
    by_topic: Counter[str] = Counter()
    for doc in documents:
        aid = doc["article_id"]
        doc["indirect_candidates"] = []
        doc["topic_neighbors"] = []
        if doc["duplicate_of"]:
            totals["duplicate"] += 1
            continue
        if not doc["published_at"] or utc(doc["published_at"]) > cutoff:
            totals["outside_cutoff"] += 1
            continue
        totals["unique_articles"] += 1
        by_topic.update(doc["technology_topics"])
        if doc["technology_topics"]:
            totals["technology_hits"] += 1
        if not doc["claims"]:
            totals["no_triples"] += 1
        text = (doc["title"] or "") + "\n" + graph["bodies"].get(aid, "")
        for term in keyword_hits(anchors, text):
            for source in anchors[term]:
                if utc(source["published_at"]) >= utc(doc["published_at"]):
                    continue
                codes = sorted(set(source["ts_codes"]) - doc["windows"].keys())
                if codes:
                    key = "topic_neighbors" if term in TOPIC_WORDS else "indirect_candidates"
                    doc[key].append(dict(term=term, ts_codes=codes, source=source))
        if doc["windows"]:
            totals["direct_articles"] += 1
        for key in ("name_candidates", "ambiguous_names", "indirect_candidates", "topic_neighbors"):
            if doc[key]:
                totals[key] += 1
        if not (doc["windows"] or doc["name_candidates"] or doc["indirect_candidates"]):
            totals["no_security_path"] += 1
    return dict(totals), dict(by_topic)


def render_scope(result):
    counts = result["counts"]
    lines = ["# 全量新闻与科技主题索引", "",
             f"共 {counts['articles']} 篇，去重且截至快照可用 {counts.get('unique_articles', 0)} 篇，"
             f"科技词命中 {counts.get('technology_hits', 0)} 篇，图谱直接关联证券 {counts.get('direct_articles', 0)} 篇。",
             "主题可重叠。简称、主题共现和间接线索均未确认为个股事件。动作线索数不等于独立事件数。", "",
             " | ".join(f"{k} {v}" for k, v in Counter(result["technology_topics"]).most_common()), "",
             "|发布日期|标题|科技主题|直接关联证券|动作线索数|文章 ID|", "|---|---|---|---|---:|---|"]
    for doc in sorted(result["documents"], key=lambda d: d["published_at"] or "", reverse=True):
        date = (doc["published_at"] or "")[:10]
        title = " ".join((doc["title"] or "").split()).replace("|", "｜")
        topics = "、".join(doc["technology_topics"])
        codes = "、".join(doc["windows"])
        count = str(len(doc["leads"]))
        if doc["duplicate_of"]:
            count = "重复稿"
        elif not date or utc(doc["published_at"]) > utc(result["as_of"]):
            count = "未计入"
        lines.append(f"|{date}|{title}|{topics}|{codes}|{count}|{doc['article_id']}|")
    return "\n".join(lines) + "\n"
