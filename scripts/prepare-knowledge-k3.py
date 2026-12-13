"""Create synthetic K3 fixtures exclusively through authenticated Java HTTP; no direct MySQL writes or keys."""
from pathlib import Path
import json
import time
import uuid
import httpx

root=Path(__file__).resolve().parents[1]
work=root/'experiments/work/knowledge/k3'
credentials=json.loads((work/'runtime.json').read_text())
state_path=work/'fixtures.json'
state=json.loads(state_path.read_text()) if state_path.exists() else {'documents':[]}

def save(): state_path.write_text(json.dumps(state,ensure_ascii=False,indent=2))

def wait(predicate):
    until=time.monotonic()+90
    while time.monotonic()<until:
        value=predicate()
        if value: return value
        time.sleep(.3)
    raise RuntimeError('K3 fixture state not observed')

with httpx.Client(base_url='http://127.0.0.1:18090',timeout=20,trust_env=False,headers={'X-After-Sales-Request':'1'}) as client:
    response=client.post('/api/auth/login',json={'username':'admin','password':credentials['admin_password']});response.raise_for_status()
    accounts=client.get('/api/admin/accounts').json()['items']
    if not any(a['username']=='knowledge-k3-client' for a in accounts):
        response=client.post('/api/admin/accounts',json={'username':'knowledge-k3-client','display_name':'K3合成顾客','password':'KnowledgeK3Customer123!','role':'CUSTOMER','customer_id':'demo-user'})
        response.raise_for_status()
    fixtures=[
        ('A17 材料与洗护',['A17'],['F03'],['春款','针织款'],False,'A17采用F03材料。棉含量80%。长度72cm。建议低温清洗。禁止滚筒烘干。'),
        ('B18 材料与洗护',['B18'],['F04'],['春款'],True,'B18采用F04材料。棉含量20%。长度60cm。B18允许按本说明处理。'),
        ('F03 材料说明',[],['F03'],['棉料'],False,'F03材料仅适用本说明明确标注的材料。材料说明不得套用到未确认商品。'),
    ]
    for number,(title,products,materials,aliases,synthetic,text) in enumerate(fixtures):
        if number<len(state['documents']): item=state['documents'][number]
        else:
            meta={'request_id':str(uuid.uuid4()),'title':title,'category':'材料与洗护','product_refs':products,'material_refs':materials,'aliases':aliases,'synthetic':synthetic}
            response=client.post('/api/admin/knowledge/documents',files={'file':('synthetic.txt',text.encode(),'text/plain'),'metadata':('metadata.json',json.dumps(meta,ensure_ascii=False),'application/json')})
            response.raise_for_status();item=response.json();state['documents'].append(item);save()
        def detail():
            response=client.get('/api/admin/knowledge/versions/'+item['version_id']);response.raise_for_status();return response.json()
        ready=wait(lambda:(v if (v:=detail())['state'] in ('AWAITING_CONFIRMATION','INDEX_PENDING','INDEXING','READY','FAILED') else None))
        if ready['state']=='AWAITING_CONFIRMATION':
            response=client.post('/api/admin/knowledge/versions/'+item['version_id']+'/confirm',json={'confirmed':True,'snapshot_hash':ready['snapshot_hash']});response.raise_for_status()
        wait(lambda:detail()['state']=='READY')
    if 'faq' not in state:
        response=client.post('/api/faqs',json={'request_id':str(uuid.uuid4()),'title':'K3通用演示运费政策','category':'政策','questions':'店铺运费政策是什么','answer':'本条合成演示运费政策要求保留寄回凭据，具体运费由坐席核查。','tags':'运费 政策','source_name':'K3合成政策','source_location':'政策第1段','version':'k3-v1','confirmed':True})
        response.raise_for_status();state['faq']=response.json();save()
    wait(lambda:client.get('/api/faqs/'+state['faq']['faq_id']).json()['sync_state']=='READY')
    save()
    print(json.dumps({'document_versions':[d['version_id'] for d in state['documents']],'faq_id':state['faq']['faq_id'],'fake_only':True}))
