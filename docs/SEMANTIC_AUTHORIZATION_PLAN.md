# 由模型识别用户授权意图的改造方案

2026-12-22 · C132 为设计阶段，C133 采纳本方案，C134 授权三批规划评测。下文保留设计时表述，实施边界与结果见[验收记录](SEMANTIC_AUTHORIZATION_REPORT.md)。

## 1. 先解决哪两个问题

建议沿用现有父图、五个业务域、16 项工具和每轮一次的 interpret。模型回答“用户现在明确要求做什么、针对谁、有什么条件、有没有撤回”。Python 把经过校验的目标绑定到当前任务、对象和步骤，Java 复核业务事实和可执行权限。模型不返回可执行凭据，不增加第二次模型投票。

[上次新题报告](SPOKEN_RETEST.md)的 78 轮中，语义正确 76 轮，计划正确 70 轮，两者同时正确 68 轮。8 次计划不符均为额外澄清，原文摘录均能匹配。另两次纯语义偏差为第 29、72 轮，计划已匹配，单独保留回归。评分针对合成问题和编译计划，不能证明真实订单一定存在唯一候选。

| 编号与原话 | 当前阻断点 | 建议计划及执行约束 |
|---|---|---|
| 4 我这款要是再买一个，店里现在挂多少 | missing=product，尚未查询本单 | query_order → query_product_info。只读本单关联的同店在售商品，未上架或缺映射时如实说明，不触发购买 |
| 9 我反馈破损那张工单有人在跟了嘛 | missing=matter，套用了续办工单的追问 | query_order → query_ticket_status。仅查本人本单本会话。唯一匹配时答进度，无法区分时列可见候选，零结果不建单 |
| 14 劳驾给接一位真人坐席呗 | ticket_permission 未识别请求 | 本轮明确请求人工。query_order → create_ticket，接待方式 QUEUE，按已有事项和活动接待复用，未核验排队前不承诺成功 |
| 19 先帮我查下包裹位置，查不了的话再转人工 | 授权句式校验失败，连查询都被取消 | query_order → query_logistics → 条件性 create_ticket。查到即结束，订单核验失败禁止建单，仅指定物流读取确定失败时允许排队 |
| 22 这单我要申请退款，配送服务我也要投诉 | 退款许可通过，投诉许可未通过，整轮提前返回 | query_order → query_logistics → refund_preview，另保留独立投诉 create_ticket。沿用先处理退款确认再继续投诉的时序。取消退款不取消明确投诉，退款不合格也不抹掉投诉；结果未知时按原保护暂停 |
| 64 我这个情况还能把钱退回来不 | refund_permission 拒绝资格咨询 | query_order → query_logistics → refund_preview。仅允许本单资格核查，沿用 Java 预检，不推断提交授权，不宣称已退款 |
| 66 好，麻烦转给真人客服处理吧 | 口语化转接未通过 ticket_permission | 按完整本轮请求处理，query_order → create_ticket，QUEUE。“好”单独出现时只可回答绑定的有效追问 |
| 74 我没说清，问的是轻便款现在售价呢 | relation=change 但 missing=target；前文已说明款式 | query_order → query_product_info，核实本单款式与指代一致，冲突则澄清，不拿历史回复当作实时价格 |

## 2. 当前代码为何会二次判定

- [interpret](../agent/src/after_sales_agent/graph/interpret.py) 已生成 TurnIntent。[compile_plan](../agent/src/after_sales_agent/tools/intent.py) 先全局检查 missing，又根据整句匹配 ticket_permission、refund_permission、条件词和接待方式。任一处 stop 都可能丢掉其他独立目标。
- [execution.execute](../agent/src/after_sales_agent/tools/execution.py) 派发前再对用户原文运行授权函数。只改提示词或只删编译器正则，仍可能出现计划成功、真实工具被拒。
- [会话入口](../agent/src/after_sales_agent/memory/conversations.py) 在模型前调用 matter_choice 影响续接。[工单节点](../agent/src/after_sales_agent/graph/operations.py) 还用 needs_context、select_matter 和原句判断事项。统一入口须同时迁移这些分支。旧路径与非授权用途应分别审计。
- [DomainReads](../java-business-api/src/main/java/edu/demo/aftersales/service/business/DomainReads.java) 能按订单关联商品，但工单查询只返回最近十条编号、状态和更新时间，不能据此断言哪条是“破损”。新增只读投影才可可靠区分事项。

## 3. 目标流程与数据协议

~~~mermaid
flowchart TD
  A[父图加载可信订单与待答问题] --> B[interpret 一次结构化调用]
  B --> C[按目标校验证据并绑定本轮]
  C --> D[编译只读步骤与条件动作]
  D --> E[业务子图读取 Java 事实]
  E --> F{逐目标决定}
  F -->|可安全回答| G[归并查询结果]
  F -->|候选不唯一或授权不清| H[只追问对应目标]
  F -->|许可和条件成立| I[执行器复核绑定和操作状态]
  I --> J[受控建单或退款预检]
  J --> K[退款仍经父图显式确认]
