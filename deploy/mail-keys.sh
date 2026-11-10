#!/usr/bin/env bash
# Паролата на пощенската кутия support@ — в .env, без да се показва на екрана;
# първо проверка, че кутията я приема, после рестарт на сайта.
#
#     ./deploy/mail-keys.sh
#
# Пуска се в истински терминал (ssh -t …), за да може да пита. Паролата е на
# потребителя на кутията в сървъра (dometria) — същата, с която се влиза в
# пощата от телефон. Влизането в https://mail.dometria.app е отделно — с
# профила от админ панела.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -t 0 ]] || { echo "Пуснете го в терминал: ssh -t rumen@192.168.100.74 'cd ~/archistudio && ./deploy/mail-keys.sh'"; exit 1; }
read -rp "Потребител на кутията [dometria]: " user
user=${user:-dometria}
read -rsp "Паролата на кутията (не се вижда): " password; echo
[[ -n $password ]] || { echo "празна парола"; exit 1; }

# по IMAP, преди да се запише — грешна парола не стига до .env
MAIL_USER="$user" MAIL_PASSWORD="$password" .venv/bin/python - <<'PY' || { echo "Кутията не прие паролата — нищо не е записано."; exit 1; }
import imaplib, os, ssl, sys
from core.webmail import _IMAP
_IMAP.tls_name = os.environ.get("MAIL_TLS_NAME", "planty-care.eu")
try:
    imap = _IMAP("127.0.0.1", 993, ssl_context=ssl.create_default_context(), timeout=15)
    imap.login(os.environ["MAIL_USER"], os.environ["MAIL_PASSWORD"])
except imaplib.IMAP4.error:
    sys.exit("Грешна парола за " + os.environ["MAIL_USER"] + " (ако не я помните: sudo passwd " + os.environ["MAIL_USER"] + ").")
except (OSError, ssl.SSLError) as error:
    sys.exit(f"Пощенският сървър не отговаря: {error}")
_, data = imap.status("INBOX", "(MESSAGES UNSEEN)")
print("Кутията отговаря:", data[0].decode())
imap.logout()
PY

touch .env
chmod 600 .env
sed -i "/^MAIL_USER=/d; /^MAIL_PASSWORD=/d" .env
printf "MAIL_USER=%s\nMAIL_PASSWORD=%s\n" "$user" "$password" >> .env
echo "Записано в .env."
./run-server.sh stop >/dev/null 2>&1 || true
sleep 1
./run-server.sh
echo "Готово — https://mail.dometria.app (вход с профила от админ панела)."
