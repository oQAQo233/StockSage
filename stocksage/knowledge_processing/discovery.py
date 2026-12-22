"""Read-only news-to-security retrieval over frozen linking runs.

An identity match is not a validated business relation. Article co-mentions and
extracted graph edges are explicitly distinguished; neither predicts returns.
"""
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import datetime
import json
import re

from stocksage.domain import EvidenceRef, day, utc
from stocksage.tushare.models import SHANGHAI


STATUSES = {"matched", "needs_review", "ambiguous", "unmatched", "non_company"}
KINDS = {"entity_name": 0, "graph_relation": 1, "article_co_mention": 2, "article_selection": 3}
NOTES = [
    "Keyword matching is literal and case-insensitive; no semantic expansion or multi-hop inference.",
    "Identity matches are not human verification. Graph relations remain extracted source claims.",
    "Article co-mention does not prove a business relationship, benefit, causation or investment value.",
    "Article counts exclude known duplicates, but are not counts of independent events or sources.",
    "Dates filter publication days in Asia/Shanghai; as_of also restricts actual processing and document availability.",
]


def _bounds(start, end, limit, offset):
    start, end = day(start) if start else None, day(end) if end else None
    if start and end and start > end:
        raise ValueError("Start date must not exceed end date")
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError("Limit must be 1..1000")
    if type(offset) is not int or offset < 0:
        raise ValueError("Offset must be a nonnegative integer")
    return start, end


def _query(value):
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > 120:
        raise ValueError("Query must contain 1..120 characters")
    return value.strip()


def _contains(text, query):
    return bool(query and query.casefold() in (text or "").casefold())


def _in_dates(value, cutoff, start, end, *, allow_undated=False):
    if not value:
        return allow_undated and not start and not end
    try:
        published = utc(value)
    except (TypeError, ValueError):
        return allow_undated and not start and not end
    local_day = datetime.fromisoformat(published).astimezone(SHANGHAI).date().isoformat()
    return published <= cutoff and (not start or local_day >= start) and (not end or local_day <= end)


def load_linking_snapshot(repo, as_of=None, run_id=None):
    """Load the linking run, frozen input and rows visible at the requested cutoff."""
    cutoff = utc(as_of or repo.time())
    with repo.transaction() as db:
        if run_id:
            row = db.execute("SELECT payload FROM ss_link_runs WHERE id=? AND created_at<=?", (run_id, cutoff)).fetchone()
        else:
            row = db.execute("SELECT payload FROM ss_link_runs WHERE created_at<=? ORDER BY created_at DESC,id DESC LIMIT 1", (cutoff,)).fetchone()
        if row is None:
            return cutoff, None, None, []
        run = json.loads(row[0])
        rows = [json.loads(r[0]) for r in db.execute(
            "SELECT payload FROM ss_entity_links WHERE run_id=? AND processed_at<=? ORDER BY processed_at,id", (run["id"], cutoff))]
    snapshot = json.loads(repo.read_blob(run["snapshot_ref"], run["snapshot_hash"]))
    # Never expose mutable completion metadata from after the requested cutoff.
    status = "blocked_catalog" if not run["catalog_securities"] else "complete" if len(rows) == run["total"] else "partial"
    metadata = dict(run_id=run["id"], snapshot_hash=run["snapshot_hash"], as_of=cutoff,
        run_status=status, processed=len(rows), total=run["total"], pending=run["total"]-len(rows),
        counts=dict(Counter(r["status"] for r in rows)), gaps=list(run["gaps"]))
    if status == "partial":
        metadata["gaps"].append("linking_run_incomplete_at_cutoff")
    return cutoff, metadata, snapshot, rows


def _excerpt(repo, reference, query, cutoff):
    """Return a separately validated keyword quote, not the identity quote."""
    if not reference or not query:
        return None
    doc = repo.document(reference["version_id"])
    body = repo.body(doc)
    match = re.search(re.escape(query), body, re.IGNORECASE)
    if match:
        for paragraph, line in enumerate(re.finditer(r"[^\n]+", body), 1):
            if line.start() <= match.start() < match.end() <= line.end():
                start, end = max(line.start(), match.start()-80), min(line.end(), match.end()+120)
                ref = asdict(EvidenceRef(doc["version_id"], paragraph, start, end, body[start:end]))
                repo.evidence(ref, cutoff)
                return ref
    return None


def _article_hit(article, body, query):
    return _contains(article.get("title"), query) or _contains(body, query)


def _hit(repo, row, article, body, query, cutoff, selected_article):
    paths = [t for t in row["triples"] if any(_contains(t[k], query) for k in ("subject", "predicate", "object"))]
    if _contains(row["entity"], query):
        kind = "entity_name"
    elif paths:
        kind = "graph_relation"
    elif _article_hit(article, body, query):
        kind = "article_co_mention"
    elif selected_article and not query:
        kind = "article_selection"
    else:
        return None
    if row["evidence"]:
        doc = repo.document(row["evidence"]["version_id"])
        if not repo.available(doc, cutoff):
            return None
        repo.evidence(row["evidence"], cutoff)
    elif row["status"] == "matched":
        raise ValueError("Matched identity has no evidence")
    return dict(link_id=row["id"], article_id=row["article_id"], title=article.get("title"),
        url=article.get("url"), published_at=row["published_at"], entity=row["entity"], sense_id=row["sense_id"],
        association=kind, identity_status=row["status"], identity_method=row["method"],
        identity_evidence=row["evidence"], query_evidence=_excerpt(repo, row["evidence"], query, cutoff),
        graph_paths=paths[:10], graph_path_total=len(paths), graph_path_verification="extracted_relation_not_verified",
        verification=row["verification"])


