"""有限闲聊仅按受控类别选取本地短句，不接触顾客原文、业务上下文或模型。"""
from random import choice
from typing import TypedDict

from langchain_core.messages import AIMessage
from langgraph.graph import END, START, StateGraph

from .events import _event


class ChatInput(TypedDict):
    """父图只投影本轮类别和可介绍的能力范围。"""
    chat_kind: str
    chat_scope: str


class ChatOutput(TypedDict):
    """父图单独发布已选定的话术，避免重复合并事件。"""
    chat_reply: str


class ChatState(ChatInput, ChatOutput, total=False):
    """本轮子图的候选短句，不回传父图。"""
    options: tuple[str, ...]


REPLIES = {
    "greet": ("我在呢，有什么可以帮你的？", "你好呀，我是小应。今天想问点什么？", "在的，你说吧。"),
    "identity": ("我是店铺的 AI 客服小应。", "我叫小应，是这里的 AI 客服。"),
    "thanks": ("不客气，祝你今天顺顺利利！", "不用谢，很高兴能帮上忙。", "不客气呀！"),
    "bye": ("再见，祝你今天愉快！", "回头见，有需要再来找我就好。"),
    "banter": ("我这个 AI 也能陪你聊两句呀。", "和你聊两句也挺有意思的。", "哈哈，小应在听呢。"),
    "empathy": ("听起来挺糟心的。愿意说说遇到了什么吗？", "辛苦你了。要是愿意，可以跟我说说。",
                "听起来你有些不愉快，我在听。"),
    "redirect": ("这件事我帮不上忙。我可以帮你了解本店的购物和售后服务。",
                 "我能帮忙的范围是本店的购物和售后问题。"),
}

CAPABILITIES = {
    "lookup": ("这里可以帮你查看这笔订单和物流进度。", "我能帮你查本单的订单信息和包裹进度。"),
    "order": ("我能帮你查订单、看物流，也可以介绍售后流程。", "想看物流进度、核对订单或了解售后流程，都可以问我。"),
    "shop": ("可以问我本店的商品和售后问题。", "我可以帮你了解本店的商品和服务。"),
}


def chat_options(state: ChatInput):
    """仅接受内置类别，能力说明必须符合入口权限。"""
    scope, kind = state["chat_scope"], state["chat_kind"]
    if scope not in CAPABILITIES:
        raise ValueError("invalid_chat_scope")
    if kind == "capability":
        return {"options": CAPABILITIES[scope]}
    if kind == "redirect" and scope == "lookup":
        return {"options": ("这里仅能帮你查询本单和物流。", "这个请求超出了本单查询的范围。")}
    if kind not in REPLIES:
        raise ValueError("invalid_chat_kind")
    return {"options": REPLIES[kind]}


def build_service_chat():
    """编译独立的本地短句子图，不保存跨轮记忆。"""
    child = StateGraph(ChatState, input_schema=ChatInput, output_schema=ChatOutput)
    child.add_node("validate", chat_options)
    child.add_node("select_reply", lambda state: {"chat_reply": choice(state["options"])})
    child.add_edge(START, "validate")
    child.add_edge("validate", "select_reply")
    child.add_edge("select_reply", END)
    return child.compile(name="service_chat")


async def publish_chat(state):
    """在父图统一产生公开消息和完成状态，消费本轮临时字段。"""
    answer = state["chat_reply"]
    return {"messages": [AIMessage(content=answer)], "final_answer": answer, "task_status": "COMPLETED",
            "events": [_event("assistant_message", content=answer, citations=[])],
            "chat_kind": "none", "chat_scope": "", "chat_reply": ""}
