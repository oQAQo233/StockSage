"""Publication alignment and agent evidence contracts; no network calls."""
from copy import deepcopy
from dataclasses import replace
import json
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
import io

from stocksage.knowledge_processing.trends import (
    align_window, news_trends, interpret_trends, validate_interpretation, render_trends)
from stocksage.llm import ModelClient
from validation import test_entity_linking as fixtures


def bars():
    dates = ['2026-10-28', '2026-10-29', '2026-10-30', '2026-11-02', '2026-11-03',
             '2026-11-04', '2026-11-05', '2026-11-06', '2026-11-09', '2026-11-10', '2026-11-11']
    return [dict(trade_date=d, close=100+i, volume_shares=100 if i < 6 else 200,
                 price_basis='unadjusted', _provenance=dict(observed_at=d+'T07:00:00+00:00', observation_id=str(i)))
            for i, d in enumerate(dates)]


class WindowTests(unittest.TestCase):
    def test_before_open_arithmetic_and_provenance(self):
        w = align_window('2026-11-05T01:00:00Z', bars(), '2026-11-20T08:00:00Z')
        self.assertEqual(w['anchor_date'], '2026-11-05')
        self.assertEqual(w['pre_5_bar_change_pct'], 5)
        self.assertAlmostEqual(w['post_close_change_pct']['1'], (106/105-1)*100, places=5)
        self.assertAlmostEqual(w['post_close_change_pct']['5'], (110/105-1)*100, places=5)
        self.assertEqual(w['anchor_volume_ratio_to_prior_5'], 2)
        self.assertEqual(len(w['observations']), 11)

    def test_close_boundary_weekend_and_intraday(self):
        for publication, date in [('2026-11-05T07:00:00Z', '2026-11-06'),
                                  ('2026-11-07T01:00:00Z', '2026-11-09')]:
            self.assertEqual(align_window(publication, bars(), '2026-11-20T08:00:00Z')['anchor_date'], date)
        w = align_window('2026-11-05T02:00:00Z', bars(), '2026-11-20T08:00:00Z')
        self.assertIn('intraday_publication_pre_news_activity_included', w['gaps'])

    def test_cutoff_excludes_unclosed_and_unobserved_prices(self):
        prices = bars()
        prices[-1]['_provenance']['observed_at'] = '2026-12-01T08:00:00Z'
        w = align_window('2026-11-05T01:00:00Z', prices, '2026-11-11T06:00:00Z')
        self.assertIsNone(w['post_close_change_pct']['5'])
        self.assertNotIn('2026-11-11', [p['trade_date'] for p in w['observations']])
        w = align_window('2026-11-05T01:00:00Z', prices, '2026-11-20T08:00:00Z')
        self.assertIsNone(w['post_close_change_pct']['5'])

    def test_history_start_is_not_first_response(self):
        w = align_window('2026-09-01T01:00:00Z', bars(), '2026-11-20T08:00:00Z')
        self.assertIsNone(w['anchor_date'])
        self.assertIn('no_prior_bar_cannot_establish_publication_window', w['gaps'])

    def test_missing_history_zero_volume_and_price_end(self):
        prices = bars()
        for p in prices:
            p['volume_shares'] = 0
        w = align_window('2026-11-05T01:00:00Z', prices, '2026-11-20T08:00:00Z', '2026-11-05')
        self.assertIsNone(w['anchor_volume_ratio_to_prior_5'])
        self.assertIn('zero_prior_average_volume', w['gaps'])
        self.assertIsNone(w['post_close_change_pct']['3'])


