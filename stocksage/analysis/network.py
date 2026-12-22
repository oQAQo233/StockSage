"""Evidence-preserving graph of the loaded research snapshot."""
from hashlib import sha256
import json


def build_network(data):
    nodes: dict[str, dict] = {}
    edges: dict[tuple[str, str, str, str], dict] = {}
    stocks = data["stocks"]
    codes = {s["code"] for s in stocks}

    def node(kind, key, name):
        ident = f"{kind}:{key}"
        nodes.setdefault(ident, dict(id=ident, kind=kind, name=name))
        return ident

    for stock in stocks:
        code = stock["code"]
        company = node("stock", code, stock["name"])
        for position, news in enumerate(stock["news"]):
            # Only stable source IDs allow cross-company news joins.
            aid = next(iter(news["ids"]), "")
            article = node("news", aid or f"{code}/{position}", news["title"])
            ref = dict(code=code, aid=aid, title=news["title"], time=news["time"],
                       source=news["source"], url=news.get("url"))

            def link(a, b, kind, label, quote=""):
                edge = edges.setdefault((a, b, kind, label), dict(
                    a=a, b=b, kind=kind, label=label, evidence=[]))
                evidence = dict(ref, quote=quote)
                if evidence not in edge["evidence"]:
                    edge["evidence"].append(evidence)

            link(article, company, "mention", "提及", next(iter(news["quotes"]), ""))
            if news["source"]:
                link(node("source", news["source"], news["source"]), article, "source", "发布")
            for t in news["relations"]:
                # Unresolved names stay article-local. Bind only the matched endpoint.
                def endpoint(role):
                    name = t[role]
                    if t.get("role") == role or (not t.get("role") and name == stock["name"]):
                        return company
                    return node("entity", f"{article}/{name}", name)

                a, b = endpoint("subject"), endpoint("object")
                link(a, b, "claim", t["predicate"], t.get("quote", ""))
                if company not in (a, b):
                    link(article, a, "mention", "提及")
            for idx, event in enumerate(news["events"]):
                label = "融资" if event["kind"] == "financing" else event["kind"]
                event_id = node("event", event.get("id") or f"{article}/{idx}", label + " · " + event["summary"])
                link(article, event_id, "event", "报道", event["summary"])
                for p in event["participants"]:
                    role = {"investor": "投资方", "financing_recipient": "融资方"}.get(p["role"], p["role"])
                    actor = ("stock:" + p["code"] if p.get("code") in codes else
                             node("entity", f"{article}/{p['name']}", p["name"]))
                    link(actor, event_id, "event", role, p["quote"])
    result = dict(nodes=list(nodes.values()), edges=list(edges.values()), label=data["label"])
    result["version"] = sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()[:16]
    return result
