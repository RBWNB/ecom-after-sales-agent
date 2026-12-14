"""Check the approved continuation and materialize a launch gate without provider credentials."""

from portal_evidence_tables import evidence_tables
import hashlib
import json
from pathlib import Path
import shutil
import sys

from after_sales_agent.rag.documents.claims import PLAN_SOURCE_CONTRACT
from after_sales_agent.evaluation.knowledge_live import POLICY, digest, micros
from after_sales_agent.evaluation.knowledge_paid_budget import FREEZE, LIMITS, predecessor_digest, predecessor_summary,batch_questions
from knowledge_k5_config import ROOT, sql

C115='--c115' in sys.argv
C114=C115 or '--c114' in sys.argv
AUTH='C115' if C115 else 'C114' if C114 else 'C113'
SOURCE=ROOT/'experiments/work/knowledge/k5-live-c112'
PARENT=SOURCE.with_name('k5-live-c114') if C115 else SOURCE.with_name('k5-live-c113') if C114 else SOURCE
WORK=SOURCE.with_name('k5-live-c115' if C115 else 'k5-live-c114' if C114 else 'k5-live-c113')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    freeze=json.loads((ROOT/'scripts/fixtures/knowledge-k5/freeze.json').read_text())
    assert freeze['freeze_digest']==FREEZE==digest({k:v for k,v in freeze.items() if k!='freeze_digest'})
    assert digest(POLICY)==freeze['policy_hash']
    assert sha(ROOT/'scripts/fixtures/knowledge-k5/corpus.json')==freeze['corpus_sha256']
    assert '| '+AUTH+' |' in (ROOT/'docs/DECISIONS.md').read_text()
    parent_path=PARENT/'ledger/budget.sqlite'
    parent=predecessor_summary(parent_path,predecessor_digest(parent_path))
    schedule=[[row['tier'],row['case']] for row in batch_questions(freeze,AUTH)]
    rehearsal=json.loads((WORK/'rehearsal/summary.json').read_text())
    assert rehearsal['real_provider_http']==0 and rehearsal['policy_hash']==digest(POLICY)
    assert [[row['tier'],row['case']] for row in rehearsal['results']]==schedule and len(schedule)==(3 if C115 else 12 if C114 else 15)
    totals=rehearsal['totals']
    take={'http':totals['http'],'qwen':totals['qwen'],'embedding':totals['embedding'],'document':totals['document_embedding']}
    assert take['document']==0
    for key,count in take.items():
        if count+parent['usage'][key]>LIMITS[key]:
            raise SystemExit('C113_REHEARSAL_EXCEEDS_'+key)
    worst_settled=take['qwen']*micros(65536,1536)+take['embedding']*micros(8192,embedding=True)
    peak=rehearsal['peak_pending_micros']
    if parent['usage']['micros']+worst_settled+peak>LIMITS['micros']:
        raise SystemExit('C113_REHEARSAL_EXCEEDS_MONEY')
    if not C114:
        replay=json.loads((WORK/'q04-replay.json').read_text())
        assert replay['original_query']==freeze['questions'][3]['query'] and replay['replay_supplier_http']==0
        assert replay['variants']['corrected']['status']=='verified'
        browser=json.loads((WORK.parent/'k5/browser-c113-q04.json').read_text())
        assert len(browser['turns'])==1 and browser['turns'][0]['status']=='verified' and browser['external_requests']==0
    if C115:
        replay=json.loads((WORK/'replay/summary.json').read_text())
        assert replay['real_provider_http']==0 and len(replay['results'])==9
        queries={row['case']:row['query'] for row in freeze['questions'] if row['tier']=='C'}
        for row in replay['results']:
            assert row['query']==queries[row['case']]
            assert row['status']==('out_of_scope' if row['case']=='Q10' else 'supported' if row['case']=='Q01' else 'verified')
    tables = evidence_tables(sql)
    baseline={table:int(sql(f'SELECT COUNT(*) FROM {tables[table]};')) for table in ('ai_llm_call_log','refund_application','service_ticket','refund_preview')}
    parent_audit=json.loads((PARENT/'final-audit.json').read_text())
    assert baseline==parent_audit['counts'] and baseline['ai_llm_call_log']==(94 if C115 else 43 if C114 else 27)
    assert baseline['refund_application']==baseline['service_ticket']==0
    present=set(sql(f"SELECT call_id FROM {tables['ai_llm_call_log']}").split())
    expected={row['call_id'] for row in parent_audit['ledger']['attempts']}
    if C114:
        expected.update(row['call_id'] for row in json.loads((SOURCE/'final-audit.json').read_text())['ledger']['attempts'])
    if C115:
        expected.update(row['call_id'] for row in json.loads((SOURCE.with_name('k5-live-c113')/'final-audit.json').read_text())['ledger']['attempts'])
    assert present==expected
    assert not (WORK/'ledger/budget.sqlite').exists()
    index_files={}
    for directory in ('index','faq-index'):
        source=PARENT/directory
        destination=WORK/directory
        if not destination.exists():
            shutil.copytree(source,destination)
        for item in source.rglob('*'):
            if item.is_file():
                relative=item.relative_to(PARENT)
                assert sha(item)==sha(WORK/relative)
                index_files[str(relative)]=sha(item)
    paths=list((ROOT/'agent/src/after_sales_agent').rglob('*.py'))
    paths.extend(ROOT/'scripts'/name for name in ('knowledge-c112-agent.py','knowledge-c112-server.py',
        'verify-knowledge-c112.py','verify_knowledge_c112_browser.cjs','s6_eval_browser.cjs','freeze-knowledge-c113.py'))
    paths.extend([ROOT/'scripts/fixtures/knowledge-k5/freeze.json',ROOT/'scripts/fixtures/knowledge-k5/corpus.json',
                  ROOT/'java-business-api/target/after-sales-business-api-0.1.0-SNAPSHOT.jar'])
    if C115:
        paths.append(ROOT/'agent/tests/test_knowledge_c115_fixes.py')
    tls=json.loads(((WORK if C114 else SOURCE)/'tls-preflight.json').read_text())
    assert tls['host']==POLICY['host'] and tls['provider_http']==0 and tls['tls']=='TLSv1.3'
    gate={'authorization':AUTH,'freeze':FREEZE,'policy':digest(POLICY),'plan_contract':digest(PLAN_SOURCE_CONTRACT),
          'schedule':schedule,'per_case_rehearsal':[{k:row[k] for k in ('tier','case','http','qwen','embedding')} for row in rehearsal['results']],'predecessor_sha':parent['sha256'],'source_mapping_sha':sha(SOURCE/'sources.json'),
          'offline_gates_passed':True,'tls_passed':True,'baseline_counts':baseline,'rehearsal':take,
          'max_rehearsed_pending_micros':peak,'conservative_cumulative_micros':parent['usage']['micros']+worst_settled+peak,
          'code_hashes':{str(p.relative_to(ROOT)):sha(p) for p in paths},'index_hashes':index_files}
    gate['repair_digest']=digest({'authorization':AUTH,'plan_contract':gate['plan_contract'],'code_hashes':gate['code_hashes']})
    (WORK/'launch-check.json').write_text(json.dumps(gate,ensure_ascii=False,indent=2))
    print(json.dumps({'predecessor':parent['usage'],'rehearsal':take,'peak_pending_micros':peak,
                      'cumulative_bound_micros':gate['conservative_cumulative_micros'],'baseline':baseline}))


if __name__=='__main__':
    main()
