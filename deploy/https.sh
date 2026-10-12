#!/usr/bin/env bash
# Сайтът на HTTPS адрес: Apache отпред, сертификат от Let's Encrypt.
#
#     sudo ./deploy/https.sh dometria.app www.dometria.app
#
# Първият адрес е основният; останалите (www.…, стар домейн) водят към него и
# влизат в същия сертификат. Преди това всеки адрес трябва да сочи към публичния
# адрес на сървъра (запис A; в Cloudflare — „DNS only“, сивото облаче).
# certbot добавя и пренасочване http → https и подновява сертификата сам.
set -euo pipefail
DOMAIN=${1:?"кой домейн? например: sudo $0 dometria.app www.dometria.app"}
ALIASES=("${@:2}")

PUBLIC=$(curl -s --max-time 5 https://ifconfig.me || true)
for name in "$DOMAIN" "${ALIASES[@]}"; do
  [[ $name =~ ^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$ ]] || { echo "лош домейн: $name"; exit 1; }
  POINTS=$(getent ahostsv4 "$name" | awk "NR==1{print \$1}" || true)
  if [[ -z $POINTS ]]; then
    echo "$name още не сочи никъде — добавете запис A към $PUBLIC и опитайте пак."; exit 1
  elif [[ -n $PUBLIC && $POINTS != "$PUBLIC" ]]; then
    echo "$name сочи към $POINTS, а сървърът е $PUBLIC — сертификатът няма да се издаде."
    echo "(В Cloudflare записът трябва да е „DNS only“ — сивото облаче, не оранжевото.)"; exit 1
  fi
done

# адрес, който вече има свой сайт в Apache, би останал при него, а не при този
for name in "${ALIASES[@]}"; do
  OLD=$(grep -lsE "^\s*Server(Name|Alias)\s+(.*\s)?${name//./\\.}(\s|$)" /etc/apache2/sites-enabled/* \
        | grep -vE "/$DOMAIN(-le-ssl)?\.conf$" || true)
  [[ -z $OLD ]] || { echo "$name вече е в: $OLD"; echo "първо: sudo a2dissite" $(basename -a $OLD); exit 1; }
done

if (( ${#ALIASES[@]} )); then
  BLOCK=(-e '/^ *#\/\?ALIASES$/d' -e "s/__ALIASES__/${ALIASES[*]}/")
else
  BLOCK=(-e '/#ALIASES$/,/#\/ALIASES$/d')
fi
# пуснат наново (нов адрес към сайта): HTTPS частта certbot прави наново от
# шаблона, иначе добавя втори сайт в стария файл; ако не стане — връща старата
SSL=$DOMAIN-le-ssl.conf
if [[ -e /etc/apache2/sites-available/$SSL ]]; then
  a2dissite "$SSL" >/dev/null
  mv "/etc/apache2/sites-available/$SSL" "/tmp/$SSL"
  trap 'mv "/tmp/$SSL" /etc/apache2/sites-available/ && a2ensite "$SSL" >/dev/null && systemctl reload apache2 && echo "HTTPS остава както беше."' ERR
fi
CONF=/etc/apache2/sites-available/$DOMAIN.conf
sed "${BLOCK[@]}" -e "s/__DOMAIN__/$DOMAIN/g" "$(dirname "$0")/apache-archistudio.conf" > "$CONF"
a2ensite "$DOMAIN.conf" >/dev/null
apache2ctl configtest
systemctl reload apache2
NAMES=()
for name in "$DOMAIN" "${ALIASES[@]}"; do NAMES+=(-d "$name"); done
# --expand: добавен по-късно адрес (www, стар домейн) влиза в същия сертификат
certbot --apache "${NAMES[@]}" --redirect --non-interactive --keep-until-expiring --expand
trap - ERR
rm -f "/tmp/$SSL"
echo "Готово: https://$DOMAIN/"
