"""Configure the loopback storefront IDE environment backed by the S7 infrastructure."""

import argparse
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
JAVA = ROOT / "java-business-api/runtime/dev"
CONFIG = JAVA / "config"
STORAGE = JAVA / "storage"
AGENT = ROOT / "agent/runtime/dev"
SHARED = ROOT / "infra/local"
INFRA = ROOT / "infra/dev/demo"
DB = "after_sales_storefront_dev"
API = "http://127.0.0.1:8080"
ACCOUNTS = (
    ("buyer-lin", "小林", "CUSTOMER", {"customer_id": "store-customer-a"}),
    ("buyer-zhou", "小周", "CUSTOMER", {"customer_id": "store-customer-b"}),
    ("qinghe-one", "青禾坐席一", "AGENT", {"shop_id": "qinghe"}),
    ("qinghe-two", "青禾坐席二", "AGENT", {"shop_id": "qinghe"}),
    ("muchuan-one", "木川坐席", "AGENT", {"shop_id": "muchuan"}),
)


def private_write(path, value):
    with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as temporary:
        temporary.write(value)
    Path(temporary.name).replace(path)


def mysql(statement, database=None):
    command = [
        "docker", "exec", "-i", "after-sales-s7-demo-mysql-1", "sh", "-c",
        'MYSQL_PWD="$(cat /run/secrets/mysql_root_password)" exec mysql -uroot '
        '--default-character-set=utf8mb4 --batch --raw --skip-column-names "$@"',
        "mysql",
    ]
    if database:
        command.append(database)
    result = subprocess.run(command, input=statement, text=True, stdout=subprocess.PIPE, check=True)
    return result.stdout.strip()


def settings():
    return json.loads((SHARED / "credentials.json").read_text(encoding="utf-8"))


def prepare():
    if (ROOT / "work/storefront-dev/credentials.json").exists() and not (SHARED / "credentials.json").exists():
        raise SystemExit("Migrate the existing storefront credentials and checkpoints before preparing.")
    mysql_password = (INFRA / "secrets/mysql_password").read_text(encoding="utf-8").strip()
    mysql(f"CREATE DATABASE IF NOT EXISTS {DB} CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;\n"
          f"GRANT ALL PRIVILEGES ON `{DB}`.* TO 's7_app'@'%';")
    for directory in (CONFIG, STORAGE, AGENT, SHARED):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not (SHARED / "credentials.json").exists():
        values = {
            "internal_token": secrets.token_hex(32),
            "passwords": {name: secrets.token_urlsafe(24) for name in ("admin", *(row[0] for row in ACCOUNTS))},
        }
        private_write(SHARED / "credentials.json", json.dumps(values, indent=2) + "\n")
    values = settings()
    properties = {
        "spring.config.import": f"optional:file:{CONFIG / 'media.properties'}",
        "knowledge.storage-path": str(STORAGE / "knowledge"),
        "spring.datasource.url": f"jdbc:mysql://127.0.0.1:3309/{DB}?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true",
        "spring.datasource.username": "s7_app",
        "spring.datasource.password": mysql_password,
        "server.address": "127.0.0.1",
        "server.port": "8080",
        "agent.base-url": "http://127.0.0.1:8000",
        "after-sales.auth.mode": "sa-token",
        "after-sales.auth.internal-token": values["internal_token"],
        "after-sales.auth.admin-username": "admin",
        "after-sales.auth.admin-password": values["passwords"]["admin"],
        "after-sales.auth.captcha.enabled": "true",
        "after-sales.auth.captcha.store": "redis",
        "after-sales.auth.captcha.redis.key-prefix": "storefront-dev:captcha",
        "after-sales.customer-orders.enabled": "true",
        "after-sales.chat-attachments.enabled": "true",
        "after-sales.chat-attachments.storage": "local",
        "after-sales.chat-attachments.local-root": str(STORAGE / "chat-photos"),
        "after-sales.portal-media.enabled": "true",
        "after-sales.portal-media.storage": "local",
        "after-sales.portal-media.local-root": str(STORAGE / "media"),
    }
    private_write(CONFIG / "java.properties", "".join(f"{key}={value}\n" for key, value in properties.items()))
    private_write(SHARED / "login.txt", "".join(f"{name}\t{password}\n" for name, password in values["passwords"].items()))
    print(f"Java: {CONFIG.relative_to(ROOT)}; Agent: {AGENT.relative_to(ROOT)}; accounts: {SHARED.relative_to(ROOT)}")


LIVE_PROPERTIES = """knowledge.index.mode=store-live
knowledge.index.collection=shop_rag_live_v1
knowledge.answer.enabled=true
"""


