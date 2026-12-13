"""C112 stage/live local services. Stage never reads Key; live Agent loader owns the claimed-ledger Key gate."""
from pathlib import Path
import json
import os
import subprocess
import sys
import time
from knowledge_k5_config import ROOT,settings,credentials

c115=sys.argv[1:]==['c115']
c114=c115 or sys.argv[1:]==['c114']
continued=c114 or sys.argv[1:]==['continue']
live=sys.argv[1:] in (['live'],['continue'],['c114'],['c115'])
if sys.argv[1:] not in (['stage'],['live'],['continue'],['c114'],['c115']):raise SystemExit('Choose stage, live or continue')
parent=ROOT/'experiments/work/knowledge/k5-live-c112'
work=parent.with_name('k5-live-c115' if c115 else 'k5-live-c114' if c114 else 'k5-live-c113') if continued else parent
work.mkdir(parents=True,exist_ok=True,mode=0o700)
creds=credentials();values=settings()
env={k:os.environ[k] for k in ('PATH','HOME','JAVA_HOME','TMPDIR') if k in os.environ}
env.update(values,AFTER_SALES_AUTH_MODE='sa-token', AFTER_SALES_AUTH_CAPTCHA_ENABLED='false',AFTER_SALES_INTERNAL_TOKEN=creds['internal_token'],AFTER_SALES_ADMIN_PASSWORD=creds['admin_password'],
    AGENT_MODEL_PROVIDER='qwen' if live else 'mock',FAQ_INDEX_SYNC_ENABLED='true' if live and not continued else 'false',KNOWLEDGE_ENABLED='true',
    KNOWLEDGE_SEARCH_ENABLED='true' if live else 'false',KNOWLEDGE_ANSWER_ENABLED='true' if live else 'false',KNOWLEDGE_MULTIHOP_ENABLED='true' if live else 'false',
    KNOWLEDGE_LIVE_ENABLED='true' if live else 'false',KNOWLEDGE_QUERY_MODE='c112',KNOWLEDGE_INDEX_MODE='c112',KNOWLEDGE_INDEX_PATH=str(work/'index'),
    KNOWLEDGE_INDEX_COLLECTION='knowledge_k5_live_c112',KNOWLEDGE_TOKENIZER_PATH=str(ROOT/'agent/runtime/dev/tokenizers/cl100k_base.tiktoken'),
    FAQ_COLLECTION_NAME='knowledge_k5_live_faq_c112',FAQ_EMBEDDING_MODEL='text-embedding-v4',FAQ_EMBEDDING_DIMENSION='1024',FAQ_CHROMA_PATH=str(work/'faq-index'),
    KNOWLEDGE_C115_CONTINUATION='true' if c115 else 'false',KNOWLEDGE_C114_CONTINUATION='true' if c114 else 'false',KNOWLEDGE_C113_CONTINUATION='true' if continued else 'false',JAVA_BUSINESS_API='http://127.0.0.1:18096',PYTHON_AGENT_URL='http://127.0.0.1:18097',AGENT_CHECKPOINT_DB=str(work/'checkpoints.sqlite'),
    AI_CALL_LOG_ENABLED='true' if live else 'false',ANONYMIZED_TELEMETRY='False',S5_VITE_DISABLE_DOTENV='1',VITE_JAVA_PROXY='http://127.0.0.1:18096')
commands=[['java','-jar',str(ROOT/'java-business-api/target/after-sales-business-api-0.1.0-SNAPSHOT.jar'),'--spring.profiles.active=business-mysql','--server.port=18096','--server.address=127.0.0.1',
    '--knowledge.enabled=true','--knowledge.scope-id=knowledge-k5-live-c112','--knowledge.storage-path='+str(parent/'originals'),
    '--knowledge.index.enabled='+str(live and not continued).lower(),'--knowledge.index.mode=c112','--knowledge.index.collection=knowledge_k5_live_c112',
    '--knowledge.search.enabled='+str(live).lower(),'--knowledge.answer.enabled='+str(live).lower(),'--knowledge.multihop.enabled='+str(live).lower(),
    '--knowledge.redis.enabled=true','--knowledge.redis.port=6349','--knowledge.search.scope-subjects=本店商品,服装,针织衫,衣服',
    '--knowledge.search.intent-terms=材料,材质,面料,布料,洗护,清洗,政策,尺寸,长度,规格,说明',
    '--knowledge.search.synonyms-json={"材料":["材质","面料","布料"],"洗护":["怎么洗","清洗","护理"],"尺寸":["长度","多长"]}',
    '--knowledge.search.aspect-terms-json={"material":["材料","材质","成分","布料"],"care":["洗护","怎么洗","清洗"],"drying":["烘干"],"size":["尺寸","长度"],"policy":["政策","保修","运费"],"composition":["纯料","混纺"]}'],
    [str(ROOT/'agent/.venv/bin/python'),str(ROOT/'scripts/knowledge-c112-agent.py')] if live else [str(ROOT/'agent/.venv/bin/python'),'-m','uvicorn','after_sales_agent.api:app','--app-dir',str(ROOT/'agent/src'),'--host','127.0.0.1','--port','18097','--no-access-log'],
    ['node',str(ROOT/'web/node_modules/vite/bin/vite.js'),'--host','127.0.0.1','--port','15182','--strictPort']]
processes=[]
try:
    services=list(zip(('java','agent','web'),commands))
    if live:services=[services[1],services[0],services[2]]
    for name,command in services:
        log=(work/(name+'-'+('live' if live else 'stage')+'.log')).open('ab')
        processes.append(subprocess.Popen(command,env=env,cwd=ROOT/'web' if name=='web' else ROOT,stdout=log,stderr=log));log.close()
        if live and name=='agent':
            from urllib.request import build_opener,ProxyHandler
            opener=build_opener(ProxyHandler({}));deadline=time.monotonic()+20
            while time.monotonic()<deadline and processes[-1].poll() is None:
                try:
                    with opener.open('http://127.0.0.1:18097/health',timeout=1) as response:
                        if response.status==200:break
                except OSError:time.sleep(.2)
            else:raise RuntimeError('C112_AGENT_STARTUP_REJECTED')
    (work/'launcher.pid').write_text(str(os.getpid()))
    print(('C115' if c115 else 'C114' if c114 else 'C113' if continued else 'C112')+' '+('live (claimed ledger required)' if live else 'stage (no Key/provider)')+': 18096 / 18097 / 15182',flush=True)
    while all(p.poll() is None for p in processes):time.sleep(.5)
finally:
    for p in processes:
        if p.poll() is None:p.terminate()
    for p in processes:
        try:p.wait(timeout=45)
        except subprocess.TimeoutExpired:p.kill();p.wait()
