#!/usr/bin/env bash
# Ключовете на PayPal — в .env, без да се показват на екрана; после плановете в PayPal.
#
#     ./deploy/paypal-keys.sh            пробен режим (sandbox)
#     ./deploy/paypal-keys.sh --live     истински плащания
#
# Client ID и Secret — developer.paypal.com → Apps & Credentials (Sandbox или Live) → приложението.
# Webhook ID — в същото приложение → Webhooks → Add webhook:
#   https://archistudio.rpcrest.eu/api/billing/webhook, събития BILLING.SUBSCRIPTION.* и PAYMENT.SALE.COMPLETED.
set -euo pipefail
cd "$(dirname "$0")/.."
read -rp  "PayPal Client ID: " id
read -rsp "PayPal Secret (не се вижда): " secret; echo
read -rp  "PayPal Webhook ID: " webhook
[[ -n $id && -n $secret && -n $webhook ]] || { echo "трите стойности са задължителни"; exit 1; }
touch .env
sed -i "/^PAYPAL_CLIENT_ID=/d; /^PAYPAL_CLIENT_SECRET=/d; /^PAYPAL_WEBHOOK_ID=/d; /^PAYPAL_MODE=/d" .env
printf "PAYPAL_CLIENT_ID=%s\nPAYPAL_CLIENT_SECRET=%s\nPAYPAL_WEBHOOK_ID=%s\n" "$id" "$secret" "$webhook" >> .env
if [[ ${1:-} == --live ]]; then echo "PAYPAL_MODE=live" >> .env; else echo "PAYPAL_MODE=sandbox" >> .env; fi
# плановете в PayPal по data/pricing.json (наново, щом режимът е сменен)
.venv/bin/python -m tools.paypal_plans ${1:+--force}
./run-server.sh stop >/dev/null 2>&1 || true
sleep 1
./run-server.sh
sleep 5
curl -s http://127.0.0.1:8090/api/billing/status; echo
