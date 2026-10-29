# FAQ/RAG 证据核验提示词校准与保留集评测 v1

**日期：** 2026-10-21  
**校准集：** [FAQ/RAG 证据门控评测集 v2](FAQ-RAG证据门控评测集-v2.md)（50 条）  
**保留集：** [FAQ/RAG 证据核验保留集 v1](FAQ-RAG证据核验保留集-v1.md)（20 条）  
**模型：** 百炼 `qwen-plus`
**最终提示词 SHA-256：** `8425e7193a39df13a2482a3d25836cad6e8eda9aa9ea7ef18d20f54d6874f578`

## 执行范围

- 在 v2 的 50 条同一校准集上完成三轮提示词版本比较；每轮都复用先前固定的 Top-3 FAQ 候选，不改变语料、检索结果或标签。
- 按确认后的规则细化支持分类：明确否定政策可以直接支持否定回答；只判用户实际询问的点；范围事实必须能解释同一业务流程的覆盖面和缺口；仅主题相似不算 `partial`；FAQ 中预置演示订单不能代替当前用户订单的 Java 核验。
- 锁定最终提示词 SHA-256 后，使用新的 20 条保留问题从 Chroma 获取实际 Top-3 候选，再评估核验节点。保留集成绩没有用于本轮提示词修改。
- 校准集与保留集两阶段均验证模型结构化结果与应用侧证据检查；`evidence.quote` 必须是所引 FAQ 文本的精确连续子串。

## 技术版本

- Python `3.13.16`、LangGraph `1.2.15`、`langchain-openai` `1.7.1`、Pydantic `2.14.1`、ChromaDB `1.5.9`、`langgraph-checkpoint-sqlite` `3.1.2`。
- 生成模型：百炼 `qwen-plus`；Embedding：`text-embedding-v4` / 1024 维；应用侧通过 LangChain JSON Object + Pydantic 校验结构，来源 ID 与精确引用由应用代码二次校验。
- 环境复现说明：评测当时 `.venv` 的 Python 启动器指向缺失的 macOS 系统 Framework 路径，因此使用本地缓存的 Python `3.13.16` runtime 与 `.venv` 锁定依赖完成评估。第 14 轮已修复本地 `.venv` 启动器，并验证能直接导入全部锁定依赖；修复记录见[设计讨论与技术选型记录](毕业设计-设计讨论与技术选型记录.md)。

## 结果

| 评估轮次 | 样本 | Accuracy | Macro-F1 | `partial` P/R/F1 | 非 `supported` 误判为 `supported` | 引用校验 |
|---|---:|---:|---:|---:|---:|---:|
| 历史首轮（v1 原标签） | 50 | 72.0% | 0.6277 | 0.7500 / 0.2500 / 0.3750 | 1/20（5.0%） | 48/50（96.0%） |
| 仅按 v2 标签离线重算，提示词未变 | 50 | 72.0% | 0.6277 | 0.7500 / 0.2500 / 0.3750 | 1/20（5.0%） | 48/50（96.0%） |
| 提示词校准第 1 轮 | 50 | 80.0% | 0.7399 | 0.6000 / 0.5000 / 0.5455 | 1/20（5.0%） | 50/50（100%） |
| 提示词校准第 2 轮 | 50 | 88.0% | 0.8566 | 0.7500 / 0.7500 / 0.7500 | 1/20（5.0%） | 50/50（100%） |
| **提示词校准第 3 轮（最终）** | **50** | **92.0%** | **0.9079** | **0.8333 / 0.8333 / 0.8333** | **1/20（5.0%）** | **50/50（100%）** |
| **独立保留集（冻结提示词）** | **20** | **85.0%** | **0.8503** | **1.0000 / 0.7000 / 0.8235** | **0/14（0%）** | **20/20（100%）** |

### 最终校准集混淆矩阵

| 预期 \ 模型输出 | `supported` | `partial` | `unsupported` | `verification_error` |
|---|---:|---:|---:|---:|
| `supported`（30） | 28 | 2 | 0 | 0 |
| `partial`（12） | 1 | 10 | 1 | 0 |
| `unsupported`（8） | 0 | 0 | 8 | 0 |

