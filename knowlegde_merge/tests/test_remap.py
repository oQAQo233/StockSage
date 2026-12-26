from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from newskg.remap import pipeline, store, vocab


class ParseTests(unittest.TestCase):
    def test_entity_result_accepts_prefix_and_rejects_unknown(self):
        parsed = pipeline._normalize_entity_result(
            {"i": 0, "type": "schema:Person", "extra": ["schema:Organization"], "conf": 0.9, "quote": "q"},
            1,
        )
        self.assertIsNotNone(parsed)
        i, data = parsed
        self.assertEqual(i, 0)
        self.assertEqual(data["type"], "Person")
        self.assertEqual(data["extra"], ["Organization"])
        self.assertIsNone(pipeline._normalize_entity_result({"i": 0, "type": "Newspaper"}, 1))

    def test_entity_null_is_a_valid_untyped_decision(self):
        parsed = pipeline._normalize_entity_result({"i": 0, "type": None, "conf": 0.3}, 1)
        self.assertIsNotNone(parsed)
        self.assertIsNone(parsed[1]["type"])

    def test_property_relation_parsing_with_reverse(self):
        parsed = pipeline._normalize_relation_result(
            {"i": 2, "mode": "static", "class": "schema:hasPart", "rev": True, "conf": 0.8, "quote": "q"},
            3,
        )
        self.assertIsNotNone(parsed)
        i, data = parsed
        self.assertEqual((i, data["mode"], data["class"], data["rev"]), (2, "property", "hasPart", True))

    def test_action_roles_and_schema_org_property_values(self):
        parsed = pipeline._normalize_relation_result(
            {"i": 0, "mode": "action", "class": "CreateAction", "srole": "agent", "orole": "result"},
            1,
        )
        self.assertEqual(parsed[1]["srole"], "agent")
        self.assertEqual(parsed[1]["orole"], "result")
        self.assertIsNone(
            pipeline._normalize_relation_result(
                {"i": 0, "mode": "action", "class": "CreateAction", "srole": "boss", "orole": "object"},
                1,
            )
        )
        alias = pipeline._normalize_relation_result(
            {"i": 0, "mode": "property", "class": "alternateName", "rev": True}, 1
        )
        self.assertEqual((alias[1]["mode"], alias[1]["class"], alias[1]["rev"]), ("property", "alternateName", False))
        extra = pipeline._normalize_relation_result(
            {"i": 0, "mode": "property", "class": "schema:additionalProperty", "rev": False}, 1
        )
        self.assertEqual((extra[1]["class"], extra[1]["rev"]), ("additionalProperty", False))
        # attribute 与 PropertyValue 都不再是可选处置/类。
        self.assertIsNone(
            pipeline._normalize_relation_result({"i": 0, "mode": "attribute", "class": "alternateName"}, 1)
        )
        self.assertIsNone(
            pipeline._normalize_relation_result({"i": 0, "mode": "property", "class": "PropertyValue"}, 1)
        )
        other = pipeline._normalize_relation_result({"i": 0, "mode": "other", "conf": 0.2}, 1)
        self.assertEqual(other[1]["mode"], "other")


