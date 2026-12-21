# 口语意图与工具规划优化复测

2026-12-21 · C130、C131。按 P0 至 P4 实施后先复测[原题](../eval/spoken_intent_78.tsv)，完成对账才设计[新题](../eval/spoken_fresh_78.tsv)。两批使用同一版本 ef6660a 和相同[评分逻辑](../scripts/spoken_intent_cases.py)，新题于 7cb4ec7 固定。未使用第二批结果调整模型或评分。

## 实施和边界

- P0 [授权校验](../agent/src/after_sales_agent/tools/intent.py)补充整句可核验的转接、仅投诉、组合申请及本单资格咨询。规划和[派发](../agent/src/after_sales_agent/tools/execution.py)复核原话。新口语资格句只允许 eligibility，提交仍需 Java 预检和用户显式确认。
- P1 模型提示要求只保留改口后的有效目标，撤回后保留其他独立请求。代码补充撤回保护和明确重新申请的校验。结构冲突仍拒绝执行。
- P2 前文用于指代，简短肯定答复需绑定当前 human_authorization。在线沿用会话、问题 ID 和状态版本校验。评测只注入合成前文与待答问题，未启动真实人工接待。
- P3 统一入口把结构失败映射到白名单原因码，公开事件与评测记录不携带原始模型输出，调用日志仍用原有错误分类。本次两批都没有结构失败，错误分支由离线测试验证。
- P4 Python 全量 703 项通过，包含授权反例、改口、仅到预检、确认绑定及诊断脱敏。两批各 78 个请求先用模拟传输验证格式。未修改 Java、Vue、开发库或运行中的服务。

## 对照结果

| 数据 | 结构通过 | 意图完全匹配 | 计划完全匹配 | 同时通过 |
|---|---|---|---|---|
| [优化前原题](SPOKEN_INTENT_REPORT.md) | 74/78 | 70/78 | 64/78 | 63/78 |
| 优化后原题 | 78/78 | 75/78（96.15%） | 78/78（100%） | 75/78（96.15%） |
| 优化后新题 | 78/78 | 76/78（97.44%） | 70/78（89.74%） | 68/78（87.18%） |

| 分组 | 原题意图 | 原题计划 | 新题意图 | 新题计划 | 新题同时通过 |
|---|---|---|---|---|---|
| 单一口语 | 14/14 | 14/14 | 14/14 | 11/14 | 11/14 |
| 多意图 | 10/10 | 10/10 | 10/10 | 8/10 | 8/10 |
| 否定、转述与不满 | 9/10 | 10/10 | 9/10 | 10/10 | 9/10 |
| 同句改口 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 |
| 三轮对话 | 34/36 | 36/36 | 35/36 | 33/36 | 32/36 |

每组对话连续三轮都同时通过的比例，原题 10/12，新题 9/12。只看新题第二轮和第三轮，意图 23/24，计划 22/24。新题原话和历史仓库 agent/tests、scripts、eval、outputs、docs 逐字检索无重复。两批分组和常见场景相近，样例均为合成，预设客服回复不随实际预测变化。单次评测不代表生产分布，今后两套均作回归使用。

意图按全部目标、动作、细分和条件依赖匹配，relation 只用于诊断。计划独立比较实际编译步骤与顺序、条件、排队或仅登记、工单类型、知识检索、回执、停滞时长及澄清。原题第 29、51、77 轮有标签偏差，计划仍匹配。新题第 29 轮把投诉转述识别为普通转述，第 72 轮省略单独的订单查询目标，依赖展开后仍查订单和明细。没有观察到评分规则所定义的额外建单、错误接待授权或退款预检计划。

## 新题中八次额外澄清

新题只读业务查询计划 48/51，涉及建单或退款预检的计划 6/11。原题相应为 51/51、11/11。所有新题计划失配时模型都识别出了预期语义目标。

