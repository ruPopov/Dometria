#!/usr/bin/env bash
# Ключовете на Creem — в .env, без да се показват на екрана.
#
#     ./deploy/creem-keys.sh            тестов режим (test-api.creem.io)
#     ./deploy/creem-keys.sh --live     истински плащания
#
# API ключът е от Creem → Developers → API keys; тайната на известията — от
# Creem → Developers → Webhooks (адрес: https://archistudio.rpcrest.eu/api/billing/webhook).
set -euo pipefail
cd "$(dirname "$0")/.."
read -rsp "Creem API ключ (не се вижда): " key; echo
read -rsp "Creem webhook secret (не се вижда): " secret; echo
[[ $key == creem_* ]] || { echo "API ключът на Creem започва с creem_"; exit 1; }
[[ -n $secret ]] || { echo "празен webhook secret"; exit 1; }
touch .env
sed -i "/^CREEM_API_KEY=/d; /^CREEM_WEBHOOK_SECRET=/d; /^CREEM_TEST_MODE=/d" .env
printf "CREEM_API_KEY=%s\nCREEM_WEBHOOK_SECRET=%s\n" "$key" "$secret" >> .env
[[ ${1:-} == --live ]] || echo "CREEM_TEST_MODE=1" >> .env
./run-server.sh stop >/dev/null 2>&1 || true
sleep 1
./run-server.sh
sleep 5
curl -s http://127.0.0.1:8090/api/billing/status; echo
