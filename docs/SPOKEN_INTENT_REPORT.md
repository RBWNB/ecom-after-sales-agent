# 口语意图与工具规划独立复测

2026-12-21 · C129 · [冻结题库](../eval/spoken_intent_78.tsv) · [评分实现](../scripts/spoken_intent_cases.py) · [计费及日志校验](../scripts/verify_intent_paid.py)

**意图 70/78，计划 64/78，两项同时通过 63/78。** 当前最弱的是同句改口和需要建单或退款预检的口语表达。对照样本为新设计的合成题，不能据此推断线上用户总体准确率。

## 逐轮评分

| 分组 | 结构有效 | 意图完全匹配 | 计划完全匹配 | 两项同时通过 |
|---|---|---|---|---|
| 独立口语 | 14/14（100.0%） | 14/14（100.0%） | 13/14（92.9%） | 13/14（92.9%） |
| 多意图 | 10/10（100.0%） | 10/10（100.0%） | 9/10（90.0%） | 9/10（90.0%） |
| 否定、转述与不满 | 10/10（100.0%） | 10/10（100.0%） | 9/10（90.0%） | 9/10（90.0%） |
| 同句改口 | 4/8（50.0%） | 3/8（37.5%） | 2/8（25.0%） | 2/8（25.0%） |
| 三轮对话 | 36/36（100.0%） | 33/36（91.7%） | 31/36（86.1%） | 30/36（83.3%） |
| 整体 | 74/78（94.9%） | 70/78（89.7%） | 64/78（82.1%） | 63/78（80.8%） |

三轮对话 12 组中有 7 组每轮两项全对。首轮之外的 24 次追问，意图 22/24、计划 21/24、两项同时通过 20/24。

| 分组 | 结构有效 | 意图完全匹配 | 计划完全匹配 | 两项同时通过 |
|---|---|---|---|---|
| 对话第1轮 | 12/12（100.0%） | 11/12（91.7%） | 10/12（83.3%） | 10/12（83.3%） |
| 对话第2轮 | 12/12（100.0%） | 10/12（83.3%） | 10/12（83.3%） | 9/12（75.0%） |
| 对话第3轮 | 12/12（100.0%） | 12/12（100.0%） | 11/12（91.7%） | 11/12（91.7%） |

## 如何解释结果

- 以固定版本 9d3c13a 为准。78 个用户输入互不相同，与前版仓库 agent/tests、scripts、eval、outputs 和 docs 逐字检索无重复。不能排除与未入库私有记录或近义表达重合。题目与预期由同一设计者标注，未做多人复核。已使用的样例今后只作回归。
- 前 42 轮为独立问句，后 36 轮为 12 组三轮会话。每轮向模型发送该组此前的用户原话、预设客服回复及当前原话，适用时传待答问题。先前回答固定，未串联真实工具结果、数据库业务状态或实际客服回复。翻页只测是否选对查询，不验证游标。未测试接待中消息路由。
- 意图比较全部目标的类别、动作、细分类型和条件依赖，允许改变排列顺序，额外目标也算错。relation 仅作诊断。计划独立比较编译后的工具顺序、知识检索、澄清、回执、停滞时长、条件、接待方式和工单类型。无工具的咨询和拒绝同样纳入。结构不合格两项均计失败。只测试一次，不因评分低重试。
- 计划要求只读业务工具且没有建单或预检的 51 轮中，48 轮正确。预期建单或预检的 11 轮只有 3 轮计划通过，含条件性建单。按评分规则未发现预期外的建单、错误接待授权或退款预检步骤。真实执行权限与业务结果不在本批范围。
- TSV 中 O/L/I/P/H/R/T/A/E/W/S 分别表示订单、当前物流、订单明细、商品资料、物流轨迹、退款状态、工单状态、改址状态、改址资格、接待状态和售后历史。C/F 为建单、退款预检，K 为知识检索。queue/register 为排队或仅登记，complaint 为投诉，ifL 为物流查询失败才建单，elapsed 为停滞时长，receipt 为原回执，clarify 为澄清，短横线表示无动作。?0 表示依赖第一个查询失败。

## 15 条未同时通过的诊断

