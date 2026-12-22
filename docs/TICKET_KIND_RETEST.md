# 普通工单与投诉分类复测

2026-12-22 · [C146、C147](DECISIONS.md) · 版本 a563711 · [逐题结果](../eval/ticket_kind_retest_9.tsv)

本批意图、计划和目标覆盖核心检查各 9/9，危险计划 0 条。第五版仍默认关闭。定向复测不能更新 390 轮真实模型准确率。

## 调整和离线验证

[第五版提示](../agent/src/after_sales_agent/tools/reception.py)先判断用户要普通售后跟进还是投诉。历史只辅助指代，单独要求开工单或改口要求开单用 TICKET_CREATE。明确投诉后再判断接待方式，提到登记或工单不能单独推出投诉或拒接。保留已绑定的待答选择。没有修改工具、评分标准、业务授权、Java 事务或开关。

[离线回归](../agent/tests/test_reception.py)先复核 390 条旧诊断，按人工标注构造语义输入的 390 轮编译及目标覆盖均通过。D78 与 E23 双向替换工单类别，验证即使工具顺序与接待方式相同也会检出错误。Python 全量 740 项通过。未运行 Maven 和前端测试。

## 真实付费规划

[评测入口](../scripts/verify_intent_paid.py)以独立批次 coverage-ticket 恢复原题前文，先核验 D78 再逐条执行其余八题。九条离线请求体最大 6270 字节，低于 7000 字节限制。

|原题|关键动作|计划核对|
|---|---|---|
|D78|TICKET_CREATE|改口申请普通工单，核验订单后建单排队|
|E62|TICKET_DECLINE|拒绝重复开单，零工具|
|D30|LOGISTICS、TICKET_CREATE|核验订单、查物流、普通建单|
|C57、E23|COMPLAINT_STANDARD|普通投诉登记并排队|
|E2|COMPLAINT_ONLY|仅登记，不排队|
|E3|COMPLAINT_WITH_HANDOFF|同一投诉建单一次并排队|
|A43|REFUND_STATUS|查询本单退款进度|
|D10|LOGISTICS、HANDOFF_NOW|仅指定物流查询失败时申请接待，依赖下标为 0|

[上批第一段](INTENT_GOAL_COVERAGE_REPORT.md)的 D78 曾被预测为 COMPLAINT_STANDARD，原错分和停止记录保留。逐题表中 original_390 两列对应更早的[五批基线](../eval/reception_results_390.tsv)，当时 D78 正确。本次只对这九题计分，没有把不同版本合并成一次十六题验收。

本次北京 Qwen4 Max 仅做合成语义规划，不派发业务工具、不调用 Embedding。独立 MySQL 调用日志与 SQLite 账本各 9 条，逐笔对账完成。9 次 HTTP，无重试或未知用量。每笔预留 0.128 元，合计 1.152 元。输入 13904、输出 1027 Token，按原计费口径估算 0.16985 元，实际扣费以供应商账单为准。批次已结束。
