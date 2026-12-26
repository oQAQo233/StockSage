"""Retrospective concept feedback on frozen news-trends exports."""
from collections import Counter
from math import isfinite
from statistics import mean, median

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


def match_concept(snapshot, event_type, role, state):
    """Apply a frozen C/D vocabulary using only semantic inputs."""
    concept = snapshot["concepts"].get(event_type)
    if not concept:
        return event_type
    field = concept.get("split_by")
    value = {"role": role, "state": state}.get(field)
    if value in concept.get("children", {}):
        return f"{event_type}/{field}={value}"
    return event_type


def _fit(train, validation, minimum):
    """C uses event types. D can refine a parent by one existing semantic field."""
    baseline = {}
    refined = {}
    candidates = []
    for kind in sorted({r["event_type"] for r in train}):
        group = [r for r in train if r["event_type"] == kind]
        check = [r for r in validation if r["event_type"] == kind]
        center = median(r["change_pct"] for r in group)
        parent = dict(n=len(group), median_pct=center)
        baseline[kind] = refined[kind] = parent
        if not check:
            continue
        baseline_error = mean(abs(r["change_pct"] - center) for r in check)
        best = baseline_error
        for field in ("role", "state"):
            buckets: dict[str, list[float]] = {}
            for row in group:
                if row[field] not in ("unknown", "other"):
                    buckets.setdefault(row[field], []).append(row["change_pct"])
            counts = Counter(r[field] for r in check)
            children = {v: dict(n=len(values), validation_n=counts[v], median_pct=median(values))
                        for v, values in buckets.items() if len(values) >= minimum and counts[v] >= minimum}
            trial = dict(event_type=kind, split_by=field, supported_values=sorted(children),
                         validation_n=len(check), status="insufficient_support")
            candidates.append(trial)
            if len(children) < 2:
                continue
            # Both alternatives are scored on all the same validation rows.
            errors = [abs(r["change_pct"] - children.get(r[field], parent)["median_pct"]) for r in check]
            score = mean(errors)
            trial.update(status="evaluated", mae_pp=score, baseline_mae_pp=baseline_error)
            if score < best:
                best = score
                refined[kind] = dict(**parent, split_by=field, children=children)
    fallback = median(r["change_pct"] for r in train) if train else None
    return (dict(concepts=baseline, fallback_pct=fallback),
            dict(concepts=refined, fallback_pct=fallback), candidates)


def compare_concepts(samples, minimum=5):
    """Select refinements before looking at any held-out outcome."""
    if minimum < 2:
        raise ValueError("Minimum support must be at least 2")
    train, validation, test = ([r for r in samples["rows"] if r["split"] == part]
                               for part in ("train", "validation", "test"))
    c, d, candidates = _fit(train, validation, minimum)
    splits = {k: v["split_by"] for k, v in d["concepts"].items() if "split_by" in v}
    frozen = dict(C=c, D=d, minimum=minimum, horizon=samples["horizon"],
                  validation_start=samples["validation_start"], test_start=samples["test_start"],
                  fit_hash=digest(train + validation))
    paired = []
    if train:
        for row in test:
            kind = row["event_type"]
            label = match_concept(d, kind, row["role"], row["state"])
            parent = c["concepts"].get(kind, {"median_pct": c["fallback_pct"]})
            child = d["concepts"].get(kind, {})
            estimate = parent if label == kind else child["children"][row[child["split_by"]]]
            paired.append(dict(news_id=row["news_id"], ts_code=row["ts_code"], C=kind, D=label,
                               C_error_pp=abs(row["change_pct"] - parent["median_pct"]),
                               D_error_pp=abs(row["change_pct"] - estimate["median_pct"])))
    changed = sum(p["C"] != p["D"] for p in paired)
    counts = dict(train=len(train), validation=len(validation), test=len(test),
                  refinements=len(splits), changed_test=changed, excluded=samples["excluded"])
    if min(len(train), len(validation), len(test)) < minimum:
        status = "insufficient_data"
    elif not splits:
        status = "no_improvement" if any(t["status"] == "evaluated" for t in candidates) else "insufficient_support"
    elif changed < minimum:
        status = "insufficient_changed_test"
    else:
        status = "evaluated"
    metrics = None
    if status in ("evaluated", "no_improvement"):
        cm = mean(p["C_error_pp"] for p in paired)
        dm = mean(p["D_error_pp"] for p in paired)
        metrics = dict(C_mae_pp=cm, D_mae_pp=dm, improvement_pp=cm - dm)
    return dict(version="concept-feedback-v1", status=status, counts=counts,
                snapshot=frozen, snapshot_hash=digest(frozen), refinements=splits,
                validation_candidates=candidates, metrics=metrics, paired_test=paired,
                samples=samples, limitations=[
                    "Retrospective observed close changes, not benchmark-adjusted returns.",
                    "Review and price vintages may postdate publication. No point-in-time performance claim.",
                    "Market separation does not measure semantic accuracy, significance or causality.",
                    "Candidate refinements require semantic review before upstream use."])
