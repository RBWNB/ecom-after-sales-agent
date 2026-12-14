"""以模拟的内部 HTTP 接口检查店铺导览生成，不访问外部服务。"""
import json
import unittest
from unittest.mock import AsyncMock
import httpx
from after_sales_agent.services.storefront_welcome import prepare_welcome


class WelcomeTests(unittest.IsolatedAsyncioTestCase):
    """只允许选择当前候选，以测试替身覆盖空库、非法选择及编号越界。"""

    async def test_selection(self):
        posts = []
        topics = []

        def handle(request):
            if request.method == "GET":
                return httpx.Response(200, json={"revision": "current", "topics": topics})
            posts.append(json.loads(request.content))
            return httpx.Response(204)

        generate = AsyncMock(return_value={"greeting": "您好，先看看《问题》", "indices": [0], "answer": "untrusted"})
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(handle)) as client:
            self.assertFalse(await prepare_welcome(client, "shop", generate))
            generate.assert_not_awaited()
            topics.append({"question": "如何保养？", "answer": "店铺答复"})
            self.assertTrue(await prepare_welcome(client, "shop", generate))
            generate.assert_awaited_once_with(["如何保养？"])
            self.assertEqual(posts, [{"revision": "current", "greeting": "您好，先看看《问题》", "indices": [0]}])
            generate.return_value = {"greeting": "您好，先看看《问题》", "indices": [1]}
            with self.assertRaises(ValueError):
                await prepare_welcome(client, "shop", generate)
            self.assertEqual(len(posts), 1)
