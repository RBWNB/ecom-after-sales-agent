"""C112 explicit paid Agent entry: validate corpus/authorization/new ledger, claim once, then parse only the approved Key."""
from pathlib import Path
import hashlib
import json
import os
import sys
import uvicorn

root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'agent/src'))
from after_sales_agent.evaluation.knowledge_paid_budget import KnowledgePaidLedger,FREEZE,batch_questions
from after_sales_agent.evaluation.knowledge_live import parse_knowledge_key,digest,POLICY
from after_sales_agent.evaluation.knowledge_paid_runtime import KnowledgePaidRuntime
from after_sales_agent.api import app
from fastapi import HTTPException

c115=os.getenv('KNOWLEDGE_C115_CONTINUATION')=='true'
c114=c115 or os.getenv('KNOWLEDGE_C114_CONTINUATION')=='true'
continued=c114 or os.getenv('KNOWLEDGE_C113_CONTINUATION')=='true'
parent=root/'experiments/work/knowledge/k5-live-c112'
work=parent.with_name('k5-live-c115' if c115 else 'k5-live-c114' if c114 else 'k5-live-c113') if continued else parent
authorization='C115' if c115 else 'C114' if c114 else 'C113' if continued else 'C112'
freeze=json.loads((root/'scripts/fixtures/knowledge-k5/freeze.json').read_text())
assert hashlib.sha256((root/'scripts/fixtures/knowledge-k5/corpus.json').read_bytes()).hexdigest()==freeze['corpus_sha256']
assert freeze['freeze_digest']==FREEZE and digest({k:v for k,v in freeze.items() if k!='freeze_digest'})==FREEZE
mapping=json.loads((parent/'sources.json').read_text())
assert mapping['preflight']['file_snapshot_chunk_hashes_match'] is True and mapping['preflight']['supplier_http']==0
assert len(mapping['documents'])==8 and mapping['faq']['content_hash']==freeze['sources']['F01']['content_hash']
assert '| '+authorization+' |' in (root/'docs/DECISIONS.md').read_text()
for key,item in mapping['documents'].items():assert item['file_hash']==freeze['sources'][key]['file_hash'] and item['snapshot_hash']==freeze['sources'][key]['snapshot_hash'] and len(item['children'])==1
from after_sales_agent.rag.documents.claims import KNOWLEDGE_PROMPT,KnowledgeDecision,KnowledgeDraft,KnowledgeReview
from after_sales_agent.models import SYSTEM_TEMPLATE
from after_sales_agent.tools.planning import PLAN_PROMPT
from after_sales_agent.rag.evidence import EVIDENCE_SYSTEM_PROMPT
for label,value in {'knowledge':KNOWLEDGE_PROMPT,'business_plan':PLAN_PROMPT,'business_answer':SYSTEM_TEMPLATE,'faq_verify':EVIDENCE_SYSTEM_PROMPT,'knowledge_schemas':[KnowledgeDecision.model_json_schema(),KnowledgeDraft.model_json_schema(),KnowledgeReview.model_json_schema()]}.items():assert digest(value)==freeze['prompt_hashes'][label]
# Pin C112 implementation separately: the original 065e6bd preparation/freeze is kept intact as lineage.
implementation={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (root/'agent/src/after_sales_agent').rglob('*.py')}
(work/'implementation.json').write_text(json.dumps({'authorization':authorization,'freeze':FREEZE,'policy_hash':digest(POLICY),'files':implementation},indent=2))
expected_env={'KNOWLEDGE_LIVE_ENABLED':'true','KNOWLEDGE_QUERY_MODE':'c112','KNOWLEDGE_INDEX_MODE':'c112','KNOWLEDGE_INDEX_COLLECTION':'knowledge_k5_live_c112','FAQ_COLLECTION_NAME':'knowledge_k5_live_faq_c112','FAQ_EMBEDDING_MODEL':'text-embedding-v4','AI_CALL_LOG_ENABLED':'true','JAVA_BUSINESS_API':'http://127.0.0.1:18096','AGENT_MODEL_PROVIDER':'qwen','KNOWLEDGE_SEARCH_ENABLED':'true','KNOWLEDGE_ANSWER_ENABLED':'true','AFTER_SALES_AUTH_MODE':'sa-token'}
assert all(os.getenv(k)==v for k,v in expected_env.items()),'C112_ENVIRONMENT_MISMATCH'
launch=json.loads((work/'launch-check.json').read_text())
assert launch['authorization']==authorization and launch['freeze']==FREEZE and launch['offline_gates_passed'] is True and launch['tls_passed'] is True
assert all(hashlib.sha256((root/name).read_bytes()).hexdigest()==value for name,value in launch['code_hashes'].items()),'C112_CODE_DRIFT'
if c115:
    assert launch['repair_digest']==digest({'authorization':authorization,'plan_contract':launch['plan_contract'],'code_hashes':launch['code_hashes']}), 'C115_REPAIR_DRIFT'
