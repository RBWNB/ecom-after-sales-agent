#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
mkdir -p "$ROOT_DIR/work"

if [[ -f "$ROOT_DIR/agent/.env" ]]; then
  set -a
  # Local-only configuration; the file is ignored by git.
  source "$ROOT_DIR/agent/.env"
  set +a
fi

export PYTHONPATH="$ROOT_DIR/agent/src"
export JAVA_BUSINESS_API="${JAVA_BUSINESS_API:-http://127.0.0.1:8080}"
export AGENT_CHECKPOINT_DB="${AGENT_CHECKPOINT_DB:-$ROOT_DIR/agent/data/agent-checkpoints.sqlite}"

PYTHON_BIN="$ROOT_DIR/agent/.venv/bin/python"
if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "Missing agent/.venv/bin/python. Run uv sync --frozen in agent/ first." >&2
  exit 2
fi
for dependency in java node npm curl; do
  if ! command -v "$dependency" >/dev/null 2>&1; then
    echo "Missing required command: $dependency" >&2
    exit 2
  fi
done

if ! java_version_output="$(java -version 2>&1)"; then
  echo "Cannot run Java. Activate JDK 21 before starting the demo." >&2
  exit 2
fi
java_version_pattern='version "([0-9]+)([."]|-)'
if [[ ! "$java_version_output" =~ $java_version_pattern ]] || [[ "${BASH_REMATCH[1]:-}" != 21 ]]; then
  echo "JDK 21 is required. Activate JDK 21 with JAVA_HOME/PATH before starting the demo." >&2
  exit 2
fi
node - <<'JS'
const version = process.versions.node;
const match = /^24\.(\d+)\.(\d+)$/.exec(version);
if (!match || Number(match[1]) < 19) {
  console.error(`Node.js >=24.19.0 <25 is required; found ${version}. Activate the runtime in .nvmrc first.`);
  process.exit(2);
}
JS

# Refuse occupied ports before launching anything; Vite must not silently move
# to another port while the browser or proxy keeps talking to an older service.
"$PYTHON_BIN" - <<'PY'
import socket
import sys

if sys.version_info[:3] != (3, 13, 16):
    print(f"Python 3.13.16 is required; found {sys.version.split()[0]}. "
          "Rebuild agent/.venv with the interpreter in .python-version.", file=sys.stderr)
    sys.exit(2)

for name, port in (("Python Agent", 8000), ("Java API", 8080), ("Vue", 5173)):
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind(("127.0.0.1", port))
        except OSError as error:
            print(f"Cannot start {name}: port {port} is unavailable ({error.strerror}). "
                  "Stop the existing service before retrying.", file=sys.stderr)
            sys.exit(2)
PY

STARTUP_TIMEOUT="${DEMO_STARTUP_TIMEOUT_SECONDS:-180}"
if [[ ! "$STARTUP_TIMEOUT" =~ ^[1-9][0-9]*$ ]]; then
  echo "DEMO_STARTUP_TIMEOUT_SECONDS must be a positive integer." >&2
  exit 2
fi

PYTHON_PID=""
JAVA_PID=""
WEB_PID=""
# Each background command gets its own process group, including Maven/npm
# descendants, so Ctrl+C and an early service failure clean up this launch.
set -m
cleanup() {
  trap - EXIT INT TERM
  for service_pid in "$WEB_PID" "$PYTHON_PID" "$JAVA_PID"; do
    if [[ -n "$service_pid" ]]; then
      kill -TERM -- "-$service_pid" 2>/dev/null || true
    fi
  done
  wait 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

(cd "$ROOT_DIR/agent" && exec "$PYTHON_BIN" -m uvicorn after_sales_agent.api:app --host 127.0.0.1 --port 8000) >"$ROOT_DIR/work/agent.log" 2>&1 &
PYTHON_PID=$!
(cd "$ROOT_DIR/java-business-api" && export MAVEN_USER_HOME="$ROOT_DIR/work/cache/maven-home" && exec ./mvnw -Dmaven.repo.local="$ROOT_DIR/work/cache/m2" spring-boot:run) >"$ROOT_DIR/work/java.log" 2>&1 &
JAVA_PID=$!
(cd "$ROOT_DIR/web" && exec npm run dev -- --host 127.0.0.1 --port 5173 --strictPort) >"$ROOT_DIR/work/web.log" 2>&1 &
WEB_PID=$!

check_services() {
  local service_pid service_name service_status
  for service_name in Python Java Web; do
    case "$service_name" in
      Python) service_pid="$PYTHON_PID" ;;
      Java) service_pid="$JAVA_PID" ;;
      Web) service_pid="$WEB_PID" ;;
    esac
    if ! kill -0 "$service_pid" 2>/dev/null; then
      service_status=0
      wait "$service_pid" || service_status=$?
      echo "$service_name exited unexpectedly (status $service_status). See $ROOT_DIR/work/{agent,java,web}.log" >&2
      exit 1
    fi
  done
}

wait_until_ready() {
  local service_name="$1" service_url="$2" deadline=$((SECONDS + STARTUP_TIMEOUT))
  while true; do
    check_services
    if curl --fail --silent --max-time 2 --output /dev/null "$service_url"; then
      check_services
      printf '%s ready.\n' "$service_name"
      return
    fi
    if (( SECONDS >= deadline )); then
      echo "$service_name did not become ready within ${STARTUP_TIMEOUT}s. See $ROOT_DIR/work/{agent,java,web}.log" >&2
      exit 1
    fi
    sleep 1
  done
}

printf 'Demo starting. Logs: %s/work/{agent,java,web}.log\n' "$ROOT_DIR"
wait_until_ready Python http://127.0.0.1:8000/health
wait_until_ready Java http://127.0.0.1:8080/api/tickets
wait_until_ready Web http://127.0.0.1:5173/
printf 'Demo ready. UI: http://127.0.0.1:5173\nPress Ctrl+C to stop this launch.\n'
while true; do
  check_services
  sleep 1
done
