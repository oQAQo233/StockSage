"""Stage news deliveries and atomically publish validated linking runs."""
import argparse
import json
from pathlib import Path
import sqlite3

from .analysis.network import build_network
from .foundation import AppConfig, Repository
from .knowledge_processing.entity_linking import LinkingAgent, select_link_run
from .workbench.data import research_view


def summary(run):
    return {key: run[key] for key in (
        "id", "created_at", "source", "snapshot_hash", "catalog_as_of", "catalog_securities",
        "policy", "parent", "status", "total", "processed", "pending", "reused", "counts",
        "changes", "errors") if key in run}


def versions(repo):
    with repo.transaction() as db:
        active = select_link_run(db, repo.time())
        runs = [summary(json.loads(r[0])) for r in db.execute(
            "SELECT payload FROM ss_link_runs ORDER BY created_at DESC,id DESC")]
        switches = [dict(r) for r in db.execute("SELECT * FROM ss_news_switches ORDER BY seq DESC")]
    return dict(active=active["id"] if active else None, versions=runs, switches=switches)


def activate(repo, run, *, explicit=False):
    if run["status"] != "complete":
        raise ValueError("Only complete linking runs can be activated")
    view = research_view(repo, run["id"])
    if not any(stock["news"] for stock in view["stocks"]):
        raise ValueError("No visible linked news to publish")
    graph = build_network(view)
    with repo.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        now = repo.time()
        current = select_link_run(db, now)
        previous = current["id"] if current else None
        if previous != run["id"] and not explicit and previous != run.get("parent"):
            raise ValueError("Active version changed. Review --list before explicit --activate")
        if previous != run["id"] or not db.execute("SELECT 1 FROM ss_news_switches LIMIT 1").fetchone():
            db.execute("INSERT INTO ss_news_switches(activated_at,run_id) VALUES (?,?)", (now, run["id"]))
    return dict(active=run["id"], previous=previous, graph_version=graph["version"],
                nodes=len(graph["nodes"]), edges=len(graph["edges"]))


def main(argv=None, *, prog=None):
    parser = argparse.ArgumentParser(prog=prog, description=__doc__)
    parser.add_argument("--database", type=Path, default=AppConfig.database)
    parser.add_argument("--artifacts", type=Path)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--list", action="store_true", help="List versions and switch history")
    actions.add_argument("--activate", metavar="ID", help="Validate and switch to a completed version")
    actions.add_argument("--resume", metavar="ID", help="Continue a frozen rule update")
    actions.add_argument("--graph", type=Path, help="Complete NewsKG delivery (default data/news_knowledge/kg.sqlite3)")
    parser.add_argument("--documents", type=Path, help="Markdown directory (default md beside graph)")
    parser.add_argument("--allow-removals", action="store_true", help="Accept articles absent from the new delivery")
    parser.add_argument("--stage-only", action="store_true", help="Do not publish the candidate")
    parser.add_argument("--limit", type=int, help="Process one batch of 1-10000 new units, then stop")
    args = parser.parse_args(argv)
    if not args.database.is_file():
        parser.error("Existing market database required")
    if args.limit is not None and not 1 <= args.limit <= 10000:
        parser.error("--limit must be between 1 and 10000")
    if (args.list or args.activate or args.resume) and (args.documents or args.allow_removals):
        parser.error("Delivery options apply only to a new update")
    if (args.list or args.activate) and (args.stage_only or args.limit):
        parser.error("Batch options apply only to an update")
    try:
        repo = Repository(AppConfig(database=args.database, artifacts=args.artifacts))
        agent = LinkingAgent(repo)
        if args.list:
            result = versions(repo)
        elif args.activate:
            result = activate(repo, agent.get(args.activate), explicit=True)
        else:
            if args.resume:
                run = agent.get(args.resume)
                if "changes" not in run:
                    raise ValueError("Use research resume-linking for a legacy task")
            else:
                graph = args.graph or Path("data/news_knowledge/kg.sqlite3")
                run = agent.start(graph, documents=args.documents or graph.parent/"md",
                                  incremental=True, allow_removals=args.allow_removals)
            while run["status"] != "complete":
                before = run["processed"]
                run = agent.run(run["id"], limit=args.limit or 10000)
                if run["status"] != "complete" and run["processed"] <= before:
                    raise ValueError(f"No progress. Check version {run['id']} with --list")
                if args.limit:
                    break
            result = summary(run)
            if run["status"] == "complete" and not args.stage_only:
                result.update(activate(repo, run))
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=True, indent=2))
