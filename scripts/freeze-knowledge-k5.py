"""Freeze reviewable C110 preparation evidence only. No Key, paid ledger, real index, or provider dispatch."""
import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path
from knowledge_k5_config import ROOT,WORK
from after_sales_agent.evaluation.knowledge_live import POLICY,digest,micros,reservation
from after_sales_agent.rag.documents.claims import KNOWLEDGE_PROMPT,KnowledgeDecision,KnowledgeDraft,KnowledgeReview
from after_sales_agent.models import SYSTEM_TEMPLATE
from after_sales_agent.tools.planning import PLAN_PROMPT
from after_sales_agent.rag.evidence import EVIDENCE_SYSTEM_PROMPT

out=ROOT/'scripts/fixtures/knowledge-k5'
evidence=json.loads((WORK/'free-evidence.json').read_text())
rehearsal_dir=Path(json.loads((WORK/'rehearsal-latest.json').read_text())['directory'])
rehearsal=json.loads((rehearsal_dir/'summary.json').read_text());journal=json.loads((rehearsal_dir/'http.simulation.json').read_text())
assert rehearsal['runs']==18 and rehearsal['totals']['qwen']==45 and rehearsal['totals']['embedding']==58 and not journal['halt']
assert evidence['counts']['ai_llm_call_log']==evidence['counts']['refund_application']==evidence['counts']['service_ticket']==0
corpus=json.loads((out/'corpus.json').read_text());sources={}
for source in corpus['documents']:
    value=evidence['documents'][source['id']]
    assert hashlib.sha256(source['text'].encode()).hexdigest()==value['file_hash']
    sources[source['id']]={k:value[k] for k in ('document_id','version_id','file_hash','snapshot_hash','manifest_hash','fingerprint')}
    sources[source['id']]['chunks']=[{k:c[k] for k in ('chunk_id','parent_id','hash','locator')} for c in value['chunks']]
faq=evidence['faq'];sources['F01']={k:faq[k] for k in ('faq_id','version','content_hash','index_fingerprint','synthetic','sync_state')}
sources['F01']['original_json_hash']=digest(corpus['faq'])
faq_body='\n'.join(['标题：'+faq['title'],'分类：'+faq['category'],'常见问法：'+faq['questions'],'答复：'+faq['answer'],'标签：'+faq['tags']])
sources['F01']['index_document_hash']=hashlib.sha256(faq_body.encode()).hexdigest()
rows=[]
for result in rehearsal['results']:
    rows.append({k:result[k] for k in ('tier','case','query','status','rounds','queries','qwen','embedding','http','simulated_settled_micros','local_elapsed_ms','call_ids')})
    rows[-1]['accepted_usage_cost_ceiling_micros']=result['qwen']*micros(65536,1536)+result['embedding']*4096
# Pin actual source bytes instead of circularly hashing this manifest/report or private configuration.
paths=set(ROOT.glob('agent/src/after_sales_agent/**/*.py'))|set(ROOT.glob('agent/tests/test_knowledge*.py'))|set(ROOT.glob('scripts/*knowledge*k5*'))
paths|={ROOT/'agent/.env.example',ROOT/'docker-compose.yml'}
paths|=set(ROOT.glob('java-business-api/src/main/java/**/knowledge/*.java'))|set(ROOT.glob('java-business-api/src/test/java/**/knowledge/*.java'))
paths.add(ROOT/'java-business-api/src/main/resources/db/migrations.sql')
code={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths) if p.is_file()}
pack={'schema':1,'prepared_date':'2026-12-06','authorization':'awaiting_itemized_user_confirmation','paid_authorized':False,
      'key_loaded':False,'real_provider_http':0,'paid_ledger_created':False,'real_index_created':False,
      'base_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
      'sources':sources,'corpus_sha256':hashlib.sha256((out/'corpus.json').read_bytes()).hexdigest(),
      'questions':rows,'anchors':['Q01','Q05','Q09'],'denominators':{'C':12,'A':3,'B':3,'paired_comparison':3,'dependency_questions':4},
      'question_set_hash':digest([{'tier':r['tier'],'case':r['case'],'query':r['query']} for r in rows]),
      'code_hashes':code,'code_manifest_hash':digest(code),'prompt_hashes':{name:digest(value) for name,value in {'knowledge':KNOWLEDGE_PROMPT,'business_plan':PLAN_PROMPT,'business_answer':SYSTEM_TEMPLATE,'faq_verify':EVIDENCE_SYSTEM_PROMPT,'knowledge_schemas':[KnowledgeDecision.model_json_schema(),KnowledgeDraft.model_json_schema(),KnowledgeReview.model_json_schema()]}.items()},
      'policy':POLICY,'policy_hash':digest(POLICY),'planned_real_targets':rehearsal['planned_real_targets'],
      'tiers':{'A':'existing FAQ evidence subgraph + authoritative quotation; no document catalog/body reads','B':'FAQ+documents, one round, semantic gate enabled','C':'FAQ+documents, dependency multihop enabled'},
      'rehearsal_totals':rehearsal['totals'],'suggested_limits':{'cny':10,'http':120,'qwen':50,'embedding':70,'document_embedding':10},
      'per_run_rehearsed_hard_limits':{'qwen':5,'embedding':12,'rounds':3,'queries':6,'blocks':60,'local_tokens':6000,'plan':3,'draft':1,'verify':1},
      'reservations_micros':{'qwen':reservation('qwen'),'embedding':4096,'peak_pending':journal.get('peak_pending_micros')},
      'accepted_usage_envelope_micros':sum(r['accepted_usage_cost_ceiling_micros'] for r in rows)+9*4096,
      'all_suggested_http_limits_usage_envelope_micros':50*micros(65536,1536)+70*4096,
      'http_schedule':[dict(e,usage_kind='synthetic_test_oracle_not_provider_measurement') for e in journal['entries']],
      'ledger_inheritance':{'inherited_batches':[],'old_halts_modified':False,'simulation_only':True},
      'evidence_directory':'experiments/work/knowledge/k5','rehearsal_directory':str(rehearsal_dir.relative_to(ROOT)),
      'limitations':['Fake transport proves protocol, budgets and gates only; not real semantics, injection resistance, latency or billing.',
                    'Supplier-compatible token counting is an injected preflight contract. Synthetic oracle is never accepted as actual provider billing; live tokenizer/proof must be checked before any paid dispatch.',
                    'Ordinary app keeps K4 Mock guard and rejects KNOWLEDGE_LIVE_ENABLED=true without a separately installed paid runtime. No online dispatcher/claimed paid ledger exists in this delivery.',
                    '45/58/103 is a rehearsed path, not a guarantee for real model output; new queries or calls beyond frozen item/global limits must stop, never silently expand.',
                    'Candidate model alias must match response model; specification/price/model drift stops before further dispatch.']}
pack['freeze_digest']=digest(pack)
(out/'freeze.json').write_text(json.dumps(pack,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'freeze_digest':pack['freeze_digest'],'totals':pack['rehearsal_totals'],'accepted_usage_envelope_micros':pack['accepted_usage_envelope_micros'],'peak_pending_micros':pack['reservations_micros']['peak_pending']}))
