"""Read-only new K5 database/index/checkpoint reconciliation; never a provider key or business write."""
from portal_evidence_tables import evidence_tables
import asyncio
import hashlib
import json
import subprocess
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from knowledge_k5_config import ROOT,WORK,sql
from after_sales_agent.rag.chroma_client import open_chroma
from after_sales_agent.rag.documents.encoding import load_local_encoding

async def checkpoints():
    turns={};encoding=load_local_encoding(ROOT/'agent/runtime/dev/tokenizers/cl100k_base.tiktoken')
    async with AsyncSqliteSaver.from_conn_string(str(WORK/'checkpoints.sqlite')) as saver:
        for filename in ('browser-state.json','refund-state.json'):
            thread=json.loads((WORK/filename).read_text())['thread_id']
            async for item in saver.alist({'configurable':{'thread_id':thread}},limit=500):
                flow=item.checkpoint.get('channel_values',{}).get('knowledge_state') or {}
                if not flow.get('closed'):continue
                budget=flow['budget'];calls=budget.get('model_calls',{})
                assert flow['rounds']<=3 and len(flow['subquestions'])<=6 and len(budget.get('blocks',[]))<=60
                n=len(encoding.encode_ordinary(json.dumps(flow['evidence'],ensure_ascii=False,separators=(',',':')))) if flow['evidence'] else 0
                assert n<=6000 and budget.get('tokens',0)<=6000
                assert calls.get('plan',0)<=3 and calls.get('draft',0)<=1 and calls.get('verify',0)<=1
                turns[flow['turn_id']]={'status':flow['status'],'rounds':flow['rounds'],'queries':sum(q['state']=='searched' for q in flow['subquestions']),'tokens':n,'model_calls':calls,'stop_reason':flow['stop_reason']}
    return turns

tables = evidence_tables(sql)
counts={table:int(sql(f'SELECT COUNT(*) FROM {tables[table]};')) for table in ('ai_llm_call_log','refund_application','service_ticket','refund_preview')}
assert all(counts[k]==0 for k in ('ai_llm_call_log','refund_application','service_ticket'))
path=ROOT/'java-business-api/src/main/resources/db/migrations.sql'
assert path.read_bytes()==subprocess.check_output(['git','show','ec37e69:java-business-api/src/main/resources/db/migrations.sql'],cwd=ROOT)
vector=open_chroma(str(WORK/'index/chroma')).get_collection('knowledge_k2_verify_k5_c110',embedding_function=None)
expected=int(sql("SELECT COUNT(*) FROM knowledge_chunk c JOIN knowledge_document d ON d.current_version_id=c.version_id WHERE d.scope_id='knowledge-k5-browser' AND d.deleted_at IS NULL AND c.parent_id IS NOT NULL"))
assert vector.count()==expected==8
lexical=list((WORK/'index/lexical').glob('*.json'));assert len(lexical)==8
fixtures=json.loads((WORK/'fixtures.json').read_text());manifest={}
for key,source in fixtures['documents'].items():
    version=source['version_id']
    row=json.loads(sql("SELECT JSON_OBJECT('state',v.state,'file_hash',v.file_hash,'snapshot_hash',v.snapshot_hash,'snapshot',v.snapshot_json,'manifest_hash',t.manifest_hash,'fingerprint',t.target_fingerprint) FROM knowledge_version v JOIN knowledge_task t ON t.version_id=v.version_id AND t.kind='INDEX' WHERE v.version_id='"+version+"'"))
    assert row['state']=='READY'
    children=json.loads(sql("SELECT JSON_ARRAYAGG(JSON_OBJECT('chunk_id',chunk_id,'parent_id',parent_id,'hash',text_hash,'locator',locator_json,'text',text)) FROM knowledge_chunk WHERE version_id='"+version+"'"))
    assert sum(c['parent_id'] is not None for c in children)==1
    assert all(hashlib.sha256(c['text'].encode()).hexdigest()==c['hash'] for c in children)
    manifest[key]={'document_id':source['document_id'],'version_id':version,**row,'chunks':children}
faq_id=fixtures['faq']['faq_id']
faq_state=sql(f"SELECT sync_state FROM {tables['faq_document']} WHERE faq_id='"+faq_id+"'");assert faq_state.strip()=='READY'
result={'schema':1,'fake_only':True,'counts':counts,'tasks':sql("SELECT t.kind,t.state,COUNT(*) FROM knowledge_task t JOIN knowledge_version v ON t.version_id=v.version_id JOIN knowledge_document d ON d.document_id=v.document_id WHERE d.scope_id='knowledge-k5-browser' GROUP BY t.kind,t.state"),'audit':sql("SELECT operation_type,result,COUNT(*) FROM sys_operation_log GROUP BY operation_type,result"),'migrations':sql('SELECT version,checksum,success FROM flyway_schema_history ORDER BY installed_rank'),'migration_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'documents':manifest,'faq':{**fixtures['faq'],'sync_state':faq_state.strip(),'synced_revision':1,'effective':True},'turns':asyncio.run(checkpoints()),'derived':{'vectors':vector.count(),'lexical_manifests':len(lexical)}}
(WORK/'free-evidence.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
print(json.dumps({'counts':counts,'documents':8,'children_each':1,'turns':len(result['turns']),'indexes_reconciled':True}))
