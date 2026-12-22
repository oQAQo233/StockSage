"""Retrospective event windows and one additional shared neighbour."""
from datetime import datetime, timezone

from ..knowledge_processing.trends import align_window


def window(stock, published, cutoff):
    prices = [dict(trade_date=d, close=c, volume_shares=v, price_basis="unadjusted",
                   _provenance=dict(observed_at=cutoff)) for d, c, v in stock["bars"]]
    return align_window(published, prices, cutoff)


def analyze(data, aid):
    stocks={s["code"]:s for s in data["stocks"]}
    matches={s["code"]:n for s in stocks.values() for n in s["news"] if aid in n["ids"]}
    if not matches:
        raise KeyError(aid)
    article=next(iter(matches.values()))
    events={e.get("id") or e["summary"]:e for n in matches.values() for e in n["events"]}
    actors: dict[str, list[dict]] = {}
    for e in events.values():
        for p in e["participants"]:
            if p.get("code") in stocks:
                actors.setdefault(p["code"],[]).append(p)
    primary=set(matches)|set(actors)
    paths: dict[str, list[dict]] = {}
    # Other shared reports provide research leads only, never inferred business ties.
    bridges: dict[str, tuple[str, dict]] = {}
    for code in sorted(primary):
        for n in stocks[code]["news"]:
            for other in n["ids"]:
                if other!=aid:
                    bridges.setdefault(other,(code,n))
    for code,s in stocks.items():
        if code in primary:
            continue
        for n in s["news"]:
            for other in n["ids"]:
                if other in bridges:
                    via,_=bridges[other]
                    paths.setdefault(code,[]).append(dict(via=via,aid=other,title=n["title"],time=n["time"]))
    results=[]
    cutoff=data.get("as_of") or datetime.now(timezone.utc).isoformat()
    for code in sorted(primary|set(paths),key=lambda c:(c not in actors,c not in primary,c)):
        stock=stocks[code]
        w=window(stock, article["time"], cutoff)
        results.append(dict(code=code,name=stock["name"],roles=actors.get(code,[]),
            quotes=matches.get(code,{}).get("quotes",[]),paths=paths.get(code,[]),
            anchor=w["anchor_date"],baseline=w.get("baseline_date"),pre=w["pre_5_bar_change_pct"],
            post=w["post_close_change_pct"],volume=w["anchor_volume_ratio_to_prior_5"],
            dates=w.get("reaction_observed_dates",[]),gaps=w["gaps"]))
    return dict(title=article["title"],time=article["time"],source=article["source"],
                events=list(events.values()),results=results)
