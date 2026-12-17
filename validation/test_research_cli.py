"""Job lookup diagnostics must be actionable and never create a mistaken database."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from stocksage.domain import DataScope
from stocksage.foundation import AppConfig, Repository
from stocksage.foundation.jobs import JobService, UnknownJob
from stocksage.research import main


class ResearchJobCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.config = AppConfig(database=root/"selected.sqlite3",artifacts=root/"artifacts")
        self.repo = Repository(self.config)
        self.jobs = JobService(self.repo)
        self.scope = DataScope(("688012.SH",),"2026-11-16","2026-11-17","2026-11-19T12:00:00+08:00")

    def invoke(self, args):
        stdout,stderr = io.StringIO(),io.StringIO()
        with patch("stocksage.research.AppConfig.from_env",return_value=self.config),redirect_stdout(stdout),redirect_stderr(stderr):
            try:
                result = main(args)
            except SystemExit as error:
                return error.code,None,stdout.getvalue(),stderr.getvalue()
        return 0,result,stdout.getvalue(),stderr.getvalue()

    def test_missing_job_has_consistent_service_error(self):
        for action in (self.jobs.status,self.jobs.run,self.jobs.recover):
            with self.subTest(action=action.__name__),self.assertRaises(UnknownJob):
                action("missing")

    def test_unknown_lookup_commands_explain_placeholder_and_database(self):
        for command in ("job","run-job","recover-job"):
            with self.subTest(command=command):
                code,_,stdout,stderr = self.invoke([command,"JOB_ID"])
                self.assertEqual(code,2)
                self.assertFalse(stdout)
                self.assertNotIn("Traceback",stderr)
                self.assertIn(str(self.config.database),stderr)
                self.assertIn("jobs",stderr)
                self.assertIn("占位符",stderr)

    def test_jobs_list_shows_real_ids_and_bounded_scope(self):
        one = self.jobs.submit(self.scope,request_key="one")
        self.jobs.submit(self.scope,request_key="two")
        code,result,stdout,stderr = self.invoke(["jobs","--limit","1"])
        self.assertEqual(code,0)
        self.assertFalse(stderr)
        self.assertEqual(result,json.loads(stdout))
        self.assertEqual(result["database"],str(self.config.database))
        self.assertEqual(len(result["jobs"]),1)
        self.assertEqual(set(result["jobs"][0]),{"job_id","status","updated_at","scope"})
        code,result,_,_ = self.invoke(["job",one["job_id"]])
        self.assertEqual(code,0)
        self.assertEqual(result["job_id"],one["job_id"])

    def test_empty_job_list_is_success(self):
        code,result,_,_ = self.invoke(["jobs"])
        self.assertEqual(code,0)
        self.assertEqual(result["jobs"],[])

    def test_invalid_limits_are_rejected(self):
        for limit in (0,101):
            code,_,_,stderr = self.invoke(["jobs","--limit",str(limit)])
            self.assertEqual(code,2)
            self.assertNotIn("Traceback",stderr)
        for limit in (False,0,101,"1"):
            with self.assertRaises(ValueError):
                self.jobs.list_jobs(limit)

    def test_wrong_database_path_is_not_created(self):
        missing = self.config.database.parent/"typo"/"not_created.sqlite3"
        self.config = AppConfig(database=missing)
        for command in (["jobs"],["job","missing"],["run-job","missing"],["recover-job","missing"]):
            with self.subTest(command=command):
                code,_,_,stderr = self.invoke(command)
                self.assertEqual(code,2)
                self.assertIn("数据库不存在",stderr)
                self.assertFalse(missing.parent.exists())

    def test_real_id_in_other_database_is_not_silently_rerouted(self):
        from dataclasses import replace
        foreign = Repository(replace(self.config,database=self.config.database.parent/"other.sqlite3"))
        job = JobService(foreign).submit(self.scope)
        code,_,_,stderr = self.invoke(["job",job["job_id"]])
        self.assertEqual(code,2)
        self.assertIn("--database",stderr)
        self.assertEqual(self.jobs.list_jobs(),[])

    def test_explicit_database_option_is_forwarded(self):
        job = self.jobs.submit(self.scope)
        with patch("stocksage.research.AppConfig.from_env",wraps=AppConfig.from_env) as configuration,redirect_stdout(io.StringIO()):
            result = main(["--database",str(self.config.database),"job",job["job_id"]])
        configuration.assert_called_once_with(database=self.config.database)
        self.assertEqual(result["job_id"],job["job_id"])


if __name__ == "__main__":
    unittest.main()