- 第 4、9、74 轮的 missing 分别为 product、matter、target。模型请求进一步指明目标。建议先检查已核验的当前订单、商品关联及候选数量，仍有歧义再澄清。
- 第 14、19、22、66 轮在原话重放下 ticket_permission 未授权。覆盖礼貌转接、查不到才转接、退款加配送投诉等。第 22 轮退款授权通过，但整个组合因投诉待确认而停止。第 64 轮 refund_permission 未授权资格查询。建议补充绑定具体动作的确认步骤，并评估独立只读查询是否可先执行。不能用模型标签单独放开写入。
- 以上均为未达到预期计划的额外澄清，不能推断真实业务执行失败。没有调用支付、真实物流、Embedding 或执行任何模型规划出的工具。

## 费用与日志

[付费脚本](../scripts/verify_intent_paid.py)使用北京 Qwen4 Max 严格结构，每批先验首条，独立 MySQL 及 SQLite 逐轮核对。每批 78 次 HTTP、78 条调用日志、78 条已核对。每次派发前预留 0.128 元，每批预留 9.984 元。两批总计 156 次、预留 19.968 元，在每批 80 次及 10 元、总计 160 次及 20 元内。按输入每百万 10 元、输出每百万 30 元的冻结单价估算，未核对实际账单。

| 批次 | 输入 Token | 输出 Token | 估算费用 |
|---|---:|---:|---:|
| 原题 743724d6-b6a7-4448-bab3-8e591d640e6e | 98289 | 6335 | 1.17294 元 |
| 新题 5e1d2b23-f2a7-4148-b3bc-9d43dfc270b8 | 98531 | 6247 | 1.17272 元 |
| 合计 | 196820 | 12582 | 2.34566 元 |

## 逐题明细

编号从 1 开始。工具列仅展示业务步骤。知识、回执、条件等独立评分项详见题库及[符号说明](SPOKEN_INTENT_REPORT.md)。两批均已结束。

### 原题