class TrendIntegrationTests(unittest.TestCase):
    setUp = fixtures.EntityLinkingTests.setUp
    seed = fixtures.EntityLinkingTests.seed
    article = fixtures.EntityLinkingTests.article
    start = fixtures.EntityLinkingTests.start
    finish = fixtures.EntityLinkingTests.finish

    def setup_news(self):
        self.seed()
        # 23:00 UTC belongs to the following publication day in Shanghai.
        self.article(date='2026-11-04T23:00:00Z')
        self.article(aid='bbbbbbbb', body='测试甲发布第二篇新闻。', date='2026-11-05T04:00:00Z')
        self.article(aid='cccccccc', duplicate='aaaaaaaa', date='2026-11-05T01:00:00Z')
        self.finish()

    def analysis(self):
        with patch.object(self.repo.market, 'records', return_value=bars()):
            return news_trends(self.repo, '000001.SZ', start_date='2026-11-05', end_date='2026-11-05', price_end='2026-11-11')

    def test_beijing_dates_dedup_overlap_and_identity_only(self):
        self.setup_news()
        result = self.analysis()
        self.assertEqual(result['counts']['news'], 2)
        self.assertEqual(result['counts']['excluded_duplicate_articles'], 1)
        self.assertEqual(result['counts']['accepted_stock_events'], 0)
        self.assertTrue(all(n['claim_basis'] == 'identity_match_only_no_event_validation' for n in result['news']))
        self.assertTrue(all(len(w['overlapping_news_ids']) == 1 for w in result['windows']))
        self.assertEqual(len(result['publication_cohorts']), 1)
        self.assertIn('新闻与股票走势融合分析', render_trends(result))

    def test_historical_cutoff_has_no_later_linking_data(self):
        self.setup_news()
        result = news_trends(self.repo, '000001.SZ', start_date='2026-11-05', end_date='2026-11-05',
                             as_of='2026-11-06T08:00:00Z')
        self.assertEqual(result['counts']['news'], 0)
        self.assertIn('no_linking_run_at_cutoff', result['gaps'])

    def test_scoped_tool_and_cli_exports(self):
        from stocksage.agent_app.tools import build_tools
        from stocksage.domain import DataScope, encode
        from stocksage.research import main
        self.setup_news()
        session = dict(id='trend-fixture', scope=encode(DataScope(('000001.SZ',), '2026-11-05', '2026-11-05', self.current)))
        with patch.object(self.repo.market, 'records', return_value=bars()):
            tool = build_tools(self.repo, None).execute('get_news_trend_analysis', {}, session)
        self.assertTrue(tool['ok'])
        self.assertEqual(tool['result']['ts_code'], '000001.SZ')
        self.assertIsNone(tool['result']['windows'][0]['post_close_change_pct']['3'])
        out = self.root/'trend.json'
        with patch('stocksage.research.AppConfig.from_env', return_value=self.config), redirect_stdout(io.StringIO()):
            result = main(['news-trends', '000001.SZ', '--start', '2026-11-05', '--end', '2026-11-05', '--out', str(out)])
        self.assertEqual(json.loads(out.read_text(encoding='utf-8'))['counts'], result['counts'])
        self.assertTrue(out.with_suffix('.md').is_file())

    def response(self, analysis):
        return dict(assessments=[dict(news_id=w['news_id'], window_id=w['window_id'],
            news_implication='unclear', relationship='insufficient_evidence', explanation='仅能确认公司被提及及日线变化。',
            evidence_indices=[0], metric_keys=['post_1'], alternative_explanations=['整体市场变化。'],
            limitations=['缺少基准及事件审核，不能归因。']) for w in analysis['windows']])

    def test_model_cannot_invent_citations_or_omit_news(self):
        self.setup_news()
        analysis = self.analysis()
        good = self.response(analysis)
        validate_interpretation(good, analysis)
        for change in [lambda v: v['assessments'][0].update(window_id='invented'),
                       lambda v: v['assessments'][0].update(evidence_indices=[999]),
                       lambda v: v['assessments'][0].update(metric_keys=['alpha']),
                       lambda v: v['assessments'][0].update(metric_keys=[], relationship='consistent'),
                       lambda v: v['assessments'].pop()]:
            bad = deepcopy(good)
            change(bad)
            with self.assertRaises(ValueError):
                validate_interpretation(bad, analysis)

    def test_model_missing_metric_and_frozen_audit(self):
        self.setup_news()
        analysis = self.analysis()
        response = self.response(analysis)
        analysis['windows'][0]['post_close_change_pct']['1'] = None
        with self.assertRaises(ValueError):
            validate_interpretation(response, analysis)
        analysis = self.analysis()
        self.repo.config = replace(self.config, model=replace(self.config.model, tool_calling=True))
        def transport(payload):
            return dict(choices=[dict(message=dict(tool_calls=[dict(id='fixture', type='function',
                function=dict(name='submit_news_price_analysis', arguments=json.dumps(response, ensure_ascii=False)))]))])
        model = ModelClient(self.repo, transport=transport)
        result = interpret_trends(self.repo, model, analysis)
        frozen = json.loads(self.repo.read_blob(result['result_ref'], result['result_hash']))
        self.assertEqual(frozen['interpretation'], response)
        self.assertEqual(json.loads(self.repo.read_blob(result['interpretation_provenance']['input_ref'],
                        result['interpretation_provenance']['input_hash'])), analysis)


if __name__ == '__main__':
    unittest.main()
