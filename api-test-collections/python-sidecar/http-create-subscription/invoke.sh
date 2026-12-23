#!/usr/bin/env sh
set -eu
BASE_URL="${BASE_URL:-http://127.0.0.1:8765}"
curl -fsS -w '\nHTTP %{http_code}\n' -X POST "$BASE_URL/api/v1/phase7/subscriptions" -H 'Content-Type: application/json' -d '{"url":"https://example.com/feed","check_interval":3600}'