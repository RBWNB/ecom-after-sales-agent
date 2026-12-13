"""Explicit K5 verification configuration; never read a prior MySQL dotenv or provider credential."""
from pathlib import Path
import json
import os
import secrets
from compose_config import ROOT, MYSQL_FIELDS, run_compose

CONFIG=ROOT/'.env.mysql.knowledge-k5'
WORK=ROOT/'experiments/work/knowledge/k5'
PROJECT='after-sales-knowledge-k5-verify'
DATABASE='after_sales_knowledge_k5_verify'
PORT=3349
REDIS_PORT=6349


def settings(*, initialize=False):
    """Create only a new named test environment with exclusive private files; refuse any other database identity."""
    WORK.mkdir(parents=True,exist_ok=True,mode=0o700)
    if initialize and not CONFIG.exists():
        values={'COMPOSE_PROJECT_NAME':PROJECT,'MYSQL_HOST_PORT':str(PORT),'MYSQL_DATABASE':DATABASE,
            'MYSQL_USER':'knowledge_k5_verify','MYSQL_PASSWORD':secrets.token_hex(24),'MYSQL_ROOT_PASSWORD':secrets.token_hex(24),
            'MYSQL_JDBC_URL':f'jdbc:mysql://127.0.0.1:{PORT}/{DATABASE}?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true'}
        with os.fdopen(os.open(CONFIG,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as file:
            file.write(''.join(f'{key}={value}\n' for key,value in values.items()))
    values=dict(line.split('=',1) for line in CONFIG.read_text().splitlines() if line and not line.startswith('#'))
    if (set(values)!=MYSQL_FIELDS or values['COMPOSE_PROJECT_NAME']!=PROJECT or values['MYSQL_DATABASE']!=DATABASE
            or values['MYSQL_HOST_PORT']!=str(PORT) or not values['MYSQL_JDBC_URL'].startswith(f'jdbc:mysql://127.0.0.1:{PORT}/{DATABASE}?')):
        raise ValueError('K5_ISOLATED_DATABASE_REQUIRED')
    return values


def compose(*args,**kwargs):
    return run_compose('mysql',PROJECT,*args,env={**settings(),'KNOWLEDGE_REDIS_TEST_PORT':str(REDIS_PORT)},**kwargs)


def sql(query):
    """Read-only evidence access; business mutations belong to Java HTTP, not Python MySQL writes."""
    if not query.lstrip().upper().startswith('SELECT '):raise ValueError('K5_READ_ONLY_SQL')
    return compose('exec','-T','mysql','sh','-c','MYSQL_PWD="$MYSQL_PASSWORD" exec mysql --default-character-set=utf8mb4 --batch --raw --skip-column-names -u"$MYSQL_USER" "$MYSQL_DATABASE"',input=query,capture=True)


def credentials():
    path=WORK/'runtime.json'
    if not path.exists():
        with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as file:
            json.dump({'admin_password':'KnowledgeOfflineTest123!','internal_token':secrets.token_urlsafe(32),
                       'customer_username':'knowledge-k5-client','customer_password':'KnowledgeK5Customer123!'},file)
    return json.loads(path.read_text())


if __name__=='__main__':
    import sys
    settings(initialize=True)
    if sys.argv[1:] == ['up']:compose('up','-d','--pull','never','--wait','mysql','redis')
    elif sys.argv[1:] == ['stop']:compose('stop','mysql','redis')
    else:raise SystemExit('Choose up or stop')
