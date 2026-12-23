#!/usr/bin/env sh
set -eu
BASE_URL="${BASE_URL:-http://127.0.0.1:8765}"
subscription_id="$(curl -fsS -X POST "$BASE_URL/api/v1/phase7/subscriptions" -H 'Content-Type: application/json' -d '{"url":"https://example.com/check-feed","check_interval":3600}' | sed -n 's/.*"id":"\([^"]*\)".*/\1/p')"
curl -fsS -X POST "$BASE_URL/api/v1/phase7/subscriptions/$subscription_id/pause" >/dev/null
curl -fsS -w '\nHTTP %{http_code}\n' -X POST "$BASE_URL/api/v1/phase7/subscriptions/$subscription_id/check"