"""Explicit local K4 verification services; load only the new MySQL config and synthetic service credentials."""
from pathlib import Path
import json
import os
import secrets
import subprocess
import sys
import time

root = Path(__file__).resolve().parents[1]
work = root / 'experiments/work/knowledge/k4'
work.mkdir(parents=True, exist_ok=True)
work.chmod(0o700)
runtime = work / 'runtime.json'
if not runtime.exists():
    runtime.write_text(json.dumps({'admin_password': secrets.token_urlsafe(20), 'internal_token': secrets.token_urlsafe(32)}))
    runtime.chmod(0o600)
credentials = json.loads(runtime.read_text())
values = dict(line.split('=', 1) for line in (root / '.env.mysql.knowledge').read_text().splitlines() if line and not line.startswith('#'))
assert set(values) == {'COMPOSE_PROJECT_NAME', 'MYSQL_HOST_PORT', 'MYSQL_DATABASE', 'MYSQL_USER', 'MYSQL_PASSWORD', 'MYSQL_ROOT_PASSWORD', 'MYSQL_JDBC_URL'}
assert values['MYSQL_DATABASE'] == 'after_sales_knowledge_c99' and values['MYSQL_HOST_PORT'] == '3339' and values['COMPOSE_PROJECT_NAME'] == 'after-sales-knowledge-c99'
env = {key: os.environ[key] for key in ('PATH', 'HOME', 'JAVA_HOME', 'TMPDIR') if key in os.environ}
env.update(KNOWLEDGE_INDEX_MODE='fake', KNOWLEDGE_INDEX_PATH=str(work/'index'),
    KNOWLEDGE_INDEX_COLLECTION='knowledge_k2_verify_k4_c108', KNOWLEDGE_TOKENIZER_PATH=str(root/'agent/runtime/dev/tokenizers/cl100k_base.tiktoken'))
env.update(KNOWLEDGE_ANSWER_ENABLED='true',KNOWLEDGE_MULTIHOP_ENABLED='true',KNOWLEDGE_SEARCH_ENABLED='true', KNOWLEDGE_QUERY_MODE='fake', FAQ_COLLECTION_NAME='knowledge_k4_verify_faq_c108', FAQ_EMBEDDING_MODEL='fake-knowledge-v1', FAQ_EMBEDDING_DIMENSION='1024', KNOWLEDGE_INTENT_TERMS='材料,材质,面料,布料,洗护,清洗,政策,尺寸,长度,规格,说明')
env.update(values, AFTER_SALES_AUTH_MODE='sa-token', AFTER_SALES_AUTH_CAPTCHA_ENABLED='false', AFTER_SALES_INTERNAL_TOKEN=credentials['internal_token'],
    AFTER_SALES_ADMIN_PASSWORD='KnowledgeOfflineTest123!', AGENT_MODEL_PROVIDER='mock', FAQ_INDEX_SYNC_ENABLED='true',
    KNOWLEDGE_ENABLED='true', AI_CALL_LOG_ENABLED='false', ANONYMIZED_TELEMETRY='False', JAVA_BUSINESS_API='http://127.0.0.1:18092',
    PYTHON_AGENT_URL='http://127.0.0.1:18093', AGENT_CHECKPOINT_DB=str(work / 'checkpoints.sqlite'),
    FAQ_CHROMA_PATH=str(work / 'faq-index'), S5_VITE_DISABLE_DOTENV='1', VITE_JAVA_PROXY='http://127.0.0.1:18092')
# Same independent bootstrap administrator as the MySQL fixture; never a provider API credential.
credentials['admin_password'] = env['AFTER_SALES_ADMIN_PASSWORD']
runtime.write_text(json.dumps(credentials)); runtime.chmod(0o600)
commands = [
    ['java', '-jar', str(root / 'java-business-api/target/after-sales-business-api-0.1.0-SNAPSHOT.jar'), '--spring.profiles.active=business-mysql', '--server.port=18092', '--knowledge.enabled=true', '--knowledge.search.enabled=true', '--knowledge.answer.enabled=true','--knowledge.multihop.enabled=true','--knowledge.search.scope-subjects=本店商品,服装,针织衫,衣服', '--knowledge.search.aspect-terms-json={"material":["材料","材质","成分","布料"],"care":["洗护","怎么洗","清洗"],"drying":["烘干"],"size":["尺寸","长度"],"policy":["政策","保修","运费"]}', '--knowledge.redis.enabled=true', '--knowledge.redis.port=6339', '--knowledge.search.intent-terms=材料,材质,面料,布料,洗护,清洗,政策,尺寸,长度,规格,说明', '--knowledge.search.synonyms-json={"材料":["材质","面料","布料"],"洗护":["怎么洗","清洗","护理"],"尺寸":["长度","多长"]}', '--knowledge.index.enabled=' + ('false' if '--pause-index' in sys.argv else 'true'), '--knowledge.index.mode=fake', '--knowledge.index.collection=knowledge_k2_verify_k4_c108', '--knowledge.scope-id=knowledge-k4-browser', '--knowledge.storage-path=' + str(work / 'originals')],
    [str(root / 'agent/.venv/bin/python'), '-m', 'uvicorn', 'after_sales_agent.api:app', '--app-dir', str(root / 'agent/src'), '--host', '127.0.0.1', '--port', '18093', '--no-access-log'],
    ['node', str(root / 'web/node_modules/vite/bin/vite.js'), '--host', '127.0.0.1', '--port', '15180', '--strictPort'],
]
processes = []
try:
    for name, command in zip(('java', 'agent', 'web'), commands):
        log = (work / f'{name}.log').open('ab')
        processes.append(subprocess.Popen(command, env=env, cwd=root / 'web' if name == 'web' else root, stdout=log, stderr=log))
        log.close()
    print('K4 services: Java 18092, Agent 18093, Web 15180; Ctrl-C stops only these processes.', flush=True)
    while all(p.poll() is None for p in processes):
        time.sleep(.5)
finally:
    for p in processes:
        if p.poll() is None: p.terminate()
    for p in processes:
        try: p.wait(timeout=25)
        except subprocess.TimeoutExpired: p.kill(); p.wait()
