"""K5 default-off adapter preparation. Only explicitly injected MockTransport is executable in this revision.

The simulation journal is not a paid ledger. No credential loader or network transport is constructed here.
Future paid dispatch must supply a separately reviewed claimed-ledger capability, not turn an environment flag on.
"""
from __future__ import annotations
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass,asdict
from decimal import Decimal,ROUND_CEILING
import hashlib
import json
import math
import os
from pathlib import Path
import uuid
import threading
from functools import wraps
import httpx
from after_sales_agent.telemetry.call_logging import call_context,get_call_context
from after_sales_agent.evaluation.live_cost import _request_body,_messages,_tools,normalize_qwen_request

QWEN_URL='https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions'
EMBEDDING_URL='https://dashscope.aliyuncs.com/api/v1/services/embeddings/text-embedding/text-embedding'
POLICY={'schema':1,'checked_date':'2026-12-05','status':'candidate_not_authorized','model':'qwen3.8-flash',
        'embedding_model':'text-embedding-v4','host':'dashscope.aliyuncs.com','region':'cn-beijing',
        'qwen_input_capacity':991808,'qwen_output_capacity':131072,'max_tokens':1536,'qwen_input_limit':65536,'embedding_input_capacity':8192,
        'dimension':1024,'embedding_batch':1,'max_retries':0,'enable_thinking':False,
        'rates_cny_per_million':{'input':'0.8','output':'2.7','embedding':'0.5'},
        'sources':['https://help.aliyun.com/zh/model-studio/qwen3-8-flash',
                   'https://help.aliyun.com/zh/model-studio/text-embedding-v4',
                   'https://help.aliyun.com/zh/model-studio/text-embedding-synchronous-api']}
_SCOPE=ContextVar('knowledge_live_simulation_scope',default=None)


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def micros(input_tokens,output_tokens=0,*,embedding=False):
    rates=POLICY['rates_cny_per_million']
    cost=Decimal(input_tokens)*Decimal(rates['embedding' if embedding else 'input'])+Decimal(output_tokens)*Decimal(rates['output'])
    return int(cost.to_integral_value(rounding=ROUND_CEILING))


def reservation(kind):
    return micros(8192,embedding=True) if kind=='embedding' else micros(991808,131072)


class KnowledgeLiveError(RuntimeError):
    """Stable preparation/stop code only; never provider response text, key or original document path."""


@dataclass(frozen=True)
class SimulationScope:
    """Explicit per-question scope is shared by knowledge and existing business/FAQ model operations."""
    case_id:str
    tier:str
    turn_id:str
    operation:str
    qwen_limit:int=5
    embedding_limit:int=12


@contextmanager
def simulation_scope(scope):
    token=_SCOPE.set(scope)
    try:
        # Fake wire responses must never fabricate model-call logs.
        with call_context(skip_publish=lambda:True,call_id=str(uuid.uuid4()),turn_id=scope.turn_id,node_name='knowledge_'+scope.operation):yield
    finally:_SCOPE.reset(token)


def synchronized(method):
    """Serialize one offline journal across bounded vector worker threads and the async FAQ lane."""
    @wraps(method)
    def wrapped(self,*args,**kwargs):
        with self.lock:return method(self,*args,**kwargs)
    return wrapped


