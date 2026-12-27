"""Exercise the actual client, cache and publisher using only in-process responses."""
from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from stocksage.foundation import AppConfig, ModelConfig
from stocksage.llm import ModelUnavailable

from .freeze import DEFAULT, readonly
from .production import decode, run


class ProductionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "source.sqlite3"
        self.out = self.root / "model"
        self.owl = DEFAULT / "dbpedia.owl"
        self.config = AppConfig(database=self.root / "untouched.sqlite3", max_usage_tokens=200000,
            model=ModelConfig(model="fixture", base_url="https://provider.invalid/v1",
                              api_key="secret-fixture", retries=0, tool_calling=True))
        with closing(sqlite3.connect(self.source)) as db:
            db.executescript("""
                CREATE TABLE sense(entity,sense_id,label);
                CREATE TABLE assignment(triple_id,role,sense_id);
                CREATE TABLE alias(alias,canonical);
                CREATE TABLE article(article_id,body);
                INSERT INTO article VALUES('a','private article body');
                CREATE TABLE fact(triple_id,subject,predicate,object,article_id);
                INSERT INTO fact VALUES('1','甲公司','制造','设备','a'),
                    ('2','甲公司','投资','研发计划','a'), ('3','设备','任职于','甲公司','a');
                CREATE TABLE stock(id,kind,label,props);
                INSERT INTO stock VALUES('issuer','Company','甲公司','{}'),
                    ('code','Security','private security','{"exchange":"SZSE"}');
                CREATE TABLE stock_edge(src,rel,dst);
                INSERT INTO stock_edge VALUES('issuer','issues','code');
            """)
        self.calls = []

    def reply(self, payload):
        prompt = json.dumps(payload["messages"])
        for text in ("private article body", "private security", "secret-fixture"):
            self.assertNotIn(text, prompt)
        records = json.loads(payload["messages"][1]["content"])
        rows = []
        for item in reversed(records):
            data = item["data"]
            if len(data) == 3:
                rows.append(dict(id=item["id"], term="Device" if data[0] == "设备" else None))
            else:
                prop = {"制造": "manufacturer", "投资": None, "任职于": "employer"}[data[1]]
                rows.append(dict(id=item["id"], term=prop, reverse=prop == "manufacturer"))
        self.calls.append(len(records))
        result = json.dumps({"rows": rows})
        if "tools" in payload:
            message = dict(tool_calls=[dict(type="function", function=dict(name="submit", arguments=result))])
        else:
            message = dict(content=result)
        return {"choices": [{"message": message}]}

    def execute(self, config=None, transport=None):
        return run(self.source, self.owl, self.out, config or self.config,
                   execute=True, transport=transport or self.reply)

    def test_plan_and_budget(self):
        plan = run(self.source, self.owl, self.out, self.config, transport=self.reply)
        self.assertEqual(plan["mode"], "dry-run")
        self.assertFalse(self.out.exists())
        with self.assertRaises(ModelUnavailable):
            self.execute(replace(self.config, max_usage_tokens=1))
        self.assertEqual(self.calls, [])
        self.assertFalse((self.out / "graph").exists())

    def test_publish_native_and_preserve_offline(self):
        report = self.execute()
        self.assertEqual(self.calls, [2, 3])
        self.assertEqual(report["relations"], {"mapped": 1, "unmapped": 1, "constraint_review": 1})
        self.assertFalse(self.config.database.exists())
        with closing(readonly(self.out / "graph/graph.sqlite3")) as db:
            self.assertEqual(db.execute("""SELECT l.label,r.label FROM edge
                JOIN node l ON l.id=src JOIN node r ON r.id=dst WHERE property='manufacturer'
                """).fetchall(), [("设备", "甲公司")])
            self.assertEqual(db.execute("SELECT count(*) FROM model_decision").fetchone()[0], 5)
            self.assertEqual(db.execute("SELECT type FROM entity WHERE name='研发计划'").fetchone(), (None,))
        with self.assertRaises(FileExistsError):
            self.execute()
        self.assertEqual(self.calls, [2, 3])

    def test_json_resume_reuses_only_validated_batches(self):
        cfg = replace(self.config, model=replace(self.config.model, tool_calling=False, json_output=True))

        def interrupted(payload):
            if self.calls:
                raise TimeoutError()
            return self.reply(payload)

        with self.assertRaises(ModelUnavailable):
            self.execute(cfg, interrupted)
        self.assertFalse((self.out / "graph").exists())
        with self.assertRaises(ValueError):
            self.execute()
        self.assertEqual(self.execute(cfg)["model"]["cache_hits"], 1)
        self.assertEqual(self.calls, [2, 3])

    def test_malformed_results_not_published_or_cached(self):
        def invalid(payload):
            message = self.reply(payload)
            f = message["choices"][0]["message"]["tool_calls"][0]["function"]
            f["arguments"] = f["arguments"].replace("Device", "FakeDevice")
            return message

        with self.assertRaises(ModelUnavailable):
            self.execute(transport=invalid)
        self.assertFalse((self.out / "graph").exists())
        self.assertEqual(self.execute()["model"]["cache_hits"], 0)

    def test_invalid_decisions(self):
        ok = {"id": 0, "term": "alias", "reverse": False}
        for rows in ([], [ok, ok], [dict(ok, id=True)], [dict(ok, term="schema:alias")],
                     [dict(ok, reverse=True)], [dict(ok, reverse=0)], [dict(ok, other="x")]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                decode({"rows": rows}, False, "relation", 1, {"alias"})


if __name__ == "__main__":
    unittest.main()
