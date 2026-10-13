#!/usr/bin/env bash
# Писмата от @dometria.app — през Resend (smtp.resend.com), не направо от сървъра.
# Останалите домейни на сървъра (planty-care.eu…) не се пипат: Resend приема
# само потвърдени домейни, а те не са.
#
#     sudo bash deploy/mail-relay.sh           пита API ключа на Resend и пренастройва Postfix
#     sudo bash deploy/mail-relay.sh --undo    връща настройките отпреди скрипта
#
# Защо: адресът на сървъра (37.63.122.228, домашна оптика на A1) е в черните
# списъци на Spamhaus — PBL (адреси, от които не се праща поща направо) и CSS.
# abv.bg, Gmail, Outlook отказват писмата („blocked using zen…“). През Resend
# писмата излизат от техните сървъри, подписани с DKIM за dometria.app.
#
# Преди това — в resend.com: Domains → Add Domain → dometria.app; записите,
# които показва, — в Cloudflare (DNS only) → Verify. Ключът — API Keys →
# Create API key (Sending access). Пуска се в терминал (ssh -t …), за да пита.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Пусни го със sudo: sudo bash $0"; exit 1; }
BACKUP=/root/mail-relay-backup
FILES=(/etc/postfix/main.cf /etc/postfix/sasl_passwd /etc/postfix/sender_relay /etc/postfix/tls_policy)

if [ "${1:-}" = "--undo" ]; then
  [ -d "$BACKUP" ] || { echo "Няма резервно копие в $BACKUP"; exit 1; }
  for f in "${FILES[@]}"; do [ -e "$BACKUP/$(basename "$f")" ] && cp -a "$BACKUP/$(basename "$f")" "$f"; done
  for f in sasl_passwd sender_relay tls_policy; do [ -e /etc/postfix/$f ] && postmap /etc/postfix/$f; done
  postfix check && systemctl reload postfix
  echo "Настройките са върнати отпреди скрипта."
  exit 0
fi

[ -t 0 ] || { echo "Пусни го в терминал: ssh -t rumen@192.168.100.74 'cd ~/archistudio && sudo bash deploy/mail-relay.sh'"; exit 1; }
read -rsp "API ключът от Resend (re_…, не се вижда): " key; echo
[[ $key == re_* ]] || { echo "Ключът на Resend започва с re_ — нищо не е променено."; exit 1; }

# проверка, преди да се пипа нещо: Resend приема ли ключа по SMTP
RESEND_KEY="$key" python3 - <<'PY' || { echo "Resend не прие ключа — нищо не е променено."; exit 1; }
import os, smtplib, ssl
with smtplib.SMTP("smtp.resend.com", 587, timeout=20) as s:     # ключът — от средата, не от командния ред
    s.starttls(context=ssl.create_default_context())
    s.login("resend", os.environ["RESEND_KEY"])
print("Resend прие ключа.")
PY

if [ ! -d "$BACKUP" ]; then
  mkdir -p "$BACKUP"
  for f in "${FILES[@]}"; do [ -e "$f" ] && cp -a "$f" "$BACKUP/"; done
  echo "Резервно копие: $BACKUP"
fi
rollback(){
  echo "Нещо не е наред — връщам настройките."
  for f in "${FILES[@]}"; do [ -e "$BACKUP/$(basename "$f")" ] && cp -a "$BACKUP/$(basename "$f")" "$f"; done
  for f in sasl_passwd sender_relay tls_policy; do [ -e /etc/postfix/$f ] && postmap /etc/postfix/$f; done
  systemctl reload postfix || true
}
trap rollback ERR

umask 077
printf '[smtp.resend.com]:587 resend:%s\n' "$key" > /etc/postfix/sasl_passwd
chmod 600 /etc/postfix/sasl_passwd
echo '@dometria.app [smtp.resend.com]:587' > /etc/postfix/sender_relay      # само писмата от @dometria.app
echo '[smtp.resend.com]:587 encrypt' > /etc/postfix/tls_policy              # до Resend — само шифровано
for f in sasl_passwd sender_relay tls_policy; do postmap /etc/postfix/$f; done
postconf -e 'relayhost =' 'sender_dependent_relayhost_maps = hash:/etc/postfix/sender_relay' \
            'smtp_sasl_auth_enable = yes' 'smtp_sasl_password_maps = hash:/etc/postfix/sasl_passwd' \
            'smtp_sasl_security_options = noanonymous' \
            'smtp_tls_policy_maps = hash:/etc/postfix/tls_policy' 'smtp_tls_security_level = may'
postfix check
systemctl reload postfix
trap - ERR
echo
echo "Готово: писмата от @dometria.app минават през Resend."
echo "support@dometria.app и „Забравена парола“ вече стигат до abv.bg, Gmail, Outlook и т.н."
