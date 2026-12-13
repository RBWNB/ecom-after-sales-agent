"""Check the single Compose source against preserved pre-consolidation contracts using synthetic settings only."""
from pathlib import Path
import json
import subprocess
from compose_config import ROOT, clean_env, run_compose

work=ROOT/'experiments/work/knowledge/k3'
expected='redis:7.4.12-bookworm@sha256:6b645a37f49b0546582468706b32e71a8b7fbb5ba4583d0f9e27a8004716b738'
env={'S7_MYSQL_IMAGE':'mysql:8.4.13','S7_CHROMA_IMAGE':'chromadb/chroma:1.5.9-arm64',
     'S7_MYSQL_PORT':'3309','S7_CHROMA_PORT':'8001','S7_REDIS_PORT':'6379',
     'S7_SECRET_DIR':str(work/'config-only-secrets'),'S7_IMAGE_TAG':'config-only','S7_PORT':'18080',
     'MYSQL_PASSWORD':'synthetic-$unchanged','MYSQL_ROOT_PASSWORD':'synthetic-root',
     'MYSQL_DATABASE':'after_sales_knowledge_c99','MYSQL_USER':'knowledge_verify','MYSQL_HOST_PORT':'3339'}
results=[]
for mode,project,old in [('release','after-sales-v10','docker-compose.yml'),('infra','after-sales-s7-demo','compose.s7.yml'),
                         ('mysql','after-sales-knowledge-c99','compose.mysql.yml'),('full','after-sales-s7-config-check','compose.full.yml')]:
    current=json.loads(run_compose(mode,project,'--profile','knowledge','config','--format','json',env=env,capture=True))
    # Frozen original at the K2 boundary. No reading old private configuration or sealed evidence.
    source=subprocess.run(['git','show',f'1c0ab59:{"deploy/s7/" if mode=="full" else ""}{old}'],cwd=ROOT,check=True,capture_output=True,text=True).stdout
    previous=subprocess.run(['docker','compose','--env-file','/dev/null','--project-directory',str(ROOT),'-p',project,'-f','-',
                            'config','--format','json'],input=source,cwd=ROOT,env=clean_env(env),check=True,capture_output=True,text=True)
    baseline=json.loads(previous.stdout)
    for service,definition in baseline['services'].items():
        assert current['services'][service]==definition, (mode,service)
    for field in ('volumes','secrets','networks'):
        assert current.get(field,{})==baseline.get(field,{}), (mode,field)
    if mode!='full':
        redis=current['services']['redis'];assert redis['image']==expected
        assert redis['ports'][0]['host_ip']=='127.0.0.1'
        assert 'allkeys-lfu' in redis['command'] and '128mb' in redis['command']
        assert int(redis['mem_limit'])==268435456
    else:
        assert set(current['services'])=={'gateway','java','agent','mysql'}
        assert 'ports' not in current['services']['mysql']
        assert any(v['source']=='chroma' for v in current['services']['agent']['volumes'])
    if mode=='mysql':
        # Docker config preserves escaped dollars for lossless re-input, not container env representation.
        assert current['services']['mysql']['environment']['MYSQL_PASSWORD']=='synthetic-$$unchanged'
    results.append({'mode':mode,'project':current['name'],'services':list(current['services']),
                    'old_services_storage_auth_network_identical':True,'render_only':True})
boot=json.loads(run_compose('full','unit-bootstrap','config','--format','json',env=env,capture=True,bootstrap=True))
plain=json.loads(run_compose('full','unit-bootstrap','config','--format','json',env=env,capture=True))
assert 'admin_password' in boot['secrets'] and 'admin_password' not in plain['secrets']
assert len(boot['services']['java']['secrets'])==len(plain['services']['java']['secrets'])+1
expiry=json.loads(run_compose('full','unit-bootstrap','config','--format','json',env=env,capture=True,java_environment={'SA_TOKEN_TIMEOUT':'4'}))
assert expiry['services']['java']['environment']['SA_TOKEN_TIMEOUT']=='4'
assert 'SA_TOKEN_TIMEOUT' not in plain['services']['java']['environment']
# Parent directory discovery replaces the former backend forwarding copy.
found=subprocess.run(['docker','compose','--env-file','/dev/null','config','--format','json'],cwd=ROOT/'java-business-api',
                     env=clean_env(),check=True,capture_output=True,text=True)
assert json.loads(found.stdout)['name']=='after-sales-v10'
work.mkdir(parents=True,exist_ok=True)
(work/'compose-check.json').write_text(json.dumps(results,indent=2))
print(json.dumps({'modes':results,'bootstrap_removed_after_first_start':True,'expiry_override_scoped':True,'backend_parent_discovery':True}))
