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

    def test_state_relation_parsing_with_reverse(self):
        parsed = pipeline._normalize_relation_result(
            {"i": 2, "mode": "static", "class": "schema:hasPart", "rev": True, "conf": 0.8, "quote": "q"},
            3,
        )
        self.assertIsNotNone(parsed)
        i, data = parsed
        self.assertEqual((i, data["mode"], data["class"], data["rev"]), (2, "state", "hasPart", True))

    def test_action_roles_and_attributes(self):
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
        attr = pipeline._normalize_relation_result(
            {"i": 0, "mode": "attribute", "class": "alternateName"}, 1
        )
        self.assertEqual(attr[1]["class"], "alternateName")


class StoreTests(unittest.TestCase):
    def test_rebuild_derived_state_reverse_and_action_roles(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "remap.sqlite3"
            conn = store.connect(db)
            store.ensure_schema(conn)
            rows = [
                ("t1", "王昆", "任职于", "中国地震局", "a1", "", ""),
                ("t2", "产品", "属于", "公司", "a1", "", ""),
                ("t3", "甲公司", "发布", "新产品", "a1", "", ""),
                ("t4", "旧名", "简称", "新名", "a1", "", ""),
            ]
            conn.executemany(
                "INSERT INTO source_triples(triple_id,subject,predicate,object,article_id,published_at,source) "
                "VALUES (?,?,?,?,?,?,?)",
                rows,
            )
            store.save_entity(conn, "王昆", {"type": "Person", "extra": [], "conf": 0.9, "quote": ""}, "ctx", "m")
            store.save_triple(
                conn, "t1", {"mode": "state", "class": "worksFor", "rev": False, "conf": 0.9}, "ctx", "m"
            )
            store.save_triple(
                conn, "t2", {"mode": "state", "class": "hasPart", "rev": True, "conf": 0.9}, "ctx", "m"
            )
            store.save_triple(
                conn,
                "t3",
                {"mode": "action", "class": "CreateAction", "srole": "agent", "orole": "result", "conf": 0.9},
                "ctx",
                "m",
            )
            store.save_triple(
                conn, "t4", {"mode": "attribute", "class": "alternateName", "conf": 0.9}, "ctx", "m"
            )
            conn.commit()
            derived = store.rebuild_derived(conn)
            self.assertEqual(derived, {"state_edges": 2, "action_edges": 2})
            e1 = conn.execute(
                "SELECT source,predicate,target FROM relation_edges WHERE triple_id='t1'"
            ).fetchone()
            self.assertEqual((e1["source"], e1["predicate"], e1["target"]), ("王昆", vocab.uri_for("worksFor"), "中国地震局"))
            e2 = conn.execute(
                "SELECT source,target FROM relation_edges WHERE triple_id='t2'"
            ).fetchone()
            # 原三元组 产品→公司 与 hasPart 方向相反，重建后应为 公司 hasPart 产品
            self.assertEqual((e2["source"], e2["target"]), ("公司", "产品"))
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
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM relation_edges WHERE triple_id='t4'").fetchone()[0], 0)
            conn.close()


if __name__ == "__main__":
    unittest.main()
