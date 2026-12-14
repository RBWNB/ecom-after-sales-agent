"""Read-only C112 Q04 replay using captured Java-admitted inputs and explicit plan substitutes."""

import asyncio
from copy import deepcopy
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import uuid

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from after_sales_agent.rag.documents.encoding import load_local_encoding
from after_sales_agent.rag.documents.graph import build_knowledge_graph
from after_sales_agent.models.knowledge_mock import mock_knowledge

ROOT = Path(__file__).resolve().parents[1]
PARENT = ROOT / 'experiments/work/knowledge/k5-live-c112'
CHILD = PARENT.with_name('k5-live-c113')


def archived_input():
    """Return the original pre-assessment state, archived public result and spent HTTP evidence."""
    browser = json.loads((PARENT / 'browser/03.json').read_text())
    audit = json.loads((PARENT / 'final-audit.json').read_text())
    calls = [r for r in audit['ledger']['attempts'] if r['case_id']=='Q04' and r['tier']=='C']
    logs = {r['call_id']:r for r in audit['persisted_logs']}
    assert len(calls)==3 and all(logs[r['call_id']]['status']=='SUCCESS' for r in calls)
    assert sum(r['kind']=='qwen' for r in calls)==1 and all(r['settled'] is not None for r in calls)
    with tempfile.TemporaryDirectory() as directory:
        for name in ('checkpoints.sqlite','checkpoints.sqlite-wal'):
            path = PARENT / name
            if path.is_file():
                shutil.copyfile(path,Path(directory)/name)
        with sqlite3.connect((Path(directory)/'checkpoints.sqlite').as_uri()+'?mode=ro',uri=True) as db:
            checkpoints = db.execute('SELECT type,checkpoint FROM checkpoints WHERE thread_id=? ORDER BY checkpoint_id DESC',
                                     (browser['thread_id'],)).fetchall()
    serializer=JsonPlusSerializer()
    states=[serializer.loads_typed(row)['channel_values'].get('knowledge_state',{}) for row in checkpoints]
    before=next(s for s in states if s.get('phase')=='assess')
    after=next(s for s in states if s.get('phase')=='complete')
    assert before['query']==browser['query'] and after['stop_reason']=='assessment_failure' and not after['facts']
    return before, after, browser, calls


class ArchivedRetriever:
    """Zero-network test substitute for the original Java-admitted candidates and final result."""

    def __init__(self, flow):
        self.flow=flow
        self.authority=self
        self.encoding=load_local_encoding(ROOT/'agent/runtime/dev/tokenizers/cl100k_base.tiktoken')

    async def catalog(self):
        return deepcopy(self.flow['catalog'])

    async def search(self, *args, **kwargs):
        return {'contexts':deepcopy(list(self.flow['evidence'].values()))}

    async def revalidate(self, selected, entities):
        return all(item in self.flow['evidence'].values() for item in selected)


class ReplayPlanner:
    """Explicit deterministic plan substitute. The C112 provider payload was not archived."""

    def __init__(self, change):
        self.change=change

    async def knowledge(self, stage, payload):
        answer=mock_knowledge(stage,payload)
        if stage=='plan':
            answer['facts']=[fact for fact in answer['facts'] if fact['subject']=='F03']
            if self.change:
                answer['facts'][0].update(self.change)
        return answer


async def main():
    before,after,browser,calls=archived_input()
    evidence=before['evidence']
    document=next((k,v) for k,v in evidence.items() if v['card']['title']=='F03统一洗护')
    source_id,source=document
    variants={
        'wrong_source':{'source_id':'e999999'},
        'wrong_entity':{'subject':'F03材料'},
        'span_drift':{'end':len(source['context']['text'])+1},
        'missing_condition':{'applicability':'subject'},
        'truncated_condition':{'start':2},
    }
    outcomes={}
    for name,change in [('corrected',None),*variants.items()]:
        graph=build_knowledge_graph(ReplayPlanner(change),ArchivedRetriever(before),lambda name,**data:{'type':name,**data},multihop=True)
        result=await graph.ainvoke({'knowledge_query':browser['query'],'turn_id':str(uuid.uuid4())})
        state=result['knowledge_state']
        answer=next(e for e in result['events'] if e['type']=='knowledge_answer')
        data={'status':answer['status'],'diagnostic':state.get('assessment_diagnostic')}
        if name=='corrected':
            assert answer['status']=='verified'
            assert all(v in answer['content'] for v in ('适用于所有使用F03的商品','低温清洗','禁止滚筒烘干'))
            assert len(answer['citations'])==2 and all(c['version_id']==source['card']['version_id'] for c in answer['citations'])
            data['answer']=answer
        else:
            assert answer['status']=='unavailable' and not answer['citations']
            assert data['diagnostic']['source_id']==('e999999' if name=='wrong_source' else source_id)
            assert not any('assessment_diagnostic' in event for event in result['events'])
        outcomes[name]=data
    CHILD.mkdir(mode=0o700,exist_ok=True)
    result={'original_query':browser['query'],'historical_stage':after['stop_reason'],
            'historical_provider_payload_available':False,'historical_rejected_field':None,
            'archive_call_ids':[r['call_id'] for r in calls],'replay_supplier_http':0,'variants':outcomes}
    (CHILD/'q04-replay.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps({'historical_stage':after['stop_reason'],'exact_rejected_field':'not captured',
                      'replayed_cases':len(outcomes),'provider_http':0},ensure_ascii=False))


if __name__=='__main__':
    asyncio.run(main())
