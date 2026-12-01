#!/bin/sh
set -eu
printf 'X-After-Sales-Internal: %s\n' "$(cat /run/secrets/internal_token)" |
    curl -fsS --max-time 3 -H @- http://127.0.0.1:8080/internal/deployment/ready >/dev/null
