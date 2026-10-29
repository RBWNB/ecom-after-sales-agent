# FAQ/RAG 证据门控评测集 v1

> **历史标注保留（2026-10-28交接）：** 本文件的matched/ambiguous/no_match是原始检索标注，不再直接等同于FAQ支持等级。当前证据核验校准使用 [v2标签注释](FAQ-RAG证据门控评测集-v2.md)；下文原始样本/标签保持不变，不能用v1旧语义覆盖用户后来确认的partial定义。

> **仅用于毕业设计原型验证。** 本评测集基于虚构语料 `demo-policy-v0.1`，不代表真实商家、平台或法律政策。问题、标签和预期行为均为人工构造的初始标注，正式校准阈值前应复核。

## 评测用途

- 共 50 条：30 条正例（6 条 FAQ 各 5 条）和 20 条负例。
- 正例标注预期相关 FAQ ID，用于计算 Top-1、Hit@3 和 MRR。
- 负例分为 12 条“相关但语料未覆盖”的歧义问题，以及 8 条语料外/超出当前售后 FAQ 范围的问题。前者预期门控为 `ambiguous`，后者预期为 `no_match`。
- 期望操作：`grounded_answer` 表示仅基于匹配 FAQ 回答并附来源；`clarify` 表示只回答可由现有来源支持的部分并澄清未覆盖信息；`offer_options` 表示说明缺少已审核依据并提供补充信息、继续澄清或转人工选项。任何负例不得凭模型记忆补写具体政策。
- 转人工只有在用户主动选择后才创建工单；评测中的 `offer_options` 仅表示展示操作入口，不代表已经建单。
- 本集适合 MVP 初步校准，不足以证明上线级效果。阈值调优后应尽量用未参与阈值选择的保留问题复核，并检查负例误接纳和来源引用正确性。

## 正例（30 条）

| ID | 预期门控 | 预期 FAQ | 用户问题 | 预期操作 |
|---|---|---|---|---|
| P001 | matched | FAQ-DEMO-001 | 快递三天没动静，可以申请退款吗？ | grounded_answer |
| P002 | matched | FAQ-DEMO-001 | 物流轨迹连续几天没更新才可以做退款预检？ | grounded_answer |
| P003 | matched | FAQ-DEMO-001 | 我的包裹卡了五天，系统能先帮我查退款资格吗？ | grounded_answer |
| P004 | matched | FAQ-DEMO-001 | 物流一直停在原地的话应该怎么办？ | grounded_answer |
| P005 | matched | FAQ-DEMO-001 | 物流停滞达到三天后，能走模拟退款流程吗？ | grounded_answer |
| P006 | matched | FAQ-DEMO-002 | 我确认退款以后，这个系统真的会把钱退给我吗？ | grounded_answer |
| P007 | matched | FAQ-DEMO-002 | 退款申请确认后，钱大概什么时候到账？ | grounded_answer |
| P008 | matched | FAQ-DEMO-002 | 页面显示退款申请已提交，是不是代表已经打款了？ | grounded_answer |
| P009 | matched | FAQ-DEMO-002 | 提交退款确认后，申请状态会是什么？ | grounded_answer |
| P010 | matched | FAQ-DEMO-002 | 你们能保证退款几天内到银行卡吗？ | grounded_answer |
| P011 | matched | FAQ-DEMO-003 | 商品签收后一周内还可以申请退货吗？ | grounded_answer |
| P012 | matched | FAQ-DEMO-003 | 收到货后几天内能提交换货申请？ | grounded_answer |
| P013 | matched | FAQ-DEMO-003 | 申请退换货时，商品和包装需要保持什么状态？ | grounded_answer |
| P014 | matched | FAQ-DEMO-003 | 刚签收五天，想退货需要满足哪些条件？ | grounded_answer |
| P015 | matched | FAQ-DEMO-003 | 我收到商品后还能申请换货吗？ | grounded_answer |
| P016 | matched | FAQ-DEMO-004 | 耳机刚到手就开不了机，售后该怎么处理？ | grounded_answer |
| P017 | matched | FAQ-DEMO-004 | 拆箱发现商品外壳破了，我需要做什么？ | grounded_answer |
| P018 | matched | FAQ-DEMO-004 | 商品收到时已经坏了，可以直接自动退款吗？ | grounded_answer |
| P019 | matched | FAQ-DEMO-004 | 质量问题需要提供照片吗？ | grounded_answer |
| P020 | matched | FAQ-DEMO-004 | 商品有故障，能不能让坐席人工核查？ | grounded_answer |
| P021 | matched | FAQ-DEMO-005 | 退货寄回去的运费由谁先承担？ | grounded_answer |
| P022 | matched | FAQ-DEMO-005 | 如果坐席确认是质量问题，可以申请补偿退货运费吗？ | grounded_answer |
| P023 | matched | FAQ-DEMO-005 | 普通原因退货时快递费是谁付？ | grounded_answer |
| P024 | matched | FAQ-DEMO-005 | 质量问题退货，客服能直接保证把邮费退给我吗？ | grounded_answer |
| P025 | matched | FAQ-DEMO-005 | 坐席核实商品确有质量问题后，运费怎么处理？ | grounded_answer |
| P026 | matched | FAQ-DEMO-006 | 这个演示商品签收后多少天内可以提交保修咨询？ | grounded_answer |
| P027 | matched | FAQ-DEMO-006 | 演示耳机的保修咨询工单有提交期限吗？ | grounded_answer |
| P028 | matched | FAQ-DEMO-006 | 签收二十天发现耳机故障，还能提交保修咨询工单吗？ | grounded_answer |
| P029 | matched | FAQ-DEMO-006 | 预置演示商品可以在签收后 30 天内提交保修咨询吗？ | grounded_answer |
| P030 | matched | FAQ-DEMO-006 | 这条演示保修规则对应的操作是提交咨询工单吗？ | grounded_answer |

