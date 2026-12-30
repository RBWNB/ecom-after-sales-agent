"""K2 derived-index construction. Only explicit, isolated Fake mode is available in this delivery."""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
from pathlib import Path
import uuid

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from after_sales_agent.rag.documents.encoding import load_local_encoding
from after_sales_agent.rag.documents.lexical import build_lexical_index
from after_sales_agent.rag.documents.split import split_snapshot, chunk_manifest
from after_sales_agent.rag.faq.sync import blocking_write
from after_sales_agent.rag.chroma_client import open_chroma
from after_sales_agent.service_auth import java_client, internal_token

SPLIT_VERSION = 'split-c104-v1'


class IndexRequest(BaseModel):
    """A Java claim identity; never accept source bodies, filesystem paths or alternate endpoints."""
    model_config = ConfigDict(extra='forbid')
    version_id: str = Field(pattern=r'^[a-f0-9-]{36}$')
    lease_token: str = Field(pattern=r'^[a-f0-9-]{36}$')
    fingerprint: str = Field(min_length=1,max_length=512)
    action: str = Field(pattern='^(PREPARE|BUILD|DELETE)$')


class FakeKnowledgeEmbedder:
    """Deterministic test vectors only, with no provider access or fabricated model-call logs."""
    def embed(self, texts):
        result=[]
        for text in texts:
            seed=hashlib.sha256(text.encode()).digest()
            vector=[(seed[i % len(seed)]-127.5)/127.5 for i in range(1024)]
            norm=math.sqrt(sum(x*x for x in vector))
            result.append([x/norm for x in vector])
        return result


