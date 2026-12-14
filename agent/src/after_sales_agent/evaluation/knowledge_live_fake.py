"""K5 test/rehearsal-only supplier wire. No network, no credentials, no claim of model semantics or billing accuracy."""
import json
import uuid
import httpx
from after_sales_agent.models.knowledge_mock import mock_knowledge
from after_sales_agent.rag.documents.index import FakeKnowledgeEmbedder
from after_sales_agent.tools.planning import deterministic_plan
from after_sales_agent.evaluation.knowledge_live import QWEN_URL


def synthetic_token_count(value):
    """Only a synthetic token oracle for guard boundaries; neither cl100k nor actual supplier token measurement."""
    return max(1,len((value if isinstance(value,str) else json.dumps(value,ensure_ascii=False)).encode()))


class KnowledgeFakeWire:
    """Test-only deterministic HTTP response factory, exercising real adapter serialization and usage parsing."""
    def __init__(self):self.requests=[];self.fault=None
    def __call__(self,request):
        body=json.loads(request.content);self.requests.append(body)
        if str(request.url)==QWEN_URL:
            message=body['messages'][-1]['content']
            try:payload=json.loads(message)
            except ValueError:payload=None
            system='\n'.join(m['content'] for m in body['messages'] if m['role']=='system')
            if '任务阶段：' in system:
                stage=system.split('任务阶段：',1)[1].split('\n',1)[0];reply=mock_knowledge(stage,payload)
            elif payload and 'candidates' in payload:
                choices=[{'doc_id':s['doc_id'],'passage_id':p['passage_id']} for s in payload['candidates'] for p in s['passages']
                         if '寄回' in payload['question'] and '寄回凭据' in p['text']][:1]
                reply={'status':'supported' if choices else 'unsupported','evidence':choices,'unsupported_aspects':[],'clarification_question':None}
            else:reply=deterministic_plan(message).model_dump()
            content=json.dumps(reply,ensure_ascii=False)
            inp=synthetic_token_count(body['messages']);out=max(1,len(content)//2)
            data={'id':'sim-'+str(uuid.uuid4()),'object':'chat.completion','model':body['model'],
                  'choices':[{'index':0,'message':{'role':'assistant','content':content},'finish_reason':'stop'}],
                  'usage':{'prompt_tokens':inp,'completion_tokens':out,'total_tokens':inp+out}}
        else:
            texts=body['input']['texts'];vectors=FakeKnowledgeEmbedder().embed(texts)
            data={'request_id':'sim-'+str(uuid.uuid4()),'usage':{'total_tokens':sum(synthetic_token_count(t) for t in texts)},
                  'output':{'embeddings':[{'text_index':i,'embedding':v} for i,v in enumerate(vectors)]}}
        if self.fault:data=self.fault(data)
        return httpx.Response(200,json=data,request=request)
