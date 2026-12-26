"""Read historical batches and consistent, evidence-checked SQLite snapshots."""
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from ..foundation import AppConfig, Repository
from ..knowledge_processing.discovery import load_linking_snapshot
from ..knowledge_processing.fusion import fusion_view
from .views import from_batches, from_knowledge


def read_links(database, cutoff):
    links: defaultdict[tuple[str, str, str], list[dict]] = defaultdict(list)
    if database is None:
        return links
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for run, timestamp, payload in db.execute(
                "SELECT run_id, processed_at, payload FROM ss_entity_links "
                "WHERE json_extract(payload, '$.status') = 'matched'"):
            if datetime.fromisoformat(timestamp) > datetime.fromisoformat(cutoff):
                continue
            row = json.loads(payload)
            for code in row["ts_codes"]:
                for t in row["triples"]:
                    links[run, code, row["article_id"]].append(dict(
                        subject=t["subject"], predicate=t["predicate"], object=t["object"], role=t.get("role"),
                        quote=(row.get("evidence") or {}).get("quote", "")))
    return links


def load_batches(folder: Path, database=None, *, include_cutoff=False):
    summary = json.loads((folder / "summary.json").read_text(encoding="utf8"))
    links = read_links(database, summary["as_of"])
    batches = ((path.name, json.loads(path.read_text(encoding="utf8")))
               for path in sorted((folder / "batches").glob("*.json")))
    data = from_batches(summary, batches, links)
    if include_cutoff:
        data["as_of"] = summary["as_of"]
    return data


def database_snapshot(path, artifacts=None, *, run_id=None):
    artifacts = artifacts or path.parent/"research_artifacts"
    if not artifacts.is_dir():
        raise ValueError("Missing artifacts")
    with TemporaryDirectory() as tmp:
        copied = Path(tmp)/"snapshot.db"
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as src, closing(sqlite3.connect(copied)) as dst:
            src.backup(dst)
        repo = Repository(AppConfig(database=copied,artifacts=artifacts.resolve()))
        return research_view(repo, run_id)


def research_view(repo, run_id=None):
    cutoff, run, snapshot, rows = load_linking_snapshot(repo, run_id=run_id)
    if not run or run["run_status"] != "complete":
        raise ValueError("Linking incomplete")
    names = {r["ts_code"]:r["security_name"] for r in repo.market.records("security",as_of=cutoff)}
    bars = defaultdict(list)
    for p in repo.market.records("price",as_of=cutoff):
        bars[p["ts_code"]].append([p["trade_date"],p["close"],p["volume_shares"]])
    articles = {a["article_id"]:a for a in snapshot["graph"]["articles"] if not a.get("duplicate_of")}

    def visible(row):
        return row["article_id"] in articles and row.get("published_at")

    links = [r for r in rows if r["status"] == "matched" and r["evidence"] and r["ts_codes"] and visible(r)]
    events = [e for e in fusion_view(repo, as_of=cutoff, linking_run_id=run["run_id"])["accepted"]
              if any(p.get("ts_code") for p in e["participants"]) and visible(e)]
    for row in links:
        repo.evidence(row["evidence"], cutoff)
    for event in events:
        for ref in event["evidence"]:
            repo.evidence(ref, cutoff)

    data = from_knowledge(cutoff, names, bars, articles, links, events)
    data["news_version"] = run["run_id"]
    if run_id and "remap" in snapshot["graph"]:
        from ..knowledge_processing.event_candidates import event_candidates
        from ..analysis.fusion_reports import index_graph
        export = event_candidates(repo, run_id, loaded=(cutoff, run, snapshot, rows))
        data["fusion"] = index_graph(export, snapshot["graph"], names, bars)
    return data
