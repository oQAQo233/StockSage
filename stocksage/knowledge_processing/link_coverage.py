"""Audit direct issuer endpoints, preserving the counterparty and original triple."""
from collections import Counter, defaultdict

from stocksage.domain import utc
from .discovery import load_linking_snapshot
from .trends import align_window


def link_coverage(repo, run_id, as_of=None):
    cutoff, run, snapshot, links = load_linking_snapshot(repo, as_of, run_id)
    if not run or run["run_status"] != "complete":
        raise ValueError("Select a complete link-graph run visible at the cutoff")
    graph = snapshot["graph"]
    if "remap" not in graph:
        raise ValueError("Run link-graph with --remap first")
    mapping = graph["remap"]
    relations = mapping["relations"]
    entities = mapping["entities"]
    matched = defaultdict(dict)
    issuers = set()
    publications = {}
    for row in links:
        if row["status"] != "matched" or not row["published_at"] or utc(row["published_at"]) > cutoff:
            continue
        repo.evidence(row["evidence"], cutoff)
        issuers.add(row["company_id"])
        for code in row["ts_codes"]:
            publications[code, row["article_id"]] = row["published_at"]
        for claim in row["triples"]:
            matched[claim["triple_id"]][claim["role"]] = dict(
                link_id=row["id"], company_id=row["company_id"], ts_codes=row["ts_codes"],
                sense_id=row["sense_id"], evidence=row["evidence"])

    # Align once per article and security, regardless of the number of extracted claims.
    windows = []
    prices = {}
    for (code, aid), publication in sorted(publications.items()):
        if code not in prices:
            prices[code] = repo.market.records("price", ts_code=code, as_of=cutoff, availability="observed")
        aligned = align_window(publication, prices[code], cutoff)
        windows.append(dict(article_id=aid, ts_code=code, published_at=publication,
                            anchor_date=aligned["anchor_date"], gaps=aligned["gaps"],
                            available_bars=len(aligned.get("reaction_observed_dates", []))))

    direct = []
    linked_articles = {aid for _, aid in publications}
    context_actions = 0
    action_windows: set[tuple[str, str]] = set()
    for t in graph["triples"]:
        tid, aid = t["triple_id"], t["article_id"]
        relation = relations[tid]
        if tid not in matched:
            if aid in linked_articles and relation["disposition"] == "action":
                context_actions += 1
            continue
        if relation["disposition"] == "action":
            for endpoint in matched[tid].values():
                action_windows.update((code, aid) for code in endpoint["ts_codes"])
        direct.append(dict(triple_id=tid, article_id=aid, subject=t["subject"], predicate=t["predicate"],
                           object=t["object"], subject_schema=entities[t["subject"]],
                           object_schema=entities[t["object"]], matched_endpoints=matched[tid], remap=relation))

    def summary(records):
        rows = list(records)
        return dict(triples=len(rows), dispositions=dict(Counter(r["disposition"] for r in rows)),
                    action_types=dict(Counter(r["relation_class"] for r in rows if r["disposition"] == "action")))

    trade_predicates = Counter(r["predicate"] for r in direct if r["remap"]["relation_class"] == "TradeAction")
    counts = dict(issuers=len(issuers), securities=len(prices), articles=len(linked_articles),
                  all=summary(relations.values()), direct=summary(r["remap"] for r in direct),
                  direct_trade_predicates=dict(trade_predicates), context_only_actions=context_actions,
                  article_security_pairs=len(windows),
                  action_pairs=len(action_windows))
    for w in windows:
        w["direct_action"] = (w["ts_code"], w["article_id"]) in action_windows
    counts["window_pairs"] = {str(n): sum(w["available_bars"] >= n for w in windows) for n in (1, 3, 5)}
    counts["action_window_pairs"] = {
        str(n): sum(w["direct_action"] and w["available_bars"] >= n for w in windows) for n in (1, 3, 5)}
    return dict(run_id=run_id, linking_run=run, versions=mapping["versions"], counts=counts,
                windows=windows, direct_claims=direct, limitations=[
                    "Direct means a matched issuer endpoint, not a verified business event.",
                    "TradeAction includes purchases and sales. Multiple claims can describe a single event.",
                    "Windows count observed bars, not independent events or confirmed trading sessions."])
