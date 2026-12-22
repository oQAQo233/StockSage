"""Offline release and rollback tests using the same graph and market fixtures as linking."""
from contextlib import closing, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from stocksage.__main__ import main
from stocksage.foundation import Repository
from stocksage.knowledge_processing.discovery import load_linking_snapshot
from stocksage.knowledge_processing.entity_linking import linked_graph
from stocksage.update_news import activate, versions
from stocksage.workbench.data import research_view
from stocksage.workbench.sources import Sources
from validation import test_entity_linking as fixtures


class NewsUpdateTests(unittest.TestCase):
    seed = fixtures.EntityLinkingTests.seed
    article = fixtures.EntityLinkingTests.article
    start = fixtures.EntityLinkingTests.start
    finish = fixtures.EntityLinkingTests.finish

    def setUp(self):
        fixtures.EntityLinkingTests.setUp(self)
        self.seed()
        self.article()
        self.old = self.finish()

    def command(self, *args):
        with patch.object(Repository, "time", return_value=self.current), redirect_stdout(StringIO()) as output:
            main(["update-news", "--database", str(self.config.database),
                  "--artifacts", str(self.config.artifacts), *args])
        return json.loads(output.getvalue())

    def test_cli_resume_switch_and_rollback(self):
        config = self.root/"workbench.json"
        config.write_text(json.dumps({"sources": {"test": {
            "kind": "sqlite", "path": "market.sqlite3", "artifacts": "artifacts"}}}), encoding="utf8")
        sources = Sources(config)
        self.article(aid="bbbbbbbb")
        args = ["--graph", str(self.graph)]
        before = self.current
        self.current = "2026-11-25T01:00:00+00:00"
        with patch.object(Repository, "time", side_effect=lambda: self.current):
            candidate = self.command(*args, "--limit", "1")
            self.assertEqual(candidate["status"], "partial")
            self.assertEqual(sources.get()["news_version"], self.old["id"])
            self.command("--resume", candidate["id"], "--stage-only")
            self.assertEqual(self.command("--list")["active"], self.old["id"])
            result = self.command("--activate", candidate["id"])
            self.assertEqual(result["previous"], self.old["id"])
            self.assertEqual(len(sources.get()["stocks"][0]["news"]), 2)
            self.assertEqual(self.command(*args)["active"], candidate["id"])
            self.assertEqual(len(self.command("--list")["switches"]), 1)
            self.assertEqual(load_linking_snapshot(self.repo, before)[1]["run_id"], self.old["id"])
            self.current = "2026-11-26T01:00:00+00:00"
            self.command("--activate", self.old["id"])
            self.assertEqual(len(sources.get()["stocks"][0]["news"]), 1)
            self.assertEqual(linked_graph(self.repo, "000001.SZ", self.current)["matched_total"], 1)
            self.assertEqual(load_linking_snapshot(self.repo, "2026-11-25T12:00:00Z")[1]["run_id"], candidate["id"])

    def test_cli_default_publishes_and_identical_input_is_idempotent(self):
        self.article(aid="bbbbbbbb")
        args = ["--graph", str(self.graph)]
        published = self.command(*args)
        self.assertEqual(published["active"], published["id"])
        self.assertEqual(published["reused"], 2)
        self.assertEqual(self.command(*args)["id"], published["id"])
        self.assertEqual(len(versions(self.repo)["switches"]), 1)

    def test_incomplete_or_corrupt_delivery_cannot_replace_live_data(self):
        self.article(aid="bbbbbbbb")
        doc = self.docs/"bbbbbbbb.md"
        text = doc.read_text(encoding="utf8")
        doc.unlink()
        with self.assertRaisesRegex(ValueError, "Markdown"):
            self.start(incremental=True)
        doc.write_text(text, encoding="utf8")
        run = self.start(incremental=True)
        with self.assertRaisesRegex(ValueError, "complete"):
            activate(self.repo, run)
        run = self.agent.run(run["id"])
        Path(run["snapshot_ref"]).write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "integrity"):
            activate(self.repo, run)
        self.assertEqual(research_view(self.repo)["news_version"], self.old["id"])

    def test_removal_requires_explicit_acceptance(self):
        self.article(aid="bbbbbbbb")
        with closing(sqlite3.connect(self.graph)) as db, db:
            for table in ("articles", "triples"):
                db.execute(f"DELETE FROM {table} WHERE article_id='aaaaaaaa'")
        with self.assertRaisesRegex(ValueError, "allow-removals"):
            self.start(incremental=True)
        run = self.finish(incremental=True, allow_removals=True)
        self.assertEqual(run["changes"]["removed"], ["aaaaaaaa"])
        activate(self.repo, run)
        self.assertEqual(research_view(self.repo)["stocks"][0]["news"][0]["ids"], ["bbbbbbbb"])

    def test_stale_candidate_cannot_overwrite_another_release(self):
        self.article(aid="bbbbbbbb")
        candidate = self.finish(incremental=True)
        self.article(aid="cccccccc")
        newer = self.finish(incremental=True)
        activate(self.repo, newer)
        with self.assertRaisesRegex(ValueError, "Active version changed"):
            activate(self.repo, candidate)
        self.assertEqual(versions(self.repo)["active"], newer["id"])
