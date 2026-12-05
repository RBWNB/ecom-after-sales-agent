# C99/C100 文档知识库实施记录

日期：2026-12-05。本轮交付 **K1 文档导入与解析确认**，停在切片边界。**K2–K5 尚未实施，不能宣称已支持文档 RAG 或多跳问答。** 授权继续有效，后续从 K2 接续，不需重申无付费实施授权；真实模型验证仍另批。

需求以 [KNOWLEDGE_RAG_PROPOSAL](KNOWLEDGE_RAG_PROPOSAL.md) 为准；工程契约见 [实施计划](KNOWLEDGE_RAG_PLAN.md)。C99 批准四格式、单店、明确证据关系、无付费实施。实际发现 macOS 在沙箱内外均拒绝进程地址空间硬限后，C100 确认改用本地 Linux 解析容器。没有擅自放宽为采样内存监测。

## 1. 实现与当前边界

| 切片 | 当前结果 |
|---|---|
| K1 | 管理员上传、解析预览、已保存元数据/版本识别、明确确认、状态、失败重试、新版本上传和逻辑删除；Java 权威快照与原件摘要；Linux 禁网受限解析。相关离线和浏览器验证见下文 |
| K2 | 未开始。V12 预留 chunk 和 INDEX/DELETE 任务结构；目前确认只产生 INDEX_PENDING，**没有索引执行器，没有发布指针切换** |
| K3 | 未开始。旧 FAQ 检索不变，文档尚不进入检索；无 BM25、统一候选或父段展开 |
| K4 | 未开始。未改聊天路由/提示词/退款/工单/HITL，没有知识多跳子图或逐结论语义核验 |
| K5 | 完整矩阵未执行。本轮只完成 K1 浏览器导入/确认/重启/删除/刷新；没有问答、索引恢复及跨文档证据链验收 |

Java 新增导入内容校验、私有文件存储、短事务、持久解析任务、工作线程和管理员/内部接口。`knowledge.enabled=false` 默认关闭，启用要求登录模式和 business-mysql。演示入口与 FAQ 表/API 保留；管理员登录页原“FAQ 维护”导航扩为“知识库”，其中保留 FAQ 子入口。已有浏览器回归脚本的入口标签同步更新，但本轮未运行该旧脚本的完整退款主线。

原件以随机 UUID 键保存至受配置的数据目录，目录/文件权限为 0700/0600；不以用户文件名寻址。multipart 在解码阶段限制单部分落盘体积及部分数，FilePart 再做有界接收和空文件拒绝。读取原件重新核对 SHA256；公开详情不返回文件键或租约。

Java 保存规范化解析快照并计算权威 hash；确认绑定该 hash，确认与 INDEX 任务创建及成功审计同事务。删除提交墓碑、清空发布指针、退役全部版本并阻止旧解析回执。超时/丢回执保留 PARSE_CONFIRMATION_PENDING，有限派发三次；手动重试恢复原版本任务。失败审计独立且不替换原异常。

解析任务通过认证 HTTP 回取原件；Python 不写 MySQL。每次执行独立 Linux 容器：`--network=none --read-only --cap-drop=ALL --security-opt=no-new-privileges --user=65534:65534 --pids-limit=32 --cpus=1`，内存及内存+交换合计上限均为 512 MiB；无宿主目录、凭据或 Docker socket 挂载。原件经 stdin，JSON 经 stdout；取消/超时清理服务生成 UUID 名称的本次容器。

TXT/MD 严格 UTF-8，DOCX 用标准库解析段落/标题/简单表格并重复表头，PDF 用锁定 `pypdf==6.4.2` 提取文字和页/段定位。拒绝空文本 PDF、加密文件、无效结构、宏/二进制嵌入、DTD/实体、ZIP 膨胀及超限。复杂合并 DOCX 表格拒绝；PDF 阅读顺序和表格仍需管理员预览核对，不能把提取成功当作排版语义完全正确。没有 OCR。

唯一新增 Python 依赖为 pypdf，pyproject、uv.lock、requirements.lock 及解析镜像带哈希 requirements 对齐；已有依赖未升级。Python 基础镜像沿用 S7 已锁定的 3.13.16 镜像摘要。镜像须显式构建，解析时 `--pull=never`，不会临时联网拉取。

