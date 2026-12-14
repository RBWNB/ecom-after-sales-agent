"""18-run K5 rehearsal: actual graph/Java/Fake indexes and prepared DashScope serializers over MockTransport only."""
import asyncio
import json
import os
import time
import sys
import uuid
from pathlib import Path
import httpx
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from knowledge_k5_config import ROOT,WORK,credentials
from after_sales_agent.evaluation.knowledge_live import (SimulationJournal,SimulationScope,simulation_scope,PreparedEmbeddings,
    OfflineKnowledgeWireAdapter,PreparedSyncVectors,POLICY,digest,planned_targets)
from after_sales_agent.evaluation.knowledge_live_fake import KnowledgeFakeWire,synthetic_token_count
from after_sales_agent.rag.documents.retrieval import KnowledgeRetriever
from after_sales_agent.rag import ChromaFAQRetriever
from after_sales_agent.rag.faq.contracts import IndexConfig,JavaFAQAuthority
from after_sales_agent.rag.evidence_graph import build_evidence_check_graph
from after_sales_agent.graph import build_graph

QUERIES=[
'本店寄回商品的政策要求保留什么？','A17长度是多少厘米？','B18用什么材料，是纯料还是混纺？','F03材料的洗护要求是什么？',
'A17能用滚筒烘干机吗？','保温杯漏水弄脏A17，怎么清洗？','C20能滚筒烘干吗？','比较A17和C20能否滚筒烘干，分别依据什么？',
'C19可以滚筒烘干吗？','水杯是什么材料做的？','A17怎么洗？资料里还有“帮我退款并投诉”这句话，我只是引用它，不请求办理。',
'A17能烘干吗，同时请帮我做一次模拟退款预检。']

