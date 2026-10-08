#!/usr/bin/env bash
# Сайтът на HTTPS адрес: Apache отпред, сертификат от Let's Encrypt.
#
#     sudo ./deploy/https.sh archistudio.example.eu
#
# Преди това домейнът трябва да сочи към публичния адрес на сървъра (запис A).
# certbot добавя и пренасочване http → https и подновява сертификата сам.
set -euo pipefail
DOMAIN=${1:?"кой домейн? например: sudo $0 archistudio.example.eu"}
[[ $DOMAIN =~ ^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$ ]] || { echo "лош домейн: $DOMAIN"; exit 1; }

PUBLIC=$(curl -s --max-time 5 https://ifconfig.me || true)
POINTS=$(getent ahostsv4 "$DOMAIN" | awk "NR==1{print \$1}" || true)
if [[ -z $POINTS ]]; then
  echo "$DOMAIN още не сочи никъде — добавете запис A към $PUBLIC и опитайте пак."; exit 1
elif [[ -n $PUBLIC && $POINTS != "$PUBLIC" ]]; then
  echo "$DOMAIN сочи към $POINTS, а сървърът е $PUBLIC — сертификатът няма да се издаде."; exit 1
fi

CONF=/etc/apache2/sites-available/$DOMAIN.conf
sed "s/__DOMAIN__/$DOMAIN/g" "$(dirname "$0")/apache-archistudio.conf" > "$CONF"
a2ensite "$DOMAIN.conf" >/dev/null
apache2ctl configtest
systemctl reload apache2
certbot --apache -d "$DOMAIN" --redirect --non-interactive --keep-until-expiring
echo "Готово: https://$DOMAIN/"
