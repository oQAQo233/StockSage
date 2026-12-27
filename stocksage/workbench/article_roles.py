"""One auditable row per selected article, including a local fallback for missing model rows."""
from collections import Counter
import json
import re
from urllib.parse import urlencode

from ..analysis.briefing import _history


def per_article(question):
    return bool(re.search(r"每(?:一)?(?:篇|条|个新闻|个报道)|逐篇|逐条|分别|(?:所有|全部)的?(?:新闻|报道)", question))


def _local_role(doc, claims, name):
    past = _history(claims)
    if past:
        return "历史雇主，离职属于过往经历", past
    lines = [s.strip() for s in doc["body"].splitlines() if name and name in s]
    predicates = {c["predicate"] for c in claims}
    for line in lines:
        if "回应" in line and "收购传言" in line:
            return "收购传言回应方，未据此确认交易", line
        if "传言" in line and re.search("辟谣|不实|否认",line):
            return "传言澄清方", line
        if "签订" in predicates and re.search("签署|签订", line) and "合作" in line:
            parties = re.search(r"([\w·]+)与([\w·]+?)(?:正式)?签署", re.sub(r"\s","",line))
            return ("合作签约方" + (" · "+"与".join(parties.groups()) if parties else "")), line
    if "竞争" in predicates:
        return "行业竞争背景中的对比企业", next((c["quote"] for c in claims if c["predicate"]=="竞争"), "")
    if "制造商" in predicates:
        return "产品制造商", next(c["quote"] for c in claims if c["predicate"]=="制造商")
    if any(c["predicate"]=="推出" and "subject" in c["securities"] for c in claims) or (
            name in (doc["title"] or "") and "上市" in doc["title"] and any("上市" in s for s in lines)):
        return "产品推出方", next((s for s in lines if "上市" in s or "发布会" in s),doc["title"])
    if claims:
        c = next((c for c in claims if c["quote"]),claims[0])
        return f"图谱线索：{c['subject']} {c['predicate']} {c['object']}", c["quote"]
    return "仅有报道线索，角色待核查", doc["title"]


def article_rows(index, scope):
    code = scope.get("code")
    name = index["stocks"][code]["name"] if code else ""
    refs = []
    for aid in scope["ids"]:
        doc = index["articles"][aid]
        claims = [c for c in doc["claims"] if not code or any(code in codes for codes in c["securities"].values())]
        role, quote = _local_role(doc, claims, name) if code else ("已选报道，需指定证券核对角色", doc["title"])
        refs.append(dict(article_id=aid, title=doc["title"], kind="逐篇核对", relation=role,
                         quote=quote, triple_ids=[c["triple_id"] for c in claims],
                         href="/reports?"+urlencode(dict(aid=aid))))
    return refs


def merge_rows(index, refs, text):
    """Reject repeated IDs, foreign triples and quotes not present in the cited document."""
    try:
        rows = json.loads(text)
    except (TypeError,ValueError):
        return set()
    if not isinstance(rows,list):
        return set()
    counts = Counter(r["article_id"] for r in rows if isinstance(r,dict) and isinstance(r.get("article_id"),str))
    by_id = {ref["article_id"]:ref for ref in refs}
    accepted = set()
    for row in rows:
        if not isinstance(row,dict) or not all(isinstance(row.get(k),str) for k in ("article_id","role","quote","triple_id")):
            continue
        aid, role, quote, tid = (row[k].strip() for k in ("article_id","role","quote","triple_id"))
        ref = by_id.get(aid)
        if not ref or counts[aid]!=1 or not 1<=len(role)<=120 or len(quote)<4:
            continue
        if tid not in ref["triple_ids"] or quote not in index["articles"][aid]["body"]:
            continue
        claim = next(c for c in index["articles"][aid]["claims"] if c["triple_id"]==tid)
        if not any(claim[side] in quote for side in ("subject","object")):
            continue
        if re.search(r"没有.{0,8}关系|不存在|未发现|无相关|[\n\[\]]", role):
            continue
        ref.update(relation=role,quote=quote,kind="模型解读，待核查",triple_id=tid)
        accepted.add(aid)
    return accepted


def render_rows(refs, accepted=None):
    if not refs:
        return "当前范围没有可逐篇核对的直接关联报道。"
    lines = [f"**逐篇核对 · {len(refs)} 篇**"]
    if accepted is not None:
        lines.append(f"模型通过来源核对 {len(accepted)}/{len(refs)} 篇，其余按原文和图谱补齐。")
    for i,ref in enumerate(refs,1):
        tag = "（本地补齐）" if accepted is not None and ref["article_id"] not in accepted else ""
        lines.append(f"{i}. **{ref['relation']}**{tag} · {ref['title']} [{i}]")
    return "\n\n".join(lines)
