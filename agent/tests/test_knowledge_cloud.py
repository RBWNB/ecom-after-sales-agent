"""离线云端契约回归。仅使用合成内容和模拟 HTTP，禁止真实供应商出站。"""
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

import httpx

from after_sales_agent.rag.documents import mineru, prefill
from after_sales_agent.rag.documents.ingestion import parser


class KnowledgeCloudTest(unittest.IsolatedAsyncioTestCase):
    """检查上传隔离、批次恢复、表格定位和建议引用，模拟结果不代表真实模型能力。"""

    async def test_signed_upload_and_resume_without_resubmission(self):
        seen = []

        def provider(request):
            seen.append(request.method)
            if request.url.host == 'mineru.net':
                self.assertEqual(request.headers['Authorization'], 'Bearer test')
                if request.method == 'POST':
                    return httpx.Response(200, json={'code':0,'data':{'batch_id':'b1','file_urls':[
                        'https://mineru.oss-cn-shanghai.aliyuncs.com/document']}})
                return httpx.Response(200, json={'code':0,'data':{'extract_result':[{
                    'state':'done','data_id':'v','full_zip_url':'https://cdn-mineru.openxlab.org.cn/data.zip'}]}})
            self.assertNotIn('Authorization', request.headers)
            return httpx.Response(200,content=b'ok')

        with TemporaryDirectory() as directory:
            journal = Path(directory)/'tasks.sqlite'
            async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as c:
                for _ in range(2):
                    self.assertEqual(await mineru.fetch(c,'test','v',b'test',journal),b'ok')
            self.assertEqual(seen, ['POST','PUT','GET','GET','GET','GET'])
            mineru.record(journal,'unknown')
            with self.assertRaisesRegex(ValueError,'UNKNOWN'):
                mineru.record(journal,'unknown')

    def test_untrusted_download_is_rejected(self):
        for url in ('http://127.0.0.1/', 'https://mineru.net.other/', 'https://localhost/'):
            with self.assertRaises(ValueError):
                mineru.checked_url(url,mineru.RESULT)

    def test_table_and_image_locations_and_rejections(self):
        table = '<table><tr><td>产品</td><td>期限</td></tr><tr><td>配件</td><td>7天</td></tr></table>'
        items=[dict(type='header',text='页眉',page_idx=0),dict(type='table',table_body=table,page_idx=0),
               dict(type='image',page_idx=0,image_caption=['图 1 示意'])]
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w') as z:
            z.writestr('doc_content_list.json',json.dumps(items))
        snapshot,pages=mineru.clean(mineru.read_items(stream.getvalue()),parser.limits)
        self.assertEqual(pages,[1])
        row,caption=snapshot['blocks']
        self.assertEqual(row['text'],'产品 | 期限\n配件 | 7天')
        self.assertEqual(row['locator'],{'page':1,'table':1,'row':2})
        self.assertEqual(caption['text'],'图 1 示意')
        for bad in [[dict(type='image',page_idx=0)], [dict(type='text',page_idx=1,text='漏页')],
                    [dict(type='table',page_idx=0,table_body=table.replace('<td>', '<td colspan="2">'))]]:
            with self.assertRaises(ValueError):
                mineru.clean(bad,parser.limits)

    async def test_mock_qwen_validates_evidence_and_disables_tools(self):
        def provider(request):
            payload=json.loads(request.content)
            self.assertNotIn('tools',payload)
            rows=[dict(field='title',value='台灯',ordinal=0,quote='台灯'),
                  dict(field='product_refs',value='NOT-REAL',ordinal=0,quote='台灯'),
                  dict(field='synthetic',value='false',ordinal=0,quote='台灯'),
                  dict(field='category',value='照明',ordinal=42,quote='台灯')]
            answer={'content':json.dumps({'suggestions':rows})}
            return httpx.Response(200,json={'choices':[{'message':answer}], 'usage':{'prompt_tokens':10,'completion_tokens':5}})

        snapshot={'blocks':[dict(text='台灯',ordinal=0)]}
        with TemporaryDirectory() as directory, patch.dict(os.environ,{'KNOWLEDGE_INDEX_PATH':directory},clear=True):
            self.assertEqual(await prefill.suggest(snapshot,'v'),[])
            os.environ.update(QWEN_MODEL='mock',DASHSCOPE_API_KEY='mock',AI_CALL_LOG_ENABLED='true')
            client=httpx.AsyncClient(transport=httpx.MockTransport(provider))
            with patch.object(prefill.httpx,'AsyncClient',return_value=client):
                rows=await prefill.suggest(snapshot,'v')
            self.assertEqual([r['field'] for r in rows],['title'])
            client=httpx.AsyncClient(transport=httpx.MockTransport(lambda r:httpx.Response(503)))
            with patch.object(prefill.httpx,'AsyncClient',return_value=client):
                self.assertEqual(await prefill.suggest(snapshot,'failed'),[])
                self.assertEqual(await prefill.suggest(snapshot,'v'),[])

    async def test_draft_fetches_authority_and_only_returns_a_preview(self):
        import hashlib
        from unittest.mock import AsyncMock
        from after_sales_agent.rag.documents import ingestion
        data = b'%PDF-synthetic'
        request = ingestion.ParseRequest(version_id='a'*36, file_hash=hashlib.sha256(data).hexdigest())
        source = dict(file_hash=request.file_hash, file_format='pdf', deleted=False, state='PARSING',
                      metadata=dict(draft=True, mineru=True, assist=True))
        snapshot = dict(schema_version=1, parser_version='parser-v1', blocks=[
            dict(text='台灯', heading_path=[], ordinal=0, kind='paragraph', locator=dict(page=1))])

        def java(**kwargs):
            return httpx.AsyncClient(transport=httpx.MockTransport(
                lambda r: httpx.Response(200,content=data) if r.url.path.endswith('/file')
                else httpx.Response(200,json=source)), **kwargs)

        with patch.dict(os.environ,dict(KNOWLEDGE_ENABLED='true',MINERU_TOKEN='mock',KNOWLEDGE_INDEX_PATH='.'),
                        clear=True), patch.object(ingestion,'internal_token',return_value='mock'), \
                patch.object(ingestion,'java_client',side_effect=java), \
                patch.object(mineru,'parse_pdf',AsyncMock(return_value=(snapshot,[1]))) as cloud, \
                patch.object(prefill,'suggest',AsyncMock(return_value=[])) as model:
            result=await ingestion.parse_source(request)
            self.assertEqual(result,dict(snapshot=snapshot,image_pages=[1],suggestions=[]))
            cloud.assert_awaited_once()
            model.assert_awaited_once_with(snapshot, request.version_id)
            source['metadata'].update(mineru=False,assist=False)
            with patch.object(parser,'parse',AsyncMock(return_value=snapshot)):
                await ingestion.parse_source(request)
            cloud.assert_awaited_once()
            model.assert_awaited_once()
