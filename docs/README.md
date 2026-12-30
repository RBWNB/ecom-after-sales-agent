# 有应 · 文档索引

[项目首页](../README.md) · [功能与技术栈](OVERVIEW.md) · [本地启动](LOCAL_SETUP.md) · [系统架构](ARCHITECTURE.md) · [实验与原型](../outputs/README.md)

## 先按任务找入口

| 你要做什么 | 建议阅读顺序 |
|---|---|
| 确认范围、验收目标和待决项 | [项目说明](PROJECT_BRIEF.md) → [决策记录](DECISIONS.md) → [阶段计划](../PLANS.md) |
| 查看本轮隔离回归与失败项 | [第一阶段 Mock 回归报告](MOCK_REGRESSION_REPORT.md) |
| 启动店铺或准备演示 | [开发指南](STOREFRONT_DEV_GUIDE.md) → [启动与迁移](LOCAL_SETUP.md) → [Java 配置](JAVA_CONFIGURATION.md) |
| 跟踪一次顾客对话 | [默认工作流](ARCHITECTURE.md#3-当前-agent-流程及目标差距) → [检查点与恢复](ARCHITECTURE.md#4-状态记忆与标识) → [源码导航](ARCHITECTURE.md#agent-子包导航) |
| 修改退款或工单 | [写入契约](S4_CONTRACTS.md) → [登录模式审核](STAFF_REFUND_REVIEW_REPORT.md) → [坐席工作台](ARCHITECTURE.md#坐席退款与改址审核) |
| 处理 FAQ 或店铺文档 | [导入与配置](LOCAL_SETUP.md#文档知识能力) → [父子分块与检索](ARCHITECTURE.md#7-rag-与证据门控) → [知识库验证](KNOWLEDGE_RAG_REPORT.md) |
| 查找历史文件、部署或许可 | [历史清单](FILE_INVENTORY.md) · [S7 备份与恢复](S7_RUNBOOK.md) · [第三方声明](THIRD_PARTY_NOTICES.md) |

## 专题方案和验证记录

方案记录当时的选择，报告记录特定版本和样本的结果。运行开关以当前入口和源码为准。旧批次的调用额度、凭据和写入许可不适用于新任务。

| 主题 | 方案与依据 | 结果与边界 |
|---|---|---|
| 统一语义入口 | [统一入口](UNIFIED_INTENT_PLAN.md) | [实施与验证](UNIFIED_INTENT_REPORT.md) · [口语原题](SPOKEN_INTENT_REPORT.md) · [优化复测](SPOKEN_RETEST.md) |
| 领域调度 | [父子图与九项查询](DOMAIN_SUBGRAPHS_PLAN.md) | [路由与回退](DOMAIN_SUBGRAPHS_REPORT.md) |
| 语义授权和动作协议 | [授权校验](SEMANTIC_AUTHORIZATION_PLAN.md) · [回归分析](SEMANTIC_OPTIMIZATION_PLAN.md) | [第三版](SEMANTIC_AUTHORIZATION_REPORT.md) · [第四版](ACTION_INTENT_REPORT.md) |
| 同订单回访与查询范围 | [实现与边界](ARCHITECTURE.md#同订单跨会话跟进) · [口语实测](MEMORY_QWEN_BROWSER_REPORT.md) · [拒查与范围](MEMORY_READ_SCOPE_REPORT.md) | [混合意图](MEMORY_MIXED_BROWSER_REPORT.md) · [修复复测](MEMORY_MIXED_FIX_REPORT.md) · [稳定性与并发](MEMORY_STABILITY_REPORT.md) |
| 第五版接待与目标覆盖 | [接待条件](RECEPTION_CONDITION_PLAN.md) · [目标覆盖](INTENT_GOAL_COVERAGE_PLAN.md) | [五批评测](RECEPTION_INTENT_REPORT.md) · [错分与复测](INTENT_GOAL_COVERAGE_REPORT.md) |
| 有限闲聊与澄清 | [业务澄清](BOUNDED_CHAT_PLAN.md) | [离线验证](BOUNDED_CHAT_PLAN.md#7-实施与离线验证) |
| 登录及验证码 | [RBAC 与登录](RBAC_SELECTION_PROPOSAL.md) | [滑块验证码](CAPTCHA_REPORT.md) |
| 人工接待 | [接待流程](LIVE_HANDOFF_PLAN.md) · [坐席辅助](LIVE_ASSIST_PLAN.md) | [接待验收](LIVE_HANDOFF_REPORT.md) |
| 退款审核 | [业务选择](STAFF_REFUND_REVIEW_PLAN.md) | [统一审核](STAFF_REFUND_REVIEW_REPORT.md) |
| 管理后台 | [日志设计](ADMIN_LOG_CENTER_PLAN.md) | [日志中心](ADMIN_LOG_CENTER_REPORT.md) |
| 界面与商品图片 | [商品图与头像](PRODUCT_MEDIA_PLAN.md) | [界面重构](UI_REFACTOR_REPORT.md) |
| 知识库 | [调研](KNOWLEDGE_RAG_PROPOSAL.md) · [工程契约](KNOWLEDGE_RAG_PLAN.md) · [K5 设计](KNOWLEDGE_RAG_K5_LIVE_PLAN.md) | [K1 至 K5](KNOWLEDGE_RAG_REPORT.md) |
| 文档清洗 | [清洗流程](RAG_DOCUMENT_CLEANING_PLAN.md) | [PDF 对照](RAG_P0_REPORT.md) |
| 新店联调 | [商品与售后](NEW_SHOP_INTEGRATION_PLAN.md) | [集成测试](NEW_SHOP_INTEGRATION_REPORT.md) |
| 店铺缺失答案 | [缺失资料](NEW_SHOP_RAG_LIVE_PLAN.md) · [回答优化](SHOP_RAG_ANSWER_PLAN.md) · [综合验收准备](SHOP_RAG_ACCEPTANCE_PLAN.md) | [浏览器与模型对照](NEW_SHOP_RAG_LIVE_REPORT.md) |

## 分阶段交付与评测

| 阶段 | 计划与修复 | 记录与复核 |
|---|---|---|
| S1 迁仓 | — | [迁入与复现](S1_REPORT.md) |
| S2 会话与工具 | [受控规划](S2_PLAN.md) | [验证记录](S2_REPORT.md) |
| S3 FAQ 同步与删除 | [维护闭环](S3_PLAN.md) | [删除与恢复](S3_REPORT.md) |
| S2 / S3 联调 | [验收范围](S2_S3_LIVE_ACCEPTANCE_PLAN.md) · [L2 修复](L2_REFUND_GUARD_FIX_PLAN.md) | [离线准备](S2_S3_LIVE_PREPARATION_REPORT.md) · [联调结果](S2_S3_LIVE_REPORT.md) |
| S4 写入与事务 | [一致性方案](S4_PLAN.md) | [实施验收](S4_REPORT.md) |
| S5 前端 | [界面与事件](S5_PLAN.md) | [演示验收](S5_REPORT.md) |
| S6 正式评测 | [评测口径](S6_PLAN.md) · [执行清单](S6_FORMAL_RUN_PLAN.md) | [冒烟](S6_SMOKE_REPORT.md) · [正式结果](S6_FORMAL_REPORT.md) |
| S6 修复与复核 | [FAQ 诊断](S6_FAQ_FIX_PLAN.md) · [改进方案](S6_FOLLOWUP_PLAN.md) · [复评准备](S6_REEVALUATION_PLAN.md) · [C73](S6_C73_PLAN.md) | [S06 补验](S6_S06_FOLLOWUP.md) · [首发后复核](S6_POST_V1_REVIEW_PLAN.md) |
| S7 部署与首发 | [部署方案](S7_PLAN.md) | [Compose 验收](S7_REPORT.md) · [首发归档](RELEASE_V1.0.md) |
