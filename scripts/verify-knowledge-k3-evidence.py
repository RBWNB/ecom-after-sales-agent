"""Read-only C99 K3 database/derived-index evidence; never inspect original/demo databases or model keys."""
from portal_evidence_tables import evidence_tables
from compose_config import mysql_compose
from pathlib import Path
import hashlib
import json
import os
import subprocess
import urllib.request
from after_sales_agent.rag.chroma_client import open_chroma

root=Path(__file__).resolve().parents[1];work=root/'experiments/work/knowledge/k3'
config=root/'.env.mysql.knowledge'
values=dict(line.split('=',1) for line in config.read_text().splitlines() if line and not line.startswith('#'))
assert set(values)=={'COMPOSE_PROJECT_NAME','MYSQL_HOST_PORT','MYSQL_DATABASE','MYSQL_USER','MYSQL_PASSWORD','MYSQL_ROOT_PASSWORD','MYSQL_JDBC_URL'}
assert values['MYSQL_DATABASE']=='after_sales_knowledge_c99' and values['COMPOSE_PROJECT_NAME']=='after-sales-knowledge-c99' and values['MYSQL_HOST_PORT']=='3339'
env={name:os.environ[name] for name in ('PATH','HOME','TMPDIR') if name in os.environ}

def sql(query):
    return mysql_compose(config,'exec','-T','mysql','sh','-c',
        'MYSQL_PWD="$MYSQL_PASSWORD" exec mysql --batch --raw --skip-column-names -u"$MYSQL_USER" "$MYSQL_DATABASE"',
        input=query,capture=True)

tables = evidence_tables(sql)
counts={table:int(sql(f'SELECT COUNT(*) FROM {tables[table]};')) for table in ('ai_llm_call_log','refund_application','service_ticket')}
assert all(value==0 for value in counts.values())
active=int(sql("SELECT COUNT(*) FROM knowledge_document WHERE scope_id='knowledge-k3-browser' AND (deleted_at IS NULL OR current_version_id IS NOT NULL);"))
assert active==0
versions=sql("SELECT v.version_id,v.state,t.kind,t.state,t.attempts FROM knowledge_document d JOIN knowledge_version v ON v.document_id=d.document_id JOIN knowledge_task t ON t.version_id=v.version_id WHERE d.scope_id='knowledge-k3-browser' ORDER BY v.created_at,t.kind;")
credentials=json.loads((work/'runtime.json').read_text())
request=urllib.request.Request('http://127.0.0.1:18090/internal/knowledge/cache-stats',headers={'X-After-Sales-Internal':credentials['internal_token']})
with urllib.request.urlopen(request,timeout=10) as response: stats=json.load(response)
documents=open_chroma(str(work/'index/chroma')).get_collection('knowledge_k2_verify_k3_c105')
faq=open_chroma(str(work/'faq-index')).get_collection('knowledge_k3_verify_faq_c105')
assert documents.count()==0 and faq.count()==0
assert list((work/'index/lexical').glob('*.json'))==[]
path=root/'java-business-api/src/main/resources/db/migrations.sql'
assert path.read_bytes()==subprocess.run(['git','show','1c0ab59:java-business-api/src/main/resources/db/migrations.sql'],check=True,capture_output=True,cwd=root).stdout
stats.update(hit_ratio=stats['hits']/stats['parent_reads'] if stats['parent_reads'] else 0,
    mean_parent_read_ms=stats['parent_read_nanos']/stats['parent_reads']/1e6 if stats['parent_reads'] else None)
result={'counts':counts,'active_k3_documents':active,'tasks':versions,'doc_vector_count':documents.count(),'faq_vector_count':faq.count(),
    'lexical_files':0,'cache':stats,'migration_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
    'migrations':sql('SELECT version,checksum,success FROM flyway_schema_history ORDER BY installed_rank;')}
(work/'final-evidence.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False))
