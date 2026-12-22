"""Transparent topic matching and snapshot-local news clustering."""
from collections import Counter, defaultdict
from math import log, sqrt
import re
import unicodedata

TOPICS = {
    "机器人": "机器人 具身智能 机械臂 灵巧手",
    "人工智能": "AI 人工智能 大模型 智能体 具身智能 生成式 词元",
    "算力与半导体": "算力 芯片 半导体 封测 GPU 处理器 晶圆 集成电路",
    "智能汽车": "智能汽车 新能源汽车 智驾 智能驾驶 自动驾驶 智能网联 车联网 Robotaxi 辅助驾驶",
    "新能源": "新能源 动力电池 光伏 风电 储能 锂电 充电桩",
    "通信网络": "通信 5G 6G 光纤 电信运营商 移动网络",
    "智能家居": "智能家居 智能家电 扫地机 清洁机器人 智能门锁",
    "医疗健康": "医疗 医保 诊断 医院 病理 健康险",
    "航空航天": "航天 卫星 太空 航空 低空经济",
    "投融资": "融资 战略投资 投资方 领投 跟投 增资",
}


def normalize(text):
    return unicodedata.normalize("NFKC", text or "").casefold()


def keyword_hits(terms, text):
    text = normalize(text).replace("航天桥", " ")
    hits = []
    for term in terms:
        token = normalize(term)
        if token.isascii():
            if re.search(r"(?<![a-z0-9.])" + re.escape(token) + r"(?![a-z0-9])", text):
                hits.append(term)
        elif token in text:
            hits.append(term)
    return hits


def clusters(documents):
    """Greedy TF-IDF clustering with a minimum pairwise cosine similarity."""
    counts = {}
    freq: Counter[str] = Counter()
    for aid, text in documents.items():
        words = re.findall(r"[a-z0-9]+|[一-鿿]+", normalize(text))
        tokens = [part for w in words for part in (
            [w] if w.isascii() else [w[i:i+2] for i in range(len(w)-1)])]
        counts[aid] = Counter(tokens)
        freq.update(counts[aid].keys())
    vectors = {}
    for aid, terms in counts.items():
        weights = {t: (1+log(n))*(1+log((1+len(counts))/(1+freq[t]))) for t, n in terms.items()}
        length = sqrt(sum(w*w for w in weights.values())) or 1
        vectors[aid] = {t: w/length for t, w in weights.items()}
    groups: list[list[str]] = []
    for aid in sorted(documents):
        v = vectors[aid]
        def score(group):
            return min(sum(w*vectors[b].get(t, 0) for t, w in v.items()) for b in group)
        best = max(groups, key=score, default=None)
        if best and score(best) >= .22:
            best.append(aid)
        else:
            groups.append([aid])
    return sorted(groups, key=len, reverse=True)


def build_topics(data):
    reports: dict[str, set[str]] = {}
    matches = defaultdict(list)
    for stock in data["stocks"]:
        code = stock["code"]
        for i, item in enumerate(stock["news"]):
            aid = next(iter(item["ids"]), "") or f"{code}/{i}"
            text = " ".join([item["title"], *item["quotes"]])
            reports.setdefault(aid, set()).add(text)
            fields = [
                ("抽取关系", [" ".join(t[k] for k in ("subject", "predicate", "object"))
                              for t in item["relations"]]),
                ("审核事件", [e["summary"] for e in item["events"]]),
                ("标题", [item["title"]]), ("原文摘录", item["quotes"])]
            for topic, terms in TOPICS.items():
                evidence = []
                for source, snippets in fields:
                    for snippet in snippets:
                        hits = keyword_hits(terms.split(), snippet)
                        if hits:
                            evidence.append(dict(source=source, terms=hits, text=snippet))
                if evidence:
                    matches[topic].append(dict(code=code, aid=aid, title=item["title"],
                                               time=item["time"], evidence=evidence))
    result = []
    for topic, rows in matches.items():
        documents = {r["aid"]: " ".join(sorted(reports[r["aid"]])) for r in rows}
        result.append(dict(name=topic, matches=rows, clusters=clusters(documents)))
    return dict(label=data["label"], topics=result, articles=len(reports),
                covered=len({r["aid"] for rows in matches.values() for r in rows}))
