"""Content-addressed manifests retain the exact versions used by a report."""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path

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
    request_ids = set()
    for kind in ("security", "company", "alias", "price", "adjustment", "shareholding", "action", "relation", "calendar"):
        codes = (None,) if kind == "calendar" else scope.symbols
        for code in codes:
            for row in repo.market.records(kind, ts_code=code, as_of=scope.as_of, availability=scope.availability):
                if kind in {"price", "adjustment"} and not scope.start_date <= row["trade_date"] <= scope.end_date:
                    continue
                if kind == "calendar" and not scope.start_date <= row["date"] <= scope.end_date:
                    continue
                source = row["_provenance"]
                request_ids.add(source["request_id"])
                market.append(dict(kind=kind, observation_id=source["observation_id"],
                                   observed_at=source["observed_at"]))
    # Bind each raw response once, regardless of how many observations it produced.
    with repo.transaction() as db:
        raw_hashes = {rid: _request(db, rid)["sha256"] for rid in sorted(request_ids)}
    content: dict = dict(scope=encode(scope), documents=documents, events=events, fused_events=list(fused.values()),
                   market_observations=market, market_raw_hashes=raw_hashes, gaps=list(gaps))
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


def _request(db, request_id):
    row = db.execute("SELECT raw_ref,sha256 FROM kb_requests WHERE request_id=?", (request_id,)).fetchone()
    if row is None:
        raise ValueError("Snapshot market request missing")
    return row


def verify_snapshot(repo, snapshot_id):
    snapshot = repo.get("snapshots", snapshot_id)
    if snapshot is None:
        raise KeyError("Unknown snapshot")
    frozen = json.loads(repo.read_blob(snapshot["manifest_ref"], snapshot["manifest_hash"]))
    if {k:v for k,v in snapshot.items() if k not in {"manifest_ref", "manifest_hash"}} != frozen:
        raise ValueError("Snapshot manifest mismatch")
    content = {k:v for k,v in frozen.items() if k not in {"snapshot_id", "created_at"}}
    if frozen["snapshot_id"] != snapshot_id or digest(content) != snapshot_id:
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
            if row["kind"] != record["kind"] or ("observed_at" in record and row["observed_at"] != record["observed_at"]):
                raise ValueError("Snapshot market observation metadata changed")
            if digest([row["kind"], row["natural_key"], row["request_id"], json.loads(row["payload_json"])]) != record["observation_id"]:
                raise ValueError("Market observation integrity failure")
            raw_ids.add(row["request_id"])
        # Historical manifests predate the independent copy of request hashes.
        hashes = frozen.get("market_raw_hashes")
        if hashes is not None and set(hashes) != raw_ids:
            raise ValueError("Snapshot market request set changed")
        for rid in raw_ids:
            row = _request(db, rid)
            if hashes is not None and hashes[rid] != row["sha256"]:
                raise ValueError("Snapshot market raw version changed")
            if hashlib.sha256(Path(row["raw_ref"]).read_bytes()).hexdigest() != row["sha256"]:
                raise ValueError("Market raw integrity failure")
    return frozen
