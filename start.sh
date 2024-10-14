#!/usr/bin/env bash
set -euo pipefail

DOCPULSE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DOCPULSE_ROOT"

if [[ ! -x apps/api/.venv/bin/python || ! -d apps/web/node_modules ]]; then
  echo "Run ./setup.sh first." >&2
  exit 1
fi

docker compose -f infrastructure/docker-compose.yml up -d postgres redis minio --wait

cleanup() {
  kill "$API_PID" "$WORKER_PID" 2>/dev/null || true
  wait "$API_PID" "$WORKER_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

(cd apps/api && .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8009) &
API_PID=$!
(cd apps/api && .venv/bin/python -m celery -A workers.extraction_worker worker --pool=solo --loglevel=info -Q extraction) &
WORKER_PID=$!

echo "DocPulse: http://localhost:3009"
(cd apps/web && npm run dev -- --port 3009)