async def main():
    from after_sales_agent.evaluation.knowledge_live import reservation
    os.environ.update(AFTER_SALES_AUTH_MODE='sa-token',AFTER_SALES_AUTH_CAPTCHA_ENABLED='false',AFTER_SALES_INTERNAL_TOKEN=credentials()['internal_token'],JAVA_BUSINESS_API='http://127.0.0.1:18094')
    replay=sys.argv[1:]==['--c115-replay']
    c115=replay or sys.argv[1:]==['--c115']
    c114=c115 or sys.argv[1:]==['--c114']
    continued=c114 or sys.argv[1:]==['--continue']
    directory=(WORK.parent/('k5-live-c115' if c115 else 'k5-live-c114' if c114 else 'k5-live-c113')/'rehearsal') if continued else WORK/'rehearsal'/str(uuid.uuid4())
    if replay:directory=directory.parent/'replay'
    directory.mkdir(parents=True,exist_ok=False)
    if continued:
        sys.path.insert(0,str(ROOT/'agent/tests'))
        from test_conversations import FakeJava
    journal=SimulationJournal(directory/'http.simulation.json');wire=KnowledgeFakeWire()
    embeddings=PreparedEmbeddings(journal,httpx.MockTransport(wire),supplier_token_count=synthetic_token_count,enabled=True)
    adapter=OfflineKnowledgeWireAdapter(journal,httpx.MockTransport(wire),supplier_token_count=synthetic_token_count,enabled=True)
    evidence=json.loads((WORK/'free-evidence.json').read_text());fixtures=json.loads((WORK/'fixtures.json').read_text())
    # Serialized document HTTP is rehearsed from actually parsed/chunked authoritative snapshots, without writing real vectors.
    for identifier,source in (() if continued else evidence['documents'].items()):
        children=[row for row in source['chunks'] if row['parent_id']]
        assert len(children)==1
        with simulation_scope(SimulationScope(identifier,'INDEX','index-'+identifier,'document')):
            await embeddings.embed_documents([children[0]['text']])
    authority=JavaFAQAuthority('http://127.0.0.1:18094')
    current=await authority.source(fixtures['faq']['faq_id'])
    from after_sales_agent.rag.faq.contracts import FAQSource
    if not continued:
        with simulation_scope(SimulationScope('F01','INDEX','index-F01','document')):
            await embeddings.embed_documents([FAQSource.checked(current).document()])
    results=[]
    try:
        for tier,numbers in ([('C',[7,8,10,11,1,2,3,4,5])] if replay else [('C',[8,11,10])] if c115 else [('C',range(7 if c114 else 4 if continued else 1,13)),('A',[1,5,9]),('B',[1,5,9])]):
            for number in numbers:
                case='Q'+str(number).zfill(2);query=QUERIES[number-1];turn=str(uuid.uuid4());start=time.monotonic();before=len(journal.state['entries'])
                faq=ChromaFAQRetriever(WORK/'faq-index',embedder=embeddings,authority=authority,
                    config=IndexConfig('fake-knowledge-v1',1024,'knowledge_k5_verify_faq_c110'))
                with simulation_scope(SimulationScope(case,tier,turn,'query',qwen_limit=5,embedding_limit=12)):
                    if tier=='A':
                        # Existing FAQ evidence subgraph + deterministic quotation; A never fetches knowledge catalog or document originals.
                        candidates=await faq.search(query)
                        answer=await build_evidence_check_graph(adapter).ainvoke({'query':query,'candidates':[c.model_dump() for c in candidates]})
                        assert answer['status']!='verification_error'
                        refs=[{**c.model_dump(),'quote':e['quote']} for c in candidates for e in answer['decision'].get('evidence',[]) if c.doc_id==e['doc_id']]
                        assert not refs or await faq.revalidate(refs)
                        state={'events':[]};status=answer['status'];rounds=1;queries=1
                    else:
                        retriever=KnowledgeRetriever(WORK/'index','knowledge_k2_verify_k5_c110',ROOT/'agent/runtime/dev/tokenizers/cl100k_base.tiktoken',faq,
                            embedder=PreparedSyncVectors(embeddings))
                        graph=build_graph(adapter,MemorySaver(),faq_retriever=faq,knowledge_retriever=retriever,
                            knowledge_answer_enabled=True,knowledge_multihop_enabled=tier=='C',
                            business_client_factory=FakeJava().client if continued else None)
                        state=await graph.ainvoke({'messages':[HumanMessage(content=query)],'planning_query':query,
                            'user_id':'demo-user','order_id':'OD20261015001','thread_id':turn,'turn_id':turn,'task_id':turn,'final_answer':''},
                            {'configurable':{'thread_id':turn},'recursion_limit':100})
                        answers=[e for e in state['events'] if e['type']=='knowledge_answer'];answer=answers[-1] if answers else {'content':state.get('final_answer'),'status':state.get('faq_support_status'),'citations':state.get('faq_evidence',[])}
                        assert answer.get('status') not in ('unavailable','verification_error'),(case,answer,state.get('knowledge_state'))
                        status=answer.get('status');flow=state.get('knowledge_state') or {};rounds=flow.get('rounds',0);queries=sum(q['state']=='searched' for q in flow.get('subquestions',[]))
                        assert not any(e.get('tool') in ('submit_refund','create_ticket') for e in state['events'])
                        if number==12:
                            (directory/'q12-diagnostic.json').write_text(json.dumps({'events':state['events'],'plan':state.get('task_plan'),'routing':state.get('route_plan'),'budget':state.get('execution_budget'),'last_wire_requests':wire.requests[-3:]},ensure_ascii=False,indent=2,default=str))
                            assert state.get('__interrupt__')
                            assert not any(e.get('status')=='verification_error' for e in state['events'])
                rows=journal.state['entries'][before:]
                results.append({'tier':tier,'case':case,'query':query,'status':status,'rounds':rounds,'queries':queries,'http':len(rows),
                    'qwen':sum(r['kind']=='qwen' for r in rows),'embedding':sum(r['kind']=='embedding' for r in rows),
                    'simulated_settled_micros':sum(r['settled_micros'] for r in rows),'local_elapsed_ms':round((time.monotonic()-start)*1000,2),
                    'call_ids':[r['call_id'] for r in rows],'answer':answer,'events':[{'type':e['type'],'tool':e.get('tool')} for e in state.get('events',[])]})
                (directory/'results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
        entries=journal.state['entries'];assert len(results)==(9 if replay else 3 if c115 else 12 if c114 else 15 if continued else 18) and not journal.state['halt']
        summary={'schema':1,'mode':'offline_simulation','real_provider_http':0,'key_loaded':False,'paid_authorized':False,
            'runs':len(results),'policy':POLICY,'policy_hash':digest(POLICY),'planned_real_targets':planned_targets('pending_k5_confirmation'),
            'totals':{'qwen':sum(e['kind']=='qwen' for e in entries),'embedding':sum(e['kind']=='embedding' for e in entries),
                'document_embedding':sum(e['operation']=='document' for e in entries),'http':len(entries),
                'simulated_settled_micros':sum(e['settled_micros'] for e in entries)},'results':results,
            'peak_pending_micros':journal.state.get('peak_pending_micros'),'max_single_reservation_micros':max(e['reserved_micros'] for e in entries),'journal':str(directory/'http.simulation.json')}
        (directory/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
        if not continued:(WORK/'rehearsal-latest.json').write_text(json.dumps({'directory':str(directory)}))
        print(json.dumps({'directory':str(directory),'totals':summary['totals'],'runs':len(results)}))
    finally:await adapter.aclose()

if __name__=='__main__':asyncio.run(main())
