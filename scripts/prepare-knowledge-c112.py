"""Java-only C112 corpus preparation and local split preflight, never Key or supplier requests."""
import json
import time
import uuid
import hashlib
import httpx
from knowledge_k5_config import ROOT,credentials
from after_sales_agent.rag.documents.encoding import load_local_encoding
from after_sales_agent.rag.documents.split import split_snapshot,chunk_manifest

work=ROOT/'experiments/work/knowledge/k5-live-c112';path=work/'sources.json';corpus=json.loads((ROOT/'scripts/fixtures/knowledge-k5/corpus.json').read_text());freeze=json.loads((ROOT/'scripts/fixtures/knowledge-k5/freeze.json').read_text())
assert hashlib.sha256((ROOT/'scripts/fixtures/knowledge-k5/corpus.json').read_bytes()).hexdigest()==freeze['corpus_sha256']
state=json.loads(path.read_text()) if path.exists() else {'documents':{}}
encoding=load_local_encoding(ROOT/'agent/runtime/dev/tokenizers/cl100k_base.tiktoken')
def save():path.write_text(json.dumps(state,ensure_ascii=False,indent=2))
def wait(fn):
    end=time.monotonic()+90
    while time.monotonic()<end:
        try:r=fn()
        except httpx.ConnectError:r=None
        if r:return r
        time.sleep(.25)
    raise RuntimeError('C112_PREPARATION_NOT_READY')
with httpx.Client(base_url='http://127.0.0.1:18096',headers={'X-After-Sales-Request':'1'},timeout=20,trust_env=False) as client:
    wait(lambda:client.get('/actuator/health').status_code<500)
    client.post('/api/auth/login',json={'username':'admin','password':credentials()['admin_password']}).raise_for_status()
    for doc in corpus['documents']:
        if doc['id'] not in state['documents']:
            meta={k:doc[k] for k in ('title','category','product_refs','material_refs','aliases','synthetic')};meta['request_id']=str(uuid.uuid4())
            r=client.post('/api/admin/knowledge/documents',files={'file':(doc['id']+'.txt',doc['text'].encode(),'text/plain'),'metadata':('metadata.json',json.dumps(meta,ensure_ascii=False),'application/json')});r.raise_for_status();state['documents'][doc['id']]=r.json();save()
        item=state['documents'][doc['id']]
        def detail():return client.get('/api/admin/knowledge/versions/'+item['version_id']).json()
        v=wait(lambda:(v if (v:=detail())['state'] in ('AWAITING_CONFIRMATION','INDEX_PENDING') else None))
        if v['state']=='AWAITING_CONFIRMATION':client.post('/api/admin/knowledge/versions/'+item['version_id']+'/confirm',json={'confirmed':True,'snapshot_hash':v['snapshot_hash']}).raise_for_status();v=detail()
        assert all(v['metadata'][k]==doc[k] for k in ('title','category','product_refs','material_refs','aliases','synthetic'))
        rows=split_snapshot(item['version_id'],v['snapshot'],encoding);children=[r for r in rows if r['parent_id']]
        assert len(children)==1 and v['file_hash']==freeze['sources'][doc['id']]['file_hash'] and v['snapshot_hash']==freeze['sources'][doc['id']]['snapshot_hash']
        assert sorted(r['text_hash'] for r in rows)==sorted(r['hash'] for r in freeze['sources'][doc['id']]['chunks'])
        item.update(file_hash=v['file_hash'],snapshot_hash=v['snapshot_hash'],manifest_hash=chunk_manifest(rows)['manifest_hash'],children=[r['text_hash'] for r in children]);save()
    if 'faq' not in state:
        body={k:v for k,v in corpus['faq'].items() if k!='id'};body['request_id']=str(uuid.uuid4())
        r=client.post('/api/faqs',json=body);r.raise_for_status();state['faq']=r.json();save()
    assert state['faq']['content_hash']==freeze['sources']['F01']['content_hash']
    state['preflight']={'file_snapshot_chunk_hashes_match':True,'documents':8,'children':8,'faq':1,'key_loaded':False,'supplier_http':0,'freeze_digest':freeze['freeze_digest']};save()
print('C112 Java authoritative snapshots match frozen corpus; 8 children + 1 FAQ; Key/provider calls 0')
