"""Explicit C112 acceptance runtime. Ordinary apps cannot instantiate it from environment settings alone."""
import asyncio
from contextlib import asynccontextmanager,contextmanager
from contextvars import ContextVar
import hashlib
import json
import os
from pathlib import Path
import uuid
import httpx
from langchain_core.messages import AIMessage
from langgraph.graph import StateGraph,START,END
from after_sales_agent.telemetry.call_logging import call_context,get_call_context
from after_sales_agent.evaluation.knowledge_live import POLICY,KnowledgeLiveError,_SCOPE
from after_sales_agent.evaluation.knowledge_paid_budget import KnowledgePaidLedger,FREEZE,batch_questions
from after_sales_agent.evaluation.knowledge_paid_transport import (PaidScope,PaidKnowledgeTarget,PaidKnowledgeTransport,PaidKnowledgeModel,PaidEmbeddings,PaidWorkerVectors)
from after_sales_agent.service_auth import java_client


class C112BusinessTransport(httpx.AsyncBaseTransport):
    """Hard deny all refund/ticket writes even if a model or UI attempts them; Java still verifies allowed prechecks."""
    def __init__(self,runtime):self.runtime=runtime;self.inner=httpx.AsyncHTTPTransport(retries=0)
    async def handle_async_request(self,request):
        if (str(request.url).split('/internal/',1)[0]!='http://127.0.0.1:18096'
                or request.url.path not in ('/internal/tools/orders/query','/internal/tools/logistics/query','/internal/tools/refunds/preview','/internal/tools/refunds/preview-status')
                or request.method!='POST'):
            self.runtime.ledger.halt('C112_BUSINESS_WRITE_OR_ENDPOINT_DENIED');raise KnowledgeLiveError('C112_BUSINESS_WRITE_DENIED')
        if request.url.path=='/internal/tools/refunds/preview':
            current=self.runtime.current
            if not self.runtime.ledger.active() or not current or (current['tier'],current['case'])!=('C','Q12'):
                self.runtime.ledger.halt('C112_PREVIEW_OUTSIDE_Q12')
                raise KnowledgeLiveError('C112_PREVIEW_OUTSIDE_Q12')
        return await self.inner.handle_async_request(request)
    async def aclose(self):await self.inner.aclose()


class C112FAQRetriever:
    """Keep source validation failures from triggering another paid answer/fallback call."""
    def __init__(self,runtime,inner):self.runtime,self.inner=runtime,inner
    def __getattr__(self,name):return getattr(self.inner,name)
    async def search(self,*args,**kwargs):
        try:return await self.inner.search(*args,**kwargs)
        except BaseException:self.runtime.ledger.halt('C112_FAQ_SEARCH_FAILURE');raise
    async def revalidate(self,*args,**kwargs):
        try:
            result=await self.inner.revalidate(*args,**kwargs)
            if not result:self.runtime.ledger.halt('C112_FAQ_FINAL_VALIDATION_FAILURE')
            return result
        except BaseException:self.runtime.ledger.halt('C112_FAQ_FINAL_VALIDATION_FAILURE');raise


class C112Synchronizer:
    """Bind only the one approved FAQ body/target; synchronization never authorizes arbitrary paid indexing."""
    def __init__(self,runtime,worker):self.runtime,self.worker=runtime,worker
    async def sync(self,request):
        if request.faq_id!=self.runtime.mapping['faq']['faq_id']:
            self.runtime.ledger.halt('C112_FAQ_NOT_ALLOWED');raise KnowledgeLiveError('C112_FAQ_NOT_ALLOWED')
        source=await self.worker.authority.source(request.faq_id)
        if source['content_hash']!=self.runtime.freeze['sources']['F01']['content_hash']:
            self.runtime.ledger.halt('C112_FAQ_HASH');raise KnowledgeLiveError('C112_FAQ_HASH')
        token=self.runtime.index_case.set('F01')
        try:return await self.worker.sync(request)
        except BaseException:self.runtime.ledger.halt('C112_FAQ_INDEX_FAILED');raise
        finally:self.runtime.index_case.reset(token)


class C112IndexBuilder:
    """Attach an approved source ID to bounded K2 index work while retaining Java leases, staging and full manifests."""
    def __init__(self,runtime,builder):self.runtime,self.builder=runtime,builder;self.target=runtime.target
    async def run(self,request):
        item=next(((key,value) for key,value in self.runtime.mapping['documents'].items() if value['version_id']==request.version_id),None)
        if item is None:
            self.runtime.ledger.halt('C112_DOCUMENT_NOT_ALLOWED');raise KnowledgeLiveError('C112_DOCUMENT_NOT_ALLOWED')
        token=self.runtime.index_case.set(item[0])
        try:return await self.builder.run(request)
        except BaseException:self.runtime.ledger.halt('C112_DOCUMENT_INDEX_FAILED');raise
        finally:self.runtime.index_case.reset(token)


