# 有应 · 智能电商售后客服系统

![v1.6.0](https://img.shields.io/badge/release-v1.6.0-blue)
![Java 21](https://img.shields.io/badge/Java-21-orange)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Vue](https://img.shields.io/badge/Vue-3.5-4FC08D?logo=vuedotjs&logoColor=white)

顾客在订单里说「快递没收到，帮我退款并投诉」，AI 客服小应会查询物流、核对退款条件，并把投诉交给坐席跟进。Java 校验订单归属和金额，**顾客确认后才提交退款申请**，由坐席审核。

这是一个毕业设计演示系统，订单、物流和退款均为模拟数据，不接入真实支付或物流服务。

[快速预览](#快速预览) · [系统展示](#系统展示) · [本地启动](#本地启动) · [文档导航](#文档导航)

## 快速预览

只需 Node.js 24.19.0 和 npm。前端使用模拟数据，无需登录、后端或模型密钥。在仓库根目录运行以下命令。

```bash
npm --prefix web ci
npm --prefix web run dev
```

**顾客端**　[小应聊天](http://127.0.0.1:5173/prototype/customer/?xiaoying) · [顾客订单](http://127.0.0.1:5173/prototype/customer/)

**坐席端**　[坐席接待](http://127.0.0.1:5173/prototype/staff/#active) · [退款审核](http://127.0.0.1:5173/prototype/staff/#review)

## 系统展示

![有应登录页，深色主题下的小应与登录表单](docs/login-demo.jpg)

<details>
<summary>顾客端　从订单进入小应对话</summary>

![顾客在我的订单中查看商品、签收状态和联系店铺客服入口](docs/customer-orders-demo.jpg)

![小应关联当前订单，展示售后排查、物流与签收、商品使用和人工客服入口](docs/xiaoying-welcome-demo.jpg)

</details>

<details>
<summary>坐席接待　查看对话、订单和小应的交接摘要</summary>

![坐席接待演示，左侧为接待队列，中间为对话，右侧为订单和 AI 交接摘要](docs/staff-demo.jpg)

</details>

<details>
<summary>退款审核　核对申请金额、物流凭证和预审建议</summary>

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

在三个终端中分别运行以下命令，等上一个服务就绪后再启动下一个。

```bash
./scripts/release-v1.sh agent
```

```bash
./scripts/release-v1.sh java
```

```bash
./scripts/release-v1.sh web
```

打开 [有应](http://127.0.0.1:5173/)，用 `admin` 登录，初始口令保存在本机 `data/secrets/admin_password`。按[演示流程](docs/LOCAL_SETUP.md#默认账号与演示流程)创建顾客和坐席账号，体验从申请退款到人工审核的全过程。

## 文档导航

[全部文档](docs/README.md) · [设计与实验资料](outputs/README.md) · [工作流详解](docs/ARCHITECTURE.md#3-当前-agent-流程及目标差距)

<details>
<summary>小应的 LangGraph 工作流　从理解问题到提交退款申请</summary>

**会话路由**　登录顾客可在新对话中[跟进同一订单](docs/ARCHITECTURE.md#同订单跨会话跟进)。回访只读，历史消息不会授权新的退款或建单。

```mermaid
flowchart TD
    START([用户输入]) --> M[会话记忆] --> FU{明确回访或紧接上轮的选择}
    FU -->|命中只读规则| RO[核对允许范围与本单记录]
    RO --> E
    FU -->|进入规划| I{语义理解与任务编译}
    I -->|语义回访| RO
    I -->|纯闲聊| CHAT[Service Chat 子图]
    CHAT --> CV[校验类别与能力范围] --> CS[选择本地短句] --> CP[发布回复]
    I -->|信息不足| Q[业务澄清] --> WAIT([等待顾客补充])
    I -->|知识咨询| KR{知识路由}
    KR --> FAQ[FAQ 子图] --> EV[检索与证据核验] --> G
    KR --> SHOP[店铺知识子图]
    KR --> DOC[通用文档知识图]
    SHOP -->|混合任务| G
    DOC -->|混合任务| G
    SHOP -->|已完成| E([本轮结束])
    DOC -->|已完成| E
    I -->|业务办理| G[业务守卫与任务调度]
    I -->|直接答复| E
    CP --> E
    style I fill:#dbeafe,stroke:#2563eb,color:#222
    style CHAT fill:#ede9fe,stroke:#7c3aed,color:#222
    style G fill:#fef3c7,stroke:#d97706,color:#222
```

**业务调度**　Java 预检通过后，顾客确认才会提交申请，后续由坐席审核。

```mermaid
flowchart TD
    G{业务守卫与任务调度}
    G <--> O[订单物流子图]
    G <--> T[工单接待子图]
    G <--> A[改址子图]
    G <--> TOOLS[共享工具执行器]
    G --> R[退款子图]
    R -->|查询结果| G
    R -->|预检通过| H{{顾客确认退款草稿}}
    H -->|确认| S[提交模拟退款申请] --> G
    H -->|取消| C[取消预检] --> G
    G -->|业务完成| AG[生成最终答复] --> G
    G -->|核验失败| F[失败处理] --> E([本轮结束])
    G -->|答复完成| E
    style G fill:#fef3c7,stroke:#d97706,color:#222
    style H fill:#fee2e2,stroke:#dc2626,color:#222
    style AG fill:#dcfce7,stroke:#16a34a,color:#222
```

</details>

| 我想了解 | 从这里开始 |
| --- | --- |
| 有哪些功能，代码放在哪 | [功能与架构概览](docs/OVERVIEW.md) · [版本历史](docs/OVERVIEW.md#版本历史) |
| 日常开发、手机演示或排查启动问题 | [店铺开发指南](docs/STOREFRONT_DEV_GUIDE.md) · [运行手册](docs/LOCAL_SETUP.md) |
| Vue、Java 和 LangGraph 如何协作 | [系统架构](docs/ARCHITECTURE.md) · [父图与领域子图](docs/DOMAIN_SUBGRAPHS_REPORT.md) |
| 知识检索与退款审核如何实现 | [文档知识库](docs/KNOWLEDGE_RAG_REPORT.md) · [退款审核](docs/STAFF_REFUND_REVIEW_REPORT.md) |
| 如何验证，评测覆盖了什么 | [测试命令](docs/LOCAL_SETUP.md#测试与验证) · [FAQ 评测记录](docs/S6_FORMAL_REPORT.md) |

本仓库未附开源许可证，保留所有权利。参见[第三方组件声明](docs/THIRD_PARTY_NOTICES.md)。
