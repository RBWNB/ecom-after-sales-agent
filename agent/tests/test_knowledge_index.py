"""K2 uses real local Chroma and BM25 persistence with synthetic vectors and authority responses."""
import asyncio
import copy
import json
from pathlib import Path
import tempfile
import unittest
from after_sales_agent.rag.documents.index import KnowledgeIndexBuilder, IndexRequest
from after_sales_agent.rag.documents.split import chunk_manifest

VOCAB = Path(__file__).resolve().parents[2]/'agent/runtime/dev/tokenizers/cl100k_base.tiktoken'
VERSION='b0993dfc-0dc0-441b-90cd-f4b967b3c5db'
LEASE='d80daa0c-8a1a-4f0d-92a0-74675252bf74'


class CountingFake:
    """Test vector counter only; never a provider or an AI log producer."""
    def __init__(self): self.calls=0
    def embed(self,texts):
        self.calls+=len(texts)
        return [[.03125]*1024 for _ in texts]


class KnowledgeIndexTest(unittest.IsolatedAsyncioTestCase):
    """Verify partial writes, restart/idempotency, fixed targets and in-flight deletion fences."""
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.embedding=CountingFake()
        self.source={'version_id':VERSION,'document_id':'test','state':'INDEXING','deleted':False,'confirmed':True,
            'snapshot_hash':'a'*64,'task_state':'RUNNING','lease_token':LEASE,'manifest_hash':None,'chunks':[],
            'snapshot':{'schema_version':1,'parser_version':'parser-v1','blocks':[
                {'ordinal':0,'kind':'paragraph','text':'A17 采用 F03。含棉80%。低温洗涤。不可烘干。',
                 'heading_path':['A17'],'locator':{'paragraph':1}}]}}
        async def authority(version,kind):
            self.assertEqual(version,VERSION)
            return copy.deepcopy(self.source)
        self.authority=authority
        self.builder=self.new_builder()
        self.source['fingerprint']=self.builder.fingerprint
        self.prepared=await self.builder.run(self.request('PREPARE'))
        self.source.update(self.prepared)

    def new_builder(self,**kwargs):
        return KnowledgeIndexBuilder(self.temp.name,'knowledge_k2_verify_unittest',self.authority,VOCAB,
            embedder=self.embedding,**kwargs)

    def request(self,action,**kwargs):
        return IndexRequest(version_id=VERSION,lease_token=kwargs.get('lease',LEASE),
            fingerprint=kwargs.get('fingerprint',self.builder.fingerprint),action=action)

    async def test_children_only_and_both_manifests_match_actual_persistence(self):
        receipt=await self.builder.run(self.request('BUILD'))
        self.assertEqual(len(receipt['vector_sources']),2)
        self.assertEqual(receipt['vector_sources'],receipt['lexical_sources'])
        self.assertEqual(receipt['manifest_hash'],chunk_manifest(self.prepared['chunks'])['manifest_hash'])
        ids=self.builder._vectors().get()['ids']
        self.assertTrue(all(':c:' in x for x in ids))
        saved=json.loads((Path(self.temp.name)/'lexical'/f'{VERSION}.json').read_text())
        self.assertIn('80%',saved['index']['postings'])
        self.assertIn('a17',saved['index']['postings'])
        self.assertEqual(self.embedding.calls,2)

    async def test_manual_rebuild_reembeds_once_per_generation(self):
        before=await self.builder.run(self.request('BUILD'))
        self.source['index_generation']=1
        rebuilt=await self.builder.run(self.request('BUILD'))
        self.assertEqual(rebuilt['index_generation'],1)
        self.assertEqual(rebuilt['manifest_hash'],before['manifest_hash'])
        self.assertEqual(self.embedding.calls,4)
        self.assertEqual(await self.new_builder().run(self.request('BUILD')),rebuilt)
        self.assertEqual(self.embedding.calls,4)

    async def test_partial_vector_write_then_restart_resumes_without_reembedding_existing(self):
        def fault(stage):
            if stage=='vector_written': raise RuntimeError('simulated interruption')
        self.builder.fault=fault
        with self.assertRaises(RuntimeError): await self.builder.run(self.request('BUILD'))
        self.assertEqual(len(self.builder._vectors().get()['ids']),1)
        self.assertFalse((Path(self.temp.name)/'lexical'/f'{VERSION}.json').exists())
        restarted=self.new_builder()
        first=await restarted.run(self.request('BUILD'))
        self.assertEqual(self.embedding.calls,2)
        self.assertEqual(await restarted.run(self.request('BUILD')),first)
        self.assertEqual(self.embedding.calls,2)

    async def test_lexical_failure_never_produces_publish_receipt(self):
        def fault(stage):
            if stage=='before_lexical': raise OSError('simulated storage failure')
        self.builder.fault=fault
        with self.assertRaises(OSError): await self.builder.run(self.request('BUILD'))
        self.assertEqual(len(self.builder._vectors().get()['ids']),2)
        receipt=await self.new_builder().run(self.request('BUILD'))
        self.assertEqual(len(receipt['lexical_sources']),2)
        self.assertEqual(self.embedding.calls,2)

    async def test_old_lease_fingerprint_and_source_changes_fail_closed(self):
        for request in [self.request('BUILD',lease='00000000-0000-0000-0000-000000000000'),self.request('BUILD',fingerprint='old')]:
            with self.assertRaises(ValueError): await self.builder.run(request)
        self.source['manifest_hash']='0'*64
        with self.assertRaises(ValueError): await self.builder.run(self.request('BUILD'))
        self.assertEqual(self.embedding.calls,0)

    async def test_delete_during_build_blocks_receipt_then_cleans_both_indices(self):
        def fault(stage):
            if stage=='after_lexical': self.source.update(state='RETIRED',deleted=True,lease_token='00000000-0000-0000-0000-000000000000')
        self.builder.fault=fault
        with self.assertRaises(ValueError): await self.builder.run(self.request('BUILD'))
        request=self.request('DELETE',lease=self.source['lease_token'])
        self.assertTrue((await self.builder.run(request))['deleted'])
        self.assertTrue((await self.new_builder().run(request))['deleted'])
        self.assertEqual(self.builder._vectors().get()['ids'],[])
        self.assertFalse((Path(self.temp.name)/'lexical'/f'{VERSION}.json').exists())

    async def test_forged_vector_record_repaired_and_configuration_drift_rejected(self):
        await self.builder.run(self.request('BUILD'))
        collection=self.builder._vectors()
        child=self.prepared['chunks'][1]
        collection.update(ids=[child['chunk_id']],metadatas=[{'text_hash':'0'*64}])
        await self.builder.run(self.request('BUILD'))
        self.assertEqual(self.embedding.calls,3)
        collection.modify(metadata={'index_fingerprint':'wrong'})
        with self.assertRaises(ValueError): await self.builder.run(self.request('BUILD'))

    async def test_cancellation_waits_for_thread_then_delete_is_serialized(self):
        import threading
        entered,release=threading.Event(),threading.Event()
        def fault(stage):
            if stage=='before_lexical': entered.set();release.wait(5)
        self.builder.fault=fault
        build=asyncio.create_task(self.builder.run(self.request('BUILD')))
        self.assertTrue(await asyncio.to_thread(entered.wait,5))
        build.cancel()
        self.source.update(state='RETIRED',deleted=True)
        delete=asyncio.create_task(self.builder.run(self.request('DELETE')))
        await asyncio.sleep(.02)
        self.assertFalse(delete.done())
        release.set()
        with self.assertRaises(asyncio.CancelledError): await build
        self.assertTrue((await delete)['deleted'])
        self.assertEqual(self.builder._vectors().get()['ids'],[])
