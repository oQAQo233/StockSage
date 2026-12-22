"""Additive schema over the existing kb_* market tables. Never calls demo storage."""
from contextlib import closing, contextmanager
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import re

from stocksage.domain import DocumentVersion, EvidenceRef, digest, json_text, now, utc
from stocksage.tushare import MarketKnowledgeBase


SCHEMA = """
CREATE TABLE IF NOT EXISTS ss_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ss_documents(id TEXT PRIMARY KEY, document_id TEXT NOT NULL,
    observed_at TEXT NOT NULL, processed_at TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ss_knowledge(id TEXT PRIMARY KEY, document_version TEXT NOT NULL REFERENCES ss_documents(id),
    processed_at TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ss_snapshots(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ss_jobs(id TEXT PRIMARY KEY, idem_key TEXT UNIQUE NOT NULL, status TEXT NOT NULL,
    updated_at TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ss_sessions(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ss_tools(id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,
    created_at TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ss_model_cache(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ss_model_calls(id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, payload TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ss_document_time ON ss_documents(observed_at, processed_at);
CREATE INDEX IF NOT EXISTS ss_knowledge_time ON ss_knowledge(document_version, processed_at);
CREATE TABLE IF NOT EXISTS ss_link_runs(id TEXT PRIMARY KEY, created_at TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ss_news_switches(
    seq INTEGER PRIMARY KEY, activated_at TEXT NOT NULL, run_id TEXT NOT NULL REFERENCES ss_link_runs(id));
CREATE TABLE IF NOT EXISTS ss_entity_links(id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES ss_link_runs(id),
    processed_at TEXT NOT NULL, payload TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ss_link_run ON ss_entity_links(run_id, processed_at);
CREATE TABLE IF NOT EXISTS ss_fusion_runs(id TEXT PRIMARY KEY, created_at TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ss_fusion_documents(id TEXT PRIMARY KEY, run_id TEXT NOT NULL,
    article_id TEXT NOT NULL, processed_at TEXT NOT NULL, payload TEXT NOT NULL,
    UNIQUE(run_id, article_id));
"""


