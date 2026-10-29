#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${MYSQL_ENV_FILE:-$ROOT_DIR/.env.mysql}"
if [[ ! -f "$ENV_FILE" ]]; then
  echo "Missing $ENV_FILE. Copy .env.mysql.example to a local config and select it with MYSQL_ENV_FILE." >&2
  exit 2
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker CLI is required to start the MySQL 8.4.13 demo database." >&2
  exit 2
fi

while IFS= read -r entry || [[ -n "$entry" ]]; do
  entry="${entry%$'\r'}"
  case "$entry" in
    ""|\#*) continue ;;
    *=*) ;;
    *) echo "Invalid dotenv line in $ENV_FILE" >&2; exit 2 ;;
  esac
  key="${entry%%=*}"
  value="${entry#*=}"
  if [[ ! "$key" =~ ^[A-Z][A-Z0-9_]*$ ]]; then
    echo "Invalid dotenv key in $ENV_FILE" >&2
    exit 2
  fi
  export "$key=$value"
done < "$ENV_FILE"

docker compose --env-file "$ENV_FILE" -f "$ROOT_DIR/compose.mysql.yml" up -d --wait mysql

export MYSQL_JDBC_URL="${MYSQL_JDBC_URL:-jdbc:mysql://127.0.0.1:${MYSQL_HOST_PORT:-3307}/${MYSQL_DATABASE:-after_sales_demo}?useUnicode=true&characterEncoding=utf8&serverTimezone=UTC}"
export SPRING_PROFILES_ACTIVE=business-mysql
export AI_CALL_LOG_ENABLED="${AI_CALL_LOG_ENABLED:-true}"
exec "$ROOT_DIR/scripts/run-demo.sh"
