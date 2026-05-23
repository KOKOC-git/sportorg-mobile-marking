#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json
import urllib.request

payload = {
    "event_name": "Тестовая тренировка NFC/QR",
    "server_url": "http://127.0.0.1:8080",
    "start_mode": "SELF_START",
    "finish_cp_id": "FINISH",
    "max_course_time_sec": 7200,
    "after_timeout_behavior": "ACCEPT_WITH_LATE_FLAG"
}
req = urllib.request.Request(
    "http://127.0.0.1:8080/api/events",
    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST",
)
with urllib.request.urlopen(req) as resp:
    print(resp.read().decode("utf-8"))
