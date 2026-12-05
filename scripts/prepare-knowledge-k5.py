"""Publish only the new K5 synthetic corpus through Java; browser-only UI fixture is separate from D01–D08."""
import json
import time
import uuid
import httpx
from knowledge_k5_config import ROOT, WORK, credentials

corpus=json.loads((ROOT/'scripts/fixtures/knowledge-k5/corpus.json').read_text())
creds=credentials();path=WORK/'fixtures.json';state=json.loads(path.read_text()) if path.exists() else {'documents':{}}
def save():path.write_text(json.dumps(state,ensure_ascii=False,indent=2))
def wait(fn):
    until=time.monotonic()+90
    while time.monotonic()<until:
        value=fn()
        if value:return value
        time.sleep(.25)
    raise RuntimeError('K5_FIXTURE_NOT_READY')
with httpx.Client(base_url='http://127.0.0.1:18094',timeout=20,trust_env=False,headers={'X-After-Sales-Request':'1'}) as client:
    client.post('/api/auth/login',json={'username':'admin','password':creds['admin_password']}).raise_for_status()
    accounts=client.get('/api/admin/accounts').json()['items']
    if not any(a['username']==creds['customer_username'] for a in accounts):
        client.post('/api/admin/accounts',json={'username':creds['customer_username'],'display_name':'K5合成顾客','password':creds['customer_password'],'role':'CUSTOMER','customer_id':'demo-user'}).raise_for_status()
    for doc in corpus['documents']:
        if doc['id'] not in state['documents']:
            meta={k:doc[k] for k in ('title','category','product_refs','material_refs','aliases','synthetic')};meta['request_id']=str(uuid.uuid4())
            r=client.post('/api/admin/knowledge/documents',files={'file':(doc['id']+'.txt',doc['text'].encode(),'text/plain'),'metadata':('metadata.json',json.dumps(meta,ensure_ascii=False),'application/json')});r.raise_for_status()
            state['documents'][doc['id']]=r.json();save()
        item=state['documents'][doc['id']]
        def detail():
            r=client.get('/api/admin/knowledge/versions/'+item['version_id']);r.raise_for_status();return r.json()
        ready=wait(lambda:(v if (v:=detail())['state'] in ('AWAITING_CONFIRMATION','INDEX_PENDING','INDEXING','READY','FAILED') else None))
        if ready['state']=='AWAITING_CONFIRMATION':client.post('/api/admin/knowledge/versions/'+item['version_id']+'/confirm',json={'confirmed':True,'snapshot_hash':ready['snapshot_hash']}).raise_for_status()
        wait(lambda:detail()['state']=='READY')
    if 'faq' not in state:
        body={k:v for k,v in corpus['faq'].items() if k!='id'};body['request_id']=str(uuid.uuid4())
        r=client.post('/api/faqs',json=body);r.raise_for_status();state['faq']=r.json();save()
    wait(lambda:client.get('/api/faqs/'+state['faq']['faq_id']).json()['sync_state']=='READY')
print(json.dumps({'documents':len(state['documents']),'faq':1,'fake_only':True}))
