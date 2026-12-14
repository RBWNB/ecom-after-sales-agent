"""登录模式下用 Java 的持久接待状态协调聊天、历史投影与闲置清理。"""
from after_sales_agent.service_auth import java_client


class HandoffClient:
    """只使用内部凭据访问 Java，在同一线程锁内复核会话接待归属。"""

    def __init__(self, base_url):
        self.base_url = base_url

    async def request(self, method, path, owner, thread, *, body=None, **params):
        async with java_client(base_url=self.base_url, timeout=6) as client:
            response = await client.request(method, "/internal/handoffs/" + path,
                                            params={"customer": owner, "thread": thread, **params}, json=body)
            response.raise_for_status()
            return response.json() if response.content else None

    async def project(self, store, owner, thread):
        """幂等补读公开消息。人工消息不放入 LangGraph 模型上下文。"""
        await self._project_chat(store, owner, thread)
        after = await store.handoff_cursor(thread, "refund-review")
        while True:
            rows = await self.request("GET", "refund-history", owner, thread, after=after)
            await store.append_events(thread, [{
                "event_id": "refund-review:" + str(row["event_id"]), "type": "handoff_message",
                "content": row["content"], "sender_role": "SYSTEM", "sender_name": "退款审核",
                "timestamp": row["created_at"],
            } for row in rows], owner_id=owner)
            if len(rows) < 100:
                return
            after = rows[-1]["event_id"]

    async def _project_chat(self, store, owner, thread):
        after = await store.handoff_cursor(thread)
        while True:
            rows = await self.request("GET", "history", owner, thread, after=after)
            if not rows:
                return
            await store.append_events(thread, [{
                "event_id": "handoff:" + str(row["event_id"]), "type": "handoff_message",
                "content": row["content"], "sender_role": row["sender_role"], "sender_name": row["sender_name"],
                "timestamp": row["created_at"],
            } for row in rows], owner_id=owner)
            if len(rows) < 100:
                return
            after = rows[-1]["event_id"]
