"""K3 read-only single-round retrieval. Source existence is not semantic answer verification."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, nullcontext
from contextvars import ContextVar
from collections import Counter
import hashlib
import math
import os
from pathlib import Path
import re
import time
import unicodedata

from after_sales_agent.rag.chroma_client import open_chroma
from after_sales_agent.rag.documents.encoding import load_local_encoding
from after_sales_agent.rag.documents.index import FakeKnowledgeEmbedder
from after_sales_agent.rag.documents.lexical import lexical_tokens
from .lexical_cache import LexicalCache
from after_sales_agent.rag.faq.contracts import FAQSource, JavaFAQAuthority, citation_reference
from after_sales_agent.service_auth import java_client

shop_order = ContextVar('knowledge_shop_order', default=None)

REFERENCE_FIELDS=('document_id','version_id','chunk_id','hash','index_fingerprint','manifest_hash')
CARD_FIELDS=('source_type','document_id','version_id','chunk_id','hash','title','locator','quote','synthetic',
             'doc_id','version','source','content_version','content_hash','index_fingerprint')


def public_card(value):
    """Allow only observable, code-bound source identifiers and bounded contiguous quotations."""
    return {key:value[key] for key in CARD_FIELDS if key in value}


def rrf(lanes, limit=60):
    """Admit only already-validated records; deduplicate within each lane before rank fusion."""
    scores,records={},{}
    for lane in lanes:
        seen=set();rank=0
        for row in lane:
            key=(row['source_type'],row['document_id'],row['version_id'],row['chunk_id'])
            if key in seen: continue
            seen.add(key);rank+=1
            records[key]=row;scores[key]=scores.get(key,0)+1/(60+rank)
    return [records[key] for key in sorted(scores,key=lambda k:(-scores[k],k))[:limit]]


_MODEL_CODE = re.compile(r"(?<![a-z0-9_.-])[a-z]+[a-z0-9_.-]*[0-9][a-z0-9_.-]*(?![a-z0-9_.-])")


def shop_candidates(catalog, entities):
    """两路检索共用 Java 目录中的适用范围，保留通用文档，返回前仍由 Java 复核。"""
    products, materials = set(entities["products"]), set(entities["materials"])

    def applicable(item):
        meta = item["metadata"]
        own, refs = meta["product_refs"], meta["material_refs"]
        if own:
            return not products.isdisjoint(own) and (
                not materials or not refs or not materials.isdisjoint(refs))
        return not refs or not materials.isdisjoint(refs)

    return {**catalog, "items": [item for item in catalog["items"] if applicable(item)]}


def _shop_products(query, catalog, products, materials, aliases):
    """只用 Java 本轮返回的店铺商品与订单快照。冲突时不将候选并集用于检索。"""
    order = catalog.get('order_product')
    current = order['product_id'] if order else None
    names = {}
    for item in [*catalog['shop_products'], *([order] if order else [])]:
        products.add(item['product_id'])
        names.setdefault(item['name'], set()).add(item['product_id'])
        # 型号由当前店铺的权威商品名提取，重名保留所有候选。全称仍优先。
        normalized = unicodedata.normalize("NFKC", item["name"]).casefold()
        for code in _MODEL_CODE.findall(normalized):
            names.setdefault(code, set()).add(item["product_id"])
            compact = "".join(normalized.split())
            if compact.endswith(code):
                names.setdefault(compact, set()).add(item["product_id"])
    for alias, ids in aliases.items():
        names.setdefault(alias, set()).update(ids)

    text = unicodedata.normalize('NFKC', query).casefold()
    compact_text = "".join(text.split())
    def matches(value):
        value = unicodedata.normalize('NFKC', value).casefold()
        if "".join(value.split()) not in compact_text:
            return []
        pattern = r'\s*'.join(map(re.escape, value.split()))
        if not pattern:
            return []
        left = r'(?<![a-z0-9_.-])' if value[0].isascii() else ''
        right = r'(?![a-z0-9_.-])' if value[-1].isascii() else ''
        return [m.span() for m in re.finditer(left + pattern + right, text)]

    explicit = {pid for pid in products if matches(pid)}
    chosen = {mid for mid in materials if matches(mid)}
    # 全称可能包含另一个商品的短名，优先保留最长的完整命中。
    hits = [(span, ids) for name, ids in names.items() if ids for span in matches(name)]
    groups = [ids for (a, b), ids in hits
              if not any(c <= a and b <= d and (a, b) != (c, d) for (c, d), _ in hits)]
    candidates = set.intersection(*groups) if groups else set()
    if explicit:
        candidates = explicit & candidates if groups else explicit
    # 型号可属于已识别的商品全称，其他未知编号不能触发订单兜底。
    codes = _MODEL_CODE.finditer(text)
    known = {v.casefold() for v in products | materials}
    unknown = any(m.group() not in known and not any(a <= m.start() and m.end() <= b
                  for (a, b), _ in hits) for m in codes)
    conflict = (unknown or len(explicit) > 1 or (bool(groups) and len(candidates) != 1)
                or (current and candidates and current not in candidates))
    if conflict:
        return set(), chosen, True, True
    mentioned = bool(candidates or chosen)
    if not candidates and current and not chosen:
        candidates = {current}
    return candidates, chosen, False, mentioned


def resolve_entities(query,catalog,previous=None):
    """Resolve explicit references and verified order context without vector-based identity guesses."""
    products,materials=set(),set();aliases={}
    for item in catalog['items']:
        meta=item['metadata'];products.update(meta['product_refs']);materials.update(meta['material_refs'])
        for alias in meta['aliases']:
            aliases.setdefault(alias,set()).update(meta['product_refs'])
    terms=[*catalog.get('intent_terms',[]),*catalog.get('synonyms',{}),
           *(word for words in catalog.get('synonyms',{}).values() for word in words)]
    if 'shop_products' in catalog:
        selected, chosen, conflict, known = _shop_products(query, catalog, products, materials, aliases)
        intended = known or any(term.casefold() in query.casefold() for term in terms if term)
        question = ''
        if conflict:
            question = '商品信息有冲突或无法唯一识别，请核对当前订单并提供商品编号。'
        elif not selected and not chosen and re.search(r'这[件款个种]|那[件款个种]|它', query):
            question = '请提供要查询的具体商品或材料编号，或能唯一识别它的名称。'
        return dict(intended=intended, products=sorted(selected), materials=sorted(chosen), question=question)
    def mentioned(value):
        return bool(re.search(r'(?<![A-Za-z0-9_.-])'+re.escape(value)+r'(?![A-Za-z0-9_.-])',query,re.I))
    selected={p for p in products if mentioned(p)};chosen_materials={m for m in materials if mentioned(m)}
    ambiguous=False
    for alias,ids in aliases.items():
        if mentioned(alias):
            candidates=ids & selected if selected else ids
            if len(candidates)>1: ambiguous=True
            elif candidates: selected.update(candidates)
    known=bool(selected or chosen_materials or any(mentioned(a) for a in aliases))
    intended=known or any(term.casefold() in query.casefold() for term in terms if term)
    known_codes={p.casefold() for p in products|materials}
    unknown_codes={m.group().casefold() for m in re.finditer(r'(?<![A-Za-z0-9_.-])[A-Za-z]+[A-Za-z0-9_.-]*\d[A-Za-z0-9_.-]*(?![A-Za-z0-9_.-])',query)}-known_codes
    # Pronouns cannot be resolved from catalogue cardinality: it is not a complete transaction product catalogue.
    pronoun=bool(re.search(r'这(?:件|款|个|种)|那(?:件|款|个|种)|它|上面(?:的)?',query))
    if pronoun and not selected and not chosen_materials and not ambiguous and not unknown_codes:
        prior=previous or {}
        if len(prior.get('products',[]))==1 and prior['products'][0] in products:
            selected.update(prior['products']);intended=True
        elif not prior.get('products') and len(prior.get('materials',[]))==1 and prior['materials'][0] in materials:
            chosen_materials.update(prior['materials']);intended=True
    question=''
    if intended and (ambiguous or unknown_codes or pronoun and not selected and not chosen_materials):
        question='请提供要查询的具体商品或材料编号，或能唯一识别它的名称。'
    return {'intended':intended,'products':sorted(selected),'materials':sorted(chosen_materials),'question':question}


def expanded_query(query,catalog):
    values=[query]
    for term,alternates in catalog.get('synonyms',{}).items():
        if any(word.casefold() in query.casefold() for word in [term,*alternates]):
            values.extend([term,*alternates])
    return ' '.join(dict.fromkeys(values))[:4000]


_shop_connection = ContextVar("knowledge_shop_connection", default=None)


@asynccontextmanager
async def shop_connection(authority):
    """单轮复用本订单的 Java 连接。跨订单、跨实例及普通知识库不共享客户端。"""
    scope = shop_order.get()
    if not scope or not isinstance(authority, JavaKnowledgeAuthority):
        yield
        return
    async with authority.client() as client:
        token = _shop_connection.set((authority, scope, client))
        try:
            yield
        finally:
            _shop_connection.reset(token)


class JavaKnowledgeAuthority:
    """Read and validate sources only via authenticated Java HTTP; scope never comes from the browser."""
    def __init__(self,transport=None): self.transport=transport

    def client(self):
        return java_client(base_url=os.getenv("JAVA_BUSINESS_API", "http://127.0.0.1:8080"),
                           timeout=10, transport=self.transport)

    async def request(self, method, path, **kwargs):
        scope = shop_order.get()
        active = _shop_connection.get()
        reuse = active and active[0] is self and active[1] == scope
        async with (nullcontext(active[2]) if reuse else self.client()) as client:
            headers = {"X-Knowledge-Owner": scope[0], "X-Knowledge-Order": scope[1]} if scope else {}
            response = await client.request(method, "/internal/knowledge/" + path, headers=headers, **kwargs)
            response.raise_for_status()
            return response.json()

    async def catalog(self): return await self.request('GET','catalog')
    async def validate(self,refs,entities,expand=False):
        result=await self.request('POST','validate',json={'candidates':refs,'products':entities['products'],'materials':entities['materials'],'expand':expand})
        if not isinstance(result.get('items'),list): raise ValueError('KNOWLEDGE_AUTHORITY_INVALID')
        return result['items']


class OfflineFAQEmbedder:
    """Explicit isolated Fake query/document vectors, with no provider or model-call logs."""
    async def embed_query(self,text): return FakeKnowledgeEmbedder().embed([text])[0]
    async def embed_documents(self,texts): return FakeKnowledgeEmbedder().embed(texts)


def configure_offline_faq(retriever):
    """The K3 Fake runtime cannot accidentally use a real or historical FAQ target."""
    if (retriever.config.model!='fake-knowledge-v1' or retriever.config.dimension!=1024
            or not retriever.config.collection.startswith(('knowledge_k3_verify_faq_','knowledge_k4_verify_faq_','knowledge_k5_verify_faq_')) or retriever.chroma_url):
        raise ValueError('KNOWLEDGE_FAKE_FAQ_TARGET_REQUIRED')
    retriever.embedder=OfflineFAQEmbedder()
    return retriever


class KnowledgeRetriever:
    """Bounded local derived-index reads, Java admission before RRF, and final source/quote revalidation."""
    def __init__(self,root,collection,vocabulary,faq,*,authority=None,encoding=None,max_tokens=6000,embedder=None,target=None):
        if target is not None:
            from after_sales_agent.evaluation.knowledge_paid_transport import PaidKnowledgeTarget
            from after_sales_agent.rag.shop_rag import StoreLiveTarget
            if not isinstance(target,(PaidKnowledgeTarget,StoreLiveTarget)) or collection!=target.collection:raise ValueError('KNOWLEDGE_PAID_TARGET_REQUIRED')
            target.verify()
        if target is None and not collection.startswith('knowledge_k2_verify_') or not 1<=max_tokens<=6000:
            raise ValueError('KNOWLEDGE_FAKE_TARGET_REQUIRED')
        self.target=target
        self.root=Path(root);self.collection=collection;self.faq=faq
        self.authority=authority or JavaKnowledgeAuthority()
        self.encoding=encoding or load_local_encoding(vocabulary)
        self.max_tokens=max_tokens;self.embedder=embedder or FakeKnowledgeEmbedder()
        self.fingerprint=target.fingerprint if target is not None else f'knowledge-v1|parser-v1|split-c104-v1|fake-knowledge-v1|1024|cosine|{collection}|lexical-v1'
        self.capacity=asyncio.Semaphore(2)
        self.lexical_cache = LexicalCache()

    def vectors(self,query,catalog,vector=None):
        if not catalog['items']: return []
        collection=open_chroma(str(self.root/'chroma')).get_collection(self.collection,embedding_function=None)
        if (collection.metadata.get('index_fingerprint')!=self.fingerprint or self.target is not None and bool(collection.metadata.get('test_only',False))!=self.target.ledger.test_only): raise ValueError('KNOWLEDGE_INDEX_TARGET_CHANGED')
        versions={x['version_id']:x for x in catalog['items']}
        result=collection.query(query_embeddings=[vector] if vector is not None else self.embedder.embed([query]),n_results=10,
            where={'version_id':{'$in':list(versions)}},include=['metadatas','distances'])
        refs=[]
        for identifier,meta,distance in zip(result['ids'][0],result['metadatas'][0],result['distances'][0]):
            if not isinstance(meta,dict) or meta.get('version_id') not in versions: raise ValueError('KNOWLEDGE_VECTOR_INVALID')
            source=versions[meta['version_id']]
            if meta.get('index_fingerprint')!=self.fingerprint or meta.get('manifest_hash')!=source['manifest_hash']: raise ValueError('KNOWLEDGE_VECTOR_INVALID')
            refs.append({**({'score':1-distance} if vector is not None else {}),'document_id':source['document_id'],'version_id':source['version_id'],'chunk_id':identifier,'hash':meta['text_hash'],
                         'index_fingerprint':self.fingerprint,'manifest_hash':source['manifest_hash']})
        return refs

    def lexical(self,query,catalog,faq_sources, *, stats=None):
        lengths, postings, refs = {}, {}, {}
        terms = set(lexical_tokens(query))

        def merge(sizes, index, kind, reference):
            # 全库统计决定 IDF 与平均长度，只有查询命中项需要展开引用及词频。
            if len(lengths) + len(sizes) > 50000:
                raise ValueError("KNOWLEDGE_LEXICAL_SCAN_LIMIT")
            for identifier, size in sizes.items():
                key = kind + ":" + identifier
                if key in lengths:
                    raise ValueError("KNOWLEDGE_LEXICAL_INVALID")
                lengths[key] = size
            for term in terms:
                for identifier, frequency in index.get(term, {}).items():
                    key = kind + ":" + identifier
                    if key not in refs:
                        refs[key] = reference(identifier)
                    postings.setdefault(term, {})[key] = frequency

        for source in catalog["items"]:
            path = self.root / "lexical" / f"{source['version_id']}.json"
            sizes, index, hashes = self.lexical_cache.load(path, catalog.get("scope_id"), source, self.fingerprint)
            def reference(identifier, source=source, hashes=hashes):
                return {"source_type":"document", "document_id":source["document_id"], "version_id":source["version_id"],
                        "chunk_id":identifier, "hash":hashes[identifier], "index_fingerprint":self.fingerprint,
                        "manifest_hash":source["manifest_hash"]}
            merge(sizes, index, "document", reference)
        if stats is not None:
            stats["document_chunks"] = len(lengths)
        # FAQ lexical statistics are a transient, rebuildable projection; the original faq-v1 store is never moved.
        from after_sales_agent.rag.documents.lexical import build_lexical_index
        faq_index=build_lexical_index([{'chunk_id':s.faq_id,'text':s.document(),'text_hash':hashlib.sha256(s.document().encode()).hexdigest()} for s in faq_sources])
        faq_refs={s.faq_id:{'source_type':'faq',**s.reference()} for s in faq_sources}
        merge(faq_index["lengths"], faq_index["postings"], "faq", faq_refs.__getitem__)
        scores=Counter();n=len(lengths);avg=sum(lengths.values())/n if n else 1
        for term in terms:
            rows=postings.get(term,{})
            idf=math.log(1+(n-len(rows)+.5)/(len(rows)+.5))
            for key,frequency in rows.items():
                scores[key]+=idf*frequency*2.5/(frequency+1.5*(.25+.75*lengths[key]/(avg or 1)))
        return [refs[key] for key in sorted(scores,key=lambda k:(-scores[k],k))[:10] if scores[key]>0]

    async def faq_sources(self):
        sources=[]
        for offset in range(0,1001,100):
            page=await self.faq.authority.listing(offset=offset,limit=100)
            for item in page['items']:
                if item.get('index_fingerprint')!=self.faq.config.fingerprint or item.get('sync_state')!='READY' or item.get('deleted') or not item.get('active'): continue
                source=FAQSource.checked(item,expected_fingerprint=self.faq.config.fingerprint)
                sources.append(source)
            if page.get('next_offset') is None: return sources
        raise ValueError('KNOWLEDGE_FAQ_CATALOG_LIMIT')

    async def admit(self,refs,entities):
        docs=[{k:r[k] for k in REFERENCE_FIELDS} for r in refs if r.get('source_type','document')=='document']
        faqs=[r for r in refs if r.get('source_type')=='faq']
        checked={}
        if docs:
            for row in await self.authority.validate(docs,entities):
                ref={k:row[k] for k in REFERENCE_FIELDS}
                if ref not in docs or hashlib.sha256(row['text'].encode()).hexdigest()!=row['hash']: raise ValueError('KNOWLEDGE_AUTHORITY_MISMATCH')
                row['source_type']='document';checked[('document',row['chunk_id'])]=row
        if faqs:
            faq_refs=[{k:r[k] for k in ('faq_id','version','content_version','content_hash','index_fingerprint')} for r in faqs]
            for source in await self.faq.authority.validate(faq_refs):
                source=FAQSource.checked(source,expected_fingerprint=self.faq.config.fingerprint)
                if source.reference() not in faq_refs or not source.active or source.deleted or source.sync_state!='READY': raise ValueError('KNOWLEDGE_FAQ_MISMATCH')
                checked[('faq',source.faq_id)]={'source_type':'faq','document_id':source.faq_id,'version_id':source.version,
                    'chunk_id':source.faq_id,'hash':source.content_hash,'text':source.answer,'faq':source}
        return [checked[(r.get('source_type','document'),r.get('chunk_id',r.get('faq_id')))] for r in refs
                if (r.get('source_type','document'),r.get('chunk_id',r.get('faq_id'))) in checked]

    async def admit_shop(self, lanes, entities):
        """仅合并当前订单的两路文档。相同子块的版本或摘要冲突时拒绝整次读取。"""
        unique = {}
        for lane in lanes:
            for row in lane:
                ref = {key: row[key] for key in REFERENCE_FIELDS}
                if unique.setdefault(ref["chunk_id"], ref) != ref:
                    raise ValueError("KNOWLEDGE_AUTHORITY_MISMATCH")
        admitted = await self.admit(list(unique.values()), entities)
        checked = {r["chunk_id"]: r for r in admitted}
        return [[checked[r["chunk_id"]] for r in lane if r["chunk_id"] in checked] for lane in lanes]

    async def search(self,query,catalog,entities,*,include_context=False,evidence_allowance=None):
        from after_sales_agent.telemetry.shop_timing import counts, measure
        async with self.capacity:
            if any(s['index_fingerprint']!=self.fingerprint for s in catalog['items']): raise ValueError('KNOWLEDGE_TARGET_MISMATCH')
            if shop_order.get() and "shop_products" in catalog:
                catalog = shop_candidates(catalog, entities)
            query=expanded_query(query,catalog)
            async def vector_lane():
                if shop_order.get():
                    if self.target is not None and catalog['items']:
                        with measure("embedding"):
                            vector = await asyncio.to_thread(self.target.vector, query, 'query')
                        with measure("vector"):
                            rows = await asyncio.to_thread(self.vectors, query, catalog, vector)
                        return [{k:v for k,v in row.items() if k != 'score'} for row in rows if row['score'] > 0.50]
                    return await asyncio.to_thread(self.vectors,query,catalog)
                docs,faqs=await asyncio.gather(asyncio.to_thread(self.vectors,query,catalog),self.faq.search(query,top_k=3))
                faq_refs=[{'source_type':'faq',**citation_reference(c.model_dump())} for c in faqs]
                combined=[]
                for rank in range(max(len(docs),len(faq_refs))):
                    for lane in (docs,faq_refs):
                        if rank<len(lane): combined.append(lane[rank])
                return combined[:10]
            stats = {}
            async def lexical_lane():
                with measure("lexical"):
                    if shop_order.get():
                        return await asyncio.to_thread(self.lexical, query, catalog, [], stats=stats)
                    return await asyncio.to_thread(self.lexical, query, catalog, await self.faq_sources())
            with measure("parallel_search"):
                lanes=await asyncio.gather(vector_lane(),lexical_lane())
            # Hash-based test vectors carry no semantic signal. Require a lexical hit
            # before a storefront document can be shown to a buyer.
            if shop_order.get() and self.target is None:
                matched = {(r['version_id'], r['chunk_id']) for r in lanes[1]}
                lanes[0] = [r for r in lanes[0] if (r['version_id'], r['chunk_id']) in matched]
            with measure("admission"):
                if shop_order.get():
                    admitted = await self.admit_shop(lanes, entities)
                else:
                    admitted = await asyncio.gather(*(self.admit(lane, entities) for lane in lanes))
            fused=rrf(admitted)
            counts(vector_count=len(lanes[0]), lexical_count=len(lanes[1]), fused_count=len(fused))
            if evidence_allowance is not None: fused=evidence_allowance.admit(fused)
            # Fetch parents only for children admitted by Java. Fixed refs prohibit version switching mid-round.
            doc_refs=[{key:r[key] for key in REFERENCE_FIELDS} for r in fused if r['source_type']=='document']
            with measure("parents"):
                expanded={r['chunk_id']:r for r in await self.authority.validate(doc_refs,entities,True)} if doc_refs else {}
            used=0;seen=set();selected=[];omitted=False
            for row in fused:
                if row['source_type']=='faq': target=row;key=('faq',row['chunk_id'])
                else:
                    current=expanded.get(row['chunk_id'])
                    if current is None:
                        if include_context and shop_order.get():
                            raise ValueError("KNOWLEDGE_FINAL_VALIDATION_FAILED")
                        continue
                    if current.get("parent_omitted") and include_context and shop_order.get():
                        omitted = True
                        continue
                    target=current.get('parent',current);key=('document',target['chunk_id'])
                    if 'parent' in current and target['chunk_id']!=row['parent_id']: raise ValueError('KNOWLEDGE_PARENT_BINDING_MISMATCH')
                    if target.get('hash')!=hashlib.sha256(target['text'].encode()).hexdigest(): raise ValueError('KNOWLEDGE_PARENT_HASH_MISMATCH')
                if key in seen: continue
                seen.add(key);tokens=len(self.encoding.encode_ordinary(target['text']))
                if used+tokens>self.max_tokens: omitted=True;continue
                if evidence_allowance is not None and not evidence_allowance.take((row['source_type'],row['document_id'],row['version_id'],target['chunk_id']),target['text']):
                    omitted=True;continue
                used+=tokens
                start=(row['metadata']['start'] if row['source_type']=='document' and target['chunk_id']!=row['chunk_id'] else 0)
                quote=target['text'][start:start+240]
                if not quote: raise ValueError('KNOWLEDGE_QUOTE_INVALID')
                if row['source_type']=='faq':
                    s=row['faq'];card={'source_type':'faq','document_id':s.faq_id,'version_id':s.version,'chunk_id':s.faq_id,'hash':s.content_hash,
                        'title':s.title,'locator':{},'quote':quote,'synthetic':s.synthetic,**s.metadata(),'version':s.version,'source':s.source_location}
                else:
                    meta=row['source_metadata'];card={**{k:row[k] for k in REFERENCE_FIELDS},'chunk_id':target['chunk_id'],'hash':target['hash'],
                        'source_type':'document','title':meta['title'],'locator':target['locator'],'quote':quote,'synthetic':meta['synthetic'],
                        'doc_id':target['chunk_id'],'version':row['version_id'],'source':locator_label(target['locator'])}
                selected.append({'card':public_card(card),'reference':row,'target':target['chunk_id'],
                    **({'context':{'text':target['text'],'hash':target.get('hash',row['hash']),
                        'metadata':({'title':row['faq'].title,'questions':row['faq'].questions,'tags':row['faq'].tags} if row['source_type']=='faq' else row.get('source_metadata',{})),'locator':target.get('locator',{}),
                        'start':start}} if include_context else {})})
            with measure("search_validation"):
                if not await self.revalidate(selected,entities): raise ValueError('KNOWLEDGE_FINAL_VALIDATION_FAILED')
            return {'sources':[s['card'] for s in selected],'tokens':used,'omitted':omitted,'candidate_count':len(fused),
                    **({'contexts':selected, **stats} if include_context else {})}

    async def revalidate(self,selected,entities):
        docs=[s for s in selected if s['card']['source_type']=='document'];faqs=[s for s in selected if s['card']['source_type']=='faq']
        if docs:
            # 多项结论可能引用同一子块。Java 要求请求内标识唯一，返回后仍逐条检查原文。
            refs = []
            for item in docs:
                ref = {k: item["reference"][k] for k in REFERENCE_FIELDS}
                if ref not in refs:
                    refs.append(ref)
            checked={r['chunk_id']:r for r in await self.authority.validate(refs,entities,True)}
            for item in docs:
                source=checked.get(item['reference']['chunk_id'])
                if source is None: return False
                target=source.get('parent',source)
                if target['chunk_id']!=item['card']['chunk_id'] or target['hash']!=item['card']['hash'] or item['card']['quote'] not in target['text']: return False
        if faqs and not await self.faq.revalidate([s['card'] for s in faqs]): return False
        return True


def locator_label(locator):
    labels={'page':'页','paragraph':'段','table':'表','row':'行'}
    return ' / '.join(f'{labels[k]} {v}' for k,v in locator.items() if k in labels)


def create_knowledge_retriever(faq, *, gate=None):
    if os.getenv('KNOWLEDGE_SEARCH_ENABLED','false')!='true': return None
    if os.getenv('KNOWLEDGE_QUERY_MODE')=='store-live' and os.getenv('AFTER_SALES_CUSTOMER_ORDERS_ENABLED')=='true' and os.getenv('AFTER_SALES_AUTH_MODE')=='sa-token':
        from after_sales_agent.rag.shop_rag import StoreLiveTarget
        target=StoreLiveTarget(gate=gate) if gate else StoreLiveTarget()
        return KnowledgeRetriever(os.environ['KNOWLEDGE_INDEX_PATH'],target.collection,os.environ['KNOWLEDGE_TOKENIZER_PATH'],faq,target=target,embedder=target)
    if os.getenv('KNOWLEDGE_QUERY_MODE')!='fake' or os.getenv('AFTER_SALES_AUTH_MODE')!='sa-token':
        raise ValueError('KNOWLEDGE_FAKE_SEARCH_REQUIRED')
    return KnowledgeRetriever(os.environ['KNOWLEDGE_INDEX_PATH'],os.environ['KNOWLEDGE_INDEX_COLLECTION'],
        os.environ['KNOWLEDGE_TOKENIZER_PATH'],faq,max_tokens=int(os.getenv('KNOWLEDGE_EVIDENCE_TOKENS','6000')))
