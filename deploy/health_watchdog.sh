#!/usr/bin/env bash
set -Eeuo pipefail

PORT="${PORT:-8080}"
SERVICE="${SERVICE:-mobile-marking}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:${PORT}/api/health}"
STATE_FILE="${STATE_FILE:-/run/mobile-marking-health-failures}"

if curl --fail --silent --show-error --max-time 8 "${HEALTH_URL}" >/dev/null; then
  printf '0\n' > "${STATE_FILE}"
  exit 0
fi

failures=0
if [[ -f "${STATE_FILE}" ]]; then
  read -r failures < "${STATE_FILE}" || failures=0
fi
[[ "${failures}" =~ ^[0-9]+$ ]] || failures=0
failures=$((failures + 1))
printf '%s\n' "${failures}" > "${STATE_FILE}"

if (( failures >= 3 )); then
  logger -t mobile-marking-watchdog "health-check failed ${failures} times; restarting ${SERVICE}"
  systemctl restart "${SERVICE}"
  printf '0\n' > "${STATE_FILE}"
fi
