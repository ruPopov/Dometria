#!/usr/bin/env bash
# Входът с Discord: Client ID и Client Secret на приложението в .env (тайната не се
# вижда на екрана), после рестарт на сайта и проверка.
#
#     ./deploy/discord-login-keys.sh
#
# Пуска се в истински терминал (ssh -t …), за да може да пита.
# И двете са от discord.com/developers/applications → приложението на бота → OAuth2
# (Client Secret → Reset Secret; токенът на бота не се сменя от това). Там, в Redirects,
# се добавя адресът, който скриптът показва накрая.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -t 0 ]] || { echo "Пуснете го в терминал: ssh -t rumen@192.168.100.74 'cd ~/archistudio && ./deploy/discord-login-keys.sh'"; exit 1; }
read -rp  "Discord Client ID (числото): " id
read -rsp "Discord Client Secret (не се вижда): " secret; echo
[[ $id =~ ^[0-9]{15,22}$ ]] || { echo "Client ID е число от 15–22 цифри"; exit 1; }
[[ -n $secret ]] || { echo "празен Client Secret"; exit 1; }
touch .env
chmod 600 .env
sed -i "/^DISCORD_CLIENT_ID=/d; /^DISCORD_CLIENT_SECRET=/d" .env
printf "DISCORD_CLIENT_ID=%s\nDISCORD_CLIENT_SECRET=%s\n" "$id" "$secret" >> .env
echo "Записано в .env."
./run-server.sh stop >/dev/null 2>&1 || true
sleep 1
./run-server.sh
sleep 5
echo -n "Входовете: "; curl -s http://127.0.0.1:8090/api/auth/providers; echo
адрес=$(grep -E "^ARCHISTUDIO_APP_URL=" .env | tail -1 | cut -d= -f2- || true)
[[ -n $адрес ]] || адрес=$(grep -E "^ARCHISTUDIO_PUBLIC_URL=" .env | tail -1 | cut -d= -f2- || true)
echo "В Discord → OAuth2 → Redirects трябва да има точно: ${адрес%/}/auth/discord/callback"
