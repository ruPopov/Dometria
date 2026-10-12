#!/usr/bin/env bash
# Пощата на сървъра праща сама — без Resend — и подписва с DKIM и dometria.app.
#
#   sudo bash deploy/mail-direct.sh          # прави промяната
#   sudo bash deploy/mail-direct.sh --undo   # връща настройките отпреди нея
#
# Какво прави:
#   1. Postfix доставя направо до пощата на получателя (relayhost = празно).
#      Дотук всичко минаваше през smtp.resend.com, а там нито dometria.app,
#      нито planty-care.eu са потвърдени. SPF на двата домейна вече казва
#      „само 37.63.122.228“ — точно този сървър.
#   2. OpenDKIM подписва и dometria.app (ключ „mail“), освен planty-care.eu.
#   3. Проверява настройките, преди да рестартира; при грешка връща копието.
# Накрая показва DNS записа за DKIM, който трябва да се добави в Cloudflare.
#
# Извън сървъра остават: обратен DNS (PTR) за 37.63.122.228 от доставчика на
# интернет — без него Gmail отказва писмата — и порт 587 в рутера за телефона.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Пусни го със sudo: sudo bash $0"; exit 1; }

DOMAIN=dometria.app
SELECTOR=mail
KEYDIR=/etc/opendkim/keys/$DOMAIN
BACKUP=/root/mail-direct-backup
FILES=(/etc/postfix/main.cf /etc/opendkim.conf /etc/opendkim/KeyTable /etc/opendkim/SigningTable)

restart(){
  opendkim -n -x /etc/opendkim.conf
  postfix check
  systemctl restart opendkim
  systemctl reload postfix
}

if [ "${1:-}" = "--undo" ]; then
  [ -d "$BACKUP" ] || { echo "Няма резервно копие в $BACKUP"; exit 1; }
  for f in "${FILES[@]}"; do cp -a "$BACKUP/$(basename "$f")" "$f"; done
  restart
  echo "Настройките са върнати отпреди промяната (ключът за $DOMAIN остава в $KEYDIR)."
  exit 0
fi

# 1. резервно копие — само първия път, за да остане оригиналът
if [ ! -d "$BACKUP" ]; then
  mkdir -p "$BACKUP"
  for f in "${FILES[@]}"; do cp -a "$f" "$BACKUP/"; done
  echo "Резервно копие: $BACKUP"
fi

rollback(){
  echo "Нещо не е наред — връщам настройките отпреди промяната."
  for f in "${FILES[@]}"; do cp -a "$BACKUP/$(basename "$f")" "$f"; done
  systemctl restart opendkim || true
  systemctl reload postfix || true
}
trap rollback ERR

# 2. DKIM ключ за dometria.app
if [ ! -f "$KEYDIR/$SELECTOR.private" ]; then
  mkdir -p "$KEYDIR"
  opendkim-genkey -b 2048 -d "$DOMAIN" -s "$SELECTOR" -D "$KEYDIR"
  chown -R opendkim:opendkim "$KEYDIR"
  chmod 600 "$KEYDIR/$SELECTOR.private"
  echo "Нов DKIM ключ: $KEYDIR/$SELECTOR.private"
fi
grep -q "^$SELECTOR._domainkey.$DOMAIN " /etc/opendkim/KeyTable ||
  echo "$SELECTOR._domainkey.$DOMAIN $DOMAIN:$SELECTOR:$KEYDIR/$SELECTOR.private" >> /etc/opendkim/KeyTable
grep -q "^\*@$DOMAIN " /etc/opendkim/SigningTable ||
  echo "*@$DOMAIN $SELECTOR._domainkey.$DOMAIN" >> /etc/opendkim/SigningTable

# OpenDKIM — по таблиците (всеки домейн със своя ключ), не с един Domain/KeyFile.
# Таблиците вече съдържат planty-care.eu със същия ключ, който ползваше досега.
if ! grep -q "^KeyTable" /etc/opendkim.conf; then
  sed -i -E 's/^(Domain|Selector|KeyFile)([[:space:]])/# \1\2/' /etc/opendkim.conf
  cat >> /etc/opendkim.conf <<'EOF'

# всеки домейн със своя ключ (deploy/mail-direct.sh)
KeyTable            /etc/opendkim/KeyTable
SigningTable        refile:/etc/opendkim/SigningTable
ExternalIgnoreList  refile:/etc/opendkim/TrustedHosts
InternalHosts       refile:/etc/opendkim/TrustedHosts
EOF
fi

# 3. Postfix — направо до получателя, без Resend; TLS, когато другата страна го има
postconf -e 'relayhost =' 'smtp_sasl_auth_enable = no' 'smtp_tls_security_level = may'

restart
trap - ERR

echo
echo "Готово: пощата се праща направо от сървъра и dometria.app се подписва с DKIM."
echo
echo "Остава в Cloudflare → dometria.app → DNS → Add record:"
echo "  Type: TXT    Name: $SELECTOR._domainkey    Content (на един ред):"
tr -d '\n' < "$KEYDIR/$SELECTOR.txt" | grep -o '"[^"]*"' | tr -d '"' | tr -d '[:space:]'
echo
echo
echo "И извън сървъра:"
echo "  - доставчикът на интернет: обратен DNS (PTR) 37.63.122.228 → planty-care.eu"
echo "  - рутерът: порт 587 (и 465) към 192.168.100.74 — за изпращане от телефона"
