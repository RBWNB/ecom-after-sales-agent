"""Check the portal trust boundary with local ASGI and Java client substitutes."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

from after_sales_agent.api import app
from after_sales_agent.service_auth import INTERNAL_HEADER, java_client


class ServiceAuthTests(unittest.IsolatedAsyncioTestCase):
    """Check that the shared service credential grants access only in portal mode."""

    async def test_admin_projection_requires_an_authenticated_service_boundary(self):
        listing = AsyncMock(return_value={"items": [], "next_cursor": None})
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
            with patch.object(app.state, "conversations", SimpleNamespace(listing=listing), create=True):
                with patch.dict(os.environ, {"AFTER_SALES_AUTH_MODE": "demo"}):
                    response = await client.get("/internal/admin/sessions?user_id=fixture")
                    self.assertEqual(response.status_code, 404)
                with patch.dict(os.environ, {"AFTER_SALES_AUTH_MODE": "sa-token", "AFTER_SALES_INTERNAL_TOKEN": "a" * 32}):
                    response = await client.get("/internal/admin/sessions?user_id=fixture")
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual((await client.get("/agent/sessions?user_id=fixture&order_id=fixture")).status_code, 403)
                    response = await client.get("/internal/admin/sessions?user_id=fixture", headers={INTERNAL_HEADER: "a" * 32})
                    self.assertEqual(response.status_code, 200)
        listing.assert_awaited_once_with("fixture", None, cursor=None, limit=20)

    async def test_java_client_includes_internal_header_only_in_portal_mode(self):
        def response(request):
            return httpx.Response(200, json={"token_present": INTERNAL_HEADER in request.headers})

        for mode, expected in (("demo", False), ("sa-token", True)):
            with self.subTest(mode=mode), patch.dict(os.environ, {
                    "AFTER_SALES_AUTH_MODE": mode, "AFTER_SALES_INTERNAL_TOKEN": "a" * 32}):
                async with java_client(base_url="http://fixture", transport=httpx.MockTransport(response)) as client:
                    result = await client.get("/internal/faqs")
                    self.assertEqual(result.json(), {"token_present": expected})