## 2. 实际验证

独立环境为新 Compose 项目 `after-sales-knowledge-c99`、MySQL `after_sales_knowledge_c99`、回环端口 3339，使用全新数据卷和本轮 `.env.mysql.knowledge`。未读取原演示/封存库配置，未操作这些库或旧 checkpoint。配置、原件、SQLite、构建及证据均保留在忽略路径，不提交。

| 检查 | 最终结果 | 证据及口径 |
|---|---|---|
| 完整 Python 离线回归 | **457 通过，0 失败，0 跳过** | `work/knowledge/k1-python-tests.log`；其中新增 8 项解析/隔离/配置用例。真实本地解析，Mock/Fake 流程，不是模型语义验证 |
| K1 Java 与相关契约 | **14 通过，0 失败，0 跳过** | `work/knowledge/k1-java-tests.log` 及 surefire XML：独立 MySQL 6、内容/文件 3、迁移 1、角色边界 4 |
| Java 打包 | **通过** | 使用 mvnw 和原 Maven 缓存；该次 `-DskipTests package` 不计测试通过项 |
| Node 前端回归 | **41 通过，0 失败，0 跳过** | `work/knowledge/k1-web-tests.log`，含新增 4 项元数据白名单、文件限制、multipart/确认 hash、错误脱敏 |
| Vue 生产构建 | **通过** | `work/knowledge/k1-web-build.log`，最终 UI 修正后执行 |
| 历史迁移 | **V1–V11 正文逐字节不变，追加 V12** | `work/knowledge/migration-audit.json`；独立库 Flyway 实际校验/应用 12 段，未迁移原库 |
| Chrome 导入主线 | **通过** | `k1-browser-import.json`：真实管理员登录、上传、解析预览、确认后 INDEX_PENDING 且不可回答 |
| 同状态服务重启与删除 | **通过** | `k1-browser-restore.json`：实际停止/重启 Java 与 Agent，保留同 MySQL/SQLite/原件；重新登录可读原版本/确认状态，删除后刷新仍失效 |
| 慢详情切换和分页 | **通过** | `k1-switch-audit.json`：A 勾选后切换 B，拦截 B 响应期间无确认操作，B 到达未继承勾选；显示 B 元数据；28 行展开列表刷新后仍保留 |
| 窄屏 | **390×844 已检查，无横向溢出** | `k1-layout-audit.json`：单页首/单表单、复选框 18×18；原始截图见 `k1-mobile*.png`、`k1-desktop.png` |
| 模型/业务写入只读核对 | **模型调用日志 0、退款申请 0、工单 0、已发布知识文档 0** | `k1-database-audit.json`；K1 仅产生知识/登录/操作审计。零日志与代码/隔离配置共同说明本轮范围，不将 Fake 计为真实日志 |

全部验证没有读取/加载供应商 API Key，没有调用 Qwen 或 Embedding，没有运行真实索引重建。构建时的公开依赖下载不属于模型调用。浏览器请求也仅访问本轮回环入口。没有复用任何旧预算、解除 halt 或改写 S6 结果。

## 3. 实际发现与修正

1. 初始原生 macOS 解析子进程设置 RLIMIT_AS 被拒绝，四格式子进程测试失败；纯解析函数正常。沙箱外最小复现仍失败后请求架构选择，按 C100 使用 Linux 容器，保留内存硬限。
2. 首次沙箱内 MySQL 测试无法建立连接，没有把失败算通过；外部连接独立 3339 后完成迁移和测试。
3. JDBC 租约时间实际为 LocalDateTime，原 Timestamp 强转导致过期租约测试失败；按驱动实测类型修正，复验通过。
4. 新 multipart 测试最初假设登录返回 200，实际旧接口为 204；仅修正测试预期，未改变登录行为。空 FilePart 另加失败关闭并通过 HTTP 用例。
5. 第一次浏览器脚本无法按 region 定位预览，补齐实际可访问区域角色后主线通过。一次长截图产生重复瓦片，独立复核要求重取证；全新手机上下文关闭 GPU 后重拍，DOM 确认单页首/单表单，没有将损坏截图当成通过。
6. 独立界面复核发现版本切换可继承旧勾选的风险、详情缺元数据、同名版本难辨、列表压低详情及刷新丢分页。已增加加载冻结/意图清除、已保存元数据与版本 ID、限高列表/窄屏焦点、当前范围分页刷新，并由真实 Chrome 慢响应及分页用例复验。辅助字号回归另恢复到项目 12px token。独立复核最终 disposition=ship，仅覆盖已评分的这些修正，不代表全部状态/浏览器均已独立验收。
7. 切换回归脚本曾在清理合成资料时因相对 URL 失败；业务断言已执行但该轮不记最终通过，修正绝对回环 URL 后整段通过。首次遗留的合成资料保留在独立验证库，没有借此清理其他数据。

