"""K3 synthetic retrieval tests; real local BM25/Chroma, no semantic model claims or provider requests."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from after_sales_agent.rag.documents.retrieval import KnowledgeRetriever, resolve_entities, rrf, expanded_query
from after_sales_agent.rag.documents.index import KnowledgeIndexBuilder, IndexRequest
from after_sales_agent.rag.documents.encoding import load_local_encoding
from after_sales_agent.rag.documents.split import split_snapshot, chunk_manifest
from after_sales_agent.rag.faq.contracts import IndexConfig

VERSION='aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
DOC='bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
VOCAB=Path(__file__).resolve().parents[2]/'agent/runtime/dev/tokenizers/cl100k_base.tiktoken'


class FakeFAQ:
    """Only protocol-empty FAQ fixture; compatibility with actual FAQ adapter has separate cases."""
    def __init__(self):
        self.config=IndexConfig('fake-knowledge-v1',1024,'knowledge_k3_verify_faq_test');self.authority=self
    async def listing(self,**kwargs): return {'items':[],'next_offset':None}
    async def validate(self,refs): return []
    async def search(self,*args,**kwargs): return []
    async def revalidate(self,refs): return not refs


class FakeAuthority:
    """Java protocol substitute controlling admission, parent binding and last-check revocation."""
    def __init__(self,rows,source): self.rows=rows;self.source=source;self.deleted=False;self.rejected=set();self.calls=[];self.revoke_on_expand=False
    async def catalog(self): return {'items':[self.source],'intent_terms':['材料','洗护','长度'],'synonyms':{'洗护':['怎么洗','清洗']}}
    async def validate(self,refs,entities,expand=False):
        self.calls.append((copy.deepcopy(refs),expand))
        result=[]
        for ref in refs:
            if self.deleted or ref['chunk_id'] in self.rejected or not entities['products'] or entities['products']!=['A17']: continue
            row=next((row for row in self.rows if row['chunk_id']==ref['chunk_id']),None)
            if row is None or row['text_hash']!=ref['hash']: continue
            item={**ref,'source_metadata':self.source['metadata'],'parent_id':row['parent_id'],'text':row['text'],'metadata':row['metadata'],'locator':row['locator']}
            if expand:
                parent=next(p for p in self.rows if p['chunk_id']==row['parent_id'])
                item['parent']={'chunk_id':parent['chunk_id'],'hash':parent['text_hash'],'text':parent['text'],'metadata':parent['metadata'],'locator':parent['locator']}
            result.append(item)
        if expand and self.revoke_on_expand: self.deleted=True
        return result


class OrderProductTest(unittest.IsolatedAsyncioTestCase):
    """合成订单目录用于验证商品范围，不调用外部模型。"""

    def setUp(self):
        self.catalog = dict(
            order_product=dict(product_id='A17', name='林间 LED 阅读台灯'),
            shop_products=[dict(product_id='A17', name='新版阅读灯 X2'),
                           dict(product_id='B18', name='旅行灯')],
            items=[dict(metadata=dict(product_refs=[pid], material_refs=[], aliases=aliases))
                   for pid, aliases in [('A17', ['林间灯', '小灯']), ('B18', ['露营灯', '小灯'])]],
            intent_terms=['说明书'])

    def test_order_snapshot_current_name_alias_id_and_implicit_reference(self):
        for text in ['林间 LED 阅读台灯', '林间led阅读台灯', '新版阅读灯 X2', '林间灯',
                     'a17', '小灯 A17', '这个灯', '它', '怎么启动阅读计时？']:
            with self.subTest(text=text):
                result = resolve_entities(text, self.catalog, {'products': ['B18']})
                self.assertEqual(result['products'], ['A17'])
                self.assertFalse(result['question'])
        self.assertFalse(resolve_entities('你好', self.catalog)['intended'])

    def test_conflicts_never_use_order_as_tie_breaker(self):
        for text in ['旅行灯', '露营灯', 'B18', '小灯', 'A170', 'A17 B18', 'A17 旅行灯',
                     '林间灯和露营灯', 'A17 和 C99', '林间灯 B18']:
            with self.subTest(text=text):
                result = resolve_entities(text, self.catalog)
                self.assertTrue(result['question'])
                self.assertEqual(result['products'], [])
        self.catalog['shop_products'].append(dict(product_id='C19', name='林间 LED 阅读台灯'))
        self.assertTrue(resolve_entities('林间 LED 阅读台灯', self.catalog)['question'])

    async def test_clarification_replaces_conflicting_product_but_retains_question(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from langchain_core.messages import HumanMessage
        from after_sales_agent.graph.documents import build_document_node

        authority = SimpleNamespace(catalog=AsyncMock(return_value=self.catalog))
        search = AsyncMock(return_value=dict(sources=[], tokens=0, omitted=False))
        library = SimpleNamespace(authority=authority, search=search)
        node = build_document_node(None, library, library)
        original = '旅行灯的说明书里怎么开启计时？'
        first = await node(dict(intent_version=2, knowledge_query=original))
        self.assertEqual(first['task_status'], 'WAITING_USER')
        search.assert_not_awaited()
        query = f'原诉求：{original}。用户补充：A17'
        second = await node(dict(intent_version=2, knowledge_query=query,
                                 prior_question=first['pending_question'], messages=[HumanMessage(content='A17')]))
        self.assertEqual(second['knowledge_entities']['products'], ['A17'])
        search.assert_awaited_once()
        self.assertEqual(search.await_args.args[0], query)
        self.assertEqual(search.await_args.args[2]['products'], ['A17'])

    def test_missing_order_product_never_guesses_from_shop(self):
        del self.catalog['order_product']
        self.assertTrue(resolve_entities('这个灯的说明书', self.catalog)['question'])
        self.assertEqual(resolve_entities('旅行灯', self.catalog)['products'], ['B18'])
        self.assertEqual(resolve_entities('阅读计时', self.catalog)['products'], [])


class KnowledgeRetrievalTest(unittest.IsolatedAsyncioTestCase):
    """Check ranking/authority sequence and actual persistence, not Fake vector semantic relevance."""
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.encoding=load_local_encoding(VOCAB)
        snapshot={'schema_version':1,'parser_version':'parser-v1','blocks':[{'ordinal':0,'kind':'paragraph','text':'A17 采用 F03 材料。棉含量80%。长度72cm。建议低温清洗。禁止烘干。','heading_path':['A17'],'locator':{'paragraph':1}}]}
        self.rows=split_snapshot(VERSION,snapshot,self.encoding)
        self.collection='knowledge_k2_verify_k3_unit'
        async def authority(version,kind): return self.index_source
        builder=KnowledgeIndexBuilder(self.temp.name,self.collection,authority,VOCAB)
        self.source={'document_id':DOC,'version_id':VERSION,'index_fingerprint':builder.fingerprint,'manifest_hash':chunk_manifest(self.rows)['manifest_hash'],
            'metadata':{'title':'A17说明','category':'材料与洗护','product_refs':['A17'],'material_refs':['F03'],'aliases':['春款'],'synthetic':False}}
        self.index_source={'state':'INDEXING','deleted':False,'confirmed':True,'fingerprint':builder.fingerprint,'lease_token':VERSION,'task_state':'RUNNING',
            'chunks':self.rows,'snapshot_hash':'a'*64,'manifest_hash':self.source['manifest_hash']}
        await builder.run(IndexRequest(version_id=VERSION,lease_token=VERSION,fingerprint=builder.fingerprint,action='BUILD'))
        self.authority=FakeAuthority(self.rows,self.source)
        self.retriever=KnowledgeRetriever(self.temp.name,self.collection,VOCAB,FakeFAQ(),authority=self.authority,encoding=self.encoding)
        self.catalog=await self.authority.catalog();self.entities={'products':['A17'],'materials':[]}

    async def test_storefront_live_target_with_offline_provider_responses(self):
        """Exercise live wire types, real local Chroma and Java checks with no external API."""
        import os
        from unittest.mock import patch
        import httpx
        from after_sales_agent.rag.documents.retrieval import shop_order
        from after_sales_agent.rag.shop_rag import StoreLiveTarget, EMBEDDING_URL
        directory = Path(self.temp.name) / "isolated"
        kinds = []

        def respond(client, url, *, headers, json):
            self.assertEqual(url, EMBEDDING_URL)
            self.assertEqual(json["model"], "text-embedding-v4")
            kinds.append(json["parameters"]["text_type"])
            return httpx.Response(200, request=httpx.Request("POST", url), json={
                "usage":{"total_tokens":10}, "output":{"embeddings":[{"embedding":[1.0] + [0.0]*1023}]}})

        async def authority(version, kind):
            return self.index_source

        with patch.dict(os.environ, dict(STOREFRONT_DOCUMENT_RAG="true", KNOWLEDGE_INDEX_PATH=str(directory),
                        DASHSCOPE_API_KEY="test-only", DASHSCOPE_EMBEDDING_URL=EMBEDDING_URL), clear=True), \
                patch.object(httpx.Client, "post", respond):
            target = StoreLiveTarget()
            self.index_source["fingerprint"] = self.source["index_fingerprint"] = target.fingerprint
            builder = KnowledgeIndexBuilder(directory, target.collection, authority, VOCAB, embedder=target, target=target)
            await builder.run(IndexRequest(version_id=VERSION, lease_token=VERSION, fingerprint=target.fingerprint, action="BUILD"))
            retriever = KnowledgeRetriever(directory, target.collection, VOCAB, FakeFAQ(), authority=self.authority,
                                           encoding=self.encoding, target=target, embedder=target)
            token = shop_order.set(("buyer", "order"))
            try:
                result = await retriever.search("如何打理", self.catalog, self.entities, include_context=True)
                self.assertTrue(result["sources"])
                self.assertIn("document", kinds)
                self.assertEqual(kinds[-1], "query")
                self.authority.deleted = True
                self.assertFalse(await retriever.revalidate(result["contexts"], self.entities))
            finally:
                shop_order.reset(token)

    async def test_chinese_sku_units_rrf_and_one_parent_without_forcing_synthetic(self):
        result=await self.retriever.search('A17 怎么洗，长度72cm，含棉80%',self.catalog,self.entities)
        self.assertEqual(len(result['sources']),1)
        source=result['sources'][0]
        self.assertFalse(source['synthetic']);self.assertEqual(source['chunk_id'],self.rows[0]['chunk_id'])
        self.assertIn(source['quote'],self.rows[0]['text'])
        self.assertNotIn('text',source);self.assertNotIn('source_metadata',source)
        self.assertEqual(result['tokens'],len(self.encoding.encode_ordinary(self.rows[0]['text'])))
        refs=self.retriever.lexical('A17 72cm',self.catalog,[])
        self.assertTrue(refs);self.assertTrue(all(':c:' in r['chunk_id'] for r in refs))

    async def test_unvalidated_candidates_do_not_enter_rrf_or_parent_expansion(self):
        self.authority.rejected={r['chunk_id'] for r in self.rows if r['parent_id']}
        result=await self.retriever.search('A17 清洗',self.catalog,self.entities)
        self.assertEqual(result['sources'],[])
        self.assertFalse(any(expand for refs,expand in self.authority.calls))

    async def test_wrong_product_is_rejected_before_fusion(self):
        result=await self.retriever.search('B18清洗',self.catalog,{'products':['B18'],'materials':[]})
        self.assertEqual(result['sources'],[])

    async def test_final_revalidation_rejects_inflight_deletion(self):
        self.authority.revoke_on_expand=True
        with self.assertRaisesRegex(ValueError,'FINAL_VALIDATION'):
            await self.retriever.search('A17 清洗',self.catalog,self.entities)

    async def test_parent_budget_is_hard_and_fingerprint_drift_fails(self):
        self.retriever.max_tokens=1
        result=await self.retriever.search('A17',self.catalog,self.entities)
        self.assertEqual(result['tokens'],0);self.assertEqual(result['sources'],[]);self.assertTrue(result['omitted'])
        bad=copy.deepcopy(self.catalog);bad['items'][0]['index_fingerprint']='other'
        with self.assertRaises(ValueError): await self.retriever.search('A17',bad,self.entities)

    async def test_corrupt_lexical_store_is_service_error_not_empty_evidence(self):
        path=Path(self.temp.name)/'lexical'/f'{VERSION}.json'
        value=json.loads(path.read_text());value['source_manifest']='wrong';path.write_text(json.dumps(value))
        with self.assertRaises(ValueError): await self.retriever.search('A17',self.catalog,self.entities)

    def test_metadata_alias_ambiguity_no_closest_product_and_explicit_ids(self):
        catalog=copy.deepcopy(self.catalog)
        catalog['items'].append({**self.source,'metadata':{**self.source['metadata'],'product_refs':['B18']}})
        self.assertTrue(resolve_entities('春款是什么材料',catalog)['question'])
        self.assertTrue(resolve_entities('这件怎么洗',catalog)['question'])
        self.assertEqual(resolve_entities('A17是什么材料',catalog)['products'],['A17'])
        self.assertEqual(resolve_entities('A170是什么材料',catalog)['products'],[])
        self.assertTrue(resolve_entities('A170是什么材料',catalog)['question'])
        self.assertIn('清洗',expanded_query('怎么洗',catalog))
        self.assertFalse(resolve_entities('a17是什么材料',catalog)['question'])
        self.assertFalse(resolve_entities('它怎么洗',catalog,{'products':['A17'],'materials':[]})['question'])
        self.assertTrue(resolve_entities('它怎么洗',catalog,{'products':['A17','B18'],'materials':[]})['question'])
        self.assertTrue(resolve_entities('它怎么洗',catalog,{'products':['C99'],'materials':[]})['question'])
        # A foreign noun does not blacklist an otherwise legitimate maintenance question.
        self.assertTrue(resolve_entities('保温杯漏水弄脏A17，怎么洗',catalog)['intended'])

    def test_rrf_uses_rank_only_and_deduplicates_within_lanes(self):
        a={'source_type':'faq','document_id':'a','version_id':'1','chunk_id':'a','distance':100}
        b={'source_type':'document','document_id':'b','version_id':'1','chunk_id':'b','distance':0}
        self.assertEqual(rrf([[a,a,b],[b]])[0]['chunk_id'],'b')
        self.assertEqual(len(rrf([[a,a],[a]])),1)

    async def test_knowledge_graph_never_calls_model_or_write_tools_and_clarifies(self):
        from unittest.mock import AsyncMock
        from langchain_core.messages import HumanMessage
        from langgraph.checkpoint.memory import MemorySaver
        from after_sales_agent.graph import build_graph
        from after_sales_agent.models import MockModelAdapter
        adapter=MockModelAdapter()
        adapter.plan=AsyncMock(side_effect=AssertionError('knowledge must not plan business tools'))
        adapter.invoke=AsyncMock(side_effect=AssertionError('K4 generation not enabled'))
        graph=build_graph(adapter,MemorySaver(),faq_retriever=self.retriever.faq,knowledge_retriever=self.retriever)
        async def ask(query,thread):
            return await graph.ainvoke({'messages':[HumanMessage(content=query)],'user_id':'demo-user','order_id':'OD20261015001',
                'thread_id':thread,'turn_id':'turn','task_id':'task','planning_query':query,'final_answer':''},
                {'configurable':{'thread_id':thread},'recursion_limit':60})
        result=await ask('A17是什么材料','knowledge-only')
        self.assertTrue(result['knowledge_handled'])
        self.assertEqual([e['type'] for e in result['events']],['knowledge_search_started','knowledge_search_result','knowledge_evidence_result','assistant_message'])
        self.assertEqual(len(result['events'][-1]['citations']),1)
        self.assertNotIn('A17 采用',result['messages'][-1].content)
        result=await ask('这件怎么洗','ambiguous')
        self.assertEqual(result['pending_question']['kind'],'knowledge_entity')
        self.assertEqual(result['task_status'],'WAITING_USER')
        adapter.plan.assert_not_awaited();adapter.invoke.assert_not_awaited()

    async def test_mixed_message_preserves_java_business_branch_without_document_model_input(self):
        from langchain_core.messages import HumanMessage
        from langgraph.checkpoint.memory import MemorySaver
        from after_sales_agent.graph import build_graph
        from after_sales_agent.models import MockModelAdapter
        from test_conversations import FakeJava
        java=FakeJava();query='A17的材料说明是什么，同时帮我查订单状态'
        graph=build_graph(MockModelAdapter(),MemorySaver(),faq_retriever=self.retriever.faq,
            knowledge_retriever=self.retriever,business_client_factory=java.client)
        result=await graph.ainvoke({'messages':[HumanMessage(content=query)],'user_id':'demo-user','order_id':'OD20261015001',
            'thread_id':'mixed-knowledge','turn_id':'turn','task_id':'task','planning_query':query,'final_answer':''},
            {'configurable':{'thread_id':'mixed-knowledge'},'recursion_limit':60})
        self.assertFalse(result['knowledge_handled'])
        self.assertTrue(any(e['type']=='tool_result' and e['tool']=='query_order' for e in result['events']))
        self.assertFalse(any(e.get('tool') in ('submit_refund','create_ticket') for e in result['events']))
        self.assertTrue(any(e['type']=='knowledge_evidence_result' for e in result['events']))
        self.assertNotIn('A17 采用 F03',str(result['messages']))

    def test_public_projection_keeps_bound_cards_and_drops_raw_or_private_fields(self):
        from after_sales_agent.memory.history_projection import project_public_event
        event={'type':'knowledge_search_result','schema':1,'round':1,'status':'verified_sources','source_refs':[
            {'source_type':'document','document_id':DOC,'version_id':VERSION,'chunk_id':'p1','hash':'a'*64,
             'title':'资料','quote':'连续摘录','locator':{'page':1,'path':'private'},'synthetic':False,'text':'raw full body','lease_token':'private','file_key':'private'}]}
        visible=project_public_event(event)
        self.assertEqual(visible['schema'],1);self.assertEqual(visible['source_refs'][0]['locator'],{'page':1})
        self.assertNotIn('raw',str(visible));self.assertNotIn('private',str(visible))

    async def test_faq_adapter_coexists_with_document_without_requiring_document_synthetic(self):
        from after_sales_agent.rag.faq.contracts import FAQSource, content_hash
        from after_sales_agent.rag.evidence import EvidenceCandidate
        value={'faq_id':'FAQ-K3-TEST','title':'通用洗护资料','category':'政策','questions':'如何清洗',
            'answer':'请按商品的明确洗护说明清洗。','tags':'清洗 洗护','source_name':'测试政策','source_location':'测试第1段','version':'k3-v1',
            'content_version':1,'synthetic':True,'review_status':'approved','active':True,'deleted':False,'desired_revision':1,
            'index_fingerprint':self.retriever.faq.config.fingerprint,'sync_state':'READY'}
        value['content_hash']=content_hash(value);source=FAQSource.checked(value)
        from unittest.mock import AsyncMock
        self.retriever.faq.listing=AsyncMock(return_value={'items':[value],'next_offset':None})
        self.retriever.faq.validate=AsyncMock(return_value=[value])
        self.retriever.faq.search=AsyncMock(return_value=[EvidenceCandidate(doc_id=source.faq_id,title=source.title,version=source.version,
            source=source.source_location,text=source.answer,distance=.1,content_version=1,content_hash=source.content_hash,
            index_fingerprint=source.index_fingerprint,synthetic=True)])
        self.retriever.faq.revalidate=AsyncMock(return_value=True)
        result=await self.retriever.search('A17如何清洗',self.catalog,self.entities)
        self.assertEqual({card['source_type'] for card in result['sources']},{'faq','document'})
        self.assertTrue(next(c for c in result['sources'] if c['source_type']=='faq')['synthetic'])
        self.assertFalse(next(c for c in result['sources'] if c['source_type']=='document')['synthetic'])

    async def test_shop_batches_two_lanes_but_rechecks_parent_and_revocation(self):
        from after_sales_agent.rag.documents.retrieval import shop_order
        self.addCleanup(shop_order.reset, shop_order.set(("buyer", "order")))
        result = await self.retriever.search("A17 清洗", self.catalog, self.entities, include_context=True)
        self.assertEqual([expand for _, expand in self.authority.calls], [False, True, True])
        ids = [r["chunk_id"] for r in self.authority.calls[0][0]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), result["candidate_count"])
        self.assertEqual(len(result["sources"]), 1)
        self.authority.revoke_on_expand = True
        with self.assertRaisesRegex(ValueError, "FINAL_VALIDATION"):
            await self.retriever.search("A17 清洗", self.catalog, self.entities, include_context=True)

    def test_warm_lexical_cache_scope_corruption_and_no_mutable_refs(self):
        from unittest.mock import patch
        catalog = dict(self.catalog, scope_id="shop:a")
        def search(scope):
            return self.retriever.lexical("清洗", scope, [])
        path = Path(self.temp.name) / "lexical" / f"{VERSION}.json"
        raw = path.read_text()
        with patch("json.loads", wraps=json.loads) as loads:
            refs = search(catalog)
            refs[0]["hash"] = "bad"
            self.assertNotEqual(search(catalog)[0]["hash"], "bad")
            self.assertEqual(loads.call_count, 1)
            self.assertEqual(search(dict(catalog, items=[])), [])
            search(dict(catalog, scope_id="shop:b"))
            self.assertEqual(loads.call_count, 2)
            with self.assertRaisesRegex(ValueError, "LEXICAL_INVALID"):
                search(dict(catalog, items=[dict(self.source, manifest_hash="changed")]))
            bad = json.loads(raw)
            bad["index"]["postings"]["无关"] = {"unknown": 1}
            path.write_text(json.dumps(bad))
            with self.assertRaisesRegex(ValueError, "LEXICAL_INVALID"):
                search(catalog)
            path.write_text(raw)
            self.assertTrue(search(catalog))
            path.unlink()
            with self.assertRaises(FileNotFoundError):
                search(catalog)

    async def test_shop_admission_restores_lane_order_and_rejects_conflicting_hash(self):
        refs = self.retriever.lexical("A17 清洗", self.catalog, [])
        self.assertGreaterEqual(len(refs), 2)
        a, b = refs[:2]
        lanes = [[b, a, b], [a]]
        expected = rrf([await self.retriever.admit(lane, self.entities) for lane in lanes])
        self.authority.calls.clear()
        self.assertEqual(rrf(await self.retriever.admit_shop(lanes, self.entities)), expected)
        self.assertEqual(len(self.authority.calls), 1)
        self.assertEqual(len(self.authority.calls[0][0]), 2)
        with self.assertRaisesRegex(ValueError, "AUTHORITY_MISMATCH"):
            await self.retriever.admit_shop([[a], [dict(a, hash="wrong")]], self.entities)
        self.authority.rejected.add(a["chunk_id"])
        admitted = await self.retriever.admit_shop(lanes, self.entities)
        self.assertEqual([r["chunk_id"] for r in rrf(admitted)], [b["chunk_id"]])

    async def test_concurrent_shop_connections_are_request_local(self):
        import asyncio
        import httpx
        from unittest.mock import patch
        from after_sales_agent.rag.documents.retrieval import JavaKnowledgeAuthority, shop_connection, shop_order

        async def respond(request):
            await asyncio.sleep(0)
            return httpx.Response(200, json={"scope": [request.headers["X-Knowledge-Owner"],
                                                       request.headers["X-Knowledge-Order"]]})

        authority = JavaKnowledgeAuthority(transport=httpx.MockTransport(respond))
        clients = []
        create = authority.client

        def client():
            clients.append(create())
            return clients[-1]

        async def read(owner):
            token = shop_order.set((owner, "order-" + owner))
            try:
                async with shop_connection(authority):
                    for _ in range(2):
                        self.assertEqual((await authority.catalog())["scope"], list(shop_order.get()))
            finally:
                shop_order.reset(token)

        with patch.object(authority, "client", client):
            await asyncio.gather(read("a"), read("b"))
        self.assertEqual(len(clients), 2)
        self.assertTrue(all(c.is_closed for c in clients))

    def test_lexical_lru_eviction_size_bound_and_symlink(self):
        from unittest.mock import patch
        from after_sales_agent.rag.documents.lexical_cache import LexicalCache
        path = Path(self.temp.name) / "lexical" / f"{VERSION}.json"
        cache = LexicalCache(max_entries=1)
        def load(scope):
            return cache.load(path, scope, self.source, self.retriever.fingerprint)
        with patch("json.loads", wraps=json.loads) as loads:
            for scope in ("shop:a", "shop:b", "shop:b", "shop:a"):
                load(scope)
            self.assertEqual(loads.call_count, 3)
            cache = LexicalCache(max_bytes=1)
            load("shop:a")
            load("shop:a")
            self.assertEqual(loads.call_count, 5)
            original = path.rename(path.with_suffix(".original"))
            path.symlink_to(original)
            with self.assertRaisesRegex(ValueError, "LEXICAL_INVALID"):
                load("shop:a")
