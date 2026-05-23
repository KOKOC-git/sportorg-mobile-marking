#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

: "${MOBILE_MARKING_VPS_URL:=https://marks.24virtual-tour.ru}"
: "${MOBILE_MARKING_REPLICATION_TOKEN:=CHANGE_ME_REPLICATION_TOKEN}"
: "${MOBILE_MARKING_MOBILE_DB:=../backend/mobile_marking.db}"

python3 pull_from_vps.py --vps-url "$MOBILE_MARKING_VPS_URL" --token "$MOBILE_MARKING_REPLICATION_TOKEN" --db "$MOBILE_MARKING_MOBILE_DB"
