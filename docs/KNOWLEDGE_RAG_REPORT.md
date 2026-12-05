# C99/C100 文档知识库实施记录

日期：2026-12-05。当前已交付 **K1导入与C104 K2分块/整版发布**，完成K2即停，**K3–K5未开始，文档问答与多跳尚未接入**。最新实现、实际验证及边界见第7节；第1–6节保留K1和准备阶段历史事实。真实模型验证仍另批。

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

## 6. C101 后分块基础验证（K2 仍未完成）

用户随后允许准备阶段明确下载并校验词表，登记 C101；第5节的来源等待已解除。实际获取固定cl100k_base，1681126字节，SHA256 `223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7`。资产仅保存在忽略目录，运行时不下载，不读Key、不调用模型。

新增结构化分块与清单基础函数，未接线到业务任务。使用真实本地tiktoken编码执行4项分块用例通过：Unicode连续span/token上限/重叠、表头单位定位、父块及版本隔离、超限拒绝。结合前次6项，共10项针对性测试通过；不将它们称为完整回归或双索引发布验收。

本轮未完成K2：没有Java INDEX/DELETE执行器、双清单原子发布、chunk表写入或UI索引状态接线；未启动独立MySQL/服务，未跑浏览器和双服务重启故障矩阵，未写向量collection。后续必须完成这些内容才可交付K2。新增准备提交仅本地保存，未推送；只推送了用户指定的K1 d4d0fc7。K3未开始，历史指标及旧库/账本不变。

## 7. C104 K2 完成交付（2026-12-05）

本节是当前实现与验收结果。第1–6节保留K1及分块准备时的历史性质。用户本轮要求按计划第9节改造并完成K2，完成即停；**本轮已完成K2，不进入K3，文档仍未接入客服检索或问答。** C99/C104的无付费授权沿用，没有读取/加载供应商Key，没有Qwen或真实Embedding调用，不继承旧账本。

### 7.1 实现内容与发布边界

父块严格绑定已确认解析快照中的原始段落；段内子块优先3句，4句为2+2、5句为3+2、7句为3+2+2，单句父段允许单句子块。列表按条目保存，表格保留结构、表头与单位；不跨父段/商品凑句。保留标点、空白、Unicode代码点span和原定位，超600本地token或父子合计1000块失败关闭。cl100k_base只作本地保护，不是千问分词或计费依据。

Java校验并保存不可变父/子块，适用商品/材料沿版本外键继承。全源摘要覆盖父子关系、顺序、hash及定位；Fake Chroma和本地BM25只含同一组子块，父块不重复向量化。指纹使用`split-c104-v1`和`fake-knowledge-v1`，与旧FAQ及未来真实向量隔离。整个迁移入口文件未改，仍使用K1已迁移的V12四表；无V13、无依赖升级。

Java执行“短事务领取→Agent PREPARE→短事务暂存→事务外BUILD→短事务双清单对账及原子切换”。Agent只经认证HTTP取Java快照和块，不直接写业务MySQL；本地Chroma、BM25是派生索引。每次写入前后核验当前租约/目标/状态，后台线程最多2个，同版本串行且取消不提前释放锁。自动重试最多3次；失败保留安全码与暂存块，原任务可重试。较旧版本迟到不能替换较新发布版；旧发布版在新版失败时保留，新版发布后旧版退役并清理。

删除提交先撤销发布指针、退役全部版本，旧INDEX回执无效；双索引后台清理及重试不会复活来源。锁后使用当前读防止重复读旧快照覆盖删除。公开接口没有手动设置READY的入口。详情增加`index_published/effective/test_only/cleanup_state`，本片`effective=false`且`test_only=true`；页面明确“索引已发布（问答尚未接入）”，展示失败/清理状态和对应重试。

`knowledge.enabled`、`knowledge.index.enabled`默认关闭；K2索引模式仅显式Fake及`knowledge_k2_verify_`独立collection。没有接线FAQ检索、聊天路由、退款、工单或HITL。Redis父正文缓存仍是计划第9.4节建议；K2没有父段检索/展开读路径，本片不新增Redis运行组件或把缓存作为发布许可。

### 7.2 实际测试与证据

