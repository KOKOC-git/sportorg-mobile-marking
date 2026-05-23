#!/usr/bin/env bash
set -Eeuo pipefail

# Update already installed server on the existing VPS path/service.
# This keeps the current working service name and app directory:
#   /opt/sportorg-mobile-marking
#   sportorg-mobile-marking.service
#
# Usage:
#   sudo bash deploy/update_vps_ubuntu.sh

APP_DIR="${APP_DIR:-/opt/sportorg-mobile-marking}"
APP_USER="${APP_USER:-www-data}"
SERVICE_NAME="${SERVICE_NAME:-sportorg-mobile-marking}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [[ "${EUID}" -ne 0 ]]; then
  echo "ERROR: run as root: sudo bash deploy/update_vps_ubuntu.sh"
  exit 1
fi

if [[ ! -f "${SRC_DIR}/backend/server.py" ]]; then
  echo "ERROR: Cannot find backend/server.py."
  exit 1
fi

if [[ ! -d "${APP_DIR}" ]]; then
  echo "ERROR: ${APP_DIR} not found. Run install first."
  exit 1
fi

mkdir -p "${APP_DIR}/backups"

# Backup possible DB locations.
if [[ -f "${APP_DIR}/data/sportorg_mobile_marking.db" ]]; then
  cp "${APP_DIR}/data/sportorg_mobile_marking.db" "${APP_DIR}/backups/mobile_marking_$(date +%Y%m%d_%H%M%S).db"
fi
if [[ -f "${APP_DIR}/data/mobile_marking.db" ]]; then
  cp "${APP_DIR}/data/mobile_marking.db" "${APP_DIR}/backups/mobile_marking_$(date +%Y%m%d_%H%M%S).db"
fi
if [[ -f "${APP_DIR}/backend/sportorg_mobile_marking.db" ]]; then
  cp "${APP_DIR}/backend/sportorg_mobile_marking.db" "${APP_DIR}/backups/mobile_marking_$(date +%Y%m%d_%H%M%S).db"
fi
if [[ -f "${APP_DIR}/backend/mobile_marking.db" ]]; then
  cp "${APP_DIR}/backend/mobile_marking.db" "${APP_DIR}/backups/mobile_marking_$(date +%Y%m%d_%H%M%S).db"
fi

# Add new env aliases while preserving old config.
ENV_FILE="${APP_DIR}/backend/.env"
if [[ -f "${ENV_FILE}" ]]; then
  if grep -q '^SPORTORG_PUBLIC_BASE_URL=' "${ENV_FILE}" && ! grep -q '^MOBILE_MARKING_PUBLIC_BASE_URL=' "${ENV_FILE}"; then
    echo "MOBILE_MARKING_PUBLIC_BASE_URL=$(grep '^SPORTORG_PUBLIC_BASE_URL=' "${ENV_FILE}" | tail -1 | cut -d= -f2-)" >> "${ENV_FILE}"
  fi
  if grep -q '^SPORTORG_MOBILE_DB=' "${ENV_FILE}" && ! grep -q '^MOBILE_MARKING_MOBILE_DB=' "${ENV_FILE}"; then
    echo "MOBILE_MARKING_MOBILE_DB=$(grep '^SPORTORG_MOBILE_DB=' "${ENV_FILE}" | tail -1 | cut -d= -f2-)" >> "${ENV_FILE}"
  fi
  if grep -q '^SPORTORG_REPLICATION_TOKEN=' "${ENV_FILE}" && ! grep -q '^MOBILE_MARKING_REPLICATION_TOKEN=' "${ENV_FILE}"; then
    echo "MOBILE_MARKING_REPLICATION_TOKEN=$(grep '^SPORTORG_REPLICATION_TOKEN=' "${ENV_FILE}" | tail -1 | cut -d= -f2-)" >> "${ENV_FILE}"
  fi
fi

rsync -a --delete \
  --exclude 'backend/venv' \
  --exclude 'backend/.env' \
  --exclude 'backend/__pycache__' \
  --exclude 'replication/__pycache__' \
  --exclude '*.pyc' \
  --exclude 'data' \
  --exclude 'backups' \
  "${SRC_DIR}/" "${APP_DIR}/"

chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}"

cd "${APP_DIR}/backend"
if [[ ! -d venv ]]; then
  python3 -m venv venv
fi

"${APP_DIR}/backend/venv/bin/python" -m pip install --upgrade pip
"${APP_DIR}/backend/venv/bin/pip" install -r requirements.txt

systemctl restart "${SERVICE_NAME}"
sleep 2
systemctl --no-pager status "${SERVICE_NAME}" | sed -n '1,16p'

echo "Update done."
echo "App dir: ${APP_DIR}"
echo "Service: ${SERVICE_NAME}"
