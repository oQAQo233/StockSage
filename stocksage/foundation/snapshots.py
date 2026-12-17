"""Content-addressed manifests retain the exact versions used by a report."""
from dataclasses import asdict
import json

from stocksage.domain import DatasetSnapshot, digest, encode, json_text


def create_snapshot(repo, scope, gaps=()):
    from stocksage.knowledge_processing.fusion import fusion_view
    fused = {e["event_id"]:e for code in scope.symbols for e in fusion_view(repo,code,as_of=scope.as_of,
        start_date=scope.start_date,end_date=scope.end_date)["accepted"]}
    knowledge = {r["id"]:r for code in scope.symbols for r in repo.knowledge(scope.as_of, "issuer:" + code)}
    knowledge = {k:r for k,r in knowledge.items() if not repo.document(r["document_version"])["disclosed_at"] or
                 scope.start_date <= repo.document(r["document_version"])["disclosed_at"][:10] <= scope.end_date}
    documents = [repo.document(i) for i in sorted({r["document_version"] for r in knowledge.values()} |
                                               {e["document_version"] for e in fused.values()})]
    events = [e for r in knowledge.values() for e in r["events"] if e["company_id"] in {"issuer:"+c for c in scope.symbols}]
    market = []
    for kind in ("security", "company", "alias", "price", "adjustment", "shareholding", "action", "relation", "calendar"):
        codes = (None,) if kind == "calendar" else scope.symbols
        for code in codes:
            for row in repo.market.records(kind, ts_code=code, as_of=scope.as_of, availability=scope.availability):
                if kind in {"price", "adjustment"} and not scope.start_date <= row["trade_date"] <= scope.end_date:
                    continue
                if kind == "calendar" and not scope.start_date <= row["date"] <= scope.end_date:
                    continue
                market.append(dict(kind=kind, observation_id=row["_provenance"]["observation_id"]))
    content = dict(scope=encode(scope), documents=documents, events=events, fused_events=list(fused.values()),
                   market_observations=market, gaps=list(gaps))
    sid = digest(content)
    snapshot = asdict(DatasetSnapshot(sid, created_at=repo.time(), **content))
    with repo.transaction() as db:
        old = db.execute("SELECT payload FROM ss_snapshots WHERE id=?", (sid,)).fetchone()
        if old:
            return json.loads(old[0])
        sha, ref = repo.blob(json_text(snapshot))
        snapshot["manifest_hash"], snapshot["manifest_ref"] = sha, ref
        db.execute("INSERT INTO ss_snapshots VALUES (?,?)", (sid, json_text(snapshot)))
    return snapshot


def verify_snapshot(repo, snapshot_id):
    snapshot = repo.get("snapshots", snapshot_id)
    if snapshot is None:
        raise KeyError("Unknown snapshot")
    frozen = json.loads(repo.read_blob(snapshot["manifest_ref"], snapshot["manifest_hash"]))
    if {k:v for k,v in snapshot.items() if k not in {"manifest_ref", "manifest_hash"}} != frozen:
        raise ValueError("Snapshot manifest mismatch")
    content = {k:v for k,v in frozen.items() if k not in {"snapshot_id", "created_at"}}
    if digest(content) != snapshot_id:
        raise ValueError("Snapshot identity mismatch")
    for doc in frozen["documents"]:
        repo.body(doc)
        repo.read_blob(doc["raw_ref"], doc["raw_hash"])
    for event in frozen["events"]:
        if event["processed_at"] > frozen["scope"]["as_of"] or event["summary"] != event["evidence"]["quote"]:
            raise ValueError("Snapshot event timeline/claim mismatch")
        repo.evidence(event["evidence"],frozen["scope"]["as_of"],frozen["scope"]["availability"])
    for event in frozen.get("fused_events",[]):
        if event["processed_at"] > frozen["scope"]["as_of"] or event["status"] != "accepted":
            raise ValueError("Fusion claim timeline/status mismatch")
        result = json.loads(repo.read_blob(event["result_ref"],event["result_hash"]))
        original = {k:v for k,v in event.items() if k not in {"fusion_run_id","result_hash","result_ref"}}
        if original not in result["events"] or result["run_id"] != event["fusion_run_id"]:
            raise ValueError("Fusion claim differs from reviewed result")
        for reference in event["evidence"]:
            repo.evidence(reference,frozen["scope"]["as_of"],frozen["scope"]["availability"])
    raw_ids = set()
    with repo.transaction() as db:
        for record in frozen["market_observations"]:
            row = db.execute("SELECT * FROM kb_records WHERE observation_id=?", (record["observation_id"],)).fetchone()
            if not row:
                raise ValueError("Snapshot observation missing")
            if digest([row["kind"], row["natural_key"], row["request_id"], json.loads(row["payload_json"])]) != record["observation_id"]:
                raise ValueError("Market observation integrity failure")
            raw_ids.add(row["request_id"])
        for rid in raw_ids:
            row = db.execute("SELECT raw_ref,sha256 FROM kb_requests WHERE request_id=?", (rid,)).fetchone()
            import hashlib
            from pathlib import Path
            if hashlib.sha256(Path(row[0]).read_bytes()).hexdigest() != row[1]:
                raise ValueError("Market raw integrity failure")
    return frozen