class Repository:
    def __init__(self, config, clock=now):
        self.config, self.clock = config, clock
        self.market = MarketKnowledgeBase(config.database)
        config.artifacts.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            version = db.execute("SELECT name FROM sqlite_master WHERE name='ss_migrations'").fetchone()
            if version and db.execute("SELECT MAX(version) FROM ss_migrations").fetchone()[0] not in (None, 1):
                raise ValueError("Unsupported foundation schema")
            db.executescript(SCHEMA)
            db.execute("INSERT OR IGNORE INTO ss_migrations VALUES (1,?)", (self.time(),))

    def time(self):
        return utc(self.clock())

    @contextmanager
    def transaction(self):
        with closing(self.market.connect()) as db, db:
            yield db

    def blob(self, data):
        if isinstance(data, str):
            data = data.encode("utf-8")
        sha = hashlib.sha256(data).hexdigest()
        path = self.config.artifacts / "blobs" / sha[:2] / sha
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("xb") as out:
                out.write(data)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ValueError("Immutable blob integrity failure")
        return sha, str(path)

    def read_blob(self, ref, sha):
        path = Path(ref).resolve()
        if not path.is_relative_to(self.config.artifacts) or path.is_symlink():
            raise ValueError("Blob outside artifact root")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError("Blob integrity failure")
        return data

    def ingest_document(self, *, source, url, title, body, raw=None, disclosed_at=None,
                        business_date=None, media_type="text/markdown"):
        if not isinstance(body, str) or not body.strip():
            raise ValueError("Document body required")
        disclosed = utc(disclosed_at) if disclosed_at else None
        if business_date:
            from stocksage.domain import day
            business_date = day(business_date)
        observed = self.time()  # caller cannot backdate an import
        raw_hash, raw_ref = self.blob(raw if raw is not None else body)
        body_hash, body_ref = self.blob(body)
        from stocksage.news_knowledge.dedup import canonicalize_url
        document_id = digest([source, canonicalize_url(url)])
        version_id = digest([document_id, raw_hash, body_hash, title, disclosed, business_date, media_type])
        doc = DocumentVersion(version_id, document_id, source, url, title, body_hash, raw_hash,
                              raw_ref, body_ref, observed, observed, disclosed, business_date, media_type)
        with self.transaction() as db:
            db.execute("INSERT OR IGNORE INTO ss_documents VALUES (?,?,?,?,?)", (version_id, document_id, observed, observed, json_text(asdict(doc))))
        return self.document(version_id)

    def document(self, version_id):
        with self.transaction() as db:
            row = db.execute("SELECT payload FROM ss_documents WHERE id=?", (version_id,)).fetchone()
        if row is None:
            raise KeyError("Unknown document version")
        return json.loads(row[0])

    def body(self, doc):
        return self.read_blob(doc["body_ref"], doc["body_hash"]).decode("utf-8")

    @staticmethod
    def available(doc, as_of, availability="observed"):
        cutoff = utc(as_of)
        if availability not in {"observed", "disclosed_assumption"}:
            raise ValueError("Unknown availability")
        # Even an explicit disclosure assumption never backdates processing/association.
        observed = doc["disclosed_at"] if availability == "disclosed_assumption" and doc["disclosed_at"] else doc["observed_at"]
        return utc(observed) <= cutoff and utc(doc["processed_at"]) <= cutoff and (not doc["disclosed_at"] or utc(doc["disclosed_at"]) <= cutoff)

    def documents(self, as_of, query="", availability="observed", limit=30, start_date=None, end_date=None, offset=0):
        with self.transaction() as db:
            docs = [json.loads(r[0]) for r in db.execute("SELECT payload FROM ss_documents ORDER BY observed_at,id")]
        return [d for d in docs if self.available(d, as_of, availability) and
                (not d["disclosed_at"] or (not start_date or d["disclosed_at"][:10] >= start_date) and
                 (not end_date or d["disclosed_at"][:10] <= end_date)) and
                (not query or query.casefold() in (d["title"] + "\n" + self.body(d)).casefold())][offset:offset+limit]

    def evidence(self, ref, as_of, availability="observed"):
        ref = EvidenceRef(**ref) if isinstance(ref, dict) else ref
        if ref.page is not None:
            raise ValueError("Page mapping unavailable; use paragraph and character positions")
        doc = self.document(ref.version_id)
        if not self.available(doc, as_of, availability):
            raise ValueError("Evidence unavailable at cutoff")
        body = self.body(doc)
        paragraphs = [(m.start(), m.end()) for m in re.finditer(r"[^\n]+", body)]
        if ref.paragraph > len(paragraphs):
            raise ValueError("Evidence paragraph out of bounds")
        start, end = paragraphs[ref.paragraph - 1]
        if not start <= ref.start < ref.end <= end or body[ref.start:ref.end] != ref.quote:
            raise ValueError("Evidence quote/location mismatch")
        return dict(reference=asdict(ref), source=doc["source"], url=doc["url"], title=doc["title"],
                    body_hash=doc["body_hash"], raw_hash=doc["raw_hash"], observed_at=doc["observed_at"], disclosed_at=doc["disclosed_at"])

    def knowledge(self, as_of, company_id=None):
        cutoff = utc(as_of)
        with self.transaction() as db:
            rows = [json.loads(r[0]) for r in db.execute("SELECT payload FROM ss_knowledge WHERE processed_at<=? ORDER BY processed_at,id", (cutoff,))]
        latest = {}
        for row in rows:
            if self.available(self.document(row["document_version"]), cutoff):
                latest[row["document_version"]] = row
        if company_id:
            latest = {k:v for k,v in latest.items() if any(e["company_id"] == company_id for e in v["events"]) or
                      any(m["company_id"] == company_id for m in v["mentions"])}
        return list(latest.values())

    def document_ids(self, as_of, start_date, end_date):
        """Metadata-only worklist, frozen into a job checkpoint before bounded processing."""
        with self.transaction() as db:
            docs = [json.loads(r[0]) for r in db.execute("SELECT payload FROM ss_documents ORDER BY observed_at,id")]
        return [d["version_id"] for d in docs if self.available(d,as_of) and
                (not d["disclosed_at"] or start_date <= d["disclosed_at"][:10] <= end_date)]

    def put_knowledge(self, payload):
        with self.transaction() as db:
            db.execute("INSERT OR IGNORE INTO ss_knowledge VALUES (?,?,?,?)", (payload["id"], payload["document_version"], payload["processed_at"], json_text(payload)))

    def get(self, table, key):
        if table not in {"jobs", "sessions", "snapshots", "model_cache"}:
            raise ValueError("Unknown store")
        with self.transaction() as db:
            row = db.execute(f"SELECT payload FROM ss_{table} WHERE id=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_session(self, session):
        with self.transaction() as db:
            db.execute("INSERT INTO ss_sessions VALUES (?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload", (session["id"], json_text(session)))

    def log(self, kind, payload, session_id=None):
        with self.transaction() as db:
            if kind == "tool":
                db.execute("INSERT INTO ss_tools(session_id,created_at,payload) VALUES (?,?,?)", (session_id, self.time(), json_text(payload)))
            elif kind == "model":
                db.execute("INSERT INTO ss_model_calls(created_at,payload) VALUES (?,?)", (self.time(), json_text(payload)))
            else:
                raise ValueError("Unknown log kind")
