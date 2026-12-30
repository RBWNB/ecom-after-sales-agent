# FAQ 本地 Chroma 并发初始化修复

2026-12-31 · C188 · [问题来源](SHOP_P2_SPEED_REPORT.md) · [修复入口](../agent/src/after_sales_agent/rag/chroma_client.py) · [回归用例](../agent/tests/test_faq_index_sync.py)

## 问题与修复

在基线 `2bde9a8` 单独运行两个 FAQ 并发首次同步，复现 RustBindingsAPI 尚无 bindings 的异常。项目锁定的 ChromaDB 1.5.9 在 SharedSystemClient 初始化时，先按目录登记共享系统，再启动后端。两个线程同时构造 PersistentClient 时，后一个线程可能读到尚未就绪的系统。原同步锁按 FAQ ID 生效，无法协调不同 FAQ 或独立的检索实例。

[公共客户端入口](../agent/src/after_sales_agent/rag/chroma_client.py)将本地路径解析为绝对真实路径，锁和传入 Chroma 的路径使用同一字符串。进程内使用短临界区查找或创建目录锁，锁表只保留弱引用。每个目录锁只包住客户端构造，构造失败向上抛出并释放锁。不同目录可并行构造，不缓存新的客户端。查询、向量计算、写入、Java 权威校验和原有按 FAQ ID 的幂等控制保持原流程。

适用范围为使用该入口的本地嵌入式 FAQ 与店铺文档索引。没有升级依赖，没有变更索引格式及同步默认开关。HTTP 客户端沿用原入口。未验证不同进程同时写同一个目录、进程崩溃恢复或远端 Chroma 服务并发。

## 冷启动验证

以下 120 次分别使用新的 Python 进程和临时目录，使用真实本地 Chroma，FAQ 业务来源和向量由测试替身提供。三组均无失败，未通过重试替换结果。

| 场景 | 次数 | 核验 |
|---|---:|---|
| 原来的两个 FAQ 同步 | 50/50 | 从空目录并发同步两条记录，最终集合记录数为 2 |
| 两个同步实例与检索实例 | 50/50 | 不同路径写法指向同一目录，并发同步 8 条，校验全部 ID。重放 8 条写入并发起 4 次检索，每次得到 3 条有效候选，文档向量调用仍仅 8 次 |
| 16 线程同时首次打开 | 20/20 | 通过屏障同时打开真实路径和符号链接，随后并发取得集合。16 个客户端的集合 ID 相同，全部关闭后重开 ID 一致 |

额外的构造器替身测试核对不同目录可并行、异常后锁可释放、HTTP 路径绕过本地构造。测试未连接真实模型服务。以上结果覆盖本机测试条件，不能保证所有调度下零故障。

### 复现命令

在仓库根目录使用现有虚拟环境。每次 discover 只筛选一项，验收时同时检查输出为 Ran 1 test 和 OK。

```bash
export PYTHONPATH=agent/src AGENT_MODEL_PROVIDER=mock
for pattern in distinct_faqs cold_index_shared simultaneous_first_open
do
  rounds=50
  if [ "$pattern" = simultaneous_first_open ]; then rounds=20; fi
  for ((i=1; i<=rounds; i++))
  do
    agent/.venv/bin/python -m unittest discover -s agent/tests -p test_faq_index_sync.py -k "$pattern" || exit 1
  done
done
```

## 独立库回归

- [FAQ 跨服务验收](../scripts/verify_faq_s3.py)批次 `59b5591b-55de-401b-bc51-16de759171f4` 使用新 MySQL 容器、SQLite 和本地 Chroma，Java 业务服务与 [Fake Agent](../agent/tests/faq_fake_server.py) 通过回环地址通信。7/7 通过，覆盖新增幂等与内容哈希、问答引用、删除即时排除及旧写拒绝、旧会话重问、重复删除收敛、向量失败保护和原版本重试。模拟文档向量调用 5 次，查询向量调用 2 次。
- [店铺回放](SHOP_P2_SPEED_REPORT.md)另建独立库，批次 `71135f81-d453-4d5e-971f-e7dde0def02f`。47/47 通过，必引及引用真实性均 17/17，资料事实支持 46/46，Java 事实 5/5。复用 20 份回答，111 笔模拟调用完成对账，业务计数未变。重新生成评分和报告与运行结果逐字节相同。
- 两个批次已停止本轮服务和容器。结果保留在 experiments/work/s6-eval 对应目录内的 faq-result.json、report.md 和 scores.tsv。实际付费调用 0 次，支出 ¥0。未单独运行 Java、Web 全量测试。
- FAQ 专项 68/68 通过，最终 Agent 全量 867/867 通过，包含新增并发用例。