## 4. 运行和接续

- `./scripts/build-knowledge-parser.sh` 显式构建本地解析镜像；Docker 服务须可访问。Agent 仅在文档解析时创建短时容器，不额外启动常驻解析服务。
- 登录版 Java 配置 `knowledge.enabled=true`、`knowledge.storage-path` 及 `knowledge.scope-id`；Agent 配置 `KNOWLEDGE_ENABLED=true`，双方按已有方式配置内部认证。本轮测试入口显式使用 Mock 且禁止 dotenv，生产启动不能照抄测试管理员口令。
- 本机独立库 K1 可用 `python3 scripts/verify-knowledge-k1.py` 复验；该入口只接受专门的 `.env.mysql.knowledge` 和受控库名前缀，不加载任意 .env。
- `scripts/knowledge-k1-server.py`、`verify_knowledge_k1_browser.cjs`、`verify_knowledge_k1_switch.cjs`、`capture_knowledge_k1.cjs` 是本轮本机验收工具。Chrome/Playwright 路径属于现有本机工具边界，不宣称已提供跨机器自动安装。手动 Ctrl-C 停止该启动器管理的应用进程，保留验证数据。
- K2 从已确认的 INDEX_PENDING 开始：实现结构化块、向量/词法双清单、幂等任务恢复、原子发布与清理；必须先通过 K2 矩阵才进入 K3。当前没有任何接口能把文档手动改成 READY 来绕过它。

尚未覆盖复杂 PDF 的阅读顺序泛化、全部 DOCX 表格变体、解析器漏洞安全证明、多实例、全部浏览器/读屏组合或大型资源压测。默认限额仅有边界用例，不是容量承诺。K2–K5 的索引、检索、问答、语义核验和完整故障矩阵全部保留待实施，真实效果另行授权。没有改变 C97 及此前正式指标和停止记录。

收尾：本轮 Java/Agent/Vite 及独立 MySQL 已停止，解析短时容器无残留；独立数据卷、原件、配置和本地证据保留。未推送远端。类头、日期、Python职责说明、迁移原文及敏感路径检查通过。

## 5. K2 接续准备（2026-12-05，未完成）

用户要求先推送 K1 d4d0fc7，已推送至 origin/main；本节新增准备工作不推送。沿用 C99/C100，不重做 K1、不进入 K3。

已实现未接线的 `knowledge_lexical.py` 与 `knowledge_encoding.py`：本地 BM25 派生统计及稳定来源清单，和仅允许指定本地、固定哈希词表的 cl100k_base 加载器。词法4项、编码缺失/错误/符号链接拒绝2项，合计 **6项针对性测试通过**。测试未下载词表，未调用模型/Embedding，没有伪造模型日志。没有把这6项叠加冒充新的完整Python回归。

本机锁定 tiktoken 包不含词表；项目与默认/配置缓存检查未找到可用资产。已向用户请求来源选择：准备阶段明确下载并校验，或指定本地已有词表。等待回答，不以运行时隐式下载或假token计数继续。缺少资产的正向编码/分块尚未验证。

本轮未启动服务/独立MySQL、未执行数据库迁移或写入、未构建任何向量collection，未运行双清单发布、恢复或浏览器验收；Java、UI和既有FAQ/聊天链路未改。完整K2仍待实现验收，不能宣称分块/整版发布完成。断点及候选资产摘要见计划第7节。
