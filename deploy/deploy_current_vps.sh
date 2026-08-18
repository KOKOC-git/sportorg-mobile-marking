#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOST="${HOST:-root@45.114.62.204}"
KEY="${KEY:-${ROOT_DIR}/.deploy-ssh/marks_deploy}"
REMOTE_APP="${REMOTE_APP:-/opt/mobile-marking}"
SERVICE="${SERVICE:-mobile-marking}"

PARTICIPANT_APK="${ROOT_DIR}/participant-app/app/build/outputs/apk/debug/app-debug.apk"
JUDGE_APK="${ROOT_DIR}/judge-app/app/build/outputs/apk/debug/app-debug.apk"

for file in "${ROOT_DIR}/backend/server.py" "${PARTICIPANT_APK}" "${JUDGE_APK}" "${KEY}"; do
  if [[ ! -f "${file}" ]]; then
    echo "Не найден обязательный файл: ${file}" >&2
    exit 1
  fi
done

SSH=(ssh -i "${KEY}" -o BatchMode=yes -o ConnectTimeout=15 -o StrictHostKeyChecking=accept-new)
SCP=(scp -i "${KEY}" -o BatchMode=yes -o ConnectTimeout=15 -o StrictHostKeyChecking=accept-new)

echo "Проверка действующего сервиса..."
"${SSH[@]}" "${HOST}" "systemctl is-active '${SERVICE}' && test -f '${REMOTE_APP}/data/mobile_marking.db'"

echo "Загрузка обновления во временный каталог..."
"${SCP[@]}" "${ROOT_DIR}/backend/server.py" "${HOST}:/tmp/mobile-marking-server.py"
"${SCP[@]}" "${PARTICIPANT_APK}" "${HOST}:/tmp/participant-android.apk"
"${SCP[@]}" "${JUDGE_APK}" "${HOST}:/tmp/judge-android.apk"
"${SCP[@]}" "${ROOT_DIR}/deploy/health_watchdog.sh" "${HOST}:/tmp/mobile-marking-health-watchdog"
"${SCP[@]}" "${ROOT_DIR}/deploy/systemd/mobile-marking-health.service" "${HOST}:/tmp/mobile-marking-health.service"
"${SCP[@]}" "${ROOT_DIR}/deploy/systemd/mobile-marking-health.timer" "${HOST}:/tmp/mobile-marking-health.timer"

echo "Резервная копия SQLite, установка и перезапуск..."
"${SSH[@]}" "${HOST}" "REMOTE_APP='${REMOTE_APP}' SERVICE='${SERVICE}' bash -s" <<'REMOTE'
set -Eeuo pipefail
stamp="$(date +%Y%m%d_%H%M%S)"
mkdir -p "${REMOTE_APP}/backups" "${REMOTE_APP}/backend/downloads"
backup="${REMOTE_APP}/backups/mobile_marking_${stamp}.db"
BACKUP="${backup}" python3 -c 'import os,sqlite3; src=sqlite3.connect(os.environ["REMOTE_APP"]+"/data/mobile_marking.db"); dst=sqlite3.connect(os.environ["BACKUP"]); src.backup(dst); dst.close(); src.close()'
test -s "${backup}"
install -o www-data -g www-data -m 0644 /tmp/mobile-marking-server.py "${REMOTE_APP}/backend/server.py"
install -o www-data -g www-data -m 0644 /tmp/participant-android.apk "${REMOTE_APP}/backend/downloads/participant-android.apk"
install -o www-data -g www-data -m 0644 /tmp/judge-android.apk "${REMOTE_APP}/backend/downloads/judge-android.apk"
install -o root -g root -m 0755 /tmp/mobile-marking-health-watchdog /usr/local/sbin/mobile-marking-health-watchdog
install -o root -g root -m 0644 /tmp/mobile-marking-health.service /etc/systemd/system/mobile-marking-health.service
install -o root -g root -m 0644 /tmp/mobile-marking-health.timer /etc/systemd/system/mobile-marking-health.timer
python3 -m py_compile "${REMOTE_APP}/backend/server.py"
systemctl daemon-reload
systemctl restart "${SERVICE}"
systemctl enable --now mobile-marking-health.timer
sleep 2
systemctl is-active "${SERVICE}"
systemctl is-active mobile-marking-health.timer
curl -fsS http://127.0.0.1:8091/api/health
echo
echo "Backup: ${backup}"
REMOTE

echo "Проверка публичного адреса..."
curl -fsS https://marks.24virtual-tour.ru/api/health
echo
curl -fsS -o /dev/null -w 'Participant APK: HTTP %{http_code}\n' https://marks.24virtual-tour.ru/download/android/participant.apk
curl -fsS -o /dev/null -w 'Judge APK: HTTP %{http_code}\n' https://marks.24virtual-tour.ru/download/android/judge.apk
echo "Обновление завершено."