def live_settings():
    """Only pass the storefront provider settings to the child process."""
    from dotenv import dotenv_values
    values = dotenv_values(ROOT / "agent/.env", interpolate=False)
    provider = values.get("AGENT_MODEL_PROVIDER")
    if provider not in ("qwen", "failover"):
        raise SystemExit("真实文档问答需在 agent/.env 配置 qwen 或 failover")
    required = ["DASHSCOPE_API_KEY", "QWEN_MODEL", "DASHSCOPE_BASE_URL", "DASHSCOPE_EMBEDDING_URL",
                "FAQ_EMBEDDING_MODEL", "FAQ_EMBEDDING_DIMENSION"]
    if provider == "failover":
        required.extend(["DEEPSEEK_API_KEY", "DEEPSEEK_MODEL"])
    for key in required:
        if not values.get(key):
            raise SystemExit(f"agent/.env 未配置 {key}")
    if (values["FAQ_EMBEDDING_MODEL"], values["FAQ_EMBEDDING_DIMENSION"]) != ("text-embedding-v4", "1024"):
        raise SystemExit("店铺真实文档索引要求 text-embedding-v4 / 1024")
    if values["DASHSCOPE_EMBEDDING_URL"].rstrip("/") != "https://dashscope.aliyuncs.com/api/v1/services/embeddings/text-embedding/text-embedding":
        raise SystemExit("店铺文档索引需要 DashScope 北京区 Embedding 地址")
    env = {key: values[key] for key in ["AGENT_MODEL_PROVIDER", *required]}
    # 真实文档模式不隐式开启付费预审，仅转发本机明确启用的开关。
    env["REVIEW_ASSIST_ALLOW_REAL"] = "true" if values.get("REVIEW_ASSIST_ALLOW_REAL") == "true" else "false"
    if values.get("MINERU_TOKEN"):
        env["MINERU_TOKEN"] = values["MINERU_TOKEN"]
    return env


def configure_knowledge(live):
    """Switch the local Java and Agent index together without modifying documents."""
    path = CONFIG / "knowledge.properties"
    if path.exists() and path.read_text() not in ("", LIVE_PROPERTIES):
        raise SystemExit("knowledge.properties 含自定义配置，请先核对")
    if live:
        live_settings()
    private_write(path, LIVE_PROPERTIES if live else "")
    print("已选择" + ("真实文档问答（可能计费）" if live else "离线文档检索") + "，请重启 Java 与 Agent")


def run_agent():
    # Keep the default Mock startup isolated from cloud credentials.
    path = CONFIG / "knowledge.properties"
    mode = path.read_text() if path.exists() else ""
    if mode not in ("", LIVE_PROPERTIES):
        raise SystemExit("请核对 knowledge.properties 与店铺启动器配置")
    live = live_settings() if mode else {}
    model_provider = live.get("AGENT_MODEL_PROVIDER", os.getenv("AGENT_MODEL_PROVIDER", "mock")).strip().lower()
    env = {key: os.environ[key] for key in ("HOME", "PATH", "TMPDIR", "LANG") if key in os.environ}
    env.update(
        PYTHONPATH=str(ROOT / "agent/src"),
        JAVA_BUSINESS_API=API,
        AFTER_SALES_AUTH_MODE="sa-token",
        AFTER_SALES_INTERNAL_TOKEN=settings()["internal_token"],
        AGENT_MODEL_PROVIDER=model_provider,
        DOMAIN_SUBGRAPHS_ENABLED=os.getenv("DOMAIN_SUBGRAPHS_ENABLED", "true"),
        RECEPTION_INTENT_ENABLED=os.getenv("RECEPTION_INTENT_ENABLED", "true"),
        SERVICE_CHAT_ENABLED=os.getenv("SERVICE_CHAT_ENABLED", "true"),
        ACTION_INTENT_ENABLED=os.getenv("ACTION_INTENT_ENABLED", "false"),
        SEMANTIC_AUTHORIZATION_ENABLED=os.getenv("SEMANTIC_AUTHORIZATION_ENABLED", "false"),
        UNIFIED_INTENT_ENABLED=os.getenv("UNIFIED_INTENT_ENABLED", "true"),
        STOREFRONT_CHAT_MODE="true",
        AGENT_CHECKPOINT_DB=str(AGENT / "checkpoints.sqlite"),
        FAQ_CHROMA_PATH=str(AGENT / "chroma"),
        FAQ_INDEX_SYNC_ENABLED="false",
        AFTER_SALES_CUSTOMER_ORDERS_ENABLED="true",
        KNOWLEDGE_ENABLED="true",
        KNOWLEDGE_SEARCH_ENABLED="true",
        KNOWLEDGE_QUERY_MODE="fake",
        KNOWLEDGE_INDEX_MODE="fake",
        KNOWLEDGE_INDEX_COLLECTION="knowledge_k2_verify_storefront_dev",
        KNOWLEDGE_INDEX_PATH=str(AGENT / "knowledge-index"),
        KNOWLEDGE_TOKENIZER_PATH=str(AGENT / "tokenizers/cl100k_base.tiktoken"),
        FAQ_COLLECTION_NAME="knowledge_k3_verify_faq_storefront_dev",
        FAQ_EMBEDDING_MODEL="fake-knowledge-v1",
        ANONYMIZED_TELEMETRY="False",
    )
    if model_provider in ("qwen", "failover"):
        # 店铺开发独立控制投递，避免继承其他演示环境的全局关闭开关。
        logging_enabled = os.getenv("STOREFRONT_AI_CALL_LOG_ENABLED", "true").strip().lower()
        if logging_enabled not in ("true", "false"):
            raise SystemExit("STOREFRONT_AI_CALL_LOG_ENABLED must be true or false")
        env.update(
            AI_CALL_LOG_ENABLED=logging_enabled,
            QWEN_MODEL=os.getenv("QWEN_MODEL", "qwen-plus"),
            DASHSCOPE_API_KEY=os.getenv("DASHSCOPE_API_KEY", ""),
        )
    if model_provider == "failover":
        env.update(
            DEEPSEEK_MODEL=os.getenv("DEEPSEEK_MODEL", "deepseek-flash"),
            DEEPSEEK_API_KEY=os.getenv("DEEPSEEK_API_KEY", ""),
        )
    if live:
        env.update(live)
        env.update(KNOWLEDGE_INDEX_MODE="store-live", KNOWLEDGE_QUERY_MODE="store-live",
                   KNOWLEDGE_INDEX_COLLECTION="shop_rag_live_v1", KNOWLEDGE_INDEX_PATH=str(AGENT / "knowledge-live"),
                   STOREFRONT_DOCUMENT_RAG="true", FAQ_COLLECTION_NAME="storefront_dev_faq",
                   AI_CALL_LOG_ENABLED="true")
    print(f"Storefront documents: {env['KNOWLEDGE_QUERY_MODE']}", flush=True)
    print(f"Storefront Agent: provider={model_provider} AI_CALL_LOG_ENABLED={env.get('AI_CALL_LOG_ENABLED', 'false')}",
          flush=True)
    os.chdir(AGENT)
    os.execve(sys.executable, [sys.executable, "-m", "uvicorn", "after_sales_agent.api:app",
                              "--host", "127.0.0.1", "--port", "8000", "--workers", "1"], env)