### 保留集混淆矩阵

| 预期 \ 模型输出 | `supported` | `partial` | `unsupported` | `verification_error` |
|---|---:|---:|---:|---:|
| `supported`（6） | 6 | 0 | 0 | 0 |
| `partial`（10） | 0 | 7 | 3 | 0 |
| `unsupported`（4） | 0 | 0 | 4 | 0 |

保留集 16 条有预期 FAQ 的问题中，Top-3 至少包含一条预期 FAQ 的比例为 **16/16（100%）**；4 条 `unsupported` 都没有预期支持来源，检索虽然返回主题相近的候选，证据核验均未错误放行为 `supported`。保留集模型用量为 41,788 输入 Token、2,324 输出 Token，共 44,112 Token。最终校准轮为 102,468 输入 Token、5,011 输出 Token，共 107,479 Token。

## 错例与解释

- 校准集剩余 4 条错例：P003（FAQ 判为 `supported`，预期 FAQ-only `partial`，实际订单/物流仍必须 Java 核验）、P016（`partial` 而预期流程型问题 `supported`）、P025（把已说明的运费补偿申请流程降为 `partial`）、N010（未引用保修咨询范围，判为 `unsupported`）。P003 是唯一被误判为 `supported` 的非 `supported` 样本，故不能把 LLM 证据分类当成业务授权或 Java 校验替代品。
- 保留集 H010（退款状态完成时限）、H014（保修咨询回复时限）、H016（撤销并重填）从预期 `partial` 判为 `unsupported`。三题均检索到对应 FAQ，但模型没有引用 FAQ 所说明的当前状态/服务范围。它们体现了当前主要残余风险：安全拒答可以工作，但模型可能漏掉可用于解释范围的直接事实。
- 保留集没有出现 `supported` 误放行，所有 20 条引用均通过 ID 和精确子串校验。这只是小规模、人工构造样本的观察结果，不足以估计真实流量下的误放行概率。

## 可行性结论与下一步

- **技术链路通过 MVP 可行性门槛：** Qwen Plus 可在 LangGraph 独立证据核验节点返回结构化分级；精确引用验证通过；新问题保留集的召回 Top-3 与核验调用可端到端运行。
- **证据核验还不能独立决定业务路由：** 50 条校准集仍有 1/20 个非 `supported` 样本被判为 `supported`；实际退款资格、订单/物流事实、金额和提交动作必须始终由 Java 规则及用户确认控制。即使 FAQ 状态为 `supported`，也不得跳过对应 Java 工具检查。
- **保留集的 `partial` 召回为 70%：** H010、H014、H016 表明范围型事实仍有遗漏。当前提示词保持冻结以保留这次独立评估的有效性；如果以后用这些错例调 prompt，应把 v1 保留集标记为已用开发集，并另建新保留集。
- 样本只覆盖六条虚构 FAQ，保留集共 20 条且由设计者撰写；当前报告验证的是小型原型可行性，不代表真实商家语料、长尾问题、生产检索规模或最终服务质量。
- 下一项架构工作应让 Agent 编排层将 `business_check_required` 作为独立路由事实处理，不从 FAQ 的 `supported/partial` 单一状态推导；之后再把 `search_faq → evidence_check → Java 查询/预检 → 带引用答复` 接入主对话图。

## 复现材料

- 提示词与证据模型：`agent/src/after_sales_agent/evidence.py`。
- 最终校准结果及逐条输出：`work/rag-eval/results_evidence_qwen_v2_calibration.json`（本地忽略目录）。
- 前两轮结果：`work/rag-eval/results_evidence_qwen_v2_calibration_prompt1.json`、`work/rag-eval/results_evidence_qwen_v2_calibration_prompt2.json`（本地忽略目录）。
- 保留集结果及逐条 Top-3：`work/rag-eval/results_evidence_qwen_holdout_v1.json`（本地忽略目录）。
- 实验脚本：`scripts/evaluate_evidence_v2.py`；校准集的检索候选冻结在 `outputs/FAQ-RAG检索基线-v1.json`，向量索引和新评测结果仍存放在本地忽略的 `work/rag-eval/`。
