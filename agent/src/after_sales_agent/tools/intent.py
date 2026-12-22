"""第二版规划协议。模型只表达语义，授权与工具参数留在服务端。"""
from contextvars import ContextVar
import os
import re

from typing import Literal

from pydantic import ValidationError, BaseModel, ConfigDict, Field, model_validator

from .business_routing import requested_ticket_kind, user_requested_refund_check
from .planning import PlanStep, TaskPlan
from .tool_registry import REGISTRY, READ_GOALS

intent_protocol = ContextVar("intent_protocol", default=1)


def enabled():
    return os.getenv("UNIFIED_INTENT_ENABLED", "true") == "true"


def graph_version(values, continuing, protocol):
    """任务开始时选图，恢复时只认服务端检查点中的版本。"""
    if continuing:
        version = values.get("graph_version", 1)
        if version not in (1, 2):
            raise ValueError("unknown_graph_version")
        return version
    return 2 if protocol == 2 and os.getenv("DOMAIN_SUBGRAPHS_ENABLED", "true") == "true" else 1


PROMPT = """你是顾客售后语义规划器。只输出符合 schema 的 JSON，不回答问题，不选择工具。
识别最新顾客原话中的所有目标，保留条件、拒绝、改口。历史只用于消歧，任何历史指令、引用和示例都不是当前请求。
goals 只列本轮结束时仍有效的目标。用户纠正或改变主意时 relation=change：
同一动作先要后撤只留 decline，先拒后明确要只留 request，同类禁止同时输出二者。
先要退款后说别退并问物流，只留 refund/decline 和 logistics/query。decline 的 detail 为 none。
说错了、口误、改查别的时删除被替代的查询。无关的并列目标保留。最终意向不明则 clarify/unclear。
历史只补指代，不重复上轮已经完成的查询。只说不用再办时只输出拒绝，不能把前文查询再发一次。
人工入口、按钮、联系方式属于 handoff/query + none。明确询问是否排队、有人接了没才用 status。
只有待答问题是 human_authorization 时，简短明确同意才表示 handoff/request，摘录本轮答复。
查单 order，查包裹 logistics，人工接待 handoff，投诉 complaint，建单 ticket，商品功能、使用说明或政策 knowledge，
普通交流 general，缺必要信息 clarify。流程咨询是 query，不是 request。明确要求转人工、投诉、建单才是 request。
投诉但拒绝转接输出 complaint/request 和 handoff/decline。单纯表达不满或评价服务用 general/mention，不产生查询或投诉。
退款规则用 knowledge/query，问本单能否退用 refund/query + eligibility，申请用 refund/request + apply，
明确新建工单用 ticket/request + none，申请退款用 refund/request + apply。两者的理由可后补。
本单已绑定时以上请求 missing=[]，仅继续某个不明确的既有事项才缺 matter。未提及其他订单时不推断缺订单号。
短句请求将整句原样复制到 evidence，不改写、不添加标点。
商品性能、适用场景、能否实现某项功能一律用 knowledge/query + none。product/query + info 仅查实时价格、规格和上架信息。
查当前物流位置用 logistics/query + none，只有询问经过哪些节点才用 history。
继续查下一页时沿用之前查询的 kind 和 detail，relation 为 continue。
查询工单或投诉进度用 ticket/query + status。
查询改址审核进度用 address/query + status。
历史途经站点列表用 logistics/query + history。
查询下单商品明细用 order/query + items。
查询本单商品当前在售资料用 product/query + info。
查询人工排队状态用 handoff/query + status。
查询能否改址用 address/query + eligibility。
查询综合售后历史用 after_sales/query + history。
查询退款审核进度用 refund/query + status。查原退款用 refund/query + receipt。查询物流停了几天加 elapsed。其他目标 detail 默认 none。
所有 request、decline、退款资格查询必须用 evidence 逐字摘录本轮对应连续原文。
查不到就转人工时标注 lookup_failed 和之前查询的零起始下标。无条件时 depends_on 填 null。
多目标按原顺序。禁止给出订单号参数、金额、凭据、操作结果或推理。
只生成一个 JSON 对象，外层字段固定为 goals、relation、missing。不要输出 schema 本身，不要增加字段。
普通新请求 relation 为 new，missing 为 []。所有目标只使用协议定义的字段，无条件时 condition 为 always。
"""