def seed():
    """Load sample orders and create demo accounts through the Java admin API."""
    passwords = settings()["passwords"]
    migration = mysql("SELECT COUNT(*) FROM flyway_schema_history WHERE version='23' AND success;", DB)
    if migration != "1":
        raise SystemExit("Start storefront Java and let Flyway finish before seeding.")
    client = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def request(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json", "X-After-Sales-Request": "1"}
        try:
            with client.open(Request(API + path, data=data, headers=headers), timeout=10) as response:
                content = response.read()
                return json.loads(content) if content else None
        except HTTPError as error:
            raise SystemExit(f"{path} returned HTTP {error.code}") from None

    if request("/api/auth/mode") != {"mode": "sa-token", "captcha_enabled": False}:
        raise SystemExit("For first-time seeding only, start Java with --after-sales.auth.captcha.enabled=false.")
    request("/api/auth/login", {"username": "admin", "password": passwords["admin"]})
    ids = "'QH12050318','QH12020826','MC12010462','MC12010999'"
    count = mysql(f"SELECT COUNT(*) FROM order_main WHERE shop_id IS NOT NULL AND order_id IN ({ids});", DB)
    if count == "0":
        mysql((ROOT / "scripts/fixtures/customer-orders/orders.sql").read_text(encoding="utf-8"), DB)
    elif count != "4":
        raise SystemExit("Some sample orders are already present. Inspect the development database before seeding.")

    existing = set(mysql("SELECT username FROM user_account;", DB).splitlines())
    for name, label, role, assignment in ACCOUNTS:
        if name not in existing:
            request("/api/admin/accounts", {
                "username": name, "display_name": label, "role": role,
                "password": passwords[name], **assignment,
            })
    print(f"Demo orders and accounts ready. Login file: {(SHARED / 'login.txt').relative_to(ROOT)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "agent", "seed", "welcome", "knowledge-live", "knowledge-offline"))
    parser.add_argument("--shop", help="已授权预生成导览的单个店铺编号")
    args = parser.parse_args()
    action = args.action
    if action in ("knowledge-live", "knowledge-offline"):
        return configure_knowledge(action == "knowledge-live")
    if action == "welcome":
        if not args.shop:
            parser.error("welcome requires --shop")
        import asyncio
        sys.path.insert(0, str(ROOT / "agent/src"))
        from after_sales_agent.services.storefront_welcome import run_once
        os.environ.update(AFTER_SALES_AUTH_MODE="sa-token", AFTER_SALES_INTERNAL_TOKEN=settings()["internal_token"],
                          JAVA_BUSINESS_API=API, AI_CALL_LOG_ENABLED="true")
        prepared = asyncio.run(run_once(args.shop, API))
        print("Welcome prepared" if prepared else "No published sources")
        return
    {"prepare": prepare, "agent": run_agent, "seed": seed}[action]()


if __name__ == "__main__":
    main()
