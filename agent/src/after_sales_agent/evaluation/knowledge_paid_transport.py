"""C112 transport/capabilities. Real dispatch requires an active independent ledger; Fake test transports never make logs."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime,timezone
import hashlib
import json
import uuid
import httpx
from after_sales_agent.telemetry.call_logging import call_context,get_call_context
from after_sales_agent.evaluation.knowledge_live import POLICY,PreparedTransport,KnowledgeLiveError,QWEN_URL,EMBEDDING_URL,micros,_SCOPE
from after_sales_agent.evaluation.knowledge_paid_budget import KnowledgePaidLedger


@dataclass(frozen=True)
class PaidScope:
    """Typed observable case/category binding only; never a hidden planning transcript."""
    case_id:str
    tier:str
    operation:str


def token_upper_bound(value):
    """Conservative UTF-8 byte-BPE preflight bound, not a supplier Tokenizer or billing count.

    Inputs are plain text only. A generous template allowance is added for serialized chat messages.
    Actual supplier usage is separately validated and is the sole settlement input.
    """
    if isinstance(value,str):return len(value.encode('utf-8'))+64
    return len(json.dumps(value,ensure_ascii=False,separators=(',',':')).encode('utf-8'))+8192


class PaidKnowledgeTarget:
    """C112-only capability binds real derived targets to a currently active ledger; no config-only bypass."""
    def __init__(self,ledger,collection):
        if not isinstance(ledger,KnowledgePaidLedger) or collection!='knowledge_k5_live_c112':raise KnowledgeLiveError('C112_TARGET_REQUIRED')
        self.ledger,self.collection=ledger,collection
        self.fingerprint='knowledge-v1|parser-v1|split-c104-v1|text-embedding-v4|1024|cosine|'+collection+'|lexical-v1'
    def verify(self):
        if not self.ledger.active():raise KnowledgeLiveError('C112_TARGET_NOT_ACTIVE')
        return True


class PaidKnowledgeTransport(httpx.AsyncBaseTransport):
    """Every actual attempt reserves first, no redirects/retries, validate usage/model/vectors before settlement."""
    def __init__(self,runtime,*,inner=None):
        self.runtime=runtime;self.counter=token_upper_bound
        if runtime.ledger.test_only and type(inner) is not httpx.MockTransport:raise KnowledgeLiveError('C112_TEST_TRANSPORT_REQUIRED')
        if not runtime.ledger.test_only and inner is not None:raise KnowledgeLiveError('C112_REAL_TRANSPORT_REQUIRED')
        self.inner=inner or httpx.AsyncHTTPTransport(retries=0)
    check=PreparedTransport.check
    async def handle_async_request(self,request):
        from after_sales_agent.evaluation.live_cost import normalize_qwen_request
        ledger=self.runtime.ledger
        if not ledger.active():raise KnowledgeLiveError('C112_NOT_ACTIVE')
        request=normalize_qwen_request(request) if str(request.url)==QWEN_URL else request
        try:kind=self.check(request)
        except BaseException:ledger.halt('C112_REQUEST_REJECTED');raise
        scope=_SCOPE.get();context=get_call_context()
        if scope is None or not context.call_id:ledger.halt('C112_UNSCOPED_HTTP');raise KnowledgeLiveError('C112_UNSCOPED_HTTP')
        attempt=ledger.reserve(call_id=context.call_id,kind=kind,operation=scope.operation,case_id=scope.case_id,tier=scope.tier,
            turn_id=context.turn_id,thread_id=context.agent_thread_id,node=context.node_name,request_hash=hashlib.sha256(request.content).hexdigest())
        try:
            response=await self.inner.handle_async_request(request);await response.aread()
            if response.status_code!=200:raise KnowledgeLiveError('C112_SUPPLIER_HTTP_ERROR')
            body=response.json();usage=body.get('usage')
            if not isinstance(usage,dict):raise KnowledgeLiveError('C112_USAGE_UNKNOWN')
            if kind=='qwen':
                n,m=usage.get('prompt_tokens'),usage.get('completion_tokens')
                if body.get('model')!=POLICY['model']:raise KnowledgeLiveError('C112_MODEL_DRIFT')
                if type(n) is not int or type(m) is not int or not 0<n<=65536 or not 0<=m<=1536 or type(usage.get('total_tokens')) is not int or usage.get('total_tokens')!=n+m:raise KnowledgeLiveError('C112_USAGE_INVALID')
                if len(body.get('choices',[]))!=1 or body['choices'][0].get('finish_reason') not in ('stop','tool_calls'):raise KnowledgeLiveError('C112_INCOMPLETE_OUTPUT')
                choice=body['choices'][0]
                if type(choice.get('index')) is not int or choice['index']!=0 or choice.get('message',{}).get('role')!='assistant':raise KnowledgeLiveError('C112_RESPONSE_SHAPE')
                if choice['message'].get('reasoning_content') not in (None,''):raise KnowledgeLiveError('C112_THINKING_OUTPUT')
            else:
                n,m=usage.get('total_tokens'),0
                if type(n) is not int or not 0<n<=8192:raise KnowledgeLiveError('C112_USAGE_INVALID')
                import math
                items=body.get('output',{}).get('embeddings',[])
                if len(items)!=1 or type(items[0].get('text_index')) is not int or items[0].get('text_index')!=0:raise KnowledgeLiveError('C112_VECTOR_COUNT')
                vector=items[0].get('embedding')
                if not isinstance(vector,list) or len(vector)!=1024 or any(type(v) not in (int,float) or not math.isfinite(v) for v in vector):raise KnowledgeLiveError('C112_VECTOR_INVALID')
            from after_sales_agent.evaluation.live_cost import _request_body
            sent=_request_body(request)
            bound=self.counter(sent['messages'] if kind=='qwen' else sent['input']['texts'][0])
            if n>bound:raise KnowledgeLiveError('C112_TOKEN_BOUND_INVALIDATED')
            request_id=body.get('request_id',body.get('id'))
            if not isinstance(request_id,str) or not request_id:raise KnowledgeLiveError('C112_REQUEST_ID_MISSING')
            ledger.settle(attempt,micros(n,m,embedding=kind=='embedding'),{'input_tokens':n,'output_tokens':m,'request_id':request_id,'supplier_model':body.get('model',POLICY['embedding_model'])})
            return response
        except BaseException:ledger.halt('C112_HTTP_OR_USAGE_FAILURE');raise
    async def aclose(self):await self.inner.aclose()


class PaidKnowledgeModel:
    """Qwen adapter capability recognized only by knowledge guards; each invocation has stable log/HTTP identity."""
    provider='alibaba_model_studio'
    model=POLICY['model']
    def __init__(self,runtime,adapter):self.runtime,self.adapter=runtime,adapter;self.capabilities=adapter.capabilities
    async def knowledge(self,stage,payload):return await self.runtime.invoke(stage,self.adapter.knowledge,stage,payload)
    async def plan(self,*args,**kwargs):return await self.runtime.invoke('business_plan',self.adapter.plan,*args,**kwargs)
    async def invoke(self,*args,**kwargs):return await self.runtime.invoke('business_draft',self.adapter.invoke,*args,**kwargs)
    async def check_evidence(self,*args,**kwargs):
        async def checked():
            result=await self.adapter.check_evidence(*args,**kwargs)
            if result.decision is None or result.validation_errors:raise KnowledgeLiveError('C112_FAQ_SCHEMA_OR_SELECTION')
            return result
        return await self.runtime.invoke('faq_verify',checked)


def authorized_model(adapter):
    return isinstance(adapter,PaidKnowledgeModel) and adapter.runtime.ledger.active()


class PaidEmbeddings:
    """Existing document/query adapters with runtime-scoped per-HTTP reservations; one input per invocation."""
    def __init__(self,runtime):
        from after_sales_agent.rag.faq.sync import DashScopeDocumentEmbedder
        from after_sales_agent.rag import DashScopeQueryEmbedder
        self.runtime=runtime
        common=dict(client_factory=runtime.embedding_client,api_key=runtime.api_key,model='text-embedding-v4',dimension=1024,url=EMBEDDING_URL)
        self.document=DashScopeDocumentEmbedder(**common,batch_size=1);self.query=DashScopeQueryEmbedder(**common)
    async def embed_documents(self,texts):
        result=[]
        for text in texts:result.extend(await self.runtime.invoke('document',self.document.embed_documents,[text]))
        return result
    async def embed_query(self,text):return await self.runtime.invoke('query',self.query.embed_query,text)


class PaidWorkerVectors:
    """Only bounded index/query worker threads may bridge the asynchronous paid Embedding adapter."""
    def __init__(self,embeddings,*,document=False):self.embeddings,self.document=embeddings,document
    def embed(self,texts):
        import asyncio
        async def run():
            if self.document:return await self.embeddings.embed_documents(texts)
            return [await self.embeddings.embed_query(t) for t in texts]
        try:asyncio.get_running_loop()
        except RuntimeError:
            loop=getattr(self.embeddings.runtime,'loop',None)
            if loop is None:raise KnowledgeLiveError('C112_RUNTIME_LOOP_REQUIRED')
            future=asyncio.run_coroutine_threadsafe(run(),loop)
            try:return future.result(timeout=40)
            except BaseException:
                future.cancel();raise
        raise KnowledgeLiveError('C112_WORKER_REQUIRED')


def paid_model(adapter):
    """Unwrap only the known request-budget adapter, never infer paid authority from a provider string."""
    if isinstance(adapter,PaidKnowledgeModel):return adapter
    inner=getattr(adapter,'adapter',None)
    return inner if isinstance(inner,PaidKnowledgeModel) else None


def stop_paid_model(adapter,code):
    model=paid_model(adapter)
    if model is not None:model.runtime.ledger.halt(code)


def check_paid_knowledge_outcome(adapter,status):
    """Stop supplier dispatch after an observed C112 outcome mismatch, before a mixed business branch can add calls."""
    model=paid_model(adapter)
    if model is None:return
    current=model.runtime.current
    if current is None or current['tier']!='C':return
    expected={'Q09':'missing_evidence','Q10':'out_of_scope'}.get(current['case'],'verified')
    if status!=expected and model.runtime.ledger.authorization not in ('C114','C115'):
        model.runtime.ledger.halt('C112_KNOWLEDGE_OUTCOME_MISMATCH')
