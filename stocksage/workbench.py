"""Compact, read-only projections for the research workbench."""
import json
from pathlib import Path


def load_batches(folder: Path):
    summary = json.loads((folder / "summary.json").read_text(encoding="utf8"))
    stocks = {}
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
            stock["news"].append(dict(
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
            news.append(dict(title=item["title"], source=item["source"], url=item.get("url"),
                             time=item["published_at"], anchor=item["effective_date"],
                             quotes=[item["body"]] if item.get("body") else []))
        stocks.append(dict(code=code, name=data["stock"]["company"], bars=bars, news=news))
    return dict(label=report["dataset"]["label"], stocks=stocks)


if __name__ == "__main__":
    import argparse
    from .server import serve

    parser = argparse.ArgumentParser(description="浏览多公司历史研究报告")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--port", type=int, default=8768)
    args = parser.parse_args()
    serve(None, port=args.port, workbench=load_batches(args.folder))
