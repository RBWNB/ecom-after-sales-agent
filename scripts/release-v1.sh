#!/bin/sh
# Start one host application using the v1.0 private files and loopback ports.
set -eu
cd "$(dirname "$0")/.."
root=$PWD
if [ -f .env ]; then
    # The release root .env is a local shell-compatible ports file.
    . ./.env
fi
agent_port=${RELEASE_AGENT_PORT:-8000}
java_port=${RELEASE_JAVA_PORT:-8080}
web_port=${RELEASE_WEB_PORT:-5173}
mysql_port=${RELEASE_MYSQL_PORT:-3309}
chroma_port=${RELEASE_CHROMA_PORT:-8001}

case "${1:-}" in
    init)
        umask 077
        mkdir -p data/mysql data/chroma data/agent data/secrets
        for name in mysql_root_password mysql_password internal_token admin_password; do
            if [ ! -s "data/secrets/$name" ]; then
                (set -C; openssl rand -hex 32 > "data/secrets/$name")
            fi
        done
        ;;
    agent)
        exec env -u DASHSCOPE_API_KEY -u OPENAI_API_KEY LANGSMITH_TRACING=false             AFTER_SALES_AUTH_MODE=sa-token AFTER_SALES_INTERNAL_TOKEN="$(cat data/secrets/internal_token)"             AGENT_MODEL_PROVIDER=mock FAQ_INDEX_SYNC_ENABLED=false AI_CALL_LOG_ENABLED=false             ANONYMIZED_TELEMETRY=False PYTHONPATH=agent/src             JAVA_BUSINESS_API="http://127.0.0.1:$java_port"             AGENT_CHECKPOINT_DB="$root/data/agent/checkpoints.sqlite" FAQ_CHROMA_URL="http://127.0.0.1:$chroma_port"             agent/.venv/bin/python -m uvicorn after_sales_agent.api:app --host 127.0.0.1 --port "$agent_port" --workers 1
        ;;
    java)
        export AFTER_SALES_AUTH_MODE=sa-token AFTER_SALES_INTERNAL_TOKEN="$(cat data/secrets/internal_token)"
        export SPRING_PROFILES_ACTIVE=business-mysql MYSQL_USER=release_app MYSQL_PASSWORD="$(cat data/secrets/mysql_password)"
        export MYSQL_JDBC_URL="jdbc:mysql://127.0.0.1:$mysql_port/after_sales_v10?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true"
        export SERVER_ADDRESS=127.0.0.1 SERVER_PORT="$java_port" PYTHON_AGENT_URL="http://127.0.0.1:$agent_port"
        export AFTER_SALES_SECURE_COOKIE=false FAQ_INDEX_SYNC_ENABLED=false
        export AFTER_SALES_ADMIN_USERNAME=admin AFTER_SALES_ADMIN_PASSWORD="$(cat data/secrets/admin_password)"
        cd java-business-api
        exec env -u DASHSCOPE_API_KEY -u OPENAI_API_KEY MAVEN_USER_HOME=../work/cache/maven-home             ./mvnw -Dmaven.repo.local=../work/cache/m2 spring-boot:run
        ;;
    web)
        cd web
        exec env -u DASHSCOPE_API_KEY -u OPENAI_API_KEY S5_VITE_DISABLE_DOTENV=1 VITE_JAVA_PROXY="http://127.0.0.1:$java_port"             npm run dev -- --host 127.0.0.1 --port "$web_port" --strictPort
        ;;
    *)
        printf 'Usage: %s {init|agent|java|web}\n' "$0" >&2
        exit 2
        ;;
esac