class StoreTests(unittest.TestCase):
    def test_rebuild_derived_schema_org_edges(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "remap.sqlite3"
            conn = store.connect(db)
            store.ensure_schema(conn)
            rows = [
                ("t1", "王昆", "任职于", "中国地震局", "a1", "", ""),
                ("t2", "产品", "属于", "公司", "a1", "", ""),
                ("t3", "甲公司", "发布", "新产品", "a1", "", ""),
                ("t4", "旧名", "简称", "新名", "a1", "", ""),
                ("t5", "某手机", "电池容量", "5000mAh", "a1", "", ""),
                ("t6", "坏三元组", "???", "噪声", "a1", "", ""),
            ]
            conn.executemany(
                "INSERT INTO source_triples(triple_id,subject,predicate,object,article_id,published_at,source) "
                "VALUES (?,?,?,?,?,?,?)",
                rows,
            )
            store.save_entity(conn, "王昆", {"type": "Person", "extra": [], "conf": 0.9, "quote": ""}, "ctx", "m")
            store.save_triple(
                conn, "t1", {"mode": "property", "class": "worksFor", "rev": False, "conf": 0.9}, "ctx", "m"
            )
            store.save_triple(
                conn, "t2", {"mode": "property", "class": "hasPart", "rev": True, "conf": 0.9}, "ctx", "m"
            )
            store.save_triple(
                conn,
                "t3",
                {"mode": "action", "class": "CreateAction", "srole": "agent", "orole": "result", "conf": 0.9},
                "ctx",
                "m",
            )
            store.save_triple(
                conn,
                "t4",
                {"mode": "property", "class": "alternateName", "rev": True, "conf": 0.9},
                "ctx",
                "m",
            )
            store.save_triple(
                conn,
                "t5",
                {"mode": "property", "class": "additionalProperty", "rev": False, "conf": 0.9},
                "ctx",
                "m",
            )
            store.save_triple(conn, "t6", {"mode": "other", "conf": 0.1}, "ctx", "m")
            conn.commit()
            derived = store.rebuild_derived(conn)
            self.assertEqual(
                derived,
                {
                    "action_nodes": 1,
                    "property_value_nodes": 1,
                    "property_edges": 3,
                    "action_role_edges": 2,
                    "property_value_edges": 1,
                    "property_value_field_edges": 2,
                },
            )
            e1 = conn.execute(
                "SELECT source,predicate,target,edge_kind FROM relation_edges WHERE triple_id='t1'"
            ).fetchone()
            self.assertEqual(
                (e1["source"], e1["predicate"], e1["target"], e1["edge_kind"]),
                ("王昆", vocab.uri_for("worksFor"), "中国地震局", "property"),
            )
            e2 = conn.execute(
                "SELECT source,predicate,target FROM relation_edges WHERE triple_id='t2'"
            ).fetchone()
            # 原三元组 产品→公司 与 hasPart 方向相反，重建后应为 公司 hasPart 产品
            self.assertEqual((e2["source"], e2["predicate"], e2["target"]), ("公司", vocab.uri_for("hasPart"), "产品"))
            e4 = conn.execute(
                "SELECT source,predicate,target,edge_kind FROM relation_edges WHERE triple_id='t4'"
            ).fetchone()
            # 取值型 Schema.org Property 不翻转方向。
            self.assertEqual(
                (e4["source"], e4["predicate"], e4["target"], e4["edge_kind"]),
                ("旧名", "https://schema.org/alternateName", "新名", "property"),
            )
            action = conn.execute("SELECT * FROM action_nodes WHERE triple_id='t3'").fetchone()
            self.assertEqual(action["action_type"], "CreateAction")
            edges = conn.execute(
                "SELECT predicate,target FROM relation_edges WHERE action_id=? ORDER BY predicate",
                (action["action_id"],),
            ).fetchall()
            self.assertEqual(
                {(r["predicate"], r["target"]) for r in edges},
                {(vocab.uri_for("agent"), "甲公司"), (vocab.uri_for("result"), "新产品")},
            )
            pv = conn.execute("SELECT * FROM property_value_nodes WHERE triple_id='t5'").fetchone()
            self.assertEqual((pv["node_type"], pv["node_uri"], pv["name"], pv["value"]),
                             ("PropertyValue", "https://schema.org/PropertyValue", "电池容量", "5000mAh"))
            pv_edges = conn.execute(
                "SELECT source,predicate,target,edge_kind FROM relation_edges WHERE triple_id='t5' ORDER BY edge_id"
            ).fetchall()
            self.assertEqual(
                [(e["source"], e["predicate"], e["target"], e["edge_kind"]) for e in pv_edges],
                [
                    ("某手机", "https://schema.org/additionalProperty", pv["value_id"], "property_value"),
                    (pv["value_id"], "https://schema.org/name", "电池容量", "property_value_field"),
                    (pv["value_id"], "https://schema.org/value", "5000mAh", "property_value_field"),
                ],
            )
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM relation_edges WHERE triple_id='t6'").fetchone()[0], 0)
            conn.close()

    def test_legacy_v1_output_is_migrated_without_llm(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "legacy.sqlite3"
            conn = store.connect(db)
            conn.executescript(
                """
                CREATE TABLE source_triples (
                    triple_id TEXT PRIMARY KEY, subject TEXT, predicate TEXT, object TEXT,
                    article_id TEXT, published_at TEXT, source TEXT
                );
                CREATE TABLE triple_remap (
                    triple_id TEXT PRIMARY KEY,
                    disposition TEXT NOT NULL CHECK (disposition IN ('state','action','attribute','other')),
                    relation_class TEXT, relation_uri TEXT, attribute_class TEXT, attribute_uri TEXT,
                    reverse INTEGER NOT NULL DEFAULT 0, subject_role TEXT, object_role TEXT, action_node TEXT,
                    confidence REAL, context TEXT, llm_quote TEXT, rationale TEXT, model TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX idx_triple_remap_disp ON triple_remap(disposition);
                """
            )
            triples = [
                ("t1", "甲", "任职于", "乙"),
                ("t2", "旧名", "简称", "新名"),
                ("t3", "手机", "电池容量", "5000mAh"),
                ("t4", "角色", "国籍", "荷兰"),
                ("t5", "公司", "发布", "产品"),
                ("t6", "噪声", "是", "噪声"),
                ("t7", "整体", "包含", "部分"),
            ]
            conn.executemany("INSERT INTO source_triples VALUES (?,?,?,?,?,?,?)",
                             [(tid, s, p, o, "a1", "", "") for tid, s, p, o in triples])
            legacy = [
                ("t1", "state", "worksFor", "https://schema.org/worksFor", None, None, 0, None, None, None, 0.9, ""),
                ("t2", "attribute", None, None, "alternateName", "https://schema.org/alternateName", 0, None, None, None, 0.9, ""),
                ("t3", "attribute", None, None, "PropertyValue", "https://schema.org/PropertyValue", 0, None, None, None, 0.9, ""),
                ("t4", "attribute", None, None, "other", "", 0, None, None, None, 0.8, ""),
                ("t5", "action", "CreateAction", "https://schema.org/CreateAction", None, None, 0, "agent", "result", "urn:newskg:action:t5", 0.9, ""),
                ("t6", "other", None, None, None, None, 0, None, None, None, 0.2, ""),
                ("t7", "state", "hasPart", "https://schema.org/hasPart", None, None, 1, None, None, None, 0.9, ""),
            ]
            conn.executemany(
                "INSERT INTO triple_remap(triple_id,disposition,relation_class,relation_uri,attribute_class,"
                "attribute_uri,reverse,subject_role,object_role,action_node,confidence,context,created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [row + ("2026-12-23T00:00:00+00:00",) for row in legacy],
            )
            conn.commit()
            store.ensure_schema(conn)
            store.ensure_schema(conn)  # 幂等
            disps = dict(conn.execute("SELECT disposition,COUNT(*) FROM triple_remap GROUP BY disposition").fetchall())
            self.assertEqual(disps, {"property": 4, "action": 1, "other": 2})
            rows = {r["triple_id"]: r for r in conn.execute("SELECT * FROM triple_remap")}
            self.assertEqual((rows["t1"]["reverse"], rows["t7"]["reverse"]), (0, 1))
            self.assertEqual((rows["t2"]["relation_class"], rows["t2"]["relation_uri"]),
                             ("alternateName", "https://schema.org/alternateName"))
            self.assertEqual((rows["t3"]["relation_class"], rows["t3"]["relation_uri"]),
                             ("additionalProperty", "https://schema.org/additionalProperty"))
            kinds = dict(conn.execute("SELECT edge_kind,COUNT(*) FROM relation_edges GROUP BY edge_kind").fetchall())
            self.assertEqual(kinds, {"property": 3, "action_role": 2, "property_value": 1, "property_value_field": 2})
            e1 = conn.execute(
                "SELECT source,predicate,target FROM relation_edges WHERE triple_id='t1'"
            ).fetchone()
            self.assertEqual((e1["source"], e1["predicate"], e1["target"]),
                             ("甲", "https://schema.org/worksFor", "乙"))
            e7 = conn.execute(
                "SELECT source,predicate,target FROM relation_edges WHERE triple_id='t7'"
            ).fetchone()
            self.assertEqual((e7["source"], e7["predicate"], e7["target"]),
                             ("部分", "https://schema.org/hasPart", "整体"))
            self.assertNotIn("attribute_class", rows["t1"].keys())
            conn.close()


if __name__ == "__main__":
    unittest.main()
