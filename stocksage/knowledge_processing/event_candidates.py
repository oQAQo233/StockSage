"""Article-local financial event leads. Only offline exports include market windows."""
from collections import Counter, defaultdict
import re

from stocksage.domain import utc
from .discovery import load_linking_snapshot
from .news_scope import annotate_scope


def linked_articles(snapshot, links, metadata, cutoff):
    if not snapshot or "remap" not in snapshot["graph"] or metadata["run_status"] != "complete":
        raise ValueError("A complete link-graph --remap run is required")
    return {r["article_id"] for r in links if r["status"] == "matched"
            and r["published_at"] and utc(r["published_at"]) <= cutoff}


def locate_investments(investments):
    """Resolve repeated mentions only when another claim identifies a unique passage."""
    anchors = defaultdict(set)
    for r in investments:
        if len(r["paragraphs"]) == 1:
            anchors[r["subject"]].update(r["paragraphs"])
            anchors[r["object"]].update(r["paragraphs"])
    for r in investments:
        hits = set(r["paragraphs"])
        if len(hits) > 1:
            hits &= anchors[r["object"]] or anchors[r["subject"]]
        if len(hits) == 1:
            yield hits.pop(), r


def article_candidates(graph, links, aid, *, all_actions=False):
    """Group leads, never assign all of an article's actions to its issuers."""
    mapping = graph["remap"]
    by_endpoint = {}
    for link in links:
        if link["article_id"] == aid and link["status"] == "matched":
            for claim in link["triples"]:
                by_endpoint[claim["triple_id"], claim["role"]] = link

    body = graph["bodies"].get(aid, "")
    paragraphs = [m.group() for m in re.finditer(r"[^\n]+", body)]
    claims = []
    for t in graph["triples"]:
        if t["article_id"] != aid:
            continue
        tid = t["triple_id"]
        relation = mapping["relations"][tid]
        row = dict(triple_id=tid, predicate=t["predicate"], disposition=relation["disposition"],
                   relation_class=relation["relation_class"], reverse=relation["reverse"])
        row["securities"] = {}
        for side in ("subject", "object"):
            name = t[side]
            row[side] = name
            row[side + "_type"] = mapping["entities"][name]["primary_type"]
            if relation.get(side + "_role"):
                row[side + "_role"] = relation[side + "_role"]
            link = by_endpoint.get((tid, side))
            if link:
                row["securities"][side] = link["ts_codes"]
        row["paragraphs"] = [i for i, text in enumerate(paragraphs, 1)
                             if t["subject"] in text and t["object"] in text]
        claims.append(row)

    # Only merge investment leads within a unique passage. A round label can
    # refer to the sole named recipient there, never to an arbitrary company.
    investments = [r for r in claims if r["disposition"] == "action"
                   and r["predicate"] in {"投资", "参投", "领投", "跟投", "增资"}]
    located = list(locate_investments(investments))
    recipients = defaultdict(set)
    rounds = defaultdict(set)
    for paragraph, r in located:
        if r["object_type"] in {"Corporation", "Organization"}:
            recipients[paragraph].add(r["object"])
        if r["object"].endswith("轮融资"):
            rounds[paragraph].add(r["object"])
    groups = defaultdict(list)
    for paragraph, r in located:
        target = r["object"]
        if target.endswith("轮融资") and len(rounds[paragraph]) == len(recipients[paragraph]) == 1:
            target = next(iter(recipients[paragraph]))
        groups[paragraph, target].append(r)

    leads = []
    grouped = set()
    for (paragraph, target), group in groups.items():
        if not all_actions and not any(r["securities"] for r in group):
            continue
        ids = [r["triple_id"] for r in group]
        grouped.update(ids)
        amounts = defaultdict(list)
        names = {target, *(r["object"] for r in group)}
        names.update(r["object"] for r in claims if r["relation_class"] == "alternateName" and r["subject"] == target)
        names |= {r["object"] for r in claims if r["predicate"] == "完成" and r["subject"] in names
                  and r["object"].endswith("轮融资") and paragraph in r["paragraphs"]}
        for r in claims:
            if (r["relation_class"] == "additionalProperty" and "金额" in r["predicate"]
                    and r["subject"] in names and paragraph in r["paragraphs"]
                    and (not r["subject"].endswith("轮融资") or len(recipients[paragraph]) <= 1)
                    and len(rounds[paragraph]) <= 1):
                amounts[r["object"]].append(r["triple_id"])
        leads.append(dict(kind="investment", target=target, paragraph=paragraph, triple_ids=ids,
                          amount_mentions=[dict(text=text, triple_ids=tids, scope="unspecified")
                                           for text, tids in amounts.items()]))
    for r in claims:
        if (all_actions or r["securities"]) and r["disposition"] == "action" and r["triple_id"] not in grouped:
            leads.append(dict(kind=r["relation_class"], triple_ids=[r["triple_id"]]))
    # Keep related non-listed participants and values ahead of unrelated context
    # if the model's existing 100-claim limit is reached.
    relevant = {tid for lead in leads for tid in lead["triple_ids"]}
    relevant.update(tid for lead in leads for a in lead.get("amount_mentions", []) for tid in a["triple_ids"])
    claims.sort(key=lambda r: (not bool(r["securities"]), r["triple_id"] not in relevant, r["triple_id"]))
    return dict(article_id=aid, leads=leads, claims=claims)


