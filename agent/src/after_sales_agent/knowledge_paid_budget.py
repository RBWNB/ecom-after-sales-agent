"""C112 independent paid ledger. Short SQLite transactions reserve each HTTP before dispatch; no old batch inheritance."""
from contextlib import contextmanager
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import uuid
from after_sales_agent.knowledge_live import POLICY,digest,reservation,KnowledgeLiveError

FREEZE='2b1e52a48098df1f6a772dc84244d4bc9c32bb7bc233ad1e9e8d7bcd7d4cf48c'
LIMITS={'micros':10000000,'http':120,'qwen':50,'embedding':70,'document':10}

def now():return datetime.now(timezone.utc).isoformat()


class KnowledgePaidLedger:
    """C112-only cumulative durable money/counts/halt; opening a different run never resets a claimed batch."""
    def __init__(self,path,*,test_only=False):
        self.path=Path(path).resolve();self.test_only=test_only;self.lock=threading.RLock()
        expected=Path(__file__).resolve().parents[3]/'work/knowledge/k5-live-c112/ledger/budget.sqlite'
        if not test_only and (self.path!=expected or Path(path).is_symlink()):
            raise KnowledgeLiveError('C112_LEDGER_PATH')
        self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.db=sqlite3.connect(self.path,timeout=10,check_same_thread=False,isolation_level=None);self.db.row_factory=sqlite3.Row
        try:
            existing={r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if existing and 'c112_batch' not in existing:raise KnowledgeLiveError('C112_NOT_A_NEW_LEDGER')
            self.db.execute('PRAGMA journal_mode=WAL');self.db.execute('PRAGMA synchronous=FULL');self.db.execute('PRAGMA busy_timeout=10000')
            with self.tx() as db:
                db.execute('CREATE TABLE IF NOT EXISTS c112_batch (id INTEGER PRIMARY KEY CHECK(id=1),run_id TEXT NOT NULL,authorization TEXT NOT NULL,freeze TEXT NOT NULL,policy TEXT NOT NULL,limits TEXT NOT NULL,test_only INTEGER NOT NULL,state TEXT NOT NULL,halt TEXT,created TEXT NOT NULL)')
                db.execute('CREATE TABLE IF NOT EXISTS c112_http (attempt_id TEXT PRIMARY KEY,call_id TEXT NOT NULL UNIQUE,case_id TEXT NOT NULL,tier TEXT NOT NULL,turn_id TEXT,thread_id TEXT,node TEXT,kind TEXT NOT NULL,operation TEXT NOT NULL,request_hash TEXT NOT NULL,reserved INTEGER NOT NULL,settled INTEGER,usage_json TEXT,state TEXT NOT NULL,started TEXT NOT NULL,finished TEXT)')
                row=db.execute('SELECT * FROM c112_batch').fetchone()
                if row is None:db.execute('INSERT INTO c112_batch VALUES(1,?,?,?,?,?,?,?,NULL,?)',(str(uuid.uuid4()),'C112',FREEZE,digest(POLICY),digest(LIMITS),int(test_only),'PREPARED',now()))
                elif (row['authorization']!='C112' or row['freeze']!=FREEZE or row['policy']!=digest(POLICY) or row['limits']!=digest(LIMITS) or bool(row['test_only'])!=test_only):raise KnowledgeLiveError('C112_LEDGER_BINDING')
                if db.execute("SELECT COUNT(*) FROM c112_http WHERE state='RESERVED'").fetchone()[0]:
                    db.execute("UPDATE c112_batch SET state='HALTED',halt=COALESCE(halt,'C112_PENDING_ON_RESTART')")
            self.path.chmod(0o600)
        except BaseException:
            self.db.close();raise

    @contextmanager
    def tx(self):
        with self.lock:
            self.db.execute('BEGIN IMMEDIATE')
            try:yield self.db;self.db.execute('COMMIT')
            except BaseException:self.db.execute('ROLLBACK');raise
    def claim(self):
        with self.tx() as db:
            row=db.execute('SELECT state FROM c112_batch').fetchone()
            if row['state']!='PREPARED':raise KnowledgeLiveError('C112_ALREADY_CLAIMED_OR_STOPPED')
            db.execute("UPDATE c112_batch SET state='ACTIVE'")
    def active(self):
        with self.lock:return self.db.execute('SELECT state FROM c112_batch').fetchone()[0]=='ACTIVE'
    def halt(self,code):
        with self.tx() as db:db.execute("UPDATE c112_batch SET state='HALTED',halt=COALESCE(halt,?)",(code,))
    def reserve(self,*,call_id,kind,operation,case_id,tier,turn_id,thread_id,node,request_hash):
        error=None;attempt=str(uuid.uuid4());amount=reservation(kind)
        with self.tx() as db:
            batch=db.execute('SELECT * FROM c112_batch').fetchone()
            if batch['state']!='ACTIVE':raise KnowledgeLiveError('C112_NOT_ACTIVE')
            rows=db.execute('SELECT * FROM c112_http').fetchall()
            per_case=[r for r in rows if r['case_id']==case_id and r['tier']==tier]
            qcaps={'Q01':3,'Q02':3,'Q03':3,'Q04':3,'Q05':4,'Q06':4,'Q07':4,'Q08':4,'Q09':1,'Q10':1,'Q11':4,'Q12':5}
            cap=qcaps.get(case_id,0) if tier=='C' else (3 if case_id=='Q01' else 1)
            if any(r['call_id']==call_id for r in rows):error='C112_RETRY_FORBIDDEN'
            elif len(rows)>=120 or sum(r['kind']==kind for r in rows)>=LIMITS[kind]:error='C112_HTTP_LIMIT'
            elif operation=='document' and sum(r['operation']=='document' for r in rows)>=10:error='C112_DOCUMENT_LIMIT'
            elif operation=='document' and per_case:error='C112_DOCUMENT_RETRY_FORBIDDEN'
            elif operation=='query' and sum(r['kind']=='embedding' for r in per_case)>=12:error='C112_QUESTION_LIMIT'
            elif kind=='qwen' and sum(r['kind']=='qwen' for r in per_case)>=cap:error='C112_QUESTION_LIMIT'
            elif sum(r['settled'] if r['settled'] is not None else r['reserved'] for r in rows)+amount>10000000:error='C112_MONEY_LIMIT'
            if error:db.execute("UPDATE c112_batch SET state='HALTED',halt=?",(error,))
            else:db.execute('INSERT INTO c112_http VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL)',(attempt,call_id,case_id,tier,turn_id,thread_id,node,kind,operation,request_hash,amount,None,None,'RESERVED',now()))
        if error:raise KnowledgeLiveError(error)
        return attempt
    def settle(self,attempt,cost,usage):
        with self.tx() as db:
            row=db.execute('SELECT * FROM c112_http WHERE attempt_id=?',(attempt,)).fetchone()
            if row is None or row['state']!='RESERVED' or not 0<=cost<=row['reserved']:raise KnowledgeLiveError('C112_SETTLEMENT_INVALID')
            db.execute("UPDATE c112_http SET settled=?,usage_json=?,state='SETTLED',finished=? WHERE attempt_id=?",(cost,json.dumps(usage),now(),attempt))
    def retain_call(self,call_id,code):
        with self.tx() as db:
            # Adapter/schema failures retain full reservation even when the HTTP had parseable usage.
            db.execute("UPDATE c112_http SET settled=NULL,state='RESERVED' WHERE call_id=?",(call_id,))
            db.execute("UPDATE c112_batch SET state='HALTED',halt=COALESCE(halt,?)",(code,))
    def snapshot(self):
        with self.lock:
            batch=dict(self.db.execute('SELECT * FROM c112_batch').fetchone());rows=[dict(r) for r in self.db.execute('SELECT * FROM c112_http ORDER BY rowid')]
        return {'batch':batch,'attempts':rows,'spent_or_reserved_micros':sum(r['settled'] if r['settled'] is not None else r['reserved'] for r in rows)}
    def complete(self):
        with self.tx() as db:
            if db.execute("SELECT COUNT(*) FROM c112_http WHERE state!='SETTLED'").fetchone()[0]:raise KnowledgeLiveError('C112_UNSETTLED')
            db.execute("UPDATE c112_batch SET state='COMPLETE' WHERE state='ACTIVE'")
    def close(self):self.db.close()
