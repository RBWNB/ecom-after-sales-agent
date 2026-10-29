#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${MYSQL_ENV_FILE:-$ROOT_DIR/.env.mysql}"
if [[ ! -f "$ENV_FILE" ]]; then
  echo "Missing $ENV_FILE. Copy .env.mysql.example to a separate test config and select it with MYSQL_ENV_FILE." >&2
  exit 2
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker CLI is required to start the MySQL 8.4.13 test database." >&2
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

mkdir -p "$ROOT_DIR/work/tmp"
export TMPDIR="$ROOT_DIR/work/tmp"
export JAVA_TOOL_OPTIONS="${JAVA_TOOL_OPTIONS:+$JAVA_TOOL_OPTIONS }-Djava.io.tmpdir=$TMPDIR"
export RUN_MYSQL_BUSINESS=true
export MYSQL_JDBC_URL="${MYSQL_JDBC_URL:-jdbc:mysql://127.0.0.1:${MYSQL_HOST_PORT:-3307}/${MYSQL_DATABASE:-after_sales_demo}?useUnicode=true&characterEncoding=utf8&serverTimezone=UTC}"

MAVEN_USER_HOME="$ROOT_DIR/work/cache/maven-home" \
  "$ROOT_DIR/java-business-api/mvnw" \
  -f "$ROOT_DIR/java-business-api/pom.xml" \
  -Dmaven.repo.local="$ROOT_DIR/work/cache/m2" \
  -Dtest=MysqlBusinessIntegrationTest test
