"""Programmatic reports keep source claims, price calculations and judgments separate."""
from dataclasses import asdict
import json

from stocksage.domain import DataScope, ResearchReport, digest, encode, json_text
from stocksage.foundation.snapshots import create_snapshot, verify_snapshot
from stocksage.knowledge_processing import stock_view


def build_report(repo, session, job=None):
    s = DataScope(**session["scope"])
    code = s.symbols[0]
    context = repo.market.stock_context(code, start_date=s.start_date, end_date=s.end_date,
                                      as_of=s.as_of, availability=s.availability)
    view = stock_view(repo, code, s.as_of, s.start_date, s.end_date)
    from stocksage.knowledge_processing.fusion import fusion_view
    fusion = fusion_view(repo,code,as_of=s.as_of,start_date=s.start_date,end_date=s.end_date)
    events, evidence, gaps = [], [], list(session.get("gaps", []))
    if job:
        gaps += job.get("gaps", [])
    for event in view["events"][:repo.config.max_documents]:
        evidence.append(repo.evidence(event["evidence"], s.as_of, s.availability))
        events.append(event)
    if len(view["events"]) > len(events):
        gaps.append("report_event_limit_reached")
    prices = context["prices"]
    exchange = {"SH":"SSE", "SZ":"SZSE", "BJ":"BSE"}[code.split(".")[1]]
    calendar = [r for r in repo.market.records("calendar", as_of=s.as_of) if r["exchange"] == exchange and s.start_date <= r["date"] <= s.end_date]
    from datetime import date, timedelta
    requested = {(date.fromisoformat(s.start_date) + timedelta(days=i)).isoformat() for i in range((date.fromisoformat(s.end_date)-date.fromisoformat(s.start_date)).days + 1)}
    missing_calendar = sorted(requested - {r["date"] for r in calendar})
    expected = {r["date"] for r in calendar if r["is_open"]}
    missing = sorted(expected - {r["trade_date"] for r in prices})
    if missing_calendar:
        gaps.append(dict(missing_calendar_dates=missing_calendar))
    if missing:
        gaps.append(dict(missing_price_dates=missing))
    if not prices:
        gaps.append("no_market_observations_at_cutoff")
    if not context["securities"]:
        gaps.append("security_not_confirmed_in_catalog_at_cutoff")
    if not events and not fusion["accepted"]:
        gaps.append("no_supported_event_claims_at_cutoff")
    if fusion["needs_review"]:
        gaps.append(dict(fusion_claims_needing_review=len(fusion["needs_review"])))
    gaps.append("news_search_and_extraction_are_not_exhaustive")
    calculations = dict(price_basis="unadjusted", currency="CNY", rows=len(prices), source_observations=[], close_change_fraction=None)
    if prices:
        endpoints = [prices[0],prices[-1]]
        calculations.update(first_date=prices[0]["trade_date"], last_date=prices[-1]["trade_date"],
            first_close=prices[0]["close"], last_close=prices[-1]["close"],
            source_observations=[p["_provenance"]["observation_id"] for p in endpoints],
            close_change_fraction=(prices[-1]["close"] / prices[0]["close"] - 1) if len(prices)>1 else None,
            formula="last_close / first_close - 1 (unadjusted, not total return)")
    snapshot = create_snapshot(repo, s, gaps)
    fused_events = snapshot.get("fused_events",[])[:repo.config.max_documents]
    if len(snapshot.get("fused_events",[])) > len(fused_events):
        gaps.append("report_fusion_event_limit_reached")
    coverage = dict(as_of=s.as_of, availability=s.availability, date_range=[s.start_date,s.end_date],
        model_reviewed_event_claims=len(fused_events),
        observed_documents=len(view["documents"]), supported_event_claims=len(events), price_rows=len(prices),
        missing_calendar_dates=missing_calendar, missing_price_dates=missing,
        preparation_job=job["id"] if job else None, preparation_status=job["status"] if job else "not_requested",
        historical_assumptions=["Market disclosure-date upper bound; does not establish historical first availability"] if s.availability == "disclosed_assumption" else [])
    facts = [dict(claim=e["summary"], event_id=e["event_id"], verification=e["verification"], evidence=e["evidence"]) for e in events]
    event_ids = {e["event_id"] for e in events}
    relationships = [dict(kind="source_assertion",payload=a) for a in view["assertions"] if a["event_id"] in event_ids]
    relationships += [dict(kind="market_relation",payload=r) for r in context["graph"]["edges"]]
    analysis = ["Source claims and price movements do not establish causation or predictive benefit.",
                "Rule/LLM candidates require sample review; they are not human-verified facts."]
    if any(e["relation"] == "conflict" for e in events):
        analysis.append("Conflicting source claims remain unresolved; no single outcome inferred.")
    report = asdict(ResearchReport(session["id"], session["scope"], snapshot["snapshot_id"], coverage, facts, events, relationships,
                                  calculations, analysis, gaps, evidence, repo.time()))
    report["fused_events"] = fused_events
    validate_report(repo, report)
    return report


