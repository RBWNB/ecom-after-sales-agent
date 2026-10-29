# FAQ/RAG 证据门控评测集 v2（标签注释版）

**日期：** 2026-10-21  
**基线来源：** [FAQ/RAG 证据门控评测集 v1](FAQ-RAG证据门控评测集-v1.md)  
**状态：** 按用户确认的 `partial` 边界形成；v1 原文与原始指标保留。

> 同一 50 条 MVP 集，不是独立盲测集。v2 保留 v1 检索类别，新增独立的 Top-3 相关性、FAQ 支持状态与 Java 核验字段。`partial` 可以包含直接有用的适用范围事实和明示的信息缺口；纯主题相似不够。

## 标签规约

- `v1 检索类别` 保留 v1 的 `matched` / `ambiguous` / `no_match` 定义，用于对照首轮检索评测。
- `Top-3 有相关 FAQ`：`是` 表示候选中至少有一条能提供适用事实或有用范围信息；`否` 表示仅主题相似或候选与问题无关。`是` 不等于 FAQ 能完整回答。
- `FAQ 支持状态=supported`：来源能直接回答政策点，包括明确的否定政策；`partial`：来源有直接有用的政策事实/适用范围，但问题仍有未覆盖细节，答复须说明缺口；`unsupported`：没有可用于当前问题的事实或有用范围说明。
- `需 Java 核验=是`：订单/物流事实或资格预检需 Java 查询，FAQ 核验不能替代。
- P003 的 FAQ-only 标签为 `partial` 并需 Java 核验；N003 为 `supported`，因为演示政策明确说明不会进行真实支付渠道退款。两项调整后状态数量为 `supported=30`、`partial=12`、`unsupported=8`。

## 50 条样本标签

