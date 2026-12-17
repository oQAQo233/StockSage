"""Single local worker, durable component checkpoints and explicit crash recovery."""
import json
import time
from uuid import uuid4

from stocksage.domain import DataScope, digest, encode, json_text


class UnknownJob(KeyError):
    """The requested job is absent from the selected database."""


class JobService:
    def __init__(self, repo, market=None, news=None, processor=None):
        self.repo, self.market, self.news, self.processor = repo, market, news, processor

    def submit(self, scope, components=("market", "news", "knowledge"), request_key=None):
        if not isinstance(scope, DataScope) or not components or set(components) - {"market", "news", "knowledge"}:
            raise ValueError("Invalid job scope/components")
        payload = dict(scope=encode(scope), components=[name for name in ("market","news","knowledge") if name in components],
                       market_mode=self.repo.config.market_mode)
        idem = digest([payload, request_key])
        job = dict(id=uuid4().hex, job_id=None, status="queued", checkpoint={}, gaps=[], attempts=0, **payload)
        job["job_id"] = job["id"]
        with self.repo.transaction() as db:
            db.execute("INSERT OR IGNORE INTO ss_jobs VALUES (?,?,?,?,?)", (job["id"], idem, "queued", self.repo.time(), json_text(job)))
            row = db.execute("SELECT payload FROM ss_jobs WHERE idem_key=?", (idem,)).fetchone()
        return json.loads(row[0])

    def status(self, job_id):
        job = self.repo.get("jobs", job_id)
        if job is None:
            raise UnknownJob(job_id)
        return job

    def list_jobs(self, limit=20):
        """Bounded summaries let CLI users find job IDs without dumping source data."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Job list limit must be between 1 and 100")
        with self.repo.transaction() as db:
            rows = db.execute("SELECT id,status,updated_at,payload FROM ss_jobs ORDER BY updated_at DESC,id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(job_id=row["id"],status=row["status"],updated_at=row["updated_at"],
                     scope=json.loads(row["payload"])["scope"]) for row in rows]

    def _save(self, job):
        with self.repo.transaction() as db:
            db.execute("UPDATE ss_jobs SET status=?,updated_at=?,payload=? WHERE id=?", (job["status"], self.repo.time(), json_text(job), job["id"]))

    def recover(self, job_id):
        """Operator asserts the former local worker has stopped; no implicit lease stealing."""
        with self.repo.transaction() as db:
            row = db.execute("SELECT payload FROM ss_jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise UnknownJob(job_id)
            job = json.loads(row[0])
            if job["status"] == "running":
                job["status"] = "queued"
                db.execute("UPDATE ss_jobs SET status='queued',updated_at=?,payload=? WHERE id=?", (self.repo.time(), json_text(job), job_id))
        return job

    def run(self, job_id):
        with self.repo.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload,status FROM ss_jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise UnknownJob(job_id)
            job = json.loads(row[0])
            if row[1] in {"success", "running"}:
                return job
            job["status"] = "running"
            job["attempts"] += 1
            db.execute("UPDATE ss_jobs SET status='running',updated_at=?,payload=? WHERE id=?", (self.repo.time(), json_text(job), job_id))
        scope = DataScope(**job["scope"])
        # Old jobs were created for the full collector. Never reinterpret a persisted
        # request when a worker restarts with a different permission profile.
        if "market" in job["components"] and job.get("market_mode", "full") != self.repo.config.market_mode:
            job["status"] = "failed"
            job["gaps"] = [dict(component="market", detail=["market_mode_mismatch; restart worker with the job's market_mode or submit a new job"])]
            self._save(job)
            return job
        started = time.monotonic()
        for name in job["components"]:
            if job["checkpoint"].get(name, {}).get("status") == "success":
                continue
            if time.monotonic() - started >= self.repo.config.max_seconds:
                job["checkpoint"][name] = dict(status="partial",gaps=["job_time_budget_exhausted; run-job to continue"])
                self._save(job)
                break
            try:
                if name == "market":
                    value = self.market.acquire(scope) if self.market else dict(status="partial", gaps=["market_adapter_unconfigured"])
                elif name == "news":
                    securities = self.repo.market.records("security", as_of=self.repo.time())
                    query = next((r["security_name"] for r in securities if len(scope.symbols) == 1 and r["ts_code"] == scope.symbols[0]), " ".join(scope.symbols))
                    value = self.news.acquire(scope, query=query) if self.news else dict(status="partial", gaps=["news_adapter_unconfigured; import_documents_available"])
                else:
                    def checkpoint(value):
                        job["checkpoint"][name] = value
                        self._save(job)
                    value = self.processor.process_scope(scope, previous=job["checkpoint"].get(name), checkpoint=checkpoint) if self.processor else dict(status="partial", gaps=["processor_unconfigured"])
                if value.get("status") not in {"success", "partial", "failed"}:
                    raise ValueError("Invalid component result")
                if name in {"market", "news"}:
                    job["checkpoint"].pop("knowledge",None)  # acquisition retry may change catalog/documents
                job["checkpoint"][name] = value
            except Exception as error:
                job["checkpoint"][name] = dict(status="failed", gaps=[name + ":" + type(error).__name__])
            self._save(job)
        states = [job["checkpoint"].get(name,{}).get("status","queued") for name in job["components"]]
        job["status"] = "success" if all(s == "success" for s in states) else "failed" if all(s == "failed" for s in states) else "partial"
        job["gaps"] = [dict(component=k, detail=job["checkpoint"].get(k,{}).get("gaps",job["checkpoint"].get(k,{}).get("warnings", ["component_pending"])))
                       for k in job["components"] if job["checkpoint"].get(k,{}).get("status") != "success"]
        self._save(job)
        return job

    def work(self):
        with self.repo.transaction() as db:
            ids = [r[0] for r in db.execute("SELECT id FROM ss_jobs WHERE status='queued' ORDER BY updated_at,id")]
        return [self.run(i) for i in ids]