def event_candidates(repo, run_id, review_run_id=None, *, loaded=None):
    # Model inputs are built by article_candidates alone, never by this export.
    from .fusion import fusion_view
    from .trends import align_window

    cutoff, run, snapshot, links = loaded or load_linking_snapshot(repo, None, run_id)
    if run and run.get("run_id", run_id) != run_id:
        raise ValueError("Linking snapshot mismatch")
    direct = linked_articles(snapshot, links, run, cutoff)
    graph = snapshot["graph"]
    by_article = defaultdict(list)
    matches_by_article = defaultdict(list)
    for triple in graph["triples"]:
        by_article[triple["article_id"]].append(triple)
    for link in links:
        if link["article_id"] in direct and link["status"] == "matched":
            matches_by_article[link["article_id"]].append(link)
    reviews = defaultdict(list)
    if review_run_id:
        view = fusion_view(repo, run_id=review_run_id, as_of=cutoff)
        if not view["documents"]:
            raise ValueError("No reviewed documents visible for this fusion run")
        for status in ("accepted", "needs_review", "rejected"):
            for event in view[status]:
                reviews[event["document_version"]].append(event)
    prices = {}
    documents = []
    counts: Counter[str] = Counter()
    for article in sorted(graph["articles"], key=lambda a: a["article_id"]):
        aid = article["article_id"]
        matches = matches_by_article[aid] if not article.get("duplicate_of") else []
        document = article_candidates({**graph, "triples": by_article[aid]}, matches, aid, all_actions=True)
        document.update(title=article.get("title"), published_at=article.get("published_at"),
                        duplicate_of=article.get("duplicate_of") or None, url=article.get("url"),
                        source=article.get("source"), has_body=bool(graph["bodies"].get(aid)))
        versions = set()
        identities = set()
        for match in matches:
            repo.evidence(match["evidence"], cutoff)
            versions.add(match["evidence"]["version_id"])
            identities.update((match["entity"], code) for code in match["ts_codes"])
        if len(versions) > 1:
            raise ValueError(f"Conflicting linked document versions: {aid}")
        version = next(iter(versions), None)
        document["document_version"] = version
        document["windows"] = {}
        for code in sorted({code for _, code in identities}):
            if code not in prices:
                prices[code] = repo.market.records("price", ts_code=code, as_of=cutoff, availability="observed")
            window = align_window(article["published_at"], prices[code], cutoff)
            document["windows"][code] = window
            counts["article_security_pairs"] += 1
            if window["post_close_change_pct"]["3"] is not None:
                counts["three_bar_pairs"] += 1
        document["prior_reviews"] = []
        for event in reviews[version]:
            if event["article_id"] != aid:
                continue
            codes = sorted({p["ts_code"] for p in event["participants"]
                            if (p["name"], p["ts_code"]) in identities})
            document["prior_reviews"].append(dict(event=event, matched_codes=codes))
            if codes:
                counts["prior_" + event["status"] + "_with_security"] += 1
        documents.append(document)
        counts["articles"] += 1
        if document["duplicate_of"] or not document["published_at"] or utc(document["published_at"]) > cutoff:
            continue
        counts["leads"] += len(document["leads"])
        counts["investment_groups"] += sum(g["kind"] == "investment" for g in document["leads"])
        for claim in document["claims"]:
            prefix = "direct" if claim["securities"] else ("context" if matches else "unlinked")
            counts[prefix + "_" + claim["disposition"]] += 1
    scope, topics = annotate_scope(documents, graph, snapshot["catalog"], cutoff)
    counts.update(scope)
    return dict(run_id=run_id, review_run_id=review_run_id, as_of=cutoff, technology_topics=topics,
                snapshot_hash=run["snapshot_hash"], counts=dict(counts),
                documents=documents, status="unreviewed",
                note="Paragraph matches and graph roles are retrieval hints only. No reviewed events are written.")
