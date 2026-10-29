# FAQ/RAG 证据门控评测记录 v1

**日期：** 2026-10-19  
**数据集：** [FAQ/RAG 证据门控评测集 v1](FAQ-RAG证据门控评测集-v1.md)  
**范围：** 测试 embedding 查询向量、Chroma Top-3 召回和距离分布；没有调用回答模型，也没有执行工单或退款操作。

## 环境与方法

- FAQ 索引：现有 ChromaDB `1.5.9` 本地 collection，6 条 `demo-policy-v0.1` FAQ；查询过滤 `review_status=approved`、`active=true`。
- 向量模型：百炼 `text-embedding-v4`，1024 维；问题使用 `text_type=query`，每批最多 10 条，向量生成后查询现有索引。
- 评测集：50 条，30 条正例、12 条相关但语料未覆盖的问题（`ambiguous`）、8 条语料外问题（`no_match`）。使用数据集人工标注的预期 FAQ ID 计算排序指标。
- 查询由 5 批 embedding 请求生成；API key 从用户指定的本机环境文件读取，没有写入仓库、脚本或报告。

## 召回结果

| 指标 | 结果 |
|---|---:|
| 正例 Top-1 accuracy | 29/30（96.7%） |
| 正例 Hit@3 | 30/30（100%） |
| 正例 MRR | 0.9833 |
| `ambiguous` 相关 FAQ Hit@3 | 12/12（100%） |

一个正例 `P016` 的 Top-1 是 `FAQ-DEMO-006`，预期 FAQ `FAQ-DEMO-004` 排在 Top-3 内；这类近邻混淆适合在排序阶段观察，不应让答案节点忽略两个来源之间的适用范围。

## 距离分布与门控含义

| 人工标签 | 数量 | Top-1 cosine distance 范围 |
|---|---:|---:|
| `matched` | 30 | 0.1672–0.4591 |
| `ambiguous` | 12 | 0.2243–0.3909 |
| `no_match` | 8 | 0.3584–0.6196 |

三类距离区间明显重叠。尤其 `ambiguous` 与 `matched` 重叠，且 `no_match` 的最小距离 0.3584 低于一些正例距离。当前距离只能作为候选排序特征，无法可靠地独立判断答案是否受来源支持。

为量化阈值限制，在同一 50 条数据上做了探索性阈值扫描：

- 二分类（`matched` vs 其他）最佳距离阈值约为 0.33375，仍有 11/50 个分类错误：4 条正例被拒绝、7 条负例被误接纳。
- 三分类（两个距离阈值将结果分为 `matched` / `ambiguous` / `no_match`）在本数据集上的最高宏平均召回约 0.783、总体准确率 35/50（70%）。一个扫描点为 `t1=0.26915`、`t2=0.35255`：30 条正例中只有 18 条判为 `matched`，12 条被降级；负例中 9/12 `ambiguous` 与 8/8 `no_match` 分类正确。
- 以上阈值是在同一批 50 条样本上选择并计分，属于对门控可分性的诊断，存在调参过拟合；不能直接作为最终配置或独立效果证明。

## 结论与设计影响

1. `text-embedding-v4` + 当前 FAQ 索引对这批正例的 Top-3 召回表现良好；用户确认的 30+20 评测规模已完成首轮实际检索。
2. 仅靠 Chroma cosine distance 设一个或两个阈值，无法同时保证正例覆盖和语料外拒答，也无法准确识别“命中了相关条目，但条目没有回答问题细节”的 `ambiguous` 情形。暂不把扫描得到的阈值固化进业务。
3. 下一步设计应把“相关 FAQ 召回”与“候选来源是否支持当前问题中的具体结论”拆成两个检查点。可评估一个受限的结构化证据核验节点：只能基于候选来源返回 `supported` / `partial` / `unsupported`、允许引用的 `doc_id` 和原文证据片段；服务端验证引用 ID 与证据片段确实属于检索结果。`partial` 转澄清，`unsupported` 说明无已审核依据并提供可选操作。
4. 证据核验节点只是政策文本支持性检查，仍不得判定退款资格、金额、订单事实或执行提交；这些继续由 Java 规则和用户确认控制。工单仅在用户主动选择转人工时创建。
5. 结构化证据核验还需独立评估其误判率和引用片段校验；在此之前，本轮只确认距离分数不能单独承担分级门控，尚未确认核验节点使用同一 LLM 还是独立模型。

如决定采用 Qwen 的结构化证据输出，百炼文档列出非思考模式下的 Qwen-Plus 系列支持 JSON Object；严格 JSON Schema 仅列出特定型号系列。MVP 可先由适配层请求 JSON Object，再在 Python 侧按内部 schema 校验，不把 API 返回格式视作语义正确性的证明。

首轮逐条召回结果最初保存在忽略目录 `work/rag-eval/results_gate_v1.json`，临时评测脚本在 `work/rag-eval/evaluate_gate_v1.py`。后续已将相同的固定候选结果复制为 `outputs/FAQ-RAG检索基线-v1.json`，供正式证据核验校准脚本复用；临时脚本仍留在本地工作目录。

## 技术资料

- [百炼 `text-embedding-v4` 模型信息](https://help.aliyun.com/zh/model-studio/text-embedding-v4)
- [Chroma Query and Get](https://docs.trychroma.com/docs/querying-collections/query-and-get)
- [百炼千问结构化输出及模型支持范围](https://help.aliyun.com/zh/model-studio/qwen-structured-output)