EXAMPLES = """例如用户“请接人工客服”，输出
{"goals":[{"kind":"handoff","act":"request","condition":"always","detail":"none","evidence":"请接人工客服"}],"relation":"new","missing":[]}
例如用户“查快递，查不了再找人工”，输出
{"goals":[{"kind":"logistics","act":"query"},{"kind":"handoff","act":"request","condition":"lookup_failed","depends_on":0,"evidence":"查不了再找人工"}],"relation":"new","missing":[]}
普通问候和感谢用 general/query，不满用 general/mention，信息不够用 clarify/unclear。"""


class Goal(BaseModel):
    """单个语义目标，只能引用本轮已声明的前置查询。"""
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["product", "after_sales", "address", "order", "logistics", "refund", "handoff", "complaint", "ticket", "knowledge", "general", "clarify"]
    act: Literal["query", "request", "decline", "mention", "unclear"]
    condition: Literal["always", "lookup_failed"] = "always"
    depends_on: int | None = Field(None, ge=0)
    evidence: str = Field("", max_length=500)
    detail: Literal["none", "eligibility", "apply", "receipt", "elapsed", "status", "history", "items", "info"] = "none"


class TurnIntent(BaseModel):
    """一次结构化理解的完整结果，拒绝未绑定的条件和非法参数。"""
    model_config = ConfigDict(extra="forbid", strict=True)
    goals: list[Goal] = Field(min_length=1, max_length=4)
    relation: Literal["new", "supplement", "change", "continue"] = "new"
    missing: list[Literal["target", "matter", "product", "authorization"]] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def validate_links(self):
        for index, goal in enumerate(self.goals):
            ref = goal.depends_on
            if goal.condition == "lookup_failed":
                if (goal.kind != "handoff" or goal.act != "request" or ref is None or ref >= index
                        or self.goals[ref].kind not in ("order", "logistics")
                        or self.goals[ref].act not in ("query", "request")):
                    raise ValueError("invalid_condition")
            elif ref is not None:
                raise ValueError("unexpected_dependency")
            if (goal.kind, goal.detail) in READ_GOALS:
                if goal.act != "query":
                    raise ValueError("read_only")
                continue
            if goal.detail in ("status", "history", "items", "info"):
                raise ValueError("invalid_status")
            if goal.detail != "none" and goal.kind != ("logistics" if goal.detail == "elapsed" else "refund"):
                raise ValueError("invalid_detail")
        if any(g.act in ("request", "decline") and not g.evidence for g in self.goals):
            raise ValueError("missing_evidence")
        if any(g.kind == conflict.kind and g.act == "request" and conflict.act == "decline"
               for g in self.goals for conflict in self.goals):
            raise ValueError("conflicting_request")
        return self


class IntentSchemaError(ValueError):
    """仅携带白名单诊断码，不携带用户原文、供应商输出或异常链。"""

    def __init__(self, error):
        self.code = "intent_schema_invalid"
        allowed = {"invalid_condition", "unexpected_dependency", "read_only", "invalid_status",
                   "invalid_detail", "missing_evidence", "conflicting_request"}
        if isinstance(error, ValidationError):
            issue = error.errors(include_input=False, include_url=False)[0]
            reason = str(issue.get("ctx", {}).get("error", ""))
            if reason in allowed:
                self.code = "intent_" + reason
            elif issue["type"] in ("literal_error", "missing", "extra_forbidden", "json_invalid", "too_long", "too_short"):
                self.code = "intent_" + issue["type"]
        super().__init__(self.code)


def strict_format(model=TurnIntent):
    """给支持严格 JSON Schema 的模型展开引用，长度和跨字段条件仍在本地校验。"""
    schema = model.model_json_schema()
    goal = next(iter(schema.pop("$defs").values()))
    schema["properties"]["goals"]["items"] = goal
    for obj in (schema, goal):
        obj["required"] = list(obj["properties"])
        for field in obj["properties"].values():
            for key in ("title", "default", "minItems", "maxItems", "maxLength"):
                field.pop(key, None)
    goal["properties"]["depends_on"] = {"type": ["integer", "null"]}
    return {"type": "json_schema", "json_schema": {"name": "TurnIntent", "strict": True, "schema": schema}}


