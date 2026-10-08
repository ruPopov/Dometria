#!/usr/bin/env bash
# Ключовете за „Продължи с Google" — в .env, без да се показват на екрана.
#
#     ./deploy/google-login.sh
#
# Client ID и Client secret са от Google Cloud Console → Google Auth Platform
# → Clients (тип Web application, redirect URI <адресът>/auth/google/callback).
set -euo pipefail
cd "$(dirname "$0")/.."
read -rp "Client ID: " id
read -rsp "Client secret (не се вижда, докато пишете): " secret; echo
[[ $id == *.apps.googleusercontent.com ]] || { echo "Client ID трябва да завършва на .apps.googleusercontent.com"; exit 1; }
[[ -n $secret ]] || { echo "празен Client secret"; exit 1; }
touch .env
sed -i "/^GOOGLE_CLIENT_ID=/d; /^GOOGLE_CLIENT_SECRET=/d" .env
printf "GOOGLE_CLIENT_ID=%s\nGOOGLE_CLIENT_SECRET=%s\n" "$id" "$secret" >> .env
./run-server.sh stop >/dev/null 2>&1 || true
sleep 1
./run-server.sh
sleep 5
curl -s http://127.0.0.1:8090/api/auth/providers; echo
