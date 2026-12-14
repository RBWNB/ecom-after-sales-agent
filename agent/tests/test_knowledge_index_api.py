"""Service authentication tests for the dedicated K2 endpoint without graph/model initialization."""
import os
import unittest
from unittest.mock import patch
import httpx
from fastapi import FastAPI
from after_sales_agent.rag.documents.index import router
from after_sales_agent.service_auth import ServiceAuthMiddleware


class KnowledgeIndexApiTest(unittest.IsolatedAsyncioTestCase):
    """Disabled mode and untrusted requests must not initialize any index/provider adapter."""
    async def test_authentication_and_disabled_mode(self):
        app=FastAPI();app.include_router(router);app.add_middleware(ServiceAuthMiddleware)
        payload={'version_id':'00000000-0000-0000-0000-000000000000','lease_token':'00000000-0000-0000-0000-000000000000','fingerprint':'test','action':'BUILD'}
        token='offline-service-token-12345678901234567890'
        with patch.dict(os.environ,{'AFTER_SALES_AUTH_MODE':'sa-token','AFTER_SALES_INTERNAL_TOKEN':token,'KNOWLEDGE_ENABLED':'true','KNOWLEDGE_INDEX_MODE':'disabled'},clear=True):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                self.assertEqual((await client.post('/internal/admin/knowledge/index',json=payload)).status_code,403)
                self.assertEqual((await client.post('/internal/admin/knowledge/index',json=payload,headers={'X-After-Sales-Internal':token})).status_code,404)

    async def test_demo_mode_cannot_activate_index_with_fake_flag(self):
        app=FastAPI();app.include_router(router);app.add_middleware(ServiceAuthMiddleware)
        with patch.dict(os.environ,{'AFTER_SALES_AUTH_MODE':'demo','KNOWLEDGE_ENABLED':'true','KNOWLEDGE_INDEX_MODE':'fake'},clear=True):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                self.assertEqual((await client.post('/internal/admin/knowledge/index',json={})).status_code,404)
