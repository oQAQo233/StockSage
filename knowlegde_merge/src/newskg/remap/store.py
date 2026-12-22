"""重映射输出库的建表、缓存、写回和派生关系边。"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import vocab


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path | str) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA journal_mode = WAL")
    # Windows 上 SQLite 建大排序临时文件时可能受本机 TEMP 重定向影响而报
    # “unable to open database file”；把排序临时表放在内存，数据量很小。
    conn.execute("PRAGMA temp_store = MEMORY")
    return conn


DDL = """
CREATE TABLE IF NOT EXISTS remap_meta (
    key TEXT PRIMARY KEY,
    value TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS llm_cache (
    cache_key TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_sha TEXT NOT NULL,
    response_text TEXT NOT NULL,
    usage_json TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS llm_calls (
    call_id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    cache_key TEXT,
    model TEXT,
    status TEXT NOT NULL,
    prompt_tokens INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    cost REAL DEFAULT 0,
    error TEXT,
    elapsed_s REAL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS remap_failures (
    kind TEXT NOT NULL,
    item TEXT NOT NULL,
    reason TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (kind, item)
);
CREATE TABLE IF NOT EXISTS source_triples (
    triple_id TEXT PRIMARY KEY,
    subject TEXT,
    predicate TEXT,
    object TEXT,
    article_id TEXT,
    published_at TEXT,
    source TEXT
);
CREATE TABLE IF NOT EXISTS entity_remap (
    entity TEXT PRIMARY KEY,
    primary_type TEXT,
    primary_uri TEXT,
    secondary_types TEXT,
    confidence REAL,
    context TEXT,
    llm_quote TEXT,
    rationale TEXT,
    model TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS triple_remap (
    triple_id TEXT PRIMARY KEY,
    disposition TEXT NOT NULL CHECK (disposition IN ('state','action','attribute','other')),
    relation_class TEXT,
    relation_uri TEXT,
    attribute_class TEXT,
    attribute_uri TEXT,
    reverse INTEGER NOT NULL DEFAULT 0,
    subject_role TEXT,
    object_role TEXT,
    action_node TEXT,
    confidence REAL,
    context TEXT,
    llm_quote TEXT,
    rationale TEXT,
    model TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS action_nodes (
    action_id TEXT PRIMARY KEY,
    action_type TEXT NOT NULL,
    action_uri TEXT NOT NULL,
    name TEXT,
    triple_id TEXT NOT NULL,
    subject TEXT,
    object TEXT,
    article_id TEXT,
    confidence REAL,
    llm_quote TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS relation_edges (
    edge_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    predicate TEXT NOT NULL,
    target TEXT NOT NULL,
    edge_kind TEXT NOT NULL CHECK (edge_kind IN ('state','action_role')),
    triple_id TEXT NOT NULL,
    action_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_triple_remap_disp ON triple_remap(disposition);
CREATE INDEX IF NOT EXISTS idx_edges_triple ON relation_edges(triple_id);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(DDL)
    conn.commit()


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO remap_meta(key,value,updated_at) VALUES (?,?,?)",
        (key, value, now_iso()),
    )


def get_meta(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM remap_meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def prompt_key(kind: str, model: str, prompt_sha: str) -> str:
    return hashlib.sha1(f"{kind}|{model}|{prompt_sha}".encode("utf-8")).hexdigest()


def get_cache(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT response_text FROM llm_cache WHERE cache_key=?", (key,)).fetchone()
    return row["response_text"] if row else None


def put_cache(
    conn: sqlite3.Connection,
    key: str,
    kind: str,
    model: str,
    prompt_sha: str,
    response_text: str,
    usage: dict | None,
) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO llm_cache(cache_key,kind,model,prompt_sha,response_text,usage_json,created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (key, kind, model, prompt_sha, response_text, json.dumps(usage or {}, ensure_ascii=False), now_iso()),
    )


def log_call(
    conn: sqlite3.Connection,
    *,
    kind: str,
    cache_key: str | None,
    model: str,
    status: str,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cost: float = 0.0,
    error: str = "",
    elapsed_s: float | None = None,
) -> None:
    conn.execute(
        "INSERT INTO llm_calls(kind,cache_key,model,status,prompt_tokens,completion_tokens,cost,error,elapsed_s,created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (kind, cache_key, model, status, prompt_tokens, completion_tokens, cost, error[:1000], elapsed_s, now_iso()),
    )


def record_failure(conn: sqlite3.Connection, kind: str, item: str, reason: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO remap_failures(kind,item,reason,created_at) VALUES (?,?,?,?)",
        (kind, item, reason[:500], now_iso()),
    )


def clear_failure(conn: sqlite3.Connection, kind: str, item: str) -> None:
    conn.execute("DELETE FROM remap_failures WHERE kind=? AND item=?", (kind, item))


def save_entity(conn: sqlite3.Connection, entity: str, data: dict, context: str, model: str) -> None:
    primary = data.get("type")
    uri = vocab.ENTITY_BY_NAME[primary].uri if primary else None
    extra = data.get("extra") or []
    if not isinstance(extra, list):
        extra = []
    extra = [x for x in extra if isinstance(x, str) and x in vocab.ENTITY_BY_NAME and x != primary]
    conn.execute(
        "INSERT OR REPLACE INTO entity_remap(entity,primary_type,primary_uri,secondary_types,confidence,context,"
        "llm_quote,rationale,model,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            entity,
            primary,
            uri,
            json.dumps(sorted(set(extra)), ensure_ascii=False),
            data.get("conf"),
            context,
            data.get("quote") or "",
            data.get("rationale") or "",
            model,
            now_iso(),
        ),
    )


def save_triple(
    conn: sqlite3.Connection,
    triple_id: str,
    data: dict,
    context: str,
    model: str,
) -> None:
    mode = data["mode"]
    relation_class = relation_uri = attribute_class = attribute_uri = None
    reverse = 0
    subject_role = object_role = action_node = None
    if mode == "state":
        relation_class = data["class"]
        relation_uri = vocab.STATIC_BY_NAME[relation_class].uri
        reverse = 1 if data.get("rev") else 0
    elif mode == "action":
        relation_class = data["class"]
        relation_uri = vocab.ACTION_BY_NAME[relation_class].uri
        subject_role = data["srole"]
        object_role = data["orole"]
        action_node = f"urn:newskg:action:{triple_id}"
    elif mode == "attribute":
        attribute_class = data["class"]
        attribute_uri = (
            "" if attribute_class == "other" else vocab.ATTRIBUTE_BY_NAME[attribute_class].uri
        )
    conn.execute(
        "INSERT OR REPLACE INTO triple_remap(triple_id,disposition,relation_class,relation_uri,attribute_class,"
        "attribute_uri,reverse,subject_role,object_role,action_node,confidence,context,llm_quote,rationale,model,created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            triple_id,
            mode,
            relation_class,
            relation_uri,
            attribute_class,
            attribute_uri,
            reverse,
            subject_role,
            object_role,
            action_node,
            data.get("conf"),
            context,
            data.get("quote") or "",
            data.get("rationale") or "",
            model,
            now_iso(),
        ),
    )


def rebuild_derived(conn: sqlite3.Connection) -> dict:
    """从 triple_remap + 输入库的原始三元组重建 action_nodes / relation_edges。"""
    rows = conn.execute(
        "SELECT tr.*, t.subject, t.predicate, t.object, t.article_id "
        "FROM triple_remap tr JOIN source_triples t ON t.triple_id=tr.triple_id "
        "ORDER BY t.triple_id"
    ).fetchall()
    conn.execute("DELETE FROM action_nodes")
    conn.execute("DELETE FROM relation_edges")
    state_edges = action_edges = 0
    for r in rows:
        if r["disposition"] == "state" and r["relation_uri"]:
            s, o = (r["object"], r["subject"]) if r["reverse"] else (r["subject"], r["object"])
            if s and o:
                conn.execute(
                    "INSERT INTO relation_edges(source,predicate,target,edge_kind,triple_id,action_id) "
                    "VALUES (?,?,?,?,?,?)",
                    (s, r["relation_uri"], o, "state", r["triple_id"], None),
                )
                state_edges += 1
        elif r["disposition"] == "action" and r["relation_uri"] and r["action_node"]:
            action_id = r["action_node"]
            conn.execute(
                "INSERT OR REPLACE INTO action_nodes(action_id,action_type,action_uri,name,triple_id,subject,object,"
                "article_id,confidence,llm_quote,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    action_id,
                    r["relation_class"],
                    r["relation_uri"],
                    r["predicate"],
                    r["triple_id"],
                    r["subject"],
                    r["object"],
                    r["article_id"],
                    r["confidence"],
                    r["llm_quote"],
                    r["created_at"],
                ),
            )
            for role_field, target in (("subject_role", r["subject"]), ("object_role", r["object"])):
                role = r[role_field]
                if role in vocab.ROLE_BY_NAME and target:
                    conn.execute(
                        "INSERT INTO relation_edges(source,predicate,target,edge_kind,triple_id,action_id) "
                        "VALUES (?,?,?,?,?,?)",
                        (action_id, vocab.ROLE_BY_NAME[role].uri, target, "action_role", r["triple_id"], action_id),
                    )
                    action_edges += 1
    conn.commit()
    return {"state_edges": state_edges, "action_edges": action_edges}