class KnowledgeIndexBuilder:
    """Serialize version writes through actual thread completion; recheck Java before and after mutation."""
    def __init__(self, root, collection, authority, encoding_path, *, embedder=None, fault=None, target=None):
        if target is not None:
            from after_sales_agent.evaluation.knowledge_paid_transport import PaidKnowledgeTarget
            from after_sales_agent.rag.shop_rag import StoreLiveTarget
            if not isinstance(target,(PaidKnowledgeTarget,StoreLiveTarget)) or collection!=target.collection:raise ValueError('KNOWLEDGE_PAID_TARGET_REQUIRED')
            target.verify()
        if target is None and (not collection.startswith('knowledge_k2_verify_') or not all(c.isalnum() or c=='_' for c in collection)):
            raise ValueError('KNOWLEDGE_FAKE_TARGET_REQUIRED')
        self.target=target
        self.root=Path(root)
        self.collection=collection
        self.authority=authority
        self.encoding_path=encoding_path
        self.embedder=embedder or FakeKnowledgeEmbedder()
        self.fault=fault or (lambda stage: None)
        self.locks={}
        self.capacity=asyncio.Semaphore(2)
        self.fingerprint=target.fingerprint if target is not None else f'knowledge-v1|parser-v1|{SPLIT_VERSION}|fake-knowledge-v1|1024|cosine|{collection}|lexical-v1'

    async def checked(self, request):
        if self.target is not None:self.target.verify()
        source=await self.authority(request.version_id, 'DELETE' if request.action=='DELETE' else 'INDEX')
        if (request.fingerprint!=self.fingerprint or source['fingerprint']!=request.fingerprint
                or source['lease_token']!=request.lease_token or source['task_state']!='RUNNING'):
            raise ValueError('KNOWLEDGE_INDEX_TARGET_CHANGED')
        if request.action!='DELETE' and (source['deleted'] or source['state']!='INDEXING' or not source['confirmed']):
            raise ValueError('KNOWLEDGE_SOURCE_INELIGIBLE')
        if request.action=='DELETE' and not (source['deleted'] or source['state']=='RETIRED'):
            raise ValueError('KNOWLEDGE_DELETE_NOT_AUTHORIZED')
        return source

    def _vectors(self):
        collection=open_chroma(str(self.root/'chroma')).get_or_create_collection(self.collection,
            metadata={'hnsw:space':'cosine','index_fingerprint':self.fingerprint,'test_only':self.target is None or self.target.ledger.test_only})
        if (collection.metadata.get('index_fingerprint')!=self.fingerprint or self.target is not None
                and bool(collection.metadata.get('test_only',False))!=self.target.ledger.test_only):
            raise ValueError('KNOWLEDGE_INDEX_CONFIG_MISMATCH')
        return collection

    async def run(self, request):
        async with self.capacity, self.locks.setdefault(request.version_id,asyncio.Lock()):
            source=await self.checked(request)
            if request.action=='PREPARE':
                def prepare():
                    encoding=load_local_encoding(self.encoding_path)
                    rows=split_snapshot(request.version_id,source['snapshot'],encoding)
                    return {'chunks':rows,'manifest_hash':chunk_manifest(rows)['manifest_hash']}
                return await blocking_write(prepare)
            await self.checked(request)
            if request.action=='DELETE':
                def remove():
                    collection=self._vectors()
                    collection.delete(where={'version_id':request.version_id})
                    path=self.root/'lexical'/f'{request.version_id}.json'
                    path.unlink(missing_ok=True)
                    if collection.get(where={'version_id':request.version_id})['ids'] or path.exists():
                        raise ValueError('KNOWLEDGE_DELETE_INCOMPLETE')
                await blocking_write(remove)
                await self.checked(request)
                return {'version_id':request.version_id,'fingerprint':self.fingerprint,'deleted':True}
            chunks=source['chunks']
            manifest=chunk_manifest(chunks)['manifest_hash']
            if manifest!=source['manifest_hash']:
                raise ValueError('KNOWLEDGE_MANIFEST_MISMATCH')
            children=[row for row in chunks if row['parent_id'] is not None]
            expected=sorted([{'chunk_id':row['chunk_id'],'text_hash':row['text_hash']} for row in children],key=lambda x:x['chunk_id'])
            # 重建跨代重新嵌入，同代租约重试可复用已核验的向量。
            generation=source.get('index_generation',0)
            def build():
                collection=self._vectors()
                existing=collection.get(where={'version_id':request.version_id},include=['metadatas','embeddings'])
                found={identifier:(metadata,vector) for identifier,metadata,vector in zip(existing['ids'],existing['metadatas'],existing['embeddings'])}
                for row in children:
                    old=found.get(row['chunk_id'])
                    if (old and old[0].get('index_generation',0)==generation and old[0].get('text_hash')==row['text_hash'] and old[0].get('manifest_hash')==manifest
                            and old[0].get('index_fingerprint')==self.fingerprint and len(old[1])==1024
                            and all(math.isfinite(float(v)) for v in old[1])):
                        continue
                    vectors=self.embedder.embed([row['text']])
                    collection.upsert(ids=[row['chunk_id']],embeddings=vectors,
                        metadatas=[{'version_id':request.version_id,'parent_id':row['parent_id'],
                            'index_generation':generation,'text_hash':row['text_hash'],'manifest_hash':manifest,'index_fingerprint':self.fingerprint}])
                    self.fault('vector_written')
                extras=set(existing['ids'])-{x['chunk_id'] for x in expected}
                if extras: collection.delete(ids=sorted(extras))
                self.fault('before_lexical')
                lexical=build_lexical_index(children)
                path=self.root/'lexical'/f'{request.version_id}.json'
                path.parent.mkdir(parents=True,exist_ok=True)
                temp=path.with_suffix('.'+uuid.uuid4().hex+'.tmp')
                try:
                    temp.write_text(json.dumps({'fingerprint':self.fingerprint,'source_manifest':manifest,'index':lexical},ensure_ascii=False),encoding='utf-8')
                    os.replace(temp,path)
                finally: temp.unlink(missing_ok=True)
                self.fault('after_lexical')
                actual=collection.get(where={'version_id':request.version_id},include=['metadatas','embeddings'])
                actual_pairs=[]
                for identifier,metadata,vector in zip(actual['ids'],actual['metadatas'],actual['embeddings']):
                    if (metadata.get('index_generation',0)!=generation or metadata.get('manifest_hash')!=manifest or metadata.get('index_fingerprint')!=self.fingerprint
                            or len(vector)!=1024 or not all(math.isfinite(float(v)) for v in vector)):
                        raise ValueError('KNOWLEDGE_VECTOR_MANIFEST_INVALID')
                    actual_pairs.append({'chunk_id':identifier,'text_hash':metadata['text_hash']})
                actual_pairs.sort(key=lambda x:x['chunk_id'])
                saved=json.loads(path.read_text(encoding='utf-8'))
                if (actual_pairs!=expected or saved['source_manifest']!=manifest or saved['fingerprint']!=self.fingerprint
                        or saved['index']!=lexical or lexical['sources']!=expected):
                    raise ValueError('KNOWLEDGE_DUAL_MANIFEST_MISMATCH')
                return {'version_id':request.version_id,'fingerprint':self.fingerprint,'manifest_hash':manifest,
                    'index_generation':generation,'snapshot_hash':source['snapshot_hash'],'vector_sources':actual_pairs,'lexical_sources':lexical['sources']}
            receipt=await blocking_write(build)
            await self.checked(request)
            return receipt


