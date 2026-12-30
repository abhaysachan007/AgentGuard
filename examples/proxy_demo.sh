#!/usr/bin/env bash
# Proxy mode demo. Requires: python 3.10+, curl.
# Starts the proxy in front of httpbin and shows deduplication.
set -euo pipefail

cd "$(dirname "$0")/.."

echo "Starting AgentGuard proxy on :8787 in front of https://httpbin.org ..."
PYTHONPATH=. python -m agentguard.proxy --target https://httpbin.org --port 8787 --db /tmp/ag-proxy.db &
PROXY_PID=$!
trap "kill $PROXY_PID 2>/dev/null; rm -f /tmp/ag-proxy.db" EXIT
sleep 1

echo
echo "First POST:"
curl -s -X POST http://127.0.0.1:8787/post \
  -H 'Content-Type: application/json' \
  -d '{"action":"charge","amount":10}' | python -c "import sys,json; d=json.loads(sys.stdin.read()); print('  uuid:', d.get('headers',{}).get('X-Amzn-Trace-Id','?')[:40])"

echo "Retry (same body):"
curl -s -X POST http://127.0.0.1:8787/post \
  -H 'Content-Type: application/json' \
  -d '{"action":"charge","amount":10}' | python -c "import sys,json; d=json.loads(sys.stdin.read()); print('  uuid:', d.get('headers',{}).get('X-Amzn-Trace-Id','?')[:40])"

echo
echo "Both should show the SAME trace id — the second was replayed from cache."
