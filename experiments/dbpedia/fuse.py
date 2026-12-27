"""Publish article-level evidence and market windows alongside the frozen DBpedia graph."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from stocksage.domain import now, utc
from stocksage.knowledge_processing.trends import SHANGHAI, align_window
from stocksage.tushare import MarketKnowledgeBase, StockScope, collect_daily_data
from stocksage.workbench.views import normalize
from .events import article_events, normalized
from .freeze import DEFAULT, readonly
from .linking import link_articles, paragraphs


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False)


def price_index(db, cache, cutoff):
    prices = defaultdict(dict)
    for (raw,) in db.execute("SELECT props FROM stock WHERE kind='Observation'"):
        p = json.loads(raw)
        if p["provider"] != "Tushare" or utc(p["observed_at"]) > utc(cutoff):
            continue
        prices[p["code"]][p["trade_date"]] = dict(
            trade_date=p["trade_date"], close=p["close"], volume_shares=p["volume"], price_basis=p["basis"],
            _provenance={k: p[k] for k in ("observed_at", "request_id", "observation_id")})
    if cache and cache.is_file():
        market = MarketKnowledgeBase(cache)
        if market.verify_raw()["status"] != "passed":
            raise ValueError("Tushare raw response verification failed")
        for bar in market.records("price", as_of=cutoff):
            # Freeze any overlapping observations to keep the baseline comparable.
            prices[bar["ts_code"]].setdefault(bar["trade_date"], bar)
    return {code: [bars[d] for d in sorted(bars)] for code, bars in prices.items()}


def windows(pairs, dates, prices, cutoff):
    return {(aid, code): align_window(dates[aid], prices.get(code, []), cutoff)
            for aid, code in sorted(pairs)}


def backfill_request(results, dates):
    missing = defaultdict(list)
    for (aid, code), window in results.items():
        if len(window["observations"]) != 11:
            missing[code].append(datetime.fromisoformat(dates[aid]).astimezone(SHANGHAI).date())
    if missing:
        days = [day for group in missing.values() for day in group]
        return dict(scope=StockScope(symbols=tuple(sorted(missing))),
                    start_date=(min(days)-timedelta(days=14)).isoformat(),
                    end_date=(max(days)+timedelta(days=14)).isoformat())


def pairs(rows):
    return {(r["article_id"], r["code"]) for r in rows}


def metrics(links, results=None):
    counts = dict(entities=len({(r["entity_id"], r["issuer_id"]) for r in links}),
                  articles=len({r["article_id"] for r in links}), securities=len({r["code"] for r in links}),
                  pairs=len(pairs(links)))
    if results is not None:
        counts.update(anchored=sum(bool(w["anchor_date"]) for w in results.values()),
                      security_anchor_days=len({(c, w["anchor_date"]) for (_, c), w in results.items()
                                                if w["anchor_date"]}),
                      windows_6_5=sum(len(w["observations"]) == 11 for w in results.values()))
    return counts


def materialize(db, links, results, prices, cutoff):
    db.executescript("""
        CREATE TABLE article_link(article_id,entity_id,issuer_id,name,code,status,method,paragraph,quote,
                                  PRIMARY KEY(article_id,entity_id,issuer_id,code));
        CREATE TABLE price_window(article_id,code,anchor_date,bar_count,payload,PRIMARY KEY(article_id,code));
        CREATE TABLE event_lead(id TEXT PRIMARY KEY,article_id,kind,state,status,payload);
        CREATE VIEW linked_claim AS
            SELECT l.code, l.entity_id, 'subject' AS role, c.* FROM claim c JOIN article_link l
              ON l.article_id=c.article_id AND l.entity_id=c.subject_id WHERE l.status='matched'
            UNION ALL
            SELECT l.code, l.entity_id, 'object', c.* FROM claim c JOIN article_link l
              ON l.article_id=c.article_id AND l.entity_id=c.object_id WHERE l.status='matched';
    """)
    db.executemany("""INSERT INTO article_link VALUES
        (:article_id,:entity_id,:issuer_id,:name,:code,:status,:method,:paragraph,:quote)""", links)
    db.executemany("INSERT INTO price_window VALUES (?,?,?,?,?)",
                   ((a, c, w["anchor_date"], len(w["observations"]), encode(w)) for (a, c), w in results.items()))
    names = dict(db.execute("SELECT json_extract(props,'$.code'),label FROM stock WHERE kind='Security'"))
    stocks = {c: dict(code=c, name=names[c], news=[],
                      bars=[[b["trade_date"], b["close"], b["volume_shares"]] for b in prices.get(c, [])])
              for c in sorted({c for _, c in results})}
    codes = defaultdict(dict)
    quotes = defaultdict(list)
    for r in links:
        if r["status"] == "matched":
            aid, code = r["article_id"], r["code"]
            codes[aid][r["entity_id"]] = code
            if r["quote"] not in quotes[aid, code]:
                quotes[aid, code].append(r["quote"])
    claims = defaultdict(list)
    for row in db.execute("SELECT * FROM claim ORDER BY triple_id"):
        if row["article_id"] in codes:
            claims[row["article_id"]].append(row)
    for aid, title, url, date, body in db.execute(
            "SELECT article_id,title,url,published_at,body FROM article ORDER BY article_id"):
        if aid not in codes:
            continue
        relations = defaultdict(list)
        lines = paragraphs(body)
        for claim in claims[aid]:
            for side in ("subject", "object"):
                code = codes[aid].get(claim[side + "_id"])
                if code:
                    quote = next((line for line in lines if all(normalized(claim[k]) in normalized(line)
                                  for k in ("subject", "object"))), "")
                    relations[code].append(dict(triple_id=claim["triple_id"], subject=claim["subject"],
                        predicate=claim["predicate"], object=claim["object"], role=side, quote=quote))
        events = defaultdict(list)
        for event in article_events(aid, body, claims[aid], codes[aid]):
            db.execute("INSERT INTO event_lead VALUES (?,?,?,?,?,?)",
                       (event["id"], aid, event["kind"], event["state"], event["status"], encode(event)))
            for code in {p["code"] for p in event["participants"] if p["code"]}:
                events[code].append(event)
        for code in sorted(set(codes[aid].values())):
            stocks[code]["news"].append(dict(id=aid, title=title, time=date, source=claims[aid][0]["source"],
                url=url, quotes=quotes[aid, code], relations=relations[code], events=events[code], reviewed=False))
    view = dict(label="DBpedia · 事件待复核 · 未复权", stocks=list(stocks.values()), as_of=cutoff)
    normalize(view)
    return view


def build(db, market, collect=False):
    db.row_factory = sqlite3.Row
    dates = dict(db.execute("SELECT article_id,published_at FROM article"))
    links = list(link_articles(db))
    main = [r for r in links if r["status"] == "matched"]
    full = {tuple(row) for row in db.execute("SELECT entity_id,issuer_id FROM alignment WHERE method='full_name'")}
    baseline = [r for r in links if (r["entity_id"], r["issuer_id"]) in full]
    ablation = [r for r in link_articles(db, use_types=False) if r["status"] == "matched"]

    cutoff = now()
    prices = price_index(db, market, cutoff)
    if collect:
        request = backfill_request(windows(pairs(main), dates, prices, cutoff), dates)
        if request:
            run = collect_daily_data(**request, db_path=market, resume=True)
            if run["status"] != "success":
                print("Tushare", run["run_id"], run["status"])
            cutoff = now()
            prices = price_index(db, market, cutoff)
    original = price_index(db, None, cutoff)
    results = windows(pairs(main), dates, prices, cutoff)
    view = materialize(db, links, results, prices, cutoff)
    report = dict(as_of=cutoff, provider="Tushare", candidates=metrics(links),
                  decisions=Counter(r["method"] for r in links),
                  baseline=metrics(baseline, windows(pairs(baseline), dates, original, cutoff)),
                  without_types=metrics(ablation, windows(pairs(ablation), dates, original, cutoff)),
                  before_backfill=metrics(main, windows(pairs(main), dates, original, cutoff)),
                  after_backfill=metrics(main, results),
                  added_bars=sum(len(prices.get(c, []))-len(original.get(c, [])) for c in {c for _, c in results}),
                  linked_triples=db.execute("SELECT count(DISTINCT triple_id) FROM linked_claim").fetchone()[0],
                  events=dict(db.execute("SELECT kind,count(*) FROM event_lead GROUP BY kind")),
                  event_claims=db.execute("SELECT sum(json_array_length(payload,'$.triple_ids')) FROM event_lead").fetchone()[0] or 0)
    return report, view


def publish(graph, market, out, collect=False):
    if out.exists():
        raise FileExistsError(f"Choose a fresh --out directory: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        staging = Path(temp) / "snapshot"
        staging.mkdir()
        with closing(readonly(graph)) as src, closing(sqlite3.connect(staging / "graph.sqlite3")) as db:
            src.backup(db)
            with db:
                report, view = build(db, market, collect)
                report["graph_sha256"] = sha256(graph.read_bytes()).hexdigest()
                db.execute("CREATE TABLE fusion_run(report)")
                db.execute("INSERT INTO fusion_run VALUES (?)", (encode(report),))
        (staging / "workbench.json").write_text(encode(view), encoding="utf-8")
        (staging / "metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        staging.rename(out)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, default=DEFAULT / "offline/graph.sqlite3")
    parser.add_argument("--market", type=Path, default=DEFAULT / "market/daily.sqlite3")
    parser.add_argument("--out", type=Path, default=DEFAULT / "fusion")
    parser.add_argument("--collect", action="store_true", help="Fetch missing daily bars from Tushare")
    args = parser.parse_args()
    print(json.dumps(publish(args.graph, args.market, args.out, args.collect), indent=2))
