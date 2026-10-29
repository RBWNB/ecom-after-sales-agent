# FAQ/RAG 证据核验节点评测记录 v1

**日期：** 2026-10-19  
**数据集：** [FAQ/RAG 证据门控评测集 v1](FAQ-RAG证据门控评测集-v1.md)  
**范围：** 同一个 Qwen Plus 适配器调用独立 LangGraph 证据核验子图；使用此前固定的 50 条 Chroma Top-3 检索结果作为输入。没有把核验节点接入产品主对话图，也没有触发退款、订单写操作或工单。

## 环境与执行方式

- Python `3.13.16`、LangGraph `1.2.15`、`langchain-openai` `1.7.1`、ChromaDB `1.5.9`；FAQ 向量模型为百炼 `text-embedding-v4`，1024 维。
- 生成模型配置为 `qwen-plus`，与 Agent 适配器复用同一百炼账号和模型配置。LangChain 使用 JSON Object 输出模式，Pydantic 在应用侧校验结构；Qwen 的 JSON Object 模式保证 JSON 语法，不保证符合内部 schema，故字段、状态值和证据引用仍由应用验证。官方文档说明严格 JSON Schema 的适用型号范围较窄：[百炼结构化输出说明](https://help.aliyun.com/zh/model-studio/qwen-structured-output)。
- 每题输入原问题和前一轮检索保存的 Top-3 候选，包括 FAQ ID、标题、版本、来源、文本和距离。核验结果必须引用候选 FAQ ID，且 `quote` 必须是对应候选文本的精确子串；校验失败置为 `verification_error`，不当作成功证据。
- 并发上限为 3。此前一次调试运行因模型没有复用 schema 字段名而解析失败；提示词明确字段名与 JSON 示例后，单独运行 P001，得到 `supported` 且引用校验通过，再执行以下基线。调试失败轮未纳入指标。
- P001 被用于提示词冒烟，故该结果是 MVP 校准基线，不是盲测。50 条规模适合初步定位风险，不足以证明生产级表现。

## 三分类结果

映射规则为 `matched → supported`、`ambiguous → partial`、`no_match → unsupported`。混淆矩阵按预期标签为行、模型输出为列：

| 预期 \ 模型输出 | `supported` | `partial` | `unsupported` | `verification_error` |
|---|---:|---:|---:|---:|
| `supported`（30） | 25 | 1 | 3 | 1 |
| `partial`（12） | 1 | 3 | 7 | 1 |
| `unsupported`（8） | 0 | 0 | 8 | 0 |

| 指标 | 结果 |
|---|---:|
| 总体准确率 | 36/50（72.0%） |
| Macro-F1 | 0.6277 |
| `supported` 精确率 / 召回率 / F1 | 0.9615 / 0.8333 / 0.8929 |
| `partial` 精确率 / 召回率 / F1 | 0.7500 / 0.2500 / 0.3750 |
| `unsupported` 精确率 / 召回率 / F1 | 0.4444 / 1.0000 / 0.6154 |
| 非 `supported` 预期样本被误判为 `supported` | 1/20（5.0%） |
| 证据 ID/原文引用校验通过 | 48/50（96.0%） |
| 模型用量 | 输入 55,468、输出 3,890、总计 59,358 Token |

“非 `supported` 预期样本误判为 `supported`”包括 12 条 `partial` 与 8 条 `unsupported`。其中 N011 是唯一误放行的负例：FAQ 只明确允许签收后 30 天内提交保修咨询，模型却把“超过 30 天”的询问判成了可支持。

## 错例观察

- **引用检查失败关闭：**P003 输出了 `supported`，但摘录不是候选原文的连续子串，应用把状态改为 `verification_error`。N007 输出 `partial` 却没有给出必需证据，也被安全拦截。
- **`partial` 与 `unsupported` 边界：**12 条预期 `partial` 中仅 3 条正确分为 `partial`；7 条被判为 `unsupported`、1 条被误放行、1 条验证失败。模型倾向要求候选文本直接回答具体问题，而数据集的 `ambiguous` 标签强调“有相关 FAQ，但未覆盖被问的细节”。
- **否定规则没有稳定视为回答依据：**P007/P010 问退款到账时间或保证时限；FAQ 明确说系统不发起真实退款且不承诺到账时间，但模型分为 `unsupported`。P018 问是否能自动退款；FAQ 明确说不会自动批准、须人工核查，也被分为 `unsupported`。对这类是/否问题，来源中的明确否定本身可构成回答依据。
- **部分政策被过度外推：**N011 询问超过 30 天后还能否维修，来源只覆盖 30 天内的保修咨询；模型引用该期限后仍判 `supported`。后续规则需明确禁止把有限期限内的政策外推到期限之外。
- **普通流程问题被过度澄清：**P016 问商品刚收到无法开机应如何处理，来源已说明保留商品/包装、描述现象并由坐席人工核查；模型输出 `partial`，又追问基础排障和视频材料等语料外细节。

## 结论与下一步

1. **技术链路可行。** Qwen Plus JSON Object、LangGraph 独立节点、Pydantic 结构验证及精确引用校验已跑通；引用失败不会误放行。JSON 语法有效不代表语义分类正确。
2. **当前不应自动作为最终答复门控。** 72.0% 准确率与 0.6277 macro-F1，尤其 `partial` 召回 25%，不足以支持无人工监督的答复路由。此版本只作为离线/影子评估，不授权业务操作。
3. **先复核标注规约，再调提示词。** 重点逐条审阅 12 条 `ambiguous` 样本，明确 `partial` 是否要求至少存在可回答的事实，还是相关来源只用于说明覆盖边界也算部分支持；同时审阅 P007、P010、P018、N011、P016 等边界样本。保留 v1 原始标签并版本化后续变更，避免为了提高同一评测集分数而静默改标。
4. **补充独立保留集。** 在固定标签规约后再校准提示词/检索组合，并以未参与调参的问题检查支持类误放行、引用准确率和各类召回。当前 P001 已用于提示词冒烟，不能当作盲测证据。
5. **仍待实现产品集成。** 后续再将 `search_faq → evidence_check → supported/partial/unsupported` 接入客服主图，按状态连接带引用答复、澄清和可选人工入口；工单仍仅在用户主动选择后创建。

## Token 成本估算

本次共 55,468 个输入 Token、3,890 个输出 Token。按百炼北京区页面所列 `qwen-plus` 输入 ¥0.8/百万 Token、输出 ¥2/百万 Token 粗估，约为 **¥0.052**；实际费用会因服务地域、缓存、优惠或账号计费策略而异。[百炼 qwen-plus 模型信息与价格](https://help.aliyun.com/zh/model-studio/qwen-plus)

## 复现材料

- 临时评测脚本：`work/rag-eval/evaluate_evidence_gate_qwen.py`（在 `.gitignore` 忽略目录，属于本地实验脚本，尚非正式 CLI）。
- 逐条模型结果：`work/rag-eval/results_evidence_qwen_v1.json`（本地忽略目录）。
- 证据核验实现：`agent/src/after_sales_agent/evidence.py`、`agent/src/after_sales_agent/evidence_graph.py`；Qwen 适配器在 `agent/src/after_sales_agent/models.py`。

## 后续版本

本文件保留 2026-10-19 的首轮基线。之后已复核标签并形成 v2，完成三轮提示词校准及独立 20 条保留集评测；请参阅[FAQ/RAG 证据核验提示词校准与保留集评测 v1](FAQ-RAG证据核验校准与保留集评测-v1.md)。
