"""Acceptance tests for a generated research run (set DBO_RUN for another run)."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from build import build, export, metrics, news_nodes
from freeze import DEFAULT, NEWS, readonly
from mapping import DBO, Ontology, RELATIONS, classify, relation


class SnapshotTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(os.getenv("DBO_RUN", DEFAULT / "offline"))
        cls.db = readonly(cls.folder / "graph.sqlite3")
        cls.addClassCleanup(cls.db.close)
        cls.owl = Ontology(DEFAULT / "dbpedia.owl")

    def test_source_identity_and_isolation(self):
        with closing(readonly(NEWS / "out/schema_remap/remap.sqlite3")) as old:
            cols = "triple_id,subject,predicate,object,article_id"
            self.assertEqual(list(old.execute(f"SELECT {cols} FROM source_triples ORDER BY 1")),
                             list(self.db.execute(f"SELECT {cols} FROM claim ORDER BY 1")))
        with closing(readonly(DEFAULT / "source.sqlite3")) as source:
            self.assertEqual({r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")},
                             {"fact", "article", "sense", "assignment", "alias", "stock", "stock_edge"})
            for body, digest in source.execute("SELECT body,body_sha256 FROM article"):
                self.assertEqual(sha256(body.encode()).hexdigest(), digest)

    def test_sense_on_one_side_does_not_label_another(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript("""
                CREATE TABLE sense(entity,sense_id,label);
                INSERT INTO sense VALUES('苹果','a','公司'),('苹果','b','水果');
                CREATE TABLE assignment(triple_id,role,sense_id);
                INSERT INTO assignment VALUES('t1','subject','a'),('t2','object','b');
                CREATE TABLE alias(alias,canonical);
                CREATE TABLE fact(triple_id,subject,predicate,object,article_id);
                INSERT INTO fact VALUES('t1','苹果','发布','手机','x'),
                    ('t2','小王','买','苹果','x'),('t3','苹果','属于','某类','x');
                CREATE TABLE endpoint(triple_id,subject_id,object_id);
            """)
            nodes, context = news_nodes(db)
            records = [(k, n) for k, n in nodes.items() if n[0] == "苹果"]
            self.assertEqual(len(records), 3)
            self.assertEqual({label: classify(name, label, context[k], {})[0]
                              for k, (name, _, _, label) in records},
                             {"公司": "Company", "水果": None, "未决": None})

    def test_domain_range_and_direction(self):
        self.assertTrue(self.owl.isa("Bank", "Organisation"))
        self.assertFalse(self.owl.isa("Person", "Organisation"))
        self.assertEqual(relation(self.owl, "任职于", "Person", "Bank"), ("employer", False, "mapped"))
        self.assertIsNone(relation(self.owl, "任职于", "Bank", "Person")[0])
        self.assertEqual(relation(self.owl, "生产", "Company", "Device"), ("manufacturer", True, "mapped"))
        self.assertIsNone(relation(self.owl, "投资", "Company", "Company")[0])
        for p, _ in RELATIONS.values():
            self.assertIn((p, "DatatypeProperty" if p == "alias" else "ObjectProperty"), self.owl.terms)

    def test_only_dbo_and_one_direct_class(self):
        types = set()
        for line in (self.folder / "graph.nt").read_text(encoding="utf-8").splitlines():
            subject, predicate, obj = line.split(" ", 2)
            self.assertTrue(obj.endswith(" ."))
            if predicate == "<http://www.w3.org/1999/02/22-rdf-syntax-ns#type>":
                self.assertNotIn(subject, types)
                types.add(subject)
                self.assertTrue(obj.startswith("<" + DBO))
                self.assertIn((obj[len(DBO)+1:-3], "Class"), self.owl.terms)
            else:
                self.assertTrue(predicate.startswith("<" + DBO))
                kind = "DatatypeProperty" if obj.startswith('"') else "ObjectProperty"
                self.assertIn((predicate[len(DBO)+1:-1], kind), self.owl.terms)
        self.assertEqual(len(types), self.db.execute("SELECT count(type) FROM node").fetchone()[0])

    def test_provenance_and_unresolved_links(self):
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
        self.assertIsNone(self.db.execute("""
            SELECT 1 FROM claim c LEFT JOIN edge e ON e.origin=c.triple_id
            WHERE c.property IS NOT e.property LIMIT 1""").fetchone())
        self.assertIsNone(self.db.execute("""
            SELECT 1 FROM alignment a JOIN entity e ON e.id=a.entity_id JOIN stock s ON s.id=a.issuer_id
            WHERE a.method='full_name' AND e.name!=s.label LIMIT 1""").fetchone())
        self.assertIsNone(self.db.execute("""
            SELECT 1 FROM alignment a LEFT JOIN node n ON a.entity_id=n.id
            WHERE a.method='review' AND n.id IS NULL LIMIT 1""").fetchone())
        self.assertIsNone(self.db.execute("""
            SELECT 1 FROM stock JOIN node USING(id) WHERE kind IN ('Security','Observation') LIMIT 1""").fetchone())

    def test_rebuild(self):
        expected = json.loads((self.folder / "metrics.json").read_text(encoding="utf-8"))
        hashes = expected.pop("sha256")
        source = DEFAULT / "source.sqlite3"
        self.assertEqual(sha256(source.read_bytes()).hexdigest(), hashes["source"])
        with (closing(readonly(source)) as src, closing(sqlite3.connect(":memory:")) as db,
              tempfile.TemporaryDirectory() as tmp):
            src.backup(db)
            build(db, self.owl)
            self.assertEqual(metrics(db), expected)
            output = Path(tmp) / "graph.nt"
            export(db, output)
            self.assertEqual(output.read_bytes(), (self.folder / "graph.nt").read_bytes())
            self.assertEqual(sha256(output.read_bytes()).hexdigest(), hashes["graph_nt"])


if __name__ == "__main__":
    unittest.main()
