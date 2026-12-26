"""Local three-layer CLI: python -m stocksage.research --help."""
import argparse
import json
from pathlib import Path

from stocksage.agent_app import application
from stocksage.domain import DataScope
from stocksage.foundation import AppConfig
from stocksage.foundation.acquisition import import_documents, NewsAdapter
from stocksage.foundation.jobs import UnknownJob
from stocksage.foundation.snapshots import verify_snapshot


def main(argv=None, *, prog=None):
    parser = argparse.ArgumentParser(prog=prog, description="Persistent stock research with evidence, local jobs and explicit cutoffs")
    parser.add_argument("--database", type=Path)
    parser.add_argument("--artifacts", type=Path)
    parser.add_argument("--backend", choices=["rule", "llm"], default="rule")
    parser.add_argument("--market", action="store_true", help="Enable configured Tushare acquisition")
    parser.add_argument("--market-mode", choices=["full", "daily-only"], help="Acquisition profile; daily-only skips stock_basic and other high-permission APIs")
    parser.add_argument("--news-source", choices=["fixtures", "cn-finance", "rss", "gdelt", "guardian", "eastmoney", "ths", "sina-fin"])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("config-status", help="Print configuration booleans, never credentials")
    feedback = commands.add_parser("concept-feedback", help="Compare C/D on frozen news-trends JSON exports")
    feedback.add_argument("reports", nargs="+", help="JSON paths or quoted glob patterns")
    feedback.add_argument("--validation-start", required=True)
    feedback.add_argument("--test-start", required=True)
    feedback.add_argument("--horizon", type=int, choices=[1, 3, 5], default=3)
    feedback.add_argument("--minimum", type=int, default=5, help="Minimum train and validation count per child")
    feedback.add_argument("--out", type=Path, help="Export JSON and a sibling Markdown report")
    trends = commands.add_parser("news-trends", help="Align news publication with observed stock price/volume windows")
    trends.add_argument("security")
    trends.add_argument("--start", required=True, help="First news publication day in Asia/Shanghai")
    trends.add_argument("--end", required=True, help="Last news publication day in Asia/Shanghai")
    trends.add_argument("--price-end", help="Last price day to use; defaults to news end")
    trends.add_argument("--as-of", help="Actual observation cutoff; defaults to now")
    trends.add_argument("--run-id", help="Frozen source linking run")
    trends.add_argument("--interpret", action="store_true", help="Call the configured model once to interpret 1-10 news windows")
    trends.add_argument("--out", type=Path, help="Export complete JSON and a sibling Markdown report")
    fusion = commands.add_parser("fuse-news", help="Extract and model-review source events from a frozen NewsKG snapshot")
    fusion.add_argument("--run-id", help="Source graph linking run ID")
    fusion.add_argument("--article-id", action="append", help="Repeat to select articles; omit to select the nonduplicate dated corpus")
    fusion.add_argument("--limit", type=int, default=3, help="Articles per bounded model batch (1-30)")
    leads = commands.add_parser("event-candidates", help="Export offline remap leads for event review")
    leads.add_argument("--run-id", required=True)
    leads.add_argument("--review-run-id", help="Compare prior fusion decisions for identical document versions")
    leads.add_argument("--out", type=Path)
    refusion = commands.add_parser("resume-fusion", help="Continue pending articles of a fusion run")
    refusion.add_argument("fusion_run_id")
    refusion.add_argument("--limit", type=int, default=3)
    recover_fusion = commands.add_parser("recover-fusion", help="Operator confirms old worker stopped; unlock an interrupted fusion run")
    recover_fusion.add_argument("fusion_run_id")
    fused = commands.add_parser("fusion-results", help="Read model-reviewed events, review candidates and stored market observations")
    fused.add_argument("security", nargs="?")
    fused.add_argument("--run-id", help="Fusion run ID")
    fused.add_argument("--as-of")
    fused.add_argument("--start")
    fused.add_argument("--end")
    fused.add_argument("--out",type=Path)
    listing = commands.add_parser("jobs", help="List recent job IDs, status, scope and the selected database")
    listing.add_argument("--limit",type=int,default=20,help="Number of jobs to list (1-100)")
    imp = commands.add_parser("import-documents")
    imp.add_argument("manifest", type=Path)
    link = commands.add_parser("link-graph", help="Link a read-only NewsKG snapshot to the local securities catalog")
    link.add_argument("graph", type=Path)
    link.add_argument("--remap", type=Path, help="Optional matching NewsKG schema_remap/remap.sqlite3 (v2)")
    link.add_argument("--documents", type=Path, help="Directory containing article-ID markdown files")
    link.add_argument("--mode", choices=["rule", "llm"], default="rule")
    link.add_argument("--catalog-as-of", help="Timezone-aware cutoff for catalog observations")
    link.add_argument("--limit", type=int, default=1000, help="Maximum mentions per resumable batch (1-10000)")
    relink = commands.add_parser("resume-linking", help="Continue the frozen inputs of a graph linking run")
    relink.add_argument("run_id")
    relink.add_argument("--limit", type=int, default=1000)
    coverage = commands.add_parser("link-coverage", help="Audit direct remap claims and observed price coverage")
    coverage.add_argument("--run-id", required=True)
    coverage.add_argument("--as-of", help="Timezone-aware observation cutoff")
    coverage.add_argument("--out", type=Path, help="Export claim and window details as JSON")
    links = commands.add_parser("graph-links", help="Read matched graph claims and review candidates for a security")
    links.add_argument("security")
    links.add_argument("--run-id")
    links.add_argument("--as-of")
    links.add_argument("--start")
    links.add_argument("--end")
    links.add_argument("--limit", type=int, default=30)
    discover = commands.add_parser("news-stocks", help="Find securities from a news keyword or article, with evidence")
    discover.add_argument("query", nargs="?", help="Literal keyword, e.g. 机器人")
    discover.add_argument("--article-id")
    discover.add_argument("--evidence-limit", type=int, default=3, help="Distinct article evidence per stock (1-20)")
    discover.add_argument("--related-only", action="store_true", help="Exclude article-only co-mentions; graph edges still require review")
    audit = commands.add_parser("review-links", help="Inspect link decisions without changing their status")
    audit.add_argument("--query")
    audit.add_argument("--status", nargs="+", choices=["matched", "needs_review", "ambiguous", "unmatched", "non_company"],
        default=["needs_review", "ambiguous"])
    for cmd in (discover, audit):
        cmd.add_argument("--run-id")
        cmd.add_argument("--as-of")
        cmd.add_argument("--start")
        cmd.add_argument("--end")
        cmd.add_argument("--limit", type=int, default=20)
        cmd.add_argument("--offset", type=int, default=0)
        cmd.add_argument("--out", type=Path, help="Write full JSON to this file and print a compact summary")
    for name in ("research", "prepare"):
        cmd = commands.add_parser(name)
        cmd.add_argument("security", help="Exchange qualified code, e.g. 000001.SZ")
        cmd.add_argument("--start", required=True)
        cmd.add_argument("--end", required=True)
        cmd.add_argument("--as-of", help="Timezone aware cutoff; omit to use actual observation time after preparation")
        cmd.add_argument("--availability", choices=["observed", "disclosed_assumption"], default="observed")
        if name == "research":
            cmd.add_argument("--mode", choices=["local", "model"], default="local")
            cmd.add_argument("--run-jobs", action="store_true", help="Run local preparation worker then resume")
    for name, key in (("resume", "session_id"), ("retry-session", "session_id"), ("session", "session_id"), ("job", "job_id"), ("run-job", "job_id"), ("recover-job", "job_id"), ("verify-snapshot", "snapshot_id")):
        cmd = commands.add_parser(name)
        cmd.add_argument(key)
    commands.add_parser("worker", help="Run all queued jobs once")
    demo = commands.add_parser("demo", help="Frozen fictional market/news and local mock LLM protocol acceptance")
    demo.add_argument("--output", type=Path, default=Path("output/research_acceptance"))
    args = parser.parse_args(argv)
    if args.command == "concept-feedback":
        from glob import glob
        from stocksage.knowledge_processing.feedback import compare_concepts, feedback_samples

        paths = set()
        for pattern in args.reports:
            matches = sorted(glob(pattern))
            if not matches:
                parser.error(f"No news-trends files matched {pattern}")
            paths.update(Path(p).resolve() for p in matches)
        if args.out and (args.out.suffix.lower() != ".json" or args.out.resolve() in paths
                         or args.out.with_suffix(".md").resolve() in paths):
            parser.error("Choose a separate .json output file")
        try:
            reports = (json.loads(p.read_text(encoding="utf-8-sig")) for p in sorted(paths))
            samples = feedback_samples(reports, args.validation_start, args.test_start, args.horizon)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            parser.error(f"Invalid feedback inputs: {error}")
        if args.minimum < 2:
            parser.error("--minimum must be at least 2")
        result = compare_concepts(samples, args.minimum)
    elif args.command == "demo":
        from stocksage.research_demo import run_demo
        result = run_demo(args.output)
    else:
        overrides = {k:getattr(args,k) for k in ("database", "artifacts", "market_mode") if getattr(args,k) is not None}
        config = AppConfig.from_env(**overrides)
        if args.command == "jobs" and not 1 <= args.limit <= 100:
            parser.error("jobs --limit 必须在 1 到 100 之间")
        if args.command in {"jobs", "job", "run-job", "recover-job", "resume-linking", "graph-links", "link-coverage", "news-stocks", "review-links", "event-candidates", "fuse-news", "resume-fusion", "recover-fusion", "fusion-results", "news-trends"} and not config.database.is_file():
            parser.error(f"任务数据库不存在：{config.database}。请使用创建任务时的 --database，或先执行 prepare/research 创建任务。")
        if args.command == "config-status":
            from stocksage.tushare.client import environment_token
            result = dict(tushare_configured=bool(environment_token()), llm_configured=config.model.configured,
                          json_output=config.model.json_output, tool_calling=config.model.tool_calling,
                          market_mode=config.market_mode)
        else:
            app = application(config, backend=args.backend, market_enabled=args.market)
            if args.news_source:
                from stocksage.news_knowledge.sources import build_source
                app.jobs.news = NewsAdapter(app.repo, build_source(args.news_source))
            if args.command == "news-trends":
                from stocksage.knowledge_processing.trends import news_trends, interpret_trends
                from stocksage.llm import ModelUnavailable
                try:
                    result = news_trends(app.repo, args.security, start_date=args.start, end_date=args.end,
                        as_of=args.as_of, price_end=args.price_end, run_id=args.run_id)
                    if args.interpret:
                        result = interpret_trends(app.repo, app.model, result)
                except (ValueError, OSError, ModelUnavailable) as error:
                    parser.error(str(error))
            elif args.command == "event-candidates":
                from stocksage.knowledge_processing.event_candidates import event_candidates
                try:
                    result = event_candidates(app.repo, args.run_id, args.review_run_id)
                except (ValueError, OSError) as error:
                    parser.error(str(error))
            elif args.command in {"fuse-news", "resume-fusion", "recover-fusion", "fusion-results"}:
                from stocksage.knowledge_processing.fusion import FusionAgent, fusion_view
                agent = FusionAgent(app.repo,app.model)
                try:
                    if args.command == "fuse-news":
                        run = agent.start(args.run_id,args.article_id)
                        result = agent.run(run["id"],args.limit)
                    elif args.command == "resume-fusion":
                        result = agent.run(args.fusion_run_id,args.limit)
                    elif args.command == "recover-fusion":
                        result = agent.recover(args.fusion_run_id)
                    else:
                        result = fusion_view(app.repo,args.security,run_id=args.run_id,as_of=args.as_of,
                            start_date=args.start,end_date=args.end)
                        if args.security:
                            result["market"] = app.repo.market.stock_context(args.security,as_of=result["as_of"],
                                start_date=args.start,end_date=args.end)
                except (ValueError,OSError) as error:
                    parser.error(str(error))
            elif args.command in {"news-stocks", "review-links"}:
                from stocksage.knowledge_processing.discovery import discover_stocks, review_links
                options = dict(run_id=args.run_id, as_of=args.as_of, start_date=args.start, end_date=args.end,
                    limit=args.limit, offset=args.offset)
                try:
                    if args.command == "news-stocks":
                        result = discover_stocks(app.repo, args.query, article_id=args.article_id,
                            evidence_limit=args.evidence_limit, include_co_mentions=not args.related_only, **options)
                    else:
                        result = review_links(app.repo, statuses=args.status, query=args.query, **options)
                except (ValueError, OSError) as error:
                    parser.error(str(error))
            elif args.command == "link-coverage":
                from stocksage.knowledge_processing.link_coverage import link_coverage
                try:
                    result = link_coverage(app.repo, args.run_id, args.as_of)
                except (ValueError, OSError) as error:
                    parser.error(str(error))
            elif args.command in {"link-graph", "resume-linking", "graph-links"}:
                from stocksage.knowledge_processing.entity_linking import LinkingAgent, linked_graph
                linker = LinkingAgent(app.repo, app.model)
                try:
                    if args.command == "link-graph":
                        run = linker.start(args.graph, documents=args.documents, remap=args.remap,
                                           mode=args.mode, catalog_as_of=args.catalog_as_of)
                        result = linker.run(run["id"], limit=args.limit)
                    elif args.command == "resume-linking":
                        result = linker.run(args.run_id, limit=args.limit)
                    else:
                        result = linked_graph(app.repo, args.security, args.as_of or app.repo.time(), run_id=args.run_id,
                            limit=args.limit, start_date=args.start, end_date=args.end)
                except (ValueError, OSError) as error:
                    parser.error(str(error))
            elif args.command == "import-documents":
                result = dict(documents=import_documents(app.repo, args.manifest))
            elif args.command == "research":
                session = app.create(args.security, args.start, args.end, as_of=args.as_of, availability=args.availability, mode=args.mode)
                result = app.run(session["id"])
                if args.run_jobs and result["status"] == "waiting":
                    app.jobs.run(result["job_id"])
                    result = app.run(session["id"])
            elif args.command == "prepare":
                result = app.jobs.submit(DataScope((args.security,), args.start, args.end, args.as_of or app.repo.time(), args.availability))
            elif args.command == "resume":
                result = app.run(args.session_id)
            elif args.command == "retry-session":
                result = app.retry(args.session_id)
            elif args.command == "session":
                result = app.get(args.session_id)
            elif args.command == "jobs":
                result = dict(database=str(config.database),jobs=app.jobs.list_jobs(args.limit))
            elif args.command in {"job", "run-job", "recover-job"}:
                action = {"job":app.jobs.status,"run-job":app.jobs.run,"recover-job":app.jobs.recover}[args.command]
                try:
                    result = action(args.job_id)
                except UnknownJob:
                    parser.error(f"任务不存在：{args.job_id!r}；当前数据库：{config.database}。"
                                 "JOB_ID 是占位符，请使用 prepare/research 返回的 job_id（不是会话 id 或市场 run_id）。"
                                 "运行 jobs 列出真实 ID；如任务在其他库，用 --database 指定创建任务时的数据库。")
            elif args.command == "worker":
                result = app.jobs.work()
            else:
                result = verify_snapshot(app.repo, args.snapshot_id)
    output = getattr(args, "out", None)
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        if args.command == "concept-feedback":
            from stocksage.knowledge_processing.feedback import render_feedback
            output.with_suffix(".md").write_text(render_feedback(result), encoding="utf-8")
        if args.command in {"news-trends", "event-candidates"}:
            if args.command == "event-candidates":
                from stocksage.knowledge_processing.news_scope import render_scope as render_report
            else:
                from stocksage.knowledge_processing.trends import render_trends as render_report
            report_path = output.with_suffix(".md") if output.suffix.lower() != ".md" else output.with_name(output.name + ".md")
            report_path.write_text(render_report(result), encoding="utf-8")
        print(json.dumps(dict(output=str(output.resolve()),run=result.get("run",result.get("run_id")),
            **({"status":result["status"], "metrics":result["metrics"]} if args.command == "concept-feedback" else {}),
            **({"counts":result["counts"]} if "counts" in result else {}),
            **{k:result[k] for k in ("stock_total", "review_total", "article_total", "associated_article_total", "total") if k in result}),ensure_ascii=True,indent=2))
    else:
        # Windows PowerShell 5.1 may decode native UTF-8 stdout as CP936,
        # corrupting both Chinese text and JSON delimiters. ASCII escapes keep
        # pipes lossless regardless of the shell encoding; file exports stay UTF-8.
        print(json.dumps(result, ensure_ascii=True, indent=2))
    return result


def cli(argv=None, *, prog=None):
    # 控制台入口会把返回值传给 sys.exit，研究结果字典仅供 Python 调用者使用。
    main(argv, prog=prog)


if __name__ == "__main__":
    cli()
