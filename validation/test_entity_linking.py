"""Frozen synthetic graph/catalog acceptance; no provider or model network calls."""
from contextlib import closing, redirect_stdout
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from stocksage.domain import DataScope, digest, encode, json_text
from stocksage.foundation import AppConfig, ModelConfig, Repository
from stocksage.knowledge_processing.entity_linking import LinkingAgent, linked_graph
from stocksage.llm import ModelClient
from stocksage.tushare.models import QueryResult
from stocksage.tushare import normalize as norm


class EntityLinkingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.current = "2026-11-24T01:00:00+00:00"
        self.config = AppConfig(database=self.root/"market.sqlite3", artifacts=self.root/"artifacts",
            max_usage_tokens=100000, model=ModelConfig(base_url="http://localhost:1/v1", model="mock", json_output=True, retries=0))
        self.repo = Repository(self.config, clock=lambda:self.current)
        self.agent = LinkingAgent(self.repo)
        self.graph = self.root/"kg.sqlite3"
        self.docs = self.root/"md"
        self.docs.mkdir()
        with closing(sqlite3.connect(self.graph)) as db, db:
            db.executescript("""
                CREATE TABLE articles(article_id TEXT PRIMARY KEY,source TEXT,url TEXT,title TEXT,published_at TEXT,duplicate_of TEXT);
                CREATE TABLE triples(triple_id TEXT,subject TEXT,predicate TEXT,object TEXT,article_id TEXT);
                CREATE TABLE entity_type(entity TEXT PRIMARY KEY,etype TEXT);
                CREATE TABLE entity_merge(alias TEXT,canonical TEXT);
                CREATE TABLE entity_sense(entity TEXT,sense_id TEXT,label TEXT);
                CREATE TABLE triple_sense(triple_id TEXT,entity TEXT,role TEXT,sense_id TEXT);
            """)

    def seed(self, name="测试甲", code="000001.SZ", company="测试甲股份有限公司", aliases=()):
        data = dict(name=name,code=code,time=self.current,aliases=aliases)
        sha, ref = self.repo.blob(json_text(data))
        query = QueryResult(digest(data),"fixture",{},[],self.current,ref,sha)
        run = self.repo.market.start_run({})
        self.repo.market.add_request(run,query)
        rows = norm.security(dict(ts_code=code,name=name,list_status="L",list_date="20000101"),query)
        rows += norm.company(dict(ts_code=code,com_name=company),query,dict(name=name))
        for alias,start,end in aliases:
            rows += norm.alias(dict(ts_code=code,name=alias,start_date=start,end_date=end,ann_date="20200101"),query)
        self.repo.market.add_records(rows)

    def article(self, entity="测试甲", body=None, date="2026-11-05T01:00:00Z", etype="公司企业", aid="aaaaaaaa", duplicate=None):
        with closing(sqlite3.connect(self.graph)) as db, db:
            db.execute("INSERT INTO articles VALUES (?,?,?,?,?,?)",(aid,"fixture","fixture://"+aid,"测试新闻",date,duplicate))
            db.execute("INSERT INTO triples VALUES (?,?,?,?,?)",(aid+"01",entity,"合作","某合作方",aid))
            db.execute("INSERT OR REPLACE INTO entity_type VALUES (?,?)",(entity,etype))
            db.execute("INSERT OR REPLACE INTO entity_type VALUES (?,?)",("某合作方","机构组织"))
        (self.docs/(aid+".md")).write_text(body if body is not None else "背景资料。\n"+entity+"宣布与某合作方合作。",encoding="utf-8")

    def start(self, **kwargs):
        return self.agent.start(self.graph,documents=self.docs,**kwargs)

    def finish(self, **kwargs):
        return self.agent.run(self.start(**kwargs)["id"])

    def rows(self, run):
        with self.repo.transaction() as db:
            return [json.loads(r[0]) for r in db.execute("SELECT payload FROM ss_entity_links WHERE run_id=?",(run["id"],))]

    def entity(self, run, name="测试甲"):
        return next(r for r in self.rows(run) if r["entity"]==name)

    def remap(self):
        path = self.root / "remap.sqlite3"
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE remap_meta(key,value);
                INSERT INTO remap_meta VALUES ('schema_version','2');
                CREATE TABLE source_triples(triple_id,article_id,subject,predicate,object);
                INSERT INTO source_triples VALUES ('aaaaaaaa01','aaaaaaaa','测试甲','合作','某合作方');
                CREATE TABLE entity_remap(entity,primary_type,secondary_types);
                INSERT INTO entity_remap VALUES ('测试甲','Corporation','[]'),('某合作方',NULL,'[]');
                CREATE TABLE triple_remap(triple_id,disposition,relation_class,relation_uri,reverse,subject_role,object_role,action_node);
                INSERT INTO triple_remap VALUES ('aaaaaaaa01','action','InteractAction',
                    'https://schema.org/InteractAction',0,'agent','participant','a1');
                CREATE TABLE action_nodes(triple_id,action_id,action_type,article_id,subject,name,object);
                INSERT INTO action_nodes VALUES ('aaaaaaaa01','a1','InteractAction','aaaaaaaa','测试甲','合作','某合作方');
                CREATE TABLE property_value_nodes(triple_id,value_id,article_id,subject,name,value);
                CREATE TABLE relation_edges(triple_id,source,predicate,target,edge_kind);
                INSERT INTO relation_edges VALUES ('aaaaaaaa01','a1','https://schema.org/agent','测试甲','action_role'),
                    ('aaaaaaaa01','a1','https://schema.org/participant','某合作方','action_role');
            """)
        return path

    def test_remap_snapshot_keeps_roles_and_original_endpoints(self):
        self.seed()
        self.article()
        path = self.remap()
        before = path.read_bytes()
        run = self.start(remap=path)
        self.assertEqual(before, path.read_bytes())
        self.assertNotEqual(self.start()["id"], run["id"])
        self.assertEqual(run["remap"]["counts"], {"action": 1})
        path.unlink()
        self.agent.run(run["id"], limit=1)
        row = self.entity(self.agent.run(run["id"]))
        self.assertEqual(row["schema"]["primary_type"], "Corporation")
        self.assertEqual(row["triples"][0]["object"], "某合作方")
        self.assertEqual(row["triples"][0]["remap"]["object_role"], "participant")

    def test_remap_rejects_inconsistent_deliveries(self):
        self.article()
        path = self.remap()
        for sql, reason in [("DELETE FROM relation_edges", "edge mismatch"),
                            ("UPDATE source_triples SET object='错误'", "source mismatch")]:
            with closing(sqlite3.connect(path)) as db, db:
                db.execute(sql)
            with self.assertRaisesRegex(ValueError, reason):
                self.start(remap=path)

    def test_exact_evidence_idempotency_and_read_only_source(self):
        self.seed()
        self.article()
        original = hashlib.sha256(self.graph.read_bytes()).hexdigest()
        run = self.finish()
        link = self.entity(run)
        self.assertEqual(link["status"],"matched")
        self.assertEqual(link["company_id"],"issuer:000001.SZ")
        self.assertEqual(link["evidence"]["paragraph"],2)
        self.repo.evidence(link["evidence"],self.current)
        self.assertEqual(link["candidates"][0]["evidence"][0]["provenance"]["observed_at"],self.current)
        self.assertEqual(run,self.finish())
        self.assertEqual(hashlib.sha256(self.graph.read_bytes()).hexdigest(),original)
        self.assertEqual(linked_graph(self.repo,"000001.SZ",self.current)["matched_total"],1)

    def test_incremental_reuses_only_unchanged_articles(self):
        self.seed()
        self.article()
        first = self.finish()
        self.article(aid="bbbbbbbb")
        stage = self.start(incremental=True)
        self.assertEqual((stage["reused"], stage["pending"]), (2, 2))
        self.assertEqual(stage["changes"]["added"], ["bbbbbbbb"])
        self.assertEqual(self.agent.run(stage["id"], limit=1)["status"], "partial")
        self.assertEqual(linked_graph(self.repo, "000001.SZ", self.current)["run_id"], first["id"])
        complete = self.agent.run(stage["id"])
        self.assertEqual(complete["counts"]["matched"], 2)
        self.assertEqual(self.start(incremental=True), complete)
        (self.docs/"aaaaaaaa.md").write_text("正文已更正。", encoding="utf-8")
        changed = self.start(incremental=True)
        self.assertEqual(changed["changes"]["modified"], ["aaaaaaaa"])
        self.assertEqual(changed["reused"], 0)
        results = self.rows(self.agent.run(changed["id"]))
        matched = [r["article_id"] for r in results if r["status"] == "matched"]
        self.assertEqual(matched, ["bbbbbbbb"])

    def test_incremental_rechecks_catalog_and_graph_annotations(self):
        self.seed()
        self.article()
        self.finish()
        with closing(sqlite3.connect(self.graph)) as db, db:
            db.execute("UPDATE entity_type SET etype='人物' WHERE entity='测试甲'")
        changed = self.start(incremental=True)
        self.assertEqual(changed["reused"], 0)
        self.assertEqual(changed["changes"]["modified"], ["aaaaaaaa"])
        self.seed(code="000002.SZ")
        changed = self.start(incremental=True)
        self.assertFalse(changed["changes"]["compatible"])
        self.assertEqual(changed["reused"], 0)

    def test_workbench_reads_verified_links_without_modifying_database(self):
        from stocksage.workbench.data import database_snapshot

        self.seed()
        self.article()
        self.finish()
        before = self.config.database.read_bytes()
        with patch.object(Repository, "time", return_value=self.current):
            data = database_snapshot(self.config.database, self.config.artifacts)
        self.assertEqual(self.config.database.read_bytes(), before)
        self.assertEqual(data["as_of"], self.current)
        stock, = data["stocks"]
        self.assertEqual(stock["code"], "000001.SZ")
        article, = stock["news"]
        self.assertEqual(article["ids"], ["aaaaaaaa"])
        self.assertIn(article["relations"][0]["quote"], article["quotes"])

    def test_empty_catalog_blocks_then_new_catalog_creates_new_run(self):
        self.article()
        run = self.finish()
        self.assertEqual(run["status"],"blocked_catalog")
        self.assertEqual(run["processed"],0)
        self.seed()
        ready = self.finish()
        self.assertNotEqual(run["id"],ready["id"])
        self.assertEqual(self.entity(ready)["status"],"matched")
        self.assertEqual(self.agent.run(run["id"])["status"],"blocked_catalog")

    def test_resume_frozen_inputs_and_later_source_revision(self):
        self.seed()
        self.article()
        run = self.agent.run(self.start()["id"],limit=1)
        self.assertEqual(run["pending"],1)
        (self.docs/"aaaaaaaa.md").write_text("修改后不含原公司名称",encoding="utf-8")
        resumed = LinkingAgent(Repository(self.config,clock=lambda:self.current)).run(run["id"])
        self.assertEqual(resumed["status"],"complete")
        self.assertEqual(self.entity(resumed)["status"],"matched")
        changed = self.finish()
        self.assertNotEqual(changed["id"],run["id"])
        self.assertEqual(self.entity(changed)["method"],"missing_literal_evidence")

    def test_alias_date_validity_and_unknown_date(self):
        self.seed(aliases=[("旧测试甲","20200101","20261231"),("失效名称","20180101","20191231")])
        self.article(entity="旧测试甲")
        self.article(entity="失效名称",aid="bbbbbbbb")
        self.article(entity="旧测试甲",aid="cccccccc",date=None)
        run = self.finish()
        valid = next(r for r in self.rows(run) if r["entity"]=="旧测试甲" and r["published_at"])
        undated = next(r for r in self.rows(run) if r["entity"]=="旧测试甲" and not r["published_at"])
        self.assertEqual(valid["status"],"matched")
        self.assertEqual(self.entity(run,"失效名称")["status"],"unmatched")
        self.assertEqual(undated["status"],"needs_review")

    def test_collisions_and_legal_suffix_never_auto_merge(self):
        self.seed()
        self.seed(code="000002.SZ",company="另外一家股份有限公司")
        self.article()
        run = self.finish()
        self.assertEqual(self.entity(run)["status"],"ambiguous")
        self.assertEqual(len(self.entity(run)["candidates"]),2)
        self.assertFalse(linked_graph(self.repo,"000001.SZ",self.current)["matches"])
        self.assertEqual(linked_graph(self.repo,"000001.SZ",self.current)["review_total"],1)

    def test_graph_alias_subsidiary_and_legal_suffix_remain_review(self):
        self.seed()
        self.article(entity="测试甲有限公司")
        self.article(entity="甲子公司",aid="bbbbbbbb")
        with closing(sqlite3.connect(self.graph)) as db, db:
            db.execute("INSERT INTO entity_merge VALUES (?,?)",("甲子公司","测试甲"))
        run = self.finish()
        for name in ("测试甲有限公司","甲子公司"):
            self.assertEqual(self.entity(run,name)["status"],"needs_review")
            self.assertIsNone(self.entity(run,name)["company_id"])

    def test_fruit_sense_and_unassigned_polysemy_are_not_company(self):
        self.seed(name="苹果",company="苹果股份有限公司")
        self.article(entity="苹果",body="机器人抓住苹果。")
        self.article(entity="苹果",aid="bbbbbbbb",body="苹果发布新产品。")
        with closing(sqlite3.connect(self.graph)) as db, db:
            db.executemany("INSERT INTO entity_sense VALUES (?,?,?)",[("苹果","apple#1","公司"),("苹果","apple#2","水果")])
            db.execute("INSERT INTO triple_sense VALUES (?,?,?,?)",("aaaaaaaa01","苹果","subject","apple#2"))
        run = self.finish()
        fruit = next(r for r in self.rows(run) if r["entity"]=="苹果" and r["sense_id"])
        unknown = next(r for r in self.rows(run) if r["entity"]=="苹果" and not r["sense_id"])
        self.assertEqual(fruit["status"],"non_company")
        self.assertEqual(unknown["method"],"unresolved_polysemy")
        self.assertFalse(linked_graph(self.repo,"000001.SZ",self.current)["matches"])

    def test_missing_body_is_review_not_match(self):
        self.seed()
        self.article()
        (self.docs/"aaaaaaaa.md").unlink()
        self.assertEqual(self.entity(self.finish())["method"],"missing_literal_evidence")

    def test_duplicates_ignored_unknown_names_unmatched(self):
        self.seed()
        self.article(entity="未知主体",etype="unknown")
        self.article(aid="bbbbbbbb",duplicate="aaaaaaaa")
        run = self.finish()
        self.assertEqual(run["total"],2)
        self.assertEqual(self.entity(run,"未知主体")["status"],"unmatched")

    def test_cutoff_excludes_later_links_and_later_completion(self):
        self.seed()
        self.article()
        run = self.start()
        earlier = self.current
        self.current = "2026-11-25T01:00:00+00:00"
        self.agent.run(run["id"])
        old = linked_graph(self.repo,"000001.SZ",earlier)
        self.assertEqual(old["run_status"],"partial")
        self.assertFalse(old["matches"])
        self.assertEqual(linked_graph(self.repo,"000001.SZ",self.current)["matched_total"],1)
        self.assertFalse(linked_graph(self.repo,"000001.SZ","2026-11-01T00:00:00Z")["matches"])
        self.assertFalse(linked_graph(self.repo,"000001.SZ",self.current,start_date="2026-11-06")["matches"])

    def model(self, company="issuer:000001.SZ", quote="测试甲有限公司", relation="same_entity"):
        def transport(payload):
            value = dict(company_id=company,relation=relation,quote=quote)
            return {"choices":[{"message":{"content":json_text(value)}}]}
        self.agent = LinkingAgent(self.repo,ModelClient(self.repo,transport=transport))

    def test_model_suggestion_never_auto_confirms_and_is_cached(self):
        self.seed()
        self.article(entity="测试甲有限公司")
        self.model()
        run = self.finish(mode="llm")
        link = self.entity(run,"测试甲有限公司")
        self.assertEqual(link["status"],"needs_review")
        self.assertIsNone(link["company_id"])
        self.assertEqual(link["model_recommendation"]["relation"],"same_entity")
        self.assertGreater(run["usage_total"],0)
        self.assertEqual(self.finish(mode="llm")["usage_total"],run["usage_total"])

    def test_model_invented_company_and_quote_fail_without_fallback(self):
        self.seed()
        self.article(entity="测试甲有限公司")
        self.model(company="issuer:999999.SZ")
        run = self.finish(mode="llm")
        self.assertEqual(run["status"],"partial")
        self.assertTrue(run["errors"])
        self.assertFalse([r for r in self.rows(run) if r["entity"]=="测试甲有限公司"])
        self.model(quote="不在原文中的证据")
        run = self.agent.run(run["id"])
        self.assertTrue(run["errors"])
        self.model()
        run = self.agent.run(run["id"])
        self.assertEqual(run["status"],"complete")
        self.assertEqual(self.entity(run,"测试甲有限公司")["status"],"needs_review")

    def test_resume_policy_and_blob_integrity(self):
        self.seed()
        self.article()
        self.model()
        run = self.start(mode="llm")
        different = Repository(replace(self.config,model=replace(self.config.model,model="other")),clock=lambda:self.current)
        with self.assertRaisesRegex(ValueError,"policy changed"):
            LinkingAgent(different,ModelClient(different)).run(run["id"])
        Path(run["snapshot_ref"]).write_text("tampered",encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"integrity"):
            self.agent.run(run["id"])

    def test_scoped_research_tool_and_cli(self):
        from stocksage.agent_app.tools import build_tools
        from stocksage.research import main
        self.seed()
        self.article()
        self.finish()
        tools = build_tools(self.repo,None)
        session = dict(id="test",scope=encode(DataScope(("000001.SZ",),"2026-11-01","2026-11-06",self.current)))
        value = tools.execute("get_linked_graph",{},session)
        self.assertTrue(value["ok"])
        self.assertEqual(value["result"]["matched_total"],1)
        self.assertFalse(tools.execute("get_linked_graph",dict(security="000002.SZ"),session)["ok"])
        with patch("stocksage.research.AppConfig.from_env",return_value=self.config), redirect_stdout(io.StringIO()):
            result = main(["link-graph",str(self.graph),"--documents",str(self.docs)])
            query = main(["graph-links","000001.SZ","--as-of",self.current])
            resumed = main(["resume-linking",result["id"]])
        self.assertEqual(result["status"],"complete")
        self.assertEqual(resumed["id"],result["id"])
        self.assertEqual(query["matched_total"],1)

    def test_missing_graph_future_catalog_and_bounds_rejected(self):
        with self.assertRaises(FileNotFoundError):
            self.agent.start(self.root/"missing.sqlite3")
        self.assertFalse((self.root/"missing.sqlite3").exists())
        with self.assertRaises(ValueError):
            self.start(catalog_as_of="2027-01-01T00:00:00Z")
        self.seed()
        self.article()
        with self.assertRaises(ValueError):
            self.agent.run(self.start()["id"],limit=0)
        with self.assertRaises(ValueError):
            linked_graph(self.repo,"000001",self.current)


if __name__ == "__main__":
    unittest.main()
