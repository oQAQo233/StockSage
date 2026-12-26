import unittest

from stocksage.domain import digest
from stocksage.knowledge_processing.feedback import feedback_samples
from stocksage.knowledge_processing.trends import VERSION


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