def discover_stocks(repo, query=None, *, article_id=None, as_of=None, run_id=None,
                    start_date=None, end_date=None, limit=20, offset=0, evidence_limit=3,
                    include_co_mentions=True):
    """Find stocks from a keyword/article, keeping review-only candidates separate."""
    query = _query(query)
    if article_id is not None and (not isinstance(article_id, str) or not re.fullmatch(r"[a-fA-F0-9]{8,64}", article_id)):
        raise ValueError("Invalid article ID")
    if not query and not article_id:
        raise ValueError("Provide a keyword or an article ID")
    if type(evidence_limit) is not int or not 1 <= evidence_limit <= 20:
        raise ValueError("Evidence limit must be 1..20 per stock")
    if type(include_co_mentions) is not bool:
        raise ValueError("include_co_mentions must be boolean")
    start, end = _bounds(start_date, end_date, limit, offset)
    cutoff, metadata, snapshot, rows = load_linking_snapshot(repo, as_of, run_id)
    result = dict(query=query, article_id=article_id, start_date=start, end_date=end, as_of=cutoff,
        run=metadata, stocks=[], stock_total=0, review=[], review_total=0, article_total=0,
        offset=offset, limit=limit, evidence_limit=evidence_limit, notes=NOTES,
        ranking="entity_name, graph_relation, article_co_mention; then article count, then security code; not expected return")
    if snapshot is None:
        result["gaps"] = ["no_linking_run_at_cutoff"]
        return result
    graph = snapshot["graph"]
    articles = {a["article_id"]:a for a in graph["articles"]}
    names = {s["ts_code"]:s["security_name"] for s in snapshot["catalog"]["security"]}
    article_hits = {aid for aid,a in articles.items() if not a.get("duplicate_of")
        and (not article_id or aid == article_id) and _in_dates(a.get("published_at"), cutoff, start, end)
        and (not query or _article_hit(a, graph["bodies"].get(aid,""), query))}
    result["article_total"] = len(article_hits)
    groups, review = defaultdict(list), []
    for row in rows:
        aid = row["article_id"]
        if row["status"] not in {"matched", "needs_review", "ambiguous"} or (article_id and aid != article_id):
            continue
        if articles[aid].get("duplicate_of") or not _in_dates(row["published_at"], cutoff, start, end):
            continue
        hit = _hit(repo, row, articles[aid], graph["bodies"].get(aid,""), query, cutoff, article_id)
        if not hit or (not include_co_mentions and hit["association"] == "article_co_mention"):
            continue
        if row["status"] == "matched":
            for code in row["ts_codes"]:
                groups[code].append(hit)
        else:
            review.append(dict(**hit, candidates=row["candidates"], model_recommendation=row["model_recommendation"]))
    stocks = []
    for code,hits in groups.items():
        hits.sort(key=lambda h:(KINDS[h["association"]],h["article_id"],h["link_id"]))
        # Show distinct articles first; multiple senses in one article are not extra news.
        distinct: dict[str, dict] = {}
        for hit in hits:
            distinct.setdefault(hit["article_id"],hit)
        stocks.append(dict(ts_code=code, security_name=names.get(code), strongest_association=hits[0]["association"],
            article_count=len(distinct), link_count=len(hits), association_counts=dict(Counter(h["association"] for h in distinct.values())),
            evidence=list(distinct.values())[:evidence_limit], evidence_truncated=len(distinct)>evidence_limit))
    stocks.sort(key=lambda s:(KINDS[s["strongest_association"]],-s["article_count"],s["ts_code"]))
    review.sort(key=lambda h:(h["entity"],h["article_id"],h["link_id"]))
    result.update(stocks=stocks[offset:offset+limit],stock_total=len(stocks),review=review[offset:offset+limit],review_total=len(review),
        gaps=metadata["gaps"], associated_article_total=len({h["article_id"] for hits in groups.values() for h in hits}))
    if article_id and article_id not in articles:
        result["gaps"] = [*result["gaps"], "article_id_not_in_snapshot"]
    return result


def review_links(repo, *, statuses=("needs_review", "ambiguous"), query=None, as_of=None, run_id=None,
                 start_date=None, end_date=None, limit=50, offset=0):
    """Read-only audit queue, including matched/unmatched samples on explicit request."""
    if not statuses or not set(statuses) <= STATUSES:
        raise ValueError("Unknown or empty link status filter")
    query = _query(query)
    start,end = _bounds(start_date,end_date,limit,offset)
    cutoff,metadata,snapshot,rows = load_linking_snapshot(repo,as_of,run_id)
    result = dict(run=metadata,as_of=cutoff,statuses=list(statuses),items=[],total=0,offset=offset,limit=limit,
        note="Read-only inspection. No candidate is approved or rejected by viewing this queue.")
    if snapshot is None:
        result["gaps"] = ["no_linking_run_at_cutoff"]
        return result
    selected = []
    for row in rows:
        if row["status"] not in statuses or not _in_dates(row["published_at"],cutoff,start,end,allow_undated=True):
            continue
        if query and not any(_contains(v,query) for v in (row["entity"],row["source_title"],row["evidence"]["quote"] if row["evidence"] else "")):
            continue
        if row["evidence"]:
            if not repo.available(repo.document(row["evidence"]["version_id"]),cutoff):
                continue
            repo.evidence(row["evidence"],cutoff)
        selected.append(row)
    selected.sort(key=lambda r:(r["entity"],r["article_id"],r["id"]))
    result.update(items=selected[offset:offset+limit],total=len(selected),gaps=metadata["gaps"],
        reasons=dict(Counter(r["method"] for r in selected)))
    return result
