"""Read actual K2 derived stores against Java authority; local synthetic service credential only."""
from pathlib import Path
import json
import math
import sys
import urllib.request
from after_sales_agent.rag.chroma_client import open_chroma
from after_sales_agent.rag.documents.split import chunk_manifest

root=Path(__file__).resolve().parents[1]
work=root/'experiments/work/knowledge'
mode=sys.argv[1] if len(sys.argv)>1 else 'published'
source=json.loads((work/'k2-browser-next.json').read_text())
credentials=json.loads((work/'runtime.json').read_text())
request=urllib.request.Request(f"http://127.0.0.1:18090/internal/knowledge/versions/{source['version_id']}/index-target?kind=INDEX",headers={'X-After-Sales-Internal':credentials['internal_token']})
with urllib.request.urlopen(request,timeout=10) as response:
    authority=json.load(response)
collection=open_chroma(str(work/'k2-index/chroma')).get_collection('knowledge_k2_verify_c104')
records=collection.get(include=['metadatas','embeddings'])
evidence={'version_id':source['version_id'],'mode':mode,'vector_count':len(records['ids'])}
if mode=='published':
    assert authority['state']=='READY' and authority['deleted'] is False
    expected=sorted([{'chunk_id':c['chunk_id'],'text_hash':c['text_hash']} for c in authority['chunks'] if c['parent_id'] is not None],key=lambda c:c['chunk_id'])
    actual=sorted([{'chunk_id':identifier,'text_hash':meta['text_hash']} for identifier,meta in zip(records['ids'],records['metadatas'])],key=lambda c:c['chunk_id'])
    assert actual==expected
    assert all(':c:' in identifier for identifier in records['ids'])
    assert all(len(vector)==1024 and all(math.isfinite(float(v)) for v in vector) for vector in records['embeddings'])
    lexical=json.loads((work/'k2-index/lexical'/f"{source['version_id']}.json").read_text())
    assert lexical['index']['sources']==expected
    manifest=chunk_manifest(authority['chunks'])['manifest_hash']
    assert manifest==authority['manifest_hash']==lexical['source_manifest']
    assert all(meta['manifest_hash']==manifest and meta['index_fingerprint']==authority['fingerprint'] for meta in records['metadatas'])
    evidence.update(parent_count=sum(c['parent_id'] is None for c in authority['chunks']),child_count=len(expected),sources=expected,manifest_hash=manifest,dual_manifest_matches=True)
else:
    assert mode=='deleted' and authority['deleted'] is True and authority['state']=='RETIRED'
    assert records['ids']==[]
    assert list((work/'k2-index/lexical').glob('*.json'))==[]
    evidence['both_indices_empty']=True
(work/f'k2-indices-{mode}.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2))
print(json.dumps(evidence,ensure_ascii=False))
