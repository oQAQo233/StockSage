"""Convert validated inputs to the in-memory workbench format."""
from collections import defaultdict
from datetime import datetime, timezone
import math

from ..analysis.impact import window


def event_view(event):
    return dict(id=event.get("event_id"), kind=event["event_type"], summary=event["summary"],
                participants=[dict(name=p["name"], role=p["role"], code=p.get("ts_code"),
                                   quote=event["evidence"][p["evidence_index"]]["quote"])
                              for p in event["participants"]])


def normalize(raw):
    cutoff = raw.get("as_of") or datetime.now(timezone.utc).isoformat()
    limit = datetime.fromisoformat(cutoff)
    if not limit.tzinfo:
        raise ValueError("Timezone required")
    stocks = {}
    articles: dict[str, tuple[datetime, str]] = {}
    for entry in raw["stocks"]:
        code = entry["code"]
        if not code or code in stocks:
            raise ValueError("Invalid code")
        bars = []
        seen = set()
        for day, close, volume in sorted(entry["bars"]):
            if day in seen or close <= 0 or volume < 0 or not all(map(math.isfinite, (close, volume))):
                raise ValueError("Invalid bar")
            seen.add(day)
            if datetime.fromisoformat(day+"T15:00:00+08:00") <= limit:
                bars.append([day, close, volume])
        stock = stocks[code] = dict(code=code, name=entry["name"], bars=bars, news=[])
        for item in entry.get("news", []):
            when = datetime.fromisoformat(item["time"])
            if not when.tzinfo:
                raise ValueError("Timezone required")
            if when > limit:
                continue
            aid = item["id"]
            if not isinstance(aid,str) or not aid or any(aid in n["ids"] for n in stock["news"]):
                raise ValueError("Missing or repeated article ID")
            if articles.setdefault(aid,(when,item["title"])) != (when,item["title"]):
                raise ValueError("Conflicting article IDs")
            w = window(stock, item["time"], cutoff)
            news = dict(ids=[item["id"]], title=item["title"], time=w["published_local"],
                        source=item.get("source", ""), url=item.get("url"), quotes=item.get("quotes", []),
                        relations=item.get("relations", []), events=item.get("events", []),
                        anchor=w["anchor_date"], changes=w["post_close_change_pct"],
                        reviewed=item.get("reviewed"))
            stock["news"].append(news)
        stock["news"].sort(key=lambda n:n["time"], reverse=True)
    return dict(label=raw["label"], stocks=list(stocks.values()), as_of=cutoff)


def from_batches(summary, batches, links):
    stocks = {}
    for company in summary["companies"]:
        code = company["ts_code"]
        stocks[code] = dict(code=code, name=company["name"], bars={}, news=[])
    for filename, batch in batches:
        stock = stocks[batch["ts_code"]]
        if batch["as_of"] != summary["as_of"]:
            raise ValueError(f"快照时间不一致 {filename}")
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
            events = [event_view(event) for event in article["accepted_events"]]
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


def from_knowledge(cutoff, names, bars, articles, rows, events):
    items: defaultdict[str, dict[str, dict]] = defaultdict(dict)

    def collect(code, row, evidence):
        aid = row["article_id"]
        article = articles[aid]
        item = items[code].setdefault(aid, dict(
            id=aid, title=article.get("title") or row.get("source_title") or aid,
            source=article.get("source") or "", url=article.get("url") or row.get("source_url"),
            time=row["published_at"], quotes=[], relations=[], events=[], reviewed=False))
        for ref in evidence:
            if ref["quote"] not in item["quotes"]:
                item["quotes"].append(ref["quote"])
        return item

    for row in rows:
        for code in row["ts_codes"]:
            item = collect(code, row, [row["evidence"]])
            for t in row["triples"]:
                item["relations"].append(dict(subject=t["subject"], predicate=t["predicate"],
                    object=t["object"], role=t["role"], quote=row["evidence"]["quote"]))
    for event in events:
        view = event_view(event)
        for code in {p["code"] for p in view["participants"] if p["code"]}:
            item = collect(code, event, event["evidence"])
            item["reviewed"] = True
            item["events"].append(view)
    stocks = [dict(code=c, name=names.get(c, c), bars=bars[c], news=list(news.values()))
              for c, news in sorted(items.items())]
    return normalize(dict(label="知识库 · 未复权", stocks=stocks, as_of=cutoff))