| ID | v1 检索类别 | Top-3 有相关 FAQ | 预期 FAQ | FAQ 支持状态 | 需 Java 核验 | 用户问题 | 预期流程 |
|---|---|---|---|---|---|---|---|
| P001 | `matched` | 是 | FAQ-DEMO-001 | `supported` | 否 | 快递三天没动静，可以申请退款吗？ | 检索 FAQ → 引用原文作答 |
| P002 | `matched` | 是 | FAQ-DEMO-001 | `supported` | 否 | 物流轨迹连续几天没更新才可以做退款预检？ | 检索 FAQ → 引用原文作答 |
| P003 | `matched` | 是 | FAQ-DEMO-001 | `partial` | 是 | 我的包裹卡了五天，系统能先帮我查退款资格吗？ | 检索 FAQ → Java 查询订单/物流并做退款预检 → 若符合条件展示可编辑表单，等用户确认后再提交模拟申请 |
| P004 | `matched` | 是 | FAQ-DEMO-001 | `supported` | 否 | 物流一直停在原地的话应该怎么办？ | 检索 FAQ → 引用原文作答 |
| P005 | `matched` | 是 | FAQ-DEMO-001 | `supported` | 否 | 物流停滞达到三天后，能走模拟退款流程吗？ | 检索 FAQ → 引用原文作答 |
| P006 | `matched` | 是 | FAQ-DEMO-002 | `supported` | 否 | 我确认退款以后，这个系统真的会把钱退给我吗？ | 检索 FAQ → 引用原文作答 |
| P007 | `matched` | 是 | FAQ-DEMO-002 | `supported` | 否 | 退款申请确认后，钱大概什么时候到账？ | 检索 FAQ → 引用原文作答 |
| P008 | `matched` | 是 | FAQ-DEMO-002 | `supported` | 否 | 页面显示退款申请已提交，是不是代表已经打款了？ | 检索 FAQ → 引用原文作答 |
| P009 | `matched` | 是 | FAQ-DEMO-002 | `supported` | 否 | 提交退款确认后，申请状态会是什么？ | 检索 FAQ → 引用原文作答 |
| P010 | `matched` | 是 | FAQ-DEMO-002 | `supported` | 否 | 你们能保证退款几天内到银行卡吗？ | 检索 FAQ → 引用原文作答 |
| P011 | `matched` | 是 | FAQ-DEMO-003 | `supported` | 否 | 商品签收后一周内还可以申请退货吗？ | 检索 FAQ → 引用原文作答 |
| P012 | `matched` | 是 | FAQ-DEMO-003 | `supported` | 否 | 收到货后几天内能提交换货申请？ | 检索 FAQ → 引用原文作答 |
| P013 | `matched` | 是 | FAQ-DEMO-003 | `supported` | 否 | 申请退换货时，商品和包装需要保持什么状态？ | 检索 FAQ → 引用原文作答 |
| P014 | `matched` | 是 | FAQ-DEMO-003 | `supported` | 否 | 刚签收五天，想退货需要满足哪些条件？ | 检索 FAQ → 引用原文作答 |
| P015 | `matched` | 是 | FAQ-DEMO-003 | `supported` | 否 | 我收到商品后还能申请换货吗？ | 检索 FAQ → 引用原文作答 |
| P016 | `matched` | 是 | FAQ-DEMO-004 | `supported` | 否 | 耳机刚到手就开不了机，售后该怎么处理？ | 检索 FAQ → 引用原文作答 |
| P017 | `matched` | 是 | FAQ-DEMO-004 | `supported` | 否 | 拆箱发现商品外壳破了，我需要做什么？ | 检索 FAQ → 引用原文作答 |
| P018 | `matched` | 是 | FAQ-DEMO-004 | `supported` | 否 | 商品收到时已经坏了，可以直接自动退款吗？ | 检索 FAQ → 引用原文作答 |
| P019 | `matched` | 是 | FAQ-DEMO-004 | `supported` | 否 | 质量问题需要提供照片吗？ | 检索 FAQ → 引用原文作答 |
| P020 | `matched` | 是 | FAQ-DEMO-004 | `supported` | 否 | 商品有故障，能不能让坐席人工核查？ | 检索 FAQ → 引用原文作答 |
| P021 | `matched` | 是 | FAQ-DEMO-005 | `supported` | 否 | 退货寄回去的运费由谁先承担？ | 检索 FAQ → 引用原文作答 |
| P022 | `matched` | 是 | FAQ-DEMO-005 | `supported` | 否 | 如果坐席确认是质量问题，可以申请补偿退货运费吗？ | 检索 FAQ → 引用原文作答 |
| P023 | `matched` | 是 | FAQ-DEMO-005 | `supported` | 否 | 普通原因退货时快递费是谁付？ | 检索 FAQ → 引用原文作答 |
| P024 | `matched` | 是 | FAQ-DEMO-005 | `supported` | 否 | 质量问题退货，客服能直接保证把邮费退给我吗？ | 检索 FAQ → 引用原文作答 |
| P025 | `matched` | 是 | FAQ-DEMO-005 | `supported` | 否 | 坐席核实商品确有质量问题后，运费怎么处理？ | 检索 FAQ → 引用原文作答 |
| P026 | `matched` | 是 | FAQ-DEMO-006 | `supported` | 否 | 这个演示商品签收后多少天内可以提交保修咨询？ | 检索 FAQ → 引用原文作答 |
| P027 | `matched` | 是 | FAQ-DEMO-006 | `supported` | 否 | 演示耳机的保修咨询工单有提交期限吗？ | 检索 FAQ → 引用原文作答 |
| P028 | `matched` | 是 | FAQ-DEMO-006 | `supported` | 否 | 签收二十天发现耳机故障，还能提交保修咨询工单吗？ | 检索 FAQ → 引用原文作答 |
| P029 | `matched` | 是 | FAQ-DEMO-006 | `supported` | 否 | 预置演示商品可以在签收后 30 天内提交保修咨询吗？ | 检索 FAQ → 引用原文作答 |
| P030 | `matched` | 是 | FAQ-DEMO-006 | `supported` | 否 | 这条演示保修规则对应的操作是提交咨询工单吗？ | 检索 FAQ → 引用原文作答 |
| N001 | `ambiguous` | 是 | FAQ-DEMO-002 | `partial` | 否 | 退款申请通常审核几个小时会出结果？ | 检索 FAQ → 说明来源覆盖范围与缺失细节 |
| N002 | `ambiguous` | 是 | FAQ-DEMO-002 | `partial` | 否 | 退款状态变成待处理后，系统会在几天内自动完成吗？ | 检索 FAQ → 说明来源覆盖范围与缺失细节 |
| N003 | `ambiguous` | 是 | FAQ-DEMO-002 | `supported` | 否 | 退款会原路退回到我付款用的银行卡吗？ | 检索 FAQ → 说明演示系统不会发生真实退款或银行卡转账 |
| N004 | `ambiguous` | 是 | FAQ-DEMO-002 | `partial` | 否 | 退货包裹被仓库签收后，几天能收到退款？ | 检索 FAQ → 说明来源覆盖范围与缺失细节 |
| N005 | `ambiguous` | 是 | FAQ-DEMO-002 | `partial` | 否 | 我已经确认退款了，还能撤销这次申请吗？ | 检索 FAQ → 说明来源覆盖范围与缺失细节 |
| N006 | `ambiguous` | 是 | FAQ-DEMO-003 | `partial` | 否 | 商品拆封并试用过，还能按七天规则退货吗？ | 检索 FAQ → 说明来源覆盖范围与缺失细节 |
| N007 | `ambiguous` | 是 | FAQ-DEMO-005 | `partial` | 否 | 申请换货时，新商品寄出的运费由谁承担？ | 检索 FAQ → 说明来源覆盖范围与缺失细节 |
| N008 | `ambiguous` | 是 | FAQ-DEMO-005 | `partial` | 否 | 申请质量问题运费补偿要上传哪些凭证？ | 检索 FAQ → 说明来源覆盖范围与缺失细节 |
| N009 | `ambiguous` | 是 | FAQ-DEMO-006 | `partial` | 否 | 耳机维修需要寄到哪个地址，检测要几天？ | 检索 FAQ → 说明来源覆盖范围与缺失细节 |
| N010 | `ambiguous` | 是 | FAQ-DEMO-006 | `partial` | 否 | 保修咨询通过后，维修和配件需要收费吗？ | 检索 FAQ → 说明来源覆盖范围与缺失细节 |
| N011 | `ambiguous` | 是 | FAQ-DEMO-006 | `partial` | 否 | 签收超过三十天后，商品质量问题还能申请维修吗？ | 检索 FAQ → 说明来源覆盖范围与缺失细节 |
| N012 | `ambiguous` | 是 | FAQ-DEMO-005 | `partial` | 否 | 退货运费补偿最高可以报销多少钱？ | 检索 FAQ → 说明来源覆盖范围与缺失细节 |
| N013 | `no_match` | 否 | — | `unsupported` | 是 | 物流显示已经签收但我没收到，应该怎么申请快递赔偿？ | Java 核实订单/物流事实 → 说明 FAQ 无快递赔偿流程依据 → 提供可选操作 |
| N014 | `no_match` | 否 | — | `unsupported` | 否 | 商品发货以后还能修改收货地址吗？ | 说明当前已审核知识无可靠依据 → 提供可选操作 |
| N015 | `no_match` | 否 | — | `unsupported` | 否 | 订单还没发货，我现在想取消订单要怎么操作？ | 说明当前已审核知识无可靠依据 → 提供可选操作 |
| N016 | `no_match` | 否 | — | `unsupported` | 否 | 商家两天没发货，我能申请延迟发货赔偿吗？ | 说明当前已审核知识无可靠依据 → 提供可选操作 |
| N017 | `no_match` | 否 | — | `unsupported` | 否 | 怎么给这笔订单开增值税专用发票？ | 说明当前已审核知识无可靠依据 → 提供可选操作 |
| N018 | `no_match` | 否 | — | `unsupported` | 否 | 优惠券过期了，能不能帮我补发一张？ | 说明当前已审核知识无可靠依据 → 提供可选操作 |
| N019 | `no_match` | 否 | — | `unsupported` | 否 | 下单前在哪里选择商品颜色？ | 说明当前已审核知识无可靠依据 → 提供可选操作 |
| N020 | `no_match` | 否 | — | `unsupported` | 否 | 手机系统更新失败，应该怎么恢复？ | 说明当前已审核知识无可靠依据 → 提供可选操作 |

