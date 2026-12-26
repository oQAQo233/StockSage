from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from stocksage.domain import digest
from stocksage.knowledge_processing.feedback import compare_concepts, feedback_samples, match_concept
from stocksage.knowledge_processing.trends import VERSION
from stocksage.research import main


def report(date, change, role="investor", state="completed"):
    published = date + "T01:00:00Z"
    event = dict(article_id=date, event_id=date, event_type="financing", state=state,
                 status="accepted", evidence=["ref"], identity_needs_review=False,
                 participants=[dict(ts_code="603662.SH", role=role)], published_at=published)
    news = dict(news_id=date, article_ids=[date], published_at=published, accepted_events=[event])
    window = dict(window_id=date, news_id=date, anchor_date=date,
                  reaction_observed_dates=[date], post_close_change_pct={"1": change})
    data = dict(version=VERSION, ts_code="603662.SH", news=[news], windows=[window],
                interpretation=None, interpretation_status="not_requested")
    return {**data, "input_hash": digest(data)}


def sample(reports):
    return feedback_samples(reports, "2024-01-01", "2025-01-01", 1)


class FeedbackSamplesTest(unittest.TestCase):
    def test_dedup_and_integrity(self):
        first = report("2023-01-01", 1)
        self.assertEqual(len(sample([first, first])["rows"]), 1)
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            sample([first, report("2023-01-01", 2)])
        first["windows"][0]["post_close_change_pct"]["1"] = 3
        with self.assertRaisesRegex(ValueError, "input_hash"):
            sample([first])

    def test_purge_and_filter(self):
        data = report("2023-12-31", 2)
        data["windows"][0].update(anchor_date="2024-01-02", reaction_observed_dates=["2024-01-02"])
        data.pop("input_hash")
        data["input_hash"] = digest(data)
        result = sample([data, report("2024-01-03", None), report("2025-01-01", 1)])
        self.assertEqual(result["excluded"], {"cross_boundary": 1, "incomplete_window": 1})
        self.assertEqual([r["split"] for r in result["rows"]], ["test"])

    def test_overlapping_windows_keep_earliest_publication_not_smallest_id(self):
        first = report("2023-07-03", -1)
        later = report("2023-07-03", 10)
        item = later["news"][0]
        item["news_id"] = later["windows"][0]["news_id"] = "000"
        item["published_at"] = item["accepted_events"][0]["published_at"] = "2023-07-03T03:00:00Z"
        later.pop("input_hash")
        later["input_hash"] = digest(later)
        result = sample([later, first])
        self.assertEqual(result["excluded"], {"overlap": 1})
        self.assertEqual(result["rows"][0]["change_pct"], -1)


def experiment(test_sign=1, validation_sign=1, field="role"):
    reports = []
    for year, sign in [(2023, 1), (2024, validation_sign), (2025, test_sign)]:
        for i in range(4):
            values = {"role": "investor", "state": "completed"}
            if i % 2:
                values[field] = "financing_recipient" if field == "role" else "planned"
            reports.append(report(f"{year}-03-0{i+1}", sign * (-2 if i % 2 else 2), **values))
    return compare_concepts(sample(reports), minimum=2)


class ComparisonTest(unittest.TestCase):
    def test_role_refinement_and_unseen_role(self):
        result = experiment()
        self.assertEqual(result["refinements"], {"financing": "role"})
        self.assertEqual(result["metrics"], dict(C_mae_pp=2, D_mae_pp=0, improvement_pp=2))
        d = result["snapshot"]["D"]
        self.assertEqual(match_concept(d, "financing", "partner", "completed"), "financing")
        self.assertEqual(match_concept(d, "contract", "investor", "planned"), "contract")

    def test_holdout_cannot_change_snapshot_or_hide_degradation(self):
        before, after = experiment(), experiment(test_sign=-1)
        self.assertEqual(before["snapshot_hash"], after["snapshot_hash"])
        self.assertEqual(after["metrics"]["improvement_pp"], -2)

    def test_state_and_validation_rejection(self):
        self.assertEqual(experiment(field="state")["refinements"], {"financing": "state"})
        result = experiment(validation_sign=-1)
        self.assertEqual(result["status"], "no_improvement")
        self.assertEqual(result["snapshot"]["C"], result["snapshot"]["D"])

    def test_insufficient_data_does_not_create_a_score(self):
        result = compare_concepts(sample([report("2024-03-01", 3)]))
        self.assertEqual(result["status"], "insufficient_data")
        self.assertIsNone(result["metrics"])


class FeedbackCliTest(unittest.TestCase):
    def test_frozen_files_without_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "result.json"
            for year in (2023, 2024, 2025):
                for i in range(4):
                    data = report(f"{year}-03-0{i+1}", 1 if i < 2 else -1,
                                  "investor" if i < 2 else "financing_recipient")
                    (root / f"{year}-{i}.input.json").write_text(json.dumps(data), encoding="utf-8")
            args = ["--database", str(root / "unused.sqlite3"), "concept-feedback", str(root / "*.input.json"),
                    "--validation-start", "2024-01-01", "--test-start", "2025-01-01",
                    "--horizon", "1", "--minimum", "2", "--out", str(out)]
            with redirect_stdout(io.StringIO()):
                result = main(args)
            self.assertFalse((root / "unused.sqlite3").exists())
            self.assertEqual(json.loads(out.read_text("utf-8")), result)
            self.assertEqual(result["status"], "evaluated")
            self.assertIn("financing 按 role", out.with_suffix(".md").read_text("utf-8"))
