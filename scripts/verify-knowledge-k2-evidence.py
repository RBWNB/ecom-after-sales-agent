"""K2 independent database evidence and an explicitly scoped expired-lease fault fixture; no provider config."""
from pathlib import Path
import json
import os
import subprocess
import sys
import uuid

root=Path(__file__).resolve().parents[1]
work=root/'work/knowledge'
config=root/'.env.mysql.knowledge'
values=dict(line.split('=',1) for line in config.read_text().splitlines() if line and not line.startswith('#'))
assert set(values)=={'COMPOSE_PROJECT_NAME','MYSQL_HOST_PORT','MYSQL_DATABASE','MYSQL_USER','MYSQL_PASSWORD','MYSQL_ROOT_PASSWORD','MYSQL_JDBC_URL'}
assert values['MYSQL_DATABASE']=='after_sales_knowledge_c99' and values['COMPOSE_PROJECT_NAME']=='after-sales-knowledge-c99' and values['MYSQL_HOST_PORT']=='3339'
env={key:os.environ[key] for key in ('PATH','HOME','TMPDIR') if key in os.environ}


def sql(query):
    """Only the named new container receives SQL; output has no credentials, originals or file keys."""
    command=['docker','compose','--env-file',str(config),'-f',str(root/'compose.mysql.yml'),'exec','-T','mysql',
        'sh','-c','MYSQL_PWD="$MYSQL_PASSWORD" exec mysql --batch --raw --skip-column-names -u"$MYSQL_USER" "$MYSQL_DATABASE"']
    result=subprocess.run(command,input=query,text=True,capture_output=True,env=env,check=True)
    return result.stdout.strip()


mode=sys.argv[1] if len(sys.argv)>1 else 'audit'
if mode=='expire':
    source=json.loads((work/'k2-browser-source.json').read_text())
    version=str(uuid.UUID(source['version_id']))
    scope=sql(f"SELECT d.scope_id FROM knowledge_version v JOIN knowledge_document d ON d.document_id=v.document_id WHERE v.version_id='{version}';")
    assert scope=='knowledge-k2-browser'
    assert sql(f"SELECT state FROM knowledge_task WHERE version_id='{version}' AND kind='INDEX';")=='PENDING'
    fingerprint='knowledge-v1|parser-v1|split-c104-v1|fake-knowledge-v1|1024|cosine|knowledge_k2_verify_c104|lexical-v1'
    lease=str(uuid.uuid4())
    sql(f"START TRANSACTION; UPDATE knowledge_task SET state='RUNNING',attempts=1,lease_token='{lease}',lease_until='2000-01-01',target_fingerprint='{fingerprint}' WHERE version_id='{version}' AND kind='INDEX' AND state='PENDING'; UPDATE knowledge_version SET state='INDEXING' WHERE version_id='{version}' AND state='INDEX_PENDING'; COMMIT;")
    evidence={'version_id':version,'fixture':'expired RUNNING lease simulating interruption after claim; application services stopped','task':sql(f"SELECT state,attempts,lease_until,target_fingerprint FROM knowledge_task WHERE version_id='{version}' AND kind='INDEX';")}
    (work/'k2-recovery-before.json').write_text(json.dumps(evidence,indent=2))
    print(json.dumps(evidence))
elif mode=='audit':
    counts={table:int(sql(f'SELECT COUNT(*) FROM {table};')) for table in ('ai_llm_call_log','refund_application','service_ticket')}
    assert all(value==0 for value in counts.values())
    evidence={'counts':counts,'migrations':sql('SELECT version,checksum,success FROM flyway_schema_history ORDER BY installed_rank;'),
        'versions':sql("SELECT v.version_id,v.state,IFNULL(d.current_version_id,'NULL'),IF(d.deleted_at IS NULL,0,1),t.kind,t.state,t.attempts,IFNULL(t.safe_error_code,'NULL'),IFNULL(t.manifest_hash,'NULL') FROM knowledge_document d JOIN knowledge_version v ON v.document_id=d.document_id JOIN knowledge_task t ON t.version_id=v.version_id WHERE d.scope_id='knowledge-k2-browser' ORDER BY v.created_at,t.kind;"),
        'chunks':sql("SELECT c.version_id,COUNT(*),SUM(c.parent_id IS NULL),SUM(c.parent_id IS NOT NULL) FROM knowledge_chunk c JOIN knowledge_version v ON v.version_id=c.version_id JOIN knowledge_document d ON d.document_id=v.document_id WHERE d.scope_id='knowledge-k2-browser' GROUP BY c.version_id;"),
        'active_documents':int(sql("SELECT COUNT(*) FROM knowledge_document WHERE scope_id='knowledge-k2-browser' AND (deleted_at IS NULL OR current_version_id IS NOT NULL);"))}
    assert evidence['active_documents']==0
    (work/'k2-db-evidence.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2))
    print(json.dumps(evidence,ensure_ascii=False))
else:
    raise SystemExit('Unknown mode')