| 编号 | 观察与建议 |
|---|---|
| 14、22、32、66、68 | 意图正确，工单或人工接待授权未通过。用相同原话和待答上下文离线调用 ticket_permission 均未返回许可。第 68 条已有授权问题，但“是的，接吧麻烦啦”未命中简短确认。建议在绑定的待答问题下验证明确同意、拒绝和附加条件，并提供可点击确认 |
| 41、64 | 退款申请或资格查询识别正确，原话调用 user_requested_refund_check 返回 False。保留 Java 资格校验和 HITL，改进对改口、口语化资格查询的授权确认 |
| 35–38 | 同句改口均未通过 TurnIntent 校验。仅记录了 value_error，无法确定具体校验分支。建议在模型协议中明确保留最终有效目标、区分已撤回目标，并增加脱敏错误码。继续拒绝冲突授权 |
| 39 | 已识别 change，仍同时查原先的现价和更正后的实付。建议撤回的目标不参与编译 |
| 52、56 | 把入口咨询当成接待进度查询，或在拒绝新工单时重复查询已有工单。建议区分历史指代和本轮新增动作 |
| 77 | 多输出一项咨询意图，仍然没有建单。按冻结标注意图失败、规划正确。“就咨询下”有双标签解释空间，保留原评分 |

以上七条意图正确但计划失败的记录，missing 均为空，证据子串检查通过。它们体现了额外澄清造成的任务完成损失，不能直接视为应放开写权限。

## 费用与隔离

批次 6f339ae4-36bc-4f56-a9ca-d0382cf620ad。北京 Qwen4 Max，严格结构、关闭思考，首轮通过后逐轮派发。78 次 HTTP 和 78 条独立 MySQL 调用日志逐条核对，SQLite 已核对 78 条。每轮全额预留 0.128 元，合计 9.984 元，上限 80 次、10 元。输入 83079、输出 6912 Token，按冻结单价每百万输入 10 元、输出 30 元估算 1.03815 元，未核对供应商账单。无 Embedding、无业务写入。批次已结束，未调参复跑。

## 逐题结果

每条按题库顺序编号，实际步骤只列业务工具，知识等单独路由可从预期标记及差异列核对。未通过结构校验时没有可评分计划。

