#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
TMP="$(mktemp -d)"
export TWIGGY_DB="$TMP/eval.sqlite"
export PORT="${PORT:-8000}"
export GEMINI_API_KEY=""
uvicorn twiggy.app:app --host 127.0.0.1 --port "$PORT" > "$TMP/server.log" 2>&1 &
PID=$!
trap 'kill "$PID" 2>/dev/null || true; rm -rf "$TMP"' EXIT
for i in {1..40}; do
  if python -c "import httpx; assert httpx.get('http://127.0.0.1:$PORT/health',trust_env=False).status_code==200" >/dev/null 2>&1; then break; fi
  sleep .25
done
export TEST_BASE="http://127.0.0.1:$PORT"
python tests/test_planner.py
python tests/test_security.py
python scripts/evaluate.py --base "$TEST_BASE"
