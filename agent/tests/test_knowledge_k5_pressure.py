"""New K5 pressure fixtures: real graph/local encoding and fresh temporary indexes, never inherited C99 data."""
import copy
import json
import unittest
from unittest.mock import AsyncMock
from after_sales_agent.rag.documents.graph import build_knowledge_graph
from after_sales_agent.rag.documents.budget import BudgetedModelAdapter, EvidenceAllowance, KnowledgeLimits
import test_knowledge_multihop as fixtures
from after_sales_agent.rag.documents.claims import fact_id


class K5PressureTest(unittest.IsolatedAsyncioTestCase):
    """Actually reach default round/query/token/block limits using isolated synthetic source protocols."""
    async def asyncSetUp(self):
        self.f=fixtures.KnowledgeMultihopTest('test_two_hop_relation_then_material_rule_with_both_bound_quotes')
        await self.f.asyncSetUp();self.addCleanup(self.f.doCleanups)

    async def test_three_rounds_six_queries_require_each_requested_entity_coverage(self):
        await self.f.add('C20',['C20'],['F04'],'C20使用F04材料。C20为纯F04制品。')
        await self.f.add('Z30',['Z30'],['F05'],'Z30使用F05材料。')
        await self.f.add('F05',[],['F05'],'F05洗护适用于所有使用F05的商品：建议低温清洗。')
        plans=0
        def hook(stage,payload,result):
            nonlocal plans
            if stage=='plan':
                plans+=1
                selected={'A17'} if plans==1 else {'C20','Z30'}
                result['followups']=[q for q in result['followups'] if next(f['subject'] for f in result['facts'] if fact_id(f)==q['relation_id']) in selected]
            return result
        self.f.adapter.hook=hook
        result=await self.f.ask('A17、C20和Z30怎么洗')
        flow=result['knowledge_state']
        self.assertEqual(flow['rounds'],3)
        self.assertEqual(sum(q['state']=='searched' for q in flow['subquestions']),6)
        self.assertEqual(flow['stop_reason'],'rounds')
        self.assertEqual(flow['budget']['model_calls'],{'plan':3,'draft':1,'verify':1})
        self.assertEqual(self.f.answer(result)['status'],'verified')

    def test_sixty_deduplicated_blocks_stop_before_sixty_first(self):
        usage={};allowance=EvidenceAllowance(usage,KnowledgeLimits(),self.f.encoding)
        rows=[dict(source_type='document',document_id=str(i),version_id='v',chunk_id=str(i)) for i in range(61)]
        accepted=allowance.admit(rows)
        self.assertEqual(len(accepted),60);self.assertEqual(len(usage['blocks']),60)
        self.assertEqual(usage['exhausted'],'blocks')

    async def test_full_evidence_json_reaches_exact_6000_local_tokens_and_stops(self):
        base=await self.f.retriever.search('A17长度',await self.f.authority.catalog(),{'products':['A17'],'materials':[]},include_context=True)
        entry=base['contexts'][0]
        reference={k:v for k,v in entry['reference'].items() if k in ('document_id','version_id','chunk_id','hash','index_fingerprint','manifest_hash','parent_id','source_type')}
        # Pressure-only source response padding. It is not a published fixture, semantic proof or billable token count.
        proposal={'card':entry['card'],'reference':reference,'context':copy.deepcopy(entry['context'])}
        for n in range(5200,6001):
            proposal['context']['pressure_fixture']=' x'*n
            size=len(self.f.encoding.encode_ordinary(json.dumps({'e1':proposal},ensure_ascii=False,separators=(',',':'))))
            if size==6000:break
        self.assertEqual(size,6000)
        entry['context']=proposal['context']
        self.f.retriever.search=AsyncMock(return_value={**base,'contexts':[entry]})
        self.f.retriever.revalidate=AsyncMock(return_value=True)
        result=await self.f.ask('A17长度是多少')
        flow=result['knowledge_state']
        self.assertEqual(flow['budget']['tokens'],6000)
        self.assertEqual(flow['budget']['evidence_tokens'],6000)
        self.assertEqual(flow['stop_reason'],'tokens')
        self.assertEqual(self.f.retriever.search.await_count,1)


class KnowledgeFixtureRelevanceTest(unittest.TestCase):
    """Test-only FAQ grammar must not treat a different synthetic policy as warranty evidence."""
    def test_unrelated_faq_does_not_cover_warranty(self):
        from after_sales_agent.models.knowledge_mock import extract_fixture_facts
        source={'e1':{'card':{'source_type':'faq'},'context':{'text':'店铺政策：寄回前须保留寄回凭据。','metadata':{}}}}
        self.assertEqual(extract_fixture_facts(source,'A17有什么保修政策'),[])
        self.assertEqual(len(extract_fixture_facts(source,'寄回政策保留什么')),1)