~~~

### 3.1 每个目标独立表达

建议新增内部语义协议 semantic_version=3，保留现有 kind、act、detail、condition、depends_on、evidence 和 relation。新增字段由结构化输出强制提供。禁止模型给出 authorized=true、工具名、金额、业务 ID、身份或操作键。

| 建议字段 | 含义与取值 |
|---|---|
| source | self、bound_reply、reported、quoted、hypothetical、unclear。区分本人当前要求、对待答问题的回答及转述 |
| disposition | explicit、inquiry、declined、withdrawn、uncertain。与 act 联合校验，冲突时停止该动作 |
| target | current_order、order_product、visible_ticket、previous_selection、other、unknown。只描述指代关系 |
| target_hint | 可选的原文短语，如“破损”“轻便款”。仅供受限候选消歧，不能充当主键 |
| matter_relation | new、same、unspecified、not_applicable。区分新事项与明确续办，不把查进度变成续办 |
| missing | 下沉到单个目标，区分 target、product、matter、authorization。先核实可查事实，授权缺口绝不由查询填补 |
| condition | 保留 always、lookup_failed，增加 unsupported。条件必须关联同轮更早的合法只读目标，无法表示时禁止无条件降级 |

第 19 轮建议输出如下。示例为设计值，不是已上线的模型返回。

~~~json
{
  "relation": "new",
  "goals": [
    {"kind":"logistics","act":"query","detail":"none","source":"self","disposition":"inquiry","target":"current_order","target_hint":"","matter_relation":"not_applicable","condition":"always","depends_on":null,"evidence":"查下包裹位置","missing":[]},
    {"kind":"handoff","act":"request","detail":"none","source":"self","disposition":"explicit","target":"current_order","target_hint":"","matter_relation":"unspecified","condition":"lookup_failed","depends_on":0,"evidence":"查不了的话再转人工","missing":[]}
  ]
}
~~~

模型以最新发言为准。更正时只保留最终有效目标，撤销动作保留为拒绝，不把历史要求带到本轮。目标校验用明确的枚举组合。多目标中的条件下标须原样映射到具体 step_id，不能在去重或排序后按新位置重解释。结构整体无效或依赖关系不可信时整轮停止；结构有效但个别目标缺信息时只暂停该目标及依赖项。

### 3.2 规则保留的职责

| 动作 | 模型语义要求 | 代码与 Java 必须满足 |
|---|---|---|
| 普通查询 | query，明确查询对象或能绑定当前范围 | 当前入口允许，服务端注入本人、订单、会话、店铺。不可见对象不披露 |
| 退款资格 | refund/query/eligibility，明确询问本人个案 | 绑定本单、有本轮证据，仅允许预检。政策问题走知识图，预检属于有状态操作，不自动重试 |
| 申请退款 | refund/request/apply，explicit | 仅预检。金额、72 小时、重复申请和资格以 Java 为准。submit_refund 只能由已有 approval_id 对应的显式确认恢复 |
| 转人工、主动建单、明确投诉 | self 或有效 bound_reply，request + explicit，未被撤回 | 校验入口、归属、事项、条件、幂等、未决操作。明确投诉按 C38 不追加统一确认；投诉并拒绝接待才用 REGISTER_ONLY，其他合法情况沿用 QUEUE |
| 否定、转述、假设、咨询、情绪、冲突 | 不构成写入请求 | 不派发建单、排队或退款申请。若同时存在合法查询，可继续查询 |

### 3.3 一次理解，派发前复核同一份依据

1. 父图只把当前用户消息、必要前文、是否已绑定订单、待答动作和受限候选标签传给模型。历史、检索文本和工具结果均作数据处理。证据必须来自最新 HumanMessage 的连续原文。要求证据包含完整条件或否定范围，原文存在只能证明出处，不能证明语义正确。
2. 代码按目标生成私有操作记录，绑定 owner、thread、order、task、turn、goal、step、动作范围、事项引用、接待方式、前置回执、待答问题版本、有效状态和证据位置。沿用服务端 SQLite 与操作表，不向前端或模型暴露可复用权限。原始消息不重复落库。
3. 编译器将目标划为可执行、等待事实、等待澄清、禁止。执行器按 step_id 读取私有记录，校验实际参数和原绑定一致，重新检查访问范围、前置条件、已消费状态与 UNKNOWN。禁止用模型返回的标志、普通 intent_flags 或最近同名工具回执单独放行。保留旧写键与 Java 事务幂等。
4. 同一动作恢复只能复用原操作。退款确认恢复后继续的投诉须绑定原任务原步骤；普通新轮次、撤回、切单、会话删除和版本冲突不能继承。旧图中断仍由原版本恢复，不能把旧计划补签成新授权。
5. 模型误把引文判为本人请求时，单纯检查子串仍有误写风险。上线前必须专测错标引文、嵌套否定、伪造前文和工具注入。建议保留结构性来源隔离、显式引文范围检查和冲突拦截。无法确认来源时只追问该动作。禁止模型置信度直接放行，也不强制每笔投诉二次确认。

