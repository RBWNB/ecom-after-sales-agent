"""C111 offline routing regression; no paid model or actual business write."""
import copy
import unittest
import test_knowledge_multihop as fixtures
from after_sales_agent.tools.business_routing import resolve_business_plan
from after_sales_agent.tools.planning import TaskPlan
from after_sales_agent.rag.documents.routing import knowledge_precheck_without_extra_policy


class KnowledgeRoutingTest(unittest.IsolatedAsyncioTestCase):
    """Fresh synthetic indexes and Fake Java only; prove narrow omission while retaining policy/authorization boundaries."""
    async def asyncSetUp(self):
        self.fixture=fixtures.KnowledgeMultihopTest();await self.fixture.asyncSetUp();self.addCleanup(self.fixture.doCleanups)
        self.catalog=await self.fixture.authority.catalog()
    def eligible(self,query,**flow):
        return knowledge_precheck_without_extra_policy(query,{'closed':True,'status':'verified','mixed':True,'catalog':self.catalog,**flow},TaskPlan(goal=query,intent='refund'),resolve_business_plan(query))
    async def test_only_explicit_precheck_with_no_extra_policy_skips_duplicate_faq(self):
        self.assertTrue(self.eligible('A17能烘干吗，同时请帮我做一次模拟退款预检。'))
        from test_conversations import FakeJava
        result=await self.fixture.ask('A17能烘干吗，同时请帮我做一次模拟退款预检。',java=FakeJava())
        self.assertTrue(result.get('__interrupt__'));self.assertFalse(result['faq_query_required'])
        self.assertTrue(any(e.get('tool')=='refund_preview' for e in result['events']))
        self.assertFalse(any(e['type']=='search_faq_started' or e.get('status')=='verification_error' for e in result['events']))
        self.assertEqual(result['execution_budget']['knowledge']['calls'],{'plan':3,'draft':1,'verify':1})
    async def test_extra_policies_quotes_negation_ambiguity_and_human_requests_preserve_old_path(self):
        for query in [
            'A17能烘干吗，同时请帮我做一次模拟退款预检，运费谁出？',
            'A17能烘干吗，退款多久到账，同时请帮我做一次模拟退款预检',
            'A17能烘干吗，同时不要做退款预检','A17能烘干吗，是否可以退款？',
            'A17能烘干吗，文档说“请帮我做一次模拟退款预检”',
            'A17能烘干吗，同时请帮我做一次模拟退款预检，并投诉',
            '春款能烘干吗，同时请帮我做一次模拟退款预检',
            '请帮我做一次模拟退款预检','A17能烘干吗，同时帮我查订单状态']:
            with self.subTest(query=query):self.assertFalse(self.eligible(query))
        self.assertFalse(self.eligible('A17能烘干吗，同时请帮我做一次模拟退款预检',status='partial'))
        self.assertFalse(self.eligible('A17能烘干吗，同时请帮我做一次模拟退款预检',closed=False))
    async def test_material_context_word_does_not_create_an_unasked_material_composition_query(self):
        result=await self.fixture.ask('F03材料的洗护要求是什么？');answer=self.fixture.answer(result)
        self.assertEqual(answer['status'],'verified');self.assertEqual(len(result['knowledge_state']['subquestions']),1)
        self.assertIn('禁止滚筒烘干',answer['content']);self.assertIn('建议低温清洗',answer['content'])

    async def test_planner_receives_stable_ids_but_candidates_do_not_authorize_a_relation(self):
        from after_sales_agent.rag.documents.claims import fact_id
        seen=[]
        def hook(stage,payload,result):
            if stage=='plan':
                candidates=payload['relation_candidates'];seen.extend(candidates)
                for candidate in candidates:self.assertEqual(candidate['relation_id'],fact_id(candidate['candidate_fact']))
                if candidates and result['followups']:
                    # Test-only planner selects an offered ID; it does not calculate any cryptographic ID itself.
                    result['followups'][0]['relation_id']=candidates[0]['relation_id']
            return result
        self.fixture.adapter.hook=hook
        result=await self.fixture.ask('A17可以烘干吗？')
        self.assertEqual(self.fixture.answer(result)['status'],'verified');self.assertEqual(result['knowledge_state']['rounds'],2);self.assertTrue(seen)
        def missing_fact(stage,payload,result):
            if stage=='plan':result['facts']=[]
            return result
        self.fixture.adapter.hook=missing_fact
        missing=await self.fixture.ask('A17可以烘干吗？')
        self.assertEqual(self.fixture.answer(missing)['status'],'missing_evidence');self.assertEqual(missing['knowledge_state']['rounds'],1)

    async def test_code_spans_are_contiguous_and_bounded(self):
        from after_sales_agent.rag.documents.claims import source_spans
        source={'e1':{'context':{'text':'A17使用F03材料。材料说明。'}}}
        spans=source_spans(source);self.assertEqual(len(spans),2)
        for item in spans:self.assertEqual(item['text'],source[item['source_id']]['context']['text'][item['start']:item['end']])
        source['e1']['context']['text']='甲'*50000
        spans=source_spans(source);self.assertEqual(len(spans),120);self.assertTrue(all(len(s['text'])<=240 for s in spans))
