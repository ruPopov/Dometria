#!/usr/bin/env bash
# Ключовете на Creem — в .env, без да се показват на екрана.
#
#     ./deploy/creem-keys.sh            тестов режим (Test mode в Creem, ключ creem_test_…)
#     ./deploy/creem-keys.sh --live     истински плащания (ключ creem_…)
#
# Пуска се в истински терминал (ssh -t …), за да може да пита.
# API ключът е от Creem → Settings → Developers → API keys; тайната на
# известията — от Developers → Webhooks (адрес: https://archistudio.rpcrest.eu/api/billing/webhook).
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -t 0 ]] || { echo "Пуснете го в терминал: ssh -t rumen@192.168.100.74 'cd ~/archistudio && ./deploy/creem-keys.sh'"; exit 1; }
read -rsp "Creem API ключ (не се вижда): " key; echo
read -rsp "Creem webhook secret (не се вижда): " secret; echo
[[ $key == creem_* ]] || { echo "API ключът на Creem започва с creem_"; exit 1; }
[[ -n $secret ]] || { echo "празен webhook secret"; exit 1; }
if [[ ${1:-} == --live ]]; then
  [[ $key != creem_test_* ]] || { echo "това е тестов ключ — без --live"; exit 1; }
else
  [[ $key == creem_test_* ]] || { echo "това е истински ключ — пуснете с --live"; exit 1; }
fi
touch .env
chmod 600 .env
sed -i "/^CREEM_API_KEY=/d; /^CREEM_WEBHOOK_SECRET=/d; /^CREEM_TEST_MODE=/d" .env
printf "CREEM_API_KEY=%s\nCREEM_WEBHOOK_SECRET=%s\n" "$key" "$secret" >> .env
[[ ${1:-} == --live ]] || echo "CREEM_TEST_MODE=1" >> .env
echo "Записано в .env ($([[ ${1:-} == --live ]] && echo истински режим || echo тестов режим))."
