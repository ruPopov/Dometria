#!/usr/bin/env bash
# АрхиСтудио на домашния сървър: http://192.168.100.74:8090/
# Пуска се при всяко включване (crontab @reboot) и се рестартира сам,
# ако падне. Спиране: ~/archistudio/run-server.sh stop
cd "$(dirname "$0")"
PIDFILE=logs/server.pid
mkdir -p logs

if [ "$1" = "stop" ]; then
    [ -f "$PIDFILE" ] && kill "$(cat "$PIDFILE")" 2>/dev/null && rm -f "$PIDFILE" && echo "спрян"
    # точно от началото на реда — иначе съвпада и командата, която го спира (ssh 'bash -c …')
    pkill -f '^/home/rumen/archistudio/\.venv/bin/python server\.py' 2>/dev/null
    exit 0
fi
if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    echo "вече върви (pid $(cat "$PIDFILE"))"
    exit 0
fi

(
    # без това затварянето на терминал (ssh -t) спира и сървъра
    trap "" HUP
    echo $BASHPID > "$PIDFILE"
    trap 'kill $(jobs -p) 2>/dev/null; exit 0' TERM INT
    while true; do
        echo "=== $(date '+%F %T') старт" >> logs/server.log
        "$PWD/.venv/bin/python" server.py --host 0.0.0.0 --port 8090 --no-open --dev >> logs/server.log 2>&1 &
        wait $!
        echo "=== $(date '+%F %T') спря (код $?) — рестарт след 5 с" >> logs/server.log
        sleep 5
    done
) > /dev/null 2>&1 &
disown
echo "пуснат: http://192.168.100.74:8090/"
