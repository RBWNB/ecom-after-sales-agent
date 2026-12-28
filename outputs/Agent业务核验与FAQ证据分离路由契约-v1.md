# Agent 业务核验与 FAQ 证据分离路由契约 v1

> **历史资料**　原图展示 FAQ 与业务核验分离的设计来源。当前默认路径包含统一语义入口、有限闲聊和领域调度，见[工作流](../docs/ARCHITECTURE.md#3-当前-agent-流程及目标差距)。

**日期：** 2026-10-21；实现进展更新于 2026-10-22  
**阶段：** 路由、FAQ 检索和证据核验已接入 LangGraph MVP；FAQ/Java 联合答复及来源展示已接入原型界面（2026-10-23）
**关联决策：** FAQ/RAG `partial` 边界、退款 Java 预检和提交前 HITL 已由用户确认

> **2026-10-28交接说明：** 本文保留分离路由契约和阶段实现记录。当前版本、数据库与实际主图调度见 [ARCHITECTURE](../docs/ARCHITECTURE.md)；业务库已选定并接入，不再待选。投诉措辞、模型自主规划和记忆等缺口见 [DECISIONS](../docs/DECISIONS.md)，不能从目标契约推定已完整实现。

## 目标

Agent 必须分别回答两个问题：

1. **FAQ 证据是否支持政策答复？** 由 `search_faq` 与 `evidence_check` 给出。
2. **当前用户问题是否必须读取 Java 业务事实或执行 Java 预检？** 由业务路由计划给出。

这两个信号相互独立。FAQ `supported` 不代表订单状态、退款资格或金额已经核验；FAQ `partial` 也不意味着要先问用户一个 Java 服务能够查询的事实。

## LangGraph 状态契约

以下是图内结构，不是模型可自由填写的业务事实，也不直接作为面向用户的 API 字段：

```json
{
  "faq_query_required": true,
  "faq_support_status": "partial",
  "faq_evidence": [
    {
      "doc_id": "FAQ-DEMO-001",
      "quote": "物流轨迹连续 3 个自然日没有更新时，可以发起模拟退款资格预检。"
    }
  ],
  "unsupported_aspects": ["当前订单是否满足退款预检条件"],
  "business_check_required": true,
  "required_business_tools": ["query_order", "query_logistics", "refund_preview"],
  "business_check_status": "pending",
  "business_facts": {}
}
```

| 字段 | 类型/枚举 | 写入方 | 约束 |
|---|---|---|---|
| `faq_query_required` | boolean | 意图规划节点 | 是否需要查政策知识；与 Java 工具需求分开判定 |
| `faq_support_status` | `not_checked` / `supported` / `partial` / `unsupported` / `verification_error` | 证据核验节点 | 只描述 FAQ 来源的支持程度；不能批准、拒绝或提交业务动作 |
| `faq_evidence` | 来源 ID + 原文片段列表 | 证据核验节点，应用侧校验 | 每条 ID 属于本轮候选；引文是来源文本精确连续子串 |
| `unsupported_aspects` | 字符串列表 | 证据核验节点 | 说明来源未覆盖的具体政策点，不包含模型隐藏推理 |
| `business_check_required` | boolean | 业务路由计划，经 Python 安全门校验 | 表示最终答复前仍有 Java 事实/规则必须核验；不得由 FAQ 状态推导 |
| `required_business_tools` | 已注册 Java 工具名列表 | 业务路由计划，经工具 allowlist 校验 | 仅允许当前用户和订单上下文；模型参数不能切换用户/订单 |
| `business_check_status` | `not_required` / `pending` / `completed` / `failed` | Agent 图节点 | 工具失败或必需工具未完成时不得声称个案结论 |
| `business_facts` | Java 工具结构化结果 | Java 工具节点 | Java 是订单、物流和规则预检事实的权威来源；模型只可解释/汇总 |

## 必须触发 Java 核验的场景

当回答用户的**个案事实或业务动作**需要当前系统数据时，规划器必须把 Java 检查列入计划，Python 在最终答复前强制检查其完成状态：

- 当前会话的订单状态、付款金额、订单归属或物流状态：`query_order` / `query_logistics`。
- 用户问“我的订单是否符合退款条件”、要求系统替其查询/预检退款资格，或明确要求开始退款预检：`refund_preview`；按工具依赖先获取必要订单/物流事实。
- 用户问一个不涉及具体订单的通用政策问题，例如“物流停滞几天可申请预检”：只需 FAQ 证据，除非 Agent 要实际替用户发起预检。
- 用户要求退款表单/申请：调用 Java 预检生成草稿；`submit_refund` 不暴露为模型可任意调用的工具。

规划器可以由模型提出结构化计划，但不得让模型成为唯一的强制工具判定者。代码侧 `resolve_required_tools` 需根据原始用户请求和可信会话上下文应用固定业务规则，再与模型计划合并：强制项由守卫补齐，工具名由 allowlist 验证，依赖顺序由代码确定。用户要求查询当前订单/物流、当前订单退款资格/金额或实际开始预检时，守卫必须设置 `business_check_required=true` 并生成必需 Java 工具；`evidence_check` 不负责填写或清除此信号。检索到多少 FAQ、分数多高都不能绕过 Java 事实核验。

## 推荐 MVP 图流程

首版按顺序执行，便于检查时间线、保存 checkpoint 和定位失败；FAQ 检索与 Java 查询以后可并行优化，不能改变最终答复前的汇合门。

```mermaid
flowchart TD
  A[用户请求] --> B[route_plan：拆 FAQ 诉求与 Java 业务需求]
  B --> C{需要 FAQ 政策吗？}
  C -- 是 --> D[search_faq]
  D --> E[evidence_check：supported / partial / unsupported]
  C -- 否 --> F[business_guard：检查 Java 需求]
  E --> F
  F --> G{需要 Java 个案事实或预检吗？}
  G -- 是 --> H[执行 required_business_tools]
  G -- 否 --> P[final_answer：组合已验证 FAQ]
  H --> I{Java 核验完成？}
  I -- 否/失败 --> J[安全说明：个案结论无法核实]
  I -- 是 --> K{计划中含 refund_preview？}
  K -- 否 --> P
  K -- 是 --> Q{Java 预检合格？}
  Q -- 是 --> L[生成可编辑退款草稿]
  L --> M[HITL：用户确认或取消]
  M -- 确认 --> N[Java 重验并提交模拟申请]
  M -- 取消 --> O[返回取消结果，不写申请]
  Q -- 否 --> P
  J --> P
```

若问题不需要政策 FAQ，则 `faq_support_status=not_checked`，不会把它误写成 `unsupported`。若同时存在 FAQ 和业务需求，两个分支完成后由答复节点组合来源事实和 Java 事实。

## 路由矩阵

| FAQ 支持状态 | Java 核验 | 后续处理 |
|---|---|---|
| `supported` | 不需要 | 仅依据有效引用回答政策问题 |
| `supported` | 需要 | **先完成 Java 核验**，再将一般政策和个案事实合并说明；不允许直接按 FAQ 结束 |
| `partial` | 不需要 | 引用有用事实，准确说明缺口，并给出澄清/其他选项；只在缺失信息必须由用户提供时提问 |
| `partial` | 需要 | 先查询 Java 已有事实；查询后仍缺少的政策点再明确说明，不重复向用户索取系统已有数据 |
| `unsupported` | 不需要 | 告知已审核政策知识缺少依据，提供可选操作；只有用户主动选择转人工时建单 |
| `unsupported` | 需要 | 先核实可查询的订单/物流事实；不把事实核验扩展为 FAQ 未支持的退款、赔偿或改地址规则 |
| `verification_error` | 任意 | 不引用未验证证据，不按 `supported` 放行；业务工具需求仍独立执行，答复中标明政策证据暂时无法核验 |

## 退款与人工工单硬边界

- Java `refund_preview` 是资格/金额/表单草稿的唯一事实来源。模型和 FAQ 不可判定资格或金额。
- `eligible=true` 只允许展示退款表单；用户可编辑获准字段，金额等只读字段由 Java 返回。图在表单处执行 `interrupt`。
- 只有收到用户 `confirm` 后才调用 Java `submit_refund`；提交接口再次校验预检凭据、订单和规则。取消时不写申请。模型没有直达提交工具权限。
- FAQ 不命中、证据 `partial` / `unsupported`、Java 工具失败或 Agent 判断“最好人工处理”，都不能自动创建工单。只有用户明确投诉/主动请求人工时才调用 `create_ticket`。

## 执行时间线事件

事件流应展示可审计的动作和结果摘要，不展示隐藏推理文本：

1. `route_plan` / `business_check_planned`：是否需要 Java、必需工具列表及稳定原因码。
2. `search_faq_started`、`search_faq_result`：检索词、候选 ID、标题/版本与距离。
3. `evidence_check_result`：FAQ 状态、合法引用 ID、引用校验是否通过、未覆盖点。
4. 每个 Java 工具的 `tool_start` / `tool_result`，以及 `business_check_completed` 或 `business_check_failed`。
5. `approval_required`、`approval_decision` 和最终提交/取消结果。

## MVP 验收情景

- “物流停滞几天可发起退款预检？”：FAQ 可以 `supported`；不得查询或声称某个用户订单符合。
- “我的包裹卡五天，帮我查退款资格”：即使 FAQ 为 `supported`，`business_check_required=true`；必须调用 Java 查询/预检后才能给个案结论。
- “保修咨询通过后维修要几天/收费吗？”：引用范围事实并说明细节未覆盖，`partial`；如不涉及当前订单事实，不需要 Java。
- “已签收但我没收到，怎么申请快递赔偿？”：先查询订单/物流；FAQ 无赔偿依据时，不承诺赔偿，提供选项但不自动建单。
- Java 预检符合：返回表单并暂停；只有用户确认才提交。Java 预检不符合、失败或用户取消均不创建退款申请。
- 用户只问“这件商品质量问题怎么处理”：若 FAQ 已给出保存商品、说明问题、工单人工核查等步骤，按已引用事实答复；不要为没问到的地址/时效擅自增加缺口。

## 当前实现与边界（2026-10-22）

- [AgentState 与 LangGraph 主图](../agent/src/after_sales_agent/graph/workflow.py)已增加 `faq_query_required`、`faq_support_status`、`faq_evidence`、`business_check_required`、必需工具、业务核验状态和结构化 `business_facts`。每轮业务事实只从最后一条用户消息之后的工具结果计算，避免沿用上一轮查询结果。
- [业务路由规则](../agent/src/after_sales_agent/tools/business_routing.py)依据原始用户请求生成初版确定性计划：通用退款期限/条件问题不读取订单；当前订单或物流查询补齐 Java 工具；个案退款按 `query_order → query_logistics → refund_preview` 排序；工单只由明确的转人工/建单请求触发，单纯投诉不自动建单。
- LLM 只收到本轮路由允许的工具集合；其工具计划会与代码强制项合并、去重，并按固定依赖顺序执行。守卫以当前轮 `ToolMessage` 检查必需工具；工具失败时停止后续工具并给出安全答复。订单/用户身份仍由可信会话上下文覆盖工具参数。
- 本节记录 2026-10-22 的实现状态；FAQ 已接入的更新见下方 2026-10-23。
- 退款路径保留 Java 预检、表单 `interrupt`、用户确认后再提交的 HITL；退款预检中的令牌不进入公开工具结果。人工工单仍要求用户明确请求。
- 主图新增/使用 `route_plan`、`business_check_planned`、`business_check_completed`、`business_check_failed` 和 Java 工具起止事件。
- 当前关键词/正则规则是可审查的 MVP 路由器，不是语义分类器；未覆盖的表达后续要通过场景集补齐。

## FAQ 主图接入更新（2026-10-23）

- LangGraph 执行顺序为 `route_plan → search_faq → evidence_check → business_guard → agent`；无需 FAQ 时从路由直接进入业务守卫。FAQ 检索和 Java 业务检查按顺序执行，最终答复前汇合。
- `search_faq` 使用 ChromaDB `1.5.9` 本地持久集合 `after_sales_faq_demo_v01`，只检索 `review_status=approved` 且 `active=true` 的记录，取 Top-3，并保留来源 ID、标题、版本、文本和距离。
- 查询向量通过独立 `DashScopeQueryEmbedder` 请求 `text-embedding-v4` / 1024 维；默认索引目录为项目 `work/rag-eval/chroma`，可用 `FAQ_CHROMA_PATH` 覆盖。集合名可用 `FAQ_COLLECTION_NAME` 覆盖；API 地址、模型和维度可经相应环境变量覆盖。
- `evidence_check` 调用此前已校准的证据核验图。应用侧再次检查引用 ID 属于本轮候选、引文为来源文本的精确连续子串；仅把二次校验通过的证据写入 `faq_evidence`。无候选为 `unsupported`；检索或模型调用失败为 `verification_error`。
- Java 工具守卫仍独立于 FAQ 状态。混合问题先完成 FAQ 核验再执行必要 Java 工具；退款资格与金额必须来自 Java，符合条件后仍先展示表单并等待 HITL 确认。业务服务失败时可说明已验证的通用政策引用，但不提供当前订单的个案结论。
- SSE 事件包括 `search_faq_started`、`search_faq_result`、`evidence_check_result` 和原有业务路由、Java 工具、规则、HITL 事件。核验事件会附合法引用卡片及未覆盖点，不输出隐藏推理；最终答复事件也携带来源信息供聊天消息展示。
- Vue 聊天原型在答复下展示来源标题、版本、来源位置和精确引文；执行时间线展示候选 FAQ 与距离、证据等级、未覆盖点和 Java 工具链。
- `AGENT_MODEL_PROVIDER=qwen` 时 FAQ 核验使用已选 Qwen Plus。离线 `mock` 适配器对候选证据采取 fail-closed，避免把 mock 结果误当成模型核验结论。
- 本轮语法检查、Vue 生产构建和 fake retriever/evidence adapter 图级冒烟通过。未连接百炼 API；当前进程没有 `DASHSCOPE_API_KEY`，因此本轮没有验证线上 embedding、Qwen 证据判断或真实 Chroma 查询请求。

## 数据库设计启动时机

该段原先说明进入数据库设计的时机：工具接口/图状态稳定后、替换内存前。此阶段现已完成：用户确认MySQL8.4.13/InnoDB、MyBatis-Plus3.5.17、Flyway及WebFlux阻塞池方案，business-mysql模式的九表已落地；SQLite checkpoint和Chroma继续独立。详细物理/验证记录见 [数据库文档第11、12节](数据库概念模型与表关系草案-v1.md)。