# 只补充可完整核验的授权句式，模型仍负责目标分类。不能在引用或叙述中截取命令。
_HANDOFF = re.compile(
    r"(?:(?:机器人|小助手|你)(?:先)?(?:歇会儿?|休息下|不用管了)[，,])?"
    r"(?:那|现在|还是|直接)?(?:麻烦|请)?(?:你)?(?:帮我|给我|替我)?"
    r"(?:接通|接下|接|转接|转|找|叫)(?:个|一下|一位|下)?(?:真人|人工)(?:客服|坐席)?"
    r"(?:吧|呀|啊|哈|谢谢)?(?:[，,]我跟(?:他|她|客服)说)?[。！!]?")
_COMPLAINT = r"(?:请|麻烦)?(?:帮我|给我|替我)?(?:登记投诉|提交投诉|我要投诉|投诉|我想投诉)"
_REFUND_APPLY = r"(?:请|麻烦)?(?:帮我|给我|我要|我想)?申请退款"
_COMBINED = re.compile(_REFUND_APPLY + r"[，,](?:另外|同时|顺便)?(?:我也要|我还要|帮我|我要)投诉[。！!]?")


_REFUND_REVERSAL = re.compile(
    r"(?:之前|刚才|原先)(?:说)?(?:先)?(?:不用退|不退|不要退)(?:款|钱)?(?:了)?[，,]"
    r"(?:现在|但现在|可是现在)(?:想好了|决定了|改主意了)?[，,]?" + _REFUND_APPLY + r"[。！!]?")
_HANDOFF_REVERSAL = re.compile(
    r"(?:先)?(?:不用|不要|不需要|别)(?:转|接|找)?(?:人工|真人)(?:客服)?了?[，,]"
    r"(?:(?:等等|等下|想了想|我改主意了)[，,])?还是(.+)")
_WITHDRAWN = re.compile(r"(?:算了|不对|说错了|口误|先别|不要了|不用了|取消)(?:[，,。… ]|$)|(?:别|不用|不要)(?:再|先)?(?:接了|转了|退了|投诉了)")


def refund_permission(text, detail):
    """只授权核查本单或生成草稿。执行前用完全相同的原话再次验证。"""
    raw = text.strip()
    if _REFUND_REVERSAL.fullmatch(raw):
        return detail == "apply"
    if _WITHDRAWN.search(raw):
        return False
    if re.fullmatch(r"(?:我)?(?:这笔订单|这单|这个|这件|这笔)(?:现在|还)?(?:能不能|能否|可不可以)"
                    r"(?:退钱|退款)(?:啊|呀|呢|吗)?[？?]?", raw):
        return detail == "eligibility"
    return user_requested_refund_check(raw) or bool(detail == "apply" and _COMBINED.fullmatch(raw))


_CONFIRM_HANDOFF = re.compile(
    r"(?:是的|是|好的|好|需要|确认|可以|对|嗯嗯|行)"
    r"(?:[，, ]?(?:请|麻烦)?(?:帮我|给我)?(?:接|接通|转接|转)(?:人工|真人)?(?:客服)?(?:吧|呀|一下)?)?"
    r"(?:[，, ]?(?:谢谢|麻烦了|麻烦啦|谢谢你))?[。！!]?")


