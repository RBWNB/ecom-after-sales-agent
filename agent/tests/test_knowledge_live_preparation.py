"""K5 offline wire/fee preparation tests. Fake usage and HTTP are never real provider calls or logs."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import httpx
from after_sales_agent.evaluation.knowledge_live import (SimulationJournal,SimulationScope,simulation_scope,PreparedTransport,
    PreparedEmbeddings,OfflineKnowledgeWireAdapter,KnowledgeLiveError,QWEN_URL,EMBEDDING_URL,POLICY,digest,reservation,checked_key_path)
from after_sales_agent.evaluation.knowledge_live_fake import KnowledgeFakeWire,synthetic_token_count


class KnowledgeLivePreparationTest(unittest.IsolatedAsyncioTestCase):
    """Use only in-memory Fake transport and new temporary simulation journals; no Key/env/network fallback."""
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'new.simulation.json';self.journal=SimulationJournal(self.path);self.wire=KnowledgeFakeWire()
        self.scope=SimulationScope('Q02','C','turn','plan')
    def transport(self,**options):return PreparedTransport(self.journal,httpx.MockTransport(self.wire),supplier_token_count=synthetic_token_count,enabled=True,**options)
    def embedding(self):return {'model':'text-embedding-v4','input':{'texts':['A17长度72cm。']},'parameters':{'text_type':'query','dimension':1024}}
    async def request(self,body=None,*,url=EMBEDDING_URL):
        with simulation_scope(self.scope):
            async with httpx.AsyncClient(transport=self.transport(),follow_redirects=False) as client:
                return await client.post(url,json=body or self.embedding())
    async def test_default_off_and_real_transport_rejected(self):
        with self.assertRaisesRegex(KnowledgeLiveError,'DISABLED'):PreparedTransport(self.journal,httpx.MockTransport(self.wire),supplier_token_count=synthetic_token_count)
        with self.assertRaisesRegex(KnowledgeLiveError,'OFFLINE_TRANSPORT'):PreparedTransport(self.journal,object(),supplier_token_count=synthetic_token_count,enabled=True)
        self.assertFalse(self.path.exists())
    async def test_independent_policy_reserves_and_known_usage_settles(self):
        self.assertEqual(reservation('embedding'),4096);self.assertEqual(reservation('qwen'),1147341)
        await self.request();entry=self.journal.state['entries'][0];self.assertEqual(entry['status'],'settled');self.assertLess(entry['settled_micros'],4096)
        self.assertNotEqual(digest(POLICY),__import__('after_sales_agent.evaluation.live_cost',fromlist=['policy_digest']).policy_digest())
    async def test_embedding_boundary_guards_before_dispatch(self):
        for mutation in (lambda b:b['input'].update(texts=['x']*11),lambda b:b['input'].update(texts=['x'*8193]),
                         lambda b:b['parameters'].update(dimension=2),lambda b:b['parameters'].update(text_type='document')):
            with self.subTest(mutation=mutation):
                self.journal=SimulationJournal(Path(self.temp.name)/(str(id(mutation))+'.simulation.json'))
                b=self.embedding();mutation(b)
                with self.assertRaises(KnowledgeLiveError):await self.request(b)
                self.assertEqual(self.journal.state['entries'],[])
        self.assertEqual(self.wire.requests,[])
    async def test_8192_supplier_test_tokens_admitted(self):
        b=self.embedding();b['input']['texts']=['x'*8192];await self.request(b)
        self.assertEqual(self.journal.state['entries'][0]['usage']['input'],8192)
    async def test_bad_usage_vectors_model_keep_reservation_and_stop(self):
        mutations=[lambda d:d.pop('usage'),lambda d:d['usage'].update(total_tokens=None),lambda d:d['usage'].update(total_tokens=True),
                   lambda d:d['usage'].update(total_tokens=8193),lambda d:d['output']['embeddings'].append(copy.deepcopy(d['output']['embeddings'][0])),
                   lambda d:d['output']['embeddings'][0].update(text_index=1),lambda d:d['output']['embeddings'][0].update(embedding=[0]),
                   lambda d:d['output']['embeddings'][0]['embedding'].__setitem__(0,float('nan'))]
        for i,mutation in enumerate(mutations):
            with self.subTest(i=i):
                self.journal=SimulationJournal(Path(self.temp.name)/(str(i)+'.simulation.json'))
                def fault(d,mutation=mutation):mutation(d);return d
                self.wire.fault=fault
                with self.assertRaises(Exception):await self.request()
                self.assertEqual(self.journal.state['entries'][0]['status'],'reserved');self.assertTrue(self.journal.state['halt'])
                before=len(self.wire.requests)
                with self.assertRaises(KnowledgeLiveError):await self.request()
                self.assertEqual(len(self.wire.requests),before)
    async def test_redirect_never_forwards_credentials(self):
        self.wire=lambda req:httpx.Response(302,headers={'location':'https://other.invalid'},request=req)
        with self.assertRaises(KnowledgeLiveError):await self.request()
        self.assertEqual(self.journal.state['entries'][0]['status'],'reserved')
    async def test_endpoint_rejects_before_reserving(self):
        with self.assertRaises(KnowledgeLiveError):await self.request(url='https://other.invalid')
        self.assertEqual(self.journal.state['entries'],[])
    async def test_network_error_and_restart_keep_unknown_reservation(self):
        def fail(req):raise httpx.ConnectError('synthetic',request=req)
        self.wire=fail
        with self.assertRaises(httpx.ConnectError):await self.request()
        recovered=SimulationJournal(self.path);self.assertTrue(recovered.state['halt']);self.assertEqual(recovered.state['entries'][0]['reserved_micros'],4096)
    async def test_money_http_question_and_document_hard_limits(self):
        for key,value in [('micros',4095),('http',0),('embedding',0),('document',0)]:
            with self.subTest(key=key):
                limits={'micros':10000000,'http':120,'qwen':50,'embedding':70,'document':10};limits[key]=value
                self.journal=SimulationJournal(Path(self.temp.name)/(key+'.simulation.json'),limits=limits)
                if key=='document':self.scope=SimulationScope('D01','INDEX','index','document')
                body=self.embedding()
                if key=='document':body['parameters']['text_type']='document'
                with self.assertRaises(KnowledgeLiveError):await self.request(body)
                self.assertEqual(self.journal.state['entries'],[])
        self.scope=SimulationScope('Q','C','same','query',embedding_limit=1);self.journal=SimulationJournal(Path(self.temp.name)/'quota.simulation.json')
        await self.request()
        with self.assertRaises(KnowledgeLiveError):await self.request()
    async def test_existing_embedding_adapters_single_text_type_and_no_key_read(self):
        embedder=PreparedEmbeddings(self.journal,httpx.MockTransport(self.wire),supplier_token_count=synthetic_token_count,enabled=True)
        with patch('os.getenv',side_effect=AssertionError('no environment reads')):
            with simulation_scope(SimulationScope('D01','INDEX','index','document')):self.assertEqual(len(await embedder.embed_documents(['A17','F03'])),2)
            with simulation_scope(self.scope):self.assertEqual(len(await embedder.embed_query('A17')),1024)
        self.assertEqual([r['parameters']['text_type'] for r in self.wire.requests],['document','document','query'])
    async def test_real_qwen_serializer_plan_draft_verify_typed_and_zero_logs(self):
        adapter=OfflineKnowledgeWireAdapter(self.journal,httpx.MockTransport(self.wire),supplier_token_count=synthetic_token_count,enabled=True)
        self.addAsyncCleanup(adapter.aclose)
        with simulation_scope(self.scope):
            result=await adapter.knowledge('plan',{'query':'水杯是什么材料','evidence':{},'entities':{'products':[],'materials':[]},'aspects':['material'],'catalog':{'scope_subjects':['本店商品']}})
            self.assertEqual(result['scope'],'out_of_scope')
            self.assertEqual(await adapter.knowledge('draft',{'query':'A17','choices':[],'evidence':{}}),{'claims':[]})
            self.assertEqual(await adapter.knowledge('verify',{'query':'A17','claims':[],'entities':{'products':['A17'],'materials':[]},'aspects':['material'],'evidence':{}}),{'reviews':[]})
        self.assertEqual(len(self.wire.requests),3)
        self.assertTrue(all(r['enable_thinking'] is False and r['max_tokens']==1536 and 'tools' not in r for r in self.wire.requests))
    async def test_paid_key_gate_does_not_open_a_file(self):
        with patch.object(Path,'read_text',side_effect=AssertionError('never read key')):
            with self.assertRaises(KnowledgeLiveError):checked_key_path({},Path(self.temp.name))
    async def test_policy_or_limits_change_cannot_reopen_simulation(self):
        await self.request()
        with self.assertRaises(KnowledgeLiveError):SimulationJournal(self.path,limits={})

    async def test_key_parser_uses_only_literal_single_field(self):
        from after_sales_agent.evaluation.knowledge_live import parse_knowledge_key
        self.assertEqual(parse_knowledge_key('OTHER_FIELD=unused\nDASHSCOPE_API_KEY="synthetic-test-only"'),'synthetic-test-only')
        for text in ('DASHSCOPE_API_KEY=$OTHER','DASHSCOPE_API_KEY=x\nDASHSCOPE_API_KEY=y','OTHER_KEY=synthetic-test-only'):
            with self.assertRaises(KnowledgeLiveError):parse_knowledge_key(text)
    async def test_live_env_alone_cannot_install_runtime_or_read_key(self):
        import os
        from types import SimpleNamespace
        from after_sales_agent.api import lifespan
        with patch.dict(os.environ,{'KNOWLEDGE_LIVE_ENABLED':'true'}),patch('after_sales_agent.api.create_model_adapter',side_effect=AssertionError('no adapter')):
            with self.assertRaisesRegex(RuntimeError,'PAID_RUNTIME_NOT_INSTALLED'):
                async with lifespan(SimpleNamespace()):pass
    async def test_qwen_bad_model_usage_output_limit_and_single_attempt(self):
        for i,mutation in enumerate((lambda d:d.update(model='another-model'),lambda d:d.pop('usage'),
                                     lambda d:d['usage'].update(completion_tokens=1537,total_tokens=d['usage']['prompt_tokens']+1537))):
            journal=SimulationJournal(Path(self.temp.name)/(f'qwen-{i}.simulation.json'))
            wire=KnowledgeFakeWire()
            def fault(d,mutation=mutation):mutation(d);return d
            wire.fault=fault
            adapter=OfflineKnowledgeWireAdapter(journal,httpx.MockTransport(wire),supplier_token_count=synthetic_token_count,enabled=True)
            try:
                with simulation_scope(self.scope):
                    with self.assertRaises(Exception):await adapter.knowledge('draft',{'choices':[],'evidence':{}})
                self.assertEqual(len(wire.requests),1);self.assertEqual(journal.state['entries'][0]['status'],'reserved');self.assertTrue(journal.state['halt'])
            finally:await adapter.aclose()
