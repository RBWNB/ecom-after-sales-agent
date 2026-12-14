"""Read-only C112 startup/final evidence. Java remains authoritative; no Key loading or supplier calls here."""
from portal_evidence_tables import evidence_tables
import json
from pathlib import Path
import sqlite3
import sys
import time
import uuid
import httpx
from knowledge_k5_config import ROOT,credentials,sql
from after_sales_agent.rag.chroma_client import open_chroma

parent=ROOT/'experiments/work/knowledge/k5-live-c112'
work=parent.with_name('k5-live-c115') if '--c115' in sys.argv else parent.with_name('k5-live-c114') if '--c114' in sys.argv else parent.with_name('k5-live-c113') if '--continue' in sys.argv else parent
mode=next((arg for arg in sys.argv[1:] if arg not in ('--continue','--c114','--c115')),'final')
mapping=json.loads((parent/'sources.json').read_text());creds=credentials()
def ledger():
    path=work/'ledger/budget.sqlite'
    if not path.exists():return None
    with sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True,timeout=2) as db:
        db.row_factory=sqlite3.Row
        return {'batch':dict(db.execute('SELECT * FROM c112_batch').fetchone()),'attempts':[dict(r) for r in db.execute('SELECT * FROM c112_http ORDER BY rowid')]}

if mode=='index':
    with httpx.Client(base_url='http://127.0.0.1:18096',headers={'X-After-Sales-Request':'1'},trust_env=False,timeout=10) as c:
        end=time.monotonic()+180;logged=False
        while time.monotonic()<end:
            state=ledger()
            if state and state['batch']['state']=='HALTED':
                (work/'index-stopped.json').write_text(json.dumps(state,indent=2));raise SystemExit('C112 stopped: '+state['batch']['halt'])
            try:
                if not logged:c.post('/api/auth/login',json={'username':'admin','password':creds['admin_password']}).raise_for_status();logged=True
                versions=[c.get('/api/admin/knowledge/versions/'+v['version_id']).json() for v in mapping['documents'].values()]
                faq=c.get('/api/faqs/'+mapping['faq']['faq_id']).json()
                if any(v.get('state')=='FAILED' for v in versions) or faq.get('sync_state')=='FAILED':raise RuntimeError('C112_INDEX_TASK_FAILED')
                if all(v.get('state')=='READY' and v.get('index_published') for v in versions) and faq.get('sync_state')=='READY':break
            except httpx.ConnectError:pass
            time.sleep(.5)
        else:raise RuntimeError('C112_INDEX_NOT_READY')
    assert len(state['attempts'])==9 and all(r['kind']=='embedding' and r['operation']=='document' and r['state']=='SETTLED' for r in state['attempts'])
    docs=open_chroma(str(work/'index/chroma')).get_collection('knowledge_k5_live_c112',embedding_function=None)
    assert docs.count()==8 and docs.metadata.get('test_only') is False
    saved=docs.get(include=['metadatas']);expected={v['version_id']:v['children'][0] for v in mapping['documents'].values()}
    assert {m['version_id']:m['text_hash'] for m in saved['metadatas']}==expected
    assert len(list((work/'index/lexical').glob('*.json')))==8
    (work/'index-evidence.json').write_text(json.dumps({'ledger':state,'vector_children':8,'lexical_manifests':8,'faq_ready':True,'fake':False},indent=2))
    print('C112 real indexes READY: 8 children + 1 FAQ, exactly 9 supplier Embedding HTTP')

if mode=='index':
    response=httpx.get('http://127.0.0.1:18097/internal/knowledge-live/evidence',headers={'X-After-Sales-Internal':creds['internal_token']},timeout=15,trust_env=False);response.raise_for_status();assert response.json()['logs']['reconciled']
state=ledger()
tables = evidence_tables(sql)
counts={table:int(sql(f'SELECT COUNT(*) FROM {tables[table]};')) for table in ('ai_llm_call_log','refund_application','service_ticket','refund_preview')}
assert counts['refund_application']==counts['service_ticket']==0
records=[]
if state:
    for row in state['attempts']:
        call=str(uuid.UUID(row['call_id']))
        raw=sql(f"SELECT JSON_OBJECT('call_id',call_id,'model_name',model_name,'call_type',call_type,'input_tokens',input_tokens,'output_tokens',output_tokens,'status',status,'error_code',error_code,'turn_id',turn_id) FROM {tables['ai_llm_call_log']} WHERE call_id='"+call+"'")
        if raw.strip():records.append(json.loads(raw))
    ids={r['call_id'] for r in records};expected={r['call_id'] for r in state['attempts']}
    reconciliation={'expected':len(expected),'persisted':len(ids),'match':ids==expected,'missing':sorted(expected-ids)}
else:reconciliation={'expected':0,'persisted':0,'match':True,'missing':[]}
result={'mode':mode,'counts':counts,'ledger':state,'persisted_logs':records,'reconciliation':reconciliation}
(work/('index-audit.json' if mode=='index' else 'baseline-audit.json' if mode=='baseline' else 'final-audit.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2))
print(json.dumps({'counts':counts,'reconciliation':reconciliation,'state':state['batch']['state'] if state else 'NOT_CREATED','reserved_or_settled_micros':sum(r['settled'] if r['settled'] is not None else r['reserved'] for r in state['attempts']) if state else 0}))
if not reconciliation['match']:raise SystemExit('C112_MODEL_LOG_MISMATCH')