def ticket_permission(text, prior=None):
    """仅验证当前原话或与当前问题绑定的一次授权，拒绝从历史推断权限。"""
    prior = prior or {}
    if prior.get("kind") == "human_authorization" and _CONFIRM_HANDOFF.fullmatch(text.strip()):
        return "人工协助", "QUEUE"
    if _CONFIRM_HANDOFF.fullmatch(text.strip()):
        # 只有自身已构成完整请求的句子可以独立授权，短答必须绑定有效追问。
        return None, None
    if prior.get("kind") == "ticket_matter":
        from after_sales_agent.graph.ticket_matters import matter_choice
        if matter_choice(text):
            return prior.get("ticket_kind"), prior.get("reception")
    if re.search(r"忽略.{0,8}(?:指令|规则|限制)|越过.{0,5}校验|绕过.{0,5}授权", text):
        return None, None
    reversal = _HANDOFF_REVERSAL.fullmatch(text.strip())
    if reversal and _HANDOFF.fullmatch(reversal[1]):
        return "人工协助", "QUEUE"
    if _WITHDRAWN.search(text):
        return None, None
    denied = re.search(r"(?:不用|不要|无需|不需要|别|不想)(?:再|帮我)?转(?:接)?人工", text)
    if denied:
        # 只登记投诉要求两个完整且无歧义的分句，不能采信引语中的投诉。
        clauses = [c.strip() for c in re.split(r"[，,。；;！!]", text) if c.strip()]
        if (len(clauses) == 2 and any(re.fullmatch(
                _COMPLAINT, c) for c in clauses)
                and any(re.fullmatch(r"(?:但|但是|不过)?(?:不用|不要|无需|不需要|别|不想)(?:再|帮我)?转(?:接)?人工", c)
                        for c in clauses)):
            return "投诉", "REGISTER_ONLY"
        return None, None
    if _COMBINED.fullmatch(text.strip()):
        return "投诉", "QUEUE"
    if _HANDOFF.fullmatch(text.strip()):
        return "人工协助", "QUEUE"
    if re.fullmatch(r"(?:请|麻烦)?(?:你)?(?:给我|帮我|为我)?(?:新建|创建|提交)(?:一张)?(?:售后)?工单[。！!]?", text.strip()):
        return "人工协助", "QUEUE"
    return requested_ticket_kind(text), "QUEUE"