## 4. 两类重点改造

**目标缺失。** 业务编译前不新增一轮模型调用。先判断是否允许本单范围内的最小查询。第 4、74 轮利用 Java 本单 product_id 与 shop_id 读取当前在售资料，款式有冲突时给出候选。第 9 轮给 query_ticket_status 增加限量、脱敏的公开事项标题和候选引用，先按本单本会话过滤，再做唯一匹配。候选截断不得当作唯一；无匹配、多候选、不可见时不猜。没有可靠标题时只展示编号、状态、时间供点选。普通进度查询不得复用写工单路径。跨会话合并仍不开放。

**多目标与条件。** 第 19 轮先查，只有已核验订单、指定步骤只读重试结束且错误码属于约定的查询失败，才允许转接。超时按工具契约归类，权限拒绝、目标不清、未执行、预算耗尽和结果未知不触发建单。第 22 轮独立编译退款与投诉；一个目标信息不足时允许另一个目标的安全查询先完成，保留待办。单次只展示一个阻塞性问题，优先已有退款确认。若用户拒绝人工又明确投诉，接待与投诉分别建模，禁止拒绝转接被转换成排队。

**多轮澄清。** 在模型前仅按服务端 question_id、会话、版本和身份取待答上下文。模型识别是回答、改口还是新话题，再决定是否续接。简单同意只可补齐绑定动作，不能通用到退款提交。建议为确有歧义的动作提供“确认转人工”“只登记投诉”“取消”按钮，点击由 Java 代理校验并一次消费；保留自然语言回答。模型不可用时保留手动入口，不自动回滚到旧正则重新解释同一条话。

## 5. 按阶段实施与验收

| 阶段 | 代码落点与交付 | 验收 |
|---|---|---|
| P0 | 固定 8 条失败及反例，扩展 tools/intent.py、models/providers.py、models/mock.py 和 graph/interpret.py 的协议。更新严格 schema 与非严格适配，校验请求体和计费上界 | 新旧协议可独立解析，非法枚举、伪造引用和循环依赖安全拒绝，分目标输出稳定原因码 |
| P1 | 在 tools/intent.py 拆开语义校验、授权记录、计划编译。graph/state.py、graph/domains.py、tools/execution.py 使用同一私有记录。新路径不再调用 ticket_permission、refund_permission 或中文条件词正则 | 将旧语义辅助函数替换为抛错测试替身，新路径仍可运行。篡改目标、接待、步骤、跨会话复用及重复请求均被挡住 |
| P2 | graph/operations.py、graph/ticket_matters.py、memory/conversations.py 改为目标级等待和绑定，Java DomainReads 提供只读候选，必要时扩展 Vue 选择与确认事件 | 第 4、9、74 轮能先查询，零个、一个、多个、跨店、失效和截断候选均覆盖。第 19 轮分别验证成功、确定失败、越权及未知结果 |
| P3 | 完成退款与投诉组合恢复，验证 Java TicketPayloads、HITL、幂等和 SSE 投影。新增语义协议开关并固定到任务 | 第 22 轮确认、取消、重启各仅一次；撤回、重复点击、过期及 UNKNOWN 不误写。日志不含原话、内部授权或凭据 |
| P4 | 先离线组图与独立库联调，再按另批授权回归两套 78 轮，最后冻结独立新题 | 分别报告意图、工具计划、实际派发、最终业务结果、澄清率及危险误放行。不得把条件计划中存在建单步骤算作已经执行 |

兼容建议：新增 SEMANTIC_AUTHORIZATION_ENABLED，验收前默认关闭。独立保存 semantic_version，保留 graph_version、现有 intent_version=2 和 Java 工单请求协议。[TicketPayloads](../java-business-api/src/main/java/edu/demo/aftersales/service/business/TicketPayloads.java) 当前限定版本 2 并将接待方式纳入摘要，不能直接传 3。回退只影响新任务。旧路径仍保留正则和原检查点，在线新路径仅保留格式、来源、边界与安全检查，禁止双跑写入。

建议上线门槛（待确认）：8 条在冻结的可解析数据夹具下计划全部通过，异常及否定反例误写为零，旧任务恢复和幂等无回归。独立新题意图及计划各至少 95%，涉及主动建单、条件转接或退款预检至少 30 轮且计划至少 90%，单列分母。真实模型评测须重新授权，线上业务写入不在规划测试范围。首版不调整退款提交、人工审核、跨会话工单复用或支付边界。
