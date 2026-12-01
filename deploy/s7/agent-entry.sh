#!/bin/sh
set -eu
umask 077

if [ "${AFTER_SALES_AUTH_MODE:-}" != sa-token ] ||
   [ "${AGENT_MODEL_PROVIDER:-}" != mock ] ||
   [ "${FAQ_INDEX_SYNC_ENABLED:-}" != false ]; then
    echo 'S7 requires the isolated Mock login configuration.' >&2
    exit 1
fi
unset DASHSCOPE_API_KEY
AFTER_SALES_INTERNAL_TOKEN=$(cat /run/secrets/internal_token)
export AFTER_SALES_INTERNAL_TOKEN
exec setpriv --reuid=10001 --regid=10001 --clear-groups "$@"