router=APIRouter()
_builder=None


async def authority(version, kind):
    async with java_client(base_url=os.getenv('JAVA_BUSINESS_API','http://127.0.0.1:8080'),timeout=10) as client:
        response=await client.get(f'/internal/knowledge/versions/{version}/index-target',params={'kind':kind})
        response.raise_for_status()
        return response.json()


@router.post('/internal/admin/knowledge/index')
async def index_source(request: IndexRequest, http_request: Request):
    global _builder
    live_target=getattr(_builder,'target',None)
    from after_sales_agent.rag.shop_rag import StoreLiveTarget
    store_mode=os.getenv('KNOWLEDGE_INDEX_MODE')=='store-live' and os.getenv('AFTER_SALES_CUSTOMER_ORDERS_ENABLED')=='true'
    live=live_target is not None and live_target.verify()
    if (os.getenv('KNOWLEDGE_ENABLED','false')!='true' or internal_token() is None
            or os.getenv('KNOWLEDGE_INDEX_MODE','disabled')!=('store-live' if store_mode else 'c112' if live else 'fake')):
        raise HTTPException(404,'KNOWLEDGE_INDEX_DISABLED')
    try:
        gate = getattr(http_request.app.state, "shop_budget", None)
        if gate is not None:
            from after_sales_agent.telemetry.call_logging import call_context
            target = http_request.app.state.knowledge.target
            if not store_mode or target.gate is not gate or request.action == "DELETE":
                gate.deny()
            builder = http_request.app.state.shop_index_builder
            with call_context(turn_id=request.version_id):
                return await builder.run(request)
        if _builder is None:
            store_target=StoreLiveTarget() if store_mode else None
            _builder=KnowledgeIndexBuilder(os.environ['KNOWLEDGE_INDEX_PATH'],os.environ['KNOWLEDGE_INDEX_COLLECTION'],
                authority,os.environ['KNOWLEDGE_TOKENIZER_PATH'],embedder=store_target,target=store_target)
        return await _builder.run(request)
    except RuntimeError as exc:
        if str(exc) == 'STORE_RAG_USAGE_UNKNOWN':
            raise HTTPException(424, 'INDEX_USAGE_UNKNOWN') from None
        if str(exc) == 'STORE_RAG_BUDGET_UNAVAILABLE':
            raise HTTPException(429, 'INDEX_BUDGET_EXHAUSTED') from None
        raise HTTPException(503, 'KNOWLEDGE_INDEX_CONFIRMATION_PENDING') from None
    except ValueError:
        raise HTTPException(409,'KNOWLEDGE_INDEX_REJECTED') from None
    except Exception:
        raise HTTPException(503,'KNOWLEDGE_INDEX_CONFIRMATION_PENDING') from None
