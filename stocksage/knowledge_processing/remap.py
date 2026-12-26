"""Read a NewsKG remap v2 delivery without running upstream migrations or models."""
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3


SCHEMA = "https://schema.org/"


def read_remap(path, triples):
    path = Path(path).resolve(strict=True)
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            versions = dict(db.execute("SELECT key,value FROM remap_meta WHERE key IN ('schema_version','prompt_version')"))
            if versions.get("schema_version") != "2":
                raise ValueError("Expected NewsKG remap schema_version 2")
            source = {t["triple_id"]: (t["article_id"], t["subject"], t["predicate"], t["object"]) for t in triples}
            if len(source) != len(triples):
                raise ValueError("Duplicate NewsKG triple_id")
            seen = set()
            for tid, aid, sub, pred, obj in db.execute("SELECT triple_id,article_id,subject,predicate,object FROM source_triples"):
                if tid in seen or source.get(tid) != (aid, sub, pred, obj):
                    raise ValueError(f"Remap source mismatch: {tid}")
                seen.add(tid)
            if len(seen) != len(source):
                raise ValueError("Incomplete remap source_triples")
            entities = {}
            for entity, primary, extra in db.execute("SELECT entity,primary_type,secondary_types FROM entity_remap"):
                entities[entity] = dict(primary_type=primary, secondary_types=json.loads(extra or "[]"))
            if set(entities) != {t[k] for t in triples for k in ("subject", "object")}:
                raise ValueError("Remap entity set does not match graph endpoints")
            relations = _relations(db, source)
            return dict(versions=versions, entities=entities, relations=relations)
    except sqlite3.DatabaseError as error:
        raise ValueError(f"Invalid NewsKG remap: {error}") from error


def _relations(db, source):
    # Check multiplicities too: two participants may share the same role.
    edges = Counter(db.execute("SELECT triple_id,source,predicate,target,edge_kind FROM relation_edges"))
    actions = Counter(db.execute("SELECT triple_id,action_id,action_type,article_id,subject,name,object FROM action_nodes"))
    values = {}
    for tid, node, aid, sub, name, value in db.execute(
            "SELECT triple_id,value_id,article_id,subject,name,value FROM property_value_nodes"):
        if tid in values or source.get(tid) != (aid, sub, name, value):
            raise ValueError(f"Inconsistent PropertyValue: {tid}")
        values[tid] = node
    relations = {}
    for tid, mode, kind, uri, reverse, sr, orole, action in db.execute(
            "SELECT triple_id,disposition,relation_class,relation_uri,reverse,subject_role,object_role,action_node FROM triple_remap"):
        if tid not in source or tid in relations:
            raise ValueError(f"Unexpected remap triple_id: {tid}")
        aid, sub, pred, obj = source[tid]
        record = dict(disposition=mode, relation_class=kind, relation_uri=uri, reverse=bool(reverse))
        if mode != "other" and (not kind or uri != SCHEMA + kind):
            raise ValueError(f"Invalid Schema.org term: {tid}")
        if reverse not in (0, 1) or (reverse and (mode != "property" or kind == "additionalProperty")):
            raise ValueError(f"Invalid reverse flag: {tid}")
        if mode == "action":
            if not action or actions.pop((tid, action, kind, aid, sub, pred, obj), 0) != 1 or not sr or not orole:
                raise ValueError(f"Invalid remap action: {tid}")
            record.update(action_node=action, subject_role=sr, object_role=orole)
            edges[tid, action, SCHEMA + sr, sub, "action_role"] -= 1
            edges[tid, action, SCHEMA + orole, obj, "action_role"] -= 1
        elif mode == "property" and kind == "additionalProperty":
            node = values.pop(tid, None)
            if not node:
                raise ValueError(f"Missing PropertyValue: {tid}")
            record.update(value_id=node, name=pred, value=obj)
            edges[tid, sub, uri, node, "property_value"] -= 1
            edges[tid, node, SCHEMA + "name", pred, "property_value_field"] -= 1
            edges[tid, node, SCHEMA + "value", obj, "property_value_field"] -= 1
        elif mode == "property":
            left, right = (obj, sub) if reverse else (sub, obj)
            record.update(source=left, target=right)
            edges[tid, left, uri, right, "property"] -= 1
        elif mode != "other":
            raise ValueError(f"Unknown remap disposition: {mode}")
        relations[tid] = record
    if relations.keys() != source.keys() or actions or values:
        raise ValueError("Incomplete or inconsistent remap nodes and triples")
    for key, delta in edges.items():
        if delta:
            raise ValueError(f"Remap derived edge mismatch: {key[0]}")
    return relations