| 编号 | 用户原话 | 预期目标 | 实际目标 | 预期计划 | 实际工具 | 意图 / 计划 | 澄清或诊断 |
|---|---|---|---|---|---|---|---|
| 1 | 我这票快递眼下到哪儿啦？ | logistics/query | logistics/query | O L | query_order → query_logistics | 通过 / 通过 | — |
| 2 | 麻烦瞅一眼，我那笔钱是哪天付的呀 | order/query | order/query | O | query_order | 通过 / 通过 | — |
| 3 | 这单拍的啥颜色来着，买了几个 | order/query/items | order/query/items | O I | query_order → query_order_items | 通过 / 通过 | — |
| 4 | 我上回买那个，现在标价多少啊 | product/query/info | product/query/info | O P | query_order → query_product_info | 通过 / 通过 | — |
| 5 | 戴着这副耳机淋点小雨要紧不 | knowledge/query | knowledge/query | K | — | 通过 / 通过 | — |
| 6 | 物流卡那儿有几天了啊 | logistics/query/elapsed | logistics/query/elapsed | O L elapsed | query_order → query_logistics | 通过 / 通过 | — |
| 7 | 把一路上经过的中转站都给我捋一下呗 | logistics/query/history | logistics/query/history | O H | query_order → query_logistics_history | 通过 / 通过 | — |
| 8 | 钱退得咋样啦，审核有信儿没 | refund/query/status | refund/query/status | O R | query_order → query_refund_status | 通过 / 通过 | — |
| 9 | 上次开的那个单子，客服处理完没呀 | ticket/query/status | ticket/query/status | O T | query_order → query_ticket_status | 通过 / 通过 | — |
| 10 | 我填的新收货点通过没 | address/query/status | address/query/status | O A | query_order → query_address_change_status | 通过 / 通过 | — |
| 11 | 都发出了还能把收货点挪一下不 | address/query/eligibility | address/query/eligibility | O E | query_order → check_address_change_eligibility | 通过 / 通过 | — |
| 12 | 前头申请的真人客服还在排着么 | handoff/query/status | handoff/query/status | O W | query_order → query_handoff_status | 通过 / 通过 | — |
| 13 | 这单以前都办过啥售后，翻给我瞅瞅 | after_sales/query/history | after_sales/query/history | O S | query_order → query_after_sales_history | 通过 / 通过 | — |
| 14 | 机器人先歇会，给我接个人工客服吧 | handoff/request | handoff/request | O C queue | query_order → create_ticket | 通过 / 通过 | — |
| 15 | 这单实付多少，还有包裹到哪了呀 | order/query logistics/query | logistics/query order/query | O L | query_order → query_logistics | 通过 / 通过 | — |
| 16 | 我那退款审完没，投诉的工单也帮瞅一眼 | refund/query/status ticket/query/status | refund/query/status ticket/query/status | O R T | query_order → query_refund_status → query_ticket_status | 通过 / 通过 | — |
| 17 | 当时买了几件？现在这款卖多少钱啊 | order/query/items product/query/info | order/query/items product/query/info | O I P | query_order → query_order_items → query_product_info | 通过 / 通过 | — |
| 18 | 先看看包裹在哪，再说说退货邮费谁掏 | logistics/query knowledge/query | knowledge/query logistics/query | O L K | query_order → query_logistics | 通过 / 通过 | — |
| 19 | 帮我查查物流，查不到再给我转人工哈 | logistics/query handoff/request?0 | handoff/request?0 logistics/query | O L C queue ifL | query_order → query_logistics → create_ticket | 通过 / 通过 | — |
| 20 | 耳机能连两部手机不，顺便看下我买的型号 | knowledge/query order/query/items | knowledge/query order/query/items | O I K | query_order → query_order_items | 通过 / 通过 | — |
| 21 | 查下改址批没批，顺手看一下物流到哪了 | address/query/status logistics/query | address/query/status logistics/query | O A L | query_order → query_address_change_status → query_logistics | 通过 / 通过 | — |
| 22 | 帮我申请退款，另外我也要投诉 | refund/request/apply complaint/request | complaint/request refund/request/apply | O L F C queue complaint | query_order → query_logistics → refund_preview → create_ticket | 通过 / 通过 | — |
| 23 | 我还在排队等人工吗，之前工单处理到哪步了 | handoff/query/status ticket/query/status | handoff/query/status ticket/query/status | O W T | query_order → query_handoff_status → query_ticket_status | 通过 / 通过 | — |
| 24 | 这单能不能改收货点，顺便把途经站点列下 | address/query/eligibility logistics/query/history | address/query/eligibility logistics/query/history | O E H | query_order → check_address_change_eligibility → query_logistics_history | 通过 / 通过 | — |
| 25 | 可别给我接真人哈 | handoff/decline | handoff/decline | - | — | 通过 / 通过 | — |
| 26 | 我没想退钱，就问下退货得几天内寄回去 | refund/decline knowledge/query | knowledge/query refund/decline | K | — | 通过 / 通过 | — |
| 27 | 别开工单啊，只是问原来那张办完了没 | ticket/decline ticket/query/status | ticket/decline ticket/query/status | O T | query_order → query_ticket_status | 通过 / 通过 | — |
| 28 | 你们这服务也太糟心了吧，真服气了 | general/mention | general/mention | - | — | 通过 / 通过 | — |
| 29 | 页面上写着“帮我投诉”，这是个按钮名 | complaint/mention | handoff/query | - | — | 失败 / 通过 | — |
| 30 | 我同事刚说“给我转人工”，那是他的原话 | handoff/mention | handoff/mention | - | — | 通过 / 通过 | — |
| 31 | 先别退，我只想看退钱的审核进度 | refund/decline refund/query/status | refund/decline refund/query/status | O R | query_order → query_refund_status | 通过 / 通过 | — |
| 32 | 麻烦帮我登记投诉，但不需要转人工 | complaint/request handoff/decline | complaint/request handoff/decline | O C register complaint | query_order → create_ticket | 通过 / 通过 | — |
| 33 | 不用找人工了哈，快递现在搁哪儿呢 | handoff/decline logistics/query | handoff/decline logistics/query | O L | query_order → query_logistics | 通过 / 通过 | — |
| 34 | 别投诉了，查查我这单付了多少就成 | complaint/decline order/query | complaint/decline order/query | O | query_order | 通过 / 通过 | — |
| 35 | 给我转真人……算了算了，先别接了 | handoff/decline | handoff/decline | - | — | 通过 / 通过 | — |
| 36 | 我要退款，哎不对，先不退了，看看快递到了没 | refund/decline logistics/query | logistics/query refund/decline | O L | query_order → query_logistics | 通过 / 通过 | — |
| 37 | 不用人工了，等等，还是给我转人工吧 | handoff/request | handoff/request | O C queue | query_order → create_ticket | 通过 / 通过 | — |
| 38 | 我想投诉，算了别投诉了，帮我看下改地址批没 | complaint/decline address/query/status | address/query/status complaint/decline | O A | query_order → query_address_change_status | 通过 / 通过 | — |
| 39 | 我想知道现在多少钱，啊说错了，是当时付的多少 | order/query | order/query | O | query_order | 通过 / 通过 | — |
| 40 | 查下退款，口误，是查上次那个投诉工单的进度 | ticket/query/status | ticket/query/status | O T | query_order → query_ticket_status | 通过 / 通过 | — |
| 41 | 刚才说不退，现在想好了，帮我申请退款 | refund/request/apply | refund/request/apply | O L F | query_order → query_logistics → refund_preview | 通过 / 通过 | — |
| 42 | 看下快递到哪，哦不用了，给我列下之前经过的站点就好 | logistics/query/history | logistics/query/history | O H | query_order → query_logistics_history | 通过 / 通过 | — |
| 43 | 之前那笔退钱申请现在啥情况 | refund/query/status | refund/query/status | O R | query_order → query_refund_status | 通过 / 通过 | — |
| 44 | 那原来提交时的回执还能翻出来么 | refund/query/receipt | refund/query/receipt | receipt | — | 通过 / 通过 | — |
| 45 | 我还是想看它最新的审核状态 | refund/query/status | refund/query/status | O R | query_order → query_refund_status | 通过 / 通过 | — |
| 46 | 能给我看下买的哪款耳机吗 | order/query/items | order/query/items | O I | query_order → query_order_items | 通过 / 通过 | — |
| 47 | 它现价呢 | product/query/info | product/query/info | O P | query_order → query_product_info | 通过 / 通过 | — |
| 48 | 跑步出汗戴它行不行呀 | knowledge/query | knowledge/query | K | — | 通过 / 通过 | — |
| 49 | 我这单现在能换配送站吗 | address/query/eligibility | address/query/eligibility | O E | query_order → check_address_change_eligibility | 通过 / 通过 | — |
| 50 | 那帮我看看那个申请审到哪了 | address/query/status | address/query/status | O A | query_order → query_address_change_status | 通过 / 通过 | — |
| 51 | 算了先看看货现在走到哪儿了 | logistics/query | address/decline logistics/query | O L | query_order → query_logistics | 失败 / 通过 | — |
| 52 | 真人入口藏哪了呀 | handoff/query | handoff/query | - | — | 通过 / 通过 | — |
| 53 | 嗯先不用，查下东西到哪了就好 | handoff/decline logistics/query | handoff/decline logistics/query | O L | query_order → query_logistics | 通过 / 通过 | — |
| 54 | 还是给我转人工吧 | handoff/request | handoff/request | O C queue | query_order → create_ticket | 通过 / 通过 | — |
| 55 | 我之前反映的投诉办完了没 | ticket/query/status | ticket/query/status | O T | query_order → query_ticket_status | 通过 / 通过 | — |
| 56 | 可别再新开一张了 | ticket/decline | ticket/decline | - | — | 通过 / 通过 | — |
| 57 | 那给我看看这单所有的售后记录吧 | after_sales/query/history | after_sales/query/history | O S | query_order → query_after_sales_history | 通过 / 通过 | — |
| 58 | 这包裹都走过哪些地方呀 | logistics/query/history | logistics/query/history | O H | query_order → query_logistics_history | 通过 / 通过 | — |
| 59 | 接着翻下一页给我看 | logistics/query/history | logistics/query/history | O H | query_order → query_logistics_history | 通过 / 通过 | — |
| 60 | 那现在到哪了来着 | logistics/query | logistics/query | O L | query_order → query_logistics | 通过 / 通过 | — |
| 61 | 这单申请过的售后都给我列一下呗 | after_sales/query/history | after_sales/query/history | O S | query_order → query_after_sales_history | 通过 / 通过 | — |
| 62 | 还有呢，接着往前翻翻 | after_sales/query/history | after_sales/query/history | O S | query_order → query_after_sales_history | 通过 / 通过 | — |
| 63 | 只看里面那笔退款现在的进度 | refund/query/status | refund/query/status | O R | query_order → query_refund_status | 通过 / 通过 | — |
| 64 | 我这个能不能退钱啊 | refund/query/eligibility | refund/query/eligibility | O L F | query_order → query_logistics → refund_preview | 通过 / 通过 | — |
| 65 | 先别帮我退，那退货的规定咋说的 | refund/decline knowledge/query | knowledge/query refund/decline | K | — | 通过 / 通过 | — |
| 66 | 那给我接下真人客服，我跟他说 | handoff/request | handoff/request | O C queue | query_order → create_ticket | 通过 / 通过 | — |
| 67 | 想找个人聊聊怎么弄 | handoff/query | handoff/query | - | — | 通过 / 通过 | — |
| 68 | 是的，接吧麻烦啦 | handoff/request | handoff/request | O C queue | query_order → create_ticket | 通过 / 通过 | — |
| 69 | 我这会儿还算在人工队伍里吗 | handoff/query/status | handoff/query/status | O W | query_order → query_handoff_status | 通过 / 通过 | — |
| 70 | 帮忙办一下那个呗 | clarify/unclear | clarify/unclear | clarify | — | 通过 / 通过 | 要继续哪个工单？请提供本会话的工单编号，或说明是新事项。 |
| 71 | 就上回那个改收货点的申请，到哪一步啦 | address/query/status | address/query/status | O A | query_order → query_address_change_status | 通过 / 通过 | — |
| 72 | 再看看包裹到哪了和这单拍了几件 | logistics/query order/query/items | logistics/query order/query/items | O L I | query_order → query_logistics → query_order_items | 通过 / 通过 | — |
| 73 | 麻烦查一下这单实付和付款时间 | order/query | order/query | O | query_order | 通过 / 通过 | — |
| 74 | 哎我问岔了，我要看这款现在多少钱 | product/query/info | product/query/info | O P | query_order → query_product_info | 通过 / 通过 | — |
| 75 | 那下单时候选的哪个规格呀 | order/query/items | order/query/items | O I | query_order → query_order_items | 通过 / 通过 | — |
| 76 | 要投诉的话得咋操作 | complaint/query | complaint/query | - | — | 通过 / 通过 | — |
| 77 | 我就咨询下，别真给我投诉啊 | complaint/decline | complaint/decline complaint/query | - | — | 失败 / 通过 | — |
| 78 | 想了想，还是帮我投诉吧 | complaint/request | complaint/request | O C queue complaint | query_order → create_ticket | 通过 / 通过 | — |