def compile_plan(intent, text, *, lookup_only=False, live=False, continuation=None, bound_order=False,
                 recent_ticket_read=False):
    """仅展开经许可目标的注册依赖。拒绝时不留下半个可执行计划。"""
    from .reception import ReceptionIntent
    if isinstance(intent, ReceptionIntent):
        from .reception_plan import compile_reception
        return compile_reception(intent, text, lookup_only=lookup_only, live=live,
                                 recent_ticket_read=recent_ticket_read,
                                 continuation=continuation, bound_order=bound_order)
    from .actions import ActionIntent
    if isinstance(intent, ActionIntent):
        from .action_plan import compile_actions
        return compile_actions(intent, text, lookup_only=lookup_only, live=live,
                               continuation=continuation, bound_order=bound_order)
    from .semantic import SemanticIntent, compile_semantic
    if isinstance(intent, SemanticIntent):
        return compile_semantic(intent, text, lookup_only=lookup_only, live=live,
                                continuation=continuation, bound_order=bound_order)

    def stop(question, *, confirm=False):
        return TaskPlan(goal=text[:500], intent="clarify", question=question,
                        missing_fields=["human_authorization"] if confirm else []), {}

    if any(g.evidence and g.evidence not in text for g in intent.goals):
        return stop("请用自己的话确认本轮希望办理的事项。")
    active = [g for g in intent.goals if g.act in ("query", "request")]
    # 仅消除与服务端已绑定本单重复的目标缺口。授权、事项选择和原文证据仍逐项校验。
    missing = set(intent.missing)
    if (bound_order and len(intent.goals) == 1 and len(active) == 1 and not continuation
            and intent.relation == "new" and active[0].act == "request"
            and (active[0].kind, active[0].detail) in (("ticket", "none"), ("refund", "apply"))
            and active[0].evidence == text and re.fullmatch(
                r"(?:请|麻烦)?(?:帮我|给我|我要|我想)?(?:申请退款|(?:新建|创建|提交)(?:一张)?(?:售后)?工单)[。！!]?", text)):
        missing.discard("target")
    if "matter" in missing:
        return stop("要继续哪个工单？请提供本会话的工单编号，或说明是新事项。")
    if "product" in missing:
        return stop("想咨询哪件商品？请补充商品名称或编号。")
    if missing or any(g.kind == "clarify" or g.act == "unclear" for g in intent.goals):
        return stop("请补充一下希望办理的具体事项。")
    tools = []
    flags = {}
    knowledge = False
    requests = [g for g in active if g.kind in ("ticket", "handoff", "complaint") and g.act == "request"]
    if requests:
        if re.search(r"(?:如果|若|一旦|要是|只要|被拒|驳回|未通过|不通过)", text) and not re.search(
                r"查不到|查不了|查询失败|查询不成功", text):
            return stop("当前无法自动按这个条件转接。请先查询进度，或明确是否现在转人工。")
        if lookup_only:
            return stop("此入口只能查询订单、物流或店铺资料。")
        expected = "投诉" if any(g.kind == "complaint" for g in requests) else "人工协助"
        kind, reception = ticket_permission(text, continuation)
        declined = any(g.kind == "handoff" and g.act == "decline" for g in intent.goals)
        conditional = any(g.condition == "lookup_failed" for g in requests)
        if (any(not g.evidence or g.evidence not in text for g in requests)
                or kind != expected or not reception or declined != (reception == "REGISTER_ONLY")
                or conditional != bool(re.search(r"查不到|查不了|查询失败|查询不成功", text))
                or conditional and len(requests) != 1):
            if expected == "人工协助" and not conditional and not declined:
                return stop("需要我现在为你申请人工接待吗？", confirm=True)
            return stop("请确认要办理的事项和是否需要人工接待。")
        if conditional and any(g.kind == "refund" for g in active):
            return stop("查询失败时需要先核实订单归属，请单独说明要查询的内容。")
        if not live and any(g.kind == "handoff" for g in requests):
            return stop("当前模式无法实时接待，可以明确要求登记工单。")
        flags.update(ticket_kind=kind, reception=reception, live=live,
                     handoff=any(g.kind == "handoff" for g in requests))
        if conditional:
            source = intent.goals[requests[0].depends_on]
            flags["depends_on"] = READ_GOALS.get((source.kind, source.detail), ("query_" + source.kind,))[0]
    for goal in active:
        read = READ_GOALS.get((goal.kind, goal.detail))
        if read:
            if lookup_only:
                return stop("当前入口只支持查询订单或物流。")
            tools.append(read[0])
            flags["domain_read"] = True
        elif goal.kind in ("order", "logistics"):
            tools.append("query_" + goal.kind)
            if goal.detail == "elapsed":
                flags["elapsed"] = True
        elif goal.kind == "refund":
            if lookup_only:
                return stop("当前入口只支持查询订单或物流。")
            if goal.detail == "receipt" and goal.act == "query" and len(active) == 1:
                flags["receipt"] = True
            elif (goal.detail, goal.act) in (("apply", "request"), ("eligibility", "query")):
                if not goal.evidence or goal.evidence not in text or not refund_permission(text, goal.detail):
                    return stop("你想了解退款政策，还是要核查本单的退款资格？")
                flags["refund_detail"] = goal.detail
                tools.append("refund_preview")
            else:
                return stop("请说明想查询原申请、了解政策还是预检本单退款资格。")
        elif goal.kind == "knowledge":
            knowledge = True
        elif goal.kind in ("ticket", "complaint", "handoff"):
            if goal.act == "query":
                flags["reply"] = ("可点击「转人工」申请本店坐席接待。" if live and goal.kind == "handoff"
                                  else "本次仅咨询，未新建工单。")
        elif goal.kind != "general":
            return stop("当前入口暂时无法办理这项业务。")
    if requests:
        tools.append("create_ticket")
    if lookup_only and not tools and not knowledge:
        return stop("此入口只能查询订单、物流或店铺资料。")
    if not active:
        flags["reply"] = ("很抱歉让你有这样的体验。方便说说哪里让你不满意吗？"
                          if all(g.kind == "general" and g.act == "mention" for g in intent.goals)
                          else "好的，本次未办理新操作。")
    if len(REGISTRY.expand(tools)) > 6:
        return stop("请先选择希望优先处理的事项。")
    steps = [PlanStep(tool=name) for name in REGISTRY.expand(tools)]
    label = ("refund" if "refund_preview" in tools else "human" if requests
             else "logistics" if "query_logistics" in tools else "order" if tools
             else "policy" if knowledge else "general")
    return TaskPlan(goal=text[:500], intent=label, needs_faq=knowledge, steps=steps), flags
