"""Compact, read-only projections for the research workbench."""
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from pathlib import Path


def read_links(database, cutoff):
    links = defaultdict(list)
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


def load_batches(folder: Path, database=None):
    summary = json.loads((folder / "summary.json").read_text(encoding="utf8"))
    stocks = {}
    links = read_links(database, summary["as_of"])
    for company in summary["companies"]:
        code = company["ts_code"]
        stocks[code] = dict(code=code, name=company["name"], bars={}, news=[])
    for path in sorted((folder / "batches").glob("*.json")):
        batch = json.loads(path.read_text(encoding="utf8"))
        stock = stocks[batch["ts_code"]]
        if batch["as_of"] != summary["as_of"]:
            raise ValueError(f"快照时间不一致 {path.name}")
        windows = {w["news_id"]: w for w in batch["windows"]}
        explanations = {a["news_id"]: a["explanation"]
                        for a in (batch.get("interpretation") or {}).get("assessments", [])}
        for article in batch["news"]:
            key = article["news_id"]
            w = windows[key]
            for obs in w["observations"]:
                date = obs["trade_date"]
                bar = [date, obs["close"], obs["volume_shares"]]
                if stock["bars"].setdefault(date, bar) != bar:
                    raise ValueError(f"行情冲突 {stock['code']} {date}")
            ids = article.get("article_ids", [])
            run = batch.get("linking_run", {}).get("run_id")
            relations = [t for aid in ids for t in links[run, stock["code"], aid]]
            events = []
            for event in article["accepted_events"]:
                events.append(dict(id=event.get("event_id"), kind=event["event_type"], summary=event["summary"],
                    participants=[dict(name=p["name"], role=p["role"], code=p.get("ts_code"),
                                       quote=event["evidence"][p["evidence_index"]]["quote"])
                                  for p in event["participants"]]))
            stock["news"].append(dict(
                ids=ids, relations=relations, events=events,
                title=article["title"], source=article["source"], url=article["url"],
                time=w["published_local"], anchor=w["anchor_date"], changes=w["post_close_change_pct"],
                reviewed=bool(article["accepted_events"]), explanation=explanations.get(key),
                quotes=[e["quote"] for e in article["evidence"]]))
    for company in summary["companies"]:
        stock = stocks[company["ts_code"]]
        if len(stock["news"]) != company["news"]:
            raise ValueError(f"新闻批次不完整 {stock['code']}")
        stock["bars"] = sorted(stock["bars"].values())
        stock["news"].sort(key=lambda item: item["time"], reverse=True)
    return dict(label="历史研究 · 未复权", stocks=list(stocks.values()))


def from_dashboard(report):
    stocks = []
    for code, data in report["reports"].items():
        bars = [[p["date"], p["close"], p["volume"]] for p in data["prices"]]
        news = []
        for item in reversed(data["news"]):
            news.append(dict(ids=[item["id"]], relations=item.get("triples", []), events=[],
                             title=item["title"], source=item["source"], url=item.get("url"),
                             time=item["published_at"], anchor=item["effective_date"],
                             quotes=[item["body"]] if item.get("body") else []))
        stocks.append(dict(code=code, name=data["stock"]["company"], bars=bars, news=news))
    return dict(label=report["dataset"]["label"], stocks=stocks)


if __name__ == "__main__":
    import argparse
    from .server import serve

    parser = argparse.ArgumentParser(description="浏览多公司历史研究报告")
    parser.add_argument("folder", type=Path, nargs="?")
    parser.add_argument("--sources", type=Path, help="可重载的数据源清单")
    parser.add_argument("--port", type=int, default=8772)
    parser.add_argument("--database", type=Path, help="只读加载报告关联任务的图谱关系")
    args = parser.parse_args()
    from .sources import Sources
    if args.sources or not args.folder:
        source = Sources(args.sources or Path("configs/workbench.json"))
    else:
        source = load_batches(args.folder, args.database)
    serve(None, port=args.port, workbench=source)
