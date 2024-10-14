#!/usr/bin/env bash
set -euo pipefail

DOCPULSE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DOCPULSE_ROOT"
DOCPULSE_PYTHON="$(command -v python3.13 || command -v python3.12 || command -v python3)"
"$DOCPULSE_PYTHON" -c 'import sys; assert sys.version_info >= (3, 12), "Python 3.12+ is required"'

if ! command -v pdftoppm >/dev/null 2>&1; then
  echo "Poppler is required: brew install poppler (macOS) or apt-get install poppler-utils (Debian/Ubuntu)." >&2
  exit 1
fi

if [[ ! -f .env ]]; then
  "$DOCPULSE_PYTHON" - <<'PY'
from pathlib import Path
from secrets import token_urlsafe

source = Path('.env.example').read_text()
Path('.env').write_text(source.replace('change-me-to-a-long-random-string', token_urlsafe(48)))
PY
fi

docker compose -f infrastructure/docker-compose.yml up -d postgres redis minio --wait

if [[ ! -x apps/api/.venv/bin/python ]]; then
  "$DOCPULSE_PYTHON" -m venv apps/api/.venv
fi
apps/api/.venv/bin/pip install -r apps/api/requirements-dev.txt
(cd apps/api && .venv/bin/alembic upgrade head && .venv/bin/python ../../scripts/seed.py)
(cd apps/web && npm ci)

echo "DocPulse is ready. Run ./start.sh, then open http://localhost:3009."