if continued:
    from after_sales_agent.rag.documents.claims import PLAN_SOURCE_CONTRACT
    assert launch['plan_contract']==digest(PLAN_SOURCE_CONTRACT), 'C113_PLAN_DRIFT'
    assert launch['policy']==digest(POLICY), 'C113_POLICY_DRIFT'
    assert launch['schedule']==[[row['tier'],row['case']] for row in batch_questions(freeze,authorization)], 'C113_SCHEDULE_DRIFT'
    assert launch['source_mapping_sha']==hashlib.sha256((parent/'sources.json').read_bytes()).hexdigest()
    for name,checksum in launch['index_hashes'].items():
        assert hashlib.sha256((work/name).read_bytes()).hexdigest()==checksum, 'C113_INDEX_DRIFT'
ledger=KnowledgePaidLedger(work/'ledger/budget.sqlite',predecessor_sha256=launch['predecessor_sha'] if continued else None,authorization=authorization)
ledger.claim()
try:
    # This is the only actual Key-file reader in the C112 path; other dotenv fields are never loaded into the environment.
    key=parse_knowledge_key((root/'agent/.env').read_text())
    runtime=KnowledgePaidRuntime(root,ledger,key,mapping)
    app.state.acceptance_runtime=runtime
except BaseException:
    ledger.halt('C112_KEY_OR_RUNTIME_STARTUP_FAILED');raise RuntimeError('C112_KEY_OR_RUNTIME_STARTUP_FAILED') from None

@app.post('/internal/knowledge-live/open')
async def open_case(body:dict):
    try:return await runtime.open_case(body['index'])
    except Exception:raise HTTPException(409,'C112_CASE_NOT_OPENED') from None

@app.post('/internal/knowledge-live/finish')
async def finish_case(body:dict):
    try:return await runtime.finish_case(body.get('accepted') is True)
    except Exception:raise HTTPException(409,'C112_CASE_NOT_FINISHED') from None

@app.get('/internal/knowledge-live/evidence')
async def evidence():
    logs=await runtime.sink.flush()
    (work/'adapter-logs.json').write_text(json.dumps(runtime.records,ensure_ascii=False,indent=2,default=str))
    (work/'ledger-evidence.json').write_text(json.dumps(ledger.snapshot(),ensure_ascii=False,indent=2))
    return {'cursor':runtime.cursor,'current':runtime.current,'logs':logs,'ledger':ledger.snapshot(),'adapter_records':runtime.records}

@app.post('/internal/knowledge-live/halt')
async def halt():ledger.halt('C112_OPERATOR_STOP');return {'halted':True}

@app.post('/internal/knowledge-live/complete')
async def complete():
    if runtime.cursor!=len(runtime.schedule) or runtime.current is not None:raise HTTPException(409,'C112_CASES_INCOMPLETE')
    logs=await runtime.sink.flush()
    if not logs['reconciled']:ledger.halt('C112_LOG_MISMATCH');raise HTTPException(409,'C112_LOG_MISMATCH')
    ledger.complete();return ledger.snapshot()

try:uvicorn.run(app,host='127.0.0.1',port=18097,access_log=False)
finally:
    if ledger.active():ledger.halt('C112_SERVICE_STOPPED_BEFORE_COMPLETION')
    ledger.close()
