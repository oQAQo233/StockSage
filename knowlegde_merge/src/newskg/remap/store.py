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
    disposition TEXT NOT NULL CHECK (disposition IN ('property','action','other')),
    relation_class TEXT,
    relation_uri TEXT,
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
CREATE TABLE IF NOT EXISTS property_value_nodes (
    value_id TEXT PRIMARY KEY,
    node_type TEXT NOT NULL,
    node_uri TEXT NOT NULL,
    name TEXT NOT NULL,
    value TEXT NOT NULL,
    triple_id TEXT NOT NULL,
    subject TEXT,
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
    edge_kind TEXT NOT NULL CHECK (edge_kind IN ('property','action_role','property_value','property_value_field')),
    triple_id TEXT NOT NULL,
    action_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_triple_remap_disp ON triple_remap(disposition);
CREATE INDEX IF NOT EXISTS idx_edges_triple ON relation_edges(triple_id);
CREATE INDEX IF NOT EXISTS idx_pv_triple ON property_value_nodes(triple_id);
"""


def _table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


def _migrate_legacy_schema(conn: sqlite3.Connection) -> None:
    """把 v1 输出库迁移为纯 Schema.org 结构，不请求模型。

    v1 的 state 改为 property。v1 的 attribute 按清理后的 schema.org 语义拆开：
    - alternateName / sameAs / startTime / endTime / datePublished 成为普通 Property；
    - PropertyValue 改为 additionalProperty（重建时生成 PropertyValue 节点）；
    - other 属性并入 other（不生成边，记录为未映射）。
    """
    conn.commit()
    conn.execute("DROP INDEX IF EXISTS idx_triple_remap_disp")
    conn.execute("DROP INDEX IF EXISTS idx_edges_triple")
    conn.execute("ALTER TABLE triple_remap RENAME TO triple_remap_legacy_v1")
    conn.execute("DROP TABLE IF EXISTS relation_edges")
    conn.execute("DROP TABLE IF EXISTS property_value_nodes")
    conn.commit()
    conn.executescript(DDL)

    old_rows = conn.execute("SELECT * FROM triple_remap_legacy_v1").fetchall()
    for r in old_rows:
        disposition = r["disposition"]
        relation_class = r["relation_class"]
        relation_uri = r["relation_uri"]
        reverse = r["reverse"] or 0
        subject_role = r["subject_role"]
        object_role = r["object_role"]
        action_node = r["action_node"]
        if disposition == "state":
            disposition = "property"
            # 保留模型在 v1 中给出的方向判断；不能按属性类别一律翻转。
            reverse = 1 if (reverse and relation_class in vocab.REVERSIBLE_PROPERTIES) else 0
        elif disposition == "attribute":
            attr = (r["attribute_class"] or "").strip()
            subject_role = object_role = action_node = None
            reverse = 0
            if attr in vocab.VALUE_PROPERTIES:
                disposition = "property"
                relation_class = attr
                relation_uri = vocab.PROPERTY_BY_NAME[attr].uri
            elif attr == "PropertyValue":
                disposition = "property"
                relation_class = vocab.ADDITIONAL_PROPERTY
                relation_uri = vocab.PROPERTY_BY_NAME[vocab.ADDITIONAL_PROPERTY].uri
            else:
                disposition, relation_class, relation_uri = "other", None, None
        elif disposition not in ("action", "other"):
            disposition, relation_class, relation_uri = "other", None, None
        conn.execute(
            "INSERT INTO triple_remap(triple_id,disposition,relation_class,relation_uri,reverse,"
            "subject_role,object_role,action_node,confidence,context,llm_quote,rationale,model,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                r["triple_id"],
                disposition,
                relation_class,
                relation_uri,
                reverse,
                subject_role,
                object_role,
                action_node,
                r["confidence"],
                r["context"],
                r["llm_quote"],
                r["rationale"],
                r["model"],
                r["created_at"],
            ),
        )
    conn.execute("DROP TABLE triple_remap_legacy_v1")
    set_meta(conn, "schema_version", "2")
    set_meta(conn, "legacy_migrated_at", now_iso())
    conn.commit()
    rebuild_derived(conn)


def ensure_schema(conn: sqlite3.Connection) -> None:
    cols = _table_columns(conn, "triple_remap")
    if cols and ("attribute_class" in cols or "attribute_uri" in cols):
        _migrate_legacy_schema(conn)
        return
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
    relation_class = relation_uri = None
    reverse = 0
    subject_role = object_role = action_node = None
    if mode == "property":
        relation_class = data["class"]
        relation_uri = vocab.PROPERTY_BY_NAME[relation_class].uri
        reverse = 1 if data.get("rev") and relation_class in vocab.REVERSIBLE_PROPERTIES else 0
    elif mode == "action":
        relation_class = data["class"]
        relation_uri = vocab.ACTION_BY_NAME[relation_class].uri
        subject_role = data["srole"]
        object_role = data["orole"]
        action_node = f"urn:newskg:action:{triple_id}"
    elif mode != "other":
        raise ValueError(f"未知处置：{mode}")
    conn.execute(
        "INSERT OR REPLACE INTO triple_remap(triple_id,disposition,relation_class,relation_uri,reverse,"
        "subject_role,object_role,action_node,confidence,context,llm_quote,rationale,model,created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            triple_id,
            mode,
            relation_class,
            relation_uri,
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
    """从 triple_remap + 原始三元组重建动作节点、PropertyValue 节点与关系边。"""
    rows = conn.execute(
        "SELECT tr.*, t.subject, t.predicate, t.object, t.article_id "
        "FROM triple_remap tr JOIN source_triples t ON t.triple_id=tr.triple_id "
        "ORDER BY t.triple_id"
    ).fetchall()
    conn.execute("DELETE FROM action_nodes")
    conn.execute("DELETE FROM property_value_nodes")
    conn.execute("DELETE FROM relation_edges")
    property_edges = action_role_edges = property_value_edges = property_value_field_edges = 0
    action_nodes = property_value_nodes = 0
    for r in rows:
        if r["disposition"] == "property" and r["relation_uri"]:
            if r["relation_class"] == vocab.ADDITIONAL_PROPERTY:
                if not (r["subject"] and r["predicate"] and r["object"]):
                    continue
                node_id = f"urn:newskg:property_value:{r['triple_id']}"
                conn.execute(
                    "INSERT INTO property_value_nodes(value_id,node_type,node_uri,name,value,triple_id,"
                    "subject,article_id,confidence,llm_quote,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        node_id,
                        vocab.PROPERTY_VALUE_CLASS.name,
                        vocab.PROPERTY_VALUE_CLASS.uri,
                        r["predicate"],
                        r["object"],
                        r["triple_id"],
                        r["subject"],
                        r["article_id"],
                        r["confidence"],
                        r["llm_quote"],
                        r["created_at"],
                    ),
                )
                conn.execute(
                    "INSERT INTO relation_edges(source,predicate,target,edge_kind,triple_id,action_id) "
                    "VALUES (?,?,?,?,?,?)",
                    (r["subject"], r["relation_uri"], node_id, "property_value", r["triple_id"], None),
                )
                for field, target in (("name", r["predicate"]), ("value", r["object"])):
                    conn.execute(
                        "INSERT INTO relation_edges(source,predicate,target,edge_kind,triple_id,action_id) "
                        "VALUES (?,?,?,?,?,?)",
                        (
                            node_id,
                            vocab.PROPERTY_VALUE_FIELD_BY_NAME[field].uri,
                            target,
                            "property_value_field",
                            r["triple_id"],
                            None,
                        ),
                    )
                    property_value_field_edges += 1
                property_value_nodes += 1
                property_value_edges += 1
                continue
            s, o = (r["object"], r["subject"]) if r["reverse"] else (r["subject"], r["object"])
            if s and o:
                conn.execute(
                    "INSERT INTO relation_edges(source,predicate,target,edge_kind,triple_id,action_id) "
                    "VALUES (?,?,?,?,?,?)",
                    (s, r["relation_uri"], o, "property", r["triple_id"], None),
                )
                property_edges += 1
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
            action_nodes += 1
            for role_field, target in (("subject_role", r["subject"]), ("object_role", r["object"])):
                role = r[role_field]
                if role in vocab.ROLE_BY_NAME and target:
                    conn.execute(
                        "INSERT INTO relation_edges(source,predicate,target,edge_kind,triple_id,action_id) "
                        "VALUES (?,?,?,?,?,?)",
                        (action_id, vocab.ROLE_BY_NAME[role].uri, target, "action_role", r["triple_id"], action_id),
                    )
                    action_role_edges += 1
    conn.commit()
    return {
        "action_nodes": action_nodes,
        "property_value_nodes": property_value_nodes,
        "property_edges": property_edges,
        "action_role_edges": action_role_edges,
        "property_value_edges": property_value_edges,
        "property_value_field_edges": property_value_field_edges,
    }
