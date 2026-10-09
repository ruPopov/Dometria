#!/usr/bin/env bash
# Ключовете на Stripe — в .env, без да се показват на екрана.
#
#     ./deploy/stripe-keys.sh
#
# Тестов или истински режим — според ключовете (pk_test_/sk_test_ или pk_live_/sk_live_).
# Публичният и тайният ключ са от Stripe → Developers → API keys; тайната на
# известията — от Stripe → Workbench → Webhooks, за адрес
# https://archistudio.rpcrest.eu/api/billing/webhook и събития
# checkout.session.completed, customer.subscription.updated, customer.subscription.deleted.
set -euo pipefail
cd "$(dirname "$0")/.."
read -rp  "Stripe publishable key (pk_…): " pk
read -rsp "Stripe secret key (не се вижда): " sk; echo
read -rsp "Stripe webhook secret (не се вижда): " wh; echo
[[ $pk == pk_* ]] || { echo "публичният ключ започва с pk_"; exit 1; }
[[ $sk == sk_* || $sk == rk_* ]] || { echo "тайният ключ започва с sk_ (или rk_ за ограничен ключ)"; exit 1; }
[[ $wh == whsec_* ]] || { echo "тайната на известията започва с whsec_"; exit 1; }
touch .env
sed -i "/^STRIPE_PUBLISHABLE_KEY=/d; /^STRIPE_SECRET_KEY=/d; /^STRIPE_WEBHOOK_SECRET=/d" .env
printf "STRIPE_PUBLISHABLE_KEY=%s\nSTRIPE_SECRET_KEY=%s\nSTRIPE_WEBHOOK_SECRET=%s\n" "$pk" "$sk" "$wh" >> .env
./run-server.sh stop >/dev/null 2>&1 || true
sleep 1
./run-server.sh
sleep 5
curl -s http://127.0.0.1:8090/api/billing/status; echo
