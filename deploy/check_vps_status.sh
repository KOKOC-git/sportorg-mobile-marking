#!/usr/bin/env bash
set -Eeuo pipefail
DOMAIN="${DOMAIN:-marks.24virtual-tour.ru}"
SERVICE_NAME="${SERVICE_NAME:-mobile-marking}"
echo "--- systemd ---"
systemctl --no-pager status "${SERVICE_NAME}" | sed -n '1,15p' || true
echo "--- local health ---"
curl -sS http://127.0.0.1:8080/api/health || true
echo
echo "--- public health ---"
curl -sS "https://${DOMAIN}/api/health" || curl -sS "http://${DOMAIN}/api/health" || true
echo
echo "--- nginx ---"
nginx -t || true
