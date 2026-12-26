"""Retrospective concept feedback on frozen news-trends exports."""
from collections import Counter
from math import isfinite

from stocksage.domain import day, digest, symbol
from stocksage.tushare.models import SHANGHAI, instant
from .fusion import ROLES, STATES, TYPES
from .trends import VERSION as TRENDS_VERSION


def feedback_samples(reports, validation_start, test_start, horizon=3):
    """Partition by local publication day and purge outcomes crossing a boundary."""
    validation_start, test_start = day(validation_start), day(test_start)
    if validation_start >= test_start or horizon not in (1, 3, 5):
        raise ValueError("Require validation_start < test_start and horizon in 1, 3, 5")
    excluded: Counter[str] = Counter()
    samples = {}
    hashes = set()
    for report in reports:
        # Interpretations are generated after hashing and cannot be input features.
        raw = {k: v for k, v in report.items() if k not in
               {"input_hash", "interpretation_provenance", "result_hash", "result_ref"}}
        raw.update(interpretation=None, interpretation_status="not_requested")
        if report["version"] != TRENDS_VERSION or digest(raw) != report["input_hash"]:
            raise ValueError("Invalid news-trends version or input_hash")
        if report["input_hash"] in hashes:
            continue
        hashes.add(report["input_hash"])
        code = symbol(report["ts_code"])
        windows = {w["news_id"]: w for w in report["windows"]}
        if len(windows) != len(report["windows"]):
            raise ValueError("Duplicate news window")
        for item in report["news"]:
            events = item["accepted_events"]
            if len(events) != 1:
                excluded["multiple_events" if events else "no_accepted_event"] += 1
                continue
            event = events[0]
            if event["status"] != "accepted" or event["identity_needs_review"] or not event["evidence"]:
                excluded["unverified"] += 1
                continue
            roles = {p["role"] for p in event["participants"] if p["ts_code"] == code}
            if len(roles) != 1:
                excluded["ambiguous_or_missing_role"] += 1
                continue
            role = roles.pop()
            if role not in ROLES or event["state"] not in STATES or event["event_type"] not in TYPES:
                raise ValueError("Unknown fusion vocabulary")
            published = instant(event["published_at"])
            if event["article_id"] not in item["article_ids"] or published != instant(item["published_at"]):
                excluded["publication_mismatch"] += 1
                continue
            date = published.astimezone(SHANGHAI).date().isoformat()
            window = windows[item["news_id"]]
            dates = [day(d) for d in window.get("reaction_observed_dates", [])[:horizon]]
            change = window["post_close_change_pct"][str(horizon)]
            if change is None or len(dates) < horizon:
                excluded["incomplete_window"] += 1
                continue
            if (not isfinite(change) or dates != sorted(set(dates)) or dates[0] < date
                    or dates[0] != window["anchor_date"]):
                raise ValueError("Invalid reaction window")
            if any(date < boundary <= dates[-1] for boundary in (validation_start, test_start)):
                excluded["cross_boundary"] += 1
                continue
            split = "train" if date < validation_start else "validation" if date < test_start else "test"
            row = dict(ts_code=code, news_id=item["news_id"], article_id=event["article_id"],
                       event_id=event["event_id"], window_id=window["window_id"],
                       event_type=event["event_type"], state=event["state"], role=role,
                       published_day=date, dates=dates, split=split, change_pct=change)
            key = (code, item["news_id"])
            if key in samples:
                if samples[key] != row:
                    raise ValueError("Conflicting snapshots for the same security and news")
                excluded["duplicate"] += 1
            else:
                samples[key] = row

    # A stock's overlapping response windows cannot count as separate observations.
    # Retain the earliest publication, never select by the magnitude of the response.
    occupied = set()
    rows = []
    for row in sorted(samples.values(), key=lambda x: (x["published_day"], x["ts_code"], x["news_id"])):
        keys = {(row["ts_code"], d) for d in row["dates"]}
        if occupied & keys:
            excluded["overlap"] += 1
            continue
        occupied.update(keys)
        rows.append(row)
    return dict(rows=rows, excluded=dict(excluded), input_hashes=sorted(hashes),
                validation_start=validation_start, test_start=test_start, horizon=horizon)
