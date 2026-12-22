"""Fusion semantic boundaries with deterministic provider fixtures; no real API calls."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import unittest

from validation import test_entity_linking as fixtures
from stocksage.domain import DataScope, encode
from stocksage.foundation import Repository
from stocksage.foundation.snapshots import create_snapshot, verify_snapshot
from stocksage.knowledge_processing.fusion import FusionAgent, fusion_view, validate_candidates
from stocksage.llm import ModelClient
from stocksage.agent_app.reports import build_report, validate_report


class FusionTests(unittest.TestCase):
    setUp = fixtures.EntityLinkingTests.setUp
    seed = fixtures.EntityLinkingTests.seed
    article = fixtures.EntityLinkingTests.article
    start = fixtures.EntityLinkingTests.start
    finish = fixtures.EntityLinkingTests.finish

    def setup_fusion(self, verdict='supported', native=True, review_failure=False):
        self.config=replace(self.config,max_usage_tokens=300000,
            model=replace(self.config.model,tool_calling=native,json_output=not native,max_tokens=4096))
        self.repo=Repository(self.config,clock=lambda:self.current)
        from stocksage.knowledge_processing.entity_linking import LinkingAgent
        self.agent=LinkingAgent(self.repo)
        self.seed()
        self.body='近日，机器人公司完成5亿元融资，参与方包括测试甲。'
        self.article(body=self.body)
        self.linking=self.finish()
        self.raw=dict(events=[dict(event_type='financing',state='completed',summary='机器人公司完成5亿元融资，测试甲参与。',
            event_time_text='近日',evidence=[dict(paragraph=1,quote=self.body)],
            participants=[dict(name='机器人公司',ts_code=None,role='financing_recipient',evidence_index=0),
                          dict(name='测试甲',ts_code='000001.SZ',role='investor',evidence_index=0)],
            amounts=[dict(text='5亿元',scope='event_total',participant_name=None,evidence_index=0)])],coverage_notes=[])
        self.calls=[]
        def transport(payload):
            self.calls.append(payload)
            context=json.loads(next(m['content'] for m in reversed(payload['messages']) if m['role']=='user'))
            reviewing='candidates' in context
            if reviewing and review_failure:
                raise ValueError('simulated review failure')
            value=dict(decisions=[dict(candidate_id=c['candidate_id'],verdict=verdict,reasons=['融资总额属于整轮，测试甲是参与方。']) for c in context['candidates']]) if reviewing else deepcopy(self.raw)
            name='submit_review' if reviewing else 'submit_events'
            message=dict(tool_calls=[dict(id='fixture',type='function',function=dict(name=name,arguments=json.dumps(value,ensure_ascii=False)))]) if native else dict(content=json.dumps(value,ensure_ascii=False))
            return dict(choices=[dict(message=message)])
        self.model=ModelClient(self.repo,transport=transport)
        self.fusion=FusionAgent(self.repo,self.model)
        self.run=self.fusion.start(self.linking['id'],['aaaaaaaa'])
        return self.run

    def context(self):
        inputs=json.loads(self.repo.read_blob(self.run['input_ref'],self.run['input_hash']))
        graph=inputs['snapshot']['graph']
        from stocksage.knowledge_processing.entity_linking import LinkingAgent
        doc=LinkingAgent(self.repo)._document(graph,graph['articles'][0],{})
        catalog=self.fusion._candidates(inputs,'aaaaaaaa',self.body)
        return inputs,doc,catalog

    def test_update_inherits_only_unchanged_article_events(self):
        from stocksage.update_news import activate

        self.setup_fusion()
        self.fusion.run(self.run["id"])
        self.article(aid="bbbbbbbb")
        activate(self.repo, self.finish(incremental=True))
        self.assertEqual(len(fusion_view(self.repo)["accepted"]), 1)
        (self.docs/"aaaaaaaa.md").write_text("测试甲发布更正公告。", encoding="utf8")
        activate(self.repo, self.finish(incremental=True))
        self.assertFalse(fusion_view(self.repo)["accepted"])
        activate(self.repo, self.linking, explicit=True)
        self.assertEqual(len(fusion_view(self.repo)["accepted"]), 1)

    def test_sentence_prefix_investor_role_and_total_amount(self):
        self.setup_fusion()
        result=self.fusion.run(self.run['id'])
        self.assertEqual(result['status'],'complete')
        self.assertEqual(len(self.calls),2)
        view=fusion_view(self.repo,'000001.SZ')
        event=view['accepted'][0]
        self.assertEqual(event['participants'][1]['role'],'investor')
        self.assertEqual(event['amounts'][0]['scope'],'event_total')
        self.assertIsNone(event['amounts'][0]['participant_name'])
        self.assertEqual(event['evidence'][0]['quote'],self.body)
        self.assertIn('not_independently_verified',event['verification'])
        self.assertEqual(self.fusion.run(self.run['id'])['usage_total'],result['usage_total'])
        self.assertEqual(len(self.calls),2)

    def test_unconfigured_native_tools_json_fallback(self):
        self.setup_fusion(native=False)
        self.assertEqual(self.fusion.run(self.run['id'])['counts'],{'accepted':1})

    def test_fabricated_quote_and_unknown_code_are_rejected(self):
        self.setup_fusion()
        _,doc,catalog=self.context()
        for mutate in (
            lambda e:e['evidence'][0].update(quote='新闻里没有的内容'),
            lambda e:e['participants'][1].update(ts_code='600000.SH'),
            lambda e:e['participants'][1].update(name='别的公司'),
            lambda e:e.update(event_time_text='2026-01-01'),
            lambda e:e['amounts'][0].update(text='50亿元'),
            lambda e:e['amounts'][0].update(participant_name='测试甲'),
            lambda e:e['participants'][1].update(evidence_index=True),
        ):
            candidate=deepcopy(self.raw)
            mutate(candidate['events'][0])
            with self.assertRaises(ValueError):
                validate_candidates(self.repo,doc,candidate,catalog,self.current)

    def test_model_semantic_rejection_does_not_enter_stock_report(self):
        self.setup_fusion(verdict='rejected')
        self.fusion.run(self.run['id'])
        view=fusion_view(self.repo,'000001.SZ')
        self.assertEqual(view['counts']['accepted'],0)
        self.assertEqual(view['counts']['rejected'],1)
        snapshot=create_snapshot(self.repo,DataScope(('000001.SZ',),'2026-11-04','2026-11-11',self.current))
        self.assertEqual(snapshot['fused_events'],[])

    def test_failed_reviewer_never_publishes_first_pass(self):
        self.setup_fusion(review_failure=True)
        result=self.fusion.run(self.run['id'])
        self.assertEqual(result['status'],'partial')
        self.assertEqual(result['pending'],['aaaaaaaa'])
        self.assertGreater(result['usage_total'],0)
        self.assertEqual(fusion_view(self.repo)['counts']['accepted'],0)

    def test_review_alias_never_inherits_other_names_approval(self):
        self.setup_fusion()
        _,doc,catalog=self.context()
        catalog[0]['approved_names']=[]
        values=validate_candidates(self.repo,doc,self.raw,catalog,self.current)
        self.assertTrue(values[0]['identity_needs_review'])
        self.fusion._candidates=lambda *args:catalog
        self.fusion.run(self.run['id'])
        self.assertEqual(fusion_view(self.repo)['counts']['needs_review'],1)
        self.assertEqual(fusion_view(self.repo)['counts']['accepted'],0)

    def test_future_cutoff_scope_and_snapshot_integrity(self):
        self.setup_fusion()
        self.fusion.run(self.run['id'])
        self.assertEqual(fusion_view(self.repo,as_of='2026-11-23T23:00:00Z')['accepted'],[])
        self.assertEqual(fusion_view(self.repo,'600000.SH')['accepted'],[])
        self.assertEqual(fusion_view(self.repo,'000001.SZ',end_date='2026-11-04')['accepted'],[])
        scope=DataScope(('000001.SZ',),'2026-11-04','2026-11-11',self.current)
        report=build_report(self.repo,dict(id='fusion-report',scope=encode(scope),gaps=[]))
        self.assertEqual(report['coverage']['model_reviewed_event_claims'],1)
        self.assertEqual(report['coverage']['supported_event_claims'],0)
        self.assertNotIn('no_supported_event_claims_at_cutoff',report['uncertainties'])
        verify_snapshot(self.repo,report['snapshot_id'])
        tampered=deepcopy(report)
        tampered['fused_events'][0]['amounts'][0]['scope']='participant'
        with self.assertRaises(ValueError):
            validate_report(self.repo,tampered)
        path=Path(report['fused_events'][0]['result_ref'])
        path.write_text('{}',encoding='utf-8')
        with self.assertRaises(ValueError):
            fusion_view(self.repo,'000001.SZ')

    def test_batch_budget_preserves_pending_work(self):
        self.setup_fusion()
        self.repo.config=replace(self.config,max_usage_tokens=1)
        result=self.fusion.run(self.run['id'])
        self.assertEqual(result['status'],'partial')
        self.assertEqual(result['pending'],['aaaaaaaa'])
        self.assertEqual(self.calls,[])

    def test_model_approval_cannot_cover_uncited_summary_numbers(self):
        self.setup_fusion()
        self.raw['events'][0]['summary']+='双方自2019年开展合作。'
        self.fusion.run(self.run['id'])
        view=fusion_view(self.repo)
        self.assertEqual(view['counts']['accepted'],0)
        self.assertIn('summary_number_not_in_citations:2019',view['needs_review'][0]['validation_issues'])

    def test_incomplete_review_and_wrong_tool_are_not_published(self):
        self.setup_fusion()
        transport=self.model.transport
        def broken(payload):
            result=transport(payload)
            call=result['choices'][0]['message']['tool_calls'][0]
            if call['function']['name']=='submit_review':
                call['function']['arguments']=json.dumps({'decisions':[]})
            return result
        self.model.transport=broken
        result=self.fusion.run(self.run['id'])
        self.assertEqual(result['status'],'partial')
        self.assertFalse(fusion_view(self.repo)['accepted'])

    def test_scoped_tool_and_cli_export(self):
        from contextlib import redirect_stdout
        from unittest.mock import patch
        import io
        from stocksage.research import main
        from stocksage.foundation.jobs import JobService
        from stocksage.agent_app.tools import build_tools
        self.setup_fusion()
        self.fusion.run(self.run['id'])
        path=self.root/'fusion.json'
        with patch('stocksage.research.AppConfig.from_env',return_value=self.config),redirect_stdout(io.StringIO()):
            result=main(['fusion-results','000001.SZ','--run-id',self.run['id'],'--out',str(path)])
        self.assertEqual(result,json.loads(path.read_text(encoding='utf-8')))
        registry=build_tools(self.repo,JobService(self.repo))
        session=dict(id='scope',scope=encode(DataScope(('000001.SZ',),'2026-11-04','2026-11-11',self.current)))
        self.assertEqual(registry.execute('get_fused_knowledge',{},session)['result']['counts']['accepted'],1)
        session['scope']['symbols']=['600000.SH']
        self.assertEqual(registry.execute('get_fused_knowledge',{},session)['result']['counts']['accepted'],0)


if __name__=='__main__':
    unittest.main()
