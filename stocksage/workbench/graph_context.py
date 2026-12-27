"""Scope complete article evidence independently of the workbench's presentation."""
import re
from urllib.parse import parse_qs, urlsplit


def report_scope(index, ctx, question):
    search = re.fullmatch(r"全图检索[：:\s]+(.{1,80})", question)
    if search:
        term = search[1].strip().casefold()
        if not term:
            raise ValueError("Missing search term")
        ids = [aid for aid, doc in index["articles"].items() if not doc["duplicate_of"] and
               (any(term in s.casefold() for s in [doc["title"] or "", *doc["technology_topics"]])
                or any(term in c[k].casefold() for c in doc["claims"] for k in ("subject","object")))]
        return dict(term=term, ids=ids)
    aid, code = ctx.get("aid"), ctx.get("code")
    if "在每" in question or "在各" in question:
        named = [s["code"] for s in index["stocks"].values() if s["name"] and
                 question.startswith((s["name"]+"在每",s["name"]+"在各","分析"+s["name"]+"在每"))]
        if len(named)==1:
            code, aid = named[0], None
    for token in re.findall(r"[0-9a-fA-F]{16,64}|[0-9]{6}\.[a-zA-Z]{2}", question):
        if "." in token:
            code, aid = token.upper(), None
        else:
            aid, code = token.lower(), None
    if bool(aid) == bool(code):
        raise ValueError("Select one report")
    if (aid and aid not in index["articles"]) or (code and code not in index["stocks"]):
        raise ValueError("Unknown article or security")
    ids = [aid] if aid else index["stocks"][code]["articles"]
    return dict(code=code, aid=aid, ids=ids)


def article_inputs(index, scope, refs, question):
    ids = dict.fromkeys(scope["ids"], "selected" if not scope.get("code") else "direct")
    if re.search("间接|影响路径", question):
        if scope.get("code"):
            for key in index["stocks"][scope["code"]]["indirect"]:
                ids.setdefault(key, "indirect")
        if scope.get("aid"):
            for path in index["articles"][scope["aid"]]["indirect_candidates"]:
                ids.setdefault(path["source"]["article_id"], "indirect")
    papers = []
    for key, link in ids.items():
        doc = index["articles"][key]
        entities, claims = {}, []
        for c in doc["claims"]:
            tid = c["triple_id"]
            row = {k:c[k] for k in ("triple_id","subject","predicate","object","securities","paragraphs")}
            row.update(index["remap"]["relations"][tid])
            if tid in index["senses"]:
                row["senses"] = index["senses"][tid]
            for side in ("subject","object"):
                name = c[side]
                entities[name] = index["remap"].get("entities",{}).get(name, dict(primary_type=c.get(side+"_type")))
            claims.append(row)
        citations = {}
        for number, ref in enumerate(refs, 1):
            if parse_qs(urlsplit(ref["href"]).query).get("aid") == [key]:
                citations[str(number)] = ref.get("paragraph")
        windows = {code:{k:v for k,v in window.items() if k != "observations"}
                   for code, window in doc["windows"].items() if not scope.get("code") or code == scope["code"]}
        papers.append(dict(article_id=key, title=doc["title"], published_at=doc["published_at"],
                           source=doc["source"], link=link, body=doc["body"], entities=entities,
                           claims=claims, citations=citations, windows=windows))
    return papers
