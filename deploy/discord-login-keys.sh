#!/usr/bin/env bash
# Входът с Discord: Client Secret на приложението на бота в .env (не се вижда на
# екрана), после рестарт на сайта и проверка. Client ID не се пита — сайтът го
# взима от токена на бота в ~/dometria-bot/config.json.
#
#     ./deploy/discord-login-keys.sh
#
# Пуска се в истински терминал (ssh -t …), за да може да пита.
# Client Secret е от discord.com/developers/applications → приложението на бота →
# OAuth2 → Client Secret (Reset Secret, ако не е записан). Той е отделен от токена на
# бота: смяната му не спира бота и не разваля свързването на профилите (то е с
# linkSecret). Там, в Redirects, се добавя адресът, който скриптът показва накрая.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -t 0 ]] || { echo "Пуснете го в терминал: ssh -t rumen@192.168.100.74 'cd ~/archistudio && ./deploy/discord-login-keys.sh'"; exit 1; }
id=$(.venv/bin/python -c "from core import auth; print(auth.discord_client_id())")
[[ -n $id ]] || { echo "Не намирам Client ID — няма ли токен в ~/dometria-bot/config.json?"; exit 1; }
echo "Приложението (Client ID от токена на бота): $id"
read -rsp "Discord Client Secret (не се вижда): " secret; echo
[[ -n $secret ]] || { echo "празен Client Secret"; exit 1; }
touch .env
chmod 600 .env
sed -i "/^DISCORD_CLIENT_SECRET=/d" .env
printf "DISCORD_CLIENT_SECRET=%s\n" "$secret" >> .env
echo "Записано в .env."
./run-server.sh stop >/dev/null 2>&1 || true
sleep 1
./run-server.sh
sleep 5
echo -n "Входовете: "; curl -s http://127.0.0.1:8090/api/auth/providers; echo
адрес=$(grep -E "^ARCHISTUDIO_APP_URL=" .env | tail -1 | cut -d= -f2- || true)
[[ -n $адрес ]] || адрес=$(grep -E "^ARCHISTUDIO_PUBLIC_URL=" .env | tail -1 | cut -d= -f2- || true)
echo "В Discord → OAuth2 → Redirects трябва да има точно: ${адрес%/}/auth/discord/callback"
