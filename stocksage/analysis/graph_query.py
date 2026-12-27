"""Article-local traversal keeps homonyms in different news stories separate."""
from collections import defaultdict, deque
import re


def find_path(claims, start, end, max_depth=3):
    """Traverse either way for connectivity, retaining each original directed claim."""
    neighbors = defaultdict(list)
    for c in claims:
        a, b = c["subject"], c["object"]
        neighbors[a].append((b, c))
        neighbors[b].append((a, c))
    seen = {start}
    queue = deque([(start, [])])
    while queue:
        name, path = queue.popleft()
        if len(path) >= max_depth:
            continue
        for other, claim in neighbors[name]:
            if other in seen:
                continue
            if other == end:
                return path + [claim]
            seen.add(other)
            queue.append((other, path + [claim]))
    return []


def scoped_graph(repo, scope, query="", article_id="", target=""):
    """Read the active graph within the research session's time and issuer scope."""
    from ..knowledge_processing.discovery import load_linking_snapshot, _in_dates
    from ..knowledge_processing.event_candidates import article_candidates, linked_articles
    cutoff, run, snapshot, rows = load_linking_snapshot(repo, scope.as_of)
    symbols = set(scope.symbols)
    visible = linked_articles(snapshot, rows, run or {}, cutoff)
    graph = snapshot["graph"]
    allowed = {r["article_id"] for r in rows if r["status"] == "matched" and symbols.intersection(r["ts_codes"])}
    hits = []
    for a in graph["articles"]:
        aid = a["article_id"]
        if (aid not in visible or aid not in allowed or a.get("duplicate_of") or (article_id and article_id != aid)
                or not _in_dates(a.get("published_at"), cutoff, scope.start_date, scope.end_date)):
            continue
        claims = article_candidates(graph, rows, aid)["claims"]
        if target:
            claims = find_path(claims, query, target) if query else []
        elif query:
            claims = [c for c in claims if any(query in c[k] for k in ("subject", "predicate", "object"))]
        if claims:
            paragraphs = re.findall(r"[^\n]+", graph.get("bodies", {}).get(aid, ""))
            cited = sorted({n for c in claims[:10] for n in c["paragraphs"][:1] if 1 <= n <= len(paragraphs)})
            hits.append(dict(article_id=aid, title=a["title"], published_at=a["published_at"],
                             claims=claims[:10], truncated=len(claims)>10,
                             passages=[dict(paragraph=n, quote=paragraphs[n-1][:400]) for n in cited[:4]]))
        if len(hits) >= min(repo.config.max_documents, 6):
            break
    return dict(run_id=run["run_id"], articles=hits, note="Unreviewed graph claims. Paths show connectivity only. "
                "Check dates and participant roles against passages. Co-mentions alone do not validate a relation.")