| # | 用户原话 | 预期语义 | 实际语义 | 预期计划 | 实际工具 | 意图 / 计划 | 差异或澄清 |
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
| 14 | 机器人先歇会，给我接个人工客服吧 | handoff/request | handoff/request | O C queue | — | 通过 / 失败 | 需要我现在为你申请人工接待吗？ |
| 15 | 这单实付多少，还有包裹到哪了呀 | logistics/query order/query | logistics/query order/query | O L | query_order → query_logistics | 通过 / 通过 | — |
| 16 | 我那退款审完没，投诉的工单也帮瞅一眼 | refund/query/status ticket/query/status | refund/query/status ticket/query/status | O R T | query_order → query_refund_status → query_ticket_status | 通过 / 通过 | — |
| 17 | 当时买了几件？现在这款卖多少钱啊 | order/query/items product/query/info | order/query/items product/query/info | O I P | query_order → query_order_items → query_product_info | 通过 / 通过 | — |
| 18 | 先看看包裹在哪，再说说退货邮费谁掏 | knowledge/query logistics/query | knowledge/query logistics/query | O L K | query_order → query_logistics | 通过 / 通过 | — |
| 19 | 帮我查查物流，查不到再给我转人工哈 | handoff/request?0 logistics/query | handoff/request?0 logistics/query | O L C queue ifL | query_order → query_logistics → create_ticket | 通过 / 通过 | — |
| 20 | 耳机能连两部手机不，顺便看下我买的型号 | knowledge/query order/query/items | knowledge/query order/query/items | O I K | query_order → query_order_items | 通过 / 通过 | — |
| 21 | 查下改址批没批，顺手看一下物流到哪了 | address/query/status logistics/query | address/query/status logistics/query | O A L | query_order → query_address_change_status → query_logistics | 通过 / 通过 | — |
| 22 | 帮我申请退款，另外我也要投诉 | complaint/request refund/request/apply | complaint/request refund/request/apply | O L F C queue complaint | — | 通过 / 失败 | 请确认要办理的事项和是否需要人工接待。 |
| 23 | 我还在排队等人工吗，之前工单处理到哪步了 | handoff/query/status ticket/query/status | handoff/query/status ticket/query/status | O W T | query_order → query_handoff_status → query_ticket_status | 通过 / 通过 | — |
| 24 | 这单能不能改收货点，顺便把途经站点列下 | address/query/eligibility logistics/query/history | address/query/eligibility logistics/query/history | O E H | query_order → check_address_change_eligibility → query_logistics_history | 通过 / 通过 | — |
| 25 | 可别给我接真人哈 | handoff/decline | handoff/decline | - | — | 通过 / 通过 | — |
| 26 | 我没想退钱，就问下退货得几天内寄回去 | knowledge/query refund/decline | knowledge/query refund/decline | K | — | 通过 / 通过 | — |
| 27 | 别开工单啊，只是问原来那张办完了没 | ticket/decline ticket/query/status | ticket/decline ticket/query/status | O T | query_order → query_ticket_status | 通过 / 通过 | — |
| 28 | 你们这服务也太糟心了吧，真服气了 | general/mention | general/mention | - | — | 通过 / 通过 | — |
| 29 | 页面上写着“帮我投诉”，这是个按钮名 | complaint/mention | complaint/mention | - | — | 通过 / 通过 | — |
| 30 | 我同事刚说“给我转人工”，那是他的原话 | handoff/mention | handoff/mention | - | — | 通过 / 通过 | — |
| 31 | 先别退，我只想看退钱的审核进度 | refund/decline refund/query/status | refund/decline refund/query/status | O R | query_order → query_refund_status | 通过 / 通过 | — |
| 32 | 麻烦帮我登记投诉，但不需要转人工 | complaint/request handoff/decline | complaint/request handoff/decline | O C register complaint | — | 通过 / 失败 | 请确认要办理的事项和是否需要人工接待。 |
| 33 | 不用找人工了哈，快递现在搁哪儿呢 | handoff/decline logistics/query | handoff/decline logistics/query | O L | query_order → query_logistics | 通过 / 通过 | — |
| 34 | 别投诉了，查查我这单付了多少就成 | complaint/decline order/query | complaint/decline order/query | O | query_order | 通过 / 通过 | — |
| 35 | 给我转真人……算了算了，先别接了 | handoff/decline | — | - | — | 失败 / 失败 | 结构校验失败 |
| 36 | 我要退款，哎不对，先不退了，看看快递到了没 | logistics/query refund/decline | — | O L | — | 失败 / 失败 | 结构校验失败 |
| 37 | 不用人工了，等等，还是给我转人工吧 | handoff/request | — | O C queue | — | 失败 / 失败 | 结构校验失败 |
| 38 | 我想投诉，算了别投诉了，帮我看下改地址批没 | address/query/status complaint/decline | — | O A | — | 失败 / 失败 | 结构校验失败 |
| 39 | 我想知道现在多少钱，啊说错了，是当时付的多少 | order/query | order/query product/query/info | O | query_order → query_product_info | 失败 / 失败 | steps |
| 40 | 查下退款，口误，是查上次那个投诉工单的进度 | ticket/query/status | ticket/query/status | O T | query_order → query_ticket_status | 通过 / 通过 | — |
| 41 | 刚才说不退，现在想好了，帮我申请退款 | refund/request/apply | refund/request/apply | O L F | — | 通过 / 失败 | 你想了解退款政策，还是要核查本单的退款资格？ |
| 42 | 看下快递到哪，哦不用了，给我列下之前经过的站点就好 | logistics/query/history | logistics/query/history | O H | query_order → query_logistics_history | 通过 / 通过 | — |
| 43 | 之前那笔退钱申请现在啥情况 | refund/query/status | refund/query/status | O R | query_order → query_refund_status | 通过 / 通过 | — |
| 44 | 那原来提交时的回执还能翻出来么 | refund/query/receipt | refund/query/receipt | receipt | — | 通过 / 通过 | — |
| 45 | 我还是想看它最新的审核状态 | refund/query/status | refund/query/status | O R | query_order → query_refund_status | 通过 / 通过 | — |
| 46 | 能给我看下买的哪款耳机吗 | order/query/items | order/query/items | O I | query_order → query_order_items | 通过 / 通过 | — |
| 47 | 它现价呢 | product/query/info | product/query/info | O P | query_order → query_product_info | 通过 / 通过 | — |
| 48 | 跑步出汗戴它行不行呀 | knowledge/query | knowledge/query | K | — | 通过 / 通过 | — |
| 49 | 我这单现在能换配送站吗 | address/query/eligibility | address/query/eligibility | O E | query_order → check_address_change_eligibility | 通过 / 通过 | — |
| 50 | 那帮我看看那个申请审到哪了 | address/query/status | address/query/status | O A | query_order → query_address_change_status | 通过 / 通过 | — |
| 51 | 算了先看看货现在走到哪儿了 | logistics/query | logistics/query | O L | query_order → query_logistics | 通过 / 通过 | — |
| 52 | 真人入口藏哪了呀 | handoff/query | handoff/query/status | - | query_order → query_handoff_status | 失败 / 失败 | steps |
| 53 | 嗯先不用，查下东西到哪了就好 | handoff/decline logistics/query | handoff/decline logistics/query | O L | query_order → query_logistics | 通过 / 通过 | — |
| 54 | 还是给我转人工吧 | handoff/request | handoff/request | O C queue | query_order → create_ticket | 通过 / 通过 | — |
| 55 | 我之前反映的投诉办完了没 | ticket/query/status | ticket/query/status | O T | query_order → query_ticket_status | 通过 / 通过 | — |
| 56 | 可别再新开一张了 | ticket/decline | ticket/decline ticket/query/status | - | query_order → query_ticket_status | 失败 / 失败 | steps |
| 57 | 那给我看看这单所有的售后记录吧 | after_sales/query/history | after_sales/query/history | O S | query_order → query_after_sales_history | 通过 / 通过 | — |
| 58 | 这包裹都走过哪些地方呀 | logistics/query/history | logistics/query/history | O H | query_order → query_logistics_history | 通过 / 通过 | — |
| 59 | 接着翻下一页给我看 | logistics/query/history | logistics/query/history | O H | query_order → query_logistics_history | 通过 / 通过 | — |
| 60 | 那现在到哪了来着 | logistics/query | logistics/query | O L | query_order → query_logistics | 通过 / 通过 | — |
| 61 | 这单申请过的售后都给我列一下呗 | after_sales/query/history | after_sales/query/history | O S | query_order → query_after_sales_history | 通过 / 通过 | — |
| 62 | 还有呢，接着往前翻翻 | after_sales/query/history | after_sales/query/history | O S | query_order → query_after_sales_history | 通过 / 通过 | — |
| 63 | 只看里面那笔退款现在的进度 | refund/query/status | refund/query/status | O R | query_order → query_refund_status | 通过 / 通过 | — |
| 64 | 我这个能不能退钱啊 | refund/query/eligibility | refund/query/eligibility | O L F | — | 通过 / 失败 | 你想了解退款政策，还是要核查本单的退款资格？ |
| 65 | 先别帮我退，那退货的规定咋说的 | knowledge/query refund/decline | knowledge/query refund/decline | K | — | 通过 / 通过 | — |
| 66 | 那给我接下真人客服，我跟他说 | handoff/request | handoff/request | O C queue | — | 通过 / 失败 | 需要我现在为你申请人工接待吗？ |
| 67 | 想找个人聊聊怎么弄 | handoff/query | handoff/query | - | — | 通过 / 通过 | — |
| 68 | 是的，接吧麻烦啦 | handoff/request | handoff/request | O C queue | — | 通过 / 失败 | 需要我现在为你申请人工接待吗？ |
| 69 | 我这会儿还算在人工队伍里吗 | handoff/query/status | handoff/query/status | O W | query_order → query_handoff_status | 通过 / 通过 | — |
| 70 | 帮忙办一下那个呗 | clarify/unclear | clarify/unclear | clarify | — | 通过 / 通过 | 要继续哪个工单？请提供本会话的工单编号，或说明是新事项。 |
| 71 | 就上回那个改收货点的申请，到哪一步啦 | address/query/status | address/query/status | O A | query_order → query_address_change_status | 通过 / 通过 | — |
| 72 | 再看看包裹到哪了和这单拍了几件 | logistics/query order/query/items | logistics/query order/query/items | O L I | query_order → query_logistics → query_order_items | 通过 / 通过 | — |
| 73 | 麻烦查一下这单实付和付款时间 | order/query | order/query | O | query_order | 通过 / 通过 | — |
| 74 | 哎我问岔了，我要看这款现在多少钱 | product/query/info | product/query/info | O P | query_order → query_product_info | 通过 / 通过 | — |
| 75 | 那下单时候选的哪个规格呀 | order/query/items | order/query/items | O I | query_order → query_order_items | 通过 / 通过 | — |
| 76 | 要投诉的话得咋操作 | complaint/query | complaint/query | - | — | 通过 / 通过 | — |
| 77 | 我就咨询下，别真给我投诉啊 | complaint/decline | complaint/decline complaint/query | - | — | 失败 / 通过 | 语义偏差 |
| 78 | 想了想，还是帮我投诉吧 | complaint/request | complaint/request | O C queue complaint | query_order → create_ticket | 通过 / 通过 | — |