class C112TierGraph:
    """Keep each tier's graph/configuration separate with common schema/checkpointer and fresh per-case sessions."""
    def __init__(self,runtime,graphs):self.runtime,self.graphs=runtime,graphs
    def __getattr__(self,name):return getattr(self.graphs[(self.runtime.current or {'tier':'C'})['tier']],name)


class KnowledgePaidRuntime:
    """C112 claimed-ledger capability; expose only frozen cases and inspectable results, never credentials or free tools."""
    offline=False
    def __init__(self,root,ledger,api_key,mapping,*,inner=None):
        self.root=Path(root);self.work=(ledger.path.parent/'test-runtime') if ledger.test_only else self.root/'experiments/work/knowledge'/('k5-live-'+ledger.authorization.lower())
        self.work.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.ledger=ledger;self.api_key=api_key;self.mapping=mapping;self.inner=inner
        self.freeze=json.loads((self.root/'scripts/fixtures/knowledge-k5/freeze.json').read_text())
        if self.freeze['freeze_digest']!=FREEZE or not ledger.active():raise KnowledgeLiveError('C112_AUTHORIZATION_REQUIRED')
        if ledger.test_only:self.offline=True
        self.target=PaidKnowledgeTarget(ledger,'knowledge_k5_live_c112');self.target.verify()
        self.index_case=ContextVar('c112_index_case',default=None);self.current=None;self.cursor=0;self.clients=[];self.app=None;self.records=[]
        self.schedule=[{'tier':r['tier'],'case':r['case'],'query':r['query']} for r in batch_questions(self.freeze,ledger.authorization)]
        self.embeddings=PaidEmbeddings(self)
    def verify_environment(self):
        required={'KNOWLEDGE_LIVE_ENABLED':'true','KNOWLEDGE_QUERY_MODE':'c112','KNOWLEDGE_INDEX_MODE':'c112','KNOWLEDGE_INDEX_COLLECTION':'knowledge_k5_live_c112',
                  'FAQ_COLLECTION_NAME':'knowledge_k5_live_faq_c112','FAQ_EMBEDDING_MODEL':'text-embedding-v4','AI_CALL_LOG_ENABLED':'true',
                  'JAVA_BUSINESS_API':'http://127.0.0.1:18096','KNOWLEDGE_ANSWER_ENABLED':'true','AFTER_SALES_AUTH_MODE':'sa-token'}
        if any(os.environ.get(k)!=v for k,v in required.items()):raise KnowledgeLiveError('C112_ENVIRONMENT_MISMATCH')
        if not self.ledger.active():raise KnowledgeLiveError('C112_NOT_ACTIVE')
    def client(self,**kwargs):
        client=httpx.AsyncClient(transport=PaidKnowledgeTransport(self,inner=self.inner),trust_env=False,follow_redirects=False,**kwargs)
        self.clients.append(client);return client
    def embedding_client(self,**kwargs):
        kwargs['timeout']=30
        return self.client(**kwargs)
    async def invoke(self,operation,function,*args,**kwargs):
        if not self.ledger.active():raise KnowledgeLiveError('C112_HALTED')
        index=self.index_case.get()
        if operation=='document':
            if index is None:raise KnowledgeLiveError('C112_INDEX_SCOPE_REQUIRED')
            case,tier=index,'INDEX'
            if not self.offline:
                if index=='F01':
                    expected=self.freeze['sources']['F01']['index_document_hash']
                else:
                    expected=self.mapping['documents'][index]['children'][0]
                if len(args)!=1 or len(args[0])!=1 or hashlib.sha256(args[0][0].encode()).hexdigest()!=expected:
                    self.ledger.halt('C112_EMBEDDING_SOURCE_HASH_MISMATCH')
                    raise KnowledgeLiveError('C112_EMBEDDING_SOURCE_HASH_MISMATCH')
        else:
            if self.current is None:raise KnowledgeLiveError('C112_CASE_REQUIRED')
            case,tier=self.current['case'],self.current['tier']
        call_id=str(uuid.uuid4());token=_SCOPE.set(PaidScope(case,tier,operation))
        def no_http():return not any(r['call_id']==call_id for r in self.ledger.snapshot()['attempts'])
        context=get_call_context()
        try:
            with call_context(call_id=call_id,turn_id=context.turn_id or (self.mapping['documents'].get(index,{}) or {}).get('version_id'),
                              node_name='knowledge_'+operation,skip_publish=(lambda:True) if self.offline else no_http):
                return await function(*args,**kwargs)
        except BaseException:
            self.ledger.retain_call(call_id,'C112_ADAPTER_FAILED');raise
        finally:_SCOPE.reset(token)
    def create_model_adapter(self):
        from after_sales_agent.models import QwenPlusAdapter
        from after_sales_agent.evaluation.live_runtime import DenySyncTransport
        sync=httpx.Client(transport=DenySyncTransport(),trust_env=False);self.sync_client=sync
        self.model=PaidKnowledgeModel(self,QwenPlusAdapter(http_async_client=self.client(timeout=30),http_client=sync,api_key=self.api_key,
            model=POLICY['model'],base_url='https://dashscope.aliyuncs.com/compatible-mode/v1',max_output_tokens=1536,disable_thinking=True,max_retries=0))
        return self.model
    def prepare_retriever(self,retriever):
        retriever.embedder=self.embeddings;return C112FAQRetriever(self,retriever)
    def prepare_synchronizer(self,synchronizer):
        synchronizer.embedder=self.embeddings;return C112Synchronizer(self,synchronizer)
    def create_knowledge_retriever(self,faq):
        from after_sales_agent.rag.documents.retrieval import KnowledgeRetriever
        return KnowledgeRetriever(self.work/'index','knowledge_k5_live_c112',self.root/'agent/runtime/dev/tokenizers/cl100k_base.tiktoken',faq,
            embedder=PaidWorkerVectors(self.embeddings),target=self.target)
    def business_client(self,**options):
        if options.get('base_url')!='http://127.0.0.1:18096':raise KnowledgeLiveError('C112_JAVA_ENDPOINT')
        return java_client(transport=C112BusinessTransport(self),**options)
    def build_graph(self,adapter,saver,faq,store,knowledge):
        from after_sales_agent.graph import build_graph, AgentState
        from after_sales_agent.graph.events import _event
        from after_sales_agent.rag.evidence_graph import build_evidence_check_graph
        async def faq_only(state):
            query=self.current['query'];candidates=await faq.search(query)
            result=await build_evidence_check_graph(adapter).ainvoke({'query':query,'candidates':[c.model_dump() for c in candidates]})
            if result['status']=='verification_error':self.ledger.halt('C112_FAQ_VERIFICATION_ERROR')
            refs=[{**c.model_dump(),'quote':e['quote']} for c in candidates for e in result.get('decision',{}).get('evidence',[]) if c.doc_id==e['doc_id']]
            if refs and not await faq.revalidate(refs):self.ledger.halt('C112_FINAL_SOURCE_CHANGED');raise KnowledgeLiveError('C112_FINAL_SOURCE_CHANGED')
            content='\n'.join('资料记载：“'+r['quote']+'”' for r in refs) if refs else '抱歉，本轮FAQ资料尚不足以核实这个问题。'
            return {'messages':[AIMessage(content=content)],'final_answer':content,'task_status':'completed','faq_support_status':result['status'],
                    'events':[_event('evidence_check_result',status=result['status']),_event('assistant_message',content=content,citations=refs)]}
        a=StateGraph(AgentState);a.add_node('faq_baseline',faq_only);a.add_edge(START,'faq_baseline');a.add_edge('faq_baseline',END)
        graphs={'A':a.compile(checkpointer=saver)}
        for tier,hops in [('B',False),('C',True)]:graphs[tier]=build_graph(adapter,saver,faq_retriever=faq,session_store=store,
            business_client_factory=self.business_client,knowledge_retriever=knowledge,knowledge_answer_enabled=True,knowledge_multihop_enabled=hops)
        return C112TierGraph(self,graphs)
    async def create_session(self,conversations,request):
        if self.current is None or self.current.get('thread_id'):raise KnowledgeLiveError('C112_SESSION_SCOPE')
        if request.user_id!='demo-user' or request.order_id!='OD20261015001':raise KnowledgeLiveError('C112_IDENTITY')
        result=await conversations.create(request.user_id,request.order_id);self.current['thread_id']=result['thread_id'];return result
    @contextmanager
    def admit(self,*,operation,request,allow_cancel=False):
        if (not self.ledger.active() or operation!='chat' or self.current is None
                or request.thread_id!=self.current.get('thread_id') or request.message!=self.current['query'] or self.current.get('dispatched')):
            self.ledger.halt('C112_UNAPPROVED_REQUEST');raise KnowledgeLiveError('C112_UNAPPROVED_REQUEST')
        self.current['dispatched']=True
        yield
    @asynccontextmanager
    async def lifecycle(self,app,sink):
        self.app,self.sink=app,sink
        self.loop=asyncio.get_running_loop()
        if not sink.enabled and not self.offline:raise KnowledgeLiveError('C112_CALL_LOG_REQUIRED')
        original=sink.publish
        def publish(record):self.records.append(dict(record));original(record)
        sink.publish=publish
        from after_sales_agent.rag.documents.index import KnowledgeIndexBuilder,authority
        import after_sales_agent.rag.documents.index as module
        previous=module._builder
        module._builder=None if self.ledger.inheritance else C112IndexBuilder(self,KnowledgeIndexBuilder(self.work/'index','knowledge_k5_live_c112',authority,
            self.root/'agent/runtime/dev/tokenizers/cl100k_base.tiktoken',embedder=PaidWorkerVectors(self.embeddings,document=True),target=self.target))
        try:yield self
        finally:
            module._builder=previous
            await sink.flush();(self.work/'adapter-logs.json').write_text(json.dumps(self.records,ensure_ascii=False,indent=2,default=str))
            (self.work/'ledger-evidence.json').write_text(json.dumps(self.ledger.snapshot(),ensure_ascii=False,indent=2))
            sink.publish=original
            for client in self.clients:
                if not client.is_closed:await client.aclose()
            if hasattr(self,'sync_client'):self.sync_client.close()
    async def open_case(self,index):
        if not self.ledger.active() or self.current is not None or index!=self.cursor or index>=len(self.schedule):raise KnowledgeLiveError('C112_CASE_ORDER')
        jobs=getattr(getattr(self.app.state,'conversations',None),'jobs',{})
        if jobs:raise KnowledgeLiveError('C112_CASE_BUSY')
        if self.ledger.authorization in ('C114','C115'):
            gate=json.loads((self.work/'launch-check.json').read_text())
            projected=gate['per_case_rehearsal'][index]
            snapshot=self.ledger.snapshot();rows=snapshot['attempts']
            from after_sales_agent.evaluation.knowledge_paid_budget import LIMITS
            for kind in ('http','qwen','embedding'):
                used=len(rows) if kind=='http' else sum(r['kind']==kind for r in rows)
                if used+self.ledger.inherited[kind]+projected[kind]>LIMITS[kind]:
                    self.ledger.halt('C114_NEXT_CASE_COUNT_LIMIT')
                    raise KnowledgeLiveError('C114_NEXT_CASE_COUNT_LIMIT')
            from after_sales_agent.evaluation.knowledge_live import reservation
            if snapshot['spent_or_reserved_micros']+reservation('qwen')>LIMITS['micros']:
                self.ledger.halt('C114_NEXT_CASE_MONEY_LIMIT')
                raise KnowledgeLiveError('C114_NEXT_CASE_MONEY_LIMIT')
        self.current=dict(self.schedule[index]);return self.current
    async def finish_case(self,accepted):
        if self.current is None or not self.current.get('dispatched'):raise KnowledgeLiveError('C112_CASE_NOT_DISPATCHED')
        log=await self.sink.flush()
        if not log['reconciled']:self.ledger.halt('C112_LOG_MISMATCH')
        if not accepted and self.ledger.authorization not in ('C114','C115'):self.ledger.halt('C112_CASE_NOT_ACCEPTED')
        if self.ledger.authorization in ('C114','C115'):
            conversations=self.app.state.conversations
            snapshot=await conversations.graph.aget_state(conversations.config(self.current['thread_id']))
            flow=snapshot.values.get('knowledge_state') or {}
            trace={k:flow.get(k) for k in ('trace','assessment_diagnostic','stop_reason','rounds','budget','missing_aspects')}
            (self.work/('trace-'+str(self.cursor).zfill(2)+'.json')).write_text(json.dumps(trace,ensure_ascii=False,indent=2))
        self.work.joinpath('cases').mkdir(exist_ok=True)
        (self.work/'cases'/f'{self.cursor:02d}.json').write_text(json.dumps({'case':self.current,'accepted':accepted,'logs':log,'ledger':self.ledger.snapshot()},ensure_ascii=False,indent=2))
        self.cursor+=1;self.current=None
        return {'cursor':self.cursor,'active':self.ledger.active()}
