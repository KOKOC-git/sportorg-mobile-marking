#!/usr/bin/env bash
set -Eeuo pipefail

# Мобильная отметка — Ubuntu VPS auto installer
# Usage examples:
#   sudo bash deploy/install_vps_ubuntu.sh marks.24virtual-tour.ru admin@example.com
#   sudo DOMAIN=marks.24virtual-tour.ru EMAIL=admin@example.com REPLICATION_TOKEN='long-secret' bash deploy/install_vps_ubuntu.sh
#   sudo SKIP_SSL=1 DOMAIN=marks.24virtual-tour.ru bash deploy/install_vps_ubuntu.sh

DOMAIN="${DOMAIN:-${1:-marks.24virtual-tour.ru}}"
EMAIL="${EMAIL:-${2:-}}"
APP_DIR="${APP_DIR:-/opt/mobile-marking}"
APP_USER="${APP_USER:-www-data}"
PORT="${PORT:-8080}"
SKIP_SSL="${SKIP_SSL:-0}"
REPLICATION_TOKEN="${REPLICATION_TOKEN:-}"
ADMIN_EMAIL="${ADMIN_EMAIL:-${3:-admin@example.com}}"
ADMIN_PASSWORD="${ADMIN_PASSWORD:-}"
PUBLIC_BASE_URL="${PUBLIC_BASE_URL:-https://${DOMAIN}}"
SERVICE_NAME="${SERVICE_NAME:-mobile-marking}"

if [[ "${EUID}" -ne 0 ]]; then
  echo "ERROR: run as root. Example: sudo bash deploy/install_vps_ubuntu.sh ${DOMAIN}"
  exit 1
fi

if [[ -z "${REPLICATION_TOKEN}" ]]; then
  if command -v openssl >/dev/null 2>&1; then
    REPLICATION_TOKEN="$(openssl rand -hex 24)"
  else
    REPLICATION_TOKEN="mobilemarking-$(date +%s)-change-me"
  fi
fi

if [[ -z "${ADMIN_PASSWORD}" ]]; then
  if command -v openssl >/dev/null 2>&1; then
    ADMIN_PASSWORD="$(openssl rand -base64 14 | tr -d '=+/')"
  else
    ADMIN_PASSWORD="mobilemarking-admin-$(date +%s)"
  fi
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [[ ! -f "${SRC_DIR}/backend/server.py" ]]; then
  echo "ERROR: Cannot find backend/server.py. Run this script from extracted project folder."
  exit 1
fi

echo "============================================================"
echo "Мобильная отметка VPS installer"
echo "Domain:       ${DOMAIN}"
echo "Public URL:   ${PUBLIC_BASE_URL}"
echo "App dir:      ${APP_DIR}"
echo "Service:      ${SERVICE_NAME}"
echo "Port:         ${PORT}"
echo "Admin email:  ${ADMIN_EMAIL}"
echo "SSL skipped:  ${SKIP_SSL}"
echo "============================================================"

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y python3 python3-pip python3-venv unzip nginx rsync curl ca-certificates certbot python3-certbot-nginx

mkdir -p "${APP_DIR}" "${APP_DIR}/data" "${APP_DIR}/backups"
rsync -a --delete \
  --exclude 'backend/venv' \
  --exclude 'backend/__pycache__' \
  --exclude 'replication/__pycache__' \
  --exclude '*.pyc' \
  --exclude 'data' \
  "${SRC_DIR}/" "${APP_DIR}/"

chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}"

cd "${APP_DIR}/backend"
python3 -m venv venv
"${APP_DIR}/backend/venv/bin/python" -m pip install --upgrade pip
"${APP_DIR}/backend/venv/bin/pip" install -r requirements.txt

cat > "${APP_DIR}/backend/.env" <<ENV
MOBILE_MARKING_PUBLIC_BASE_URL=${PUBLIC_BASE_URL}
MOBILE_MARKING_MOBILE_DB=${APP_DIR}/data/mobile_marking.db
MOBILE_MARKING_REPLICATION_TOKEN=${REPLICATION_TOKEN}
MOBILE_MARKING_ADMIN_EMAIL=${ADMIN_EMAIL}
MOBILE_MARKING_ADMIN_PASSWORD=${ADMIN_PASSWORD}
MOBILE_MARKING_HOST=127.0.0.1
MOBILE_MARKING_PORT=${PORT}
ENV

chown "${APP_USER}:${APP_USER}" "${APP_DIR}/backend/.env"
chmod 600 "${APP_DIR}/backend/.env"

cat > "/etc/systemd/system/${SERVICE_NAME}.service" <<SERVICE
[Unit]
Description=Мобильная отметка Backend
After=network.target

[Service]
Type=simple
User=${APP_USER}
Group=${APP_USER}
WorkingDirectory=${APP_DIR}/backend
EnvironmentFile=${APP_DIR}/backend/.env
ExecStart=${APP_DIR}/backend/venv/bin/python ${APP_DIR}/backend/server.py --host 127.0.0.1 --port ${PORT}
Restart=always
RestartSec=5
LimitNOFILE=65536

[Install]
WantedBy=multi-user.target
SERVICE

systemctl daemon-reload
systemctl enable "${SERVICE_NAME}"
systemctl restart "${SERVICE_NAME}"

sleep 2
if ! curl -fsS "http://127.0.0.1:${PORT}/api/health" >/dev/null; then
  echo "ERROR: backend did not answer on http://127.0.0.1:${PORT}/api/health"
  echo "Check logs: sudo journalctl -u ${SERVICE_NAME} -n 80 --no-pager"
  exit 1
fi

cat > "/etc/nginx/sites-available/${SERVICE_NAME}" <<NGINX
server {
    listen 80;
    server_name ${DOMAIN};

    client_max_body_size 30m;

    location / {
        proxy_pass http://127.0.0.1:${PORT};
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }
}
NGINX

ln -sf "/etc/nginx/sites-available/${SERVICE_NAME}" "/etc/nginx/sites-enabled/${SERVICE_NAME}"
# Avoid default site conflicts if present.
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl reload nginx

if [[ "${SKIP_SSL}" != "1" ]]; then
  if [[ -z "${EMAIL}" ]]; then
    echo "SSL: EMAIL is empty, running certbot in interactive mode."
    certbot --nginx -d "${DOMAIN}" || true
  else
    certbot --nginx -d "${DOMAIN}" --non-interactive --agree-tos -m "${EMAIL}" --redirect || true
  fi
fi

cat > "${APP_DIR}/SHOW_ACCESS_INFO.txt" <<INFO
Мобильная отметка installed.

Admin panel:
  ${PUBLIC_BASE_URL}/admin

PWA participant:
  ${PUBLIC_BASE_URL}/participant

Health:
  ${PUBLIC_BASE_URL}/api/health

Replication status:
  ${PUBLIC_BASE_URL}/api/replication/status?token=${REPLICATION_TOKEN}

Replication token:
  ${REPLICATION_TOKEN}

Organizer login:
  ${ADMIN_EMAIL}

Organizer password:
  ${ADMIN_PASSWORD}

Service logs:
  sudo journalctl -u ${SERVICE_NAME} -f

Restart service:
  sudo systemctl restart ${SERVICE_NAME}

App dir:
  ${APP_DIR}
INFO

cat "${APP_DIR}/SHOW_ACCESS_INFO.txt"
echo "============================================================"
echo "Done. If HTTPS did not start, check that DNS A-record points to this VPS IP:"
echo "  ${DOMAIN} -> $(hostname -I | awk '{print $1}')"
echo "Then run: sudo certbot --nginx -d ${DOMAIN}"
echo "============================================================"