以下均为本轮真实运行结果；Fake只证明流程、幂等和门禁，不证明真实向量召回、中文语义或多跳效果。证据保存在本机忽略目录`work/knowledge/`，不把原件、运行凭据或数据库提交Git。

| 验证 | 最终结果 | 证据/范围 |
|---|---|---|
| Python全量unittest | **477通过，0失败，0跳过** | `k2-python-tests.log`；含C104分句5项、词表/词法已有用例、真实本地Chroma派生写入故障7项及索引服务认证2项，原业务回归同跑 |
| Java针对性测试 | **23通过，0失败，0跳过** | `k2-java-tests.log`、`k2-java-summary.json`和surefire XML：独立MySQL K1 6、K2 9、内容/存储3、迁移1、权限4。不是全部历史MySQL库的回归 |
| Node全部现有测试 | **42通过，0失败，0跳过** | `k2-node-tests.log`；包含READY明确不代表文档问答接入 |
| Web构建、Java打包 | **通过** | `k2-web-build.log`、`k2-java-build.log`；打包使用`-DskipTests`，不计为额外测试通过 |
| 解析镜像 | **显式构建通过** | 锁定镜像与依赖缓存构建；实际解析仍`--pull=never`、禁网及资源限制，不在请求时下载 |
| 独立库迁移/校验 | **通过** | Java实际校验V1–V12；`k2-db-evidence.json`记录12项success及checksum，V12为`-1115550784`。`k2-migration-bytes.json`证明入口全文与`eb7c01e`逐字节一致 |
| Chrome上传→确认→待索引 | **通过** | `k2-browser-prepare.json`及`k2-pending.png`；实际Java保存原件、Linux解析容器预览、页面显式确认 |
| 过期任务及首轮双服务恢复 | **通过** | `k2-recovery-before.json`：应用停止时，仅对本轮版本注入过期RUNNING租约模拟领取后中断；实际重启Java/Agent后领取第2次并发布。`k2-browser-publish.json`记录恢复 |
| 新版失败、重试及整版替换 | **通过** | 同一publish证据：超长句FAILED、不发布，原发布版继续；页面重试原失败版本后仍失败，修正版READY，旧版RETIRED且DELETE READY |
| 两路实际存储对账 | **通过** | `k2-indices-published.json`：版本`09478921-115e-4afc-98f9-ee4db5f9c710`有2父/2子；仅2子向量，Java全源摘要`71af4050f0bf286fa99c38d3995b2586b7e1ac144289786181668fbfb9c911b4`与两路清单匹配，所有向量1024维有限值 |
| 第二次双服务重启与界面 | **通过** | 实际停止/重启同Java/Agent/MySQL数据与K2状态后，`k2-browser-capture.json`和`k2-ready-final.png`仍显示原READY版本；`k2-mobile-final.png`为390px完整详情、无横向溢出 |
| 最终完整Chrome主线 | **通过** | `k2-browser-lifecycle.json`：新合成文档上传→预览→确认→READY→删除→页面重新加载，状态RETIRED、清理READY、index_published=false；`k2-deleted.png`。浏览器pageerror=0、external_requests=0 |
| 最终双索引清空 | **通过** | `k2-indices-deleted.json`：独立collection记录数0、词法JSON文件0；不是仅检查页面状态 |
| 数据库只读对账 | **通过** | 最后一次浏览器复跑后重新核对：`ai_llm_call_log=0`、`refund_application=0`、`service_ticket=0`，本轮浏览器范围两份文档、四个版本均退役且无当前指针，清理完成；不可变快照/块保留为历史 |

故障矩阵按执行层区分：Python实际本地Chroma/BM25测试覆盖向量部分写入后失败、词法写入失败、重建执行器复用已有派生数据、重复BUILD不重算已合格向量、向量元数据损坏修复/目标漂移拒绝、在途删除和取消等待实际线程完成后清理。这里的“重建执行器”是同一测试进程内重新创建builder，不伪称为实际进程崩溃恢复；实际Java/Agent进程停止重启由上表两次主线单独证明。

