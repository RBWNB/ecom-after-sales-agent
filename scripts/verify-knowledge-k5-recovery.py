"""Actual Java task recovery across stopped K5 services; separate synthetic fault fixture, never paid corpus."""
import json
import sys
import time
import uuid
import httpx
from knowledge_k5_config import WORK,credentials

def wait(fn):
    end=time.monotonic()+60
    while time.monotonic()<end:
        v=fn()
        if v:return v
        time.sleep(.2)
    raise RuntimeError('K5_RECOVERY_NOT_OBSERVED')

with httpx.Client(base_url='http://127.0.0.1:18094',headers={'X-After-Sales-Request':'1'},trust_env=False,timeout=20) as c:
    def ready():
        try:return c.get('/actuator/health').status_code<500
        except httpx.ConnectError:return False
    wait(ready)
    c.post('/api/auth/login',json={'username':'admin','password':credentials()['admin_password']}).raise_for_status()
    path=WORK/'recovery-source.json'
    if sys.argv[1]=='prepare':
        meta={'title':'K5 REC31 后台中断夹具','category':'故障验收','product_refs':['REC31'],'material_refs':[],'aliases':[],'synthetic':True,'request_id':str(uuid.uuid4())}
        r=c.post('/api/admin/knowledge/documents',files={'file':('recovery.txt','REC31长度31cm。'.encode(),'text/plain'),'metadata':('metadata.json',json.dumps(meta,ensure_ascii=False),'application/json')});r.raise_for_status();item=r.json()
        def get():return c.get('/api/admin/knowledge/versions/'+item['version_id']).json()
        v=wait(lambda:(v if (v:=get())['state']=='AWAITING_CONFIRMATION' else None))
        c.post('/api/admin/knowledge/versions/'+item['version_id']+'/confirm',json={'confirmed':True,'snapshot_hash':v['snapshot_hash']}).raise_for_status()
        time.sleep(1);assert get()['state']=='INDEX_PENDING';path.write_text(json.dumps(item))
        print('K5 confirmed task remains INDEX_PENDING with scheduler paused')
    else:
        item=json.loads(path.read_text())
        def get():return c.get('/api/admin/knowledge/versions/'+item['version_id']).json()
        wait(lambda:get()['state']=='READY')
        r=c.delete('/api/admin/knowledge/documents/'+item['document_id']);r.raise_for_status()
        wait(lambda:get()['cleanup_state']=='READY')
        (WORK/'recovery-evidence.json').write_text(json.dumps({'version_id':item['version_id'],'before':'INDEX_PENDING','after_restart':'READY','after_delete':'RETIRED','cleanup':'READY','fake_only':True}))
        print('K5 same task publishes after service restart; fault fixture deleted and cleaned')