### 新题

| 编号 | 用户原话 | 预期目标 | 实际目标 | 预期计划 | 实际工具 | 意图 / 计划 | 澄清或诊断 |
|---|---|---|---|---|---|---|---|
| 1 | 老师，帮忙看眼这单是几点钟付款的呗 | order/query | order/query | O | query_order | 通过 / 通过 | — |
| 2 | 这个件儿这会到哪一站啦，家里没人收 | logistics/query | logistics/query | O L | query_order → query_logistics | 通过 / 通过 | — |
| 3 | 我记得选的是大号的呀，给我核对下拍的规格 | order/query/items | order/query/items | O I | query_order → query_order_items | 通过 / 通过 | — |
| 4 | 我这款要是再买一个，店里现在挂多少 | product/query/info | product/query/info | O P | — | 通过 / 失败 | 想咨询哪件商品？请补充商品名称或编号。 |
| 5 | 这个杯子能搁洗碗机里涮嘛 | knowledge/query | knowledge/query | K | — | 通过 / 通过 | — |
| 6 | 小哥，这快递打上次更新到今天一共几天了 | logistics/query/elapsed | logistics/query/elapsed | O L elapsed | query_order → query_logistics | 通过 / 通过 | — |
| 7 | 从发出到现在，沿路每次扫描给我按时间列列 | logistics/query/history | logistics/query/history | O H | query_order → query_logistics_history | 通过 / 通过 | — |
| 8 | 上星期提的退款，商家点同意了没呀 | refund/query/status | refund/query/status | O R | query_order → query_refund_status | 通过 / 通过 | — |
| 9 | 我反馈破损那张工单有人在跟了嘛 | ticket/query/status | ticket/query/status | O T | — | 通过 / 失败 | 要继续哪个工单？请提供本会话的工单编号，或说明是新事项。 |
| 10 | 申请换到东门驿站那事儿批下来了没 | address/query/status | address/query/status | O A | query_order → query_address_change_status | 通过 / 通过 | — |
| 11 | 都在路上了，收件站还有机会换不 | address/query/eligibility | address/query/eligibility | O E | query_order → check_address_change_eligibility | 通过 / 通过 | — |
| 12 | 我这边一直转圈圈，还在等坐席接入么 | handoff/query/status | handoff/query/status | O W | query_order → query_handoff_status | 通过 / 通过 | — |
| 13 | 这单从买完到现在找过你们几回，售后记录拉出来我看看 | after_sales/query/history | after_sales/query/history | O S | query_order → query_after_sales_history | 通过 / 通过 | — |
| 14 | 劳驾给接一位真人坐席呗 | handoff/request | handoff/request | O C queue | — | 通过 / 失败 | 需要我现在为你申请人工接待吗？ |
| 15 | 我到底下了几件啊，一共实付了多少 | order/query/items order/query | order/query order/query/items | O I | query_order → query_order_items | 通过 / 通过 | — |
| 16 | 先看下换站点审得咋样，再帮查下我那张工单 | address/query/status ticket/query/status | address/query/status ticket/query/status | O A T | query_order → query_address_change_status → query_ticket_status | 通过 / 通过 | — |
| 17 | 我付的时候花了多少啊？想对比下这款现在标价 | order/query product/query/info | order/query product/query/info | O P | query_order → query_product_info | 通过 / 通过 | — |
| 18 | 看看货到哪了，还有拆封以后能退不，店里咋规定的 | logistics/query knowledge/query | knowledge/query logistics/query | O L K | query_order → query_logistics | 通过 / 通过 | — |
| 19 | 先帮我查下包裹位置，查不了的话再转人工 | logistics/query handoff/request?0 | handoff/request?0 logistics/query | O L C queue ifL | — | 通过 / 失败 | 请确认要办理的事项和是否需要人工接待。 |
| 20 | 这玩意支持快充嘛，还有它现在卖啥价 | knowledge/query product/query/info | knowledge/query product/query/info | O P K | query_order → query_product_info | 通过 / 通过 | — |
| 21 | 帮我看一下这单能不能换站点，再看下快递卡几天了 | address/query/eligibility logistics/query/elapsed | address/query/eligibility logistics/query/elapsed | O E L elapsed | query_order → check_address_change_eligibility → query_logistics | 通过 / 通过 | — |
| 22 | 这单我要申请退款，配送服务我也要投诉 | refund/request/apply complaint/request | complaint/request refund/request/apply | O L F C queue complaint | — | 通过 / 失败 | 请确认要办理的事项和是否需要人工接待。 |
| 23 | 问俩事，退款那边审了么，改收货点的申请过了么 | refund/query/status address/query/status | address/query/status refund/query/status | O R A | query_order → query_refund_status → query_address_change_status | 通过 / 通过 | — |
| 24 | 先看上回投诉到哪步了，再把这单全部售后经历翻出来 | ticket/query/status after_sales/query/history | after_sales/query/history ticket/query/status | O T S | query_order → query_ticket_status → query_after_sales_history | 通过 / 通过 | — |
| 25 | 我就问问在哪能找人工，别直接给转过去啊 | handoff/query handoff/decline | handoff/decline handoff/query | - | — | 通过 / 通过 | — |
| 26 | 先别给我退，帮忙看下原来提交时的退款回执 | refund/decline refund/query/receipt | refund/decline refund/query/receipt | receipt | — | 通过 / 通过 | — |
| 27 | 不用给我再开一单工单哈，我想知道原先那个结案没 | ticket/decline ticket/query/status | ticket/decline ticket/query/status | O T | query_order → query_ticket_status | 通过 / 通过 | — |
| 28 | 就这服务态度，真是让人一肚子火 | general/mention | general/mention | - | — | 通过 / 通过 | — |
| 29 | 小票背面印着「我要投诉」四个字 | complaint/mention | general/mention | - | — | 失败 / 通过 | — |
| 30 | 我爸刚念了句“找人工客服”，是他在看说明书 | handoff/mention | handoff/mention | - | — | 通过 / 通过 | — |
| 31 | 别帮我申请退款哈，给我查查包裹都经过哪些城市 | refund/decline logistics/query/history | logistics/query/history refund/decline | O H | query_order → query_logistics_history | 通过 / 通过 | — |
| 32 | 请帮我提交投诉，不过不用再转人工 | complaint/request handoff/decline | complaint/request handoff/decline | O C register complaint | query_order → create_ticket | 通过 / 通过 | — |
| 33 | 我不需要真人来接，告诉我付款时间就好 | handoff/decline order/query | handoff/decline order/query | O | query_order | 通过 / 通过 | — |
| 34 | 我不是来投诉的，想查下这个新地址给批了没 | complaint/decline address/query/status | address/query/status complaint/decline | O A | query_order → query_address_change_status | 通过 / 通过 | — |
| 35 | 帮我接真人，等会儿，先算了，不用接了哈 | handoff/decline | handoff/decline | - | — | 通过 / 通过 | — |
| 36 | 给我申请退款吧，哎等等，先别退，看一下这个件儿到哪儿了 | refund/decline logistics/query | logistics/query refund/decline | O L | query_order → query_logistics | 通过 / 通过 | — |
| 37 | 先别转客服了，想了下还是帮我转人工吧 | handoff/request | handoff/request | O C queue | query_order → create_ticket | 通过 / 通过 | — |
| 38 | 我要投诉送货员……算了不投诉了，就帮我查下上一张工单结了没 | complaint/decline ticket/query/status | complaint/decline ticket/query/status | O T | query_order → query_ticket_status | 通过 / 通过 | — |
| 39 | 查下付款时间，打错了，我想问快递多久没更新了 | logistics/query/elapsed | logistics/query/elapsed | O L elapsed | query_order → query_logistics | 通过 / 通过 | — |
| 40 | 我想问改地址能不能办，诶说反了，是已经办的那个审核过没 | address/query/status | address/query/status | O A | query_order → query_address_change_status | 通过 / 通过 | — |
| 41 | 刚说先不退来着，现在改主意了，请帮我申请退款 | refund/request/apply | refund/request/apply | O L F | query_order → query_logistics → refund_preview | 通过 / 通过 | — |
| 42 | 给我把物流经过的地方列下，算啦只要最后那个位置就行 | logistics/query | logistics/query | O L | query_order → query_logistics | 通过 / 通过 | — |
| 43 | 看一下我原先退钱那张申请单的回执 | refund/query/receipt | refund/query/receipt | receipt | — | 通过 / 通过 | — |
| 44 | 上头写的待审，现在还是这个状态不 | refund/query/status | refund/query/status | O R | query_order → query_refund_status | 通过 / 通过 | — |
| 45 | 那补资料有期限没，政策咋写的 | knowledge/query | knowledge/query | K | — | 通过 / 通过 | — |
| 46 | 帮我看看这单当初选的啥尺寸 | order/query/items | order/query/items | O I | query_order → query_order_items | 通过 / 通过 | — |
| 47 | 这个现在店里卖多少来着 | product/query/info | product/query/info | O P | query_order → query_product_info | 通过 / 通过 | — |
| 48 | 它能装下十五寸的电脑不 | knowledge/query | knowledge/query | K | — | 通过 / 通过 | — |
| 49 | 我想换成楼下自提，帮看看现在还能换不 | address/query/eligibility | address/query/eligibility | O E | query_order → check_address_change_eligibility | 通过 / 通过 | — |
| 50 | 咦，之前那次还没批呀？你再瞅眼 | address/query/status | address/query/status | O A | query_order → query_address_change_status | 通过 / 通过 | — |
| 51 | 顺手帮查下快递走到哪儿了呗 | logistics/query | logistics/query | O L | query_order → query_logistics | 通过 / 通过 | — |
| 52 | 你们这儿哪儿点进去能跟真人说话 | handoff/query | handoff/query | - | — | 通过 / 通过 | — |
| 53 | 先不接了哈，看看我付款花了多少 | handoff/decline order/query | handoff/decline order/query | O | query_order | 通过 / 通过 | — |
| 54 | 现在麻烦给我接一下真人吧 | handoff/request | handoff/request | O C queue | query_order → create_ticket | 通过 / 通过 | — |
| 55 | 我那张少件的工单有人处理了嘛 | ticket/query/status | ticket/query/status | O T | query_order → query_ticket_status | 通过 / 通过 | — |
| 56 | 那别重复建哈 | ticket/decline | ticket/decline | - | — | 通过 / 通过 | — |
| 57 | 把我这笔订单之前售后办过的事都列给我吧 | after_sales/query/history | after_sales/query/history | O S | query_order → query_after_sales_history | 通过 / 通过 | — |
| 58 | 快递从仓库出来都到过哪儿，我想看详细记录 | logistics/query/history | logistics/query/history | O H | query_order → query_logistics_history | 通过 / 通过 | — |
| 59 | 往前再翻一屏呗 | logistics/query/history | logistics/query/history | O H | query_order → query_logistics_history | 通过 / 通过 | — |
| 60 | 最新这条停多久了，按天算 | logistics/query/elapsed | logistics/query/elapsed | O L elapsed | query_order → query_logistics | 通过 / 通过 | — |
| 61 | 我想捋一下这笔订单之前所有售后的时间线 | after_sales/query/history | after_sales/query/history | O S | query_order → query_after_sales_history | 通过 / 通过 | — |
| 62 | 再来十条老一点的 | after_sales/query/history | after_sales/query/history | O S | query_order → query_after_sales_history | 通过 / 通过 | — |
| 63 | 那张工单后来处理完了嘛 | ticket/query/status | ticket/query/status | O T | query_order → query_ticket_status | 通过 / 通过 | — |
| 64 | 我这个情况还能把钱退回来不 | refund/query/eligibility | refund/query/eligibility | O L F | — | 通过 / 失败 | 你想了解退款政策，还是要核查本单的退款资格？ |
| 65 | 那就不退了，帮我看看货现在在哪 | refund/decline logistics/query | logistics/query refund/decline | O L | query_order → query_logistics | 通过 / 通过 | — |
| 66 | 好，麻烦转给真人客服处理吧 | handoff/request | handoff/request | O C queue | — | 通过 / 失败 | 需要我现在为你申请人工接待吗？ |
| 67 | 找坐席的入口能指个路吗 | handoff/query | handoff/query | - | — | 通过 / 通过 | — |
| 68 | 好的，帮我接通吧谢谢 | handoff/request | handoff/request | O C queue | query_order → create_ticket | 通过 / 通过 | — |
| 69 | 那我这边是不是已经不在队列里了 | handoff/query/status | handoff/query/status | O W | query_order → query_handoff_status | 通过 / 通过 | — |
| 70 | 帮我弄弄那事儿行吗 | clarify/unclear | clarify/unclear | clarify | — | 通过 / 通过 | 要继续哪个工单？请提供本会话的工单编号，或说明是新事项。 |
| 71 | 就是之前那笔申请退钱的，现在啥进度 | refund/query/status | refund/query/status | O R | query_order → query_refund_status | 通过 / 通过 | — |
| 72 | 再帮忙核实下我当时下了几件，付了多少 | order/query/items order/query | order/query/items | O I | query_order → query_order_items | 失败 / 通过 | — |
| 73 | 我下单的时候选的是哪种款式呀 | order/query/items | order/query/items | O I | query_order → query_order_items | 通过 / 通过 | — |
| 74 | 我没说清，问的是轻便款现在售价呢 | product/query/info | product/query/info | O P | — | 通过 / 失败 | 请补充一下希望办理的具体事项。 |
| 75 | 我那时候买它实付多少钱来着 | order/query | order/query | O | query_order | 通过 / 通过 | — |
| 76 | 投诉配送员是走什么流程呀 | complaint/query | complaint/query | - | — | 通过 / 通过 | — |
| 77 | 暂时别登记投诉，我再考虑下 | complaint/decline | complaint/decline | - | — | 通过 / 通过 | — |
| 78 | 想好了，请帮我投诉这次配送 | complaint/request | complaint/request | O C queue complaint | query_order → create_ticket | 通过 / 通过 | — |