Java独立MySQL矩阵覆盖跨语言规范清单/Unicode原文位置、不可变块重复暂存与改写拒绝、缺任一路清单/错快照不发布、过期/旧ACK拒绝、新租约复用暂存块、三次自动重试耗尽及手动重试、旧版保留/替换/清理、较旧版本迟到不得倒切、删除后旧回执不得复活、清理重试、指纹变化不自动改目标，以及重复读事务与并发删除交叠。SQL事务测试的索引回执是合成替身，物理索引证据另列，未混算成真实模型能力。

### 7.3 本轮失败与修正记录

1. C104分句初测发现URL查询中的`?`被误判为句末，先复现边界再保护完整URL span，新增用例后通过；后补列表条目/Markdown表格结构用例，不用旧token主切分测试代替C104验收。
2. 浏览器脚本第一次在登录表单尚未出现时判为已有导航，等待知识库按钮超时；后一次刷新遇到短暂登录表单随后切换已登录界面，口令框等待超时。两次均是验收脚本的登录等待竞态，未算通过。最终改为等待`/api/auth/me`结果再操作；新合成文档完整lifecycle复跑通过，原删除与首轮重启证据保留，未复活或复用已删除来源。
3. Java并发回归真实复现：事务先建立重复读视图，再由另一事务删除，旧retry把版本改回INDEX_PENDING（发布指针仍为空且墓碑仍在）。修正为文档锁后当前读；首次复验按旧测试预期未接受合法的状态冲突而报错，随后将预期明确为拒绝当前无须重试的清理任务。最终23项通过。原失败保存`k2-java-retry-race-before.log`，没有把失败那次测试写成通过。
4. macOS Netty原生DNS和Flyway已测试数据库版本范围仍有既有启动提示；本轮未升级依赖。离线本地链路通过不泛化为任意部署或数据库兼容证明。

### 7.4 复跑入口与未覆盖范围

仅使用`.env.mysql.knowledge`的七个白名单字段，限定`after-sales-knowledge-c99`、端口3339及`after_sales_knowledge_c99`，不读其他`.env`。`scripts/verify-knowledge-k2.py`显式启用独立MySQL测试；普通Maven跳过的集成测试不计通过。

复跑依次：显式构建解析镜像并启动该独立MySQL；用mvnw打包；`knowledge-k2-server.py --pause-index`配合浏览器`prepare`；停止应用后`verify-knowledge-k2-evidence.py expire`注入本次夹具；重启正常server后浏览器`publish`及`verify-knowledge-k2-indices.py published`；再次停止/重启后浏览器`capture`、`delete`，并作`verify-knowledge-k2-indices.py deleted`及`verify-knowledge-k2-evidence.py audit`。浏览器命令为`node scripts/verify_knowledge_k2_browser.cjs <phase>`，`lifecycle`可对新合成文档独立复跑完整发布/删除/刷新主线。索引检查脚本用`PYTHONPATH=agent/src agent/.venv/bin/python`，浏览器脚本仅复用本机既有Playwright/Chrome；`work`中的测试运行时不是可移植生产依赖。原件/快照与测试证据留在独立环境，不自动清理历史失败夹具。

本轮没有真实Embedding适配器接入、文档检索/RRF/父段展开、问答、Redis缓存、LangGraph知识子图或多跳语义核验。K3接续点是读取READY/current_version与子块候选，经Java权威复核后融合，再按已核验parent_id有界展开；不可绕过发布和删除门禁。真实百炼效果须使用新的题单、语料、费用限额及单独授权。

本轮还未证明多Agent实例共享嵌入式Chroma、进程在底层文件系统任意指令处被强杀/断电的全部恢复性质、大规模容量、全部文档排版泛化、完整读屏/浏览器组合或真实语义效果；默认限额待实测校准，不承诺时延指标。目标漂移任务不会自动改写指纹，需恢复原配置或新建版本；本片没有整库换目标重建入口。没有改写S6封存材料、旧halt/账本、旧checkpoint或原演示/封存库。

收尾停止本轮Java/Agent/Web及独立MySQL，保留独立数据卷、原件和证据；仅本地Conventional Commit，不推送。类头/日期/职责说明、迁移字节、敏感路径和差异自查完成后提交。
