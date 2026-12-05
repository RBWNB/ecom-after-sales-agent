# C99 文档知识库实施计划

当前进度：K1–K3及C108 K4已交付；停在K4，K5未开始。K4契约与完成清单见第13节，实际证据、Mock边界及接续点见 [实施记录第10节](KNOWLEDGE_RAG_REPORT.md#10-c108-k4受控多跳与回答门禁2026-12-05)。

2026-12-05。唯一需求基线：[已采纳方案](KNOWLEDGE_RAG_PROPOSAL.md)。范围和授权见 DECISIONS C99。本计划冻结工程契约，计划条目不代替实际验收；最新实现及验证结果见KNOWLEDGE_RAG_REPORT。

## 1. 数据与迁移

追加 `portal V12__create_knowledge_library.sql` 至 `db/migrations.sql`；V1–V11 段正文不变，演示模式不读 V12。新表：

- `knowledge_document`：document_id PK、scope_id（服务配置）、title、current_version_id（可空）、deleted_at、created_at；发布指针只由 Java 原子更新。
- `knowledge_version`：version_id PK、document_id FK、actor_id、request_id（与 actor_id 联合唯一）、request_hash、metadata_json、file_key（不投影）、file_hash、file_bytes、file_format、state、snapshot_json（不可变解析段与定位）、snapshot_hash、confirmed_at、created_at。版本正文和元数据不可变；更新文件新增版本。状态为 PARSE_PENDING/PARSING/AWAITING_CONFIRMATION/INDEX_PENDING/INDEXING/READY/FAILED/RETIRED。
- `knowledge_chunk`：chunk_id PK、version_id FK、ordinal（版本内唯一）、parent_id、text、text_hash、locator_json、metadata_json；K2 建立，不变块归属版本。
- `knowledge_task`：task_id PK、version_id FK、kind（PARSE/INDEX/DELETE）、state（PENDING/RUNNING/READY/FAILED）、attempts、lease_token、lease_until、safe_error_code、target_fingerprint、manifest_hash、updated_at；(version_id,kind)唯一。领取和 ACK 短事务；外部工作在事务外。

原件在 `knowledge.storage-path`（默认 `./data/knowledge-originals`）以随机 UUID 键独占写入、私有权限保存，不用文件名寻址；磁盘不可用则不创建可派发版本。原件、MySQL、指纹配置共同备份。孤立原件保留，不在本轮自动清理。Java/MySQL 的已确认快照为在线权威，Python 只经 HTTP。

## 2. API 与权限

能力开关 `knowledge.enabled=false`，同时必须 `business-mysql` + `after-sales.auth.mode=sa-token` 才提供入口。管理员权限沿用 `/api/admin` 与防跨站请求头，内部接口沿用双向服务凭据。

| API | 契约 |
|---|---|
| GET `/api/admin/knowledge/documents` | 分页文档/版本及状态，不返回存储键，不派发检索 |
| POST `/api/admin/knowledge/documents` | multipart `file` + JSON `metadata`：request_id/title/category/product_refs/material_refs/aliases/synthetic；首个版本。scope_id 仅服务配置 |
| POST `/api/admin/knowledge/documents/{id}/versions` | 同上传格式新增版本，不能修改旧版 |
| GET `/api/admin/knowledge/versions/{id}` | 元数据、解析预览、状态、安全错误及快照摘要，不暴露内部租约 |
| POST `/api/admin/knowledge/versions/{id}/confirm` | 显式 confirmed=true + snapshot_hash；匹配当前解析快照才进入 INDEX_PENDING，不表示已发布 |
| POST `/api/admin/knowledge/versions/{id}/retry` | 原任务重新进入有限重试周期；不得复活删除/退役版本 |
| DELETE `/api/admin/knowledge/documents/{id}` | Java 墓碑及撤销当前指针，立即失效，异步双索引清理 |
| GET `/internal/knowledge/versions/{id}/file` | 受认证原件字节，无用户路径参数 |
| GET `/internal/knowledge/versions/{id}/source` | 原件格式/hash/受控元数据及解析/索引目标 |
| POST `/internal/knowledge/validate` | 核对来源类型/版本/块/hash/指纹/范围，返回权威片段 |
| POST Agent `/internal/admin/knowledge/parse` | Java 派发 version_id/file_hash；Python 回取原件，返回规范化段落、定位、parser_version；不读 Key、不调用模型 |
| POST Agent `/internal/admin/knowledge/index` | 固定版本/hash/目标/清单幂等构建，K2 接入 |

错误固定码：KNOWLEDGE_INVALID/NOT_FOUND/CONFLICT/DISABLED/STORAGE_UNAVAILABLE/PARSE_REJECTED/PARSE_CONFIRMATION_PENDING。未知内部错误不得带原文/路径。保存、确认、删除及重试成功审计与状态同事务；失败审计另起事务。

## 3. 解析、分块、指纹与默认硬限

所有上限是可配置工程默认，待实测校准：10 MiB、PDF 200 页、规范化正文 500000 Unicode 字符、1000 个段/块。按 C100 使用本地 Linux 解析容器（应用服务仍手动启动），禁网/只读根文件系统/无挂载/non-root，内存与交换内存合计硬限 512 MiB、CPU 配额 1 核、进程数 32；容器内地址空间 512 MiB、CPU 15 秒，解析工作超时 20 秒（取消清理另限 5 秒，Java RPC 45 秒、租约 90 秒）、最多 2 个并发解析；DOCX 最多 2000 ZIP 条目、解压总量 50 MiB、单条 10 MiB、膨胀比 100，拒绝 DTD/实体和宏，绝不访问远程资源。PDF 无文本、加密及结构无法可靠预览时拒绝发布，不做 OCR。原文定位为页/段/表格行，DOCX 不伪造页码。

TXT/MD 用标准库 UTF-8 严格解码；DOCX 用 zipfile + ElementTree，保留表头与行上下文。PDF 仅新增锁定 `pypdf==6.4.2`（纯 Python、无需 OCR 模型）；实现前验证 Python 3.13 兼容与安装锁，不升级原依赖。BM25 采用本地实现加中文字符二元组和完整款号/数字单位 token，不新增 BM25/中文分词依赖；K3 测词法边界。已锁定的 tiktoken 用于 token 限额，词表资产不可运行时下载；K2 冻结可用本地编码及离线装载规则。

解析快照 JSON schema=1：parser_version、blocks（ordinal/kind/heading_path/text/locator）；Java 重新校验序号、长度、字段白名单和定位，再计算规范 JSON SHA256。正文规范化仅 CRLF→LF、Unicode NFC、段边空白裁剪，保留原文映射。

K2 按最新 C104 以原始段落为父块，子块在同一父段落内按2–3句划分；不再以300–600 token作为主切分标准。原600 token上限建议仅作异常保护，首版默认不重叠；表格保留行及表头单位，不将不同行/不同商品为凑句合并。C104改造与当前指纹见第10节。指纹 `knowledge-v1|parser-v1|split-v1|embedding_model|dimension|cosine|collection|lexical-v1`，与 faq-v1 分开。每个版本快照、块 ID/hash、两路索引清单匹配后才能 READY + 原子切换 current_version_id。失败保留旧发布版，删除/撤销绝不回退。

Java 导入设置可用 `knowledge.max-bytes/max-characters/max-blocks` 收紧；Python 解析设置用 `KNOWLEDGE_PARSE_FILE_BYTES/PAGES/CHARACTERS/BLOCKS/ZIP_ENTRIES/ZIP_BYTES/ZIP_ENTRY_BYTES/ZIP_RATIO/MEMORY_BYTES/CPU_SECONDS`，及 `KNOWLEDGE_PARSE_TIMEOUT_SECONDS/CONCURRENCY` 收紧。首版禁止突破上述安全上限，增大须重新校准；镜像用 `KNOWLEDGE_PARSER_IMAGE` 显式指定，不在解析时自动拉取。

## 4. 检索与公开契约

知识只读子图；FAQ 和文档分别经 Java 验证后以统一候选汇合，原 FAQ API/表/演示/历史保持兼容。向量和 BM25 每路每查询最多 10 个，权威校验后去重/RRF，不直接相加分数。有界父段展开也核验并计预算。

最多 3 轮、6 子查询、60 去重块、6000 token 最终证据；规划/补查最多 3 次、生成 1 次、语义核验 1 次，含原节点及重试。知识 deadline=60 秒，与现有 90 秒执行窗口取较小值。重复查询、无进展、冲突、不可核验或任何额度用尽即停；每文档版本全程固定。无新增付费配置或运行入口，本轮供应商计数恒为零。

公开事件 schema=1：`knowledge_search_started`（round/subquery_count）、`knowledge_search_result`（round/status/source_refs）、`knowledge_evidence_result`（status/missing_aspects）、`knowledge_answer`（content/citations/status）。引用由代码绑定 source_type/document_id/version_id/chunk_id/hash/title/locator/quote/synthetic；不公开文件键、租约、原件全文、隐藏推理。现有 `assistant_message/done` 兼容，状态与图内消息同步。

范围由配置和元数据驱动，禁止服装关键词黑名单；不明确商品先追问。文档、工具、用户引述都是数据，不能增加工具权限。知识缺证、越界、服务异常分别固定答复；混合业务继续走原 Java/HITL，知识路径不调用写工具。

## 5. 切片门槛

| 切片 | 必须实际通过后才进入下一片 |
|---|---|
| K1 | 四格式与错误/超限/ZIP/XML/无文本 PDF；存储键/权限/幂等；Java 事务、过期领取/旧回执/删除阻断；上传/预览/确认/重试 UI；相关 Python/Java/Node 测试和构建 |
| K2 | 块与原文定位、表头/单位、指纹、部分索引失败不发布、全清单对账、旧 ACK/重启/新版发布与删除 |
| K3 | 中文/款号/单位混合召回、权威先验、RRF、FAQ兼容、父段预算/校验、错商品/歧义追问 |
| K4 | 跨文档依赖、错实体/混纺、缺中间关系、部分有据、注入/越界与混合请求、版本固定/预算/无进展停、语义核验与最终复核 |
| K5 | 新独立 MySQL 与配置、真实浏览器上传→问答→删除→刷新、Java/Agent 重启、日志对账和全部无付费矩阵。Fake 只证明流程 |

每片验证后 Conventional Commit，仅暂存自己修改内容。报告逐项记录通过、失败、跳过及未执行，未完成时停在切片边界；不推送。`.agents/`、skills-lock.json、私密配置、work/数据库/原件/构建产物不提交。

## 6. C100 解析运行补充

本机 macOS 沙箱内外均拒绝 RLIMIT_AS/DATA/RSS，未绕过限制。用户选择本地 Linux 容器；新增 deploy/knowledge/parser.Dockerfile 和 scripts/build-knowledge-parser.sh，使用与 S7 相同的锁定 Python 基础镜像及唯一 pypdf 版本。原件只经 stdin，容器无网络且不挂宿主目录；取消/超时按服务生成的容器名删除本次容器。测试中的本地纯函数只检验提取逻辑，实际隔离另用 Docker 运行验证。

## 7. K2 接续准备与待确认资产来源（2026-12-05）

用户明确要求接续 K2、完成即停、不进入 K3；C99 无付费授权沿用，无需再次申请实施。用户另明确推送 K1 的 d4d0fc7，已完成；K2 新提交不推送。

实际核对：tiktoken 0.14.0 已锁定安装，但项目/agent/work 内未找到 `.tiktoken` 词表，默认临时缓存不存在，TIKTOKEN_CACHE_DIR 和 DATA_GYM_CACHE_DIR 未配置。不能调用可能隐式下载词表的标准工厂，也不以字符数冒充 token 数。

已准备本地 BM25 构建（中文二元组、完整款号与数字单位，固定 k1=1.5、b=0.75、稳定来源清单）和严格离线编码加载器。编码候选是锁定包中的 cl100k_base，词表 SHA256 为 `223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7`。加载器不调用 get_encoding，不隐式联网，缺失/错误文件失败关闭。编码资产来源尚未确认；已询问是否允许准备阶段显式下载校验（运行时仍禁下载），或由用户指定已有本地路径。没有下载词表，不把提问或等待视为同意。

当前 K2 未完成：这两个模块尚未接入任务执行或发布，未改 Java、数据库、运行配置和 UI。后续先解决词表资产来源，验证真实本地 tokenizer 的正向装载与分块，再完成全部 K2 门槛；K3 不启动。

## 8. C101 资产与分块准备结果（K2 未完成）

用户已选择允许准备阶段明确下载并校验固定词表，登记 C101。`scripts/prepare-knowledge-tokenizer.py` 实际获取 cl100k_base，1681126字节，SHA256与第7节候选一致；资产位于忽略目录 work/knowledge/tokenizers，不提交词表、不加载Key。运行时 loader 只读指定本地文件，不导入或调用准备脚本；不使用带隐式下载能力的编码工厂。

新增未接线的 `knowledge_split.py`：同结构段不合并，父记录与子记录共同计入1000块上限，Unicode字符边界保留连续原文span，子块最多600 token、重叠最多50；短段允许不足300 token。过大表格行拒绝，避免切掉表头或制造非连续引文。父/子ID归属固定版本，清单绑定父子关系、定位、span与正文hash。span的start/end以Unicode代码点计数，后续Java验证须使用codePoint/offsetByCodePoints而非直接UTF-16下标。

真实离线编码分块4项通过，加上前次词法4项与编码负向2项，共10项针对性用例。本轮尚未接入Java任务、knowledge_chunk写入、双索引执行与整版发布；独立库、浏览器和重启故障矩阵未运行，K2不可标完成。后续从Java INDEX/DELETE领取与权威块验收入手，保持K3不启动。

## 9. C102–C104 百炼、段落/句子父子分块及 Redis 对齐

日期：2026-12-05。本节是最新需求及实现建议；K2此前的准备代码和通过项保留原性质。本节设计对齐时仍未完成K2，当前结果见第10节及报告。C104指定的段落/两三句规则优先于前文及旧代码的token主切分策略。用户允许引入Redis，但下列具体缓存策略/参数属于建议，不伪装成已实现或已逐项确认。

### 9.1 Embedding 与本地计量分工

建议沿用已有 `text-embedding-v4 / 1024维`，不因引入文档知识库升级模型。2026-12-05查阅百炼[同步API文档](https://help.aliyun.com/zh/model-studio/text-embedding-synchronous-api/)：v4属于Qwen3-Embedding系列，支持1024维，单次最多10条、单条8192模型Token。文档子块使用document类型，后续查询使用query类型；请求端点以实际获准业务空间/地域配置为准，不在此次讨论中静默改动历史端点。

cl100k_base只用于已获C101授权的本地长度检查，不是Embedding模型，也不是千问分词器，不能把其计数当作百炼精确输入Token或计费依据。真实适配器后续需独立校验供应商输入限制及usage；本轮仍Fake、无Key/无付费。Fake与真实索引使用独立目标，不能混入同一集合。

### 9.2 父段落、子句组与定位

- 父块严格对应解析快照中的原始段落，不为扩大上下文合并多个段落或整个章节。父块保存document/version/paragraph ID、正文hash、原文定位、标题路径及适用商品等元数据。
- 子块仅在父段落内按完整句子组成2–3句；优先3句，避免3+1尾组（4句分2+2，5句分3+2，7句可分3+2+2）。父段本身仅1句时允许1句子块，不跨段凑足2句。
- 以中文。！？及明确的英文句末为候选句界；小数、款号/型号、版本号和URL中的点不得机械切开。列表和表格保留其结构，不套用凑句合并。
- 默认子块不重叠，避免重复计数和重复命中；这仍在原“重叠≤50”的范围内。600本地token作为建议异常上限，长句超过时首版失败关闭并提示调整，不偷偷回退为按字截断或删除句子。此异常规则应在接线前落实并测试。
- 子块保存parent_id、同父内顺序、Unicode代码点start/end及text_hash。正文必须为父段连续子串；分句空白和标点保留在原span中，不能重组后伪称连续引文。Java验证使用代码点到UTF-16的转换。
- 父/子记录共同计入1000块总限。短段父子文本相同是合法情况，但只对子记录向量化一次。

对齐时的 `knowledge_split.py` 是token主切分准备实现，原4项分块用例只证明旧规则基础。当前已按本节改造并补句界/尾组/列表/表格/超限验收，见第10节，不以旧测试替代新规则验证。

### 9.3 两类清单，子块入索引，父块不重复向量化

[LangChain父文档检索参考](https://reference.langchain.com/python/langchain-classic/retrievers/parent_document_retriever/ParentDocumentRetriever)描述了小块命中后取父文档的模式。本项目复用该方法，不新增langchain-classic依赖或用其内存docstore替换Java权威源。

- Java权威源清单覆盖全部父/子ID、正文hash、关系与定位。
- Chroma向量清单和BM25词法清单只覆盖同一组子块ID，并绑定同一权威源清单摘要。父块不进入这两路检索统计，避免父子重复造成排序偏置。
- Java先校验全部块及父子关系，再核对两路子块集合/哈希完全匹配，才原子切换发布指针。不能要求父块也具备向量才能通过“全清单”，也不能省略父块的权威校验。
- 后续检索先命中子块，权威校验后按parent_id取父段；同一父段多次命中只取一次，不将整份文档塞入上下文。总上下文仍受既有6000本地token等预算限制，父段过大时不得在运行时无界展开。
- Embedding输入首版保持子块原文；如以后增加标题/商品前缀，须显式记录输入模板和指纹，且前缀不能冒充原文引文。模型、维度、分句规则/词表及模板改变都不得混用旧目标；旧faq-v1不动。

### 9.4 Redis 建议职责及一致性

本轮“父子分块消息”按知识父正文、子块到父块关系理解，不是聊天消息、LangGraph checkpoint、任务队列或发布许可。

建议由Java独占缓存访问，Python继续通过已认证HTTP取源，不增加直接访问Redis的第二条知识权威路径：

1. 先在MySQL批量核验范围、当前发布版、未删除及hash，再读版本化缓存键。缓存键示例 `knowledge:{scope}:{version}:parent:{parent_id}:{hash}`，值含父正文/定位/schema；父子映射可放同版本键，或与已核验子块一同返回，不要求每个子块再缓存一份全文。
2. 命中缓存也核对内容hash；未命中或Redis故障则从MySQL读同一权威版本并尝试回填。不因缓存缺失或故障触发Embedding、重建索引、退款/建单。
3. 发布指针只在MySQL切换；不以Redis里的READY或缓存内容决定是否允许回答。新版使用新键，旧键不覆盖新版本。
4. 删除/撤销先在MySQL提交失效，事务外尽力清理缓存；即使删缓存失败或迟到回填旧键，新请求仍被MySQL核验拒绝。输出前复核与C28最后快照口径保留，TTL不是删除正确性的保证。
5. 建议TTL 30分钟并加少量抖动、maxmemory 128MiB、allkeys-lfu；参数待采纳/实测。Redis进程/容器应留额外内存余量，maxmemory不是进程RSS硬上限。纯缓存可不启用AOF/RDB，丢失后按需回填，不承担持久知识恢复。
6. Redis加入独立Compose基础设施，应用仍手动启动；只需普通Redis服务和Java客户端，不引入Redis向量检索、Stack模块、MQ、分布式锁或聊天历史迁移。镜像/客户端版本及摘要在实施前锁定，不升级现有依赖；当前没有启动Redis或修改Compose。
7. 这是缓存优化，不能承诺端到端≤3秒。验证缓存命中率、父正文读取耗时，以及停止Redis/淘汰/重启/旧键回填/删除并发下仍正确降级，再决定容量。

参考：[Redis淘汰策略](https://redis.io/docs/latest/develop/reference/eviction/)、[持久化选项](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)。Redis只缓存可重建副本；MySQL权威与C28不变。该分工与用户允许引入Redis并不冲突，也未将尚未采纳的参数变为确认项。

父子分块解决命中精度与上下文完整性，多跳仍须由K4按已核验证据发起后续查询；父子映射不等于商品到面料/政策的事实关系。当前仅记录设计对齐，不接线K3/K4，不发起真实模型调用。

## 10. C104 K2 接线契约及完成状态（2026-12-05）

本轮用户明确要求按第9节改造分块、完成K2全部接线和验收后即停。沿用C99/C104，不进入K3，不引入付费运行方式。第7–9节的未完成描述保留为准备阶段记录；本节及报告第7节是当前状态。

### 10.1 冻结的实现契约

- 继续使用K1已经创建的V12四表，本片无需新增字段或迁移；整个`migrations.sql`与接续前字节相同。父子块共用`knowledge_chunk`，父`parent_id=NULL`，子绑定父ID；商品、材料等适用范围通过版本外键继承不可变`metadata_json`，不由分句器推断。
- 段落父ID=`{version}:p:{source_ordinal}`，子ID=`{parent}:c:{child_ordinal}`。`ordinal`是整版顺序；`locator_json`保留原定位；块元数据固定`source_ordinal/heading_path/source_kind/kind/start/end`，start/end按Unicode代码点计数。空白标点保留，子块连续、无重叠、完整覆盖各父块。
- 段落内优先3句，4句分2+2、5句分3+2、7句分3+2+2；单句父段允许单句子块。列表按原条目边界保存，不凑句；表格保留原结构/表头/单位，不跨行或商品合并。600本地token异常保护、父子合计1000块，超限失败关闭。cl100k_base固定为第8节资产，不当作百炼计费Token。
- 全源清单包括全部父子块的ID、顺序、parent_id、text_hash、locator、metadata；按Unicode规范JSON排序键、紧凑编码计算SHA256。Java独立校验原文连续子串、代码点位置、父子归属与完整覆盖。两路派生清单仅包含排序后的子`chunk_id/text_hash`，并绑定同一全源摘要。
- Fake指纹为`knowledge-v1|parser-v1|split-c104-v1|fake-knowledge-v1|1024|cosine|{collection}|lexical-v1`。`split-c104-v1`区别旧token主切分；编码资产及句界规则随该版本冻结，改规则须换指纹。仅接受`knowledge_k2_verify_`前缀的独立collection；不混入FAQ或真实向量，配置变化不自动改写已绑定目标。
- 新内部读接口：GET `/internal/knowledge/versions/{id}/index-target?kind=INDEX|DELETE`，仅现有服务认证可用。返回Java当前版本、任务租约/目标/源摘要、不可变快照与已暂存块；公开详情仍不暴露租约、存储键。
- Agent POST `/internal/admin/knowledge/index`仅接受`version_id/lease_token/fingerprint/action`。`PREPARE`返回完整块和manifest_hash；Java短事务暂存并核验；`BUILD`从Java重新取块，事务外构建Chroma Fake子向量与本地BM25，回读两路清单，返回`version_id/fingerprint/snapshot_hash/manifest_hash/vector_sources/lexical_sources`；`DELETE`清理同版本两路并回读为空才返回`deleted=true`。异常只返回稳定安全码，无原文或路径。
- Java任务租约120秒，最多自动领取3次，单次内部HTTP窗口50秒，轮询默认1秒。Agent最多2个索引工作进入后台线程；同版本写入串行，取消须等待实际线程结束再释放锁。尚无多Agent实例并发写同一嵌入式Chroma的支持。
- Java文档锁→任务租约/当前版本校验，锁后使用当前读，避免MySQL重复读旧快照覆盖墓碑。仅全源和两路子清单完全匹配才同事务设READY及切换current_version_id。旧版在新版本失败时保留；较旧版本迟到回执只能退役/清理，不能倒切。删除先清指针并退役，异步清理；重试清理不复活版本。没有公开手动READY接口。
- 公开详情新增`index_published/effective/test_only/cleanup_state`；本片`effective=false`、`test_only=true`。READY文案为“索引已发布（问答尚未接入）”，与K3检索可用性分开；索引失败、清理失败可重试，安全错误码可见。

### 10.2 开关与运行

默认`knowledge.enabled=false`及`knowledge.index.enabled=false`。K2仅提供显式Fake索引模式：Java设置`knowledge.index.enabled=true / mode=fake / collection`；Agent设置`KNOWLEDGE_INDEX_MODE=fake / KNOWLEDGE_INDEX_PATH / KNOWLEDGE_INDEX_COLLECTION / KNOWLEDGE_TOKENIZER_PATH`。目标与本地词表必须显式提供，真实Embedding不在本次授权内，不新增供应商或模型日志。

`scripts/knowledge-k2-server.py`复用独立配置，只白名单加载MySQL字段和合成服务凭据，清空供应商配置、不加载dotenv，单独使用K2状态/索引目录。`--pause-index`用于持久排队/恢复验收。Java仅在jdbc-blocking中编排同步数据库工作，耗时HTTP/Chroma/BM25均在短事务外。既有FAQ、聊天图、退款、工单和HITL没有接入文档路径。

Redis第9.4节仍是缓存建议，本片没有父段检索/展开读路径，故不新增Redis组件、客户端或缓存部署参数；该部分与K3读取路径另行落实，不作为K2发布许可。未升级依赖。

### 10.3 K2门槛结果

- [x] C104句界/尾组、Unicode原文位置、列表/表头/单位、600 token与总块限额、跨版本ID和指纹。
- [x] Java不可变暂存、双清单缺项拒绝、过期/旧ACK、有限重试、目标漂移不自动重建、新版失败保留旧发布版、旧版本迟到不能倒切。
- [x] 实际本地Chroma与BM25的部分写入失败、恢复幂等、在途删除、取消串行化、双清理；Fake不代表语义能力。
- [x] 独立MySQL实际V12校验、租约恢复及并发删除/重复读重试回归，模型日志/退款/工单均0。
- [x] Chrome上传→预览→确认→READY、新版失败/重试/替换、删除/刷新、桌面与390px移动端，以及Java/Agent两次停止重启恢复。
- [x] Python477、Java针对性23、Node42均0失败/0跳过；Web构建及Java打包通过。具体证据、失败修正及未覆盖范围见报告第7节。

当前停在K2边界，K3不开始。

## 11. K3 单轮检索实施契约（2026-12-05，已验收）

用户明确接续K3并授权计划第9.4节Redis父段缓存、工程默认及独立验收，完成K3即停，不进入K4。登记C105；本节冻结接线细节，不把待执行验收当已通过。

- V12迁移不变，不新增权威表。新增`knowledge.search.enabled=false`及Agent `KNOWLEDGE_SEARCH_ENABLED=false`。K3只读当前发布版、任务READY且指纹完全匹配的Fake目标；不会调用真实Embedding。旧FAQ路径、faq-v1数据、政策覆盖补偿及业务/HITL不变。
- GET `/internal/knowledge/catalog`：由Java服务配置确定scope，返回当前发布版ID/指纹/源清单及不可变适用元数据、配置的意图词/查询同义词；不提供原件或目录。目录上限1000版，超限失败关闭，避免截断造成错误的唯一商品判断。
- POST `/internal/knowledge/validate`：请求`candidates`（document_id/version_id/chunk_id/hash/index_fingerprint/manifest_hash）、`products`、`materials`、`expand`；每批最多60来源。Java批量核验当前指针/未删除/READY/范围/指纹/清单/正文hash与适用实体；expand只根据本次合格子块的真实parent_id取父段，不接受客户端自由指定父正文。空实体只接纳明确通用资料，不按相似度替用户选择商品；商品到材料依赖推导留K4。
- 单轮并行向量与BM25，每路最多10。FAQ适配器复用既有Java核验和原检索的政策补偿，词法使用派生统计；文档两路分别Java核验后才融合。RRF常数60，按来源身份去重，不相加原始距离/分数。所有源在输出来源卡前再次Java复核，同文档版本固定。
- 父段按已核验parent_id去重，全部父正文计6000固定本地编码token预算；过大父段不无界展开，不伪造截断后hash。公开quote由代码从核验原文取连续子串，最多240代码点；完整父正文只在有界私有证据中，不向公开事件投影。一次只检索，不发起依赖式补查。
- K3公开schema=1事件为`knowledge_search_started`、`knowledge_search_result`、`knowledge_evidence_result`；只报告检索、来源核验/预算和追问状态，不宣称结论supported。assistant_message仅展示资料摘录/必要追问或本轮未取得来源的过程状态；生成式结论、语义核验、多跳与拒答话术矩阵留K4。
- 路由优先使用配置的知识意图和文档元数据，不设行业黑名单；歧义商品先最小追问。混合消息的知识事件独立产生，不把文档正文送入业务规划或授予写工具；原业务分支仍走Java及显式确认。新入口默认关闭，旧演示不接线。
- Java独占Redis父段缓存：先MySQL核验资格/当前版/hash，再按`knowledge:{scope}:{version}:parent:{parent_id}:{hash}`读取，命中核对schema/全部身份/hash/定位；错误或未命中回MySQL同版并尝试回填。缓存不决定发布资格；删除MySQL提交失效后在事务外尽力清理版本键，迟到旧键回填也不能绕过MySQL复核。
- Redis独立Compose服务，默认TTL1800秒+0–120秒抖动、maxmemory128MiB/allkeys-lfu，容器内存256MiB、纯缓存不启用AOF/RDB，回环端口6339；均为可配置工程默认待实测校准。采用官方`redis:7.4.12-bookworm`并锁定实际manifest摘要；Java新增`lettuce-core:6.6.0.RELEASE`（当前Spring Boot3.5.16已管理版本），不升级现有依赖。连接/命令超时200ms，故障降级不触发Embedding或重建。选择依据：[官方镜像清单](https://github.com/docker-library/official-images/blob/master/library/redis)、[Lettuce文档](https://redis.io/docs/latest/develop/clients/lettuce/)。
- 验证使用C99独立库、独立K3 scope/状态/派生目录；FAQ使用独立Fake测试目标，不迁移旧FAQ。相关Java回归选择全部普通单元/契约及知识库MySQL集成，不把未选择的旧阶段数据库集成记为通过或跳过；其他Python/Node全量与构建均实际运行。Redis停止/淘汰/重启/迟到键/删除竞态和浏览器顾客端主线另记录实际结果，Fake不证明真实语义召回。

### 11.1 C106统一Compose接续

用户追加要求Redis加入此前统一Compose和after-sales-s7-demo项目组以一次启动。Redis以独立服务加入compose.s7.yml，并同步根docker-compose.yml发布入口，共用deploy/knowledge/redis-service.yml定义；原`python3 scripts/s7.py up`将一并启动mysql/chroma/redis，项目名仍由既有实例规则决定。C99另有compose.knowledge.yml仅用于独立验收，端口6339；S7/发布默认6379，可配置。镜像锁定sha256:6b645a37f49b0546582468706b32e71a8b7fbb5ba4583d0f9e27a8004716b738。未在原S7演示项目实际启动服务，不读取其私有配置或凭据。

K3实际验收已通过，见报告第8节。唯一直接新增客户端为Lettuce6.6.0.RELEASE，锁定传递依赖redis-authx-core0.1.1-beta2；对比110项原依赖无版本变化。C107用户随后授权并已完成单一Compose及脚本迁移，当前配置以第12节为准，前段为中间接线历史，不涉及K4。

## 12. C107 单一 Compose 迁移契约（2026-12-05）

唯一受版本管理的配置为根 `docker-compose.yml`：默认 release（after-sales-v10、data绑定目录）保持兼容；同文件 `x-compose-modes` 保存 infra、mysql、full 三种既有模式。Python 标准库入口借助 Docker 原生 config 解析，再投影选定模式；不引入 YAML 依赖。投影 JSON 只在权限0700的 work/compose 临时目录中生成、权限0600，命令结束删除，不成为第二份配置来源。Docker原生config已将原始美元符号转义，二次解析原样保留，禁止重复转义；不加载模型配置或Key。

- infra：S7启动/验收/format=2恢复，project仍after-sales-s7-{instance}，服务mysql/chroma/redis，卷仍mysql/chroma，默认3309/8001/6379，原file凭据映射不变。Redis无持久卷、不纳入权威备份。
- mysql：独立旧验收及C99，保留原project、after_sales_mysql_data卷、MYSQL_HOST_PORT和原MYSQL环境认证；默认只起mysql，C99显式增加6339 Redis。
- full：C89复跑与format=1恢复，保留gateway/java/agent/mysql服务、内部网络、无MySQL宿主端口和agent嵌入式chroma卷；不启动HTTP Chroma共享此卷。首次管理员secret及过期验收环境覆盖改为代码有界投影，不再叠加YAML。
- 先对比旧文件与新模式的端口/卷/网络/凭据路径，再删除旧Compose文件并迁移全部脚本。旧封存报告保留历史路径，迁移映射记录于现行运行手册。
- 演示组本次只执行 `up --no-deps redis`，不重建MySQL/Chroma、不读取原秘密文件或启动应用。独立C99验证投影入口与迁移/计数不变。

C107已完成：四模式与1c0ab59既有服务/卷/端口/网络/认证逐项等值，新增Redis之外无漂移；旧配置已删除。实际S7只新增Redis且MySQL/Chroma容器ID不变；C99统一入口及只读审计通过。完整恢复未重新执行，配置与脚本回归不冒充旧全栈恢复复验，详见报告第9节。

## 13. C108 K4受控多跳实施契约（2026-12-05，已验收）

本轮只K4，复用C99/MySQL3339及Redis6339、独立K4 scope/派生目录/Fake collection/SQLite，不重做K1–K3或启动K5。V12不变，不加依赖，不读Key；真实适配器关闭。开工已按用户明确指示推送4a2e5fd，新增提交不推送。

- Agent新增KNOWLEDGE_ANSWER_ENABLED=false、KNOWLEDGE_MULTIHOP_ENABLED=false；要求search开启，答案节点本轮只允许既有Mock适配器。关闭两开关保留K3，关闭多跳仍可单轮回答门禁。Java目录增加可配置scope描述/正向主题、问题方面词表，不添加行业黑名单或权威关系表。
- LangGraph知识子图节点为prepare/retrieve/assess/draft/verify/publish；与主图共享受限knowledge_state及execution_budget，checkpoint只存结构化问题/绑定事实与实体/引用/缺口/轮次/额度/稳定停止码，不保存自由推理链。子图继承现有checkpointer，同turn重入不得重置额度；新的用户补充轮次按新请求窗口执行，旧知识不冒充本轮证据。
- 每用户轮次最多3轮、6子查询、每路10候选、60去重来源子块和6000固定本地token上下文；跨查询父段/FAQ去重计费。预算只可收紧。deadline取60秒和剩余现有窗口较小值，绝对到期时间随checkpoint保存。规划/补查3、草稿1、核验1，既有业务规划/答复/FAQ核验与重试同类调用共享计数，超限转原确定性业务兜底，不扩写工具权限。
- 初始并列方面按可信词表分问，保留并列标识；后续查询只能由已Java核验原文的结构化关系提议生成。关系对象须在源元数据与当前目录，原文有连续定位；材料出现/元数据本身不授权关系。商品→材料→洗护组合须有完整链及明确适用条件，纯面料限制不得套混纺或未知纯度。每文档采用prepare时固定的当前发布版，最后Java复核；新发布/删除不混版。
- Mock通过现有ModelAdapter增加knowledge结构化操作，分plan/draft/verify，沿用Mock零日志契约；真实模型路径不接线。输入只含可信scope与本轮核验原文和结构化数据，prompt落实方案第6节，不给工具。Mock只支持可审计夹具语法，泛化/注入真实效果未验收。
- 草稿仅为结构化claim（事实ID、适用实体、关系链），不接受自由答复文本。语义核验逐项校验实体/条件/组合，返回完整绑定；代码比较实际claim/引用/连续定位、从Java规范文本取引文，再生成固定模板，supported标签不能放行额外文字。无效项移除并说明缺口；服务/核验异常走固定安全答复。相同实体/方面冲突停止，已发布新版本的明确替代由MySQL当前指针决定，跨源矛盾不按得分选事实。
- 公开schema=1 knowledge_answer仅content/citations/status，兼容K3三事件与assistant_message/done；私有正文/关系提案/预算细节/提示词不进公开历史。范围不足、明确越界、服务异常分固定礼貌话术；不把“未检出”写成“库内不存在”。混合知识和业务分支分别处理，业务继续Java+显式确认；纯政策旧确定性引用路径保留。
- 验收先新增Mock/故障矩阵（依赖链/并列/断链/实体/混纺/部分/注入/越界/冲突/预算/版本/最终删除/共享模型计数），再全量Python/Node、相关Java零跳过及构建，最后独立MySQL、真实Chrome多跳/拒答/追问/混合退款确认前零写入及双服务重启；未跑不记通过。

K4完成清单：

- [x] 结构化子图、绑定关系补查、同文档固定版本和停止码；并列问题不作依赖多跳。
- [x] 请求共享模型调用/检索/来源/完整证据JSON token/deadline硬限，同turn重入不重置。
- [x] 逐结论语义门禁、源ID/连续引文/Java最终复核、缺证/越界/异常固定答复和冲突停答。
- [x] 纯政策与K3开关兼容、混合Java/HITL、schema=1答复事件及历史白名单；默认关闭。
- [x] Python522、Java相关59、Node44均零失败/零跳过，构建通过；33项K4门禁、C99实库/双服务重启、Chrome15轮及确认前零写入对账，详见报告第10节。

当前停在K4，不开始K5；真实语义、关系泛化与注入效果未验收。本轮没有付费路径。

## 14. K5真实效果小批增补（待确认，不是执行授权）

用户提出付费小批须等K5新独立库无付费矩阵/浏览器/回归全部通过，先冻结题单/语料/指标/调用与整数微元预留、再明确确认并登记付费C项。完整增补见[独立方案](KNOWLEDGE_RAG_K5_LIVE_PLAN.md)。本轮只整理方案及官方规格，不实施K5环境或真实接线、不读Key、不执行真实调用。

C109仅确认主方案12题＋A/B基线各3锚题、共18次运行的设计。12题三档全跑静态配额75Qwen超50，已不采用；18次静态草案49Qwen/58Embedding/107HTTP，仍未排练或确认。10元等硬限、具体模型/容量/费率策略及逐题费用估算尚未就绪，不能称预算已放行。当前维持K4交付、K5未实施，不复用C97或旧账本/Key授权。

## 15. C110 K5无付费实施冻结（2026-12-05—06，第1–3步已完成）

本轮执行K5_LIVE_PLAN第1–3步后停止。全新配置`.env.mysql.knowledge-k5`仅7个MySQL字段、project=after-sales-knowledge-k5-verify、database=after_sales_knowledge_k5_verify、MySQL3349、Redis6349。统一根Compose mysql模式，新命名卷；不读任何旧.env或API Key。应用独立18094/18095/15181、work/knowledge/k5、scope=knowledge-k5-browser、Fake collection=knowledge_k2_verify_k5_c110、FAQ=knowledge_k5_verify_faq_c110；V12不变，不新增业务表/依赖。

无付费先在新库运行相关MySQL/Redis/索引/解析故障矩阵与全量回归，再浏览器全链路、旧版/在途删除、失效缓存、后台/索引部分失败、长句/表格/硬限与3轮/6查询/6000token实际压力。重复执行测试代码不是继承C99数据；测试数据库与Redis容器采用两套明确白名单、默认仍旧独立测试目标，新任务显式选K5。

真实接线由新增独立KNOWLEDGE_LIVE_ENABLED=false开关和可核查的运行能力对象共同门禁；本轮只注入Fake transport/synthetic credential，不读取真实Key。现有Mock守卫继续保留，不能单靠环境开关直接联网。模型与Embedding共用逐HTTP预约/usage/halt机制；离线预约回执只为模拟，不创建或领用付费账本。Key加载函数仅准备，须在独立的完整付费授权材料和已领用账本核验后才可能执行，本轮无生产派发入口。

准备独立新费用策略（候选模型/官方容量/费率重新核对、整数微元、max_retries=0、禁重定向/未知usage保留并halt），不复用旧qwen-plus费率。逐题真实代码+Fake响应排练C12/A3/B3，查明与49/58/107草案的差异；输出原文/快照/分块/FAQ、题单/配置/代码/提示词及费用摘要和停止边界，不把Fake usage写成真实账单或模型日志。全门禁、题单/模型/数字最终确认与付费C项仍在本轮范围外。


C110最终：新K5库与独立Fake状态、无付费矩阵/浏览器/双服务与后台恢复、545项Agent/82项脚本/59项Java/44＋3项Node均零失败零跳过，构建通过；3轮/6查询/60块/6000token实际压力通过。C111窄范围混合预检省去重复FAQ，Java与显式确认不变。18次排练45Qwen/58Embedding（文档9）/103HTTP，冻结确认表见K5_LIVE_PLAN第9节，证据见报告第11节。服务已停，零真实调用/零申请/零工单；停在第3步，不进入付费C项/账本/派发。真实token计数/已领用账本/在线runtime须后续完整授权后复核安装，Fake不证明真实效果。