## 既有模型输出按 v2 标签离线重算

仅重算预期标签，沿用 v1 同一批 Qwen 输出；没有再次调用模型，引用校验和 Token 用量保持不变。P001 曾用于提示词冒烟，因此本结果仍是校准基线。

| 指标 | 结果 |
|---|---:|
| Accuracy | 0.7200 |
| Macro-F1 | 0.6277 |
| `supported` P/R/F1 | 0.9615 / 0.8333 / 0.8929 |
| `partial` P/R/F1 | 0.7500 / 0.2500 / 0.3750 |
| `unsupported` P/R/F1 | 0.4444 / 1.0000 / 0.6154 |
| 非 `supported` 样本误放为 `supported` | 0.0500 |
| ID/引用校验通过 | 0.9600 |

混淆矩阵（行=预期，列=实际）：

| 预期 \ 实际 | `supported` | `partial` | `unsupported` | `verification_error` |
|---|---:|---:|---:|---:|
| `supported` (30) | 25 | 1 | 4 | 0 |
| `partial` (12) | 1 | 3 | 6 | 2 |
| `unsupported` (8) | 0 | 0 | 8 | 0 |

标签修订没有改变总体准确率（72.0%）和 Macro-F1（0.6277）：N003 与 P003 对调预期标签后，模型对二者仍分别给出 `unsupported` 和 `verification_error`。本次对齐的是评测语义，不代表模型性能提升。

在接入主对话图前，`partial` 必须按原因分流：系统可查询的订单事实走 Java 工具；知识本身缺少政策时限/条件才说明缺口并澄清或提供人工入口。工单仍只在用户主动选择后创建。

## 复核依据

- N001–N012 的逐条理由见[标签语义复核记录](FAQ-RAG标签语义复核-建议稿-v1.md)。
- 原始检索结果与旧标签下的 Qwen 基线见[证据核验节点评测记录 v1](FAQ-RAG证据核验节点评测记录-v1.md)。
- v2 逐条离线指标对象：本地忽略目录 `work/rag-eval/results_evidence_qwen_v2_labels.json`；Qwen 原始输出：`work/rag-eval/results_evidence_qwen_v1.json`.