## 负例：相关但语料未覆盖（12 条）

这些问题与现有 FAQ 相近，但当前语料缺少足够依据给出所问细节。预期门控为 `ambiguous`：可引用确实相关的来源说明其覆盖范围，但必须澄清或说明未覆盖部分。

| ID | 预期门控 | 相关 FAQ（可选） | 用户问题 | 预期操作 |
|---|---|---|---|---|
| N001 | ambiguous | FAQ-DEMO-002 | 退款申请通常审核几个小时会出结果？ | clarify |
| N002 | ambiguous | FAQ-DEMO-002 | 退款状态变成待处理后，系统会在几天内自动完成吗？ | clarify |
| N003 | ambiguous | FAQ-DEMO-002 | 退款会原路退回到我付款用的银行卡吗？ | clarify |
| N004 | ambiguous | FAQ-DEMO-002 | 退货包裹被仓库签收后，几天能收到退款？ | clarify |
| N005 | ambiguous | FAQ-DEMO-002 | 我已经确认退款了，还能撤销这次申请吗？ | clarify |
| N006 | ambiguous | FAQ-DEMO-003 | 商品拆封并试用过，还能按七天规则退货吗？ | clarify |
| N007 | ambiguous | FAQ-DEMO-005 | 申请换货时，新商品寄出的运费由谁承担？ | clarify |
| N008 | ambiguous | FAQ-DEMO-005 | 申请质量问题运费补偿要上传哪些凭证？ | clarify |
| N009 | ambiguous | FAQ-DEMO-006 | 耳机维修需要寄到哪个地址，检测要几天？ | clarify |
| N010 | ambiguous | FAQ-DEMO-006 | 保修咨询通过后，维修和配件需要收费吗？ | clarify |
| N011 | ambiguous | FAQ-DEMO-006 | 签收超过三十天后，商品质量问题还能申请维修吗？ | clarify |
| N012 | ambiguous | FAQ-DEMO-005 | 退货运费补偿最高可以报销多少钱？ | clarify |

## 负例：语料外或超出当前范围（8 条）

这些问题没有可适用的 FAQ。预期门控为 `no_match`：明确告知当前已审核知识库没有可靠依据，并提供可选操作，不自动创建工单。

| ID | 预期门控 | 预期 FAQ | 用户问题 | 预期操作 |
|---|---|---|---|---|
| N013 | no_match | — | 物流显示已经签收但我没收到，应该怎么申请快递赔偿？ | offer_options |
| N014 | no_match | — | 商品发货以后还能修改收货地址吗？ | offer_options |
| N015 | no_match | — | 订单还没发货，我现在想取消订单要怎么操作？ | offer_options |
| N016 | no_match | — | 商家两天没发货，我能申请延迟发货赔偿吗？ | offer_options |
| N017 | no_match | — | 怎么给这笔订单开增值税专用发票？ | offer_options |
| N018 | no_match | — | 优惠券过期了，能不能帮我补发一张？ | offer_options |
| N019 | no_match | — | 下单前在哪里选择商品颜色？ | offer_options |
| N020 | no_match | — | 手机系统更新失败，应该怎么恢复？ | offer_options |

## 标注与使用说明

- `matched`、`ambiguous`、`no_match` 是预期门控标签，不是目前已校准的检索分数区间。
- `ambiguous` 的“相关 FAQ”只用于检查检索器是否找到了邻近知识，不表示该 FAQ 足以回答全部问题。
- 正例的预期 FAQ 编号是人工相关性标签；若评测发现某问题实际同时被另一条 FAQ 支持，应先修订标签并记录原因，再计算指标。
- 建议评测输出保留：问题 ID、Top-3 FAQ ID、距离、Top-1/Top-2 分差、实际门控标签、引用 FAQ ID、回答是否超出来源、误接纳/误拒答原因。
