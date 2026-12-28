# 有应 · 智能电商售后客服系统

![v1.5.0](https://img.shields.io/badge/release-v1.5.0-blue)
![Java 21](https://img.shields.io/badge/Java-21-orange)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Vue](https://img.shields.io/badge/Vue-3.5-4FC08D?logo=vuedotjs&logoColor=white)

顾客在订单里说「快递没收到，帮我退款并投诉」，AI 客服小应会查询物流、核对退款条件，并把投诉交给坐席跟进。Java 校验订单归属和金额，**顾客确认后才提交退款申请**，由坐席审核。

这是一个毕业设计演示系统，订单、物流和退款均为模拟数据，不接入真实支付或物流服务。

[快速预览](#快速预览) · [本地启动](#本地启动) · [文档导航](#文档导航)

## 快速预览

无需登录即可预览顾客端和坐席端。准备好 Node.js 24.19.0 和 npm，在仓库根目录运行以下命令。

```bash
npm --prefix web ci
npm --prefix web run dev
```

打开 [小应聊天](http://127.0.0.1:5173/prototype/customer/?xiaoying)、[顾客订单](http://127.0.0.1:5173/prototype/customer/)、[坐席接待](http://127.0.0.1:5173/prototype/staff/#active) 或 [退款审核](http://127.0.0.1:5173/prototype/staff/#review)。这些独立演示使用模拟数据，无需后端或模型密钥。

## 系统展示

![有应登录页，深色主题下的小应与登录表单](docs/login-demo.jpg)

<details>
<summary>查看顾客订单和小应欢迎页</summary>

![顾客在我的订单中查看商品、签收状态和联系店铺客服入口](docs/customer-orders-demo.jpg)

![小应关联当前订单，展示售后排查、物流与签收、商品使用和人工客服入口](docs/xiaoying-welcome-demo.jpg)

</details>

<details>
<summary>查看坐席接待界面</summary>

坐席接手咨询时，可以同时看到顾客消息、订单状态和小应已经完成的核查。

![坐席接待演示，左侧为接待队列，中间为对话，右侧为订单和 AI 交接摘要](docs/staff-demo.jpg)

</details>

<details>
<summary>查看退款审核界面</summary>

坐席对照申请金额、物流凭证和小应的预审建议，决定如何处理申请。

![退款审核演示，展示待领取申请、物流停滞凭证和预审依据](docs/refund-demo.jpg)

</details>

## 本地启动

完整演示使用 Mock 模型，无需 API Key。发布环境基于 Apple Silicon Mac，需 Docker Desktop、JDK 21、uv、Python 3.13.16 和上述前端环境。已有数据库请先看[升级说明](docs/LOCAL_SETUP.md#v22-升级)。

在仓库根目录执行。若已启动快速预览，先按 Ctrl+C 停止，避免占用前端端口。

```bash
uv sync --project agent --frozen
npm --prefix web ci
test -e .env || cp deploy/release.env.example .env
./scripts/release-v1.sh init
docker compose up -d --wait --wait-timeout 120
```

在三个终端中依次启动服务，等上一个就绪后再启动下一个。

```bash
./scripts/release-v1.sh agent
./scripts/release-v1.sh java
./scripts/release-v1.sh web
```

打开 [有应](http://127.0.0.1:5173/)，用 `admin` 登录，初始口令保存在本机 `data/secrets/admin_password`。按[演示流程](docs/LOCAL_SETUP.md#默认账号与演示流程)创建顾客和坐席账号，体验从申请退款到人工审核的全过程。

```mermaid
flowchart LR
    V[Vue 前端] --> J[Java 业务服务] --> A[Python 智能体]
    J -->|MySQL / Redis| D[(数据存储)]
    A -->|Chroma| D
```

## 文档导航

| 我想了解 | 从这里开始 |
| --- | --- |
| 有哪些功能，代码放在哪 | [功能与架构概览](docs/OVERVIEW.md) · [版本历史](docs/OVERVIEW.md#版本历史) |
| 日常开发、手机演示或排查启动问题 | [店铺开发指南](docs/STOREFRONT_DEV_GUIDE.md) · [运行手册](docs/LOCAL_SETUP.md) |
| Vue、Java 和 LangGraph 如何协作 | [系统架构](docs/ARCHITECTURE.md) · [父图与领域子图](docs/DOMAIN_SUBGRAPHS_REPORT.md) |
| 知识检索与退款审核如何实现 | [文档知识库](docs/KNOWLEDGE_RAG_REPORT.md) · [退款审核](docs/STAFF_REFUND_REVIEW_REPORT.md) |
| 如何验证，评测覆盖了什么 | [测试命令](docs/LOCAL_SETUP.md#测试与验证) · [FAQ 评测记录](docs/S6_FORMAL_REPORT.md) |

本仓库未附开源许可证，保留所有权利。参见[第三方组件声明](docs/THIRD_PARTY_NOTICES.md)。