def validate_report(repo, report):
    scope = DataScope(**report["scope"])
    frozen = verify_snapshot(repo, report["snapshot_id"])
    if frozen["scope"] != encode(scope):
        raise ValueError("Report scope differs from frozen dataset")
    event_map = {e["event_id"]:e for e in frozen["events"]}
    fused_map = {e["event_id"]:e for e in frozen.get("fused_events",[])}
    for event in report.get("fused_events",[]):
        if fused_map.get(event["event_id"]) != event:
            raise ValueError("Report fusion claim lacks reviewed snapshot evidence")
    if report["coverage"].get("model_reviewed_event_claims",0) != len(report.get("fused_events",[])):
        raise ValueError("Fusion coverage count mismatch")
    for fact in report["facts"]:
        event = event_map.get(fact["event_id"])
        if not event or fact["claim"] != event["summary"] or fact["evidence"] != event["evidence"]:
            raise ValueError("Report fact lacks frozen evidence")
        repo.evidence(fact["evidence"], scope.as_of, scope.availability)
    if report["evidence"] != [repo.evidence(f["evidence"],scope.as_of,scope.availability) for f in report["facts"]]:
        raise ValueError("Evidence appendix differs from cited facts")
    for event in report["events"]:
        if event_map.get(event["event_id"]) != event:
            raise ValueError("Report event differs from frozen version")
    observation_ids = {r["observation_id"] for r in frozen["market_observations"]}
    for relationship in report["relationships"]:
        data = relationship["payload"]
        if relationship["kind"] == "source_assertion":
            repo.evidence(data["evidence"],scope.as_of,scope.availability)
            if data["event_id"] not in event_map or data["evidence"] != event_map[data["event_id"]]["evidence"]:
                raise ValueError("Relationship lacks frozen event evidence")
        elif relationship["kind"] == "market_relation":
            if data["_provenance"]["observation_id"] not in observation_ids:
                raise ValueError("Relationship lacks market provenance")
        else:
            raise ValueError("Unknown relationship origin")
    ids = {r["observation_id"] for r in frozen["market_observations"] if r["kind"] == "price"}
    calc = report["market_calculations"]
    if calc["rows"] != len(ids):
        raise ValueError("Report market row count differs from dataset")
    if set(calc["source_observations"]) - ids:
        raise ValueError("Uncited market calculation")
    if calc["source_observations"]:
        with repo.transaction() as db:
            values = [json.loads(db.execute("SELECT payload_json FROM kb_records WHERE observation_id=?", (i,)).fetchone()[0]) for i in calc["source_observations"]]
        if calc["first_close"] != values[0]["close"] or calc["last_close"] != values[-1]["close"]:
            raise ValueError("Report price differs from observation")
        expected = values[-1]["close"] / values[0]["close"] - 1 if calc["rows"]>1 else None
        if calc["close_change_fraction"] != expected:
            raise ValueError("Invalid price computation")
    return True


def markdown(report):
    c = report["coverage"]
    lines = ["# StockSage research report", "", f"Security: {report['scope']['symbols'][0]}",
        f"Range: {c['date_range'][0]} — {c['date_range'][1]}", f"Cutoff: {c['as_of']} ({c['availability']})",
        f"Snapshot: {report['snapshot_id']}", "", "## Coverage", "", json_text(c), "", "## Source claims with evidence", ""]
    for i, fact in enumerate(report["facts"],1):
        lines.append(f"- {fact['claim']} [E{i}] ({fact['verification']})")
    if not report["facts"]:
        lines.append("No supported event claims at this cutoff.")
    lines += ["", "## Events and relationships", ""]
    for e in report["events"]:
        lines.append(f"- {e['event_type']} / {e['state']} / {e['relation']}; predecessor: {e['predecessor'] or 'none'}")
    for relation in report["relationships"]:
        lines.append("- " + json_text(relation))
    if report.get("fused_events"):
        lines += ["", "## Model-reviewed news events", "",
                  "Textual support reviewed by a model; not independently verified facts. Amount scope and participant roles must be preserved.", ""]
        for event in report["fused_events"]:
            lines.append(f"- {event['summary']} ({event['event_type']} / {event['state']})")
            lines.append("  - Participants: " + json_text(event["participants"]))
            lines.append("  - Amounts: " + json_text(event["amounts"]))
            lines.append(f"  - Event time text: {event['event_time_text']}; source publication: {event['published_at']}")
            for ref in event["evidence"]:
                lines.append(f"  - Evidence: {ref['quote']} — {event['url']}; version {ref['version_id']}; paragraph {ref['paragraph']}; chars {ref['start']}:{ref['end']}")
    lines += ["", "## Programmatic market calculation", "", json_text(report["market_calculations"]), "", "## Analysis", ""]
    lines += ["- " + a for a in report["analysis"]]
    lines += ["", "## Uncertainties and missing coverage", ""] + ["- " + json_text(g) for g in report["uncertainties"]]
    lines += ["", "## Evidence", ""]
    for i,e in enumerate(report["evidence"],1):
        r = e["reference"]
        lines.append(f"- [E{i}] {e['source']} {e['url']}; version {r['version_id']}; paragraph {r['paragraph']}, chars {r['start']}:{r['end']}; body SHA256 {e['body_hash']}")
    return "\n".join(lines) + "\n"


def export_report(repo, report):
    folder = repo.config.artifacts / "reports" / report["session_id"]
    folder.mkdir(parents=True, exist_ok=True)
    # Immutable report filename includes full content hash, so resumed sessions never erase evidence.
    key = digest(report)
    files = [(folder / (key + ".json"), json_text(report)), (folder / (key + ".md"), markdown(report))]
    for path, content in files:
        try:
            with path.open("x", encoding="utf-8") as out:
                out.write(content)
        except FileExistsError:
            if path.read_text(encoding="utf-8") != content:
                raise ValueError("Report artifact modified")
    return {"json":str(files[0][0]), "markdown":str(files[1][0])}
