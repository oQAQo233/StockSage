"""Evidence-backed workbench queries over one immutable linking snapshot."""
import re

from ..domain import utc


def index_graph(export, graph, names, bars):
    articles = {}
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
        articles[aid] = {**doc, "claims": claims, "excerpt": " ".join(paragraphs)[:360]}
        if doc["duplicate_of"]:
            continue
        for code in doc["windows"]:
            stocks[code]["articles"].append(aid)
        for code in {c for path in doc["indirect_candidates"] for c in path["ts_codes"]}:
            stocks[code]["indirect"].append(aid)
    return dict(articles=articles, stocks=stocks, as_of=export["as_of"], run_id=export["run_id"],
                snapshot_hash=export["snapshot_hash"])


def catalog(index):
    stocks = sorted(index["stocks"].values(), key=lambda s: (-len(s["articles"]), s["code"]))
    return dict(stocks=[dict(code=s["code"], name=s["name"], count=len(s["articles"])) for s in stocks],
                articles=[dict(aid=aid, title=a["title"], date=a["published_at"][:10],
                               topics=a["technology_topics"], codes=list(a["windows"]), duplicate=a["duplicate_of"])
                          for aid, a in index["articles"].items()])
