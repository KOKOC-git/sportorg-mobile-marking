#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json
import os
import urllib.request

base_url = os.environ.get("MOBILE_MARKING_PUBLIC_BASE_URL", "http://127.0.0.1:8080").rstrip("/")
email = os.environ.get("MOBILE_MARKING_ADMIN_EMAIL", "")
password = os.environ.get("MOBILE_MARKING_ADMIN_PASSWORD", "")
if not email or not password:
    raise SystemExit("Set MOBILE_MARKING_ADMIN_EMAIL and MOBILE_MARKING_ADMIN_PASSWORD")

login_req = urllib.request.Request(
    base_url + "/api/organizer/mobile/login",
    data=json.dumps({"email": email, "password": password}).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST",
)
with urllib.request.urlopen(login_req) as resp:
    organizer_token = json.loads(resp.read().decode("utf-8"))["organizer_token"]

payload = {
    "event_name": "Тестовая тренировка NFC/QR",
    "server_url": "http://127.0.0.1:8080",
    "start_mode": "SELF_START",
    "finish_cp_id": "FINISH",
    "max_course_time_sec": 7200,
    "after_timeout_behavior": "ACCEPT_WITH_LATE_FLAG",
    "organizer_token": organizer_token,
}
req = urllib.request.Request(
    base_url + "/api/organizer/mobile/events/create",
    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST",
)
with urllib.request.urlopen(req) as resp:
    print(resp.read().decode("utf-8"))
