#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Only source code and pinned public dependencies enter the image; no .env or original files.
docker build -f "$ROOT_DIR/deploy/knowledge/parser.Dockerfile" -t after-sales-knowledge-parser:parser-v1 "$ROOT_DIR"
