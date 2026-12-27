"""Check text-only linking against existing positive annotations outside the graph."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re

from stocksage.data import load_dataset
from stocksage.domain import now
from .freeze import DEFAULT, readonly
from .fuse import windows
from .linking import decide


def catalog(db, universe):
    entries = []
    for code, short, full in db.execute("""
            SELECT json_extract(s.props,'$.code'),s.label,i.label FROM stock s
            JOIN stock_edge e ON e.dst=s.id AND e.rel='issues'
            JOIN stock i ON i.id=e.src WHERE s.kind='Security' ORDER BY s.id"""):
        if code not in universe:
            continue
        short = "".join(short.split())
        kinds = {t for t, in db.execute("SELECT type FROM entity WHERE name=?", (short,))}
        entries.append((code, short, full, next(iter(kinds)) if len(kinds) == 1 else None))
    if {code for code, *_ in entries} != universe:
        raise ValueError("Missing securities in the graph")
    return entries


def predict(entries, title, body):
    lines = [s for s in re.split(r"[。\n]", body or title) if s.strip()]
    for code, short, full, kind in entries:
        legal = bool(full and any(full in line for line in lines))
        name = full if legal else short
        unique = sum(name in (s, f) for _, s, f, _ in entries) == 1
        method, i = decide(name, kind, None, code, "full_name" if legal else "review", unique, [], lines)
        if i:
            yield code, dict(name=name, method=method, quote=lines[i-1])


def evaluate(db, folder):
    stocks, prices, news, meta = load_dataset(folder)
    if meta["synthetic"] is not False or any(n["link_method"] != "manual_verified" for n in news):
        raise ValueError("Expected verified real source data")
    entries = catalog(db, {s["symbol"] for s in stocks})
    predictions = {(n["id"], code): decision for n in news
                   for code, decision in predict(entries, n["title"], n["body"])}
    positives = {(n["id"], code) for n in news for code in n["symbols"]}
    dates = {n["id"]: n["published_at"] for n in news}
    bars = {s["symbol"]: [] for s in stocks}
    for p in prices:
        bars[p["symbol"]].append(dict(trade_date=p["date"], close=p["close"], volume_shares=p["volume"],
            price_basis=p["price_basis"], _provenance=dict(observed_at=p["fetched_at"], source=p["source"],
                                                            raw_ref=p["raw_ref"])))
    results = windows(predictions, dates, bars, now())
    hits = positives.intersection(predictions)
    return dict(dataset=str(folder), articles=len(news), securities=len(entries), positives=len(positives),
                full_name_hits=sum(predictions[p]["method"] == "full_name" for p in hits),
                hits=len(hits), missed=sorted(positives - hits), unlabelled=sorted(predictions.keys() - positives),
                windows_6_5_on_hits=sum(len(results[p]["observations"]) == 11 for p in hits),
                evidence=[dict(article_id=a, code=c, **predictions[a, c], window=window)
                          for (a, c), window in results.items()])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, default=DEFAULT / "offline/graph.sqlite3")
    parser.add_argument("--out", type=Path, default=DEFAULT / "positive_check.json")
    parser.add_argument("datasets", nargs="*", type=Path,
                        default=[Path("data/real_sample"), Path("data/fresh_energy_20261108")])
    args = parser.parse_args()
    with closing(readonly(args.graph)) as db:
        records = [evaluate(db, folder) for folder in args.datasets]
    with args.out.open("x", encoding="utf-8") as output:
        json.dump(records, output, ensure_ascii=False, indent=2)
    for record in records:
        print({k: v for k, v in record.items() if k != "evidence"})
