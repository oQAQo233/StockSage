"""Schema.org 重映射流水线：读源库 → LLM 标注 → 写派生边/报表。

运行过程中不改动输入库；输出集中在独立目录（默认 out/schema_remap）。
LLM 调用线程只负责 HTTP；SQLite 写入全部在主线程完成。
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from .. import config
from . import prompts, store, vocab
from .client import OpenCodeGoClient, RemapLLMError, RemapSettings


@dataclass
class EntityItem:
    entity: str
    context: str


@dataclass
class TripleItem:
    triple_id: str
    subject: str
    predicate: str
    object: str
    article_id: str
    context: str


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _json_load(text: str):
    """从模型输出里提取第一个合法 JSON 值；失败返回 None。"""
    if not text:
        return None
    s = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", s, re.S | re.I)
    if fence:
        s = fence.group(1).strip()
    # 先尝试整体
    try:
        return json.loads(s)
    except Exception:
        pass
    for opener, closer in (("{", "}"), ("[", "]")):
        start = s.find(opener)
        end = s.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(s[start : end + 1])
            except Exception:
                continue
    return None


def _extract_results(obj) -> list:
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        for key in ("results", "items", "data", "list"):
            val = obj.get(key)
            if isinstance(val, list):
                return val
        if "i" in obj:
            return [obj]
    return []


def _sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _parse_conf(x) -> float:
    try:
        v = float(x)
        return max(0.0, min(1.0, v))
    except Exception:
        return 0.5


def _truthy(x) -> bool:
    if isinstance(x, str):
        return x.strip().lower() in ("1", "true", "yes", "y", "是")
    return bool(x)


# ---------------------------------------------------------------------------
# 源数据读取与上下文构造
# ---------------------------------------------------------------------------


def _strip_frontmatter(text: str) -> str:
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                return "\n".join(lines[i + 1 :])
    return text


_MD_NOISE = re.compile(r"[#*_`>|]+")


def _sentences(text: str) -> list[str]:
    text = _MD_NOISE.sub(" ", _strip_frontmatter(text))
    chunks = re.split(r"(?<=[。！？!?；;])|\n+", text)
    out = []
    for c in chunks:
        c = re.sub(r"\s+", " ", c).strip()
        if 8 <= len(c) <= 400:
            out.append(c)
    return out


def _snippet(sentences: list[str], terms: list[str], limit: int = 190) -> str:
    terms = [t for t in terms if t]
    both = [s for s in sentences if len(terms) >= 2 and terms[0] in s and terms[1] in s]
    if both:
        s = both[0]
        return s[:limit]
    chosen: list[str] = []
    for t in terms:
        hits = [s for s in sentences if t and t in s and s not in chosen]
        if hits:
            chosen.append(hits[0])
    if chosen:
        return " … ".join(chosen)[:limit]
    return ""


def _read_articles(in_conn: sqlite3.Connection) -> tuple[dict[str, str], dict[str, str]]:
    """返回 (article_id -> title, article_id -> 纯正文文本)。"""
    titles: dict[str, str] = {}
    bodies: dict[str, str] = {}
    for row in in_conn.execute("SELECT article_id,title,markdown_path FROM articles"):
        aid = row["article_id"]
        titles[aid] = row["title"] or ""
        p = Path(row["markdown_path"] or "")
        if not p.is_absolute():
            p = config.ROOT / p
        try:
            bodies[aid] = p.read_text(encoding="utf-8")
        except Exception:
            bodies[aid] = ""
    return titles, bodies


def load_source_items(in_conn: sqlite3.Connection) -> tuple[list[EntityItem], list[TripleItem]]:
    """构造实体上下文和三重上下文；不读旧 entity_type / rel_family。"""
    titles, bodies = _read_articles(in_conn)
    sent_cache: dict[str, list[str]] = {}

    def sents(aid: str) -> list[str]:
        if aid not in sent_cache:
            sent_cache[aid] = _sentences(bodies.get(aid, ""))
        return sent_cache[aid]

    triples: list[TripleItem] = []
    entity_ctx: dict[str, list[str]] = defaultdict(list)
    rows = in_conn.execute(
        "SELECT triple_id,subject,predicate,object,article_id FROM triples ORDER BY triple_id"
    ).fetchall()
    for r in rows:
        aid = r["article_id"] or ""
        title = titles.get(aid, "")
        s = _snippet(sents(aid), [r["subject"], r["object"]])
        ctx_parts = []
        if title:
            ctx_parts.append(f"《{title}》")
        if s:
            ctx_parts.append(s)
        if not s:
            ctx_parts.append(f"{r['subject']}｜{r['predicate']}｜{r['object']}")
        ctx = "".join(ctx_parts)[:280]
        triples.append(
            TripleItem(
                triple_id=r["triple_id"],
                subject=r["subject"],
                predicate=r["predicate"],
                object=r["object"],
                article_id=aid,
                context=ctx,
            )
        )
        for name in (r["subject"], r["object"]):
            if len(entity_ctx[name]) < 2:
                piece = (f"《{title}》" + (s or f"{r['subject']}｜{r['predicate']}｜{r['object']}"))[:200]
                if piece not in entity_ctx[name]:
                    entity_ctx[name].append(piece)

    nodes = sorted(entity_ctx)
    entities = [
        EntityItem(entity=n, context="\n".join(entity_ctx[n])[:420])
        for n in nodes
    ]
    return entities, triples


def sync_source(conn_out: sqlite3.Connection, in_conn: sqlite3.Connection, input_path: Path) -> dict:
    """把输入库的三元组复制到输出库的 source_triples 供重建派生边使用。"""
    rows = in_conn.execute(
        "SELECT triple_id,subject,predicate,object,article_id,published_at,source FROM triples"
    ).fetchall()
    conn_out.execute("DELETE FROM source_triples")
    conn_out.executemany(
        "INSERT INTO source_triples(triple_id,subject,predicate,object,article_id,published_at,source) "
        "VALUES (?,?,?,?,?,?,?)",
        [
            (
                r["triple_id"],
                r["subject"],
                r["predicate"],
                r["object"],
                r["article_id"],
                r["published_at"],
                r["source"],
            )
            for r in rows
        ],
    )
    conn_out.commit()
    return {"source_triples": len(rows), "input": str(input_path)}


# ---------------------------------------------------------------------------
# 解析与校验
# ---------------------------------------------------------------------------


_NULLISH = {"", "null", "none", "unknown", "unset", "未标注", "其他", "other", "thing", "misc", "未知"}


def _normalize_entity_result(raw, n: int) -> tuple[int, dict] | None:
    if not isinstance(raw, dict):
        return None
    try:
        i = int(raw.get("i"))
    except Exception:
        return None
    if not (0 <= i < n):
        return None
    raw_type = raw.get("type")
    if raw_type is None or (isinstance(raw_type, str) and raw_type.strip().lower() in _NULLISH):
        primary = None
    else:
        primary = vocab.resolve_term(raw_type, vocab.ENTITY_BY_NAME)
        if primary is None:
            return None
    extra_raw = raw.get("extra") or []
    if isinstance(extra_raw, str):
        extra_raw = [extra_raw]
    extra = []
    if isinstance(extra_raw, list):
        for x in extra_raw:
            name = vocab.resolve_term(x, vocab.ENTITY_BY_NAME)
            if name and name != primary:
                extra.append(name)
    return i, {
        "type": primary,
        "extra": sorted(set(extra)),
        "conf": _parse_conf(raw.get("conf", raw.get("confidence"))),
        "quote": str(raw.get("quote") or "")[:500],
        "rationale": str(raw.get("rationale") or raw.get("reason") or "")[:500],
    }


def _normalize_relation_result(raw, n: int) -> tuple[int, dict] | None:
    if not isinstance(raw, dict):
        return None
    try:
        i = int(raw.get("i"))
    except Exception:
        return None
    if not (0 <= i < n):
        return None
    mode = str(raw.get("mode") or raw.get("disposition") or "").strip().lower()
    aliases = {"static": "property", "state": "property", "binary": "property", "event": "action", "noise": "other"}
    mode = aliases.get(mode, mode)
    if mode not in ("property", "action", "other"):
        return None
    out = {
        "mode": mode,
        "conf": _parse_conf(raw.get("conf", raw.get("confidence"))),
        "quote": str(raw.get("quote") or "")[:500],
        "rationale": str(raw.get("rationale") or raw.get("reason") or "")[:500],
    }
    if mode == "property":
        cls = vocab.resolve_term(raw.get("class"), vocab.PROPERTY_BY_NAME)
        if cls is None:
            return None
        out.update(
            {
                "class": cls,
                "rev": _truthy(raw.get("rev", raw.get("reverse", False))) and cls in vocab.REVERSIBLE_PROPERTIES,
            }
        )
    elif mode == "action":
        cls = vocab.resolve_term(raw.get("class"), vocab.ACTION_BY_NAME)
        if cls is None:
            return None
        srole = vocab.resolve_term(raw.get("srole") or raw.get("subject_role") or "agent", vocab.ROLE_BY_NAME)
        orole = vocab.resolve_term(raw.get("orole") or raw.get("object_role") or "object", vocab.ROLE_BY_NAME)
        if srole is None or orole is None:
            return None
        out.update({"class": cls, "srole": srole, "orole": orole})
    return i, out


def _parse_results(content: str, n: int, normalizer: Callable) -> dict[int, dict]:
    obj = _json_load(content)
    out: dict[int, dict] = {}
    for raw in _extract_results(obj):
        parsed = normalizer(raw, n)
        if parsed is None:
            continue
        i, data = parsed
        if i not in out:
            out[i] = data
    return out


# ---------------------------------------------------------------------------
# 并发批处理
# ---------------------------------------------------------------------------


def _batch_list(items: list, batch_size: int) -> list[list]:
    return [items[i : i + batch_size] for i in range(0, len(items), batch_size)]


def _ask_encode(system: str, user: str) -> str:
    return system + "\n\n" + user


def _run_llm_batches(
    conn: sqlite3.Connection,
    client: OpenCodeGoClient,
    *,
    kind: str,
    system: str,
    batches: list[list],
    make_user: Callable[[list], str],
    normalizer: Callable,
    key_of: Callable,
    save_batch: Callable[[list, dict[int, dict]], int],
    workers: int,
    model: str,
    log_every: int = 10,
) -> dict:
    """处理一批已经切好的 batch；返回 accepted count 等。"""
    total = sum(len(b) for b in batches)
    done = 0
    started = time.time()
    # 先把 cache 命中的在本地处理，未命中的同时请求
    pending = []
    cache_hits = 0
    for batch in batches:
        user = make_user(batch)
        enc = _ask_encode(system, user)
        sha = _sha1(enc)
        ck = store.prompt_key(kind, model, sha)
        cached = store.get_cache(conn, ck)
        if cached is not None:
            parsed = _parse_results(cached, len(batch), normalizer)
            if parsed:
                accepted = save_batch(batch, parsed)
                if accepted:
                    done += accepted
                    cache_hits += 1
                    continue
        pending.append((batch, user, sha, ck))

    _log(
        f"[{kind}] total={total} cache_batches={cache_hits} pending_batches={len(pending)} "
        f"workers={workers} model={model}"
    )
    call_errors = 0
    accepted_batches = 0
    if pending:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            futs = {}
            for batch, user, sha, ck in pending:
                futs[ex.submit(client.chat, system, user)] = (batch, user, sha, ck, time.time())
            completed = 0
            for fut in as_completed(futs):
                batch, user, sha, ck, t0 = futs[fut]
                completed += 1
                try:
                    reply = fut.result()
                except Exception as exc:  # noqa: BLE001
                    call_errors += 1
                    store.log_call(
                        conn,
                        kind=kind,
                        cache_key=ck,
                        model=model,
                        status="error",
                        error=f"{type(exc).__name__}: {exc}",
                        elapsed_s=time.time() - t0,
                    )
                    conn.commit()
                    if completed % max(1, log_every) == 0:
                        _log(f"[{kind}] completed {completed}/{len(pending)} calls, errors={call_errors}, done_items={done}/{total}")
                    continue
                parsed = _parse_results(reply.content, len(batch), normalizer)
                accepted = save_batch(batch, parsed) if parsed else 0
                store.log_call(
                    conn,
                    kind=kind,
                    cache_key=ck,
                    model=model,
                    status="ok" if accepted else "invalid",
                    prompt_tokens=reply.prompt_tokens,
                    completion_tokens=reply.completion_tokens,
                    cost=reply.cost,
                    error="" if accepted else f"无可接受结果：{reply.content[:300]}",
                    elapsed_s=time.time() - t0,
                )
                if accepted:
                    store.put_cache(conn, ck, kind, model, sha, reply.content, reply.raw_usage)
                    done += accepted
                    accepted_batches += 1
                    for b in batch:
                        store.clear_failure(conn, kind, key_of(b))
                else:
                    # 不缓存全空结果，允许下一轮/下次重试
                    for b in batch:
                        store.record_failure(conn, kind, key_of(b), "模型输出无法解析或无可接受项")
                conn.commit()
                if completed % max(1, log_every) == 0 or completed == len(pending):
                    elapsed = time.time() - started
                    rate = done / elapsed if elapsed > 0 else 0
                    _log(
                        f"[{kind}] completed {completed}/{len(pending)} calls, "
                        f"done_items={done}/{total}, errors={call_errors}, "
                        f"elapsed={elapsed:.0f}s, {rate:.1f} items/s"
                    )
    return {
        "total": total,
        "done": done,
        "pending_calls": len(pending),
        "cache_batches": cache_hits,
        "accepted_batches": accepted_batches,
        "call_errors": call_errors,
        "elapsed_s": round(time.time() - started, 1),
    }


def _run_stage(
    conn: sqlite3.Connection,
    client: OpenCodeGoClient,
    *,
    kind: str,
    items: list,
    system: str,
    make_user: Callable,
    make_payload_item: Callable,
    normalizer: Callable,
    key_of: Callable,
    save_batch: Callable,
    batch_size: int,
    workers: int,
    limit: int | None,
    force: bool,
    rounds: int,
    model: str,
) -> dict:
    table = "entity_remap" if kind == "entities" else "triple_remap"
    id_col = "entity" if kind == "entities" else "triple_id"
    if force:
        conn.execute(f"DELETE FROM {table}")
        conn.execute("DELETE FROM remap_failures WHERE kind=?", (kind,))
        conn.commit()
    done_keys = {r[0] for r in conn.execute(f"SELECT {id_col} FROM {table}")}
    pending = [x for x in items if key_of(x) not in done_keys]
    if limit is not None:
        pending = pending[:limit]
    summary = {"kind": kind, "remaining": len(pending), "rounds": []}
    for rnd in range(1, rounds + 1):
        if not pending:
            break
        batches = _batch_list(pending, batch_size)

        def _save(batch, parsed):
            accepted = 0
            for i, data in parsed.items():
                item = batch[i]
                save_batch(item, data)
                accepted += 1
            if accepted:
                conn.commit()
            return accepted

        stats = _run_llm_batches(
            conn,
            client,
            kind=kind,
            system=system,
            batches=batches,
            make_user=make_user,
            normalizer=normalizer,
            key_of=key_of,
            save_batch=_save,
            workers=workers,
            model=model,
            log_every=5,
        )
        summary["rounds"].append(stats)
        done_keys = {r[0] for r in conn.execute(f"SELECT {id_col} FROM {table}")}
        pending = [x for x in pending if key_of(x) not in done_keys]
        _log(f"[{kind}] round {rnd} finished; still pending={len(pending)}")
    summary["remaining_after"] = len(pending)
    if kind == "entities":
        summary["typed"] = conn.execute(
            "SELECT COUNT(*) FROM entity_remap WHERE primary_type IS NOT NULL"
        ).fetchone()[0]
        summary["untyped"] = conn.execute(
            "SELECT COUNT(*) FROM entity_remap WHERE primary_type IS NULL"
        ).fetchone()[0]
    else:
        summary["dispositions"] = dict(
            conn.execute("SELECT disposition,COUNT(*) FROM triple_remap GROUP BY disposition").fetchall()
        )
    return summary


def run_entities(
    conn: sqlite3.Connection,
    client: OpenCodeGoClient,
    entities: list[EntityItem],
    *,
    batch_size: int = 24,
    workers: int = 4,
    limit: int | None = None,
    force: bool = False,
    rounds: int = 2,
    model: str,
) -> dict:
    return _run_stage(
        conn,
        client,
        kind="entities",
        items=entities,
        system=prompts.ENTITY_SYSTEM,
        make_user=lambda batch: prompts.entity_user(
            [
                {"i": i, "name": item.entity, "ctx": [item.context] if item.context else []}
                for i, item in enumerate(batch)
            ]
        ),
        make_payload_item=lambda item: None,
        normalizer=_normalize_entity_result,
        key_of=lambda item: item.entity,
        save_batch=lambda item, data: store.save_entity(conn, item.entity, data, item.context, model),
        batch_size=batch_size,
        workers=workers,
        limit=limit,
        force=force,
        rounds=rounds,
        model=model,
    )


def run_relations(
    conn: sqlite3.Connection,
    client: OpenCodeGoClient,
    triples: list[TripleItem],
    *,
    batch_size: int = 16,
    workers: int = 4,
    limit: int | None = None,
    force: bool = False,
    rounds: int = 2,
    model: str,
) -> dict:
    types = {r["entity"]: r["primary_type"] or "?" for r in conn.execute("SELECT entity,primary_type FROM entity_remap")}

    def payload(batch):
        out = []
        for i, t in enumerate(batch):
            out.append(
                {
                    "i": i,
                    "s": t.subject,
                    "p": t.predicate,
                    "o": t.object,
                    "st": types.get(t.subject, "?"),
                    "ot": types.get(t.object, "?"),
                    "ctx": [t.context],
                }
            )
        return out

    return _run_stage(
        conn,
        client,
        kind="relations",
        items=triples,
        system=prompts.RELATION_SYSTEM,
        make_user=lambda batch: prompts.relation_user(payload(batch)),
        make_payload_item=payload,
        normalizer=_normalize_relation_result,
        key_of=lambda item: item.triple_id,
        save_batch=lambda item, data: store.save_triple(conn, item.triple_id, data, item.context, model),
        batch_size=batch_size,
        workers=workers,
        limit=limit,
        force=force,
        rounds=rounds,
        model=model,
    )


# ---------------------------------------------------------------------------
# 报表/导出
# ---------------------------------------------------------------------------


def compute_stats(conn: sqlite3.Connection) -> dict:
    q = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
    ent = {
        "total_nodes": q("SELECT COUNT(*) FROM entity_remap"),
        "typed_nodes": q("SELECT COUNT(*) FROM entity_remap WHERE primary_type IS NOT NULL"),
        "untyped_nodes": q("SELECT COUNT(*) FROM entity_remap WHERE primary_type IS NULL"),
        "distinct_entity_types": q(
            "SELECT COUNT(DISTINCT primary_type) FROM entity_remap WHERE primary_type IS NOT NULL"
        ),
        "by_type": [
            {"type": r["primary_type"], "n": r["n"]}
            for r in conn.execute(
                "SELECT primary_type,COUNT(*) n FROM entity_remap WHERE primary_type IS NOT NULL "
                "GROUP BY primary_type ORDER BY n DESC, primary_type"
            )
        ],
        "extra_typed_nodes": q(
            "SELECT COUNT(*) FROM entity_remap WHERE secondary_types IS NOT NULL AND secondary_types NOT IN ('[]','')"
        ),
    }
    triple = {
        "total_triples": q("SELECT COUNT(*) FROM triple_remap"),
        "by_disposition": dict(
            conn.execute("SELECT disposition,COUNT(*) FROM triple_remap GROUP BY disposition").fetchall()
        ),
        "property_by_class": [
            {"class": r["relation_class"], "uri": r["relation_uri"], "n": r["n"]}
            for r in conn.execute(
                "SELECT relation_class,relation_uri,COUNT(*) n FROM triple_remap WHERE disposition='property' "
                "GROUP BY relation_class,relation_uri ORDER BY n DESC, relation_class"
            )
        ],
        "action_by_class": [
            {"class": r["relation_class"], "uri": r["relation_uri"], "n": r["n"]}
            for r in conn.execute(
                "SELECT relation_class,relation_uri,COUNT(*) n FROM triple_remap WHERE disposition='action' "
                "GROUP BY relation_class,relation_uri ORDER BY n DESC, relation_class"
            )
        ],
        "distinct_property_classes": q(
            "SELECT COUNT(DISTINCT relation_class) FROM triple_remap WHERE disposition='property'"
        ),
        "distinct_action_classes": q(
            "SELECT COUNT(DISTINCT relation_class) FROM triple_remap WHERE disposition='action'"
        ),
    }
    derived = {
        "action_nodes": q("SELECT COUNT(*) FROM action_nodes"),
        "property_value_nodes": q("SELECT COUNT(*) FROM property_value_nodes"),
        "relation_edges": q("SELECT COUNT(*) FROM relation_edges"),
        "property_edges": q("SELECT COUNT(*) FROM relation_edges WHERE edge_kind='property'"),
        "action_role_edges": q("SELECT COUNT(*) FROM relation_edges WHERE edge_kind='action_role'"),
        "property_value_edges": q("SELECT COUNT(*) FROM relation_edges WHERE edge_kind='property_value'"),
        "property_value_field_edges": q(
            "SELECT COUNT(*) FROM relation_edges WHERE edge_kind='property_value_field'"
        ),
        "distinct_edge_predicates": q("SELECT COUNT(DISTINCT predicate) FROM relation_edges"),
    }
    llm = {
        "cache_rows": q("SELECT COUNT(*) FROM llm_cache"),
        "calls": q("SELECT COUNT(*) FROM llm_calls"),
        "call_status": dict(
            conn.execute("SELECT status,COUNT(*) FROM llm_calls GROUP BY status").fetchall()
        ),
        "cost": q("SELECT COALESCE(SUM(cost),0) FROM llm_calls"),
        "model": store.get_meta(conn, "model", ""),
    }
    return {"entities": ent, "relations": triple, "derived": derived, "llm": llm}


def export_csvs(conn: sqlite3.Connection, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}

    def dump(name: str, sql: str):
        path = out_dir / name
        rows = conn.execute(sql).fetchall()
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            if rows:
                w.writerow(rows[0].keys())
                for r in rows:
                    w.writerow([r[k] for k in r.keys()])
            else:
                # 无行时至少写出字段名
                cols = [x[1] for x in conn.execute(f"SELECT * FROM ({sql}) LIMIT 1").description]
                w.writerow(cols)
        paths[name] = str(path)

    dump(
        "entity_remap.csv",
        "SELECT entity,primary_type,primary_uri,secondary_types,confidence,llm_quote,context,model,created_at "
        "FROM entity_remap ORDER BY primary_type,entity",
    )
    dump(
        "triple_remap.csv",
        "SELECT tr.triple_id,t.subject,t.predicate,t.object,t.article_id,tr.disposition,tr.relation_class,"
        "tr.relation_uri,tr.reverse,tr.subject_role,tr.object_role,tr.action_node,tr.confidence,tr.llm_quote,"
        "tr.context,tr.model,tr.created_at "
        "FROM triple_remap tr JOIN source_triples t ON t.triple_id=tr.triple_id ORDER BY t.triple_id",
    )
    dump(
        "action_nodes.csv",
        "SELECT action_id,action_type,action_uri,name,triple_id,subject,object,article_id,confidence,llm_quote,created_at "
        "FROM action_nodes ORDER BY triple_id",
    )
    dump(
        "property_value_nodes.csv",
        "SELECT value_id,node_type,node_uri,name,value,triple_id,subject,article_id,confidence,llm_quote,created_at "
        "FROM property_value_nodes ORDER BY triple_id",
    )
    dump(
        "relation_edges.csv",
        "SELECT edge_id,source,predicate,target,edge_kind,triple_id,action_id FROM relation_edges ORDER BY edge_id",
    )
    return paths


def write_report(conn: sqlite3.Connection, out_dir: Path, stats: dict | None = None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    st = stats or compute_stats(conn)
    paths = export_csvs(conn, out_dir)
    lines = [
        "# Schema.org 重映射报告",
        "",
        f"- 生成时间：{store.now_iso()}",
        f"- 模型：`{st['llm'].get('model') or store.get_meta(conn, 'model', '')}`",
        f"- 输入库：`{store.get_meta(conn, 'input_db', '')}`",
        "",
        "## 实体类（Schema.org）",
        "",
        f"- 已处理节点：{st['entities']['total_nodes']}；有类型：{st['entities']['typed_nodes']}；"
        f"保持未标注：{st['entities']['untyped_nodes']}",
        f"- 出现的 Schema.org 主类：{st['entities']['distinct_entity_types']} 种；"
        f"带额外类型节点：{st['entities']['extra_typed_nodes']}",
        "",
        "| 主类型 | 节点数 |",
        "|---|---:|",
    ]
    lines += [f"| `{x['type']}` | {x['n']} |" for x in st["entities"]["by_type"]]
    lines += [
        "",
        "## 关系/动作（Schema.org）",
        "",
        "| 处置 | 条数 |",
        "|---|---:|",
    ]
    for d in ("property", "action", "other"):
        lines.append(f"| {d} | {st['relations']['by_disposition'].get(d, 0)} |")
    lines += [
        "",
        f"- Schema.org Property：{st['relations']['distinct_property_classes']} 种；"
        f"Action 类：{st['relations']['distinct_action_classes']} 种。"
        "other 是未映射/无效三元组的内部记录，不生成边。",
        f"- 派生：Action 节点 {st['derived']['action_nodes']} 个；PropertyValue 节点 "
        f"{st['derived']['property_value_nodes']} 个；关系边 {st['derived']['relation_edges']} 条"
        f"（property {st['derived']['property_edges']} + action_role {st['derived']['action_role_edges']}"
        f" + property_value {st['derived']['property_value_edges']}"
        f" + property_value_field {st['derived']['property_value_field_edges']}）。",
        "",
        "### Schema.org Property 分布",
        "",
        "| Property | IRI | 处置条数 |",
        "|---|---|---:|",
    ]
    lines += [f"| `{x['class']}` | {x['uri']} | {x['n']} |" for x in st["relations"]["property_by_class"]]
    lines += ["", "### 动作类分布", "", "| Action 类 | IRI | 条数 |", "|---|---|---:|"]
    lines += [f"| `{x['class']}` | {x['uri']} | {x['n']} |" for x in st["relations"]["action_by_class"]]
    lines += [
        "",
        "## LLM 调用",
        "",
        f"- 缓存 {st['llm']['cache_rows']} 条；调用记录 {st['llm']['calls']} 次；状态 {st['llm']['call_status']}；"
        f"记录成本合计 {st['llm']['cost']}（免费模型应为 0）。",
        "",
        "## 文件",
        "",
    ]
    for name, path in paths.items():
        lines.append(f"- `{path}`")
    report_path = out_dir / "report.md"
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"report": str(report_path), **paths}


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------


def _default_out_dir() -> Path:
    import os

    return Path(os.environ.get("NEWSKG_REMAP_OUT", str(config.OUT / "schema_remap")))


def _open_input(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def run_remap(
    *,
    input_db: Path | str | None = None,
    out_dir: Path | str | None = None,
    stage: str = "all",
    model: str | None = None,
    entity_batch: int = 24,
    relation_batch: int = 16,
    workers: int = 4,
    limit: int | None = None,
    force: bool = False,
    rounds: int = 2,
) -> dict:
    input_path = Path(input_db or config.DB_PATH)
    out_path = Path(out_dir) if out_dir else _default_out_dir()
    out_path.mkdir(parents=True, exist_ok=True)
    db_path = out_path / "remap.sqlite3"
    in_conn = _open_input(input_path)
    conn = store.connect(db_path)
    store.ensure_schema(conn)

    settings = RemapSettings()
    if model:
        settings.model = model
    if not settings.api_key:
        raise RemapLLMError("未配置 NEWSKG_REMAP_API_KEY，无法运行重映射")
    client = OpenCodeGoClient(settings)
    store.set_meta(conn, "input_db", str(input_path.resolve()))
    store.set_meta(conn, "model", settings.model)
    store.set_meta(conn, "prompt_version", prompts.PROMPT_VERSION)
    store.set_meta(conn, "base_url", settings.base_url)
    sync_source(conn, in_conn, input_path)
    entities, triples = load_source_items(in_conn)
    in_conn.close()
    _log(f"[init] source nodes={len(entities)} triples={len(triples)} out={db_path}")

    result = {
        "input": str(input_path),
        "output_db": str(db_path),
        "model": settings.model,
        "stage": stage,
        "nodes": len(entities),
        "triples": len(triples),
    }
    if stage in ("all", "entities"):
        result["entities"] = run_entities(
            conn,
            client,
            entities,
            batch_size=entity_batch,
            workers=workers,
            limit=limit,
            force=force,
            rounds=rounds,
            model=settings.model,
        )
    if stage in ("all", "relations"):
        result["relations"] = run_relations(
            conn,
            client,
            triples,
            batch_size=relation_batch,
            workers=workers,
            limit=limit,
            force=force,
            rounds=rounds,
            model=settings.model,
        )
    result["derived"] = store.rebuild_derived(conn)
    stats = compute_stats(conn)
    result["stats"] = stats
    result["files"] = write_report(conn, out_path, stats)
    conn.close()
    return result
