"""Read-only C108/C99 K4 verification: scoped database counters and bounded private checkpoints, no provider keys."""
from portal_evidence_tables import evidence_tables
import asyncio
from pathlib import Path
import hashlib
import json
import subprocess
import sys
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from compose_config import ROOT, mysql_compose, mysql_settings
from after_sales_agent.rag.chroma_client import open_chroma
from after_sales_agent.rag.documents.encoding import load_local_encoding

work=ROOT/'experiments/work/knowledge/k4';config=ROOT/'.env.mysql.knowledge'
values=mysql_settings(config)
assert values['COMPOSE_PROJECT_NAME']=='after-sales-knowledge-c99' and values['MYSQL_DATABASE']=='after_sales_knowledge_c99' and values['MYSQL_HOST_PORT']=='3339'

def sql(query):
    return mysql_compose(config,'exec','-T','mysql','sh','-c',
        'MYSQL_PWD="$MYSQL_PASSWORD" exec mysql --batch --raw --skip-column-names -u"$MYSQL_USER" "$MYSQL_DATABASE"',input=query,capture=True)

async def checkpoints():
    threads=[json.loads((work/name).read_text())['thread_id'] for name in ('browser-state.json','refund-state.json','smoke-state.json') if (work/name).exists()]
    turns={}
    encoding=load_local_encoding(ROOT/'agent/runtime/dev/tokenizers/cl100k_base.tiktoken')
    async with AsyncSqliteSaver.from_conn_string(str(work/'checkpoints.sqlite')) as saver:
        for thread in threads:
            async for entry in saver.alist({'configurable':{'thread_id':thread}},limit=500):
                state=entry.checkpoint.get('channel_values',{});flow=state.get('knowledge_state') or {}
                if not flow.get('closed'):continue
                assert not {'reasoning','chain_of_thought','scratchpad','system_prompt'}&set(flow)
                usage=flow['budget'];calls=usage.get('model_calls',{})
                assert flow['rounds']<=3 and len(flow['subquestions'])<=6 and len(usage.get('blocks',[]))<=60 and usage.get('tokens',0)<=6000 and usage.get('evidence_tokens',0)<=6000
                assert calls.get('plan',0)<=3 and calls.get('draft',0)<=1 and calls.get('verify',0)<=1
                evidence_tokens=len(encoding.encode_ordinary(json.dumps(flow['evidence'],ensure_ascii=False,separators=(',',':')))) if flow['evidence'] else 0
                assert evidence_tokens<=6000
                summary={'evidence_tokens':evidence_tokens,'turn_id':flow['turn_id'],'status':flow['status'],'rounds':flow['rounds'],'queries':sum(q['state']=='searched' for q in flow['subquestions']),
                         'blocks':len(usage.get('blocks',[])),'tokens':usage.get('tokens',0),'model_calls':calls,'stop_reason':flow['stop_reason']}
                old=turns.get(flow['turn_id'])
                if old is None or sum(calls.values())>sum(old['model_calls'].values()):turns[flow['turn_id']]=summary
    return list(turns.values())

mode=sys.argv[1] if len(sys.argv)>1 else 'final'
tables = evidence_tables(sql)
counts={name:int(sql(f'SELECT COUNT(*) FROM {tables[name]};')) for name in ('ai_llm_call_log','refund_application','service_ticket','refund_preview')}
assert all(counts[name]==0 for name in ('ai_llm_call_log','refund_application','service_ticket'))
path=ROOT/'java-business-api/src/main/resources/db/migrations.sql'
assert path.read_bytes()==subprocess.check_output(['git','show','4a2e5fd:java-business-api/src/main/resources/db/migrations.sql'],cwd=ROOT)
result={'counts':counts,'migration_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
        'migrations':sql('SELECT version,checksum,success FROM flyway_schema_history ORDER BY installed_rank;'),
        'k4_versions':sql("SELECT v.state,COUNT(*) FROM knowledge_document d JOIN knowledge_version v ON v.version_id=d.current_version_id WHERE d.scope_id='knowledge-k4-browser' AND d.deleted_at IS NULL GROUP BY v.state;")}
if mode=='final':
    vector=open_chroma(str(work/'index/chroma')).get_collection('knowledge_k2_verify_k4_c108')
    expected=int(sql("SELECT COUNT(*) FROM knowledge_chunk c JOIN knowledge_document d ON d.current_version_id=c.version_id WHERE d.scope_id='knowledge-k4-browser' AND d.deleted_at IS NULL AND c.parent_id IS NOT NULL;"))
    lexical=len(list((work/'index/lexical').glob('*.json')))
    assert vector.count()==expected and lexical==9
    result['derived_indexes']={'fake_vector_children':vector.count(),'authoritative_children':expected,'lexical_manifests':lexical}

    before=json.loads((work/'db-before-refund.json').read_text())
    result['preview_delta']=counts['refund_preview']-before['counts']['refund_preview'];assert result['preview_delta']==1
    result['turn_budgets']=asyncio.run(checkpoints());assert len(result['turn_budgets'])>=12
    result['confirmation_not_clicked']=True
(work/('db-before-refund.json' if mode=='baseline' else 'final-evidence.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2))
print(json.dumps(result,ensure_ascii=False))