class SimulationJournal:
    """Durable offline arithmetic only, isolated from all old batches and all paid-ledger implementations."""
    def __init__(self,path,*,limits=None):
        self.lock=threading.RLock()
        self.path=Path(path)
        if not self.path.name.endswith('.simulation.json'):raise KnowledgeLiveError('SIMULATION_PATH_REQUIRED')
        self.limits=limits if limits is not None else {'micros':10_000_000,'http':120,'qwen':50,'embedding':70,'document':10}
        self.state=json.loads(self.path.read_text()) if self.path.exists() else {'mode':'offline_simulation','paid_authorized':False,'policy_hash':digest(POLICY),'limits':self.limits,'entries':[],'halt':None}
        if self.state.get('mode')!='offline_simulation' or self.state.get('paid_authorized') is not False or self.state['policy_hash']!=digest(POLICY) or self.state['limits']!=self.limits:
            raise KnowledgeLiveError('SIMULATION_BINDING_MISMATCH')
        if any(e['status']=='reserved' for e in self.state['entries']):self.halt('SIMULATION_UNFINISHED_ATTEMPT')
    @synchronized
    def save(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        temporary=self.path.with_suffix('.tmp')
        with temporary.open('w') as f:
            json.dump(self.state,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
        temporary.chmod(0o600);os.replace(temporary,self.path)
    @synchronized
    def halt(self,code):
        if not self.state['halt']:self.state['halt']=code
        self.save()
    @synchronized
    def reserve(self,kind,request):
        scope=_SCOPE.get()
        if not scope:raise KnowledgeLiveError('SIMULATION_SCOPE_REQUIRED')
        if self.state['halt']:raise KnowledgeLiveError('SIMULATION_HALTED')
        entries=self.state['entries'];same=[e for e in entries if (e['case_id'],e['tier'],e['turn_id'])==(scope.case_id,scope.tier,scope.turn_id)]
        amount=reservation(kind)
        spent=sum(e.get('settled_micros',e['reserved_micros']) for e in entries)
        document=kind=='embedding' and scope.operation=='document'
        invalid=(len(entries)>=self.limits['http'] or sum(e['kind']==kind for e in entries)>=self.limits[kind]
            or document and sum(e['operation']=='document' for e in entries)>=self.limits['document']
            or sum(e['kind']==kind for e in same)>=(scope.qwen_limit if kind=='qwen' else scope.embedding_limit)
            or spent+amount>self.limits['micros'])
        if invalid:self.halt('SIMULATION_BUDGET_LIMIT');raise KnowledgeLiveError('SIMULATION_BUDGET_LIMIT')
        entry={**asdict(scope),'call_id':get_call_context().call_id or str(uuid.uuid4()),'attempt_id':str(uuid.uuid4()),'kind':kind,'request_hash':hashlib.sha256(request.content).hexdigest(),
               'policy_hash':digest(POLICY),'reserved_micros':amount,'status':'reserved'}
        entries.append(entry)
        self.state['peak_pending_micros']=max(self.state.get('peak_pending_micros',0),sum(e['reserved_micros'] for e in entries if e['status']=='reserved'))
        self.save();return entry
    @synchronized
    def settle(self,entry,usage):
        entry.update(status='settled',usage=usage,settled_micros=micros(usage['input'],usage['output'],embedding=entry['kind']=='embedding'));self.save()


def checked_key_path(gates,root):
    """Prepare the sole allowed Key path after all paid gates; this revision intentionally never opens that file."""
    required=('free_gate_passed','explicit_paid_confirmation','paid_c_recorded','claimed_new_ledger','freeze_matches')
    if not all(gates.get(k) is True for k in required):raise KnowledgeLiveError('KNOWLEDGE_PAID_GATES_REQUIRED')
    return Path(root)/'agent/.env'


class PreparedTransport(httpx.AsyncBaseTransport):
    """Only in-memory Fake HTTP is executable; reserve before every actual transport attempt and retain unknown usage."""
    def __init__(self,journal,transport,*,supplier_token_count,enabled=False):
        if not enabled:raise KnowledgeLiveError('KNOWLEDGE_LIVE_DISABLED')
        if type(transport) is not httpx.MockTransport:raise KnowledgeLiveError('KNOWLEDGE_OFFLINE_TRANSPORT_REQUIRED')
        self.journal,self.transport,self.counter=journal,transport,supplier_token_count
    def check(self,request):
        if request.method!='POST' or str(request.url) not in (QWEN_URL,EMBEDDING_URL):raise KnowledgeLiveError('KNOWLEDGE_ENDPOINT_REJECTED')
        body=_request_body(request)
        if str(request.url)==QWEN_URL:
            if set(body)-{'model','messages','temperature','max_tokens','n','stream','response_format','enable_thinking','tools','tool_choice'}:raise KnowledgeLiveError('KNOWLEDGE_REQUEST_FIELDS')
            if (body.get('model')!=POLICY['model'] or body.get('enable_thinking') is not False or body.get('max_tokens')!=1536
                or body.get('stream',False) is not False or body.get('n',1)!=1):raise KnowledgeLiveError('KNOWLEDGE_MODEL_REQUEST')
            _messages(body.get('messages'))
            if 'tools' in body:_tools(body['tools'])
            # Count certificate must be supplier-token compatible. cl100k is never accepted as billing/token proof.
            count=self.counter(body['messages'])
            if type(count) is not int or not 0<count<=POLICY['qwen_input_limit']:raise KnowledgeLiveError('KNOWLEDGE_SUPPLIER_TOKEN_LIMIT')
            return 'qwen'
        if set(body)!={'model','input','parameters'} or body['model']!='text-embedding-v4':raise KnowledgeLiveError('KNOWLEDGE_EMBEDDING_MODEL')
        params=body['parameters'];texts=body['input'].get('texts')
        if set(params)!={'text_type','dimension'} or params['text_type'] not in ('document','query') or params['dimension']!=1024:raise KnowledgeLiveError('KNOWLEDGE_EMBEDDING_PARAMETERS')
        if set(body['input'])!={'texts'} or not isinstance(texts,list) or len(texts)!=1 or not all(isinstance(t,str) and t for t in texts):raise KnowledgeLiveError('KNOWLEDGE_EMBEDDING_BATCH')
        for text in texts:
            count=self.counter(text)
            if type(count) is not int or not 0<count<=8192:raise KnowledgeLiveError('KNOWLEDGE_SUPPLIER_TOKEN_LIMIT')
        scope=_SCOPE.get()
        if not scope or (params['text_type']=='document')!=(scope.operation=='document'):raise KnowledgeLiveError('KNOWLEDGE_TEXT_TYPE_BINDING')
        return 'embedding'
    async def handle_async_request(self,request):
        request=normalize_qwen_request(request) if str(request.url)==QWEN_URL else request
        try:kind=self.check(request)
        except Exception:
            self.journal.halt('SIMULATION_REQUEST_REJECTED');raise
        entry=self.journal.reserve(kind,request)
        try:
            response=await self.transport.handle_async_request(request)
            await response.aread()
            if response.status_code!=200:raise KnowledgeLiveError('KNOWLEDGE_HTTP_ERROR')
            data=response.json();usage=data.get('usage',{})
            if kind=='qwen':
                if data.get('model')!=POLICY['model']:raise KnowledgeLiveError('KNOWLEDGE_RESPONSE_MODEL')
                n,m=usage.get('prompt_tokens'),usage.get('completion_tokens')
                if type(n) is not int or type(m) is not int or not 0<n<=POLICY['qwen_input_limit'] or not 0<=m<=1536 or usage.get('total_tokens')!=n+m:raise KnowledgeLiveError('KNOWLEDGE_USAGE_INVALID')
                if len(data.get('choices',[]))!=1 or data['choices'][0].get('finish_reason') not in ('stop','tool_calls'):raise KnowledgeLiveError('KNOWLEDGE_RESPONSE_INCOMPLETE')
            else:
                n,m=usage.get('total_tokens'),0
                if type(n) is not int or not 0<n<=8192:raise KnowledgeLiveError('KNOWLEDGE_USAGE_INVALID')
                vectors=data.get('output',{}).get('embeddings',[])
                if len(vectors)!=1 or vectors[0].get('text_index')!=0:raise KnowledgeLiveError('KNOWLEDGE_VECTOR_COUNT')
                vector=vectors[0].get('embedding')
                if not isinstance(vector,list) or len(vector)!=1024 or any(type(x) not in (int,float) or not math.isfinite(x) for x in vector):raise KnowledgeLiveError('KNOWLEDGE_VECTOR_DIMENSION')
            self.journal.settle(entry,{'input':n,'output':m,'request_id':data.get('request_id',data.get('id'))})
            return response
        except BaseException:
            self.journal.halt('SIMULATION_UNKNOWN_OR_INVALID_USAGE');raise
    async def aclose(self):await self.transport.aclose()


class OfflineKnowledgeWireAdapter:
    """Test/preparation-only bridge: exercise the actual Qwen serializer over MockTransport, never an online model."""
    provider='mock'
    model='offline-wire-qwen3.8-flash'
    def __init__(self,journal,transport,*,supplier_token_count,enabled=False):
        from after_sales_agent.models import QwenPlusAdapter
        self.transport=PreparedTransport(journal,transport,supplier_token_count=supplier_token_count,enabled=enabled)
        self.client=httpx.AsyncClient(transport=self.transport,follow_redirects=False,trust_env=False)
        # A literal test credential is injected; QwenPlusAdapter never reads DASHSCOPE_API_KEY here.
        self.adapter=QwenPlusAdapter(http_async_client=self.client,api_key='synthetic-offline-only',model=POLICY['model'],
            base_url=QWEN_URL.split('/chat/',1)[0],disable_thinking=True,max_output_tokens=1536,max_retries=0)
    async def knowledge(self,stage,payload):
        scope=_SCOPE.get()
        if scope is None:raise KnowledgeLiveError('SIMULATION_SCOPE_REQUIRED')
        with simulation_scope(SimulationScope(scope.case_id,scope.tier,scope.turn_id,stage,scope.qwen_limit,scope.embedding_limit)):
            return await self.adapter.knowledge(stage,payload)
    async def scoped(self,operation,function,*args,**kwargs):
        scope=_SCOPE.get()
        if scope is None:raise KnowledgeLiveError('SIMULATION_SCOPE_REQUIRED')
        with simulation_scope(SimulationScope(scope.case_id,scope.tier,scope.turn_id,operation,scope.qwen_limit,scope.embedding_limit)):
            return await function(*args,**kwargs)
    async def plan(self,*args,**kwargs):return await self.scoped('business_plan',self.adapter.plan,*args,**kwargs)
    async def invoke(self,*args,**kwargs):return await self.scoped('business_draft',self.adapter.invoke,*args,**kwargs)
    async def check_evidence(self,*args,**kwargs):return await self.scoped('faq_verify',self.adapter.check_evidence,*args,**kwargs)
    async def aclose(self):await self.client.aclose()


class PreparedEmbeddings:
    """Exercise existing DashScope document/query adapters; default-off and explicitly Fake transport only."""
    def __init__(self,journal,transport,*,supplier_token_count,enabled=False):
        from after_sales_agent.rag.faq.sync import DashScopeDocumentEmbedder
        from after_sales_agent.rag import DashScopeQueryEmbedder
        guarded=PreparedTransport(journal,transport,supplier_token_count=supplier_token_count,enabled=enabled)
        def factory(**kwargs):return httpx.AsyncClient(transport=guarded,follow_redirects=False,trust_env=False,**kwargs)
        common=dict(client_factory=factory,api_key='synthetic-offline-only',model='text-embedding-v4',dimension=1024,url=EMBEDDING_URL)
        self.documents=DashScopeDocumentEmbedder(**common,batch_size=1)
        self.queries=DashScopeQueryEmbedder(**common)
    async def scoped(self,operation,function,value):
        scope=_SCOPE.get()
        if scope is None:raise KnowledgeLiveError('SIMULATION_SCOPE_REQUIRED')
        with simulation_scope(SimulationScope(scope.case_id,scope.tier,scope.turn_id,operation,scope.qwen_limit,scope.embedding_limit)):
            return await function(value)
    async def embed_documents(self,texts):
        vectors=[]
        for text in texts:vectors.extend(await self.scoped('document',self.documents.embed_documents,[text]))
        return vectors
    async def embed_query(self,text):return await self.scoped('query',self.queries.embed_query,text)


class PreparedSyncVectors:
    """Offline-only bridge for bounded index/query worker threads; never run blocking work on the event loop."""
    def __init__(self,embeddings,*,document=False):self.embeddings,self.document=embeddings,document
    def embed(self,texts):
        import asyncio
        async def run():
            if self.document:return await self.embeddings.embed_documents(texts)
            return [await self.embeddings.embed_query(text) for text in texts]
        try:asyncio.get_running_loop()
        except RuntimeError:return asyncio.run(run())
        raise KnowledgeLiveError('KNOWLEDGE_WORKER_THREAD_REQUIRED')


def planned_targets(batch):
    """Describe isolated future real targets only; never create them or reinterpret a Fake fingerprint."""
    import re
    if not re.fullmatch(r'[a-z0-9_]{6,64}',batch):raise KnowledgeLiveError('KNOWLEDGE_TARGET_INVALID')
    collection='knowledge_k5_live_'+batch
    faq='knowledge_k5_live_faq_'+batch
    return {'document_collection':collection,'faq_collection':faq,
            'document_fingerprint':'knowledge-v1|parser-v1|split-c104-v1|text-embedding-v4|1024|cosine|'+collection+'|lexical-v1',
            'faq_fingerprint':'text-embedding-v4|1024|cosine|faq-v1|'+faq,'created':False}


def parse_knowledge_key(text):
    """Pure parser prepared for a future gated reader; never source dotenv, expand variables, or inspect other fields."""
    import re
    found=[]
    for line in text.splitlines():
        match=re.fullmatch(r'\s*(?:export\s+)?DASHSCOPE_API_KEY\s*=\s*(.*?)\s*',line)
        if not match:continue
        value=match.group(1)
        if len(value)>=2 and value[0]==value[-1] and value[0] in ('\"',"'"):value=value[1:-1]
        if not re.fullmatch(r'[A-Za-z0-9._~-]{8,512}',value):raise KnowledgeLiveError('KNOWLEDGE_KEY_FORMAT')
        found.append(value)
    if len(found)!=1:raise KnowledgeLiveError('KNOWLEDGE_KEY_FORMAT')
    return found[0]
