#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Мобильная отметка MVP server.

Локальный сервер секретариата без внешних зависимостей:
- http.server + sqlite3;
- REST API для мобильных приложений;
- веб-панель /admin с кнопками и формами для секретариата.

Run:
    python server.py --host 0.0.0.0 --port 8080 --open
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import html
import io
import json
import re
import base64
import math
import os
import secrets
import socket
import smtplib
import sys
import threading
import urllib.parse
import urllib.request
import urllib.error
import webbrowser
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from email.message import EmailMessage
from typing import Any, Dict, Iterable, List, Optional, Tuple
import sqlite3

DB_PATH = (
    os.environ.get("MOBILE_MARKING_MOBILE_DB")
    or os.environ.get("SPORTORG_MOBILE_DB")
    or os.path.join(os.path.dirname(__file__), "mobile_marking.db")
)

PUBLIC_BASE_URL = (
    os.environ.get("MOBILE_MARKING_PUBLIC_BASE_URL")
    or os.environ.get("SPORTORG_PUBLIC_BASE_URL")
    or ""
).strip().rstrip("/")
ADMIN_PUBLIC_HINT = (
    os.environ.get("MOBILE_MARKING_ADMIN_PUBLIC_HINT")
    or os.environ.get("SPORTORG_ADMIN_PUBLIC_HINT")
    or ""
).strip().rstrip("/")
REPLICATION_TOKEN = (
    os.environ.get("MOBILE_MARKING_REPLICATION_TOKEN")
    or os.environ.get("SPORTORG_REPLICATION_TOKEN")
    or ""
).strip()

YANDEX_CLIENT_ID = (os.environ.get("MOBILE_MARKING_YANDEX_CLIENT_ID") or os.environ.get("YANDEX_CLIENT_ID") or "").strip()
YANDEX_CLIENT_SECRET = (os.environ.get("MOBILE_MARKING_YANDEX_CLIENT_SECRET") or os.environ.get("YANDEX_CLIENT_SECRET") or "").strip()
YANDEX_REDIRECT_PATH = "/auth/yandex/callback"
YANDEX_AUTH_URL = "https://oauth.yandex.ru/authorize"
YANDEX_TOKEN_URL = "https://oauth.yandex.ru/token"
YANDEX_USERINFO_URL = "https://login.yandex.ru/info?format=json"



def absolute_url(path: str) -> str:
    base = (PUBLIC_BASE_URL or ADMIN_PUBLIC_HINT or "").strip().rstrip("/")
    if not base:
        # Fallback for local testing. On VPS PUBLIC_BASE_URL should be set.
        base = "http://127.0.0.1:8080"
    if not path.startswith("/"):
        path = "/" + path
    return base + path


def send_email_if_configured(to_email: str, subject: str, body: str) -> bool:
    host = os.environ.get("MOBILE_MARKING_SMTP_HOST", "").strip()
    if not host:
        return False
    port = int(os.environ.get("MOBILE_MARKING_SMTP_PORT", "587") or "587")
    username = os.environ.get("MOBILE_MARKING_SMTP_USER", "").strip()
    password = os.environ.get("MOBILE_MARKING_SMTP_PASSWORD", "")
    sender = os.environ.get("MOBILE_MARKING_SMTP_FROM", username or "noreply@localhost").strip()
    use_tls = os.environ.get("MOBILE_MARKING_SMTP_TLS", "1") != "0"

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    with smtplib.SMTP(host, port, timeout=20) as smtp:
        if use_tls:
            smtp.starttls()
        if username:
            smtp.login(username, password)
        smtp.send_message(msg)
    return True



def yandex_oauth_enabled() -> bool:
    return bool(YANDEX_CLIENT_ID and YANDEX_CLIENT_SECRET)


def yandex_redirect_uri(base_url: str) -> str:
    return base_url.rstrip("/") + YANDEX_REDIRECT_PATH


def yandex_state(role: str, return_to: str = "") -> str:
    raw = json.dumps({"role": role, "return_to": return_to, "nonce": secrets.token_urlsafe(10)}, ensure_ascii=False)
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")


def parse_yandex_state(value: str) -> Dict[str, Any]:
    try:
        padded = value + "=" * (-len(value) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def yandex_exchange_code(code: str, redirect_uri: str) -> Dict[str, Any]:
    body = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "code": code,
        "client_id": YANDEX_CLIENT_ID,
        "client_secret": YANDEX_CLIENT_SECRET,
        "redirect_uri": redirect_uri,
    }).encode("utf-8")
    req = urllib.request.Request(
        YANDEX_TOKEN_URL,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def yandex_user_info(access_token: str) -> Dict[str, Any]:
    req = urllib.request.Request(
        YANDEX_USERINFO_URL,
        headers={"Authorization": "OAuth " + access_token},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def yandex_email_from_info(info: Dict[str, Any]) -> str:
    emails = info.get("emails") or []
    if isinstance(emails, list) and emails:
        return str(emails[0]).lower().strip()
    return str(info.get("default_email") or info.get("login") or "").lower().strip()


def yandex_name_from_info(info: Dict[str, Any]) -> str:
    parts = [str(info.get("first_name") or "").strip(), str(info.get("last_name") or "").strip()]
    name = " ".join([p for p in parts if p]).strip()
    return name or str(info.get("display_name") or info.get("real_name") or info.get("login") or "Представитель").strip()


EVENT_TYPE_CHOICES = ["Бег", "Туризм", "Лыжные гонки", "Ориентирование"]

REPLICATION_TABLES = [
    "events",
    "participants",
    "control_points",
    "courses",
    "course_controls",
    "marks",
    "track_points",
    "app_events",
    "team_representatives",
    "team_entries",
    "event_stages",
    "stage_results",
]


def public_base_url(default_port: int = 8080) -> str:
    """Return the address that mobile phones should use.

    If MOBILE_MARKING_PUBLIC_BASE_URL is set, it wins. Otherwise the server tries to
    detect the laptop/PC LAN IPv4 address. Never return 127.0.0.1 for QR codes,
    because on a phone it points to the phone itself, not to the secretary PC.
    """
    if PUBLIC_BASE_URL:
        return PUBLIC_BASE_URL
    return f"http://{get_lan_ip()}:{default_port}"


def is_local_server_url(value: Any) -> bool:
    s = str(value or "").strip().lower().rstrip("/")
    if not s:
        return True
    return (
        "127.0.0.1" in s
        or "localhost" in s
        or "0.0.0.0" in s
        or s.startswith("http://:")
    )


def mobile_server_url(value: Any = "", default_port: int = 8080) -> str:
    """Normalize server_url for mobile QR payloads and admin forms."""
    if is_local_server_url(value):
        return public_base_url(default_port)
    return str(value).strip().rstrip("/")


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def utc_epoch_ms() -> int:
    return int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(8)}"


def json_dumps(data: Any) -> bytes:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def json_for_script(data: Any) -> str:
    """Serialize JSON for an inline script without allowing a </script> breakout."""
    return (
        json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def password_hash(password: str, salt: str = "") -> str:
    if not salt:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 60000).hex()
    return f"pbkdf2_sha256${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, salt, digest = stored.split("$", 2)
        if algo != "pbkdf2_sha256":
            return False
        check = password_hash(password, salt).split("$", 2)[2]
        return secrets.compare_digest(check, digest)
    except Exception:
        return False


def session_expiry(days: int = 14) -> str:
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=days)).isoformat()


def parse_iso(value: Optional[str]) -> Optional[dt.datetime]:
    if not value:
        return None
    try:
        if value.endswith("Z"):
            value = value[:-1] + "+00:00"
        return dt.datetime.fromisoformat(value)
    except Exception:
        return None


def haversine_m(
    lat1: Optional[float], lon1: Optional[float], lat2: Optional[float], lon2: Optional[float]
) -> Optional[float]:
    if None in (lat1, lon1, lat2, lon2):
        return None
    r = 6371000.0
    p1 = math.radians(float(lat1))
    p2 = math.radians(float(lat2))
    dp = math.radians(float(lat2) - float(lat1))
    dl = math.radians(float(lon2) - float(lon1))
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def signature_for(payload: Dict[str, Any], event_token: str) -> str:
    # Lightweight integrity signature for MVP. In production use HMAC with per-event secret.
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256((canonical + event_token).encode("utf-8")).hexdigest()


def cp_qr_payload(cp: Dict[str, Any]) -> Dict[str, Any]:
    """Reusable QR payload for a control point.

    QR intentionally does NOT contain event_id, coordinates, radius or signature.
    It can be printed once and reused at different starts/events where the same CP code is used.
    The server checks CP coordinates from its database after synchronization.
    """
    return {
        "type": "cp_mark",
        "qr_version": 2,
        "cp_id": str(cp.get("cp_id") or ""),
    }


def cp_nfc_payload(event: Dict[str, Any], cp: Dict[str, Any]) -> Dict[str, Any]:
    """Reusable NFC payload for a physical control point.

    NFC intentionally does NOT contain event_id, coordinates, radius or signature.
    The same physical tag can be used at many events; placement coordinates are assigned
    by the judge app for the selected event after the tag/QR is scanned on location.
    """
    return {
        "type": "cp_mark",
        "tag_version": 3,
        "cp_id": str(cp.get("cp_id") or ""),
    }

def qr_svg(data: str, box_size: int = 10, border: int = 4) -> str:
    """Generate an SVG QR code. Requires the small Python package 'qrcode'."""
    try:
        import qrcode
        import qrcode.image.svg
    except Exception as exc:
        safe = esc(f"QR library is not installed: {exc}")
        return f"<svg xmlns='http://www.w3.org/2000/svg' width='480' height='480' viewBox='0 0 480 480'><rect width='480' height='480' fill='white'/><text x='24' y='60' font-size='22' fill='black'>QR generator unavailable</text><text x='24' y='100' font-size='14' fill='black'>{safe}</text></svg>"
    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=box_size, border=border)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode("utf-8")


def svg_data_uri(svg: str) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 15000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with connect() as db:
        # WAL lets readers continue while GPS/mark batches are being written.
        # This matters during a start when many phones synchronize together.
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("PRAGMA synchronous = NORMAL")
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY,
                event_name TEXT NOT NULL,
                event_token TEXT NOT NULL,
                server_url TEXT,
                start_mode TEXT NOT NULL DEFAULT 'SELF_START',
                finish_cp_id TEXT NOT NULL DEFAULT 'FINISH',
                max_course_time_sec INTEGER NOT NULL DEFAULT 7200,
                after_timeout_behavior TEXT NOT NULL DEFAULT 'ACCEPT_WITH_LATE_FLAG',
                min_mark_interval_sec INTEGER NOT NULL DEFAULT 10,
                max_gps_accuracy_m REAL NOT NULL DEFAULT 100,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS participants (
                participant_id TEXT PRIMARY KEY,
                event_id TEXT NOT NULL,
                bib_number INTEGER NOT NULL,
                last_name TEXT NOT NULL,
                first_name TEXT NOT NULL,
                middle_name TEXT DEFAULT '',
                birth_date TEXT DEFAULT '',
                gender TEXT DEFAULT '',
                group_name TEXT DEFAULT '',
                organization TEXT DEFAULT '',
                qualification TEXT DEFAULT '',
                team_number TEXT DEFAULT '',
                birth_year TEXT DEFAULT '',
                chip_number TEXT DEFAULT '',
                wo_aux TEXT DEFAULT '',
                territory TEXT DEFAULT '',
                course_id TEXT DEFAULT '',
                participant_color TEXT DEFAULT '',
                planned_start_time TEXT DEFAULT '',
                actual_start_time TEXT DEFAULT '',
                registration_type TEXT NOT NULL DEFAULT 'PRE_REGISTERED',
                device_id TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'REGISTERED',
                created_at TEXT NOT NULL,
                UNIQUE(event_id, bib_number),
                FOREIGN KEY(event_id) REFERENCES events(event_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS control_points (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL,
                cp_id TEXT NOT NULL,
                cp_name TEXT DEFAULT '',
                lat REAL,
                lon REAL,
                radius_m REAL NOT NULL DEFAULT 35,
                order_index INTEGER DEFAULT NULL,
                is_finish INTEGER NOT NULL DEFAULT 0,
                min_time_from_previous_sec INTEGER DEFAULT NULL,
                placement_accuracy_m REAL,
                placed_at TEXT DEFAULT '',
                placed_by_device TEXT DEFAULT '',
                placement_source TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                UNIQUE(event_id, cp_id),
                FOREIGN KEY(event_id) REFERENCES events(event_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS courses (
                event_id TEXT NOT NULL,
                course_id TEXT NOT NULL,
                course_name TEXT NOT NULL,
                session_id TEXT DEFAULT '',
                session_name TEXT DEFAULT '',
                session_date TEXT DEFAULT '',
                session_time TEXT DEFAULT '',
                session_order INTEGER NOT NULL DEFAULT 0,
                finish_cp_id TEXT DEFAULT '',
                max_course_time_sec INTEGER DEFAULT NULL,
                course_type TEXT NOT NULL DEFAULT 'ORDERED',
                choice_mode TEXT NOT NULL DEFAULT 'TARGET_COUNT',
                target_control_count INTEGER DEFAULT NULL,
                default_control_score INTEGER NOT NULL DEFAULT 1,
                late_penalty_per_started_minute INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                PRIMARY KEY(event_id, course_id),
                FOREIGN KEY(event_id) REFERENCES events(event_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS course_controls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL,
                course_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                cp_id TEXT NOT NULL,
                min_time_from_previous_sec INTEGER DEFAULT NULL,
                is_finish INTEGER NOT NULL DEFAULT 0,
                score_points INTEGER DEFAULT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(event_id, course_id, sequence),
                UNIQUE(event_id, course_id, cp_id),
                FOREIGN KEY(event_id, course_id) REFERENCES courses(event_id, course_id) ON DELETE CASCADE,
                FOREIGN KEY(event_id, cp_id) REFERENCES control_points(event_id, cp_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS group_course_settings (
                event_id TEXT NOT NULL,
                group_name TEXT NOT NULL,
                course_id TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                PRIMARY KEY(event_id, group_name),
                FOREIGN KEY(event_id) REFERENCES events(event_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS marks (
                mark_id TEXT PRIMARY KEY,
                event_id TEXT NOT NULL,
                participant_id TEXT NOT NULL,
                bib_number INTEGER,
                cp_id TEXT NOT NULL,
                mark_type TEXT NOT NULL,
                timestamp_device TEXT NOT NULL,
                received_at TEXT NOT NULL,
                device_lat REAL,
                device_lon REAL,
                device_accuracy_m REAL,
                cp_lat_from_tag REAL,
                cp_lon_from_tag REAL,
                cp_radius_from_tag REAL,
                distance_to_cp_m REAL,
                status TEXT NOT NULL,
                flags_json TEXT NOT NULL DEFAULT '[]',
                raw_json TEXT NOT NULL,
                FOREIGN KEY(event_id) REFERENCES events(event_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS track_points (
                track_point_id TEXT PRIMARY KEY,
                event_id TEXT NOT NULL,
                participant_id TEXT NOT NULL,
                bib_number INTEGER,
                timestamp_device TEXT NOT NULL,
                received_at TEXT NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                accuracy_m REAL,
                speed_mps REAL,
                altitude_m REAL,
                time_source TEXT DEFAULT '',
                raw_json TEXT NOT NULL,
                FOREIGN KEY(event_id) REFERENCES events(event_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS app_events (
                app_event_id TEXT PRIMARY KEY,
                event_id TEXT,
                participant_id TEXT,
                event_type TEXT NOT NULL,
                timestamp_device TEXT NOT NULL,
                received_at TEXT NOT NULL,
                raw_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS organizers (
                organizer_id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                display_name TEXT NOT NULL,
                organization TEXT DEFAULT '',
                is_confirmed INTEGER NOT NULL DEFAULT 0,
                is_admin INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                confirmed_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS organizer_sessions (
                session_id TEXT PRIMARY KEY,
                organizer_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                csrf_token TEXT NOT NULL,
                user_agent TEXT DEFAULT '',
                FOREIGN KEY(organizer_id) REFERENCES organizers(organizer_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS organizer_mobile_tokens (
                token TEXT PRIMARY KEY,
                organizer_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                device_name TEXT DEFAULT '',
                user_agent TEXT DEFAULT '',
                FOREIGN KEY(organizer_id) REFERENCES organizers(organizer_id) ON DELETE CASCADE
            );


            CREATE TABLE IF NOT EXISTS team_representatives (
                representative_id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                full_name TEXT NOT NULL,
                team_name TEXT NOT NULL,
                phone TEXT DEFAULT '',
                is_verified INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                verified_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS team_rep_sessions (
                session_id TEXT PRIMARY KEY,
                representative_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                csrf_token TEXT NOT NULL,
                user_agent TEXT DEFAULT '',
                FOREIGN KEY(representative_id) REFERENCES team_representatives(representative_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS team_rep_verification_tokens (
                token TEXT PRIMARY KEY,
                representative_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used_at TEXT DEFAULT '',
                FOREIGN KEY(representative_id) REFERENCES team_representatives(representative_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS team_entries (
                entry_id TEXT PRIMARY KEY,
                event_id TEXT NOT NULL,
                representative_id TEXT NOT NULL,
                participant_id TEXT DEFAULT '',
                bib_number INTEGER DEFAULT NULL,
                last_name TEXT NOT NULL,
                first_name TEXT NOT NULL,
                middle_name TEXT DEFAULT '',
                birth_date TEXT DEFAULT '',
                birth_year TEXT DEFAULT '',
                gender TEXT DEFAULT '',
                group_name TEXT DEFAULT '',
                course_id TEXT DEFAULT '',
                qualification TEXT DEFAULT '',
                chip_number TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'SUBMITTED',
                created_at TEXT NOT NULL,
                raw_json TEXT DEFAULT '',
                FOREIGN KEY(event_id) REFERENCES events(event_id) ON DELETE CASCADE,
                FOREIGN KEY(representative_id) REFERENCES team_representatives(representative_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS event_stages (
                stage_id TEXT PRIMARY KEY,
                event_id TEXT NOT NULL,
                stage_code TEXT NOT NULL,
                stage_name TEXT NOT NULL,
                stage_type TEXT NOT NULL DEFAULT 'TOURISM',
                course_id TEXT DEFAULT '',
                sequence INTEGER NOT NULL DEFAULT 0,
                unit_label TEXT DEFAULT '',
                judge_token TEXT DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                UNIQUE(event_id, stage_code),
                FOREIGN KEY(event_id) REFERENCES events(event_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS stage_results (
                result_id TEXT PRIMARY KEY,
                event_id TEXT NOT NULL,
                stage_id TEXT NOT NULL,
                participant_id TEXT DEFAULT '',
                bib_number INTEGER NOT NULL DEFAULT 0,
                timestamp_device TEXT NOT NULL,
                received_at TEXT NOT NULL,
                start_time TEXT DEFAULT '',
                finish_time TEXT DEFAULT '',
                elapsed_ms INTEGER DEFAULT NULL,
                penalty_sec INTEGER NOT NULL DEFAULT 0,
                score REAL DEFAULT NULL,
                status TEXT NOT NULL DEFAULT 'OK',
                judge_name TEXT DEFAULT '',
                source TEXT DEFAULT 'WEB_TIMING',
                raw_json TEXT NOT NULL,
                FOREIGN KEY(event_id) REFERENCES events(event_id) ON DELETE CASCADE,
                FOREIGN KEY(stage_id) REFERENCES event_stages(stage_id) ON DELETE CASCADE
            );
            """
        )
        # Migrations for users who already created a database with an older MVP version.
        existing_cols = {r[1] for r in db.execute("PRAGMA table_info(control_points)").fetchall()}
        for col, ddl in {
            "placement_accuracy_m": "ALTER TABLE control_points ADD COLUMN placement_accuracy_m REAL",
            "placed_at": "ALTER TABLE control_points ADD COLUMN placed_at TEXT DEFAULT ''",
            "placed_by_device": "ALTER TABLE control_points ADD COLUMN placed_by_device TEXT DEFAULT ''",
            "placement_source": "ALTER TABLE control_points ADD COLUMN placement_source TEXT DEFAULT ''",
        }.items():
            if col not in existing_cols:
                db.execute(ddl)

        participant_cols = {r[1] for r in db.execute("PRAGMA table_info(participants)").fetchall()}
        for col, ddl in {
            "organization": "ALTER TABLE participants ADD COLUMN organization TEXT DEFAULT ''",
            "qualification": "ALTER TABLE participants ADD COLUMN qualification TEXT DEFAULT ''",
            "team_number": "ALTER TABLE participants ADD COLUMN team_number TEXT DEFAULT ''",
            "birth_year": "ALTER TABLE participants ADD COLUMN birth_year TEXT DEFAULT ''",
            "chip_number": "ALTER TABLE participants ADD COLUMN chip_number TEXT DEFAULT ''",
            "wo_aux": "ALTER TABLE participants ADD COLUMN wo_aux TEXT DEFAULT ''",
            "territory": "ALTER TABLE participants ADD COLUMN territory TEXT DEFAULT ''",
            "actual_start_time": "ALTER TABLE participants ADD COLUMN actual_start_time TEXT DEFAULT ''",
            "participant_color": "ALTER TABLE participants ADD COLUMN participant_color TEXT DEFAULT ''",
        }.items():
            if col not in participant_cols:
                db.execute(ddl)

        event_cols = {r[1] for r in db.execute("PRAGMA table_info(events)").fetchall()}
        for col, ddl in {
            "organizer_id": "ALTER TABLE events ADD COLUMN organizer_id TEXT DEFAULT ''",
            "visibility": "ALTER TABLE events ADD COLUMN visibility TEXT DEFAULT 'PUBLIC'",
            "event_type": "ALTER TABLE events ADD COLUMN event_type TEXT DEFAULT 'Ориентирование'",
            "location": "ALTER TABLE events ADD COLUMN location TEXT DEFAULT ''",
            "start_date": "ALTER TABLE events ADD COLUMN start_date TEXT DEFAULT ''",
            "description": "ALTER TABLE events ADD COLUMN description TEXT DEFAULT ''",
        }.items():
            if col not in event_cols:
                db.execute(ddl)

        course_cols = {r[1] for r in db.execute("PRAGMA table_info(courses)").fetchall()}
        for col, ddl in {
            "session_id": "ALTER TABLE courses ADD COLUMN session_id TEXT DEFAULT ''",
            "session_name": "ALTER TABLE courses ADD COLUMN session_name TEXT DEFAULT ''",
            "session_date": "ALTER TABLE courses ADD COLUMN session_date TEXT DEFAULT ''",
            "session_time": "ALTER TABLE courses ADD COLUMN session_time TEXT DEFAULT ''",
            "session_order": "ALTER TABLE courses ADD COLUMN session_order INTEGER NOT NULL DEFAULT 0",
            "course_type": "ALTER TABLE courses ADD COLUMN course_type TEXT NOT NULL DEFAULT 'ORDERED'",
            "choice_mode": "ALTER TABLE courses ADD COLUMN choice_mode TEXT NOT NULL DEFAULT 'TARGET_COUNT'",
            "target_control_count": "ALTER TABLE courses ADD COLUMN target_control_count INTEGER DEFAULT NULL",
            "default_control_score": "ALTER TABLE courses ADD COLUMN default_control_score INTEGER NOT NULL DEFAULT 1",
            "late_penalty_per_started_minute": "ALTER TABLE courses ADD COLUMN late_penalty_per_started_minute INTEGER NOT NULL DEFAULT 0",
        }.items():
            if col not in course_cols:
                db.execute(ddl)

        course_control_cols = {r[1] for r in db.execute("PRAGMA table_info(course_controls)").fetchall()}
        if "score_points" not in course_control_cols:
            db.execute("ALTER TABLE course_controls ADD COLUMN score_points INTEGER DEFAULT NULL")

        stage_cols = {r[1] for r in db.execute("PRAGMA table_info(event_stages)").fetchall()}
        if "judge_token" not in stage_cols:
            db.execute("ALTER TABLE event_stages ADD COLUMN judge_token TEXT DEFAULT ''")
        for row in db.execute("SELECT stage_id FROM event_stages WHERE COALESCE(judge_token,'')=''").fetchall():
            db.execute("UPDATE event_stages SET judge_token=? WHERE stage_id=?", (new_id("judge"), row["stage_id"]))

        for table in ("organizer_sessions", "team_rep_sessions"):
            session_cols = {r[1] for r in db.execute(f"PRAGMA table_info({table})").fetchall()}
            if "csrf_token" not in session_cols:
                db.execute(f"ALTER TABLE {table} ADD COLUMN csrf_token TEXT DEFAULT ''")
            for row in db.execute(f"SELECT session_id FROM {table} WHERE COALESCE(csrf_token,'')='' ").fetchall():
                db.execute(
                    f"UPDATE {table} SET csrf_token=? WHERE session_id=?",
                    (secrets.token_urlsafe(32), row["session_id"]),
                )

        # Create the first confirmed administrator only from explicit credentials.
        # A predictable fallback account is equivalent to a public backdoor when the
        # server is accidentally exposed outside a trusted LAN.
        org_count = db.execute("SELECT COUNT(*) AS c FROM organizers").fetchone()["c"]
        if not org_count:
            email = os.environ.get("MOBILE_MARKING_ADMIN_EMAIL", "").strip()
            password = os.environ.get("MOBILE_MARKING_ADMIN_PASSWORD", "")
            if not email or not password:
                raise RuntimeError(
                    "Empty database requires MOBILE_MARKING_ADMIN_EMAIL and "
                    "MOBILE_MARKING_ADMIN_PASSWORD"
                )
            if len(password) < 12:
                raise RuntimeError("MOBILE_MARKING_ADMIN_PASSWORD must contain at least 12 characters")
            db.execute(
                """
                INSERT INTO organizers(organizer_id,email,password_hash,display_name,organization,is_confirmed,is_admin,created_at,confirmed_at)
                VALUES(?,?,?,?,?,1,1,?,?)
                """,
                (new_id("org"), email.lower().strip(), password_hash(password), "Главный администратор", "Мобильная отметка", utc_now(), utc_now()),
            )

        # Tracks table for O-GPS-style route recording and public replay pages.
        db.execute("""
            CREATE TABLE IF NOT EXISTS track_points (
                track_point_id TEXT PRIMARY KEY,
                event_id TEXT NOT NULL,
                participant_id TEXT NOT NULL,
                bib_number INTEGER,
                timestamp_device TEXT NOT NULL,
                received_at TEXT NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                accuracy_m REAL,
                speed_mps REAL,
                altitude_m REAL,
                time_source TEXT DEFAULT '',
                raw_json TEXT NOT NULL,
                FOREIGN KEY(event_id) REFERENCES events(event_id) ON DELETE CASCADE
            )
        """)


def row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {k: row[k] for k in row.keys()}


def rows_to_dicts(rows: Iterable[sqlite3.Row]) -> List[Dict[str, Any]]:
    return [row_to_dict(r) for r in rows]


def seconds_between(start_iso: str, finish_iso: str) -> Optional[int]:
    try:
        from datetime import datetime
        def parse(x: str):
            x = str(x).replace("Z", "+00:00")
            return datetime.fromisoformat(x)
        return max(0, int((parse(finish_iso) - parse(start_iso)).total_seconds()))
    except Exception:
        return None


def fmt_seconds(value: Optional[int]) -> str:
    if value is None:
        return "—"
    value = int(value)
    return f"{value // 3600:02d}:{(value % 3600) // 60:02d}:{value % 60:02d}"


def get_event(db: sqlite3.Connection, event_id: str) -> Optional[Dict[str, Any]]:
    row = db.execute("SELECT * FROM events WHERE event_id=?", (event_id,)).fetchone()
    return row_to_dict(row) if row else None


def require_event_token(db: sqlite3.Connection, event_id: str, token: str) -> Dict[str, Any]:
    event = get_event(db, event_id)
    if not event:
        raise HttpError(404, "EVENT_NOT_FOUND", "Соревнование не найдено")
    if token != event["event_token"]:
        raise HttpError(403, "BAD_EVENT_TOKEN", "Неверный токен соревнования")
    return event


def get_course(db: sqlite3.Connection, event_id: str, course_id: str) -> Optional[Dict[str, Any]]:
    if not course_id:
        return None
    row = db.execute("SELECT * FROM courses WHERE event_id=? AND course_id=?", (event_id, course_id)).fetchone()
    return row_to_dict(row) if row else None


def get_course_controls(db: sqlite3.Connection, event_id: str, course_id: str) -> List[Dict[str, Any]]:
    if not course_id:
        return []
    rows = db.execute(
        """
        SELECT cc.*, cp.cp_name, cp.lat, cp.lon, cp.radius_m
        FROM course_controls cc
        LEFT JOIN control_points cp ON cp.event_id=cc.event_id AND cp.cp_id=cc.cp_id
        WHERE cc.event_id=? AND cc.course_id=?
        ORDER BY cc.sequence
        """,
        (event_id, course_id),
    ).fetchall()
    return rows_to_dicts(rows)


def get_course_bundle(db: sqlite3.Connection, event_id: str, course_id: str) -> Dict[str, Any]:
    course = get_course(db, event_id, course_id)
    return {
        "course": course,
        "course_controls": get_course_controls(db, event_id, course_id) if course else [],
    }


def choice_course_result(
    db: sqlite3.Connection,
    event: Dict[str, Any],
    participant: Dict[str, Any],
    course: Dict[str, Any],
) -> Dict[str, Any]:
    """Calculate rogaining/score-style result using unique, non-finish controls."""
    controls = get_course_controls(db, event["event_id"], course["course_id"])
    scoring = {
        str(c["cp_id"]): int(c.get("score_points") if c.get("score_points") is not None else course.get("default_control_score") or 1)
        for c in controls
        if not int(c.get("is_finish") or 0)
    }
    rows = db.execute(
        """
        SELECT cp_id, MIN(timestamp_device) AS timestamp_device
        FROM marks
        WHERE event_id=? AND participant_id=? AND COALESCE(status,'')<>'REJECTED'
        GROUP BY cp_id
        """,
        (event["event_id"], participant["participant_id"]),
    ).fetchall()
    collected = [str(r["cp_id"]) for r in rows if str(r["cp_id"]) in scoring]
    raw_score = sum(scoring[cp_id] for cp_id in collected)
    mode = str(course.get("choice_mode") or "TARGET_COUNT").upper()
    required = int(course.get("target_control_count") or 0) if mode == "TARGET_COUNT" else len(scoring)
    requirement_met = len(collected) >= required if required > 0 else False
    elapsed = participant.get("result_seconds")
    limit = course.get("max_course_time_sec")
    if limit in (None, ""):
        limit = event.get("max_course_time_sec")
    late_seconds = max(0, int(elapsed) - int(limit or 0)) if elapsed is not None and int(limit or 0) > 0 else 0
    late_minutes = int(math.ceil(late_seconds / 60.0)) if late_seconds else 0
    penalty = late_minutes * int(course.get("late_penalty_per_started_minute") or 0)
    return {
        "course_type": "CHOICE",
        "choice_mode": mode,
        "required_controls_count": required,
        "collected_controls_count": len(collected),
        "collected_control_ids": collected,
        "raw_score": raw_score,
        "late_seconds": late_seconds,
        "late_started_minutes": late_minutes,
        "penalty_points": penalty,
        "score": raw_score - penalty,
        "requirement_met": requirement_met,
    }


class HttpError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def to_float(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        return float(str(value).replace(",", "."))
    except Exception:
        return None


def to_int(value: Any, default: int = 0) -> int:
    try:
        if value in (None, ""):
            return default
        return int(value)
    except Exception:
        return default


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def normalize_event_type(value: Any) -> str:
    value = str(value or "").strip()
    return value if value in EVENT_TYPE_CHOICES else "Ориентирование"


def event_type_select_html(name: str = "event_type", selected: Any = "", include_all: bool = False) -> str:
    selected = str(selected or "")
    items = []
    if include_all:
        items.append(f"<option value='' {'selected' if not selected else ''}>Все типы</option>")
    for t in EVENT_TYPE_CHOICES:
        items.append(f"<option value='{esc(t)}' {'selected' if selected == t else ''}>{esc(t)}</option>")
    return f"<select name='{esc(name)}'>" + "".join(items) + "</select>"


def normalize_hex_color(value: Any) -> str:
    v = str(value or "").strip()
    if not v:
        return ""
    if not v.startswith("#"):
        v = "#" + v
    if re.fullmatch(r"#[0-9a-fA-F]{6}", v):
        return v.upper()
    return ""


def slugify_id(value: Any, fallback: str = "item") -> str:
    value = str(value or "").strip().lower()
    # Small transliteration for common Russian names in course/session IDs.
    table = str.maketrans({
        "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh", "з": "z",
        "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
        "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sch",
        "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    })
    value = value.translate(table)
    value = re.sub(r"[^a-z0-9]+", "_", value)
    value = re.sub(r"_+", "_", value).strip("_")
    return value or fallback

def fmt_float(value: Any, digits: int = 1) -> str:
    if value in (None, ""):
        return ""
    try:
        return f"{float(value):.{digits}f}"
    except Exception:
        return str(value)


def get_lan_ip() -> str:
    """Best-effort LAN IPv4 auto-detection for Windows/Linux/macOS.

    UDP connect does not send packets; it only asks the OS which local address
    would be used for outbound traffic. This usually returns Wi-Fi/LAN IP like
    192.168.x.x.
    """
    manual = os.environ.get("MOBILE_MARKING_LAN_IP", "").strip()
    if manual:
        return manual

    candidates: List[str] = []

    for target in [("8.8.8.8", 80), ("1.1.1.1", 80), ("192.168.1.1", 80)]:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(0.2)
            sock.connect(target)
            ip = sock.getsockname()[0]
            sock.close()
            if ip and not ip.startswith("127.") and ip != "0.0.0.0":
                candidates.append(ip)
        except Exception:
            try:
                sock.close()
            except Exception:
                pass

    try:
        host = socket.gethostname()
        for ip in socket.gethostbyname_ex(host)[2]:
            if ip and not ip.startswith("127.") and ip != "0.0.0.0":
                candidates.append(ip)
    except Exception:
        pass

    # Prefer common private LAN ranges.
    for ip in candidates:
        if ip.startswith("192.168.") or ip.startswith("10.") or ip.startswith("172."):
            return ip
    if candidates:
        return candidates[0]
    return "127.0.0.1"

def validate_mark(db: sqlite3.Connection, event: Dict[str, Any], mark: Dict[str, Any]) -> Tuple[str, List[str], Optional[float]]:
    flags: List[str] = []
    cp_id = str(mark.get("cp_id", ""))
    participant_id = str(mark.get("participant_id", ""))
    timestamp_device = str(mark.get("timestamp_device", ""))

    cp_row = db.execute(
        "SELECT * FROM control_points WHERE event_id=? AND cp_id=?",
        (event["event_id"], cp_id),
    ).fetchone()
    cp = row_to_dict(cp_row) if cp_row else None

    device_lat = to_float(mark.get("device_lat"))
    device_lon = to_float(mark.get("device_lon"))
    accuracy = to_float(mark.get("device_accuracy_m"))
    cp_lat_from_tag = to_float(mark.get("cp_lat_from_tag"))
    cp_lon_from_tag = to_float(mark.get("cp_lon_from_tag"))

    check_lat = cp_lat_from_tag
    check_lon = cp_lon_from_tag
    radius = to_float(mark.get("cp_radius_from_tag")) or 35.0

    if cp:
        if cp.get("lat") is not None and cp.get("lon") is not None:
            db_dist = haversine_m(cp_lat_from_tag, cp_lon_from_tag, cp.get("lat"), cp.get("lon"))
            if db_dist is not None and db_dist > max(10.0, float(cp.get("radius_m") or 35.0)):
                flags.append("CP_COORDINATES_MISMATCH")
            check_lat = float(cp.get("lat"))
            check_lon = float(cp.get("lon"))
            radius = float(cp.get("radius_m") or radius)
        else:
            flags.append("CP_NOT_PLACED")
    else:
        flags.append("CP_NOT_IN_DATABASE")

    distance = haversine_m(device_lat, device_lon, check_lat, check_lon)
    if distance is None:
        flags.append("NO_GEO_DATA")
    elif distance > radius:
        flags.append("GEO_DISTANCE_TOO_BIG")

    if accuracy is None:
        flags.append("NO_GPS_ACCURACY")
    elif accuracy > float(event["max_gps_accuracy_m"]):
        flags.append("GPS_ACCURACY_LOW")

    participant_row = db.execute("SELECT * FROM participants WHERE participant_id=?", (participant_id,)).fetchone()
    participant = row_to_dict(participant_row) if participant_row else None
    course_id = str(mark.get("course_id") or (participant.get("course_id") if participant else "") or "")
    course = get_course(db, event["event_id"], course_id) if course_id else None
    course_controls = get_course_controls(db, event["event_id"], course_id) if course else []
    current_course_control: Optional[Dict[str, Any]] = None

    if course_controls:
        is_choice_course = str((course or {}).get("course_type") or "ORDERED").upper() == "CHOICE"
        for c in course_controls:
            if str(c.get("cp_id")) == cp_id:
                current_course_control = c
                break
        if current_course_control is None:
            flags.append("CP_NOT_IN_COURSE")
        else:
            seq = int(current_course_control.get("sequence") or 0)
            already = db.execute(
                """
                SELECT 1 FROM marks
                WHERE event_id=? AND participant_id=? AND cp_id=? AND mark_id<>?
                LIMIT 1
                """,
                (event["event_id"], participant_id, cp_id, str(mark.get("mark_id") or "")),
            ).fetchone()
            if already:
                flags.append("DUPLICATE_MARK")

            prev_course_mark = db.execute(
                """
                SELECT cc.sequence, m.cp_id, m.timestamp_device
                FROM marks m
                JOIN course_controls cc
                  ON cc.event_id=m.event_id AND cc.course_id=? AND cc.cp_id=m.cp_id
                WHERE m.event_id=? AND m.participant_id=? AND m.timestamp_device < ?
                ORDER BY m.timestamp_device DESC
                LIMIT 1
                """,
                (course_id, event["event_id"], participant_id, timestamp_device),
            ).fetchone()
            if not already and not is_choice_course:
                if prev_course_mark is None:
                    if seq != 1:
                        flags.append("CP_ORDER_WRONG")
                else:
                    prev_seq = int(prev_course_mark["sequence"] or 0)
                    if seq == prev_seq:
                        flags.append("DUPLICATE_MARK")
                    elif seq != prev_seq + 1:
                        flags.append("CP_ORDER_WRONG")

            if int(current_course_control.get("is_finish") or 0) == 1:
                flags.append("FINISH_MARK")

    # Time and unchanged-location checks are based on the previous mark, independent of course.
    prev = db.execute(
        """
        SELECT * FROM marks
        WHERE event_id=? AND participant_id=? AND timestamp_device < ?
        ORDER BY timestamp_device DESC LIMIT 1
        """,
        (event["event_id"], participant_id, timestamp_device),
    ).fetchone()
    if prev:
        prev_dt = parse_iso(prev["timestamp_device"])
        cur_dt = parse_iso(timestamp_device)
        if prev_dt and cur_dt:
            delta_sec = (cur_dt - prev_dt).total_seconds()
            if delta_sec >= 0 and delta_sec < int(event["min_mark_interval_sec"]):
                flags.append("TIME_BETWEEN_CP_TOO_SHORT")
            min_sec = None
            if current_course_control and current_course_control.get("min_time_from_previous_sec") is not None:
                min_sec = int(current_course_control["min_time_from_previous_sec"])
            elif cp and cp.get("min_time_from_previous_sec") is not None:
                min_sec = int(cp["min_time_from_previous_sec"])
            if min_sec is not None and delta_sec < min_sec:
                flags.append("TIME_BETWEEN_CP_TOO_SHORT")

        move_dist = haversine_m(prev["device_lat"], prev["device_lon"], device_lat, device_lon)
        if move_dist is not None and prev["cp_id"] != cp_id and move_dist < 8:
            flags.append("DEVICE_LOCATION_NOT_CHANGED")

    mark_time = parse_iso(timestamp_device)
    start_time = None
    if participant:
        if event["start_mode"] == "PROTOCOL_START" and participant.get("planned_start_time"):
            start_time = parse_iso(participant["planned_start_time"])
        elif mark.get("start_time"):
            start_time = parse_iso(str(mark.get("start_time")))

        course_max_sec = None
        if course and course.get("max_course_time_sec") not in (None, ""):
            course_max_sec = int(course["max_course_time_sec"])
        max_course_time_sec = course_max_sec if course_max_sec is not None else int(event["max_course_time_sec"])
        if start_time and mark_time:
            elapsed = (mark_time - start_time).total_seconds()
            if elapsed > max_course_time_sec:
                flags.append("LATE_MARK")

    if str(mark.get("mark_type", "")).upper() == "QR":
        flags.append("QR_USED")

    if cp_id == event["finish_cp_id"] or (course and course.get("finish_cp_id") and cp_id == course.get("finish_cp_id")) or (cp and int(cp.get("is_finish") or 0) == 1):
        if "FINISH_MARK" not in flags:
            flags.append("FINISH_MARK")

    flags_unique = []
    for f in flags:
        if f not in flags_unique:
            flags_unique.append(f)

    non_warning_flags = [f for f in flags_unique if f not in ("QR_USED", "FINISH_MARK")]
    status = "OK" if not non_warning_flags else "CHECK_REQUIRED"
    return status, flags_unique, distance


class Handler(BaseHTTPRequestHandler):
    server_version = "MobileMarking/1.0"
    def setup(self) -> None:
        super().setup()
        self.request.settimeout(30)

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def write_body(self, body: bytes) -> bool:
        try:
            self.wfile.write(body)
            return True
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError) as exc:
            self.log_message("client disconnected before response body: %s", exc)
            return False

    def send_json(self, data: Any, status: int = 200) -> None:
        body = json_dumps(data)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.write_body(body)

    def strip_accidental_visible_css(self, text: str) -> str:
        # Safety net: old builds could accidentally inject mobile CSS as visible text
        # at the top of HTML pages. Strip it before response.
        try:
            if "@media(max-width:760px)" not in text:
                return text
            return re.sub(
                r"@media\(max-width:760px\)\{\s*body\{font-size:15px\}.*?h2\{font-size:20px!important\}\s*\}\s*",
                "",
                text,
                flags=re.S,
            )
        except Exception:
            return text

    def send_text(self, text: str, status: int = 200, content_type: str = "text/plain; charset=utf-8") -> None:
        if "text/html" in content_type:
            text = self.strip_accidental_visible_css(text)
            csrf_token = self.request_csrf_token()
            if csrf_token:
                hidden = f"<input type='hidden' name='csrf_token' value='{esc(csrf_token)}'>"
                text = re.sub(
                    r"(<form\b(?=[^>]*\bmethod\s*=\s*(['\"])post\2)[^>]*>)",
                    lambda match: match.group(1) + hidden,
                    text,
                    flags=re.I,
                )
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.write_body(body)

    def send_file(self, file_path: str, content_type: str) -> None:
        with open(file_path, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache" if file_path.endswith(".html") else "public, max-age=3600")
        self.end_headers()
        self.write_body(body)

    def serve_android_apk(self, path: str) -> bool:
        apk_map = {
            "/download/android/participant.apk": ("participant-android.apk", "mobile-marking-participant.apk", "приложение участника"),
            "/download/android/judge.apk": ("judge-android.apk", "mobile-marking-judge.apk", "приложение постановщика КП"),
        }
        item = apk_map.get(path)
        if not item:
            return False
        filename, download_name, app_title = item
        apk_path = os.path.join(os.path.dirname(__file__), "downloads", filename)
        if not os.path.exists(apk_path):
            html_doc = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>APK не загружен</title>{self.site_css()}</head><body><main class='site'><header class='topbar'><a class='brand' href='/'>Мобильная отметка</a><nav class='nav'><a class='button' href='/admin'>Панель организатора</a></nav></header><section class='panel'><h1>APK ещё не загружен на сервер</h1><p class='muted'>Нужно собрать {esc(app_title)} в Android Studio и загрузить файл на VPS:</p><pre>/opt/sportorg-mobile-marking/backend/downloads/{esc(filename)}</pre><p>После этого ссылка скачивания заработает автоматически.</p></section></main></body></html>"""
            self.send_text(html_doc, 404, "text/html; charset=utf-8")
            return True
        with open(apk_path, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.android.package-archive")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Disposition", f"attachment; filename=\"{download_name}\"")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.write_body(body)
        return True

    def serve_participant_pwa(self, path: str) -> bool:
        base_dir = os.path.join(os.path.dirname(__file__), "web-participant")
        mapping = {
            "/participant": ("index.html", "text/html; charset=utf-8"),
            "/participant/": ("index.html", "text/html; charset=utf-8"),
            "/participant/index.html": ("index.html", "text/html; charset=utf-8"),
            "/participant/app.js": ("app.js", "application/javascript; charset=utf-8"),
            "/participant/styles.css": ("styles.css", "text/css; charset=utf-8"),
            "/participant/ux.css": ("ux.css", "text/css; charset=utf-8"),
            "/participant/sw.js": ("sw.js", "application/javascript; charset=utf-8"),
            "/participant/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json; charset=utf-8"),
        }
        item = mapping.get(path)
        if not item:
            return False
        filename, content_type = item
        file_path = os.path.join(base_dir, filename)
        if not os.path.exists(file_path):
            return False
        self.send_file(file_path, content_type)
        return True

    def redirect(self, location: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()

    def body_bytes(self) -> bytes:
        length = int(self.headers.get("Content-Length", "0"))
        return self.rfile.read(length) if length else b""

    def read_json(self) -> Dict[str, Any]:
        raw = self.body_bytes().decode("utf-8") if self.headers.get("Content-Length") else "{}"
        try:
            data = json.loads(raw or "{}")
            if not isinstance(data, dict):
                raise ValueError("JSON must be object")
            return data
        except Exception as exc:
            raise HttpError(400, "BAD_JSON", f"Некорректный JSON: {exc}")

    def read_form(self) -> Dict[str, str]:
        content_type = self.headers.get("Content-Type", "")
        raw_bytes = self.body_bytes() if self.headers.get("Content-Length") else b""
        if content_type.startswith("multipart/form-data"):
            return self.parse_multipart_form(raw_bytes, content_type)
        raw = raw_bytes.decode("utf-8", errors="replace")
        parsed = urllib.parse.parse_qs(raw, keep_blank_values=True)
        return {k: v[-1] if v else "" for k, v in parsed.items()}


    def cookie_value(self, name: str) -> str:
        raw = self.headers.get("Cookie", "")
        for part in raw.split(";"):
            if "=" not in part:
                continue
            k, v = part.strip().split("=", 1)
            if k == name:
                return urllib.parse.unquote(v)
        return ""

    def request_csrf_token(self) -> str:
        candidates = (
            ("mm_session", "organizer_sessions"),
            ("mm_team_session", "team_rep_sessions"),
        )
        with connect() as db:
            for cookie_name, table in candidates:
                session_id = self.cookie_value(cookie_name)
                if not session_id:
                    continue
                row = db.execute(
                    f"SELECT csrf_token FROM {table} WHERE session_id=? AND expires_at>?",
                    (session_id, utc_now()),
                ).fetchone()
                if row:
                    return str(row["csrf_token"] or "")
        return ""

    def require_csrf(self, db: sqlite3.Connection, form: Dict[str, str], team: bool = False) -> None:
        cookie_name = "mm_team_session" if team else "mm_session"
        table = "team_rep_sessions" if team else "organizer_sessions"
        session_id = self.cookie_value(cookie_name)
        provided = str(form.get("csrf_token") or "")
        row = db.execute(
            f"SELECT csrf_token FROM {table} WHERE session_id=? AND expires_at>?",
            (session_id, utc_now()),
        ).fetchone()
        expected = str(row["csrf_token"] or "") if row else ""
        if not expected or not provided or not secrets.compare_digest(provided, expected):
            raise HttpError(403, "BAD_CSRF_TOKEN", "Форма устарела или отправлена с другого сайта")

    def current_organizer(self, db: sqlite3.Connection) -> Optional[Dict[str, Any]]:
        sid = self.cookie_value("mm_session")
        if not sid:
            return None
        row = db.execute(
            """
            SELECT o.* FROM organizer_sessions s
            JOIN organizers o ON o.organizer_id=s.organizer_id
            WHERE s.session_id=? AND s.expires_at>? AND o.is_confirmed=1
            """,
            (sid, utc_now()),
        ).fetchone()
        return row_to_dict(row) if row else None

    def require_organizer(self, db: sqlite3.Connection) -> Dict[str, Any]:
        org = self.current_organizer(db)
        if not org:
            raise HttpError(401, "LOGIN_REQUIRED", "Нужно войти как подтверждённый организатор")
        return org

    def current_mobile_organizer(self, db: sqlite3.Connection, token: str) -> Optional[Dict[str, Any]]:
        token = str(token or "").strip()
        if not token:
            return None
        row = db.execute(
            """
            SELECT o.* FROM organizer_mobile_tokens t
            JOIN organizers o ON o.organizer_id=t.organizer_id
            WHERE t.token=? AND t.expires_at>? AND o.is_confirmed=1
            """,
            (token, utc_now()),
        ).fetchone()
        return row_to_dict(row) if row else None

    def require_mobile_organizer(self, db: sqlite3.Connection, token: str) -> Dict[str, Any]:
        org = self.current_mobile_organizer(db, token)
        if not org:
            raise HttpError(401, "MOBILE_LOGIN_REQUIRED", "Нужно войти как организатор в приложении")
        return org

    def organizer_mobile_login(self, db: sqlite3.Connection, data: Dict[str, Any]) -> Dict[str, Any]:
        email = str(data.get("email") or "").lower().strip()
        password = str(data.get("password") or "")
        row = db.execute("SELECT * FROM organizers WHERE email=?", (email,)).fetchone()
        if not row or not verify_password(password, row["password_hash"]):
            raise HttpError(401, "BAD_LOGIN", "Неверный email или пароль")
        if not row["is_confirmed"]:
            raise HttpError(403, "ORGANIZER_NOT_CONFIRMED", "Организатор ещё не подтверждён")
        token = secrets.token_urlsafe(32)
        db.execute(
            "INSERT INTO organizer_mobile_tokens(token,organizer_id,created_at,expires_at,device_name,user_agent) VALUES(?,?,?,?,?,?)",
            (
                token,
                row["organizer_id"],
                utc_now(),
                session_expiry(),
                str(data.get("device_name") or ""),
                self.headers.get("User-Agent", ""),
            ),
        )
        org = row_to_dict(row)
        org.pop("password_hash", None)
        return {"ok": True, "organizer_token": token, "organizer": org, "events": self.organizer_mobile_events(db, org)}

    def organizer_mobile_events(self, db: sqlite3.Connection, org: Dict[str, Any]) -> List[Dict[str, Any]]:
        if org.get("is_admin"):
            rows = db.execute("SELECT * FROM events ORDER BY created_at DESC LIMIT 200").fetchall()
        else:
            rows = db.execute("SELECT * FROM events WHERE organizer_id=? OR COALESCE(organizer_id,'')='' ORDER BY created_at DESC LIMIT 200", (org["organizer_id"],)).fetchall()
        items = []
        for r in rows:
            e = row_to_dict(r)
            items.append({
                "event_id": e.get("event_id"),
                "event_name": e.get("event_name"),
                "start_date": e.get("start_date"),
                "location": e.get("location"),
                "event_token": e.get("event_token"),
                "server_url": mobile_server_url(""),
                "connect_url": f"{mobile_server_url('')}/organizer-app/connect?event_id={urllib.parse.quote(str(e.get('event_id') or ''))}&token={urllib.parse.quote(str(e.get('event_token') or ''))}",
            })
        return items

    def organizer_mobile_set_participant_status(self, db: sqlite3.Connection, org: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
        event_id = str(data.get("event_id") or "")
        participant_id = str(data.get("participant_id") or "")
        status = str(data.get("status") or "").upper()
        allowed = {"REGISTERED", "ON_COURSE", "FINISHED", "DNF", "DSQ", "BLOCKED"}
        if status not in allowed:
            raise HttpError(400, "BAD_STATUS", "Недопустимый статус участника")
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Событие не найдено")
        if not self.event_belongs_to_organizer(event, org):
            raise HttpError(403, "FORBIDDEN", "Нет доступа к событию")
        participant = db.execute(
            "SELECT * FROM participants WHERE event_id=? AND participant_id=?",
            (event_id, participant_id),
        ).fetchone()
        if not participant:
            raise HttpError(404, "PARTICIPANT_NOT_FOUND", "Участник не найден")
        if status == "ON_COURSE":
            db.execute(
                "UPDATE participants SET status=?,actual_start_time=COALESCE(NULLIF(actual_start_time,''),?) WHERE event_id=? AND participant_id=?",
                (status, utc_now(), event_id, participant_id),
            )
        else:
            db.execute(
                "UPDATE participants SET status=? WHERE event_id=? AND participant_id=?",
                (status, event_id, participant_id),
            )
        db.execute(
            "UPDATE team_entries SET status=? WHERE event_id=? AND participant_id=?",
            (status, event_id, participant_id),
        )
        updated = db.execute(
            "SELECT * FROM participants WHERE event_id=? AND participant_id=?",
            (event_id, participant_id),
        ).fetchone()
        return row_to_dict(updated)

    def organizer_mobile_set_participant_start_time(self, db: sqlite3.Connection, org: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
        event_id = str(data.get("event_id") or "")
        participant_id = str(data.get("participant_id") or "")
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Событие не найдено")
        if not self.event_belongs_to_organizer(event, org):
            raise HttpError(403, "FORBIDDEN", "Нет доступа к событию")
        participant = db.execute(
            "SELECT * FROM participants WHERE event_id=? AND participant_id=?",
            (event_id, participant_id),
        ).fetchone()
        if not participant:
            raise HttpError(404, "PARTICIPANT_NOT_FOUND", "Участник не найден")
        parsed_start = parse_iso(str(data.get("start_time") or ""))
        if not parsed_start:
            raise HttpError(400, "BAD_START_TIME", "Укажите корректное время старта")
        start_time = parsed_start.isoformat()
        db.execute(
            """
            UPDATE participants
            SET actual_start_time=?,
                status=CASE WHEN COALESCE(status,'') IN ('REGISTERED','PRE_REGISTERED','') THEN 'ON_COURSE' ELSE status END
            WHERE event_id=? AND participant_id=?
            """,
            (start_time, event_id, participant_id),
        )
        updated = db.execute(
            "SELECT * FROM participants WHERE event_id=? AND participant_id=?",
            (event_id, participant_id),
        ).fetchone()
        db.execute(
            "UPDATE team_entries SET status=? WHERE event_id=? AND participant_id=?",
            (updated["status"], event_id, participant_id),
        )
        return row_to_dict(updated)

    def organizer_mobile_save_participant(self, db: sqlite3.Connection, org: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
        event_id = str(data.get("event_id") or "")
        self.organizer_mobile_owned_event(db, org, event_id)
        first_name = str(data.get("first_name") or "").strip()
        last_name = str(data.get("last_name") or "").strip()
        if not first_name or not last_name:
            raise HttpError(400, "NAME_REQUIRED", "Укажите фамилию и имя участника")
        course_id = str(data.get("course_id") or "").strip()
        if course_id and not get_course(db, event_id, course_id):
            raise HttpError(400, "COURSE_NOT_FOUND", "Выбранная дистанция не найдена")
        participant_id = str(data.get("participant_id") or "").strip()
        bib_value = data.get("bib_number")
        bib = to_int(bib_value, 0) if bib_value not in (None, "") else 0
        if bib < 0:
            raise HttpError(400, "BAD_BIB", "Нагрудный номер должен быть больше нуля")
        if participant_id:
            current = db.execute("SELECT * FROM participants WHERE event_id=? AND participant_id=?", (event_id, participant_id)).fetchone()
            if not current:
                raise HttpError(404, "PARTICIPANT_NOT_FOUND", "Участник не найден")
            if bib == 0:
                bib = int(current["bib_number"])
            duplicate = db.execute("SELECT 1 FROM participants WHERE event_id=? AND bib_number=? AND participant_id!=?", (event_id, bib, participant_id)).fetchone()
            if duplicate:
                raise HttpError(409, "BIB_EXISTS", "Этот стартовый номер уже занят")
            db.execute(
                """
                UPDATE participants SET bib_number=?,last_name=?,first_name=?,middle_name=?,group_name=?,organization=?,course_id=?,birth_year=?,gender=?,chip_number=?,qualification=?
                WHERE event_id=? AND participant_id=?
                """,
                (bib, last_name, first_name, str(data.get("middle_name") or "").strip(),
                 str(data.get("group_name") or "").strip(), str(data.get("organization") or "").strip(), course_id,
                 str(data.get("birth_year") or "").strip(), str(data.get("gender") or "").strip(),
                 str(data.get("chip_number") or "").strip(), str(data.get("qualification") or "").strip(), event_id, participant_id),
            )
        else:
            if bib and db.execute("SELECT 1 FROM participants WHERE event_id=? AND bib_number=?", (event_id, bib)).fetchone():
                raise HttpError(409, "BIB_EXISTS", "Этот стартовый номер уже занят")
            data["registration_type"] = "ORGANIZER_IOS"
            data["status"] = "REGISTERED"
            participant = self.upsert_participant(db, event_id, data, allow_existing=False)
            participant_id = str(participant["participant_id"])
        return row_to_dict(db.execute("SELECT * FROM participants WHERE event_id=? AND participant_id=?", (event_id, participant_id)).fetchone())

    def organizer_mobile_import_participants(self, db: sqlite3.Connection, org: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
        event_id = str(data.get("event_id") or "")
        self.organizer_mobile_owned_event(db, org, event_id)
        items = data.get("participants") or []
        if not isinstance(items, list) or not items:
            raise HttpError(400, "PARTICIPANTS_REQUIRED", "В файле нет участников")
        if len(items) > 5000:
            raise HttpError(400, "TOO_MANY_PARTICIPANTS", "За один раз можно импортировать не более 5000 участников")
        created = updated = 0
        for index, raw in enumerate(items, start=2):
            if not isinstance(raw, dict):
                raise HttpError(400, "BAD_IMPORT_ROW", f"Строка {index}: некорректные данные")
            item = dict(raw)
            bib = to_int(item.get("bib_number"), 0) if item.get("bib_number") not in (None, "") else 0
            existing = db.execute("SELECT * FROM participants WHERE event_id=? AND bib_number=?", (event_id, bib)).fetchone() if bib > 0 else None
            if existing:
                item["participant_id"] = existing["participant_id"]
                updated += 1
            else:
                created += 1
            group_name = str(item.get("group_name") or "").strip()
            course_id = str(item.get("course_id") or "").strip()
            if not course_id:
                course_id = self.resolve_participant_course(db, event_id, group_name, "")
                if not course_id and existing:
                    course_id = str(existing["course_id"] or "")
                item["course_id"] = course_id
            try:
                self.organizer_mobile_save_participant(db, org, {"event_id": event_id, **item})
            except HttpError as exc:
                raise HttpError(exc.status, exc.code, f"Строка {index}: {exc.message}") from exc
        return {"created": created, "updated": updated, "total": len(items)}

    def organizer_mobile_set_group_course(self, db: sqlite3.Connection, org: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
        event_id = str(data.get("event_id") or "")
        self.organizer_mobile_owned_event(db, org, event_id)
        group_name = str(data.get("group_name") or "").strip()
        course_id = str(data.get("course_id") or "").strip()
        if not group_name:
            raise HttpError(400, "GROUP_REQUIRED", "Укажите название группы")
        if course_id and not get_course(db, event_id, course_id):
            raise HttpError(400, "COURSE_NOT_FOUND", "Выбранная дистанция не найдена")
        self.upsert_group_course_setting(db, event_id, group_name, course_id, apply_existing=True)
        count = db.execute("SELECT COUNT(*) AS c FROM participants WHERE event_id=? AND group_name=?", (event_id, group_name)).fetchone()["c"]
        setting = db.execute("SELECT * FROM group_course_settings WHERE event_id=? AND group_name=?", (event_id, group_name)).fetchone()
        return {"setting": row_to_dict(setting), "updated_participants": int(count or 0)}

    def organizer_mobile_generate_start_protocol(self, db: sqlite3.Connection, org: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
        event_id = str(data.get("event_id") or "")
        self.organizer_mobile_owned_event(db, org, event_id)
        participant_ids = data.get("participant_ids") or []
        if not isinstance(participant_ids, list) or not participant_ids:
            raise HttpError(400, "PARTICIPANTS_REQUIRED", "Не выбраны участники для протокола")
        participant_ids = [str(value or "").strip() for value in participant_ids]
        if any(not value for value in participant_ids) or len(set(participant_ids)) != len(participant_ids):
            raise HttpError(400, "BAD_PARTICIPANTS", "Список участников содержит пустые или повторяющиеся значения")
        start_at = parse_iso(str(data.get("start_at") or ""))
        if not start_at:
            raise HttpError(400, "BAD_START_TIME", "Некорректное время первого старта")
        interval_seconds = to_int(data.get("interval_seconds"), 0)
        if interval_seconds < 10 or interval_seconds > 3600:
            raise HttpError(400, "BAD_INTERVAL", "Интервал должен быть от 10 секунд до 60 минут")
        for participant_id in participant_ids:
            row = db.execute("SELECT actual_start_time FROM participants WHERE event_id=? AND participant_id=?", (event_id, participant_id)).fetchone()
            if not row:
                raise HttpError(400, "PARTICIPANT_NOT_FOUND", "Один из участников не найден в событии")
            if str(row["actual_start_time"] or ""):
                raise HttpError(409, "PARTICIPANT_ALREADY_STARTED", "В протокол попал уже стартовавший участник")
        for index, participant_id in enumerate(participant_ids):
            planned = start_at + dt.timedelta(seconds=index * interval_seconds)
            db.execute(
                "UPDATE participants SET planned_start_time=? WHERE event_id=? AND participant_id=?",
                (planned.isoformat(), event_id, participant_id),
            )
        db.execute("UPDATE events SET start_mode='PROTOCOL_START' WHERE event_id=?", (event_id,))
        return {"updated": len(participant_ids), "first_start": start_at.isoformat(), "last_start": (start_at + dt.timedelta(seconds=(len(participant_ids) - 1) * interval_seconds)).isoformat()}

    def organizer_mobile_issue_marks(self, db: sqlite3.Connection, org: Dict[str, Any], event_id: str) -> List[Dict[str, Any]]:
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Событие не найдено")
        if not self.event_belongs_to_organizer(event, org):
            raise HttpError(403, "FORBIDDEN", "Нет доступа к событию")
        rows = db.execute(
            """
            SELECT m.mark_id,m.event_id,m.participant_id,m.bib_number,m.cp_id,m.mark_type,m.timestamp_device,
                   m.device_accuracy_m,m.distance_to_cp_m,m.status,m.flags_json,
                   p.last_name,p.first_name,p.middle_name,p.group_name,p.course_id
            FROM marks m LEFT JOIN participants p
              ON p.event_id=m.event_id AND p.participant_id=m.participant_id
            WHERE m.event_id=? AND m.status!='OK'
            ORDER BY m.received_at DESC LIMIT 500
            """,
            (event_id,),
        ).fetchall()
        return rows_to_dicts(rows)

    def organizer_mobile_participant_marks(
        self, db: sqlite3.Connection, org: Dict[str, Any], event_id: str, participant_id: str
    ) -> List[Dict[str, Any]]:
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Событие не найдено")
        if not self.event_belongs_to_organizer(event, org):
            raise HttpError(403, "FORBIDDEN", "Нет доступа к событию")
        participant = db.execute(
            "SELECT 1 FROM participants WHERE event_id=? AND participant_id=?",
            (event_id, participant_id),
        ).fetchone()
        if not participant:
            raise HttpError(404, "PARTICIPANT_NOT_FOUND", "Участник не найден")
        rows = db.execute(
            """
            SELECT m.mark_id,m.event_id,m.participant_id,m.bib_number,m.cp_id,m.mark_type,m.timestamp_device,
                   m.device_accuracy_m,m.distance_to_cp_m,m.status,m.flags_json,
                   p.last_name,p.first_name,p.middle_name,p.group_name,p.course_id
            FROM marks m JOIN participants p
              ON p.event_id=m.event_id AND p.participant_id=m.participant_id
            WHERE m.event_id=? AND m.participant_id=?
            ORDER BY m.timestamp_device,m.received_at,m.mark_id
            """,
            (event_id, participant_id),
        ).fetchall()
        return rows_to_dicts(rows)

    def organizer_mobile_accept_mark(self, db: sqlite3.Connection, org: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
        event_id = str(data.get("event_id") or "")
        mark_id = str(data.get("mark_id") or "")
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Событие не найдено")
        if not self.event_belongs_to_organizer(event, org):
            raise HttpError(403, "FORBIDDEN", "Нет доступа к событию")
        mark = db.execute("SELECT * FROM marks WHERE event_id=? AND mark_id=?", (event_id, mark_id)).fetchone()
        if not mark:
            raise HttpError(404, "MARK_NOT_FOUND", "Отметка не найдена")
        try:
            flags = json.loads(mark["flags_json"] or "[]")
            if not isinstance(flags, list):
                flags = []
        except Exception:
            flags = []
        if "ADMIN_ACCEPTED" not in flags:
            flags.append("ADMIN_ACCEPTED")
        db.execute(
            "UPDATE marks SET status='OK',flags_json=? WHERE event_id=? AND mark_id=?",
            (json.dumps(flags, ensure_ascii=False), event_id, mark_id),
        )
        return row_to_dict(db.execute("SELECT * FROM marks WHERE event_id=? AND mark_id=?", (event_id, mark_id)).fetchone())

    def organizer_mobile_place_control(self, db: sqlite3.Connection, org: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
        event_id, cp_id = str(data.get("event_id") or ""), str(data.get("cp_id") or "")
        event = get_event(db, event_id)
        if not event or not self.event_belongs_to_organizer(event, org):
            raise HttpError(403, "FORBIDDEN", "Нет доступа к событию")
        cp = db.execute("SELECT * FROM control_points WHERE event_id=? AND cp_id=?", (event_id, cp_id)).fetchone()
        if not cp:
            raise HttpError(404, "CP_NOT_FOUND", "Контрольный пункт не найден")
        lat, lon, accuracy = to_float(data.get("lat")), to_float(data.get("lon")), to_float(data.get("accuracy_m"))
        if lat is None or lon is None or not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
            raise HttpError(400, "BAD_COORDINATES", "Некорректные координаты")
        db.execute(
            "UPDATE control_points SET lat=?,lon=?,placement_accuracy_m=?,placed_at=?,placed_by_device=?,placement_source='ORGANIZER_IOS' WHERE event_id=? AND cp_id=?",
            (lat, lon, accuracy, utc_now(), str(data.get("device_name") or "iPhone организатора"), event_id, cp_id),
        )
        return row_to_dict(db.execute("SELECT * FROM control_points WHERE event_id=? AND cp_id=?", (event_id, cp_id)).fetchone())

    def organizer_mobile_owned_event(self, db: sqlite3.Connection, org: Dict[str, Any], event_id: str) -> Dict[str, Any]:
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Событие не найдено")
        if not self.event_belongs_to_organizer(event, org):
            raise HttpError(403, "FORBIDDEN", "Нет доступа к событию")
        return event

    def organizer_mobile_timing_links(self, db: sqlite3.Connection, event: Dict[str, Any]) -> List[Dict[str, Any]]:
        event_id = event["event_id"]
        rows = rows_to_dicts(db.execute("SELECT * FROM event_stages WHERE event_id=? AND is_active=1 ORDER BY sequence,stage_code", (event_id,)).fetchall())
        base = mobile_server_url("")
        links = [{
            "title": "Все этапы / общий веб-тайминг",
            "stage_id": "",
            "stage_code": "ALL",
            "stage_name": "Все этапы",
            "url": f"{base}/timing-lite/{urllib.parse.quote(event_id)}?token={urllib.parse.quote(str(event.get('event_token') or ''))}",
        }]
        for st in rows:
            links.append({
                "title": f"{st.get('stage_code') or ''} — {st.get('stage_name') or ''}".strip(" —"),
                "stage_id": st.get("stage_id"),
                "stage_code": st.get("stage_code"),
                "stage_name": st.get("stage_name"),
                "url": f"{base}/timing-lite/{urllib.parse.quote(event_id)}?token={urllib.parse.quote(str(st.get('judge_token') or ''))}",
            })
        return links

    def organizer_app_connect_page(self, db: sqlite3.Connection, query: Dict[str, List[str]]) -> None:
        event_id = query.get("event_id", [""])[0]
        token = query.get("token", [""])[0]
        event = get_event(db, event_id)
        if not event or token != event.get("event_token"):
            raise HttpError(403, "BAD_CONNECT_LINK", "Неверная ссылка подключения")
        payload = {
            "type": "organizer_event_connect",
            "event_id": event_id,
            "event_name": event.get("event_name"),
            "event_token": event.get("event_token"),
            "server_url": mobile_server_url(""),
            "timing_url": f"{mobile_server_url('')}/timing-lite/{urllib.parse.quote(event_id)}?token={urllib.parse.quote(str(event.get('event_token') or ''))}",
        }
        payload_json = json.dumps(payload, ensure_ascii=False)
        html = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Подключение организатора</title>{self.public_css()}</head><body><main class='page'><section class='hero compact'><div><div class='eyebrow'>Приложение организатора</div><h1>{esc(event.get('event_name') or event_id)}</h1><p class='muted'>Откройте эту ссылку или отсканируйте QR в приложении организатора/постановщика. Приложение подключит событие и сможет открыть веб-тайминг.</p></div></section><section class='panel'><h2>Данные подключения</h2><p><b>Событие:</b> {esc(event_id)}</p><textarea readonly style='width:100%;min-height:160px'>{esc(payload_json)}</textarea></section></main></body></html>"""
        self.send_text(html, 200, "text/html; charset=utf-8")

    def event_belongs_to_organizer(self, event: Dict[str, Any], org: Dict[str, Any]) -> bool:
        return bool(org.get("is_admin")) or not event.get("organizer_id") or event.get("organizer_id") == org.get("organizer_id")

    def set_session_cookie_and_redirect(self, session_id: str, location: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Set-Cookie", f"mm_session={urllib.parse.quote(session_id)}; Path=/; HttpOnly; SameSite=Lax; Max-Age={14*24*3600}")
        self.end_headers()

    def clear_session_cookie_and_redirect(self, location: str = "/") -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Set-Cookie", "mm_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0")
        self.end_headers()

    def request_origin(self) -> str:
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",", 1)[0].strip()
        if not proto:
            proto = "https" if str(self.headers.get("HTTPS", "")).lower() in ("on", "1", "true") else "http"
        host = (self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "").split(",", 1)[0].strip()
        if not host:
            host = "127.0.0.1:8080"
        return f"{proto}://{host}".rstrip("/")

    def pwa_redirect(self, db: sqlite3.Connection, event_id: str) -> None:
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Мероприятие не найдено")
        origin = self.request_origin()
        params = urllib.parse.urlencode({
            "server_url": origin,
            "event_id": event["event_id"],
            "event_name": event["event_name"],
            "event_token": event["event_token"],
            "autoconnect": "1",
        })
        self.redirect("/participant?" + params)

    def pwa_connect_path(self, event: Dict[str, Any]) -> str:
        return "/pwa/" + urllib.parse.quote(str(event["event_id"]))

    def pwa_connect_url_for_request(self, event: Dict[str, Any]) -> str:
        return self.request_origin() + self.pwa_connect_path(event)


    def android_deep_link(self, event: Dict[str, Any]) -> str:
        params = urllib.parse.urlencode({
            "server_url": self.request_origin(),
            "event_id": event["event_id"],
            "event_name": event["event_name"],
            "event_token": event["event_token"],
            "autoconnect": "1",
        })
        return "mobilemarking://event?" + params

    def android_intent_link(self, event: Dict[str, Any]) -> str:
        params = urllib.parse.urlencode({
            "server_url": self.request_origin(),
            "event_id": event["event_id"],
            "event_name": event["event_name"],
            "event_token": event["event_token"],
            "autoconnect": "1",
        })
        fallback = urllib.parse.quote(self.request_origin() + self.pwa_connect_path(event), safe="")
        return (
            "intent://event?" + params
            + "#Intent;scheme=mobilemarking;"
            + "package=ru.mobilemarking.participant;"
            + "S.browser_fallback_url=" + fallback + ";end"
        )

    def android_open_page(self, db: sqlite3.Connection, event_id: str) -> None:
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Мероприятие не найдено")
        deep = self.android_deep_link(event)
        intent = self.android_intent_link(event)
        pwa = self.pwa_connect_path(event)
        apk = "/download/android/participant.apk"
        html_doc = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Открыть приложение</title>{self.site_css()}<meta http-equiv='refresh' content='1; url={esc(intent)}'></head><body><main class='site'><header class='topbar'><a class='brand' href='/'>Мобильная отметка</a><nav class='nav'><a class='button' href='/event/{urllib.parse.quote(event_id)}'>Карточка события</a><a class='button' href='{esc(pwa)}'>PWA</a></nav></header><section class='panel'><h1>Открыть Android-приложение</h1><p><strong>{esc(event['event_name'])}</strong></p><p class='muted'>Если приложение установлено, нажмите кнопку ниже. Если не установлено — скачайте APK или используйте PWA.</p><p><a class='button primary' href='{esc(intent)}'>Открыть Android-приложение</a> <a class='button' href='{esc(apk)}'>Скачать APK</a> <a class='button' href='{esc(pwa)}'>Открыть PWA</a></p><p class='muted'>Прямая deep-link ссылка:</p><pre>{esc(deep)}</pre></section></main><script>setTimeout(function(){{ location.href = {json.dumps(intent)}; }}, 300);</script></body></html>"""
        self.send_text(html_doc, 200, "text/html; charset=utf-8")

    def join_event_url_for_request(self, event: Dict[str, Any]) -> str:
        return self.request_origin() + "/join/" + urllib.parse.quote(str(event["event_id"]))

    def join_event_path(self, event: Dict[str, Any]) -> str:
        return "/join/" + urllib.parse.quote(str(event["event_id"]))

    def join_event_page(self, db: sqlite3.Connection, event_id: str) -> None:
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Мероприятие не найдено")
        intent = self.android_intent_link(event)
        deep = self.android_deep_link(event)
        pwa = self.pwa_connect_path(event)
        android = "/android/open/" + urllib.parse.quote(event_id)
        apk = "/download/android/participant.apk"
        card = "/event/" + urllib.parse.quote(event_id)
        html_doc = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Подключение к мероприятию</title>{self.site_css()}</head><body><main class='site'><header class='topbar'><a class='brand' href='/'>Мобильная отметка</a><nav class='nav'><a class='button' href='{esc(card)}'>Карточка события</a><a class='button' href='/'>Все мероприятия</a></nav></header><section class='panel'><h1>Подключение к мероприятию</h1><p><strong>{esc(event['event_name'])}</strong></p><p class='muted'>Выберите способ подключения. На Android можно открыть установленное приложение. На iPhone/Safari используйте PWA.</p><div class='event-actions'><a class='button primary' href='{esc(intent)}'>Открыть Android-приложение</a><a class='button' href='{esc(apk)}'>Скачать APK</a><a class='button primary' href='{esc(pwa)}'>Открыть PWA</a></div><hr><p class='muted'>Если Android-приложение не открылось автоматически, нажмите кнопку «Открыть Android-приложение». Если оно не установлено — скачайте APK.</p><details><summary>Техническая ссылка приложения</summary><pre>{esc(deep)}</pre></details></section></main><script>(function(){{var ua=navigator.userAgent||'';var isAndroid=/Android/i.test(ua);var isIOS=/iPhone|iPad|iPod/i.test(ua);if(isAndroid){{setTimeout(function(){{location.href={json.dumps(intent)};}},700);}}else if(isIOS){{setTimeout(function(){{location.href={json.dumps(pwa)};}},700);}}}})();</script></body></html>"""
        self.send_text(html_doc, 200, "text/html; charset=utf-8")

    def current_team_representative(self, db: sqlite3.Connection) -> Optional[Dict[str, Any]]:
        sid = self.cookie_value("mm_team_session")
        if not sid:
            return None
        row = db.execute(
            """
            SELECT r.* FROM team_rep_sessions s
            JOIN team_representatives r ON r.representative_id=s.representative_id
            WHERE s.session_id=? AND s.expires_at>? AND r.is_verified=1
            """,
            (sid, utc_now()),
        ).fetchone()
        return row_to_dict(row) if row else None

    def require_team_representative(self, db: sqlite3.Connection) -> Dict[str, Any]:
        rep = self.current_team_representative(db)
        if not rep:
            raise HttpError(401, "TEAM_LOGIN_REQUIRED", "Нужно войти как представитель команды")
        return rep

    def set_team_cookie_and_redirect(self, session_id: str, location: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Set-Cookie", f"mm_team_session={urllib.parse.quote(session_id)}; Path=/; HttpOnly; SameSite=Lax; Max-Age={14*24*3600}")
        self.end_headers()

    def clear_team_cookie_and_redirect(self, location: str = "/") -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Set-Cookie", "mm_team_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0")
        self.end_headers()

    def organizer_account_page(self, db: sqlite3.Connection, query: Dict[str, List[str]], org: Dict[str, Any]) -> None:
        msg = query.get("msg", [""])[0]
        html_doc = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Профиль организатора</title>{self.admin_header_css()}</head><body><main class='content' style='margin:auto'><p><a href='/admin'>← в кабинет</a></p><section class='card'><h1>Профиль организатора</h1>{f"<p class='notice'>{esc(msg)}</p>" if msg else ""}<form method='post' action='/admin/account' class='grid-form'><label>Email / логин<input name='email' type='email' value='{esc(org.get('email'))}' required></label><label>Имя / название<input name='display_name' value='{esc(org.get('display_name'))}' required></label><label>Организация<input name='organization' value='{esc(org.get('organization'))}'></label><label>Текущий пароль<input name='current_password' type='password' placeholder='нужен для смены пароля'></label><label>Новый пароль<input name='new_password' type='password' placeholder='оставьте пустым, если не менять'></label><label>Повтор нового пароля<input name='new_password2' type='password'></label><div class='form-actions'><button class='primary'>Сохранить</button><a class='button' href='/admin'>Отмена</a></div></form></section></main></body></html>"""
        self.send_text(html_doc, 200, "text/html; charset=utf-8")

    def admin_header_css(self) -> str:
        # Reuse admin styles for standalone pages.
        header = self.admin_header()
        start = header.find("<style>")
        end = header.find("</style>")
        return header[start:end + len("</style>")] if start >= 0 and end >= 0 else self.site_css()

    def update_organizer_account(self, db: sqlite3.Connection, form: Dict[str, str], org: Dict[str, Any]) -> None:
        email = (form.get("email") or "").lower().strip()
        display_name = form.get("display_name") or org.get("display_name") or email
        organization = form.get("organization") or ""
        if not email:
            raise HttpError(400, "BAD_EMAIL", "Укажите email")
        existing = db.execute("SELECT organizer_id FROM organizers WHERE email=? AND organizer_id<>?", (email, org["organizer_id"])).fetchone()
        if existing:
            raise HttpError(400, "EMAIL_BUSY", "Такой email уже используется")
        new_password = form.get("new_password") or ""
        new_password2 = form.get("new_password2") or ""
        current_password = form.get("current_password") or ""
        if new_password:
            if new_password != new_password2:
                raise HttpError(400, "PASSWORD_MISMATCH", "Пароли не совпадают")
            if not verify_password(current_password, org["password_hash"]):
                raise HttpError(400, "BAD_CURRENT_PASSWORD", "Для смены пароля укажите текущий пароль")
            db.execute(
                "UPDATE organizers SET email=?, display_name=?, organization=?, password_hash=? WHERE organizer_id=?",
                (email, display_name, organization, password_hash(new_password), org["organizer_id"]),
            )
        else:
            db.execute(
                "UPDATE organizers SET email=?, display_name=?, organization=? WHERE organizer_id=?",
                (email, display_name, organization, org["organizer_id"]),
            )

    def team_login_page(self, db: sqlite3.Connection, query: Dict[str, List[str]]) -> None:
        if self.current_team_representative(db):
            self.redirect("/team")
            return
        msg = query.get("msg", [""])[0]
        html_doc = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Вход представителя</title>{self.site_css()}</head><body><main class='site'><header class='topbar'><a class='brand' href='/'>Мобильная отметка</a><nav class='nav'><a class='button' href='/'>Все мероприятия</a><a class='button' href='/login'>Организаторам</a></nav></header><section class='auth-card'><h1>Вход представителя команды</h1><p class='muted'>Представитель может подавать заявки на соревнования без подтверждения главным администратором. Нужно только подтвердить email.</p>{f"<p class='notice'>{esc(msg)}</p>" if msg else ""}<form method='post' action='/team/login' class='stack'><label>Email<input name='email' type='email' required></label><label>Пароль<input name='password' type='password' required></label><button class='primary'>Войти</button></form><p><a class='button primary' href='/auth/yandex/start?role=team'>Войти через Яндекс ID</a></p><p><a href='/team/register'>Зарегистрироваться как представитель</a></p><p><a href='/'>← на главную</a></p></section></main></body></html>"""
        self.send_text(html_doc, 200, "text/html; charset=utf-8")

    def team_register_page(self, db: sqlite3.Connection, query: Dict[str, List[str]]) -> None:
        msg = query.get("msg", [""])[0]
        html_doc = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Регистрация представителя</title>{self.site_css()}</head><body><main class='site'><header class='topbar'><a class='brand' href='/'>Мобильная отметка</a><nav class='nav'><a class='button' href='/'>Все мероприятия</a><a class='button' href='/team/login'>Вход представителя</a></nav></header><section class='auth-card'><h1>Регистрация представителя команды</h1>{f"<p class='notice'>{esc(msg)}</p>" if msg else ""}<form method='post' action='/team/register' class='stack'><label>ФИО представителя<input name='full_name' required></label><label>Команда / коллектив<input name='team_name' required></label><label>Телефон<input name='phone'></label><label>Email<input name='email' type='email' required></label><label>Пароль<input name='password' type='password' required></label><button class='primary'>Зарегистрироваться</button></form><p><a class='button primary' href='/auth/yandex/start?role=team'>Или войти через Яндекс ID без письма</a></p></section></main></body></html>"""
        self.send_text(html_doc, 200, "text/html; charset=utf-8")

    def team_verify_page(self, db: sqlite3.Connection, query: Dict[str, List[str]]) -> None:
        token = query.get("token", [""])[0]
        row = db.execute(
            """
            SELECT t.*, r.email FROM team_rep_verification_tokens t
            JOIN team_representatives r ON r.representative_id=t.representative_id
            WHERE t.token=? AND COALESCE(t.used_at,'')='' AND t.expires_at>?
            """,
            (token, utc_now()),
        ).fetchone()
        if not row:
            self.redirect("/team/login?msg=" + urllib.parse.quote("Ссылка подтверждения недействительна или устарела"))
            return
        db.execute("UPDATE team_representatives SET is_verified=1, verified_at=? WHERE representative_id=?", (utc_now(), row["representative_id"]))
        db.execute("UPDATE team_rep_verification_tokens SET used_at=? WHERE token=?", (utc_now(), token))
        self.redirect("/team/login?msg=" + urllib.parse.quote("Email подтверждён. Теперь можно войти."))

    def team_register(self, db: sqlite3.Connection, form: Dict[str, str]) -> Tuple[str, bool]:
        email = (form.get("email") or "").lower().strip()
        password = form.get("password") or ""
        full_name = form.get("full_name") or email
        team_name = form.get("team_name") or ""
        phone = form.get("phone") or ""
        if not email or not password or not team_name:
            raise HttpError(400, "BAD_REQUEST", "Укажите email, пароль и команду")
        existing = db.execute("SELECT representative_id FROM team_representatives WHERE email=?", (email,)).fetchone()
        rep_id = existing["representative_id"] if existing else new_id("rep")
        db.execute(
            """
            INSERT INTO team_representatives(representative_id,email,password_hash,full_name,team_name,phone,is_verified,created_at)
            VALUES(?,?,?,?,?,?,0,?)
            ON CONFLICT(email) DO UPDATE SET full_name=excluded.full_name, team_name=excluded.team_name, phone=excluded.phone, password_hash=excluded.password_hash
            """,
            (rep_id, email, password_hash(password), full_name, team_name, phone, utc_now()),
        )
        token = secrets.token_urlsafe(32)
        db.execute(
            "INSERT INTO team_rep_verification_tokens(token,representative_id,created_at,expires_at) VALUES(?,?,?,?)",
            (token, rep_id, utc_now(), session_expiry(days=3)),
        )
        link = absolute_url("/team/verify?token=" + urllib.parse.quote(token))
        sent = False
        try:
            sent = send_email_if_configured(email, "Подтверждение регистрации представителя", f"Для подтверждения регистрации перейдите по ссылке:\n\n{link}\n\nЕсли вы не регистрировались, просто проигнорируйте письмо.")
        except Exception:
            sent = False
        return link, sent

    def team_dashboard_page(self, db: sqlite3.Connection, query: Dict[str, List[str]], rep: Dict[str, Any]) -> None:
        events = rows_to_dicts(db.execute("SELECT event_id,event_name,start_date,location,event_type FROM events WHERE COALESCE(visibility,'PUBLIC')='PUBLIC' ORDER BY COALESCE(NULLIF(start_date,''), created_at) DESC LIMIT 200").fetchall())
        entries = rows_to_dicts(db.execute("SELECT te.*, e.event_name FROM team_entries te JOIN events e ON e.event_id=te.event_id WHERE te.representative_id=? ORDER BY te.created_at DESC LIMIT 100", (rep["representative_id"],)).fetchall())
        counts: Dict[str, int] = {}
        for entry in entries:
            key = str(entry.get("event_id") or "")
            counts[key] = counts.get(key, 0) + 1
        event_cards = []
        for event in events:
            event_id = str(event["event_id"])
            count = counts.get(event_id, 0)
            action = "Продолжить заявку" if count else "Добавить участников"
            event_cards.append(f"<article class='team-event' data-search='{esc((str(event.get('event_name') or '') + ' ' + str(event.get('location') or '')).lower())}'><div><span class='event-date'>{esc(event.get('start_date') or 'Дата уточняется')}</span><h3>{esc(event['event_name'])}</h3><p>{esc(event.get('location') or 'Место не указано')} · {esc(event.get('event_type') or 'Соревнование')}</p></div><div class='event-card-foot'><span class='entry-count {'active' if count else ''}'>{count} участн.</span><a class='button primary' href='/team/event/{urllib.parse.quote(event_id)}'>{action}</a></div></article>")
        event_cards_html = "".join(event_cards) or "<div class='empty-state'>Открытых мероприятий пока нет.</div>"
        html_doc = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Кабинет команды</title>{self.site_css()}<style>.team-welcome{{display:flex;justify-content:space-between;align-items:flex-start;gap:18px;background:linear-gradient(135deg,#17355f,#2563eb);color:#fff}}.team-welcome .muted{{color:#dbeafe}}.team-counts{{display:flex;gap:10px;flex-wrap:wrap}}.team-count{{background:rgba(255,255,255,.14);border:1px solid rgba(255,255,255,.2);border-radius:14px;padding:10px 14px}}.team-count b{{display:block;font-size:24px}}.team-events{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}}.team-event{{display:flex;flex-direction:column;justify-content:space-between;gap:18px;border:1px solid #dce5f0;border-radius:18px;padding:18px;background:#fff}}.team-event h3{{margin:7px 0}}.team-event p{{margin:0;color:#68758a}}.event-date{{font-size:12px;font-weight:900;color:#2563eb}}.event-card-foot{{display:flex;align-items:center;justify-content:space-between;gap:10px}}.entry-count{{padding:7px 10px;border-radius:999px;background:#f1f5f9;color:#64748b;font-weight:800;font-size:12px}}.entry-count.active{{background:#dcfce7;color:#166534}}.event-search{{max-width:440px}}@media(max-width:700px){{.team-welcome{{display:block}}.team-counts{{margin-top:14px}}.team-events{{grid-template-columns:1fr}}.event-card-foot{{align-items:stretch;flex-direction:column}}}}</style></head><body><main class='site'><header class='topbar'><a class='brand' href='/'>Мобильная отметка</a><nav class='nav'><a class='button' href='/'>Все мероприятия</a><a class='button' href='/team/logout'>Выйти</a></nav></header><section class='panel team-welcome'><div><div class='eyebrow'>Кабинет представителя</div><h1>{esc(rep.get('team_name') or 'Моя команда')}</h1><p class='muted'>{esc(rep.get('full_name'))} · {esc(rep.get('email'))}</p></div><div class='team-counts'><div class='team-count'><b>{len(entries)}</b><span>участников заявлено</span></div><div class='team-count'><b>{len(counts)}</b><span>мероприятий</span></div></div></section><section class='panel'><div class='panel-head'><div><h2>Мероприятия</h2><span class='muted'>Откройте старт, чтобы собрать или проверить заявку команды</span></div><input id='eventSearch' class='event-search' type='search' placeholder='Название или место'></div><div class='team-events' id='teamEvents'>{event_cards_html}</div></section></main><script>const search=document.getElementById('eventSearch');if(search)search.addEventListener('input',()=>{{const q=search.value.trim().toLowerCase();document.querySelectorAll('.team-event').forEach(card=>card.style.display=!q||card.dataset.search.includes(q)?'':'none')}});</script></body></html>"""
        self.send_text(html_doc, 200, "text/html; charset=utf-8")

    def team_event_entry_page(self, db: sqlite3.Connection, event_id: str, rep: Dict[str, Any], query: Dict[str, List[str]]) -> None:
        event = get_event(db, event_id)
        if not event or event.get("visibility") == "PRIVATE":
            raise HttpError(404, "EVENT_NOT_FOUND", "Мероприятие не найдено")
        courses = rows_to_dicts(db.execute("SELECT course_id,course_name FROM courses WHERE event_id=? ORDER BY course_id", (event_id,)).fetchall())
        course_opts = "<option value=''>Не выбрана</option>" + ''.join([f"<option value='{esc(c['course_id'])}'>{esc(c.get('course_name') or c['course_id'])}</option>" for c in courses])
        entries = rows_to_dicts(db.execute("SELECT * FROM team_entries WHERE event_id=? AND representative_id=? ORDER BY created_at DESC", (event_id, rep["representative_id"])).fetchall())
        incomplete = sum(1 for entry in entries if not entry.get("group_name") or not entry.get("course_id"))
        readiness = f"<div class='entry-warning'>{incomplete} участн. требуют проверки: укажите группу и дистанцию.</div>" if incomplete else ("<div class='entry-ready'>✓ Состав заполнен: у всех указаны группа и дистанция.</div>" if entries else "")
        entry_rows = []
        for entry in entries:
            delete_form = f"<form method='post' action='/team/action' onsubmit=\"return confirm('Удалить участника из заявки?')\"><input type='hidden' name='action' value='delete_entry'><input type='hidden' name='event_id' value='{esc(event_id)}'><input type='hidden' name='entry_id' value='{esc(entry['entry_id'])}'><button class='danger' type='submit'>Удалить</button></form>"
            edit_courses = "<option value=''>Не выбрана</option>" + "".join([f"<option value='{esc(c['course_id'])}'{' selected' if c['course_id'] == entry.get('course_id') else ''}>{esc(c.get('course_name') or c['course_id'])}</option>" for c in courses])
            gender = str(entry.get("gender") or "")
            edit_form = f"<details class='entry-edit'><summary>Изменить</summary><form method='post' action='/team/action' class='edit-grid'><input type='hidden' name='action' value='update_entry'><input type='hidden' name='event_id' value='{esc(event_id)}'><input type='hidden' name='entry_id' value='{esc(entry['entry_id'])}'><label>Фамилия<input name='last_name' required value='{esc(entry['last_name'])}'></label><label>Имя<input name='first_name' required value='{esc(entry['first_name'])}'></label><label>Отчество<input name='middle_name' value='{esc(entry.get('middle_name') or '')}'></label><label>Год<input name='birth_year' value='{esc(entry.get('birth_year') or '')}'></label><label>Пол<select name='gender'><option value=''{' selected' if not gender else ''}>—</option><option value='M'{' selected' if gender == 'M' else ''}>М</option><option value='F'{' selected' if gender == 'F' else ''}>Ж</option></select></label><label>Группа<input name='group_name' value='{esc(entry.get('group_name') or '')}'></label><label>Дистанция<select name='course_id'>{edit_courses}</select></label><label>Квалификация<input name='qualification' value='{esc(entry.get('qualification') or '')}'></label><label>Чип<input name='chip_number' value='{esc(entry.get('chip_number') or '')}'></label><button class='primary' type='submit'>Сохранить</button></form></details>"
            entry_rows.append(f"<tr><td><b>№ {entry.get('bib_number') or '—'}</b></td><td>{esc(entry['last_name'])} {esc(entry['first_name'])} {esc(entry.get('middle_name') or '')}<small>{esc(entry.get('qualification') or '')}</small></td><td>{esc(entry.get('birth_year') or entry.get('birth_date') or '—')} · {esc(entry.get('gender') or '—')}</td><td>{esc(entry.get('group_name') or '—')}<small>{esc(entry.get('course_id') or 'Дистанция не выбрана')}</small></td><td><span class='status-pill'>Заявлен</span></td><td><div class='entry-actions'>{edit_form}{delete_form}</div></td></tr>")
        readiness_row = f"<tr><td colspan='6' style='background:#fff7ed;color:#9a3412;font-weight:800'>{readiness}</td></tr>" if readiness else ""
        entry_rows_html = readiness_row + ("".join(entry_rows) or "<tr><td colspan='6' class='muted'>Состав пока пуст. Добавьте первого участника выше.</td></tr>")
        html_doc = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Заявка — {esc(event['event_name'])}</title>{self.site_css()}<style>.entry-hero{{background:linear-gradient(135deg,#eff6ff,#fff);border-color:#bfdbfe}}.entry-hero h1{{margin-bottom:8px}}.entry-stats{{display:flex;gap:9px;flex-wrap:wrap;margin-top:15px}}.entry-stats span,.status-pill{{background:#dcfce7;color:#166534;padding:7px 10px;border-radius:999px;font-weight:900;font-size:12px}}.entry-tools{{display:grid;grid-template-columns:1.5fr 1fr;gap:16px;align-items:start}}.entry-tools details{{border:1px solid #dce5f0;border-radius:16px;padding:14px}}.entry-tools summary{{font-weight:900;cursor:pointer}}table small{{display:block;color:#68758a;margin-top:4px}}@media(max-width:800px){{.entry-tools{{grid-template-columns:1fr}}}}</style></head><body><main class='site'><header class='topbar'><a class='brand' href='/team'>Моя команда</a><nav class='nav'><a class='button' href='/team'>К мероприятиям</a><a class='button' href='/event/{urllib.parse.quote(event_id)}'>О событии</a><a class='button' href='/team/logout'>Выйти</a></nav></header><section class='panel entry-hero'><div class='eyebrow'>Заявка команды</div><h1>{esc(event['event_name'])}</h1><p class='muted'>{esc(event.get('start_date') or 'Дата уточняется')} · {esc(event.get('location') or 'Место уточняется')}</p><div class='entry-stats'><span>{len(entries)} участников в составе</span><span>{len(courses)} дистанций доступно</span></div></section><section class='panel'><div class='panel-head'><div><h2>Добавить участников</h2><span class='muted'>Поля можно заполнять постепенно, обязательны только фамилия и имя</span></div></div><div class='entry-tools'><details open><summary>Добавить одного участника</summary><form method='post' action='/team/action' class='grid-form'><input type='hidden' name='action' value='add_participant'><input type='hidden' name='event_id' value='{esc(event_id)}'><label>Фамилия<input name='last_name' required autocomplete='family-name'></label><label>Имя<input name='first_name' required autocomplete='given-name'></label><label>Отчество<input name='middle_name'></label><label>Год рождения<input name='birth_year' inputmode='numeric'></label><label>Пол<select name='gender'><option value=''>Не указан</option><option value='M'>Мужской</option><option value='F'>Женский</option></select></label><label>Группа<input name='group_name'></label><label>Дистанция<select name='course_id'>{course_opts}</select></label><label>Квалификация<input name='qualification'></label><label>Чип<input name='chip_number' inputmode='numeric'></label><div class='form-actions'><button class='primary'>Добавить участника</button></div></form></details><details><summary>Загрузить список команды</summary><p class='muted'>Одна строка — один участник: Фамилия; Имя; Отчество; год; пол; группа; дистанция; квалификация; чип</p><form method='post' action='/team/action'><input type='hidden' name='action' value='add_bulk'><input type='hidden' name='event_id' value='{esc(event_id)}'><textarea name='bulk' placeholder='Иванов; Иван; Сергеевич; 2010; M; М14; course_m14; 2; 12345'></textarea><p><button class='primary'>Добавить весь список</button></p></form></details></div></section><section class='panel'><div class='panel-head'><div><h2>Состав команды</h2><span class='muted'>Проверьте ФИО, группу и дистанцию до закрытия регистрации</span></div><input id='entrySearch' type='search' placeholder='Найти участника'></div><div class='table-wrap'><table id='entryTable'><thead><tr><th>Номер</th><th>Участник</th><th>Год / пол</th><th>Группа / дистанция</th><th>Статус</th><th></th></tr></thead><tbody>{entry_rows_html}</tbody></table></div></section></main><script>const q=document.getElementById('entrySearch');if(q)q.addEventListener('input',()=>{{const s=q.value.toLowerCase().trim();document.querySelectorAll('#entryTable tbody tr').forEach(row=>row.style.display=!s||row.textContent.toLowerCase().includes(s)?'':'none')}});</script></body></html>"""
        self.send_text(html_doc, 200, "text/html; charset=utf-8")

    def next_bib_number(self, db: sqlite3.Connection, event_id: str) -> int:
        row = db.execute("SELECT COALESCE(MAX(bib_number),0)+1 AS n FROM participants WHERE event_id=?", (event_id,)).fetchone()
        return int(row["n"] or 1)

    def add_team_entry_participant(self, db: sqlite3.Connection, event_id: str, rep: Dict[str, Any], data: Dict[str, str]) -> None:
        event = get_event(db, event_id)
        if not event or event.get("visibility") == "PRIVATE":
            raise HttpError(404, "EVENT_NOT_FOUND", "Мероприятие не найдено")
        bib = self.next_bib_number(db, event_id)
        participant_id = new_id("p")
        last_name = (data.get("last_name") or "").strip()
        first_name = (data.get("first_name") or "").strip()
        if not last_name or not first_name:
            raise HttpError(400, "BAD_PARTICIPANT", "Участнику нужны фамилия и имя")
        participant = {
            "participant_id": participant_id,
            "event_id": event_id,
            "bib_number": bib,
            "last_name": last_name,
            "first_name": first_name,
            "middle_name": data.get("middle_name") or "",
            "birth_date": data.get("birth_date") or "",
            "gender": data.get("gender") or "",
            "group_name": data.get("group_name") or "",
            "organization": rep.get("team_name") or "",
            "qualification": data.get("qualification") or "",
            "birth_year": data.get("birth_year") or "",
            "chip_number": data.get("chip_number") or "",
            "course_id": data.get("course_id") or "",
            "created_at": utc_now(),
        }
        db.execute(
            """
            INSERT INTO participants(participant_id,event_id,bib_number,last_name,first_name,middle_name,birth_date,gender,group_name,organization,qualification,birth_year,chip_number,course_id,registration_type,status,created_at)
            VALUES(:participant_id,:event_id,:bib_number,:last_name,:first_name,:middle_name,:birth_date,:gender,:group_name,:organization,:qualification,:birth_year,:chip_number,:course_id,'TEAM_REP','REGISTERED',:created_at)
            """,
            participant,
        )
        entry_id = new_id("entry")
        db.execute(
            """
            INSERT INTO team_entries(entry_id,event_id,representative_id,participant_id,bib_number,last_name,first_name,middle_name,birth_date,birth_year,gender,group_name,course_id,qualification,chip_number,status,created_at,raw_json)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                entry_id, event_id, rep["representative_id"], participant_id, bib, participant["last_name"], participant["first_name"], participant["middle_name"],
                participant["birth_date"], participant["birth_year"], participant["gender"], participant["group_name"], participant["course_id"],
                participant["qualification"], participant["chip_number"], "SUBMITTED", utc_now(), json.dumps(data, ensure_ascii=False),
            ),
        )

    def handle_team_action(self, db: sqlite3.Connection, form: Dict[str, str], rep: Dict[str, Any]) -> str:
        action = form.get("action") or ""
        event_id = form.get("event_id") or ""
        if not event_id:
            return "/team"
        if action == "add_participant":
            self.add_team_entry_participant(db, event_id, rep, form)
            return "/team/event/" + urllib.parse.quote(event_id)
        if action == "add_bulk":
            bulk = form.get("bulk") or ""
            for line in bulk.splitlines():
                line = line.strip()
                if not line:
                    continue
                parts = [x.strip() for x in line.replace(",", ";").split(";")]
                while len(parts) < 9:
                    parts.append("")
                data = {
                    "last_name": parts[0],
                    "first_name": parts[1],
                    "middle_name": parts[2],
                    "birth_year": parts[3],
                    "gender": parts[4],
                    "group_name": parts[5],
                    "course_id": parts[6],
                    "qualification": parts[7],
                    "chip_number": parts[8],
                }
                if data["last_name"] and data["first_name"]:
                    self.add_team_entry_participant(db, event_id, rep, data)
            return "/team/event/" + urllib.parse.quote(event_id)
        if action == "update_entry":
            entry_id = form.get("entry_id") or ""
            entry = db.execute(
                "SELECT participant_id FROM team_entries WHERE entry_id=? AND event_id=? AND representative_id=?",
                (entry_id, event_id, rep["representative_id"]),
            ).fetchone()
            if not entry:
                raise HttpError(404, "ENTRY_NOT_FOUND", "Участник заявки не найден")
            last_name = (form.get("last_name") or "").strip()
            first_name = (form.get("first_name") or "").strip()
            if not last_name or not first_name:
                raise HttpError(400, "BAD_PARTICIPANT", "Участнику нужны фамилия и имя")
            course_id = (form.get("course_id") or "").strip()
            if course_id and not db.execute("SELECT 1 FROM courses WHERE event_id=? AND course_id=?", (event_id, course_id)).fetchone():
                raise HttpError(400, "BAD_COURSE", "Выбранная дистанция не существует")
            participant_id = str(entry["participant_id"] or "")
            activity = db.execute(
                "SELECT EXISTS(SELECT 1 FROM marks WHERE event_id=? AND participant_id=?) OR EXISTS(SELECT 1 FROM track_points WHERE event_id=? AND participant_id=?) AS active",
                (event_id, participant_id, event_id, participant_id),
            ).fetchone()["active"]
            if activity:
                raise HttpError(409, "PARTICIPANT_ALREADY_STARTED", "Участник уже вышел на дистанцию — измените данные через организатора")
            values = (
                last_name, first_name, form.get("middle_name") or "", form.get("birth_year") or "",
                form.get("gender") or "", form.get("group_name") or "", course_id,
                form.get("qualification") or "", form.get("chip_number") or "",
            )
            db.execute(
                "UPDATE team_entries SET last_name=?,first_name=?,middle_name=?,birth_year=?,gender=?,group_name=?,course_id=?,qualification=?,chip_number=? WHERE entry_id=? AND representative_id=?",
                values + (entry_id, rep["representative_id"]),
            )
            db.execute(
                "UPDATE participants SET last_name=?,first_name=?,middle_name=?,birth_year=?,gender=?,group_name=?,course_id=?,qualification=?,chip_number=? WHERE event_id=? AND participant_id=?",
                values + (event_id, participant_id),
            )
            return "/team/event/" + urllib.parse.quote(event_id)
        if action == "delete_entry":
            entry_id = form.get("entry_id") or ""
            entry = db.execute(
                "SELECT participant_id FROM team_entries WHERE entry_id=? AND event_id=? AND representative_id=?",
                (entry_id, event_id, rep["representative_id"]),
            ).fetchone()
            if entry:
                activity = db.execute(
                    "SELECT EXISTS(SELECT 1 FROM marks WHERE event_id=? AND participant_id=?) OR EXISTS(SELECT 1 FROM track_points WHERE event_id=? AND participant_id=?) AS active",
                    (event_id, entry["participant_id"], event_id, entry["participant_id"]),
                ).fetchone()["active"]
                if activity:
                    raise HttpError(409, "PARTICIPANT_ALREADY_STARTED", "Участник уже вышел на дистанцию — удалить его может только организатор")
                db.execute("DELETE FROM participants WHERE event_id=? AND participant_id=?", (event_id, entry["participant_id"]))
                db.execute("DELETE FROM team_entries WHERE entry_id=? AND representative_id=?", (entry_id, rep["representative_id"]))
            return "/team/event/" + urllib.parse.quote(event_id)
        return "/team"



    def yandex_start(self, role: str, return_to: str = "") -> None:
        if not yandex_oauth_enabled():
            msg = "Яндекс ID ещё не настроен: добавьте MOBILE_MARKING_YANDEX_CLIENT_ID и MOBILE_MARKING_YANDEX_CLIENT_SECRET в .env"
            target = "/login" if role == "organizer" else "/team/login"
            self.redirect(target + "?msg=" + urllib.parse.quote(msg))
            return
        redirect_uri = yandex_redirect_uri(self.request_origin())
        params = urllib.parse.urlencode({
            "response_type": "code",
            "client_id": YANDEX_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "scope": "login:email login:info",
            "state": yandex_state(role, return_to),
        })
        self.redirect(YANDEX_AUTH_URL + "?" + params)

    def yandex_callback(self, db: sqlite3.Connection, query: Dict[str, List[str]]) -> None:
        code = query.get("code", [""])[0]
        state_raw = query.get("state", [""])[0]
        state = parse_yandex_state(state_raw)
        role = state.get("role") or "team"
        if not code:
            target = "/login" if role == "organizer" else "/team/login"
            self.redirect(target + "?msg=" + urllib.parse.quote("Яндекс ID не вернул код авторизации"))
            return

        try:
            redirect_uri = yandex_redirect_uri(self.request_origin())
            token = yandex_exchange_code(code, redirect_uri)
            info = yandex_user_info(token["access_token"])
        except Exception as exc:
            target = "/login" if role == "organizer" else "/team/login"
            self.redirect(target + "?msg=" + urllib.parse.quote("Ошибка Яндекс ID: " + str(exc)))
            return

        email = yandex_email_from_info(info)
        full_name = yandex_name_from_info(info)
        if not email:
            target = "/login" if role == "organizer" else "/team/login"
            self.redirect(target + "?msg=" + urllib.parse.quote("Яндекс ID не передал email"))
            return

        if role == "organizer":
            org = db.execute("SELECT * FROM organizers WHERE lower(email)=lower(?) AND is_confirmed=1", (email,)).fetchone()
            if not org:
                self.redirect("/login?msg=" + urllib.parse.quote("Организатор с этим email не подтверждён: " + email))
                return
            sid = secrets.token_urlsafe(32)
            db.execute(
                "INSERT INTO organizer_sessions(session_id,organizer_id,created_at,expires_at,csrf_token,user_agent) VALUES(?,?,?,?,?,?)",
                (sid, org["organizer_id"], utc_now(), session_expiry(), secrets.token_urlsafe(32), self.headers.get("User-Agent", "")),
            )
            self.set_session_cookie_and_redirect(sid, "/admin")
            return

        row = db.execute("SELECT * FROM team_representatives WHERE lower(email)=lower(?)", (email,)).fetchone()
        if row:
            rep_id = row["representative_id"]
            db.execute(
                "UPDATE team_representatives SET is_verified=1, verified_at=CASE WHEN COALESCE(verified_at,'')='' THEN ? ELSE verified_at END, full_name=CASE WHEN COALESCE(full_name,'')='' THEN ? ELSE full_name END WHERE representative_id=?",
                (utc_now(), full_name, rep_id),
            )
        else:
            rep_id = new_id("rep")
            db.execute(
                """
                INSERT INTO team_representatives(representative_id,email,password_hash,full_name,team_name,phone,is_verified,created_at,verified_at)
                VALUES(?,?,?,?,?,?,1,?,?)
                """,
                (rep_id, email, password_hash(secrets.token_urlsafe(24)), full_name, full_name, "", utc_now(), utc_now()),
            )

        sid = secrets.token_urlsafe(32)
        db.execute(
            "INSERT INTO team_rep_sessions(session_id,representative_id,created_at,expires_at,csrf_token,user_agent) VALUES(?,?,?,?,?,?)",
            (sid, rep_id, utc_now(), session_expiry(), secrets.token_urlsafe(32), self.headers.get("User-Agent", "")),
        )
        return_to = state.get("return_to") or "/team"
        if not str(return_to).startswith("/"):
            return_to = "/team"
        self.set_team_cookie_and_redirect(sid, str(return_to))


    def login_page(self, db: sqlite3.Connection, query: Dict[str, List[str]]) -> None:
        if self.current_organizer(db):
            self.redirect("/admin")
            return
        msg = query.get("msg", [""])[0]
        html_doc = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Вход организатора</title>{self.site_css()}</head><body><main class='site'><header class='topbar'><a class='brand' href='/'>Мобильная отметка</a><nav class='nav'><a class='button' href='/'>Все мероприятия</a><a class='button' href='/participant'>PWA участника</a><a class='button' href='/android'>Android APK</a><a class='button' href='/team/login'>Представителям</a></nav></header><section class='auth-card'><h1>Вход организатора</h1><p class='muted'>Войти могут только подтверждённые организаторы.</p>{f"<p class='notice'>{esc(msg)}</p>" if msg else ""}<form method='post' action='/login' class='stack'><label>Email<input name='email' type='email' required></label><label>Пароль<input name='password' type='password' required></label><button class='primary'>Войти</button></form><p><a class='button primary' href='/auth/yandex/start?role=organizer'>Войти через Яндекс ID</a></p><hr><h2>Заявка организатора</h2><p class='muted'>Заполните заявку. Главный администратор подтвердит доступ.</p><form method='post' action='/request-organizer' class='stack'><label>ФИО / название<input name='display_name' required></label><label>Организация<input name='organization'></label><label>Email<input name='email' type='email' required></label><label>Пароль<input name='password' type='password' required></label><button>Отправить заявку</button></form><p><a href='/'>← на главную</a></p></section></main></body></html>"""
        self.send_text(html_doc, 200, "text/html; charset=utf-8")

    def site_css(self) -> str:
        return """<style>:root{--bg:#f3f6fb;--card:#fff;--text:#172033;--muted:#64748b;--line:#dce5f0;--primary:#2563eb;--accent:#f97316;--shadow:0 12px 30px rgba(15,23,42,.08)}*{box-sizing:border-box}body{margin:0;background:linear-gradient(180deg,#eaf2ff,#f8fafc 320px);font-family:Inter,system-ui,-apple-system,Segoe UI,Arial,sans-serif;color:var(--text)}a{color:var(--primary);text-decoration:none}.site{max-width:1180px;margin:auto;padding:calc(16px + env(safe-area-inset-top)) 18px calc(22px + env(safe-area-inset-bottom))}.topbar{position:sticky;top:0;z-index:50;display:flex;justify-content:space-between;align-items:center;gap:16px;margin:0 0 20px;padding:10px 0 12px;background:linear-gradient(180deg,rgba(234,242,255,.96),rgba(234,242,255,.86));backdrop-filter:blur(10px)}.brand{font-weight:900;font-size:22px;color:var(--text)}.nav{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.button,button{border:0;border-radius:14px;background:#e7eef8;color:#18314f;font-weight:800;padding:11px 16px;cursor:pointer;display:inline-block}.primary,.button.primary,button.primary{background:var(--primary);color:#fff}.hero-site{background:linear-gradient(135deg,#10233f,#2563eb);color:#fff;border-radius:26px;padding:30px;box-shadow:var(--shadow);margin-bottom:22px}.hero-site h1{font-size:clamp(30px,5vw,52px);margin:0 0 10px}.hero-site p{color:rgba(255,255,255,.84);font-size:18px;max-width:760px}.search-panel,.event-card,.auth-card,.panel{background:var(--card);border:1px solid var(--line);border-radius:22px;box-shadow:var(--shadow);padding:20px;margin-bottom:18px}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:16px}.event-card h3{margin:0 0 8px}.meta{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}.pill{background:#edf4ff;color:#0d47a1;border-radius:999px;padding:6px 10px;font-size:12px;font-weight:800}.muted{color:var(--muted)}.stack{display:grid;gap:12px}label{font-weight:800;display:grid;gap:6px}input,select,textarea{border:1px solid var(--line);border-radius:14px;padding:12px;font:inherit;width:100%}.filters{display:grid;grid-template-columns:2fr 1fr 1fr auto;gap:12px}.notice{background:#fff7ed;border:1px solid #fed7aa;color:#9a3412;border-radius:14px;padding:12px}.auth-card{max-width:520px;margin:40px auto}hr{border:0;border-top:1px solid var(--line);margin:20px 0}@media(max-width:760px){.filters{grid-template-columns:1fr}.topbar{align-items:stretch;flex-direction:column}.nav{display:grid;grid-template-columns:1fr 1fr;width:100%}.nav .button,.nav a{display:block;text-align:center}.brand{text-align:center}.site{padding-left:12px;padding-right:12px}}</style>

"""

    def android_download_page(self, db: sqlite3.Connection, query: Dict[str, List[str]]) -> None:
        events = rows_to_dicts(db.execute("SELECT event_id,event_name,start_date,location FROM events WHERE COALESCE(visibility,'PUBLIC')='PUBLIC' ORDER BY COALESCE(NULLIF(start_date,''), created_at) DESC LIMIT 30").fetchall())
        rows = ''.join([f"<li><a href='/android/open/{urllib.parse.quote(e['event_id'])}'>{esc(e['event_name'])}</a><br><span class='muted'>{esc(e.get('start_date') or '')} · {esc(e.get('location') or '')}</span></li>" for e in events]) or "<li class='muted'>Публичных мероприятий пока нет.</li>"
        html_doc = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Android-приложение</title>{self.site_css()}</head><body><main class='site'><header class='topbar'><a class='brand' href='/'>Мобильная отметка</a><nav class='nav'><a class='button' href='/'>Все мероприятия</a><a class='button' href='/participant'>PWA участника</a></nav></header><section class='panel'><h1>Android-приложение участника</h1><p class='muted'>Установите APK, чтобы использовать NFC/QR-отметку и offline-first синхронизацию. После установки можно открыть нужное мероприятие ссылкой с сайта.</p><p><a class='button primary' href='/download/android/participant.apk'>Скачать APK</a></p></section><section class='panel'><h2>Открыть мероприятие в приложении</h2><ul class='clean-list'>{rows}</ul></section></main></body></html>"""
        self.send_text(html_doc, 200, "text/html; charset=utf-8")


    def home_page(self, db: sqlite3.Connection, query: Dict[str, List[str]]) -> None:
        q = (query.get("q", [""])[0] or "").strip().lower()
        kind = query.get("type", [""])[0]
        where = ["COALESCE(visibility,'PUBLIC')='PUBLIC'"]
        params: List[Any] = []
        if q:
            where.append("(LOWER(event_name) LIKE ? OR LOWER(location) LIKE ? OR LOWER(description) LIKE ?)")
            params.extend([f"%{q}%", f"%{q}%", f"%{q}%"])
        if kind:
            where.append("event_type=?")
            params.append(kind)
        sql = f"""
            SELECT e.*, o.display_name AS organizer_name,
                   (SELECT COUNT(*) FROM participants p WHERE p.event_id=e.event_id) AS participants_count,
                   (SELECT COUNT(*) FROM marks m WHERE m.event_id=e.event_id) AS marks_count
            FROM events e LEFT JOIN organizers o ON o.organizer_id=e.organizer_id
            WHERE {' AND '.join(where)}
            ORDER BY COALESCE(NULLIF(e.start_date,''), e.created_at) DESC
            LIMIT 200
        """
        events = rows_to_dicts(db.execute(sql, params).fetchall())
        types = EVENT_TYPE_CHOICES
        cards = []
        for e in events:
            event_id = urllib.parse.quote(e['event_id'])
            cards.append(f"""<article class='event-card'><h3><a href='/event/{event_id}'>{esc(e['event_name'])}</a></h3><p class='muted'>{esc(e.get('description') or 'Без описания')}</p><div class='meta'><span class='pill'>{esc(e.get('event_type') or 'Событие')}</span><span class='pill'>{esc(e.get('location') or 'Место не указано')}</span><span class='pill'>{esc(e.get('start_date') or 'Дата не указана')}</span></div><p class='muted'>Организатор: {esc(e.get('organizer_name') or '—')} · Участников: {e.get('participants_count') or 0}</p><div class='nav'><a class='button primary' href='/event/{event_id}'>Карточка события</a><a class='button' href='/public/{event_id}'>Live</a><a class='button' href='/public/{event_id}/map'>GPS</a></div></article>""")
        opts = event_type_select_html("type", kind, include_all=True).replace("<select name='type'>", "").replace("</select>", "")
        org = self.current_organizer(db)
        auth = f"<a class='button primary' href='/admin'>Кабинет</a><a class='button' href='/logout'>Выйти</a>" if org else "<a class='button primary' href='/login'>Вход организатора</a>"
        html_doc = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Мобильная отметка</title>{self.site_css()}</head><body><main class='site'><header class='topbar'><a class='brand' href='/'>Мобильная отметка</a><nav class='nav'><a class='button' href='/participant'>PWA участника</a>{auth}</nav></header><section class='hero-site'><h1>Календарь стартов, отметка КП и live GPS</h1><p>Публичная страница мероприятий, онлайн-результаты, GPS-трансляции и кабинет подтверждённых организаторов.</p></section><section class='search-panel'><form class='filters' method='get' action='/'><input name='q' value='{esc(q)}' placeholder='Найти мероприятие, город, организатора'><select name='type'>{opts}</select><button class='primary'>Искать</button><a class='button' href='/'>Сброс</a></form></section><section class='grid'>{''.join(cards) if cards else '<div class="panel"><h2>Мероприятий пока нет</h2><p class="muted">Когда организаторы создадут публичные события, они появятся здесь.</p></div>'}</section></main></body></html>"""
        self.send_text(html_doc, 200, "text/html; charset=utf-8")

    def event_card_page(self, db: sqlite3.Connection, event_id: str) -> None:
        row = db.execute(
            """
            SELECT e.*, o.display_name AS organizer_name, o.organization AS organizer_org
            FROM events e
            LEFT JOIN organizers o ON o.organizer_id=e.organizer_id
            WHERE e.event_id=? AND COALESCE(e.visibility,'PUBLIC')='PUBLIC'
            """,
            (event_id,),
        ).fetchone()
        if not row:
            raise HttpError(404, "EVENT_NOT_FOUND", "Мероприятие не найдено")
        event = row_to_dict(row)
        event_id_q = urllib.parse.quote(event_id)
        participants_count = db.execute("SELECT COUNT(*) AS c FROM participants WHERE event_id=?", (event_id,)).fetchone()["c"]
        marks_count = db.execute("SELECT COUNT(*) AS c FROM marks WHERE event_id=?", (event_id,)).fetchone()["c"]
        tracks_count = db.execute("SELECT COUNT(*) AS c FROM track_points WHERE event_id=?", (event_id,)).fetchone()["c"]
        courses = rows_to_dicts(db.execute("SELECT * FROM courses WHERE event_id=? ORDER BY course_id", (event_id,)).fetchall())
        groups = rows_to_dicts(db.execute(
            """
            SELECT COALESCE(NULLIF(group_name,''), COALESCE(NULLIF(course_id,''),'Без группы')) AS group_name,
                   COUNT(*) AS participants_count
            FROM participants
            WHERE event_id=?
            GROUP BY COALESCE(NULLIF(group_name,''), COALESCE(NULLIF(course_id,''),'Без группы'))
            ORDER BY group_name
            """,
            (event_id,),
        ).fetchall())
        controls_count = db.execute("SELECT COUNT(*) AS c FROM control_points WHERE event_id=?", (event_id,)).fetchone()["c"]
        placed_count = db.execute("SELECT COUNT(*) AS c FROM control_points WHERE event_id=? AND lat IS NOT NULL AND lon IS NOT NULL", (event_id,)).fetchone()["c"]
        other = rows_to_dicts(db.execute(
            """
            SELECT event_id,event_name,start_date,location,event_type
            FROM events
            WHERE event_id<>? AND COALESCE(visibility,'PUBLIC')='PUBLIC'
              AND (event_type=? OR location=?)
            ORDER BY COALESCE(NULLIF(start_date,''), created_at) DESC
            LIMIT 6
            """,
            (event_id, event.get("event_type") or "", event.get("location") or ""),
        ).fetchall())
        pwa_path = self.pwa_connect_path(event)
        join_path = self.join_event_path(event)
        join_url = self.join_event_url_for_request(event)
        android_open_path = "/android/open/" + urllib.parse.quote(event_id)
        android_download_path = "/download/android/participant.apk"
        pwa_qr = svg_data_uri(qr_svg(join_url, box_size=5, border=3))
        courses_html = []
        if courses:
            for c in courses:
                cid = str(c.get('course_id') or '')
                cc = rows_to_dicts(db.execute(
                    """
                    SELECT cc.sequence, cc.cp_id, cp.cp_name, cc.is_finish
                    FROM course_controls cc
                    LEFT JOIN control_points cp ON cp.event_id=cc.event_id AND cp.cp_id=cc.cp_id
                    WHERE cc.event_id=? AND cc.course_id=?
                    ORDER BY cc.sequence
                    """,
                    (event_id, cid),
                ).fetchall())
                route = ' → '.join([esc(str(x.get('cp_name') or x.get('cp_id') or '')) for x in cc]) or 'КП не заданы'
                courses_html.append(f"<li><strong>{esc(c.get('course_name') or cid)}</strong><br><span class='muted'>{route}</span></li>")
        else:
            courses_html.append("<li class='muted'>Дистанции пока не опубликованы.</li>")
        groups_html = ''.join([f"<li>{esc(g['group_name'])} <span class='muted'>— {g['participants_count']} уч.</span></li>" for g in groups]) or "<li class='muted'>Участники пока не добавлены.</li>"
        other_html = ''.join([f"<li><a href='/event/{urllib.parse.quote(o['event_id'])}'>{esc(o['start_date'] or '')} — {esc(o['event_name'])}</a><br><span class='muted'>{esc(o.get('location') or '')}</span></li>" for o in other]) or "<li class='muted'>Похожих событий пока нет.</li>"
        description = esc(event.get('description') or 'Описание мероприятия пока не заполнено организатором.')
        registration_text = "Открыта через PWA" if event.get('event_token') else "Не настроена"
        html_doc = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{esc(event['event_name'])}</title>{self.site_css()}{self.event_card_css()}</head><body><main class='site event-page'><header class='topbar'><a class='brand' href='/'>Мобильная отметка</a><nav class='nav'><a class='button' href='/'>Все мероприятия</a><a class='button' href='{esc(pwa_path)}'>PWA участника</a><a class='button' href='/public/{event_id_q}'>Live</a><a class='button' href='/public/{event_id_q}/map'>GPS</a><a class='button primary' href='/login'>Организаторам</a></nav></header><div class='breadcrumbs'><a href='/'>События</a> » {esc(event['event_name'])}</div><section class='event-hero'><div class='event-side'><div class='creator-card'><div class='mini-title'>Событие создал</div><strong>{esc(event.get('organizer_name') or 'Организатор')}</strong><p class='muted'>{esc(event.get('organizer_org') or '')}</p></div></div><div class='event-main'><div class='event-date'>{esc(event.get('start_date') or 'Дата не указана')} &nbsp; <span>{esc(event.get('location') or 'Место не указано')}</span></div><h1>{esc(event['event_name'])}</h1><div class='event-tags'><span>{esc(event.get('event_type') or 'Событие')}</span><span>GPS-трансляция</span></div><p class='registration'>{registration_text}</p><div class='event-actions'><a class='button primary' href='{esc(pwa_path)}'>Открыть PWA участника</a><a class='button primary' href='{esc(android_open_path)}'>Открыть Android-приложение</a><a class='button' href='{esc(android_download_path)}'>Скачать APK</a><a class='button' href='/team/event/{event_id_q}'>Подать заявку</a><a class='button' href='/public/{event_id_q}'>Live</a><a class='button' href='/public/{event_id_q}/map'>GPS</a><a class='button' href='/public/{event_id_q}/tv'>Live-табло</a></div></div></section><nav class='event-tabs'><a href='#info'>Инфо</a><a href='/team/event/{event_id_q}'>Заявка</a><a href='#participants'>Участники {participants_count}</a><a href='/public/{event_id_q}'>Live</a><a href='/public/{event_id_q}/map'>GPS-трансляция</a><a href='/public/{event_id_q}/tv'>Live-табло</a></nav><section class='event-layout'><div class='event-content'><section id='info' class='panel'><h2>Информация</h2><p>{description}</p><div class='info-grid'><div><span class='muted'>Дата</span><strong>{esc(event.get('start_date') or '—')}</strong></div><div><span class='muted'>Место</span><strong>{esc(event.get('location') or '—')}</strong></div><div><span class='muted'>Формат старта</span><strong>{esc(event.get('start_mode') or '—')}</strong></div><div><span class='muted'>Контрольное время</span><strong>{fmt_seconds(event.get('max_course_time_sec'))}</strong></div></div></section><section class='panel'><h2>Программа мероприятий</h2><ul class='clean-list'><li>{esc(event.get('start_date') or 'Дата уточняется')} — проведение мероприятия, старт и финиш участников.</li></ul></section><section class='panel'><h2>Место проведения</h2><p class='muted'>{esc(event.get('location') or 'Место проведения пока не указано.')}</p></section><section class='panel'><h2>Дистанции</h2><ul class='clean-list'>{''.join(courses_html)}</ul></section><section id='participants' class='panel'><h2>Участвующие группы</h2><ul class='clean-list'>{groups_html}</ul><p class='muted'>Возраст и группы берутся из импортированных участников или настроек дистанций.</p></section></div><aside class='event-aside'><section class='panel sticky'><h2>Подключение участника</h2><img class='event-qr' src='{pwa_qr}' alt='QR PWA'><p class='muted'>QR ведёт на универсальную страницу подключения: Android-приложение, APK или PWA.</p><a class='button primary wide' href='{esc(pwa_path)}'>Перейти в PWA</a><a class='button wide' href='{esc(android_open_path)}'>Открыть Android</a><a class='button wide' href='{esc(android_download_path)}'>Скачать APK</a></section><section class='panel'><h2>Другие события</h2><ul class='clean-list'>{other_html}</ul></section></aside></section></main></body></html>"""
        self.send_text(html_doc, 200, "text/html; charset=utf-8")

    def event_card_css(self) -> str:
        return """<style>.event-page{max-width:1220px}.breadcrumbs{color:var(--muted);margin:6px 0 16px}.event-hero{display:grid;grid-template-columns:260px 1fr;gap:20px;background:#fff;border:1px solid var(--line);border-radius:26px;box-shadow:var(--shadow);padding:22px;margin-bottom:16px}.creator-card{background:#f8fbff;border:1px solid var(--line);border-radius:20px;padding:16px}.mini-title{text-transform:uppercase;letter-spacing:.06em;font-size:12px;color:var(--muted);margin-bottom:8px}.event-date{color:var(--muted);font-weight:700}.event-main h1{font-size:clamp(30px,5vw,48px);margin:10px 0}.event-tags{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}.event-tags span{background:#edf4ff;color:#0d47a1;border-radius:999px;padding:7px 11px;font-size:13px;font-weight:800}.registration{font-weight:900;color:#c2410c}.event-actions{display:flex;gap:10px;flex-wrap:wrap;margin-top:14px}.event-tabs{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0}.event-tabs a{background:#fff;border:1px solid var(--line);border-radius:999px;padding:10px 14px;font-weight:800}.event-layout{display:grid;grid-template-columns:1fr 330px;gap:18px;align-items:start}.event-content .panel,.event-aside .panel{box-shadow:var(--shadow)}.info-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-top:14px}.info-grid div{background:#f8fbff;border:1px solid var(--line);border-radius:16px;padding:14px}.info-grid span{display:block;font-size:13px}.info-grid strong{display:block;margin-top:6px;font-size:18px}.clean-list{padding-left:20px}.clean-list li{margin:8px 0}.event-qr{width:100%;max-width:260px;background:#fff;border:1px solid var(--line);border-radius:16px;padding:10px}.wide{display:block;text-align:center}.sticky{position:sticky;top:16px}@media(max-width:900px){.event-hero{grid-template-columns:1fr}.event-layout{grid-template-columns:1fr}.info-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.sticky{position:static}}@media(max-width:560px){.info-grid{grid-template-columns:1fr}.event-actions .button{width:100%;text-align:center}}</style>"""

    def organizer_request(self, db: sqlite3.Connection, form: Dict[str, str]) -> None:
        email = (form.get("email") or "").lower().strip()
        password = form.get("password") or ""
        display_name = form.get("display_name") or email
        if not email or not password:
            raise HttpError(400, "BAD_REQUEST", "Укажите email и пароль")
        db.execute(
            """
            INSERT INTO organizers(organizer_id,email,password_hash,display_name,organization,is_confirmed,is_admin,created_at)
            VALUES(?,?,?,?,?,0,0,?)
            ON CONFLICT(email) DO UPDATE SET display_name=excluded.display_name, organization=excluded.organization
            """,
            (new_id("org"), email, password_hash(password), display_name, form.get("organization") or "", utc_now()),
        )

    def confirm_organizer(self, db: sqlite3.Connection, organizer_id: str) -> None:
        db.execute("UPDATE organizers SET is_confirmed=1, confirmed_at=? WHERE organizer_id=?", (utc_now(), organizer_id))


    def decode_uploaded_text(self, data: bytes) -> str:
        for enc in ("utf-8-sig", "cp1251", "utf-16", "latin1"):
            try:
                return data.decode(enc)
            except Exception:
                continue
        return data.decode("utf-8", errors="replace")

    def parse_multipart_form(self, raw: bytes, content_type: str) -> Dict[str, str]:
        form: Dict[str, str] = {}
        marker = "boundary="
        if marker not in content_type:
            return form
        boundary = content_type.split(marker, 1)[1].split(";", 1)[0].strip().strip('"')
        if not boundary:
            return form
        sep = ("--" + boundary).encode("utf-8")
        for part in raw.split(sep):
            part = part.strip(b"\r\n")
            if not part or part == b"--" or b"\r\n\r\n" not in part:
                continue
            header_raw, body = part.split(b"\r\n\r\n", 1)
            if body.endswith(b"\r\n"):
                body = body[:-2]
            if body.endswith(b"--"):
                body = body[:-2]
            headers = header_raw.decode("utf-8", errors="replace")
            name = ""
            for item in headers.split(";"):
                item = item.strip()
                if item.startswith("name="):
                    name = item.split("=", 1)[1].strip().strip('"')
                    break
            if not name:
                continue
            form[name] = self.decode_uploaded_text(body)
        return form

    def parsed(self) -> Tuple[str, Dict[str, List[str]]]:
        p = urllib.parse.urlparse(self.path)
        return p.path, urllib.parse.parse_qs(p.query)

    def token(self, query: Dict[str, List[str]], data: Optional[Dict[str, Any]] = None) -> str:
        if data and data.get("event_token"):
            return str(data.get("event_token"))
        return query.get("token", [""])[0]

    def handle_error(self, exc: Exception) -> None:
        # The mobile client can leave the cellular network after its request was
        # committed but before it receives the response. There is nobody left to
        # send an error to, and a second write only produces another BrokenPipe.
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError)):
            self.log_message("client disconnected before response: %s", exc)
            return
        path, _query = self.parsed()
        if path.startswith("/admin"):
            msg = exc.message if isinstance(exc, HttpError) else str(exc)
            self.send_text(self.error_page(msg), 500 if not isinstance(exc, HttpError) else exc.status, "text/html; charset=utf-8")
            return
        if isinstance(exc, HttpError):
            self.send_json({"ok": False, "code": exc.code, "message": exc.message}, exc.status)
        else:
            self.send_json({"ok": False, "code": "SERVER_ERROR", "message": str(exc)}, 500)

    def do_GET(self) -> None:  # noqa: N802
        try:
            path, query = self.parsed()
            with connect() as db:
                if self.serve_participant_pwa(path):
                    return
                if self.serve_android_apk(path):
                    return
                if path == "/android":
                    self.android_download_page(db, query)
                    return
                if path.startswith("/android/open/"):
                    parts = path.strip("/").split("/")
                    if len(parts) == 3:
                        self.android_open_page(db, parts[2])
                        return
                if path.startswith("/join/"):
                    parts = path.strip("/").split("/")
                    if len(parts) == 2:
                        self.join_event_page(db, parts[1])
                        return
                if path == "/":
                    self.home_page(db, query)
                    return
                if path.startswith("/pwa/"):
                    parts = path.strip("/").split("/")
                    if len(parts) == 2:
                        self.pwa_redirect(db, parts[1])
                        return
                if path == "/login":
                    self.login_page(db, query)
                    return
                if path == "/auth/yandex/start":
                    self.yandex_start(query.get("role", ["team"])[0], query.get("return_to", [""])[0])
                    return
                if path == "/auth/yandex/callback":
                    self.yandex_callback(db, query)
                    return
                if path == "/team/login":
                    self.team_login_page(db, query)
                    return
                if path == "/team/register":
                    self.team_register_page(db, query)
                    return
                if path == "/team/verify":
                    self.team_verify_page(db, query)
                    return
                if path == "/team/logout":
                    if not self.current_team_representative(db):
                        self.clear_team_cookie_and_redirect("/")
                        return
                    self.send_text(
                        "<!doctype html><html lang='ru'><head><meta charset='utf-8'><title>Выход</title>"
                        + self.site_css()
                        + "</head><body><main class='site'><section class='auth-card'><h1>Выйти из кабинета?</h1>"
                        + "<form method='post' action='/team/logout'><button class='primary' type='submit'>Выйти</button></form>"
                        + "<p><a class='button' href='/team'>Отмена</a></p></section></main></body></html>",
                        200,
                        "text/html; charset=utf-8",
                    )
                    return
                if path == "/team":
                    rep = self.current_team_representative(db)
                    if not rep:
                        self.redirect("/team/login")
                        return
                    self.team_dashboard_page(db, query, rep)
                    return
                if path.startswith("/team/event/"):
                    parts = path.strip("/").split("/")
                    if len(parts) == 3:
                        rep = self.current_team_representative(db)
                        if not rep:
                            self.redirect("/team/login?msg=" + urllib.parse.quote("Сначала войдите как представитель команды"))
                            return
                        self.team_event_entry_page(db, parts[2], rep, query)
                        return
                if path.startswith("/event/"):
                    parts = path.strip("/").split("/")
                    if len(parts) == 2:
                        self.event_card_page(db, parts[1])
                        return
                if path.startswith("/timing-lite/"):
                    parts = path.strip("/").split("/")
                    if len(parts) == 2:
                        self.web_timing_page(db, parts[1], query)
                        return
                if path.startswith("/timing/"):
                    parts = path.strip("/").split("/")
                    if len(parts) == 2:
                        self.web_timing_page(db, parts[1], query)
                        return
                if path == "/organizer-app/connect":
                    self.organizer_app_connect_page(db, query)
                    return
                if path == "/api/organizer/mobile/events":
                    token = query.get("token", [""])[0]
                    org = self.require_mobile_organizer(db, token)
                    self.send_json({"ok": True, "events": self.organizer_mobile_events(db, org)})
                    return
                if path == "/api/organizer/mobile/timing-links":
                    token = query.get("token", [""])[0]
                    event_id = query.get("event_id", [""])[0]
                    org = self.require_mobile_organizer(db, token)
                    event = get_event(db, event_id)
                    if not event:
                        raise HttpError(404, "EVENT_NOT_FOUND", "Событие не найдено")
                    if not self.event_belongs_to_organizer(event, org):
                        raise HttpError(403, "FORBIDDEN", "Нет доступа к событию")
                    self.send_json({"ok": True, "event": event, "links": self.organizer_mobile_timing_links(db, event)})
                    return
                if path == "/api/organizer/mobile/issues":
                    token = query.get("token", [""])[0]
                    event_id = query.get("event_id", [""])[0]
                    org = self.require_mobile_organizer(db, token)
                    self.send_json({"ok": True, "marks": self.organizer_mobile_issue_marks(db, org, event_id)})
                    return
                if path == "/api/organizer/mobile/participant/marks":
                    token = query.get("token", [""])[0]
                    event_id = query.get("event_id", [""])[0]
                    participant_id = query.get("participant_id", [""])[0]
                    org = self.require_mobile_organizer(db, token)
                    marks = self.organizer_mobile_participant_marks(db, org, event_id, participant_id)
                    self.send_json({"ok": True, "marks": marks})
                    return
                if path == "/logout":
                    if not self.current_organizer(db):
                        self.clear_session_cookie_and_redirect("/")
                        return
                    self.send_text(
                        "<!doctype html><html lang='ru'><head><meta charset='utf-8'><title>Выход</title>"
                        + self.site_css()
                        + "</head><body><main class='site'><section class='auth-card'><h1>Выйти из кабинета?</h1>"
                        + "<form method='post' action='/logout'><button class='primary' type='submit'>Выйти</button></form>"
                        + "<p><a class='button' href='/admin'>Отмена</a></p></section></main></body></html>",
                        200,
                        "text/html; charset=utf-8",
                    )
                    return
                if path == "/organizer":
                    self.redirect("/admin")
                    return
                if path == "/admin":
                    org = self.require_organizer(db)
                    self.admin_page(db, query, org)
                    return
                if path == "/admin/account":
                    org = self.require_organizer(db)
                    self.organizer_account_page(db, query, org)
                    return
                if path == "/admin/event-backup.json":
                    org = self.require_organizer(db)
                    event_id = query.get("event_id", [""])[0]
                    event = get_event(db, event_id)
                    if not event:
                        raise HttpError(404, "EVENT_NOT_FOUND", "Событие не найдено")
                    if not self.event_belongs_to_organizer(event, org):
                        raise HttpError(403, "FORBIDDEN", "Нет доступа к событию")
                    self.send_event_backup_json(db, event_id)
                    return
                if path == "/admin/results-export.xml":
                    org = self.require_organizer(db)
                    event_id = query.get("event_id", [""])[0]
                    event = get_event(db, event_id)
                    if not event:
                        raise HttpError(404, "EVENT_NOT_FOUND", "Событие не найдено")
                    if not self.event_belongs_to_organizer(event, org):
                        raise HttpError(403, "FORBIDDEN", "Нет доступа к событию")
                    self.send_resultlist_xml(db, event_id)
                    return
                if path == "/admin/qr.svg":
                    payload = query.get("payload", [""])[0]
                    self.send_text(qr_svg(payload), 200, "image/svg+xml; charset=utf-8")
                    return
                if path == "/admin/qr-print":
                    self.admin_qr_print_page(db, query)
                    return
                if path == "/api/health":
                    self.send_json({"ok": True, "time": utc_now(), "server_time_epoch_ms": utc_epoch_ms()})
                    return
                if path == "/api/time":
                    self.send_json({"ok": True, "server_time_utc": utc_now(), "server_time_epoch_ms": utc_epoch_ms()})
                    return
                if path == "/api/replication/status":
                    self.replication_require_token(query)
                    self.send_json({"ok": True, "time": utc_now(), "tables": REPLICATION_TABLES})
                    return
                if path == "/api/replication/export":
                    self.replication_export(db, query)
                    return
                if path.startswith("/public/"):
                    parts = path.strip("/").split("/")
                    if len(parts) == 2:
                        self.public_cards_live_page(db, parts[1])
                        return
                    if len(parts) == 3 and parts[2] == "live":
                        self.public_cards_live_page(db, parts[1])
                        return
                    if len(parts) == 3 and parts[2] == "map":
                        self.public_event_map_page(db, parts[1])
                        return
                    if len(parts) == 3 and parts[2] == "tv":
                        self.public_tv_board_page(db, parts[1])
                        return
                    if len(parts) == 3 and parts[2] == "stages":
                        self.public_stage_results_page(db, parts[1])
                        return
                    if len(parts) == 4 and parts[2] == "participant":
                        self.public_participant_page(db, parts[1], parts[3])
                        return
                if path.startswith("/api/public/events/"):
                    parts = path.strip("/").split("/")
                    if len(parts) == 5 and parts[4] == "results":
                        self.send_json({"ok": True, **self.public_results_payload(db, parts[3])})
                        return
                    if len(parts) == 5 and parts[4] == "track":
                        participant_id = query.get("participant_id", [""])[0]
                        self.send_json({"ok": True, "track": self.public_track_payload(db, parts[3], participant_id)})
                        return
                    if len(parts) == 5 and parts[4] == "stages":
                        self.send_json({"ok": True, **self.stage_results_payload(db, parts[3])})
                        return
                if path == "/api/events":
                    rows = db.execute("SELECT event_id,event_name,start_mode,created_at FROM events ORDER BY created_at DESC").fetchall()
                    self.send_json({"ok": True, "events": rows_to_dicts(rows)})
                    return
                if path.startswith("/api/events/"):
                    parts = path.strip("/").split("/")
                    if len(parts) >= 3:
                        event_id = parts[2]
                        event = require_event_token(db, event_id, self.token(query))
                        if len(parts) == 3:
                            cps = db.execute("SELECT * FROM control_points WHERE event_id=? ORDER BY COALESCE(order_index,999999), cp_id", (event_id,)).fetchall()
                            courses = db.execute("SELECT * FROM courses WHERE event_id=? ORDER BY course_id", (event_id,)).fetchall()
                            course_controls = db.execute(
                                "SELECT * FROM course_controls WHERE event_id=? ORDER BY course_id, sequence",
                                (event_id,),
                            ).fetchall()
                            group_course_settings = db.execute(
                                "SELECT * FROM group_course_settings WHERE event_id=? ORDER BY group_name",
                                (event_id,),
                            ).fetchall()
                            self.send_json({
                                "ok": True,
                                "event": event,
                                "control_points": rows_to_dicts(cps),
                                "courses": rows_to_dicts(courses),
                                "course_controls": rows_to_dicts(course_controls),
                                "group_course_settings": rows_to_dicts(group_course_settings),
                                "server_time_utc": utc_now(),
                                "server_time_epoch_ms": utc_epoch_ms(),
                            })
                            return
                        if len(parts) == 6 and parts[3] == "participants" and parts[4] == "by-bib":
                            bib = to_int(parts[5], -1)
                            row = db.execute("SELECT * FROM participants WHERE event_id=? AND bib_number=?", (event_id, bib)).fetchone()
                            if not row:
                                self.send_json({"ok": True, "found": False})
                                return
                            participant = row_to_dict(row)
                            self.send_json({
                                "ok": True,
                                "found": True,
                                "participant": participant,
                                "event": event,
                                **get_course_bundle(db, event_id, str(participant.get("course_id") or "")),
                                "server_time_utc": utc_now(),
                                "server_time_epoch_ms": utc_epoch_ms(),
                            })
                            return
                        if len(parts) == 5 and parts[3] == "marks" and parts[4] == "export.csv":
                            self.export_csv(db, event_id)
                            return
                        if len(parts) == 5 and parts[3] == "marks" and parts[4] == "export.json":
                            rows = db.execute("SELECT * FROM marks WHERE event_id=? ORDER BY participant_id,timestamp_device", (event_id,)).fetchall()
                            self.send_json({"ok": True, "marks": rows_to_dicts(rows)})
                            return
                        if len(parts) == 5 and parts[3] == "gps" and parts[4] == "live.json":
                            self.send_json({"ok": True, **self.gps_live_bundle(db, event_id)})
                            return
                        if len(parts) == 5 and parts[3] == "timing" and parts[4] == "bundle":
                            self.send_json({"ok": True, **self.timing_bundle(db, event_id)})
                            return
                raise HttpError(404, "NOT_FOUND", "Маршрут не найден")
        except Exception as exc:
            self.handle_error(exc)

    def do_POST(self) -> None:  # noqa: N802
        try:
            path, query = self.parsed()
            if path == "/api/organizer/mobile/login":
                data = self.read_json()
                with connect() as db:
                    self.send_json(self.organizer_mobile_login(db, data))
                return

            if path == "/logout":
                form = self.read_form()
                with connect() as db:
                    self.require_organizer(db)
                    self.require_csrf(db, form)
                    db.execute(
                        "DELETE FROM organizer_sessions WHERE session_id=?",
                        (self.cookie_value("mm_session"),),
                    )
                self.clear_session_cookie_and_redirect("/")
                return

            if path == "/team/logout":
                form = self.read_form()
                with connect() as db:
                    self.require_team_representative(db)
                    self.require_csrf(db, form, team=True)
                    db.execute(
                        "DELETE FROM team_rep_sessions WHERE session_id=?",
                        (self.cookie_value("mm_team_session"),),
                    )
                self.clear_team_cookie_and_redirect("/")
                return

            if path == "/login":
                form = self.read_form()
                with connect() as db:
                    email = (form.get("email") or "").lower().strip()
                    password = form.get("password") or ""
                    row = db.execute("SELECT * FROM organizers WHERE email=?", (email,)).fetchone()
                    if not row or not verify_password(password, row["password_hash"]):
                        self.redirect("/login?msg=" + urllib.parse.quote("Неверный email или пароль"))
                        return
                    if not row["is_confirmed"]:
                        self.redirect("/login?msg=" + urllib.parse.quote("Организатор ещё не подтверждён"))
                        return
                    sid = secrets.token_urlsafe(32)
                    db.execute("INSERT INTO organizer_sessions(session_id,organizer_id,created_at,expires_at,csrf_token,user_agent) VALUES(?,?,?,?,?,?)", (sid, row["organizer_id"], utc_now(), session_expiry(), secrets.token_urlsafe(32), self.headers.get("User-Agent", "")))
                self.set_session_cookie_and_redirect(sid, "/admin")
                return

            if path == "/request-organizer":
                form = self.read_form()
                with connect() as db:
                    self.organizer_request(db, form)
                self.redirect("/login?msg=" + urllib.parse.quote("Заявка отправлена. Дождитесь подтверждения."))
                return

            if path == "/team/register":
                form = self.read_form()
                with connect() as db:
                    link, sent = self.team_register(db, form)
                msg = "Регистрация представителя создана. "
                if sent:
                    msg += "Ссылка подтверждения отправлена на email."
                else:
                    msg += "SMTP не настроен, используйте ссылку подтверждения: " + link
                self.redirect("/team/login?msg=" + urllib.parse.quote(msg))
                return

            if path == "/team/login":
                form = self.read_form()
                with connect() as db:
                    email = (form.get("email") or "").lower().strip()
                    password = form.get("password") or ""
                    row = db.execute("SELECT * FROM team_representatives WHERE email=?", (email,)).fetchone()
                    if not row or not verify_password(password, row["password_hash"]):
                        self.redirect("/team/login?msg=" + urllib.parse.quote("Неверный email или пароль"))
                        return
                    if not row["is_verified"]:
                        self.redirect("/team/login?msg=" + urllib.parse.quote("Email ещё не подтверждён"))
                        return
                    sid = secrets.token_urlsafe(32)
                    db.execute("INSERT INTO team_rep_sessions(session_id,representative_id,created_at,expires_at,csrf_token,user_agent) VALUES(?,?,?,?,?,?)", (sid, row["representative_id"], utc_now(), session_expiry(), secrets.token_urlsafe(32), self.headers.get("User-Agent", "")))
                self.set_team_cookie_and_redirect(sid, "/team")
                return

            if path == "/team/action":
                form = self.read_form()
                with connect() as db:
                    rep = self.require_team_representative(db)
                    self.require_csrf(db, form, team=True)
                    redirect_url = self.handle_team_action(db, form, rep)
                self.redirect(redirect_url)
                return

            if path == "/admin/account":
                form = self.read_form()
                with connect() as db:
                    org = self.require_organizer(db)
                    self.require_csrf(db, form)
                    self.update_organizer_account(db, form, org)
                self.redirect("/admin/account?msg=" + urllib.parse.quote("Профиль обновлён"))
                return

            if path == "/admin/action":
                form = self.read_form()
                with connect() as db:
                    org = self.require_organizer(db)
                    self.require_csrf(db, form)
                    redirect_event = self.handle_admin_action(db, form, org)
                    redirect_tab = form.get("tab") or ""
                if redirect_event:
                    url = f"/admin?event_id={urllib.parse.quote(redirect_event)}"
                    if redirect_tab:
                        url += "&tab=" + urllib.parse.quote(redirect_tab)
                    self.redirect(url)
                else:
                    self.redirect("/admin")
                return

            data = self.read_json()
            with connect() as db:
                if path == "/api/organizer/mobile/events/create":
                    token = str(data.get("organizer_token") or self.token(query, data) or "")
                    org = self.require_mobile_organizer(db, token)
                    data["organizer_id"] = org["organizer_id"]
                    event = self.create_or_update_event(db, data)
                    self.send_json({"ok": True, "event": event, "event_qr": self.event_qr_payload(event), "events": self.organizer_mobile_events(db, org)})
                    return

                if path == "/api/organizer/mobile/participant/status":
                    token = str(data.get("organizer_token") or self.token(query, data) or "")
                    org = self.require_mobile_organizer(db, token)
                    updated = self.organizer_mobile_set_participant_status(db, org, data)
                    self.send_json({"ok": True, "participant": updated})
                    return

                if path == "/api/organizer/mobile/participant/start-time":
                    token = str(data.get("organizer_token") or self.token(query, data) or "")
                    org = self.require_mobile_organizer(db, token)
                    updated = self.organizer_mobile_set_participant_start_time(db, org, data)
                    self.send_json({"ok": True, "participant": updated})
                    return

                if path == "/api/organizer/mobile/participants/save":
                    token = str(data.get("organizer_token") or self.token(query, data) or "")
                    org = self.require_mobile_organizer(db, token)
                    participant = self.organizer_mobile_save_participant(db, org, data)
                    self.send_json({"ok": True, "participant": participant})
                    return

                if path == "/api/organizer/mobile/participants/import":
                    token = str(data.get("organizer_token") or self.token(query, data) or "")
                    org = self.require_mobile_organizer(db, token)
                    result = self.organizer_mobile_import_participants(db, org, data)
                    self.send_json({"ok": True, **result})
                    return

                if path == "/api/organizer/mobile/marks/accept":
                    token = str(data.get("organizer_token") or self.token(query, data) or "")
                    org = self.require_mobile_organizer(db, token)
                    mark = self.organizer_mobile_accept_mark(db, org, data)
                    self.send_json({"ok": True, "mark": mark})
                    return

                if path == "/api/organizer/mobile/control-points/place":
                    token = str(data.get("organizer_token") or self.token(query, data) or "")
                    org = self.require_mobile_organizer(db, token)
                    cp = self.organizer_mobile_place_control(db, org, data)
                    self.send_json({"ok": True, "control_point": cp})
                    return

                if path == "/api/organizer/mobile/control-points/save":
                    token = str(data.get("organizer_token") or self.token(query, data) or "")
                    org = self.require_mobile_organizer(db, token)
                    event = self.organizer_mobile_owned_event(db, org, str(data.get("event_id") or ""))
                    cp, payloads = self.upsert_control_point(db, event, data)
                    self.send_json({"ok": True, "control_point": cp, **payloads})
                    return

                if path == "/api/organizer/mobile/courses/save":
                    token = str(data.get("organizer_token") or self.token(query, data) or "")
                    org = self.require_mobile_organizer(db, token)
                    event = self.organizer_mobile_owned_event(db, org, str(data.get("event_id") or ""))
                    course = self.upsert_course(db, event, data)
                    self.send_json({"ok": True, "course": course, **get_course_bundle(db, event["event_id"], course["course_id"])})
                    return

                if path == "/api/organizer/mobile/courses/control/add":
                    token = str(data.get("organizer_token") or self.token(query, data) or "")
                    org = self.require_mobile_organizer(db, token)
                    event = self.organizer_mobile_owned_event(db, org, str(data.get("event_id") or ""))
                    control = self.add_course_control(db, event, data)
                    self.send_json({"ok": True, "course_control": control, **get_course_bundle(db, event["event_id"], str(data.get("course_id") or ""))})
                    return

                if path == "/api/organizer/mobile/groups/course":
                    token = str(data.get("organizer_token") or self.token(query, data) or "")
                    org = self.require_mobile_organizer(db, token)
                    result = self.organizer_mobile_set_group_course(db, org, data)
                    self.send_json({"ok": True, **result})
                    return

                if path == "/api/organizer/mobile/start-protocol/generate":
                    token = str(data.get("organizer_token") or self.token(query, data) or "")
                    org = self.require_mobile_organizer(db, token)
                    result = self.organizer_mobile_generate_start_protocol(db, org, data)
                    self.send_json({"ok": True, **result})
                    return

                if path == "/api/events":
                    raise HttpError(
                        401,
                        "ORGANIZER_LOGIN_REQUIRED",
                        "Создание соревнования доступно только авторизованному организатору",
                    )

                if path.startswith("/api/events/"):
                    parts = path.strip("/").split("/")
                    if len(parts) >= 3:
                        event_id = parts[2]
                        requested_token = self.token(query, data)
                        allowed_stage_for_post = None
                        if len(parts) == 5 and parts[3] == "stage-results" and parts[4] == "bulk":
                            event, allowed_stage_for_post = self.require_timing_access(db, event_id, requested_token)
                        else:
                            event = require_event_token(db, event_id, requested_token)
                        if len(parts) == 5 and parts[3] == "participants" and parts[4] == "register":
                            participant = self.upsert_participant(db, event_id, data, allow_existing=False)
                            self.send_json({
                                "ok": True,
                                "participant": participant,
                                "event": event,
                                **get_course_bundle(db, event_id, str(participant.get("course_id") or "")),
                                "server_time_utc": utc_now(),
                                "server_time_epoch_ms": utc_epoch_ms(),
                            })
                            return

                        if len(parts) == 4 and parts[3] == "courses":
                            course = self.upsert_course(db, event, data)
                            self.send_json({"ok": True, "course": course, **get_course_bundle(db, event_id, course["course_id"])})
                            return

                        if len(parts) == 6 and parts[3] == "courses" and parts[5] == "controls":
                            data["course_id"] = parts[4]
                            control = self.add_course_control(db, event, data)
                            self.send_json({"ok": True, "course_control": control, **get_course_bundle(db, event_id, parts[4])})
                            return

                        if len(parts) == 4 and parts[3] == "control-points":
                            cp, payloads = self.upsert_control_point(db, event, data)
                            self.send_json({"ok": True, "control_point": cp, **payloads})
                            return

                        if len(parts) == 5 and parts[3] == "marks" and parts[4] == "bulk":
                            accepted = self.save_marks_bulk(db, event, data.get("marks") or [])
                            self.send_json({"ok": True, "accepted": accepted, "server_time_utc": utc_now(), "server_time_epoch_ms": utc_epoch_ms()})
                            return

                        if len(parts) == 5 and parts[3] == "tracks" and parts[4] == "bulk":
                            accepted = self.save_tracks_bulk(db, event, data.get("track_points") or data.get("points") or [])
                            self.send_json({"ok": True, "accepted": accepted, "server_time_utc": utc_now(), "server_time_epoch_ms": utc_epoch_ms()})
                            return

                        if len(parts) == 5 and parts[3] == "stage-results" and parts[4] == "bulk":
                            accepted = self.save_stage_results_bulk(db, event, data.get("results") or data.get("stage_results") or [], allowed_stage_for_post.get("stage_id") if allowed_stage_for_post else None)
                            self.send_json({"ok": True, "accepted": accepted, "server_time_utc": utc_now(), "server_time_epoch_ms": utc_epoch_ms()})
                            return

                        if len(parts) == 5 and parts[3] == "app-events" and parts[4] == "bulk":
                            accepted = self.save_app_events_bulk(db, event_id, data.get("events") or [])
                            self.send_json({"ok": True, "accepted": accepted})
                            return
                raise HttpError(404, "NOT_FOUND", "Маршрут не найден")
        except Exception as exc:
            self.handle_error(exc)

    # ---------------- API helpers ----------------

    def create_or_update_event(self, db: sqlite3.Connection, data: Dict[str, Any]) -> Dict[str, Any]:
        event_name = str(data.get("event_name") or "Новое соревнование")
        event_id = str(data.get("event_id") or new_id("event"))
        token = str(data.get("event_token") or secrets.token_urlsafe(12))
        db.execute(
            """
            INSERT INTO events(event_id,event_name,event_token,server_url,start_mode,finish_cp_id,max_course_time_sec,after_timeout_behavior,min_mark_interval_sec,max_gps_accuracy_m,created_at,organizer_id,visibility,event_type,location,start_date,description)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(event_id) DO UPDATE SET
              event_name=excluded.event_name,
              server_url=excluded.server_url,
              start_mode=excluded.start_mode,
              finish_cp_id=excluded.finish_cp_id,
              max_course_time_sec=excluded.max_course_time_sec,
              after_timeout_behavior=excluded.after_timeout_behavior,
              min_mark_interval_sec=excluded.min_mark_interval_sec,
              max_gps_accuracy_m=excluded.max_gps_accuracy_m,
              organizer_id=COALESCE(NULLIF(events.organizer_id,''), excluded.organizer_id),
              visibility=excluded.visibility,
              event_type=excluded.event_type,
              location=excluded.location,
              start_date=excluded.start_date,
              description=excluded.description
            """,
            (
                event_id,
                event_name,
                token,
                str(data.get("server_url") or public_base_url()),
                str(data.get("start_mode") or "SELF_START"),
                str(data.get("finish_cp_id") or "FINISH"),
                to_int(data.get("max_course_time_sec"), 7200),
                str(data.get("after_timeout_behavior") or "ACCEPT_WITH_LATE_FLAG"),
                to_int(data.get("min_mark_interval_sec"), 10),
                float(data.get("max_gps_accuracy_m") or 100),
                utc_now(),
                str(data.get("organizer_id") or ""),
                str(data.get("visibility") or "PUBLIC"),
                normalize_event_type(data.get("event_type")),
                str(data.get("location") or ""),
                str(data.get("start_date") or ""),
                str(data.get("description") or ""),
            ),
        )
        event = get_event(db, event_id)
        assert event is not None
        return event

    def group_course_map(self, db: sqlite3.Connection, event_id: str) -> Dict[str, str]:
        rows = db.execute("SELECT group_name, course_id FROM group_course_settings WHERE event_id=?", (event_id,)).fetchall()
        return {str(r["group_name"] or ""): str(r["course_id"] or "") for r in rows}

    def course_for_group(self, db: sqlite3.Connection, event_id: str, group_name: str) -> str:
        group_name = str(group_name or "").strip()
        if not group_name:
            return ""
        row = db.execute("SELECT course_id FROM group_course_settings WHERE event_id=? AND group_name=?", (event_id, group_name)).fetchone()
        return str(row["course_id"] or "") if row else ""

    def resolve_participant_course(self, db: sqlite3.Connection, event_id: str, group_name: str, course_id: Any) -> str:
        course_id = str(course_id or "").strip()
        if course_id:
            return course_id
        return self.course_for_group(db, event_id, group_name)

    def upsert_group_course_setting(self, db: sqlite3.Connection, event_id: str, group_name: str, course_id: str, apply_existing: bool = False) -> None:
        group_name = str(group_name or "").strip()
        course_id = str(course_id or "").strip()
        if not group_name:
            raise HttpError(400, "GROUP_REQUIRED", "Укажите название группы")
        db.execute(
            """
            INSERT INTO group_course_settings(event_id,group_name,course_id,updated_at)
            VALUES(?,?,?,?)
            ON CONFLICT(event_id,group_name) DO UPDATE SET course_id=excluded.course_id, updated_at=excluded.updated_at
            """,
            (event_id, group_name, course_id, utc_now()),
        )
        if apply_existing:
            db.execute(
                "UPDATE participants SET course_id=? WHERE event_id=? AND group_name=?",
                (course_id, event_id, group_name),
            )

    def apply_group_course_settings_to_participants(self, db: sqlite3.Connection, event_id: str, overwrite: bool = False) -> int:
        mappings = self.group_course_map(db, event_id)
        if not mappings:
            return 0
        rows = db.execute("SELECT participant_id,group_name,course_id FROM participants WHERE event_id=?", (event_id,)).fetchall()
        count = 0
        for r in rows:
            g = str(r["group_name"] or "")
            c = mappings.get(g, "")
            if not c:
                continue
            if overwrite or not str(r["course_id"] or "").strip():
                db.execute("UPDATE participants SET course_id=? WHERE participant_id=?", (c, r["participant_id"]))
                count += 1
        return count


    def upsert_participant(self, db: sqlite3.Connection, event_id: str, data: Dict[str, Any], allow_existing: bool = True) -> Dict[str, Any]:
        bib = data.get("bib_number")
        if bib in (None, ""):
            max_bib = db.execute("SELECT MAX(bib_number) AS m FROM participants WHERE event_id=?", (event_id,)).fetchone()["m"]
            bib = int(max_bib or 0) + 1
        else:
            bib = to_int(bib, 0)
        if bib <= 0:
            raise HttpError(400, "BAD_BIB", "Нагрудный номер должен быть больше нуля")
        participant_id = str(data.get("participant_id") or new_id("p"))
        if not str(data.get("course_id") or "").strip():
            data["course_id"] = self.resolve_participant_course(db, event_id, data.get("group_name") or "", data.get("course_id"))
        sql_conflict = """
            ON CONFLICT(event_id, bib_number) DO UPDATE SET
              last_name=excluded.last_name, first_name=excluded.first_name, middle_name=excluded.middle_name,
              birth_date=excluded.birth_date, gender=excluded.gender, group_name=excluded.group_name,
              organization=excluded.organization, qualification=excluded.qualification, team_number=excluded.team_number,
              birth_year=excluded.birth_year, chip_number=excluded.chip_number, wo_aux=excluded.wo_aux,
              territory=excluded.territory, course_id=excluded.course_id, participant_color=excluded.participant_color, planned_start_time=excluded.planned_start_time,
              registration_type=excluded.registration_type, device_id=excluded.device_id, status=excluded.status
        """ if allow_existing else ""
        db.execute(
            f"""
            INSERT INTO participants(participant_id,event_id,bib_number,last_name,first_name,middle_name,birth_date,gender,group_name,organization,qualification,team_number,birth_year,chip_number,wo_aux,territory,course_id,participant_color,planned_start_time,registration_type,device_id,status,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            {sql_conflict}
            """,
            (
                participant_id,
                event_id,
                bib,
                str(data.get("last_name") or ""),
                str(data.get("first_name") or ""),
                str(data.get("middle_name") or ""),
                str(data.get("birth_date") or ""),
                str(data.get("gender") or ""),
                str(data.get("group_name") or ""),
                str(data.get("organization") or ""),
                str(data.get("qualification") or ""),
                str(data.get("team_number") or ""),
                str(data.get("birth_year") or ""),
                str(data.get("chip_number") or ""),
                str(data.get("wo_aux") or ""),
                str(data.get("territory") or ""),
                str(data.get("course_id") or ""),
                normalize_hex_color(data.get("participant_color") or ""),
                str(data.get("planned_start_time") or ""),
                str(data.get("registration_type") or "SELF_REGISTERED"),
                str(data.get("device_id") or ""),
                str(data.get("status") or "REGISTERED"),
                utc_now(),
            ),
        )
        row = db.execute("SELECT * FROM participants WHERE event_id=? AND bib_number=?", (event_id, bib)).fetchone()
        return row_to_dict(row)

    def upsert_control_point(self, db: sqlite3.Connection, event: Dict[str, Any], data: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        event_id = event["event_id"]
        cp_id = str(data.get("cp_id") or "").strip()
        if not cp_id:
            raise HttpError(400, "CP_ID_REQUIRED", "Не указан номер КП")
        is_finish = 1 if str(data.get("is_finish") or "").lower() in ("1", "true", "on", "yes", "да") or data.get("is_finish") is True else 0
        db.execute(
            """
            INSERT INTO control_points(event_id,cp_id,cp_name,lat,lon,radius_m,order_index,is_finish,min_time_from_previous_sec,placement_accuracy_m,placed_at,placed_by_device,placement_source,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(event_id,cp_id) DO UPDATE SET
              cp_name=excluded.cp_name, lat=COALESCE(excluded.lat,control_points.lat), lon=COALESCE(excluded.lon,control_points.lon), radius_m=excluded.radius_m,
              order_index=excluded.order_index, is_finish=excluded.is_finish,
              min_time_from_previous_sec=excluded.min_time_from_previous_sec,
              placement_accuracy_m=COALESCE(excluded.placement_accuracy_m,control_points.placement_accuracy_m),
              placed_at=CASE WHEN excluded.lat IS NOT NULL AND excluded.lon IS NOT NULL THEN excluded.placed_at ELSE control_points.placed_at END,
              placed_by_device=CASE WHEN excluded.lat IS NOT NULL AND excluded.lon IS NOT NULL THEN excluded.placed_by_device ELSE control_points.placed_by_device END,
              placement_source=CASE WHEN excluded.lat IS NOT NULL AND excluded.lon IS NOT NULL THEN excluded.placement_source ELSE control_points.placement_source END
            """,
            (
                event_id,
                cp_id,
                str(data.get("cp_name") or cp_id),
                to_float(data.get("lat")),
                to_float(data.get("lon")),
                float(to_float(data.get("radius_m")) or 35),
                to_int(data.get("order_index"), 0) if data.get("order_index") not in (None, "") else None,
                is_finish,
                to_int(data.get("min_time_from_previous_sec"), 0) if data.get("min_time_from_previous_sec") not in (None, "") else None,
                to_float(data.get("placement_accuracy_m")),
                str(data.get("placed_at") or (utc_now() if data.get("lat") not in (None, "") and data.get("lon") not in (None, "") else "")),
                str(data.get("placed_by_device") or ""),
                str(data.get("placement_source") or "JUDGE_APP"),
                utc_now(),
            ),
        )
        cp = db.execute("SELECT * FROM control_points WHERE event_id=? AND cp_id=?", (event_id, cp_id)).fetchone()
        cp_dict = row_to_dict(cp)
        # cp_payload is intentionally the reusable QR payload for backward compatibility.
        # Use cp_nfc_payload when writing an NFC tag.
        return cp_dict, {
            "cp_payload": cp_qr_payload(cp_dict),
            "cp_qr_payload": cp_qr_payload(cp_dict),
            "cp_nfc_payload": cp_nfc_payload(event, cp_dict),
        }

    def upsert_course(self, db: sqlite3.Connection, event: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
        event_id = event["event_id"]
        course_name = str(data.get("course_name") or "").strip()
        session_date = str(data.get("session_date") or "").strip()
        session_time = str(data.get("session_time") or "").strip()
        session_name = str(data.get("session_name") or "").strip()
        if not session_name:
            session_name = " ".join([x for x in [session_date, session_time, course_name] if x]).strip()
        if not course_name:
            course_name = "Дистанция"

        course_id = str(data.get("course_id") or "").strip()
        if not course_id:
            base = slugify_id("_".join([session_date, session_time, course_name]), "course")
            course_id = base
            n = 2
            while db.execute("SELECT 1 FROM courses WHERE event_id=? AND course_id=?", (event_id, course_id)).fetchone():
                course_id = f"{base}_{n}"
                n += 1

        session_id = str(data.get("session_id") or "").strip()
        if not session_id:
            session_id = slugify_id("_".join([session_date, session_time, session_name or course_name]), "session")

        course_type = str(data.get("course_type") or "ORDERED").strip().upper()
        if course_type not in ("ORDERED", "CHOICE"):
            raise HttpError(400, "BAD_COURSE_TYPE", "Тип дистанции должен быть ORDERED или CHOICE")
        choice_mode = str(data.get("choice_mode") or "TARGET_COUNT").strip().upper()
        if choice_mode not in ("TARGET_COUNT", "ALL_CONTROLS"):
            raise HttpError(400, "BAD_CHOICE_MODE", "Режим выбора должен быть TARGET_COUNT или ALL_CONTROLS")
        target_control_count = to_int(data.get("target_control_count"), 0)
        if course_type == "CHOICE" and choice_mode == "TARGET_COUNT" and target_control_count <= 0:
            raise HttpError(400, "TARGET_COUNT_REQUIRED", "Укажите количество КП, которое нужно собрать")
        default_control_score = max(0, to_int(data.get("default_control_score"), 1))
        late_penalty = max(0, to_int(data.get("late_penalty_per_started_minute"), 0))

        db.execute(
            """
            INSERT INTO courses(event_id,course_id,course_name,session_id,session_name,session_date,session_time,session_order,finish_cp_id,max_course_time_sec,course_type,choice_mode,target_control_count,default_control_score,late_penalty_per_started_minute,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(event_id,course_id) DO UPDATE SET
              course_name=excluded.course_name,
              session_id=excluded.session_id,
              session_name=excluded.session_name,
              session_date=excluded.session_date,
              session_time=excluded.session_time,
              session_order=excluded.session_order,
              finish_cp_id=excluded.finish_cp_id,
              max_course_time_sec=excluded.max_course_time_sec,
              course_type=excluded.course_type,
              choice_mode=excluded.choice_mode,
              target_control_count=excluded.target_control_count,
              default_control_score=excluded.default_control_score,
              late_penalty_per_started_minute=excluded.late_penalty_per_started_minute
            """,
            (
                event_id,
                course_id,
                course_name,
                session_id,
                session_name,
                session_date,
                session_time,
                to_int(data.get("session_order"), 0),
                str(data.get("finish_cp_id") or ""),
                to_int(data.get("max_course_time_sec"), 0) if data.get("max_course_time_sec") not in (None, "") else None,
                course_type,
                choice_mode,
                target_control_count if target_control_count > 0 else None,
                default_control_score,
                late_penalty,
                utc_now(),
            ),
        )
        row = db.execute("SELECT * FROM courses WHERE event_id=? AND course_id=?", (event_id, course_id)).fetchone()
        return row_to_dict(row)

    def add_course_control(self, db: sqlite3.Connection, event: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
        event_id = event["event_id"]
        course_id = str(data.get("course_id") or "").strip()
        cp_id = str(data.get("cp_id") or "").strip()
        if not course_id:
            raise HttpError(400, "COURSE_ID_REQUIRED", "Не указана дистанция")
        if not cp_id:
            raise HttpError(400, "CP_ID_REQUIRED", "Не указан КП")
        if not get_course(db, event_id, course_id):
            self.upsert_course(db, event, {"course_id": course_id, "course_name": course_id})
        cp = db.execute("SELECT 1 FROM control_points WHERE event_id=? AND cp_id=?", (event_id, cp_id)).fetchone()
        if not cp:
            raise HttpError(400, "CP_NOT_FOUND", "Сначала добавьте физический КП в базу КП")
        sequence = to_int(data.get("sequence"), 0)
        if sequence <= 0:
            row = db.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 AS next_sequence FROM course_controls WHERE event_id=? AND course_id=?",
                (event_id, course_id),
            ).fetchone()
            sequence = int(row["next_sequence"] or 1)
        is_finish = 1 if str(data.get("is_finish") or "").lower() in ("1", "true", "on", "yes", "да") or data.get("is_finish") is True else 0
        db.execute(
            """
            INSERT INTO course_controls(event_id,course_id,sequence,cp_id,min_time_from_previous_sec,is_finish,score_points,created_at)
            VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(event_id,course_id,cp_id) DO UPDATE SET
              sequence=excluded.sequence,
              min_time_from_previous_sec=excluded.min_time_from_previous_sec,
              is_finish=excluded.is_finish,
              score_points=excluded.score_points
            """,
            (
                event_id,
                course_id,
                sequence,
                cp_id,
                to_int(data.get("min_time_from_previous_sec"), 0) if data.get("min_time_from_previous_sec") not in (None, "") else None,
                is_finish,
                max(0, to_int(data.get("score_points"), 0)) if data.get("score_points") not in (None, "") else None,
                utc_now(),
            ),
        )
        if is_finish:
            db.execute(
                "UPDATE courses SET finish_cp_id=? WHERE event_id=? AND course_id=?",
                (cp_id, event_id, course_id),
            )
        row = db.execute(
            "SELECT * FROM course_controls WHERE event_id=? AND course_id=? AND cp_id=?",
            (event_id, course_id, cp_id),
        ).fetchone()
        return row_to_dict(row)

    def parse_course_controls_bulk_text(self, text: str) -> List[Dict[str, Any]]:
        """Parse a list of CPs for bulk course editing.

        Supported formats:
        - one line: 31 32 33 34
        - one line: 31,32,33,34
        - several lines: one CP per line
        - extended line: cp_id;min_time_from_previous_sec
        - extended line: cp_id;min_time_from_previous_sec;finish
        """
        items: List[Dict[str, Any]] = []
        raw_text = str(text or "").strip()
        if not raw_text:
            return items

        # If semicolon is used, treat each non-empty line as an extended record.
        # Otherwise allow whitespace / comma separated compact input.
        raw_lines = [line.strip() for line in raw_text.replace("\r", "\n").split("\n") if line.strip()]
        tokens: List[str] = []
        for line in raw_lines:
            if ";" in line:
                tokens.append(line)
            else:
                tokens.extend([part for part in re.split(r"[\s,]+", line) if part])

        for token in tokens:
            parts = [p.strip() for p in token.split(";")]
            cp_id = parts[0] if parts else ""
            if not cp_id:
                continue
            min_time = None
            if len(parts) >= 2 and parts[1] != "":
                min_time = to_int(parts[1], 0)
            finish_flag = False
            if len(parts) >= 3:
                finish_flag = parts[2].lower() in ("1", "true", "on", "yes", "да", "finish", "финиш")
            items.append({
                "cp_id": cp_id,
                "min_time_from_previous_sec": min_time,
                "is_finish": finish_flag,
            })
        return items

    def add_course_controls_bulk(
        self,
        db: sqlite3.Connection,
        event: Dict[str, Any],
        course_id: str,
        controls_text: str,
        mode: str = "append",
        last_is_finish: bool = False,
    ) -> Dict[str, Any]:
        event_id = event["event_id"]
        course_id = str(course_id or "").strip()
        if not course_id:
            raise HttpError(400, "COURSE_ID_REQUIRED", "Не указана дистанция")

        items = self.parse_course_controls_bulk_text(controls_text)
        if not items:
            raise HttpError(400, "COURSE_CONTROLS_LIST_EMPTY", "Список КП пустой")

        if not get_course(db, event_id, course_id):
            raise HttpError(404, "COURSE_NOT_FOUND", "Дистанция не найдена")

        # Validate everything first, so bulk addition does not partially change the course.
        cp_ids = [str(item["cp_id"]) for item in items]
        found_rows = db.execute(
            f"SELECT cp_id FROM control_points WHERE event_id=? AND cp_id IN ({','.join(['?'] * len(cp_ids))})",
            [event_id, *cp_ids],
        ).fetchall()
        found = {str(row["cp_id"]) for row in found_rows}
        missing = [cp_id for cp_id in cp_ids if cp_id not in found]
        if missing:
            raise HttpError(
                400,
                "CP_NOT_FOUND",
                "Сначала добавьте в базу КП: " + ", ".join(missing),
            )

        mode = str(mode or "append").strip().lower()
        if mode not in ("append", "replace"):
            mode = "append"

        if mode == "replace":
            db.execute(
                "DELETE FROM course_controls WHERE event_id=? AND course_id=?",
                (event_id, course_id),
            )
            next_sequence = 1
        else:
            row = db.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 AS next_sequence FROM course_controls WHERE event_id=? AND course_id=?",
                (event_id, course_id),
            ).fetchone()
            next_sequence = int(row["next_sequence"] or 1)

        added = 0
        updated = 0
        for index, item in enumerate(items):
            cp_id = str(item["cp_id"])
            existing = db.execute(
                "SELECT id FROM course_controls WHERE event_id=? AND course_id=? AND cp_id=?",
                (event_id, course_id, cp_id),
            ).fetchone()
            is_finish = bool(item.get("is_finish")) or (last_is_finish and index == len(items) - 1)
            self.add_course_control(db, event, {
                "course_id": course_id,
                "sequence": next_sequence + index,
                "cp_id": cp_id,
                "min_time_from_previous_sec": item.get("min_time_from_previous_sec"),
                "is_finish": is_finish,
            })
            if existing:
                updated += 1
            else:
                added += 1

        self.normalize_course_sequences(db, event_id, course_id)
        return {
            "course_id": course_id,
            "added": added,
            "updated": updated,
            "total_received": len(items),
            "mode": mode,
        }

    def normalize_course_sequences(self, db: sqlite3.Connection, event_id: str, course_id: str) -> None:
        rows = db.execute(
            "SELECT id FROM course_controls WHERE event_id=? AND course_id=? ORDER BY sequence, id",
            (event_id, course_id),
        ).fetchall()
        for index, row in enumerate(rows, start=1):
            db.execute("UPDATE course_controls SET sequence=? WHERE id=?", (index, row["id"]))

    def save_marks_bulk(self, db: sqlite3.Connection, event: Dict[str, Any], marks: Any) -> List[Dict[str, Any]]:
        if not isinstance(marks, list):
            raise HttpError(400, "MARKS_MUST_BE_LIST", "marks должен быть списком")
        accepted = []
        for mark in marks:
            if not isinstance(mark, dict):
                continue
            mark_id = str(mark.get("mark_id") or new_id("mark"))
            mark["mark_id"] = mark_id
            status, flags, distance = validate_mark(db, event, mark)
            db.execute(
                """
                INSERT INTO marks(mark_id,event_id,participant_id,bib_number,cp_id,mark_type,timestamp_device,received_at,device_lat,device_lon,device_accuracy_m,cp_lat_from_tag,cp_lon_from_tag,cp_radius_from_tag,distance_to_cp_m,status,flags_json,raw_json)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(mark_id) DO UPDATE SET received_at=excluded.received_at,status=excluded.status,flags_json=excluded.flags_json
                """,
                (
                    mark_id,
                    event["event_id"],
                    str(mark.get("participant_id") or ""),
                    to_int(mark.get("bib_number"), 0),
                    str(mark.get("cp_id") or ""),
                    str(mark.get("mark_type") or "UNKNOWN"),
                    str(mark.get("timestamp_device") or utc_now()),
                    utc_now(),
                    to_float(mark.get("device_lat")),
                    to_float(mark.get("device_lon")),
                    to_float(mark.get("device_accuracy_m")),
                    to_float(mark.get("cp_lat_from_tag")),
                    to_float(mark.get("cp_lon_from_tag")),
                    to_float(mark.get("cp_radius_from_tag")),
                    distance,
                    status,
                    json.dumps(flags, ensure_ascii=False),
                    json.dumps(mark, ensure_ascii=False),
                ),
            )
            participant_id = str(mark.get("participant_id") or "")
            if participant_id:
                participant = db.execute(
                    "SELECT course_id,actual_start_time,status FROM participants WHERE event_id=? AND participant_id=?",
                    (event["event_id"], participant_id),
                ).fetchone()
                if participant:
                    course = db.execute(
                        "SELECT finish_cp_id FROM courses WHERE event_id=? AND course_id=?",
                        (event["event_id"], str(participant["course_id"] or "")),
                    ).fetchone()
                    finish_cp_id = str((course["finish_cp_id"] if course else "") or event.get("finish_cp_id") or "FINISH")
                    is_finish = str(mark.get("cp_id") or "").casefold() == finish_cp_id.casefold()
                    supplied_start = str(mark.get("actual_start_time") or "")
                    db.execute(
                        """
                        UPDATE participants
                        SET actual_start_time=CASE
                              WHEN COALESCE(actual_start_time,'')='' AND ?!='' THEN ?
                              ELSE actual_start_time
                            END,
                            status=CASE
                              WHEN ? THEN 'FINISHED'
                              WHEN COALESCE(status,'') IN ('REGISTERED','PRE_REGISTERED','') THEN 'ON_COURSE'
                              ELSE status
                            END
                        WHERE event_id=? AND participant_id=?
                        """,
                        (supplied_start, supplied_start, is_finish, event["event_id"], participant_id),
                    )
            accepted.append({"mark_id": mark_id, "status": status, "flags": flags})
        return accepted

    def save_tracks_bulk(self, db: sqlite3.Connection, event: Dict[str, Any], points: Any) -> List[Dict[str, Any]]:
        if not isinstance(points, list):
            raise HttpError(400, "TRACK_POINTS_MUST_BE_LIST", "track_points должен быть списком")
        accepted: List[Dict[str, Any]] = []
        for point in points:
            if not isinstance(point, dict):
                continue
            lat = to_float(point.get("lat") if point.get("lat") is not None else point.get("device_lat"))
            lon = to_float(point.get("lon") if point.get("lon") is not None else point.get("device_lon"))
            if lat is None or lon is None:
                continue
            track_point_id = str(point.get("track_point_id") or point.get("id") or new_id("trk"))
            participant_id = str(point.get("participant_id") or "")
            db.execute(
                """
                INSERT INTO track_points(track_point_id,event_id,participant_id,bib_number,timestamp_device,received_at,lat,lon,accuracy_m,speed_mps,altitude_m,time_source,raw_json)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(track_point_id) DO UPDATE SET received_at=excluded.received_at
                """,
                (
                    track_point_id,
                    event["event_id"],
                    participant_id,
                    to_int(point.get("bib_number"), 0),
                    str(point.get("timestamp_device") or utc_now()),
                    utc_now(),
                    lat,
                    lon,
                    to_float(point.get("accuracy_m") if point.get("accuracy_m") is not None else point.get("device_accuracy_m")),
                    to_float(point.get("speed_mps")),
                    to_float(point.get("altitude_m")),
                    str(point.get("time_source") or ""),
                    json.dumps(point, ensure_ascii=False),
                ),
            )
            accepted.append({"track_point_id": track_point_id, "participant_id": participant_id})
        return accepted

    def replication_require_token(self, query: Dict[str, List[str]]) -> None:
        expected = REPLICATION_TOKEN
        provided = query.get("token", [""])[0] or self.headers.get("X-Replication-Token", "")
        if not expected:
            raise HttpError(403, "REPLICATION_TOKEN_NOT_SET", "На сервере не задан MOBILE_MARKING_REPLICATION_TOKEN")
        if provided != expected:
            raise HttpError(403, "BAD_REPLICATION_TOKEN", "Неверный токен репликации")

    def replication_export(self, db: sqlite3.Connection, query: Dict[str, List[str]]) -> None:
        self.replication_require_token(query)
        event_id = query.get("event_id", [""])[0].strip()
        data: Dict[str, Any] = {}
        counts: Dict[str, int] = {}
        for table in REPLICATION_TABLES:
            if event_id and table != "events":
                rows = db.execute(f"SELECT * FROM {table} WHERE event_id=?", (event_id,)).fetchall()
            elif event_id and table == "events":
                rows = db.execute("SELECT * FROM events WHERE event_id=?", (event_id,)).fetchall()
            else:
                rows = db.execute(f"SELECT * FROM {table}").fetchall()
            data[table] = rows_to_dicts(rows)
            counts[table] = len(data[table])
        self.send_json({
            "ok": True,
            "exported_at": utc_now(),
            "event_id": event_id,
            "tables": data,
            "counts": counts,
        })

    def iof_status_from_participant(self, p: Dict[str, Any]) -> str:
        status = str(p.get("status") or "").upper()
        if status in ("DNF", "DSQ", "DISQUALIFIED", "MP", "DNS", "OVER_TIME", "NOT_COMPETING"):
            return {"DSQ": "Disqualified", "DISQUALIFIED": "Disqualified", "DNF": "DidNotFinish", "DNS": "DidNotStart", "MP": "MissingPunch", "OVER_TIME": "OverTime", "NOT_COMPETING": "NotCompeting"}.get(status, status)
        if p.get("result_seconds") is not None:
            return "OK"
        if p.get("actual_start_time") or p.get("first_mark_time"):
            return "Active"
        return "Inactive"

    def make_resultlist_xml(self, db: sqlite3.Connection, event_id: str) -> bytes:
        payload = self.public_results_payload(db, event_id)
        event = payload["event"]
        participants = payload["participants"]

        ns = "http://www.orienteering.org/datastandard/3.0"
        xsi = "http://www.w3.org/2001/XMLSchema-instance"
        ET.register_namespace("", ns)
        ET.register_namespace("xsi", xsi)

        root = ET.Element(f"{{{ns}}}ResultList", {
            "iofVersion": "3.0",
            "creator": "Mobile Marking",
            "createTime": utc_now(),
        })
        event_el = ET.SubElement(root, f"{{{ns}}}Event")
        ET.SubElement(event_el, f"{{{ns}}}Name").text = str(event.get("event_name") or "")

        groups: Dict[str, List[Dict[str, Any]]] = {}
        for p in participants:
            group_name = str(p.get("group_name") or p.get("course_id") or "Без группы")
            groups.setdefault(group_name, []).append(p)

        for group_name in sorted(groups.keys()):
            group_items = groups[group_name]
            group_items.sort(key=lambda x: (
                x.get("result_seconds") is None,
                x.get("result_seconds") if x.get("result_seconds") is not None else 10**12,
                to_int(x.get("bib_number"), 999999),
            ))
            class_result = ET.SubElement(root, f"{{{ns}}}ClassResult")
            class_el = ET.SubElement(class_result, f"{{{ns}}}Class")
            ET.SubElement(class_el, f"{{{ns}}}Id").text = group_name
            ET.SubElement(class_el, f"{{{ns}}}Name").text = group_name
            ET.SubElement(class_el, f"{{{ns}}}ShortName").text = group_name

            position = 0
            last_time = None
            for p in group_items:
                status = self.iof_status_from_participant(p)
                result_seconds = p.get("result_seconds")
                if status == "OK" and result_seconds is not None:
                    if last_time != result_seconds:
                        position += 1
                        last_time = result_seconds
                    pos_value = position
                else:
                    pos_value = None

                person_result = ET.SubElement(class_result, f"{{{ns}}}PersonResult")
                person = ET.SubElement(person_result, f"{{{ns}}}Person")
                ET.SubElement(person, f"{{{ns}}}Id").text = str(p.get("participant_id") or "")
                name = ET.SubElement(person, f"{{{ns}}}Name")
                ET.SubElement(name, f"{{{ns}}}Family").text = str(p.get("last_name") or "")
                given = " ".join([str(p.get("first_name") or ""), str(p.get("middle_name") or "")]).strip()
                ET.SubElement(name, f"{{{ns}}}Given").text = given
                bd = str(p.get("birth_date") or "")
                by = str(p.get("birth_year") or "")
                if bd:
                    ET.SubElement(person, f"{{{ns}}}BirthDate").text = bd
                elif by:
                    ET.SubElement(person, f"{{{ns}}}BirthDate").text = f"{by}-01-01"

                org = ET.SubElement(person_result, f"{{{ns}}}Organisation")
                ET.SubElement(org, f"{{{ns}}}Id").text = str(p.get("team_number") or "")
                ET.SubElement(org, f"{{{ns}}}Name").text = str(p.get("organization") or "")
                ET.SubElement(org, f"{{{ns}}}ShortName").text = str(p.get("organization") or "")

                res = ET.SubElement(person_result, f"{{{ns}}}Result")
                ET.SubElement(res, f"{{{ns}}}BibNumber").text = str(p.get("bib_number") or "")
                start_time = str(p.get("actual_start_time") or p.get("planned_start_time") or p.get("first_mark_time") or "")
                finish_time = str(p.get("finish_time") or "")
                if start_time:
                    ET.SubElement(res, f"{{{ns}}}StartTime").text = start_time
                if finish_time:
                    ET.SubElement(res, f"{{{ns}}}FinishTime").text = finish_time
                if result_seconds is not None:
                    ET.SubElement(res, f"{{{ns}}}Time").text = str(float(result_seconds))
                if pos_value is not None:
                    ET.SubElement(res, f"{{{ns}}}Position").text = str(pos_value)
                ET.SubElement(res, f"{{{ns}}}Status").text = status
                ET.SubElement(res, f"{{{ns}}}ControlCard").text = str(p.get("chip_number") or "0")

        xml_body = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        return xml_body

    def send_resultlist_xml(self, db: sqlite3.Connection, event_id: str) -> None:
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Событие не найдено")
        body = self.make_resultlist_xml(db, event_id)
        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(event.get("event_name") or event_id)).strip("_") or event_id
        filename = f"resultList-{safe_name}-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.xml"
        self.send_response(200)
        self.send_header("Content-Type", "application/xml; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.write_body(body)

    def parse_resultlist_xml(self, xml_text: str) -> List[Dict[str, Any]]:
        raw = str(xml_text or "").strip()
        if not raw:
            raise HttpError(400, "XML_EMPTY", "XML-файл пустой")
        try:
            root = ET.fromstring(raw.encode("utf-8"))
        except Exception as exc:
            raise HttpError(400, "XML_PARSE_ERROR", "Не удалось прочитать XML результатов: " + str(exc))
        if self.local_xml_name(root.tag) != "ResultList":
            raise HttpError(400, "XML_NOT_RESULTLIST", "Это не ResultList XML. Нужен экспорт результатов SportOrg / IOF XML 3.0.")

        items: List[Dict[str, Any]] = []
        for class_result in root.iter():
            if self.local_xml_name(class_result.tag) != "ClassResult":
                continue
            class_node = None
            for ch in list(class_result):
                if self.local_xml_name(ch.tag) == "Class":
                    class_node = ch
                    break
            group_name = self.child_text(class_node, "Name")

            for person_result in list(class_result):
                if self.local_xml_name(person_result.tag) != "PersonResult":
                    continue
                person_node = None
                org_node = None
                result_node = None
                for ch in list(person_result):
                    lname = self.local_xml_name(ch.tag)
                    if lname == "Person":
                        person_node = ch
                    elif lname == "Organisation":
                        org_node = ch
                    elif lname == "Result":
                        result_node = ch
                if result_node is None:
                    continue
                bib = to_int(self.child_text(result_node, "BibNumber"), 0)
                if bib <= 0:
                    continue
                given = self.child_text(person_node, "Name/Given")
                first, middle = self.split_given_name(given)
                birth_date = self.child_text(person_node, "BirthDate")
                birth_year = birth_date[:4] if re.match(r"^\d{4}", birth_date or "") else ""
                items.append({
                    "bib_number": bib,
                    "last_name": self.child_text(person_node, "Name/Family"),
                    "first_name": first,
                    "middle_name": middle,
                    "birth_date": birth_date,
                    "birth_year": birth_year,
                    "group_name": group_name,
                    "organization": self.child_text(org_node, "Name"),
                    "team_number": self.child_text(org_node, "Id"),
                    "chip_number": self.child_text(result_node, "ControlCard"),
                    "planned_start_time": self.child_text(result_node, "StartTime"),
                    "actual_start_time": self.child_text(result_node, "StartTime"),
                    "finish_time": self.child_text(result_node, "FinishTime"),
                    "result_seconds": to_float(self.child_text(result_node, "Time")),
                    "position": self.child_text(result_node, "Position"),
                    "result_status": self.child_text(result_node, "Status") or "OK",
                    "registration_type": "SPORTORG_XML_RESULTLIST",
                    "status": "FINISHED" if (self.child_text(result_node, "Status") or "OK") == "OK" else (self.child_text(result_node, "Status") or "IMPORTED"),
                })
        return items

    def import_resultlist_xml(self, db: sqlite3.Connection, event_id: str, xml_text: str, replace_marks: bool = False) -> Dict[str, Any]:
        rows = self.parse_resultlist_xml(xml_text)
        if not rows:
            raise HttpError(400, "XML_NO_RESULTS", "В XML не найдено результатов")
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Событие не найдено")
        if replace_marks:
            db.execute("DELETE FROM marks WHERE event_id=?", (event_id,))

        created = 0
        updated = 0
        marks_created = 0
        finish_cp = str(event.get("finish_cp_id") or "FINISH")
        for item in rows:
            before = db.execute("SELECT * FROM participants WHERE event_id=? AND bib_number=?", (event_id, int(item["bib_number"]))).fetchone()
            self.upsert_participant(db, event_id, item, allow_existing=True)
            p = db.execute("SELECT * FROM participants WHERE event_id=? AND bib_number=?", (event_id, int(item["bib_number"]))).fetchone()
            if before:
                updated += 1
            else:
                created += 1
            if not p:
                continue
            participant_id = p["participant_id"]
            db.execute(
                "UPDATE participants SET actual_start_time=?, status=? WHERE event_id=? AND participant_id=?",
                (str(item.get("actual_start_time") or ""), str(item.get("status") or "IMPORTED"), event_id, participant_id),
            )
            start_time = str(item.get("actual_start_time") or item.get("planned_start_time") or "")
            finish_time = str(item.get("finish_time") or "")
            if start_time:
                mark_id = f"import_start_{event_id}_{item['bib_number']}"
                db.execute(
                    """
                    INSERT INTO marks(mark_id,event_id,participant_id,bib_number,cp_id,mark_type,timestamp_device,received_at,status,flags_json,raw_json)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(mark_id) DO UPDATE SET participant_id=excluded.participant_id,bib_number=excluded.bib_number,timestamp_device=excluded.timestamp_device,received_at=excluded.received_at,status=excluded.status,raw_json=excluded.raw_json
                    """,
                    (mark_id, event_id, participant_id, int(item["bib_number"]), "START", "START", start_time, utc_now(), "OK", "[]", json.dumps(item, ensure_ascii=False)),
                )
                marks_created += 1
            if finish_time:
                mark_id = f"import_finish_{event_id}_{item['bib_number']}"
                status = "OK" if str(item.get("result_status") or "OK") == "OK" else str(item.get("result_status") or "IMPORTED")
                db.execute(
                    """
                    INSERT INTO marks(mark_id,event_id,participant_id,bib_number,cp_id,mark_type,timestamp_device,received_at,status,flags_json,raw_json)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(mark_id) DO UPDATE SET participant_id=excluded.participant_id,bib_number=excluded.bib_number,timestamp_device=excluded.timestamp_device,received_at=excluded.received_at,status=excluded.status,raw_json=excluded.raw_json
                    """,
                    (mark_id, event_id, participant_id, int(item["bib_number"]), finish_cp, "FINISH", finish_time, utc_now(), status, "[]", json.dumps(item, ensure_ascii=False)),
                )
                marks_created += 1
        return {"total": len(rows), "created": created, "updated": updated, "marks": marks_created}

    def public_results_payload(self, db: sqlite3.Connection, event_id: str) -> Dict[str, Any]:
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Соревнование не найдено")
        rows = db.execute(
            """
            SELECT p.participant_id,p.bib_number,p.last_name,p.first_name,p.middle_name,p.group_name,p.organization,p.course_id,p.birth_year,p.gender,p.chip_number,p.qualification,c.course_name,c.session_id,c.session_name,c.session_date,c.session_time,c.session_order,c.course_type,c.choice_mode,c.target_control_count,c.default_control_score,c.late_penalty_per_started_minute,c.max_course_time_sec,p.planned_start_time,p.actual_start_time,p.status,
                   (SELECT MIN(m.timestamp_device) FROM marks m WHERE m.event_id=p.event_id AND m.participant_id=p.participant_id) AS first_mark_time,
                   (SELECT MAX(m.timestamp_device) FROM marks m WHERE m.event_id=p.event_id AND m.participant_id=p.participant_id AND (m.cp_id=COALESCE(NULLIF(c.finish_cp_id,''), e.finish_cp_id) OR m.cp_id=e.finish_cp_id)) AS finish_time,
                   (SELECT COUNT(DISTINCT m.cp_id) FROM marks m WHERE m.event_id=p.event_id AND m.participant_id=p.participant_id) AS marks_count,
                   (SELECT COUNT(*) FROM track_points tp WHERE tp.event_id=p.event_id AND tp.participant_id=p.participant_id) AS track_points_count
            FROM participants p
            JOIN events e ON e.event_id=p.event_id
            LEFT JOIN courses c ON c.event_id=p.event_id AND c.course_id=p.course_id
            WHERE p.event_id=?
            ORDER BY p.course_id, finish_time IS NULL, finish_time, p.bib_number
            """,
            (event_id,),
        ).fetchall()
        participants = []
        for r in rows:
            d = row_to_dict(r)
            start_time = d.get("actual_start_time") or d.get("planned_start_time") or d.get("first_mark_time") or ""
            finish_time = d.get("finish_time") or ""
            d["result_seconds"] = seconds_between(start_time, finish_time) if start_time and finish_time else None
            if str(d.get("course_type") or "ORDERED").upper() == "CHOICE":
                course = get_course(db, event_id, str(d.get("course_id") or ""))
                if course:
                    d.update(choice_course_result(db, row_to_dict(event), d, course))
            participants.append(d)
        def result_sort_key(p: Dict[str, Any]) -> Tuple[Any, ...]:
            course_id = str(p.get("course_id") or "")
            if str(p.get("course_type") or "ORDERED").upper() != "CHOICE":
                return (course_id, 0, p.get("result_seconds") is None, p.get("result_seconds") or 10**12, p.get("bib_number") or 0)
            mode = str(p.get("choice_mode") or "TARGET_COUNT")
            if mode == "TARGET_COUNT":
                return (course_id, 1, not bool(p.get("requirement_met")), -(p.get("collected_controls_count") or 0), p.get("result_seconds") or 10**12, -(p.get("score") or 0), p.get("bib_number") or 0)
            return (course_id, 1, -(p.get("score") or 0), not bool(p.get("requirement_met")), p.get("result_seconds") or 10**12, p.get("bib_number") or 0)
        participants.sort(key=result_sort_key)
        return {"event": row_to_dict(event), "participants": participants}

    def public_track_payload(self, db: sqlite3.Connection, event_id: str, participant_id: str) -> List[Dict[str, Any]]:
        if not get_event(db, event_id):
            raise HttpError(404, "EVENT_NOT_FOUND", "Соревнование не найдено")
        rows = db.execute(
            """
            SELECT track_point_id,participant_id,bib_number,timestamp_device,lat,lon,accuracy_m,speed_mps,altitude_m
            FROM track_points
            WHERE event_id=? AND participant_id=?
            ORDER BY timestamp_device
            LIMIT 20000
            """,
            (event_id, participant_id),
        ).fetchall()
        return rows_to_dicts(rows)

    def _course_colors(self, participants: List[Dict[str, Any]]) -> Dict[str, str]:
        palette = ["#1565c0", "#ef6c00", "#2e7d32", "#8e24aa", "#d81b60", "#00838f", "#6d4c41", "#3949ab", "#7cb342", "#f4511e", "#546e7a", "#c2185b"]
        courses = []
        for p in participants:
            c = str(p.get("course_id") or "Без дистанции")
            if c not in courses:
                courses.append(c)
        return {c: palette[i % len(palette)] for i, c in enumerate(courses)}

    def global_nav(self, event: Optional[Dict[str, Any]] = None, active: str = "") -> str:
        """Shared top navigation for public pages."""
        event = event or {}
        event_id = str(event.get("event_id") or "")
        event_q = urllib.parse.quote(event_id) if event_id else ""
        links = [
            ("Главная", "/", "home"),
            ("PWA участника", self.pwa_connect_path(event) if event_id else "/participant", "pwa"),
        ]
        if event_id:
            links.extend([
                ("Карточка", f"/event/{event_q}", "event"),
                ("Результаты", f"/public/{event_q}", "results"),
                ("Live", f"/public/{event_q}/live", "live"),
                ("GPS", f"/public/{event_q}/map", "map"),
                ("Табло", f"/public/{event_q}/tv", "tv"),
            ])
        links.append(("Организаторам", "/login", "login"))
        nav = "".join([f"<a class='nav-link {'active' if key == active else ''}' href='{esc(href)}'>{esc(label)}</a>" for label, href, key in links])
        crumb = ""
        if event_id:
            crumb = f"<div class='public-breadcrumbs'><a href='/'>Мероприятия</a> <span>›</span> <a href='/event/{event_q}'>{esc(event.get('event_name') or event_id)}</a></div>"
        return f"<header class='global-nav'><a class='global-brand' href='/'>Мобильная отметка Mobile</a><nav>{nav}</nav></header>{crumb}"

    def public_event_page(self, db: sqlite3.Connection, event_id: str) -> None:
        payload = self.public_results_payload(db, event_id)
        event = payload["event"]
        participants = payload["participants"]
        course_colors = self._course_colors(participants)
        latest_rows = db.execute(
            """
            SELECT tp.participant_id, tp.lat, tp.lon, tp.timestamp_device, p.last_name, p.first_name, p.middle_name, p.bib_number, p.course_id
            FROM track_points tp
            JOIN participants p ON p.event_id=tp.event_id AND p.participant_id=tp.participant_id
            JOIN (
                SELECT participant_id, MAX(timestamp_device) AS last_ts
                FROM track_points
                WHERE event_id=?
                GROUP BY participant_id
            ) x ON x.participant_id=tp.participant_id AND x.last_ts=tp.timestamp_device
            WHERE tp.event_id=?
            ORDER BY p.course_id, p.bib_number
            """,
            (event_id, event_id),
        ).fetchall()
        latest_points = rows_to_dicts(latest_rows)
        total = len(participants)
        finishers = sum(1 for p in participants if p.get("result_seconds") is not None)
        gps_users = sum(1 for p in participants if (p.get("track_points_count") or 0) > 0)
        total_marks = sum(int(p.get("marks_count") or 0) for p in participants)
        course_names = sorted({str(p.get("course_id") or "Без дистанции") for p in participants})
        rows = []
        for i, p in enumerate(participants, start=1):
            result = fmt_seconds(p.get("result_seconds")) if p.get("result_seconds") is not None else "—"
            if str(p.get("course_type") or "ORDERED") == "CHOICE":
                result = f"{esc(p.get('score') or 0)} балл. · {result}"
            name_text = (str(p.get("last_name") or "") + " " + str(p.get("first_name") or "") + " " + str(p.get("middle_name") or "")).strip()
            name = esc(name_text)
            pid = urllib.parse.quote(str(p.get("participant_id") or ""))
            course = str(p.get("course_id") or "Без дистанции")
            color = course_colors.get(course, "#1565c0")
            status = "Финиш" if p.get("result_seconds") is not None else ("На дистанции" if (p.get("marks_count") or 0) > 0 else "Ожидание")
            status_class = "ok" if status == "Финиш" else ("warn" if status == "На дистанции" else "muted")
            rows.append(
                f"<tr data-course='{esc(course)}' data-name='{esc((name_text + ' ' + str(p.get('bib_number') or '')).lower())}'><td>{i}</td><td><span class='pill' style='--course:{esc(color)}'>{esc(course)}</span></td><td>{p.get('bib_number') or ''}</td><td><a class='person-link' href='/public/{urllib.parse.quote(event_id)}/participant/{pid}'>{name}</a></td><td>{esc(str(p.get('organization') or '—'))}</td><td><strong>{result}</strong></td><td>{p.get('collected_controls_count') if p.get('course_type') == 'CHOICE' else (p.get('marks_count') or 0)}</td><td>{p.get('track_points_count') or 0}</td><td><span class='status {status_class}'>{status}</span></td></tr>"
            )
        courses_opts = "".join([f"<option value='{esc(c)}'>{esc(c)}</option>" for c in course_names])
        latest_json = json_for_script(latest_points)
        colors_json = json_for_script(course_colors)
        event_id_q = urllib.parse.quote(event_id)
        html = f"""<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{esc(event['event_name'])} — live</title>{self.public_css()}<link rel='stylesheet' href='https://unpkg.com/leaflet@1.9.4/dist/leaflet.css'><script src='https://unpkg.com/leaflet@1.9.4/dist/leaflet.js'></script></head><body>{self.global_nav(event, 'results')}<main class='page'><section class='hero'><div><div class='eyebrow'>Мобильная отметка Live</div><h1>{esc(event['event_name'])}</h1><p class='muted'>Онлайн-результаты, текущие GPS-позиции, дистанции по цветам и быстрый переход к треку участника.</p></div><div class='hero-actions'><a class='button primary' href='/public/{event_id_q}/map'>GPS-трансляция</a><a class='button' href='/public/{event_id_q}/report' target='_blank'>Печать / PDF</a><button class='button' onclick='location.reload()'>Обновить</button><div class='refresh-box'>Автообновление <span id='countdown'>15</span>с</div></div></section><section class='stats-grid'><article class='stat-card'><div class='stat-label'>Всего участников</div><div class='stat-value'>{total}</div></article><article class='stat-card'><div class='stat-label'>Финишировали</div><div class='stat-value'>{finishers}</div></article><article class='stat-card'><div class='stat-label'>Есть GPS</div><div class='stat-value'>{gps_users}</div></article><article class='stat-card'><div class='stat-label'>Всего отметок КП</div><div class='stat-value'>{total_marks}</div></article></section><section class='panel'><div class='panel-head'><h2>Последние GPS-позиции</h2><span class='muted'>Цвет точки соответствует дистанции</span></div><div id='overview-map' class='map map-medium'></div><div id='legend' class='legend'></div></section><section class='panel'><div class='panel-head'><h2>Таблица лидеров</h2><div class='toolbar'><input id='nameFilter' type='search' placeholder='Поиск по фамилии или номеру'><select id='courseFilter'><option value=''>Все дистанции</option>{courses_opts}</select></div></div><div class='table-wrap'><table id='resultsTable'><thead><tr><th>#</th><th>Дистанция</th><th>№</th><th>Участник</th><th>Коллектив</th><th>Результат</th><th>КП</th><th>GPS</th><th>Статус</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div></section></main><script>const latestPoints={latest_json};const courseColors={colors_json};const map=L.map('overview-map');L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',{{maxZoom:19,attribution:'© OpenStreetMap'}}).addTo(map);const group=L.featureGroup().addTo(map);latestPoints.forEach(p=>{{if(p.lat==null||p.lon==null)return;const name=[p.last_name||'',p.first_name||'',p.middle_name||''].join(' ').trim();const course=p.course_id||'Без дистанции';const color=(p.participant_color&&String(p.participant_color).startsWith('#'))?p.participant_color:(courseColors[course]||'#1565c0');L.circleMarker([p.lat,p.lon],{{radius:8,weight:2,color:color,fillColor:color,fillOpacity:.9}}).bindPopup(`<strong>${{name||'Участник'}}</strong><br>№ ${{p.bib_number||''}} • ${{course}}<br>${{p.timestamp_device||''}}`).addTo(group);}});if(group.getLayers().length){{map.fitBounds(group.getBounds(),{{padding:[20,20]}});}}else{{map.setView([56.01,92.85],11);}}document.getElementById('legend').innerHTML=Object.entries(courseColors).map(([c,col])=>`<span class='legend-item'><i style='background:${{col}}'></i>${{c}}</span>`).join('');const nameInput=document.getElementById('nameFilter');const courseSelect=document.getElementById('courseFilter');function applyFilters(){{const q=(nameInput.value||'').trim().toLowerCase();const c=courseSelect.value;document.querySelectorAll('#resultsTable tbody tr').forEach(tr=>{{const okName=!q||tr.dataset.name.includes(q);const okCourse=!c||tr.dataset.course===c;tr.style.display=(okName&&okCourse)?'':'none';}});}}nameInput.addEventListener('input',applyFilters);courseSelect.addEventListener('change',applyFilters);let seconds=15;setInterval(()=>{{seconds--;if(seconds<=0){{location.reload();return;}}document.getElementById('countdown').textContent=String(seconds);}},1000);</script></body></html>"""
        self.send_text(html, 200, "text/html; charset=utf-8")

    def gps_live_bundle(self, db: sqlite3.Connection, event_id: str) -> Dict[str, Any]:
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Соревнование не найдено")

        participants = rows_to_dicts(db.execute(
            "SELECT participant_id,bib_number,last_name,first_name,middle_name,course_id,participant_color FROM participants WHERE event_id=? ORDER BY course_id,bib_number",
            (event_id,),
        ).fetchall())

        course_ids_ordered: List[str] = []
        for p in participants:
            c = str(p.get("course_id") or "Без дистанции")
            if c not in course_ids_ordered:
                course_ids_ordered.append(c)

        courses_rows = rows_to_dicts(db.execute(
            "SELECT course_id,course_name,finish_cp_id,max_course_time_sec FROM courses WHERE event_id=? ORDER BY course_id",
            (event_id,),
        ).fetchall())
        for c in courses_rows:
            cid = str(c.get("course_id") or "")
            if cid and cid not in course_ids_ordered:
                course_ids_ordered.append(cid)

        palette = ["#1565c0", "#ef6c00", "#2e7d32", "#8e24aa", "#d81b60", "#00838f", "#6d4c41", "#3949ab", "#7cb342", "#f4511e", "#546e7a", "#c2185b"]
        course_colors = {cid: palette[i % len(palette)] for i, cid in enumerate(course_ids_ordered)}

        course_routes: List[Dict[str, Any]] = []
        for course in courses_rows:
            course_id = str(course.get("course_id") or "")
            rows = rows_to_dicts(db.execute(
                """
                SELECT cc.sequence, cc.cp_id, cc.is_finish,
                       cp.cp_name, cp.lat, cp.lon, cp.radius_m, cp.placed_at, cp.placement_accuracy_m
                FROM course_controls cc
                LEFT JOIN control_points cp ON cp.event_id=cc.event_id AND cp.cp_id=cc.cp_id
                WHERE cc.event_id=? AND cc.course_id=?
                ORDER BY cc.sequence
                """,
                (event_id, course_id),
            ).fetchall())
            controls: List[Dict[str, Any]] = []
            missing: List[str] = []
            for r in rows:
                lat = r.get("lat")
                lon = r.get("lon")
                if lat is None or lon is None:
                    missing.append(str(r.get("cp_id") or ""))
                    continue
                controls.append({
                    "sequence": int(r.get("sequence") or 0),
                    "cp_id": str(r.get("cp_id") or ""),
                    "cp_name": str(r.get("cp_name") or ""),
                    "lat": float(lat),
                    "lon": float(lon),
                    "radius_m": float(r.get("radius_m") or 35),
                    "is_finish": bool(r.get("is_finish")),
                    "placed_at": str(r.get("placed_at") or ""),
                    "placement_accuracy_m": r.get("placement_accuracy_m"),
                })
            course_routes.append({
                "course_id": course_id,
                "course_name": str(course.get("course_name") or course_id),
                "color": course_colors.get(course_id, "#1565c0"),
                "controls": controls,
                "missing": missing,
            })

        data: List[Dict[str, Any]] = []
        for p in participants:
            pts = rows_to_dicts(db.execute(
                "SELECT lat,lon,timestamp_device,accuracy_m FROM track_points WHERE event_id=? AND participant_id=? ORDER BY timestamp_device LIMIT 5000",
                (event_id, p["participant_id"]),
            ).fetchall())
            if not pts:
                continue
            marks = rows_to_dicts(db.execute(
                "SELECT cp_id,timestamp_device FROM marks WHERE event_id=? AND participant_id=? ORDER BY timestamp_device",
                (event_id, p["participant_id"]),
            ).fetchall())
            d = dict(p)
            d["name"] = (str(p.get("last_name") or "") + " " + str(p.get("first_name") or "") + " " + str(p.get("middle_name") or "")).strip()
            d["course_id"] = str(p.get("course_id") or "Без дистанции")
            d["track"] = pts
            d["marks"] = marks
            participant_color = normalize_hex_color(p.get("participant_color") or "")
            d["color"] = participant_color or course_colors.get(d["course_id"], "#1565c0")
            data.append(d)

        return {
            "event_id": event_id,
            "server_time_utc": utc_now(),
            "server_time_epoch_ms": utc_epoch_ms(),
            "participants": data,
            "course_colors": course_colors,
            "course_routes": course_routes,
        }

    def public_cards_live_page(self, db: sqlite3.Connection, event_id: str) -> None:
        payload = self.public_results_payload(db, event_id)
        event = payload["event"]
        event_id_q = urllib.parse.quote(event_id)
        html = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>
<title>{esc(event.get('event_name') or event_id)} — Live</title>
{self.public_css()}
<style>
:root{{--live-blue:#2563eb;--live-blue-dark:#1e40af;--live-card:#eaf3ff;--live-card-head:#bfdbfe;--live-line:#cbd5e1;--live-text:#172033;--live-muted:#64748b}}
body{{background:#f6f8fb;color:var(--live-text);font-family:Inter,Arial,Helvetica,sans-serif}}
.site.live-cards{{max-width:1480px;padding:0 16px 28px}}
.live-top{{background:linear-gradient(90deg,var(--live-blue),#3b82f6);color:#fff;margin:0 -16px 14px;box-shadow:0 2px 12px rgba(30,64,175,.22)}}
.live-top-inner{{max-width:1480px;margin:0 auto;display:flex;justify-content:space-between;align-items:center;gap:14px;padding:12px 16px}}
.live-title-top{{font-size:19px;font-weight:900;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.live-title-top small{{font-weight:700;opacity:.88;margin-left:8px}}
.live-clock{{font-size:24px;font-weight:900;letter-spacing:.03em;white-space:nowrap}}
.live-head{{display:flex;align-items:center;justify-content:space-between;gap:14px;margin:16px 0 10px;flex-wrap:wrap}}
.live-head h1{{font-size:26px;line-height:1.15;margin:0;color:#111827}}
.live-head .meta{{color:var(--live-muted);font-weight:700}}
.live-actions{{display:flex;gap:8px;align-items:center;flex-wrap:wrap}}
.live-actions a,.live-actions button{{border:0;background:#e0ecff;color:#1d4ed8;border-radius:999px;padding:9px 13px;font-weight:900;text-decoration:none;cursor:pointer}}
.live-actions .primary{{background:var(--live-blue);color:#fff}}
.live-tabs{{display:flex;gap:0;margin:12px 0 16px;overflow-x:auto;padding-bottom:4px}}
.live-tab{{min-width:150px;border:1px solid #aab7c8;background:#fff;color:#1d4ed8;border-radius:28px;padding:10px 18px;text-align:center;font-weight:900;margin-right:-1px;box-shadow:0 2px 6px rgba(15,23,42,.06);cursor:pointer;white-space:nowrap}}
.live-tab.active{{background:linear-gradient(#ffffff,#e6eaf0);color:#334155;box-shadow:inset 0 2px 8px rgba(15,23,42,.18)}}
.group-pills{{display:flex;gap:6px;flex-wrap:wrap;margin:10px 0 20px}}
.group-pill{{border:1px solid #aab7c8;border-radius:999px;background:#fff;color:#1d4ed8;padding:7px 12px;font-size:17px;font-weight:800;cursor:pointer;box-shadow:0 1px 3px rgba(15,23,42,.06)}}
.group-pill.active{{background:#e5e7eb;color:#111827;box-shadow:inset 0 2px 5px rgba(0,0,0,.12)}}
.cards-grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:26px 38px;align-items:start}}
.group-card{{background:var(--live-card);border-radius:8px;min-height:208px;overflow:hidden;box-shadow:0 1px 0 rgba(15,23,42,.05)}}
.group-card-head{{background:var(--live-card-head);display:flex;align-items:center;gap:8px;padding:9px 14px;border-radius:8px;font-weight:900}}
.group-name{{font-size:22px;color:#1762ad;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.group-sub{{font-size:14px;color:#111827;white-space:nowrap;font-weight:800}}
.result-list{{padding:18px 20px 16px;display:grid;gap:6px}}
.result-row{{display:grid;grid-template-columns:26px minmax(0,1.15fr) minmax(0,.9fr) 58px;gap:8px;align-items:center;border-bottom:1px solid rgba(71,85,105,.28);padding-bottom:4px;min-height:24px}}
.result-row:last-child{{border-bottom:0}}
.result-place{{text-align:right;color:#111827;font-size:16px}}
.result-name{{min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:#0f5fb8;font-size:16px;font-weight:700}}
.result-team{{min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:#3670ae;font-size:14px}}
.result-time{{text-align:right;font-weight:900;color:#111827;font-size:15px;white-space:nowrap}}
.empty{{padding:18px 20px;color:#64748b;font-weight:700}}
.live-footer{{display:flex;justify-content:center;gap:14px;color:#64748b;font-size:13px;margin:18px 0}}
.live-dot{{display:inline-block;width:8px;height:8px;border-radius:50%;background:#22c55e;box-shadow:0 0 0 0 rgba(34,197,94,.6);animation:pulse 1.5s infinite;margin-right:5px}}
@keyframes pulse{{70%{{box-shadow:0 0 0 10px rgba(34,197,94,0)}}100%{{box-shadow:0 0 0 0 rgba(34,197,94,0)}}}}
.search-row{{display:flex;gap:8px;align-items:center;margin:8px 0 14px}}
.search-row input{{border:1px solid var(--live-line);border-radius:999px;padding:10px 14px;min-width:280px;background:#fff;font-size:16px}}
.compact-table{{display:none;background:#fff;border:1px solid var(--live-line);border-radius:10px;overflow:hidden;margin-top:14px}}
.compact-table table{{width:100%;border-collapse:collapse}}
.compact-table th,.compact-table td{{padding:8px;border-bottom:1px solid #e5e7eb;text-align:left}}
@media(max-width:1180px){{.cards-grid{{grid-template-columns:repeat(2,1fr);gap:18px}}}}
@media(max-width:760px){{.live-top-inner{{display:block}}.live-clock{{margin-top:5px;font-size:20px}}.cards-grid{{grid-template-columns:1fr;gap:14px}}.group-card{{min-height:auto}}.group-name{{font-size:20px}}.result-row{{grid-template-columns:24px minmax(0,1fr) 58px}}.result-team{{display:none}}.live-head h1{{font-size:22px}}.search-row input{{min-width:0;width:100%}}}}
</style></head><body>
<div class='live-top'><div class='live-top-inner'><div class='live-title-top'>{esc(event.get('event_name') or event_id)} <small id='liveStatus'><span class='live-dot'></span>live</small></div><div class='live-clock' id='clock'>--:--:--</div></div></div>
<main class='site live-cards'>
  <section class='live-tabs' id='courseTabs'></section>
  <section class='live-head'>
    <div><h1 id='pageTitle'>{esc(event.get('event_name') or event_id)}</h1><div class='meta'>{esc(event.get('start_date') or 'Дата не указана')} · {esc(event.get('location') or 'Место не указано')}</div></div>
    <div class='live-actions'><a href='/event/{event_id_q}'>Карточка</a><a href='/public/{event_id_q}/map'>GPS</a><a href='/public/{event_id_q}/tv'>Табло</a><button class='primary' id='autoBtn' type='button'>Автопоказ</button></div>
  </section>
  <div class='search-row'><input id='search' placeholder='Поиск по участнику, команде или номеру'><button class='group-pill active' id='clearFilter' type='button'>Сбросить</button></div>
  <section class='group-pills' id='groupPills'></section>
  <section class='cards-grid' id='cards'></section>
  <section class='compact-table' id='searchTable'><table><thead><tr><th>#</th><th>№</th><th>Участник</th><th>Группа</th><th>Команда</th><th>Результат</th></tr></thead><tbody id='searchRows'></tbody></table></section>
  <div class='live-footer'><span id='updated'>обновление…</span><span id='stats'>—</span></div>
</main>
<script>
const api="/api/public/events/{event_id_q}/results";
let all=[], selectedCourse="", selectedGroup="", auto=false, autoTimer=null;
const TOP_N=6;
function h(v){{return String(v??"").replace(/[&<>"']/g,ch=>({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[ch]));}}
function fmt(sec){{ if(sec===null||sec===undefined||isNaN(sec)) return "—"; sec=Math.max(0,Math.round(sec)); const h=Math.floor(sec/3600),m=Math.floor((sec%3600)/60),s=sec%60; return (h?String(h)+":":"")+String(m).padStart(2,"0")+":"+String(s).padStart(2,"0"); }}
function nameOf(p){{return [p.last_name,p.first_name,p.middle_name].filter(Boolean).join(" ")||"Без имени";}}
function groupOf(p){{return p.group_name||"Без группы";}}
function courseOf(p){{return p.course_id||"Дистанция";}}
function sessionOf(p){{return p.session_name||([p.session_date,p.session_time].filter(Boolean).join(" "))||p.course_id||"Блок программы";}}
function resultSort(a,b){{const af=a.result_seconds!==null&&a.result_seconds!==undefined,bf=b.result_seconds!==null&&b.result_seconds!==undefined;if(af!==bf)return af?-1:1;if(af&&bf)return a.result_seconds-b.result_seconds;return Number(a.bib_number||999999)-Number(b.bib_number||999999);}}
function places(arr){{let pos=0,last=null;return arr.map((p,i)=>{{let place="";if(p.result_seconds!==null&&p.result_seconds!==undefined){{if(last!==p.result_seconds){{pos=i+1;last=p.result_seconds;}}place=pos;}}return [p,place];}});}}
function filteredBase(){{return all.filter(p=>(!selectedCourse||sessionOf(p)===selectedCourse)&&(!selectedGroup||groupOf(p)===selectedGroup));}}
function renderTabs(){{const courses=[...new Set(all.map(sessionOf))].sort(); if(!selectedCourse&&courses.length) selectedCourse=courses[0]; const el=document.getElementById("courseTabs"); el.innerHTML=courses.map(c=>`<button class="live-tab ${{selectedCourse===c?'active':''}}" data-course="${{h(c)}}">${{h(c)}}</button>`).join(""); el.querySelectorAll(".live-tab").forEach(b=>b.onclick=()=>{{selectedCourse=b.dataset.course; selectedGroup=""; render();}});}}
function renderPills(){{const base=all.filter(p=>!selectedCourse||sessionOf(p)===selectedCourse); const groups=[...new Set(base.map(groupOf))].sort(); const el=document.getElementById("groupPills"); el.innerHTML=`<button class="group-pill ${{!selectedGroup?'active':''}}" data-group="">Все</button>`+groups.map(g=>`<button class="group-pill ${{selectedGroup===g?'active':''}}" data-group="${{h(g)}}">${{h(g)}}</button>`).join(""); el.querySelectorAll(".group-pill").forEach(b=>b.onclick=()=>{{selectedGroup=b.dataset.group||""; render();}});}}
function renderCards(){{const q=(document.getElementById("search").value||"").toLowerCase().trim(); const cards=document.getElementById("cards"); const searchTable=document.getElementById("searchTable"); if(q){{const found=places(all.filter(p=>(String(p.bib_number||"")+" "+nameOf(p)+" "+String(p.organization||"")+" "+groupOf(p)+" "+courseOf(p)).toLowerCase().includes(q)).sort(resultSort)); document.getElementById("searchRows").innerHTML=found.map(([p,pl])=>`<tr><td>${{h(pl)}}</td><td>${{h(p.bib_number)}}</td><td>${{h(nameOf(p))}}</td><td>${{h(groupOf(p))}}</td><td>${{h(p.organization)}}</td><td><b>${{h(fmt(p.result_seconds))}}</b></td></tr>`).join("")||`<tr><td colspan="6">Ничего не найдено</td></tr>`; cards.style.display="none"; searchTable.style.display="block"; return;}} cards.style.display="grid"; searchTable.style.display="none"; const base=all.filter(p=>!selectedCourse||sessionOf(p)===selectedCourse); const groups=(selectedGroup?[selectedGroup]:[...new Set(base.map(groupOf))].sort()); cards.innerHTML=groups.map(g=>{{const arr=places(base.filter(p=>groupOf(p)===g).sort(resultSort)).slice(0,TOP_N); return `<article class="group-card"><div class="group-card-head"><span class="group-name">${{h(g)}}</span><span class="group-sub">первые ${{TOP_N}}</span></div>${{arr.length?`<div class="result-list">${{arr.map(([p,pl])=>`<div class="result-row"><div class="result-place">${{h(pl)}}</div><div class="result-name">${{h(p.bib_number?String(p.bib_number)+" ":"")}}${{h(nameOf(p))}}</div><div class="result-team">${{h(p.organization)}}</div><div class="result-time">${{h(fmt(p.result_seconds))}}</div></div>`).join("")}}</div>`:`<div class="empty">Нет результатов</div>`}}</article>`;}}).join("");}}
function renderStats(){{const base=filteredBase(); const fin=all.filter(p=>p.result_seconds!==null&&p.result_seconds!==undefined).length; const marks=all.reduce((a,p)=>a+Number(p.marks_count||0),0); document.getElementById("stats").textContent=`участников: ${{all.length}} · финишировали: ${{fin}} · отметок: ${{marks}}`;}}
function render(){{renderTabs();renderPills();renderCards();renderStats(); document.getElementById("pageTitle").textContent=selectedCourse||"{esc(event.get('event_name') or event_id)}";}}
async function refresh(){{try{{const r=await fetch(api,{{cache:"no-store"}}); const j=await r.json(); all=j.participants||[]; render(); document.getElementById("updated").textContent="обновлено "+new Date().toLocaleTimeString();}}catch(e){{document.getElementById("updated").textContent="ошибка обновления";console.warn(e);}}}}
document.getElementById("search").addEventListener("input",renderCards);
document.getElementById("clearFilter").onclick=()=>{{document.getElementById("search").value="";selectedGroup="";render();}};
document.getElementById("autoBtn").onclick=()=>{{auto=!auto;document.getElementById("autoBtn").textContent=auto?"Остановить автопоказ":"Автопоказ";if(auto){{let i=0;autoTimer=setInterval(()=>{{const groups=[...new Set(all.filter(p=>!selectedCourse||sessionOf(p)===selectedCourse).map(groupOf))].sort();if(groups.length){{selectedGroup=groups[i%groups.length];i++;render();}}}},9000);}}else if(autoTimer)clearInterval(autoTimer);}};
setInterval(()=>{{document.getElementById("clock").textContent=new Date().toLocaleTimeString();}},500);
refresh();setInterval(refresh,7000);
</script></body></html>"""
        self.send_text(html, 200, "text/html; charset=utf-8")

    def public_orgeo_live_page(self, db: sqlite3.Connection, event_id: str) -> None:
        payload = self.public_results_payload(db, event_id)
        event = payload["event"]
        event_id_q = urllib.parse.quote(event_id)
        html = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>
<title>{esc(event.get('event_name') or event_id)} — Live</title>
{self.public_css()}
<style>
body{{background:#eef3f8;color:#172033;font-family:Arial,Helvetica,sans-serif}}
.site.live-orgeo{{max-width:1440px;padding:0 14px 28px}}
.orgeo-top{{background:#1d6fb8;color:#fff;margin:0 -14px 14px;padding:10px 18px;box-shadow:0 2px 8px rgba(0,0,0,.15)}}
.orgeo-top-inner{{max-width:1440px;margin:0 auto;display:flex;justify-content:space-between;align-items:center;gap:14px}}
.orgeo-brand{{font-size:22px;font-weight:900;letter-spacing:.02em}}
.orgeo-brand span{{font-size:13px;font-weight:500;opacity:.88;margin-left:8px}}
.orgeo-nav{{display:flex;gap:8px;flex-wrap:wrap}}
.orgeo-nav a{{color:#fff;text-decoration:none;background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.25);padding:7px 10px;border-radius:4px;font-weight:700}}
.event-head{{background:#fff;border:1px solid #d9e2ec;border-radius:4px;padding:14px 16px;margin:12px 0;box-shadow:0 1px 4px rgba(15,23,42,.08)}}
.event-head h1{{font-size:25px;margin:0 0 6px;color:#172033}}
.event-meta{{display:flex;gap:14px;flex-wrap:wrap;color:#5a6b7d;font-size:14px}}
.live-layout{{display:grid;grid-template-columns:270px 1fr;gap:14px;align-items:start}}
.side-box,.main-box{{background:#fff;border:1px solid #d9e2ec;border-radius:4px;box-shadow:0 1px 4px rgba(15,23,42,.08)}}
.side-title{{background:#f7fafc;border-bottom:1px solid #d9e2ec;padding:10px 12px;font-weight:900;color:#2b3b4d}}
.group-list{{display:grid;padding:8px;gap:6px}}
.group-btn{{display:flex;justify-content:space-between;gap:8px;align-items:center;border:1px solid #d9e2ec;background:#fff;color:#1d4f82;border-radius:4px;padding:9px 10px;font-weight:800;cursor:pointer;text-align:left}}
.group-btn.active{{background:#1d6fb8;color:#fff;border-color:#1d6fb8}}
.group-btn small{{font-weight:700;opacity:.75}}
.control-row{{display:flex;gap:8px;flex-wrap:wrap;padding:10px;border-top:1px solid #eef2f7}}
.control-row button,.control-row select{{border:1px solid #cbd5e1;background:#fff;border-radius:4px;padding:8px 10px;font-weight:800;color:#1d4f82;cursor:pointer}}
.last-activity{{margin-top:12px}}
.last-item{{padding:10px 12px;border-bottom:1px solid #eef2f7;display:grid;gap:3px}}
.last-item b{{font-size:14px;color:#172033}}
.last-item span{{font-size:13px;color:#607286}}
.score-grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:0 0 12px}}
.score-card{{background:#fff;border:1px solid #d9e2ec;border-radius:4px;padding:12px;box-shadow:0 1px 4px rgba(15,23,42,.08)}}
.score-card b{{display:block;font-size:28px;color:#1d6fb8}}
.score-card span{{color:#607286;font-size:13px;text-transform:uppercase;font-weight:800}}
.main-box-head{{display:flex;justify-content:space-between;gap:12px;align-items:center;background:#f7fafc;border-bottom:1px solid #d9e2ec;padding:10px 12px}}
.main-box-head h2{{margin:0;font-size:20px;color:#172033}}
.search{{border:1px solid #cbd5e1;border-radius:4px;padding:8px 10px;min-width:260px}}
.results-table{{width:100%;border-collapse:collapse;font-size:14px}}
.results-table th{{background:#eef3f8;color:#35475c;text-align:left;border-bottom:1px solid #d9e2ec;padding:8px;position:sticky;top:0;z-index:2}}
.results-table td{{border-bottom:1px solid #eef2f7;padding:8px;vertical-align:middle}}
.results-table tr:hover{{background:#f8fbff}}
.place{{font-size:20px;font-weight:900;color:#1d6fb8;text-align:center}}
.bib{{display:inline-block;background:#eaf3fc;color:#1d4f82;border:1px solid #cfe3f6;border-radius:4px;padding:4px 7px;font-weight:900}}
.name{{font-weight:900;color:#172033}}
.team{{color:#607286;font-size:13px;margin-top:2px}}
.result{{font-size:18px;font-weight:900;color:#172033;white-space:nowrap}}
.lag{{color:#b45309;font-weight:800;white-space:nowrap}}
.status-ok{{color:#15803d;font-weight:900}}
.status-warn{{color:#b45309;font-weight:900}}
.status-bad{{color:#b91c1c;font-weight:900}}
.footer-note{{font-size:12px;color:#607286;margin:14px 0;text-align:center}}
.auto-badge{{display:inline-flex;align-items:center;gap:6px;color:#15803d;font-weight:900}}
.dot-live{{width:8px;height:8px;border-radius:50%;background:#22c55e;display:inline-block;animation:blink 1.4s infinite}}
@keyframes blink{{50%{{opacity:.35}}}}
@media(max-width:980px){{.live-layout{{grid-template-columns:1fr}}.score-grid{{grid-template-columns:repeat(2,1fr)}}.main-box-head{{display:block}}.search{{min-width:0;width:100%;margin-top:8px}}.results-table{{min-width:900px}}.table-scroll{{overflow-x:auto}}}}
</style></head><body>
<div class='orgeo-top'><div class='orgeo-top-inner'><div class='orgeo-brand'>Live <span>трансляция результатов</span></div><nav class='orgeo-nav'><a href='/event/{event_id_q}'>Карточка</a><a href='/public/{event_id_q}/map'>GPS</a><a href='/public/{event_id_q}/tv'>Табло</a></nav></div></div>
<main class='site live-orgeo'>
<section class='event-head'><h1>{esc(event.get('event_name') or event_id)}</h1><div class='event-meta'><span>{esc(event.get('start_date') or 'Дата не указана')}</span><span>{esc(event.get('location') or 'Место не указано')}</span><span class='auto-badge'><i class='dot-live'></i><span id='updated'>live</span></span></div></section>
<section class='score-grid'>
  <div class='score-card'><b id='stTotal'>0</b><span>Участников</span></div>
  <div class='score-card'><b id='stFinished'>0</b><span>Финишировали</span></div>
  <div class='score-card'><b id='stStarted'>0</b><span>На дистанции</span></div>
  
</section>
<section class='live-layout'>
  <aside>
    <div class='side-box'><div class='side-title'>Группы</div><div id='groups' class='group-list'></div><div class='control-row'><button type='button' id='autoGroups'>Автопрокрутка групп</button><button type='button' id='allGroups'>Все</button></div></div>
    <div class='side-box last-activity'><div class='side-title'>Последняя активность</div><div id='lastActivity'></div></div>
  </aside>
  <section class='main-box'>
    <div class='main-box-head'><h2 id='tableTitle'>Результаты</h2><input class='search' id='search' placeholder='Поиск по номеру, фамилии, команде'></div>
    <div class='table-scroll'><table class='results-table'><thead><tr><th>#</th><th>Номер</th><th>Участник</th><th>Год</th><th>Команда</th><th>Результат</th><th>Отставание</th><th>Группа</th><th>Старт</th><th>Статус</th></tr></thead><tbody id='resultsBody'></tbody></table></div>
  </section>
</section>
<div class='footer-note'>Результаты на странице являются предварительными. Обновление каждые 7 секунд.</div>
</main>
<script>
const api="/api/public/events/{event_id_q}/results";
let data=[], selectedGroup="", auto=false, autoTimer=null, groupsList=[];
function h(v){{return String(v??"").replace(/[&<>"']/g,ch=>({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[ch]));}}
function fmt(sec){{ if(sec===null||sec===undefined||isNaN(sec)) return "—"; sec=Math.max(0,Math.round(sec)); const h=Math.floor(sec/3600), m=Math.floor((sec%3600)/60), s=sec%60; return (h?String(h)+":":"")+String(m).padStart(2,"0")+":"+String(s).padStart(2,"0"); }}
function nameOf(p){{return [p.last_name,p.first_name,p.middle_name].filter(Boolean).join(" ")||"Без имени";}}
function timeOnly(v){{if(!v)return "—"; const d=new Date(v); return isNaN(d)?String(v).slice(11,19):d.toLocaleTimeString();}}
function groupOf(p){{return p.group_name||p.course_id||"Без группы";}}
function statusClass(s){{s=String(s||"").toUpperCase(); if(s==="REGISTERED"||s==="FINISHED"||s==="OK")return"status-ok"; if(s==="DNF"||s==="DSQ"||s==="BLOCKED")return"status-bad"; return"status-warn";}}
function statusText(p){{ if(p.result_seconds!==null&&p.result_seconds!==undefined)return "OK"; if(p.actual_start_time||p.first_mark_time)return "на дистанции"; return p.status||"заявлен"; }}
function sortResults(arr){{return arr.slice().sort((a,b)=>{{ const af=a.result_seconds!==null&&a.result_seconds!==undefined, bf=b.result_seconds!==null&&b.result_seconds!==undefined; if(af!==bf)return af?-1:1; if(af&&bf)return a.result_seconds-b.result_seconds; return Number(a.bib_number||999999)-Number(b.bib_number||999999); }});}}
function computePlaces(arr){{let pos=0,last=null; return arr.map((p,i)=>{{let place=""; if(p.result_seconds!==null&&p.result_seconds!==undefined){{ if(last!==p.result_seconds){{pos=i+1;last=p.result_seconds;}} place=pos; }} return [p,place];}});}}
function renderGroups(){{ const counts={{}}; data.forEach(p=>counts[groupOf(p)]=(counts[groupOf(p)]||0)+1); groupsList=Object.keys(counts).sort(); const html=`<button class="group-btn ${{!selectedGroup?'active':''}}" data-g=""><span>Все</span><small>${{data.length}}</small></button>`+groupsList.map(g=>`<button class="group-btn ${{selectedGroup===g?'active':''}}" data-g="${{h(g)}}"><span>${{h(g)}}</span><small>${{counts[g]}}</small></button>`).join(""); document.getElementById("groups").innerHTML=html; document.querySelectorAll(".group-btn").forEach(b=>b.onclick=()=>{{selectedGroup=b.dataset.g||""; render();}});}}
function renderTable(){{ const q=(document.getElementById("search").value||"").toLowerCase().trim(); let arr=data.filter(p=>(!selectedGroup||groupOf(p)===selectedGroup)); if(q)arr=arr.filter(p=>(String(p.bib_number||"")+" "+nameOf(p)+" "+String(p.organization||"")+" "+groupOf(p)).toLowerCase().includes(q)); const sorted=computePlaces(sortResults(arr)); const leader=sorted.find(x=>x[0].result_seconds!==null&&x[0].result_seconds!==undefined); const leaderTime=leader?leader[0].result_seconds:null; document.getElementById("tableTitle").textContent=selectedGroup?selectedGroup:"Все группы"; document.getElementById("resultsBody").innerHTML=sorted.map(([p,place])=>{{ const lag=(leaderTime!==null&&p.result_seconds!==null&&p.result_seconds!==undefined&&p.result_seconds!==leaderTime)?"+"+fmt(p.result_seconds-leaderTime):""; return `<tr><td class="place">${{h(place)}}</td><td><span class="bib">${{h(p.bib_number||"—")}}</span></td><td><div class="name">${{h(nameOf(p))}}</div><div class="team">${{h(p.organization)}}</div></td><td>${{h(p.birth_year)}}</td><td>${{h(p.organization)}}</td><td class="result">${{h(fmt(p.result_seconds))}}</td><td class="lag">${{h(lag)}}</td><td>${{h(groupOf(p))}}</td><td>${{h(timeOnly(p.actual_start_time||p.planned_start_time||p.first_mark_time))}}</td><td class="${{statusClass(p.status)}}">${{h(statusText(p))}}</td></tr>`; }}).join("")||`<tr><td colspan="10">Нет данных</td></tr>`;}}
function renderActivity(){{ const items=[]; data.forEach(p=>{{ if(p.finish_time)items.push({{t:p.finish_time,main:`Финиш: №${{p.bib_number||""}} ${{nameOf(p)}}`,sub:`${{groupOf(p)}} · ${{fmt(p.result_seconds)}}`}}); else if(p.first_mark_time)items.push({{t:p.first_mark_time,main:`Отметка: №${{p.bib_number||""}} ${{nameOf(p)}}`,sub:`${{groupOf(p)}}`}}); }}); items.sort((a,b)=>Date.parse(b.t)-Date.parse(a.t)); document.getElementById("lastActivity").innerHTML=items.slice(0,8).map(x=>`<div class="last-item"><b>${{h(x.main)}}</b><span>${{h(timeOnly(x.t))}} · ${{h(x.sub)}}</span></div>`).join("")||`<div class="last-item"><span>Данные ещё не поступили</span></div>`;}}
function renderStats(){{document.getElementById("stTotal").textContent=data.length; document.getElementById("stFinished").textContent=data.filter(p=>p.result_seconds!==null&&p.result_seconds!==undefined).length; document.getElementById("stStarted").textContent=data.filter(p=>(p.actual_start_time||p.first_mark_time)&&(p.result_seconds===null||p.result_seconds===undefined)).length; const stMarks=document.getElementById("stMarks"); if(stMarks) stMarks.textContent=data.reduce((a,p)=>a+Number(p.marks_count||0),0);}}
function render(){{renderGroups();renderStats();renderActivity();renderTable();}}
async function refresh(){{try{{const r=await fetch(api,{{cache:"no-store"}}); const j=await r.json(); data=j.participants||[]; render(); document.getElementById("updated").textContent="обновлено "+new Date().toLocaleTimeString();}}catch(e){{document.getElementById("updated").textContent="ошибка обновления";console.warn(e);}}}}
document.getElementById("search").addEventListener("input",renderTable);
document.getElementById("allGroups").onclick=()=>{{selectedGroup="";render();}};
document.getElementById("autoGroups").onclick=()=>{{auto=!auto; document.getElementById("autoGroups").textContent=auto?"Остановить автопрокрутку":"Автопрокрутка групп"; if(auto){{let i=0; autoTimer=setInterval(()=>{{if(!groupsList.length)return; selectedGroup=groupsList[i%groupsList.length]; i++; render();}},8000);}} else if(autoTimer) clearInterval(autoTimer);}};
refresh(); setInterval(refresh,7000);
</script></body></html>"""
        self.send_text(html, 200, "text/html; charset=utf-8")

    def public_tv_board_page(self, db: sqlite3.Connection, event_id: str) -> None:
        payload = self.public_results_payload(db, event_id)
        event = payload["event"]
        event_id_q = urllib.parse.quote(event_id)
        token_q = urllib.parse.quote(str(event.get("event_token") or ""))
        html = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>
<title>{esc(event.get('event_name') or event_id)} — Live-табло</title>
{self.public_css()}
<style>
body{{background:#07111f;color:#e5eefb}}
.site.tv{{max-width:1600px}}
.global-nav{{background:rgba(15,23,42,.92);border-color:rgba(148,163,184,.22)}}
.global-brand,.nav-link{{color:#e5eefb!important}}
.tv-hero{{display:grid;grid-template-columns:1.2fr .8fr;gap:18px;align-items:stretch;margin:18px 0}}
.tv-title{{background:linear-gradient(135deg,#1d4ed8,#0f172a);border:1px solid rgba(148,163,184,.28);border-radius:28px;padding:24px;box-shadow:0 24px 80px rgba(0,0,0,.25)}}
.tv-title h1{{font-size:44px;line-height:1.05;margin:0 0 10px;color:#fff}}
.tv-title p{{color:#cbd5e1;font-size:18px;margin:0}}
.tv-clock{{background:rgba(15,23,42,.82);border:1px solid rgba(148,163,184,.28);border-radius:28px;padding:24px;display:flex;flex-direction:column;justify-content:center;align-items:center}}
.tv-clock strong{{font-size:54px;color:#fff;letter-spacing:.04em}}
.tv-clock span{{color:#94a3b8}}
.tv-stats{{display:grid;grid-template-columns:repeat(5,1fr);gap:12px;margin:14px 0 18px}}
.tv-stat{{background:rgba(15,23,42,.82);border:1px solid rgba(148,163,184,.25);border-radius:22px;padding:16px}}
.tv-stat b{{display:block;color:#fff;font-size:32px}}
.tv-stat span{{color:#94a3b8;font-size:13px;text-transform:uppercase;letter-spacing:.06em}}
.tv-grid{{display:grid;grid-template-columns:1.1fr .9fr;gap:16px}}
.tv-panel{{background:rgba(15,23,42,.82);border:1px solid rgba(148,163,184,.25);border-radius:24px;padding:16px;min-height:220px;box-shadow:0 20px 60px rgba(0,0,0,.18)}}
.tv-panel h2{{color:#fff;margin:0 0 12px;font-size:22px;display:flex;justify-content:space-between;gap:10px;align-items:center}}
.tv-select{{background:#0f172a;color:#e5eefb;border:1px solid rgba(148,163,184,.4);border-radius:14px;padding:9px 12px;font-size:15px}}
.leader-list,.finish-list,.mark-list{{display:grid;gap:10px}}
.leader{{display:grid;grid-template-columns:58px 1fr auto;gap:12px;align-items:center;background:rgba(30,41,59,.78);border:1px solid rgba(148,163,184,.16);border-radius:18px;padding:12px}}
.place{{font-size:24px;font-weight:900;text-align:center;color:#facc15}}
.leader:nth-child(1) .place{{font-size:34px}}
.person b{{display:block;color:#fff;font-size:19px}}
.person span{{display:block;color:#94a3b8;font-size:13px}}
.result{{font-size:24px;font-weight:900;color:#bfdbfe;white-space:nowrap}}
.row{{display:grid;grid-template-columns:auto 1fr auto;gap:10px;align-items:center;background:rgba(30,41,59,.65);border-radius:16px;padding:10px 12px}}
.bib{{background:#1d4ed8;color:#fff;border-radius:999px;padding:6px 10px;font-weight:900}}
.time{{color:#bfdbfe;font-weight:900;white-space:nowrap}}
.muted-tv{{color:#94a3b8}}
.status-line{{display:flex;gap:10px;flex-wrap:wrap;margin-top:10px;color:#94a3b8}}
.pulse{{display:inline-block;width:10px;height:10px;border-radius:50%;background:#22c55e;box-shadow:0 0 0 0 rgba(34,197,94,.65);animation:pulse 1.5s infinite}}
@keyframes pulse{{70%{{box-shadow:0 0 0 10px rgba(34,197,94,0)}}100%{{box-shadow:0 0 0 0 rgba(34,197,94,0)}}}}
.fullscreen-btn{{position:fixed;right:18px;bottom:18px;z-index:30;border:1px solid rgba(148,163,184,.3);background:#1d4ed8;color:#fff;border-radius:999px;padding:12px 16px;font-weight:900;cursor:pointer}}
@media(max-width:900px){{.tv-hero,.tv-grid{{grid-template-columns:1fr}}.tv-stats{{grid-template-columns:repeat(2,1fr)}}.tv-title h1{{font-size:30px}}.tv-clock strong{{font-size:38px}}.leader{{grid-template-columns:44px 1fr}}.result{{grid-column:2;font-size:20px}}}}
</style></head><body><main class='site tv'>
{self.global_nav(event, 'tv')}
<section class='tv-hero'>
  <div class='tv-title'><h1>{esc(event.get('event_name') or event_id)}</h1><p>{esc(event.get('location') or 'Место не указано')} · {esc(event.get('start_date') or 'Дата не указана')}</p><div class='status-line'><span><i class='pulse'></i> live</span><span id='updated'>обновление…</span></div></div>
  <div class='tv-clock'><strong id='clock'>--:--:--</strong><span>текущее время</span></div>
</section>
<section class='tv-stats'>
  <div class='tv-stat'><b id='stTotal'>0</b><span>участников</span></div>
  <div class='tv-stat'><b id='stStarted'>0</b><span>на дистанции</span></div>
  <div class='tv-stat'><b id='stFinished'>0</b><span>финишировали</span></div>
  
  <div class='tv-stat'><b id='stGps'>0</b><span>GPS</span></div>
</section>
<section class='tv-grid'>
  <div class='tv-panel'><h2><span>Лидеры</span><select id='groupFilter' class='tv-select'><option value=''>Все группы</option></select></h2><div id='leaders' class='leader-list'></div></div>
  <div class='tv-panel'><h2>Последние финиши</h2><div id='finishes' class='finish-list'></div></div>
  <div class='tv-panel'><h2>Последние отметки</h2><div id='marks' class='mark-list'></div></div>
  <div class='tv-panel'><h2>Сейчас на дистанции</h2><div id='onCourse' class='finish-list'></div></div>
</section>
<button class='fullscreen-btn' onclick='document.documentElement.requestFullscreen && document.documentElement.requestFullscreen()'>На весь экран</button>
</main>
<script>
const eventId="{event_id_q}";
const apiResults="/api/public/events/"+eventId+"/results";
const apiLive="/api/events/"+eventId+"/gps/live.json?token={token_q}";
let currentGroup="";
function h(v){{return String(v??"").replace(/[&<>"']/g,ch=>({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[ch]));}}
function fmt(sec){{ if(sec===null||sec===undefined) return "—"; sec=Math.max(0,Math.round(sec)); const h=Math.floor(sec/3600), m=Math.floor((sec%3600)/60), s=sec%60; return (h?String(h)+":":"")+String(m).padStart(2,"0")+":"+String(s).padStart(2,"0"); }}
function nameOf(p){{ return [p.last_name,p.first_name,p.middle_name].filter(Boolean).join(" ") || "Без имени"; }}
function markTime(v){{ if(!v) return "—"; const d=new Date(v); return isNaN(d)?String(v):d.toLocaleTimeString(); }}
function render(payload, gps) {{
  const participants=payload.participants||[];
  const groups=[...new Set(participants.map(p=>p.group_name||p.course_id||"Без группы"))].sort();
  const sel=document.getElementById("groupFilter");
  const old=sel.value;
  sel.innerHTML="<option value=''>Все группы</option>"+groups.map(g=>`<option value="${{h(g)}}">${{h(g)}}</option>`).join("");
  sel.value=groups.includes(old)?old:"";
  currentGroup=sel.value;
  const filtered=participants.filter(p=>!currentGroup || (p.group_name||p.course_id||"Без группы")===currentGroup);
  const finishers=filtered.filter(p=>p.result_seconds!==null && p.result_seconds!==undefined).sort((a,b)=>(a.result_seconds||0)-(b.result_seconds||0));
  const started=filtered.filter(p=>(p.actual_start_time||p.first_mark_time) && (p.result_seconds===null || p.result_seconds===undefined));
  const totalMarks=participants.reduce((a,p)=>a+Number(p.marks_count||0),0);
  const gpsUsers=participants.filter(p=>Number(p.track_points_count||0)>0).length;
  document.getElementById("stTotal").textContent=participants.length;
  document.getElementById("stStarted").textContent=started.length;
  document.getElementById("stFinished").textContent=participants.filter(p=>p.result_seconds!==null && p.result_seconds!==undefined).length;
  const stMarks=document.getElementById("stMarks"); if(stMarks) stMarks.textContent=totalMarks;
  document.getElementById("stGps").textContent=gpsUsers;
  document.getElementById("leaders").innerHTML=(finishers.slice(0,8).map((p,i)=>`<div class='leader'><div class='place'>${{i+1}}</div><div class='person'><b>${{h(nameOf(p))}}</b><span>№ ${{h(p.bib_number)}} · ${{h(p.group_name||p.course_id)}} · ${{h(p.organization)}}</span></div><div class='result'>${{h(fmt(p.result_seconds))}}</div></div>`).join("") || "<div class='muted-tv'>Пока нет финишировавших</div>");
  document.getElementById("finishes").innerHTML=(finishers.slice(-8).reverse().map(p=>`<div class='row'><span class='bib'>${{h(p.bib_number||"—")}}</span><div><b>${{h(nameOf(p))}}</b><br><span class='muted-tv'>${{h(p.group_name||p.course_id)}}</span></div><span class='time'>${{h(fmt(p.result_seconds))}}</span></div>`).join("") || "<div class='muted-tv'>Финишей пока нет</div>");
  document.getElementById("onCourse").innerHTML=(started.slice(0,10).map(p=>`<div class='row'><span class='bib'>${{h(p.bib_number||"—")}}</span><div><b>${{h(nameOf(p))}}</b><br><span class='muted-tv'>${{h(p.group_name||p.course_id)}}</span></div><span class='time'>идёт</span></div>`).join("") || "<div class='muted-tv'>Нет активных участников</div>");
  const latest=[];
  participants.forEach(p=>{{ if(p.first_mark_time) latest.push({{t:p.first_mark_time,txt:`№ ${{p.bib_number||""}} ${{nameOf(p)}}`,sub:`отметки: ${{p.marks_count||0}} · ${{p.group_name||p.course_id||""}}`}}); if(p.finish_time) latest.push({{t:p.finish_time,txt:`Финиш № ${{p.bib_number||""}} ${{nameOf(p)}}`,sub:fmt(p.result_seconds)}}); }});
  latest.sort((a,b)=>Date.parse(b.t)-Date.parse(a.t));
  document.getElementById("marks").innerHTML=(latest.slice(0,10).map(x=>`<div class='row'><span class='time'>${{h(markTime(x.t))}}</span><div><b>${{h(x.txt)}}</b><br><span class='muted-tv'>${{h(x.sub)}}</span></div><span></span></div>`).join("") || "<div class='muted-tv'>Отметок пока нет</div>");
  document.getElementById("updated").textContent="обновлено "+new Date().toLocaleTimeString();
}}
async function refresh(){{
  try {{
    const res=await fetch(apiResults,{{cache:"no-store"}});
    const payload=await res.json();
    let gps=null;
    try{{const gr=await fetch(apiLive,{{cache:"no-store"}}); gps=await gr.json();}}catch(e){{}}
    render(payload,gps);
  }} catch(e) {{
    document.getElementById("updated").textContent="ошибка обновления";
    console.warn(e);
  }}
}}
document.getElementById("groupFilter").addEventListener("change",()=>{{currentGroup=document.getElementById("groupFilter").value;refresh();}});
setInterval(()=>{{document.getElementById("clock").textContent=new Date().toLocaleTimeString();}},500);
refresh();
setInterval(refresh,7000);
</script></body></html>"""
        self.send_text(html, 200, "text/html; charset=utf-8")

    def public_event_map_page(self, db: sqlite3.Connection, event_id: str) -> None:
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Соревнование не найдено")
        live_bundle = self.gps_live_bundle(db, event_id)
        data = live_bundle["participants"]
        course_colors = live_bundle["course_colors"]
        course_routes = live_bundle["course_routes"]

        data_json = json_for_script(data)
        colors_json = json_for_script(course_colors)
        routes_json = json_for_script(course_routes)
        event_id_q = urllib.parse.quote(event_id)

        html = f"""<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{esc(event['event_name'])} — GPS и дистанции</title>{self.public_css()}<link rel='stylesheet' href='https://unpkg.com/leaflet@1.9.4/dist/leaflet.css'><script src='https://unpkg.com/leaflet@1.9.4/dist/leaflet.js'></script><style>.course-panel{{display:grid;gap:10px;margin:10px 0 16px}}.course-check{{display:grid;grid-template-columns:auto 1fr auto;gap:8px;align-items:center;border:1px solid var(--line);border-radius:14px;padding:10px;background:#fff}}.course-check input{{width:auto}}.course-dot{{width:14px;height:14px;border-radius:50%;display:inline-block}}.cp-label{{background:#fff;border:2px solid #111;border-radius:999px;padding:2px 6px;font-weight:900;font-size:12px;box-shadow:0 2px 8px rgba(0,0,0,.18)}}.map-note{{font-size:13px;color:var(--muted);margin:6px 0 0}}.route-missing{{font-size:12px;color:#b45309;margin-top:4px}}.subtle{{opacity:.75;font-size:13px}}.track-item.is-stale{{opacity:.55}}.live-dot{{display:inline-block;width:8px;height:8px;border-radius:50%;background:#16a34a;margin-right:6px}}</style></head><body>{self.global_nav(event, 'map')}<main class='page'><section class='hero compact'><div><p><a href='/event/{event_id_q}'>← карточка события</a> · <a href='/public/{event_id_q}'>результаты</a></p><div class='eyebrow'>GPS-трансляция и карта дистанций</div><h1>{esc(event['event_name'])}</h1><p class='muted'>Карта показывает GPS-треки участников и схему дистанций по координатам КП. Данные обновляются тихо, без перезагрузки страницы и сброса масштаба карты.</p></div><div class='hero-actions'><button class='button' id='refreshNow' type='button'>Обновить данные</button><button class='button' id='toggleLive' type='button'>Пауза live</button><div class='refresh-box subtle' id='liveStatus'>Live</div></div></section><section class='split'><div class='panel grow'><div class='panel-head'><h2>Карта трансляции</h2><div class='toolbar replay'><button class='button primary' id='playAll'>Replay</button><input type='range' id='timeSlider' min='0' max='0' value='0'><span id='timeLabel' class='muted'>—</span></div></div><div id='live-map' class='map map-large'></div><div id='legend' class='legend'></div><p class='map-note'>Линии дистанций строятся по таблице «Дистанции и порядок прохождения». КП без координат не отображаются до выгрузки постановщиком.</p></div><aside class='panel side'><div class='panel-head'><h2>Дистанции на карте</h2></div><div class='toolbar'><button class='button' id='selectAllCourses'>Все</button><button class='button' id='clearCourses'>Скрыть</button></div><label class='course-check'><input type='checkbox' id='filterTracksByCourse'><span>Показывать участников только выбранных дистанций</span></label><div id='coursePanel' class='course-panel'></div><hr><div class='panel-head'><h2>Участники с GPS</h2><input id='trackFilter' type='search' placeholder='Поиск участника'></div><div id='trackList' class='track-list'></div></aside></section></main><script>
let data={data_json};
let courseColors={colors_json};
let courseRoutes={routes_json};
const eventId="{event_id_q}";
const apiUrl="/api/events/{event_id_q}/gps/live.json?token={urllib.parse.quote(event['event_token'])}";
const map=L.map('live-map');
L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',{{maxZoom:19,attribution:'© OpenStreetMap'}}).addTo(map);

const all=L.featureGroup().addTo(map);
const routesGroup=L.featureGroup().addTo(map);
const trackList=document.getElementById('trackList');
const coursePanel=document.getElementById('coursePanel');
const slider=document.getElementById('timeSlider');
const timeLabel=document.getElementById('timeLabel');
const liveStatus=document.getElementById('liveStatus');

let objsById=new Map();
let routeObjs=new Map();
let allTimes=[];
let autoLive=true;
let livePaused=false;
let userMovedMap=false;
let initialized=false;
let lastFetchOkAt=0;

map.on('zoomstart movestart',()=>{{userMovedMap=true;}});

function ts(p){{const v=Date.parse(p.timestamp_device||'');return Number.isFinite(v)?Math.floor(v/1000):null;}}
function fmt(t){{if(!t)return '—';return new Date(t*1000).toLocaleTimeString();}}
function h(v){{return String(v??"").replace(/[&<>"']/g,ch=>({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[ch]));}}
function selectedCourses(){{return new Set(Array.from(routeObjs.values()).filter(r=>r.checkbox.checked).map(r=>r.route.course_id));}}

function recalcTimes(){{
  allTimes=[];
  data.forEach(item=>item.track.forEach(p=>{{p._t=ts(p); if(p._t) allTimes.push(p._t);}}));
  const minT=allTimes.length?Math.min(...allTimes):0;
  const maxT=allTimes.length?Math.max(...allTimes):0;
  slider.min=String(minT); slider.max=String(maxT);
  if(autoLive || Number(slider.value||0)===0 || Number(slider.value||0)>maxT) slider.value=String(maxT);
  updateReplay(Number(slider.value||0));
}}

function makeRoute(route){{
  const color=route.color||courseColors[route.course_id]||'#1565c0';
  const layers=[];
  const latlngs=(route.controls||[]).map(cp=>[cp.lat,cp.lon]);
  if(latlngs.length>=2){{
    layers.push(L.polyline(latlngs,{{weight:5,color:color,opacity:.88}}));
    layers.push(L.polyline(latlngs,{{weight:2,color:'#fff',opacity:.65,dashArray:'6 10'}}));
  }}
  (route.controls||[]).forEach((cp,idx)=>{{
    const label=cp.is_finish?'F':String(idx+1);
    const marker=L.circleMarker([cp.lat,cp.lon],{{radius:9,weight:3,color:color,fillColor:'#fff',fillOpacity:1}});
    marker.bindPopup(`<strong>${{h(route.course_name||route.course_id)}}</strong><br>${{h(label)}}. КП ${{h(cp.cp_id)}} ${{h(cp.cp_name)}}<br>Радиус: ${{h(cp.radius_m)}} м`);
    const icon=L.divIcon({{className:'cp-label',html:label,iconSize:null}});
    const lbl=L.marker([cp.lat,cp.lon],{{icon}});
    layers.push(marker,lbl);
  }});
  const group=L.layerGroup(layers);
  return group;
}}

function rebuildRoutes(){{
  const previouslyChecked=new Map(Array.from(routeObjs.values()).map(r=>[r.route.course_id,r.checkbox.checked]));
  routesGroup.clearLayers();
  coursePanel.innerHTML='';
  routeObjs.clear();

  courseRoutes.forEach(route=>{{
    const group=makeRoute(route);
    const checked=previouslyChecked.has(route.course_id)?previouslyChecked.get(route.course_id):true;
    if(checked) group.addTo(routesGroup);

    const inputId='course_'+String(route.course_id).replace(/[^a-zA-Z0-9_-]/g,'_');
    const div=document.createElement('label');
    div.className='course-check';
    const count=(route.controls||[]).length;
    const missing=(route.missing||[]).length;
    div.innerHTML=`<input type="checkbox" ${{checked?'checked':''}} data-course="${{h(route.course_id)}}" id="${{h(inputId)}}"><span><span class="course-dot" style="background:${{route.color}}"></span> <strong>${{h(route.course_name||route.course_id)}}</strong><br><span class="muted small">${{h(route.course_id)}} · КП на карте: ${{count}}</span>${{missing?`<div class="route-missing">Без координат: ${{h(route.missing.join(', '))}}</div>`:''}}</span><span class="muted">${{count}}</span>`;
    coursePanel.appendChild(div);
    const checkbox=div.querySelector('input');
    checkbox.addEventListener('change',()=>{{if(checkbox.checked)group.addTo(routesGroup);else routesGroup.removeLayer(group); applyCourseTrackFilter(); if(!userMovedMap) fitVisible();}});
    routeObjs.set(route.course_id,{{route,group,checkbox}});
  }});
}}

function upsertParticipant(item){{
  const id=item.participant_id;
  const color=item.color||courseColors[item.course_id]||'#1565c0';
  item.track.forEach(p=>p._t=ts(p));
  const latlngs=item.track.map(p=>[p.lat,p.lon]);

  let o=objsById.get(id);
  if(!o){{
    if(!latlngs.length) return;
    const full=L.polyline(latlngs,{{weight:2,color:color,opacity:.25}}).addTo(all);
    const active=L.polyline(latlngs,{{weight:5,color:color,opacity:.95}}).addTo(all);
    const marker=L.circleMarker(latlngs[latlngs.length-1],{{radius:7,color:color,fillColor:color,fillOpacity:1}}).bindPopup('').addTo(all);
    const el=document.createElement('label');
    el.className='track-item';
    el.innerHTML=`<input type='checkbox' checked> <span class='dot' style='background:${{color}}'></span><span class='track-main'></span><span class='muted small'></span>`;
    const checkbox=el.querySelector('input');
    checkbox.addEventListener('change',()=>applyCourseTrackFilter());
    trackList.appendChild(el);
    o={{el,checkbox,full,active,marker,item:null,text:''}};
    objsById.set(id,o);
  }}

  o.item=item;
  o.text=(item.name+' '+(item.bib_number||'')+' '+(item.course_id||'')).toLowerCase();
  o.el.dataset.course=item.course_id||'Без дистанции';
  o.el.querySelector('.dot').style.background=color;
  o.el.querySelector('.track-main').textContent=item.name||'Без имени';
  o.el.querySelector('.small').textContent=`№ ${{item.bib_number||''}} • ${{item.course_id||''}} • точек: ${{item.track.length}}`;
  o.full.setStyle({{color:color}});
  o.active.setStyle({{color:color}});
  o.marker.setStyle({{color:color,fillColor:color}});
  o.full.setLatLngs(latlngs);
  if(latlngs.length) o.marker.bindPopup(`<strong>${{h(item.name)}}</strong><br>№ ${{h(item.bib_number)}} • ${{h(item.course_id)}}<br>Точек: ${{item.track.length}}`);
}}

function renderParticipants(){{
  const seen=new Set();
  data.forEach(item=>{{seen.add(item.participant_id);upsertParticipant(item);}});
  Array.from(objsById.entries()).forEach(([id,o])=>{{
    if(!seen.has(id)){{
      [o.full,o.active,o.marker].forEach(layer=>{{try{{map.removeLayer(layer);}}catch(e){{}}}});
      o.el.remove();
      objsById.delete(id);
    }}
  }});
  applyCourseTrackFilter();
}}

function applyCourseTrackFilter(){{
  const filter=document.getElementById('filterTracksByCourse').checked;
  const selected=selectedCourses();
  objsById.forEach(o=>{{
    const item=o.item;
    const should=!filter || selected.has(item.course_id||'Без дистанции');
    const visible=should && o.checkbox.checked;
    o.el.style.opacity=should?'1':'.45';
    [o.full,o.active,o.marker].forEach(layer=>{{if(visible)layer.addTo(map);else map.removeLayer(layer);}});
  }});
  const q=(document.getElementById('trackFilter').value||'').trim().toLowerCase();
  objsById.forEach(o=>o.el.style.display=(!q||o.text.includes(q))?'':'none');
}}

function updateReplay(t){{
  timeLabel.textContent=fmt(t);
  objsById.forEach(o=>{{
    const pts=o.item.track.filter(p=>p._t&&p._t<=t);
    if(!pts.length){{o.active.setLatLngs([]);o.marker.setStyle({{opacity:0,fillOpacity:0}});return;}}
    const latlngs=pts.map(p=>[p.lat,p.lon]);
    o.active.setLatLngs(latlngs);
    o.marker.setLatLng(latlngs[latlngs.length-1]);
    o.marker.setStyle({{opacity:1,fillOpacity:1}});
  }});
}}

function fitVisible(){{
  const fg=L.featureGroup();
  routeObjs.forEach(r=>{{if(r.checkbox.checked && routesGroup.hasLayer(r.group)) r.group.eachLayer(l=>fg.addLayer(l));}});
  objsById.forEach(o=>{{if(map.hasLayer(o.full))fg.addLayer(o.full);}});
  if(fg.getLayers().length)map.fitBounds(fg.getBounds(),{{padding:[20,20]}});
}}

function renderAll(first=false){{
  rebuildRoutes();
  renderParticipants();
  recalcTimes();
  document.getElementById('legend').innerHTML=Object.entries(courseColors).map(([c,col])=>`<span class='legend-item'><i style='background:${{col}}'></i>${{h(c)}}</span>`).join('');
  if(first && (all.getLayers().length||routesGroup.getLayers().length)){{fitVisible();}}
  if(first && !all.getLayers().length && !routesGroup.getLayers().length){{map.setView([56.01,92.85],11);}}
}}

async function refreshData(manual=false){{
  if(livePaused && !manual) return;
  try{{
    if(liveStatus) liveStatus.innerHTML='<span class="live-dot"></span>обновление…';
    const res=await fetch(apiUrl,{{cache:'no-store'}});
    const json=await res.json();
    if(!json.ok) throw new Error(json.message||'Ошибка данных');
    data=json.participants||[];
    courseColors=json.course_colors||{{}};
    courseRoutes=json.course_routes||[];
    renderAll(false);
    lastFetchOkAt=Date.now();
    if(liveStatus) liveStatus.innerHTML='<span class="live-dot"></span>обновлено '+new Date().toLocaleTimeString();
  }}catch(e){{
    if(liveStatus) liveStatus.textContent='ошибка обновления';
    console.warn(e);
  }}
}}

renderAll(true);

document.getElementById('filterTracksByCourse').addEventListener('change',applyCourseTrackFilter);
document.getElementById('selectAllCourses').addEventListener('click',()=>{{routeObjs.forEach(r=>{{r.checkbox.checked=true;if(!routesGroup.hasLayer(r.group))r.group.addTo(routesGroup);}});applyCourseTrackFilter();if(!userMovedMap)fitVisible();}});
document.getElementById('clearCourses').addEventListener('click',()=>{{routeObjs.forEach(r=>{{r.checkbox.checked=false;if(routesGroup.hasLayer(r.group))routesGroup.removeLayer(r.group);}});applyCourseTrackFilter();}});
document.getElementById('trackFilter').addEventListener('input',applyCourseTrackFilter);

slider.addEventListener('input',()=>{{autoLive=false;updateReplay(Number(slider.value||0));}});
let playing=false;let timer=null;
document.getElementById('playAll').addEventListener('click',()=>{{
  playing=!playing;
  autoLive=false;
  document.getElementById('playAll').textContent=playing?'Пауза':'Replay';
  if(playing){{
    const maxT=Number(slider.max||0), minT=Number(slider.min||0);
    if(Number(slider.value)>=maxT)slider.value=String(minT);
    timer=setInterval(()=>{{
      let v=Number(slider.value||0)+5;
      if(v>=Number(slider.max||0)){{v=Number(slider.max||0);playing=false;clearInterval(timer);document.getElementById('playAll').textContent='Replay';}}
      slider.value=String(v);updateReplay(v);
    }},180);
  }}else if(timer){{clearInterval(timer);}}
}});
document.getElementById('refreshNow').addEventListener('click',()=>refreshData(true));
document.getElementById('toggleLive').addEventListener('click',(e)=>{{livePaused=!livePaused;e.target.textContent=livePaused?'Продолжить live':'Пауза live';if(!livePaused)refreshData(true);}});
setInterval(()=>refreshData(false),10000);
</script></body></html>"""
        self.send_text(html, 200, "text/html; charset=utf-8")

    def public_participant_page(self, db: sqlite3.Connection, event_id: str, participant_id: str) -> None:
        p = db.execute("SELECT * FROM participants WHERE event_id=? AND participant_id=?", (event_id, participant_id)).fetchone()
        if not p:
            raise HttpError(404, "PARTICIPANT_NOT_FOUND", "Участник не найден")
        p = row_to_dict(p)
        event = get_event(db, event_id) or {"event_id": event_id, "event_name": event_id, "event_token": "", "server_url": ""}
        track = self.public_track_payload(db, event_id, participant_id)
        marks = rows_to_dicts(db.execute("SELECT cp_id,timestamp_device,mark_type,status FROM marks WHERE event_id=? AND participant_id=? ORDER BY timestamp_device", (event_id, participant_id)).fetchall())
        course_controls = get_course_controls(db, event_id, str(p.get("course_id") or ""))
        name_text = (str(p.get("last_name") or "") + " " + str(p.get("first_name") or "") + " " + str(p.get("middle_name") or "")).strip()
        name = esc(name_text)
        pts_json = json_for_script(track)
        mark_by_cp: Dict[str, Dict[str, Any]] = {}
        for m in marks:
            mark_by_cp.setdefault(str(m.get("cp_id") or ""), m)
        start_time = str(p.get("planned_start_time") or "")
        if not start_time and marks:
            start_time = str(marks[0].get("timestamp_device") or "")
        split_rows = []
        prev_time = start_time
        controls = course_controls if course_controls else [{"sequence": i + 1, "cp_id": m.get("cp_id"), "cp_name": ""} for i, m in enumerate(marks)]
        for c in controls:
            cp_id = str(c.get("cp_id") or "")
            m = mark_by_cp.get(cp_id)
            mt = str(m.get("timestamp_device") or "") if m else ""
            total = seconds_between(start_time, mt) if start_time and mt else None
            leg = seconds_between(prev_time, mt) if prev_time and mt else None
            if mt:
                prev_time = mt
            status = "OK" if m else "нет отметки"
            status_cls = "ok" if m else "muted"
            split_rows.append(f"<tr><td>{esc(c.get('sequence'))}</td><td>{esc(cp_id)}</td><td>{esc(c.get('cp_name') or '')}</td><td>{esc(mt or '—')}</td><td>{fmt_seconds(leg)}</td><td>{fmt_seconds(total)}</td><td><span class='status {status_cls}'>{status}</span></td></tr>")
        mark_rows = "".join([f"<tr><td>{esc(m['cp_id'])}</td><td>{esc(m['timestamp_device'])}</td><td>{esc(m['mark_type'])}</td><td>{esc(m['status'])}</td></tr>" for m in marks])
        total_distance = 0.0
        for a, b in zip(track, track[1:]):
            total_distance += haversine_m(a.get("lat"), a.get("lon"), b.get("lat"), b.get("lon")) or 0.0
        track_start = track[0]["timestamp_device"] if track else ""
        track_finish = track[-1]["timestamp_device"] if track else ""
        duration_sec = seconds_between(track_start, track_finish) if track_start and track_finish else None
        avg_speed = (total_distance / duration_sec) if duration_sec and duration_sec > 0 else None
        finish_cp = str(get_event(db, event_id).get("finish_cp_id") or "FINISH")
        finish_mark = next((m for m in reversed(marks) if str(m.get("cp_id") or "") == finish_cp), None)
        result_sec = seconds_between(start_time, str(finish_mark.get("timestamp_device") or "")) if start_time and finish_mark else None
        event_id_q = urllib.parse.quote(event_id)
        avg_speed_text = f"{(avg_speed * 3.6):.1f} км/ч" if avg_speed is not None else "—"
        html = f"""<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{name} — трек</title>{self.public_css()}<link rel='stylesheet' href='https://unpkg.com/leaflet@1.9.4/dist/leaflet.css'><script src='https://unpkg.com/leaflet@1.9.4/dist/leaflet.js'></script></head><body>{self.global_nav(event, 'participant')}<main class='page'><section class='hero compact'><div><p><a href='/event/{event_id_q}'>← карточка события</a> · <a href='/public/{event_id_q}'>результаты</a> · <a href='/public/{event_id_q}/map'>GPS-трансляция</a></p><div class='eyebrow'>Карточка участника</div><h1>{name}</h1><p class='muted'>№ {p['bib_number']} • {esc(p.get('course_id') or 'Без дистанции')} • {esc(p.get('organization') or '—')}</p></div><div class='hero-actions'><button class='button' onclick='location.reload()'>Обновить</button></div></section><section class='stats-grid'><article class='stat-card'><div class='stat-label'>Результат</div><div class='stat-value'>{fmt_seconds(result_sec)}</div></article><article class='stat-card'><div class='stat-label'>Точек GPS</div><div class='stat-value'>{len(track)}</div></article><article class='stat-card'><div class='stat-label'>Длина трека</div><div class='stat-value'>{total_distance/1000:.2f} км</div></article><article class='stat-card'><div class='stat-label'>Средняя скорость</div><div class='stat-value'>{avg_speed_text}</div></article></section><section class='split'><div class='panel grow'><div class='panel-head'><h2>Трек и replay</h2><div class='toolbar'><button class='button primary' id='playBtn'>Старт replay</button><input type='range' id='trackSlider' min='0' max='{max(0, len(track)-1)}' value='0'><span id='pointLabel' class='muted'>—</span></div></div><div id='map' class='map map-large'></div></div><aside class='panel side'><div class='panel-head'><h2>Сводка</h2></div><div class='kv'><div>Первая точка</div><div>{esc(track_start or '—')}</div><div>Последняя точка</div><div>{esc(track_finish or '—')}</div><div>Длительность трека</div><div>{fmt_seconds(duration_sec)}</div><div>Отметок КП</div><div>{len(marks)}</div></div></aside></section><section class='panel'><div class='panel-head'><h2>Сплиты по КП</h2></div><div class='table-wrap'><table><thead><tr><th>#</th><th>КП</th><th>Название</th><th>Время</th><th>Этап</th><th>Итого</th><th>Статус</th></tr></thead><tbody>{''.join(split_rows)}</tbody></table></div></section><section class='panel'><div class='panel-head'><h2>Все отметки</h2></div><div class='table-wrap'><table><thead><tr><th>КП</th><th>Время</th><th>Тип</th><th>Статус</th></tr></thead><tbody>{mark_rows}</tbody></table></div></section></main><script>const pts={pts_json}; const map=L.map('map');L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',{{maxZoom:19,attribution:'© OpenStreetMap'}}).addTo(map); let marker=null; const slider=document.getElementById('trackSlider'); const pointLabel=document.getElementById('pointLabel'); if(pts.length){{const latlngs=pts.map(p=>[p.lat,p.lon]); L.polyline(latlngs,{{weight:4,color:'#1565c0'}}).addTo(map); L.marker(latlngs[0]).addTo(map).bindPopup('Старт трека'); L.marker(latlngs[latlngs.length-1]).addTo(map).bindPopup('Последняя точка'); marker=L.circleMarker(latlngs[0],{{radius:8,color:'#ef6c00',fillColor:'#ef6c00',fillOpacity:1}}).addTo(map); map.fitBounds(latlngs,{{padding:[30,30]}}); const renderPoint=(idx)=>{{const p=pts[idx]; if(!p) return; marker.setLatLng([p.lat,p.lon]); pointLabel.textContent=(idx+1)+' / '+pts.length+' • '+(p.timestamp_device||'');}}; renderPoint(0); slider.addEventListener('input',()=>renderPoint(Number(slider.value||0))); let playing=false; let timer=null; document.getElementById('playBtn').addEventListener('click',()=>{{playing=!playing; document.getElementById('playBtn').textContent=playing?'Пауза':'Старт replay'; if(playing){{timer=setInterval(()=>{{let v=Number(slider.value||0)+1; if(v>=pts.length){{playing=false; clearInterval(timer); document.getElementById('playBtn').textContent='Старт replay'; return;}} slider.value=String(v); renderPoint(v);}},250);}} else if(timer){{clearInterval(timer);}} }});}} else {{map.setView([56.01,92.85],12); pointLabel.textContent='Нет GPS-точек';}}</script></body></html>"""
        self.send_text(html, 200, "text/html; charset=utf-8")

    def public_report_page(self, db: sqlite3.Connection, event_id: str) -> None:
        payload = self.public_results_payload(db, event_id)
        event = payload["event"]
        participants = payload["participants"]
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for p in participants:
            grouped.setdefault(str(p.get("course_id") or "Без дистанции"), []).append(p)
        sections = []
        for course, rows in grouped.items():
            trs = []
            for i, p in enumerate(rows, start=1):
                name = esc((str(p.get("last_name") or "") + " " + str(p.get("first_name") or "") + " " + str(p.get("middle_name") or "")).strip())
                result = fmt_seconds(p.get("result_seconds")) if p.get("result_seconds") is not None else "—"
                trs.append(f"<tr><td>{i}</td><td>{p.get('bib_number') or ''}</td><td>{name}</td><td>{esc(p.get('organization') or '—')}</td><td>{result}</td><td>{p.get('marks_count') or 0}</td></tr>")
            sections.append(f"<h2>{esc(course)}</h2><table><thead><tr><th>Место</th><th>№</th><th>Участник</th><th>Коллектив</th><th>Результат</th><th>КП</th></tr></thead><tbody>{''.join(trs)}</tbody></table>")
        html = f"""<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{esc(event['event_name'])} — протокол</title>{self.public_css()}<style>@media print{{body{{background:#fff}}.no-print{{display:none!important}}.page{{padding:0;max-width:none}}.panel{{box-shadow:none;border:none}}table{{break-inside:auto}}tr{{break-inside:avoid}}}}</style></head><body>{self.global_nav(event, 'report')}<main class='page report'><section class='hero compact no-print'><div><p><a href='/event/{urllib.parse.quote(event_id)}'>← карточка события</a> · <a href='/public/{urllib.parse.quote(event_id)}'>live-результаты</a></p><h1>Печатный протокол</h1><p class='muted'>{esc(event['event_name'])}</p></div><div class='hero-actions'><button class='button primary' onclick='window.print()'>Печать / сохранить PDF</button></div></section><section class='panel'><h1>{esc(event['event_name'])}</h1><p class='muted'>Печатный протокол. Сформировано: {esc(utc_now())}</p>{''.join(sections)}</section></main></body></html>"""
        self.send_text(html, 200, "text/html; charset=utf-8")

    def public_css(self) -> str:
        return """<style>
:root{--bg:#f3f6fb;--panel:#fff;--line:#dde6f0;--text:#1b2a41;--muted:#64748b;--primary:#1565c0;--accent:#ef6c00;--ok:#2e7d32;--warn:#ef6c00;--shadow:0 10px 25px rgba(15,23,42,.08)}
*{box-sizing:border-box}body{font-family:Inter,system-ui,-apple-system,Segoe UI,Arial,sans-serif;background:linear-gradient(180deg,#eff4fb 0,#f8fafc 260px);color:var(--text);margin:0}a{color:var(--primary);text-decoration:none}a:hover{text-decoration:underline}.page{max-width:1320px;margin:auto;padding:24px}.hero{display:flex;justify-content:space-between;gap:24px;align-items:flex-start;background:linear-gradient(135deg,#17355f,#1565c0);color:#fff;padding:24px;border-radius:24px;box-shadow:var(--shadow);margin-bottom:20px}.hero.compact{padding:20px}.hero h1{margin:6px 0 8px;font-size:clamp(28px,4vw,42px)}.hero .muted{color:rgba(255,255,255,.82)}.eyebrow{text-transform:uppercase;font-size:12px;letter-spacing:.08em;opacity:.85}.hero-actions{display:flex;flex-direction:column;gap:10px;align-items:stretch;min-width:220px}.button,button{border:none;border-radius:14px;padding:12px 16px;background:#fff;color:var(--primary);font-weight:600;cursor:pointer;box-shadow:none}.button.primary{background:var(--accent);color:#fff}.refresh-box{background:rgba(255,255,255,.12);color:#fff;border:1px solid rgba(255,255,255,.18);border-radius:14px;padding:12px 14px}.stats-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;margin:18px 0}.stat-card,.panel{background:var(--panel);border:1px solid var(--line);border-radius:20px;box-shadow:var(--shadow)}.stat-card{padding:18px}.stat-label{font-size:14px;color:var(--muted);margin-bottom:8px}.stat-value{font-size:32px;font-weight:800;line-height:1.05}.panel{padding:18px;margin-bottom:18px}.panel-head{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:14px}.panel-head h2{margin:0;font-size:22px}.toolbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.toolbar input,.toolbar select,input[type='search']{border:1px solid var(--line);background:#fff;border-radius:12px;padding:11px 12px;font:inherit;min-width:180px}.toolbar.replay{min-width:420px}.toolbar.replay input[type='range']{min-width:240px}.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;background:#fff}th,td{padding:13px 12px;border-bottom:1px solid #e8edf5;text-align:left;vertical-align:middle}th{position:sticky;top:0;background:#f8fbff;font-size:13px;text-transform:uppercase;letter-spacing:.03em;color:#526277}.muted{color:var(--muted)}.small{font-size:12px}.pill{display:inline-flex;padding:6px 10px;border-radius:999px;background:color-mix(in srgb,var(--course) 15%,#fff);color:var(--course);border:1px solid color-mix(in srgb,var(--course) 40%,#fff);font-size:12px;font-weight:800}.status{display:inline-flex;padding:6px 10px;border-radius:999px;font-size:12px;font-weight:700}.status.ok{background:#e8f5e9;color:#1b5e20}.status.warn{background:#fff3e0;color:#e65100}.status.muted{background:#eef2f6;color:#475569}.person-link{font-weight:700}.map{background:#dbeafe;border-radius:18px;border:1px solid var(--line)}.map-medium{height:360px}.map-large{height:680px}.split{display:flex;gap:18px;align-items:stretch}.grow{flex:1 1 auto}.side{flex:0 0 360px}.track-list{display:flex;flex-direction:column;gap:10px;max-height:620px;overflow:auto}.track-item{display:grid;grid-template-columns:auto auto 1fr;gap:10px;align-items:center;padding:10px 12px;border:1px solid var(--line);border-radius:14px;background:#fff}.dot{width:12px;height:12px;border-radius:50%}.track-main{font-weight:700}.kv{display:grid;grid-template-columns:1fr auto;gap:10px 12px}.kv div{padding:8px 0;border-bottom:1px solid #edf2f7}.legend{display:flex;gap:10px;flex-wrap:wrap;margin-top:12px}.legend-item{display:inline-flex;align-items:center;gap:6px;background:#fff;border:1px solid var(--line);border-radius:999px;padding:6px 10px;font-size:13px}.legend-item i{width:10px;height:10px;border-radius:50%;display:inline-block}.leaflet-popup-content{font-size:14px}.report h1{margin-top:0}.report h2{margin-top:26px}.global-nav{position:sticky;top:0;z-index:1000;display:flex;justify-content:space-between;align-items:center;gap:16px;background:rgba(255,255,255,.92);backdrop-filter:blur(10px);border-bottom:1px solid var(--line);padding:12px 24px}.global-brand{font-weight:900;color:var(--text)}.global-nav nav{display:flex;gap:8px;flex-wrap:wrap}.nav-link{display:inline-flex;align-items:center;border:1px solid var(--line);background:#fff;border-radius:999px;padding:8px 12px;font-weight:700;color:var(--text)}.nav-link.active{background:var(--primary);border-color:var(--primary);color:#fff}.public-breadcrumbs{max-width:1320px;margin:14px auto 0;padding:0 24px;color:var(--muted)}.public-breadcrumbs span{margin:0 8px}.quick-nav{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0}@media (max-width: 980px){.stats-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.split{flex-direction:column}.side{flex:1 1 auto}.hero{flex-direction:column}.hero-actions{min-width:0;width:100%}.map-large{height:480px}.toolbar.replay{min-width:0;width:100%}}@media (max-width: 640px){.global-nav{align-items:stretch;flex-direction:column;padding:calc(10px + env(safe-area-inset-top)) 12px 10px}.global-nav nav{display:grid;grid-template-columns:1fr 1fr;width:100%}.nav-link{justify-content:center;text-align:center;padding:9px 8px}.page{padding:14px}.stats-grid{grid-template-columns:1fr}.panel,.stat-card{border-radius:16px}.hero{border-radius:18px;padding:18px}.toolbar{flex-direction:column;align-items:stretch}.toolbar input,.toolbar select,.toolbar.replay input[type='range']{width:100%;min-width:0}}</style>

@media(max-width:760px){
body{font-size:15px}
.site,.page{padding:10px!important}
.topbar,.hero,.panel-head{display:block!important}
.nav,.hero-actions,.toolbar{display:flex!important;gap:8px;overflow-x:auto;flex-wrap:nowrap!important;padding-bottom:4px}
.nav a,.button,button{white-space:nowrap}
.panel,.card,.hero{border-radius:14px!important;padding:14px!important}
.grid,.cards,.event-grid,.quick-grid,.split{display:block!important}
.side{width:auto!important;margin-top:12px!important}
.map-large,.map{height:65vh!important;min-height:360px!important}
.table-wrap{overflow-x:auto}
table{min-width:760px}
input,select,textarea{font-size:16px!important}
h1{font-size:26px!important}
h2{font-size:20px!important}
}

"""
    def save_app_events_bulk(self, db: sqlite3.Connection, event_id: str, app_events: Any) -> int:
        if not isinstance(app_events, list):
            return 0
        count = 0
        for e in app_events:
            if not isinstance(e, dict):
                continue
            app_event_id = str(e.get("app_event_id") or new_id("appevent"))
            db.execute(
                """
                INSERT OR IGNORE INTO app_events(app_event_id,event_id,participant_id,event_type,timestamp_device,received_at,raw_json)
                VALUES(?,?,?,?,?,?,?)
                """,
                (
                    app_event_id,
                    event_id,
                    str(e.get("participant_id") or ""),
                    str(e.get("event_type") or "UNKNOWN"),
                    str(e.get("timestamp_device") or utc_now()),
                    utc_now(),
                    json.dumps(e, ensure_ascii=False),
                ),
            )
            count += 1
        return count

    def event_qr_payload(self, event: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "type": "event_connect",
            "event_id": event["event_id"],
            "event_name": event["event_name"],
            "server_url": mobile_server_url(event.get("server_url")),
            "event_token": event["event_token"],
        }

    def pwa_connect_url(self, event: Dict[str, Any]) -> str:
        """Absolute URL for QR codes that opens /participant and connects the PWA."""
        base = mobile_server_url(event.get("server_url"))
        params = urllib.parse.urlencode({
            "server_url": base,
            "event_id": event["event_id"],
            "event_name": event["event_name"],
            "event_token": event["event_token"],
            "autoconnect": "1",
        })
        return f"{base}/participant?{params}"

    # ---------------- Web timing ----------------

    def upsert_event_stage(self, db: sqlite3.Connection, event_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        stage_id = str(data.get("stage_id") or new_id("stage"))
        stage_code = str(data.get("stage_code") or data.get("stage_name") or "stage").strip()
        if not stage_code:
            raise HttpError(400, "BAD_STAGE", "Укажите код этапа")
        stage_name = str(data.get("stage_name") or stage_code).strip()
        db.execute(
            """
            INSERT INTO event_stages(stage_id,event_id,stage_code,stage_name,stage_type,course_id,sequence,unit_label,judge_token,is_active,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(event_id, stage_code) DO UPDATE SET
              stage_name=excluded.stage_name,
              stage_type=excluded.stage_type,
              course_id=excluded.course_id,
              sequence=excluded.sequence,
              unit_label=excluded.unit_label,
              is_active=excluded.is_active
            """,
            (
                stage_id,
                event_id,
                stage_code,
                stage_name,
                str(data.get("stage_type") or "TOURISM"),
                str(data.get("course_id") or ""),
                to_int(data.get("sequence"), 0),
                str(data.get("unit_label") or ""),
                str(data.get("judge_token") or new_id("judge")),
                1 if str(data.get("is_active", "1")) not in ("0", "false", "False") else 0,
                utc_now(),
            ),
        )
        row = db.execute("SELECT * FROM event_stages WHERE event_id=? AND stage_code=?", (event_id, stage_code)).fetchone()
        return row_to_dict(row)

    def timing_bundle(self, db: sqlite3.Connection, event_id: str, allowed_stage_id: Optional[str] = None) -> Dict[str, Any]:
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Соревнование не найдено")
        if allowed_stage_id:
            stages = rows_to_dicts(db.execute("SELECT * FROM event_stages WHERE event_id=? AND stage_id=? AND is_active=1 ORDER BY sequence,stage_code", (event_id, allowed_stage_id)).fetchall())
        else:
            stages = rows_to_dicts(db.execute("SELECT * FROM event_stages WHERE event_id=? AND is_active=1 ORDER BY sequence,stage_code", (event_id,)).fetchall())
        participants = rows_to_dicts(db.execute("SELECT participant_id,bib_number,last_name,first_name,middle_name,group_name,organization,course_id,planned_start_time,actual_start_time,status FROM participants WHERE event_id=? ORDER BY bib_number", (event_id,)).fetchall())
        return {"event": event, "stages": stages, "participants": participants, "server_time_utc": utc_now(), "server_time_epoch_ms": utc_epoch_ms()}

    def apply_participant_start_from_timing(self, db: sqlite3.Connection, event_id: str, item: Dict[str, Any]) -> Dict[str, Any]:
        bib = to_int(item.get("bib_number"), 0)
        participant_id = str(item.get("participant_id") or "")
        if not participant_id and bib:
            row = db.execute("SELECT participant_id FROM participants WHERE event_id=? AND bib_number=?", (event_id, bib)).fetchone()
            participant_id = row["participant_id"] if row else ""
        if not participant_id:
            raise HttpError(400, "PARTICIPANT_NOT_FOUND", "Участник для старта не найден")
        start_time = str(item.get("start_time") or item.get("timestamp_device") or utc_now())
        db.execute(
            """
            UPDATE participants
            SET actual_start_time=?, status=CASE WHEN COALESCE(status,'') IN ('REGISTERED','PRE_REGISTERED','') THEN 'STARTED' ELSE status END
            WHERE event_id=? AND participant_id=?
            """,
            (start_time, event_id, participant_id),
        )
        return {"participant_id": participant_id, "bib_number": bib, "actual_start_time": start_time}


    def save_stage_results_bulk(self, db: sqlite3.Connection, event: Dict[str, Any], results: Any, allowed_stage_id: Optional[str] = None) -> List[Dict[str, Any]]:
        if not isinstance(results, list):
            raise HttpError(400, "STAGE_RESULTS_MUST_BE_LIST", "results должен быть списком")
        accepted: List[Dict[str, Any]] = []
        for item in results:
            if not isinstance(item, dict):
                continue
            stage_id = str(item.get("stage_id") or "")
            if not stage_id and item.get("stage_code"):
                row = db.execute("SELECT stage_id FROM event_stages WHERE event_id=? AND stage_code=?", (event["event_id"], str(item.get("stage_code")))).fetchone()
                stage_id = row["stage_id"] if row else ""
            if not stage_id:
                continue
            if allowed_stage_id and stage_id != allowed_stage_id:
                continue
            bib = to_int(item.get("bib_number"), 0)
            participant_id = str(item.get("participant_id") or "")
            if not participant_id and bib:
                p = db.execute("SELECT participant_id FROM participants WHERE event_id=? AND bib_number=?", (event["event_id"], bib)).fetchone()
                participant_id = p["participant_id"] if p else ""
            result_id = str(item.get("result_id") or item.get("id") or new_id("stageres"))
            timestamp_device = str(item.get("timestamp_device") or item.get("finish_time") or utc_now())
            source_value = str(item.get("source") or "WEB_TIMING")
            is_participant_start = source_value == "WEB_PARTICIPANT_START" or str(item.get("kind") or "") == "participant_start"
            if is_participant_start:
                start_info = self.apply_participant_start_from_timing(db, event["event_id"], {**item, "participant_id": participant_id, "bib_number": bib, "timestamp_device": timestamp_device})
                participant_id = start_info["participant_id"]
            elapsed_ms = item.get("elapsed_ms")
            if elapsed_ms in (None, ""):
                start = str(item.get("start_time") or "")
                finish = str(item.get("finish_time") or timestamp_device)
                sec = seconds_between(start, finish) if start and finish else None
                elapsed_ms = int(sec * 1000) if sec is not None else None
            db.execute(
                """
                INSERT INTO stage_results(result_id,event_id,stage_id,participant_id,bib_number,timestamp_device,received_at,start_time,finish_time,elapsed_ms,penalty_sec,score,status,judge_name,source,raw_json)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(result_id) DO UPDATE SET received_at=excluded.received_at
                """,
                (
                    result_id,
                    event["event_id"],
                    stage_id,
                    participant_id,
                    bib,
                    timestamp_device,
                    utc_now(),
                    str(item.get("start_time") or ""),
                    str(item.get("finish_time") or timestamp_device),
                    elapsed_ms,
                    to_int(item.get("penalty_sec"), 0),
                    to_float(item.get("score")),
                    str(item.get("status") or "OK"),
                    str(item.get("judge_name") or ""),
                    source_value,
                    json.dumps(item, ensure_ascii=False),
                ),
            )
            accepted.append({"result_id": result_id, "stage_id": stage_id, "participant_id": participant_id, "bib_number": bib, "source": source_value, "actual_start_time": timestamp_device if is_participant_start else ""})
        return accepted

    def stage_results_payload(self, db: sqlite3.Connection, event_id: str) -> Dict[str, Any]:
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Соревнование не найдено")
        rows = db.execute(
            """
            SELECT sr.*, es.stage_code, es.stage_name, es.stage_type, p.last_name, p.first_name, p.middle_name, p.course_id, p.group_name, p.organization
            FROM stage_results sr
            LEFT JOIN event_stages es ON es.stage_id=sr.stage_id
            LEFT JOIN participants p ON p.event_id=sr.event_id AND p.participant_id=sr.participant_id
            WHERE sr.event_id=?
            ORDER BY es.sequence, es.stage_code, sr.timestamp_device
            """,
            (event_id,),
        ).fetchall()
        stages = rows_to_dicts(db.execute("SELECT * FROM event_stages WHERE event_id=? ORDER BY sequence,stage_code", (event_id,)).fetchall())
        return {"event": event, "stages": stages, "stage_results": rows_to_dicts(rows)}

    def require_timing_access(self, db: sqlite3.Connection, event_id: str, token: str) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Соревнование не найдено")
        if token and token == event.get("event_token"):
            return event, None
        row = db.execute("SELECT * FROM event_stages WHERE event_id=? AND judge_token=? AND is_active=1", (event_id, token)).fetchone()
        if row:
            return event, row_to_dict(row)
        raise HttpError(403, "BAD_TIMING_TOKEN", "Неверная секретная ссылка судьи")

    def web_timing_page(self, db: sqlite3.Connection, event_id: str, query: Dict[str, List[str]]) -> None:
        token = query.get("token", [""])[0]
        event, allowed_stage = self.require_timing_access(db, event_id, token)
        bundle = self.timing_bundle(db, event_id, allowed_stage.get("stage_id") if allowed_stage else None)
        data_json = json_for_script(bundle)
        token_q = urllib.parse.quote(token)
        html_doc = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><meta http-equiv='Cache-Control' content='no-store'><meta http-equiv='Pragma' content='no-cache'>
<title>Тайминг — {esc(event['event_name'])}</title>

<style>
*{{box-sizing:border-box}}html,body{{margin:0;padding:0;width:100%;min-height:100%;overflow-x:hidden}}body{{background:#f6f8fb;font-family:Arial,Helvetica,sans-serif;color:#111827}}a{{display:none!important}}header,.global-nav,.public-breadcrumbs,.nav,.hero,.hero-actions{{display:none!important}}
.timing-app{{max-width:760px;margin:0 auto;padding:14px 12px 96px}}
.timing-head{{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;margin:4px 0 12px}}
.timing-head h1{{font-size:22px;line-height:1.15;margin:0;color:#111827}}
.timing-head .clock{{font-size:22px;font-weight:900;color:#1d4ed8;font-variant-numeric:tabular-nums;white-space:nowrap}}
.stage-line{{color:#64748b;font-size:14px;margin-top:4px}}
.timing-card{{background:#fff;border:1px solid #dbe4ee;border-radius:18px;padding:16px;box-shadow:0 10px 28px rgba(15,23,42,.08);margin:10px 0}}
.bib-input{{font-size:38px;font-weight:900;text-align:center;width:100%;box-sizing:border-box;border:2px solid #bfdbfe;border-radius:16px;padding:14px;background:#f8fbff;color:#111827}}
.big-fix{{width:100%;border:0;border-radius:18px;background:#2563eb;color:#fff;font-size:24px;font-weight:900;padding:18px;margin-top:12px;box-shadow:0 12px 24px rgba(37,99,235,.28)}}
.secondary-row{{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:10px}}
.secondary-row button,.sync-btn{{border:1px solid #cbd5e1;background:#fff;color:#1d4ed8;border-radius:14px;padding:12px;font-weight:900}}
.participant-info{{min-height:42px;color:#475569;font-weight:700;margin-top:10px}}
.stage-select{{width:100%;border:1px solid #cbd5e1;border-radius:14px;padding:12px;background:#fff;font-size:16px;font-weight:800}}
.keypad{{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:12px}}
.keypad button{{font-size:22px;font-weight:900;padding:14px;border:1px solid #dbe4ee;border-radius:14px;background:#fff;color:#111827}}
.recent-drawer{{position:fixed;left:0;right:0;bottom:0;background:#fff;border-top:1px solid #cbd5e1;box-shadow:0 -8px 28px rgba(15,23,42,.13);border-radius:20px 20px 0 0;max-height:48vh;overflow:auto;z-index:50}}
.recent-head{{position:sticky;top:0;background:#fff;display:flex;justify-content:space-between;align-items:center;padding:12px 14px;border-bottom:1px solid #e5e7eb}}
.recent-head b{{font-size:17px}}
.badge{{background:#e0ecff;color:#1d4ed8;border-radius:999px;padding:5px 9px;font-weight:900}}
.recent-list{{padding:8px 12px 14px;display:grid;gap:8px}}
.recent-item{{display:grid;grid-template-columns:54px 1fr auto;gap:8px;align-items:center;border:1px solid #e5e7eb;background:#f8fafc;border-radius:14px;padding:10px}}
.recent-item .bib{{font-size:20px;font-weight:900;color:#1d4ed8;text-align:center}}
.recent-item b{{display:block;color:#111827}}
.recent-item span{{display:block;color:#64748b;font-size:13px}}
.status{{font-weight:900;color:#15803d}}
.muted-small{{font-size:13px;color:#64748b}}
@media(max-width:560px){{.timing-app{{padding-left:10px;padding-right:10px}}.timing-head h1{{font-size:19px}}.timing-head .clock{{font-size:19px}}.bib-input{{font-size:34px}}}}
</style></head><body>
<main class='timing-app'>
  <section class='timing-head'>
    <div><h1>{esc(event['event_name'])}</h1><div class='stage-line' id='stageTitle'>Тайминг этапа</div></div>
    <div class='clock' id='clock'>--:--:--</div>
  </section>

  <section class='timing-card'>
    <select id='stageSelect' class='stage-select'></select>
    <input id='bibInput' class='bib-input' type='number' inputmode='numeric' placeholder='№ участника' autofocus>
    <div class='participant-info' id='participantInfo'>Введите номер участника</div>
    <button id='fixBtn' class='big-fix'>Зафиксировать прохождение</button>
    <div class='secondary-row'>
      <button id='syncBtn'>Выгрузить</button>
      <button id='clearBtn'>Очистить</button>
    </div>
    <div class='muted-small'>Очередь хранится локально на телефоне до успешной выгрузки на сервер.</div>
    <div class='keypad'>
      <button data-k='1'>1</button><button data-k='2'>2</button><button data-k='3'>3</button>
      <button data-k='4'>4</button><button data-k='5'>5</button><button data-k='6'>6</button>
      <button data-k='7'>7</button><button data-k='8'>8</button><button data-k='9'>9</button>
      <button data-k='clear'>C</button><button data-k='0'>0</button><button data-k='back'>⌫</button>
    </div>
  </section>
</main>

<section class='recent-drawer'>
  <div class='recent-head'><b>Последние записи</b><span class='badge'>Очередь: <span id='queueCount'>0</span></span></div>
  <div id='recentList' class='recent-list'></div>
</section>

<script>
const DATA={data_json};
const TOKEN='{token_q}';
const queueKey='mobilemarking_stage_queue_'+DATA.event.event_id;
let queue=JSON.parse(localStorage.getItem(queueKey)||'[]');
let offset=0;

function h(v){{return String(v??"").replace(/[&<>"']/g,ch=>({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[ch]));}}
function iso(d){{return new Date(d).toISOString();}}
async function syncTime(){{try{{const r=await fetch('/api/time',{{cache:'no-store'}});const j=await r.json();offset=j.server_time_epoch_ms-Date.now();}}catch(e){{offset=0;}}}}
function trustedNow(){{return new Date(Date.now()+offset);}}
function selectedStage(){{return DATA.stages.find(s=>s.stage_id===document.getElementById('stageSelect').value)||DATA.stages[0];}}
function participantByBib(){{const bib=Number(document.getElementById('bibInput').value||0);return DATA.participants.find(p=>Number(p.bib_number)===bib);}}
function participantName(p){{return [p.last_name||'',p.first_name||'',p.middle_name||''].join(' ').trim();}}
function saveQueue(){{localStorage.setItem(queueKey,JSON.stringify(queue));renderRecent();}}
function renderStages(){{
  const sel=document.getElementById('stageSelect');
  sel.innerHTML='';
  DATA.stages.forEach(s=>{{const o=document.createElement('option');o.value=s.stage_id;o.textContent=((s.stage_code||'')+' — '+(s.stage_name||'')).replace(/^ — /,'');sel.appendChild(o);}});
  if(DATA.stages.length===1) sel.style.display='none';
  updateStageTitle();
}}
function updateStageTitle(){{
  const st=selectedStage();
  document.getElementById('stageTitle').textContent=st?((st.stage_code||'')+' — '+(st.stage_name||'')).replace(/^ — /,''):'Этап не выбран';
}}
function updateParticipantInfo(){{
  const p=participantByBib();
  document.getElementById('participantInfo').textContent=p?('№ '+p.bib_number+' · '+participantName(p)+' · '+(p.group_name||'')+' · '+(p.organization||'')):'Участник не найден / будет записан по номеру';
}}
function addPass(){{
  const bib=Number(document.getElementById('bibInput').value||0);
  if(!bib){{alert('Введите номер участника');return;}}
  const st=selectedStage();
  if(!st){{alert('Нет доступного этапа. Создайте этап в панели организатора.');return;}}
  const p=participantByBib()||{{}};
  const nowIso=iso(trustedNow());
  queue.push({{
    result_id:'local_'+crypto.randomUUID(),
    event_id:DATA.event.event_id,
    stage_id:st.stage_id,
    stage_code:st.stage_code,
    participant_id:p.participant_id||'',
    bib_number:bib,
    timestamp_device:nowIso,
    start_time:'',
    finish_time:nowIso,
    elapsed_ms:null,
    penalty_sec:0,
    status:'OK',
    judge_name:'',
    source:'WEB_TIMING_PASS'
  }});
  document.getElementById('bibInput').value='';
  updateParticipantInfo();
  saveQueue();
  syncQueue(false);
}}
function renderRecent(){{
  document.getElementById('queueCount').textContent=queue.length;
  const rows=queue.slice(-30).reverse().map(r=>{{
    const p=DATA.participants.find(x=>Number(x.bib_number)===Number(r.bib_number))||{{}};
    const name=participantName(p)||'Участник';
    const st=DATA.stages.find(x=>x.stage_id===r.stage_id)||{{}};
    const time=(r.finish_time||r.timestamp_device||'').replace('T',' ').replace('Z','');
    return `<div class='recent-item'><div class='bib'>${{h(r.bib_number)}}</div><div><b>${{h(name)}}</b><span>${{h((st.stage_code||'')+' '+(st.stage_name||''))}} · ${{h(time)}}</span></div><div class='status'>${{h(r.status||'OK')}}</div></div>`;
  }}).join('');
  document.getElementById('recentList').innerHTML=rows||"<div class='muted-small'>Записей пока нет</div>";
}}
async function syncQueue(showMsg=true){{
  if(!queue.length){{if(showMsg) alert('Очередь пуста');return;}}
  try{{
    const r=await fetch(`/api/events/${{DATA.event.event_id}}/stage-results/bulk?token=${{encodeURIComponent(TOKEN)}}`,{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{event_token:TOKEN,results:queue}})}});
    const j=await r.json();
    if(j.ok){{queue=[];saveQueue();if(showMsg) alert('Выгружено');}}
    else throw new Error(j.message||'Ошибка');
  }}catch(e){{if(showMsg) alert('Нет связи. Записи сохранены локально. '+e.message);}}
}}
renderStages();
renderRecent();
syncTime();
setInterval(()=>document.getElementById('clock').textContent=trustedNow().toLocaleTimeString('ru-RU'),500);
document.getElementById('stageSelect').addEventListener('change',updateStageTitle);
document.getElementById('bibInput').addEventListener('input',updateParticipantInfo);
document.getElementById('fixBtn').onclick=addPass;
document.getElementById('syncBtn').onclick=()=>syncQueue(true);
document.getElementById('clearBtn').onclick=()=>{{if(confirm('Очистить локальные записи?')){{queue=[];saveQueue();}}}};
document.querySelectorAll('.keypad button').forEach(b=>b.addEventListener('click',()=>{{const inp=document.getElementById('bibInput');const k=b.dataset.k;if(k==='clear')inp.value='';else if(k==='back')inp.value=inp.value.slice(0,-1);else inp.value+=k;updateParticipantInfo();}}));
window.addEventListener('online',()=>syncQueue(false));
</script></body></html>"""
        self.send_text(html_doc, 200, "text/html; charset=utf-8")

    def public_stage_results_page(self, db: sqlite3.Connection, event_id: str) -> None:
        payload = self.stage_results_payload(db, event_id)
        event = payload["event"]
        rows = []
        for r in payload["stage_results"]:
            name = esc((str(r.get('last_name') or '') + ' ' + str(r.get('first_name') or '') + ' ' + str(r.get('middle_name') or '')).strip())
            elapsed = fmt_seconds(int(r['elapsed_ms'])//1000 if r.get('elapsed_ms') is not None else None)
            rows.append(f"<tr><td>{esc(r.get('stage_code') or '')}</td><td>{esc(r.get('stage_name') or '')}</td><td>{esc(r.get('bib_number') or '')}</td><td>{name}</td><td>{esc(r.get('course_id') or '')}</td><td>{esc(r.get('finish_time') or r.get('timestamp_device') or '')}</td><td>{elapsed}</td><td>{esc(r.get('penalty_sec') or 0)}</td><td>{esc(r.get('status') or '')}</td><td>{esc(r.get('judge_name') or '')}</td></tr>")
        event_id_q = urllib.parse.quote(event_id)
        html_doc = f"""<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Этапы — {esc(event['event_name'])}</title>{self.public_css()}</head><body>{self.global_nav(event, 'stages')}<main class='page'><section class='hero compact'><div><p><a href='/event/{event_id_q}'>← карточка события</a> · <a href='/public/{event_id_q}'>live-результаты</a></p><div class='eyebrow'>Веб-тайминг</div><h1>Результаты этапов</h1><p class='muted'>{esc(event['event_name'])}</p></div><div class='hero-actions'><button class='button' onclick='location.reload()'>Обновить</button></div></section><section class='panel'><div class='table-wrap'><table><thead><tr><th>Код</th><th>Этап</th><th>№</th><th>Участник</th><th>Дистанция</th><th>Время</th><th>Этап</th><th>Штраф</th><th>Статус</th><th>Судья</th></tr></thead><tbody>{''.join(rows) or '<tr><td colspan=10>Результатов этапов пока нет</td></tr>'}</tbody></table></div></section></main></body></html>"""
        self.send_text(html_doc, 200, "text/html; charset=utf-8")

    def stage_admin_section(self, event: Dict[str, Any], stages: Iterable[sqlite3.Row]) -> str:
        event_id = event["event_id"]
        rows = []
        for s in stages:
            stage_token = s['judge_token'] or ''
            timing_url = f"/timing-lite/{urllib.parse.quote(event_id)}?token={urllib.parse.quote(stage_token)}"
            rows.append(f"<tr><td>{esc(s['sequence'])}</td><td><b>{esc(s['stage_code'])}</b></td><td>{esc(s['stage_name'])}</td><td>{esc(s['stage_type'])}</td><td>{esc(s['course_id'] or '')}</td><td>{esc(s['unit_label'] or '')}</td><td><a class='button primary' target='_blank' href='{timing_url}'>Секретная ссылка судьи</a><div class='muted small'><code>{esc(timing_url)}</code></div></td><td><form method='post' action='/admin/action' onsubmit=\"return confirm('Удалить этап?')\"><input type='hidden' name='action' value='delete_stage'><input type='hidden' name='tab' value='timing-module'><input type='hidden' name='event_id' value='{esc(event_id)}'><input type='hidden' name='stage_id' value='{esc(s['stage_id'])}'><button class='danger' type='submit'>Удалить</button></form></td></tr>")
        return f"""
        <p class='muted'>Этапы используются для веб-тайминга судей. В туризме это этапы с редактируемыми названиями; в беге можно создавать отсечки по километражу: 1 км, 2 км, 5 км, финиш.</p>
        <form method='post' action='/admin/action' class='grid-form'>
          <input type='hidden' name='action' value='add_stage'><input type='hidden' name='tab' value='timing-module'>
          <input type='hidden' name='event_id' value='{esc(event_id)}'>
          <label>Код этапа<input name='stage_code' required placeholder='E1 / KM1 / FINISH'></label>
          <label>Название<input name='stage_name' required placeholder='Подъём по склону / 1 км'></label>
          <label>Тип<select name='stage_type'><option value='START'>Старт участников</option><option value='TOURISM'>Туризм</option><option value='RUNNING_SPLIT'>Бег / отсечка</option><option value='CONTROL_TIME'>Контрольное время</option></select></label>
          <label>Дистанция, если этап только для неё<input name='course_id' placeholder='course_m14'></label>
          <label>Порядок<input name='sequence' type='number' value='0'></label>
          <label>Единица / подпись<input name='unit_label' placeholder='км / этап'></label>
          <div class='form-actions'><button class='primary' type='submit'>Добавить этап</button></div>
        </form>
        <div class='toolbar'><a class='button' target='_blank' href='/timing-lite/{urllib.parse.quote(event_id)}?token={urllib.parse.quote(event['event_token'])}'>Общий тайминг организатора</a><a class='button' target='_blank' href='/public/{urllib.parse.quote(event_id)}/stages'>Результаты этапов</a><form method='post' action='/admin/action' class='inline-form' onsubmit=\"return confirm('Очистить все результаты этапов?')\"><input type='hidden' name='action' value='clear_stage_results'><input type='hidden' name='tab' value='timing-module'><input type='hidden' name='event_id' value='{esc(event_id)}'><button class='danger' type='submit'>Очистить результаты этапов</button></form></div>
        <div class='table-wrap'><table><tr><th>№</th><th>Код</th><th>Название</th><th>Тип</th><th>Дистанция</th><th>Ед.</th><th>Ссылка</th><th></th></tr>{''.join(rows) or '<tr><td colspan=8>Этапов пока нет</td></tr>'}</table></div>
        """

    # ---------------- Event backup / readiness ----------------

    def event_backup_tables(self) -> List[str]:
        return [
            "events",
            "participants",
            "control_points",
            "courses",
            "course_controls",
            "group_course_settings",
            "marks",
            "track_points",
            "app_events",
            "team_entries",
            "event_stages",
            "stage_results",
        ]

    def export_event_backup(self, db: sqlite3.Connection, event_id: str) -> Dict[str, Any]:
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Событие не найдено")
        data: Dict[str, Any] = {
            "format": "mobile_marking_event_backup",
            "version": 1,
            "created_at": utc_now(),
            "event_id": event_id,
            "event_name": event.get("event_name") or event_id,
            "tables": {},
        }
        for table in self.event_backup_tables():
            try:
                rows = db.execute(f"SELECT * FROM {table} WHERE event_id=?", (event_id,)).fetchall()
            except sqlite3.OperationalError:
                continue
            data["tables"][table] = rows_to_dicts(rows)
        return data

    def send_event_backup_json(self, db: sqlite3.Connection, event_id: str) -> None:
        backup = self.export_event_backup(db, event_id)
        body = json_dumps(backup)
        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(backup.get("event_name") or event_id)).strip("_") or event_id
        filename = f"event-backup-{safe_name}-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.write_body(body)

    def import_event_backup(self, db: sqlite3.Connection, event_id: str, backup_text: str, mode: str = "replace") -> Dict[str, Any]:
        raw = str(backup_text or "").strip()
        if not raw:
            raise HttpError(400, "BACKUP_EMPTY", "Файл резервной копии пустой")
        try:
            backup = json.loads(raw)
        except Exception as exc:
            raise HttpError(400, "BACKUP_PARSE_ERROR", "Не удалось прочитать JSON резервной копии: " + str(exc))
        if backup.get("format") != "mobile_marking_event_backup":
            raise HttpError(400, "BACKUP_BAD_FORMAT", "Это не резервная копия события Мобильной отметки")
        tables = backup.get("tables") or {}
        if not isinstance(tables, dict):
            raise HttpError(400, "BACKUP_BAD_TABLES", "В резервной копии нет таблиц")

        old_event_id = str(backup.get("event_id") or "")
        target_event_id = event_id or old_event_id
        if not target_event_id:
            raise HttpError(400, "EVENT_ID_REQUIRED", "Не выбран event_id для восстановления")

        allowed = self.event_backup_tables()
        if mode == "replace":
            for table in reversed(allowed):
                try:
                    db.execute(f"DELETE FROM {table} WHERE event_id=?", (target_event_id,))
                except sqlite3.OperationalError:
                    pass

        imported: Dict[str, int] = {}
        for table in allowed:
            rows = tables.get(table) or []
            if not isinstance(rows, list) or not rows:
                continue
            count = 0
            for row in rows:
                if not isinstance(row, dict):
                    continue
                row = dict(row)
                if "event_id" in row:
                    row["event_id"] = target_event_id
                if table == "events":
                    row["event_id"] = target_event_id
                    if not row.get("event_token"):
                        row["event_token"] = secrets.token_urlsafe(16)
                cols = list(row.keys())
                if not cols:
                    continue
                placeholders = ",".join(["?"] * len(cols))
                col_sql = ",".join(cols)
                db.execute(
                    f"INSERT OR REPLACE INTO {table}({col_sql}) VALUES({placeholders})",
                    [row[c] for c in cols],
                )
                count += 1
            imported[table] = count
        return {"event_id": target_event_id, "imported": imported, "source_event_id": old_event_id}

    def event_readiness_checks(self, db: sqlite3.Connection, event_id: str) -> List[Dict[str, Any]]:
        checks: List[Dict[str, Any]] = []
        def add(ok: bool, title: str, detail: str, tab: str = "") -> None:
            checks.append({"ok": bool(ok), "title": title, "detail": detail, "tab": tab})

        event = get_event(db, event_id)
        participants_count = db.execute("SELECT COUNT(*) AS c FROM participants WHERE event_id=?", (event_id,)).fetchone()["c"]
        groups_count = db.execute("SELECT COUNT(DISTINCT group_name) AS c FROM participants WHERE event_id=? AND COALESCE(group_name,'')<>''", (event_id,)).fetchone()["c"]
        courses_count = db.execute("SELECT COUNT(*) AS c FROM courses WHERE event_id=?", (event_id,)).fetchone()["c"]
        cps_count = db.execute("SELECT COUNT(*) AS c FROM control_points WHERE event_id=?", (event_id,)).fetchone()["c"]
        stages_count = db.execute("SELECT COUNT(*) AS c FROM event_stages WHERE event_id=?", (event_id,)).fetchone()["c"]
        participants_without_course = db.execute("SELECT COUNT(*) AS c FROM participants WHERE event_id=? AND COALESCE(course_id,'')=''", (event_id,)).fetchone()["c"]
        courses_without_controls = db.execute("""
            SELECT COUNT(*) AS c FROM courses c
            WHERE c.event_id=? AND NOT EXISTS (
                SELECT 1 FROM course_controls cc WHERE cc.event_id=c.event_id AND cc.course_id=c.course_id
            )
        """, (event_id,)).fetchone()["c"]
        cps_without_coords = db.execute("SELECT COUNT(*) AS c FROM control_points WHERE event_id=? AND (lat IS NULL OR lon IS NULL)", (event_id,)).fetchone()["c"]
        gps_points = db.execute("SELECT COUNT(*) AS c FROM track_points WHERE event_id=?", (event_id,)).fetchone()["c"]

        add(bool(event and event.get("event_name")), "Событие создано", event.get("event_name") if event else "Нет события", "event-settings")
        add(participants_count > 0, "Участники импортированы", f"Участников: {participants_count}", "participants-module")
        add(groups_count > 0, "Группы есть", f"Групп: {groups_count}", "participants-module")
        add(courses_count > 0, "Дистанции созданы", f"Дистанций: {courses_count}", "courses-module")
        add(cps_count > 0, "КП созданы", f"КП: {cps_count}", "cp-module")
        add(courses_without_controls == 0 and courses_count > 0, "У дистанций есть порядок КП", f"Дистанций без КП: {courses_without_controls}", "courses-module")
        add(cps_without_coords == 0 and cps_count > 0, "Координаты КП назначены", f"КП без координат: {cps_without_coords}", "cp-module")
        add(participants_without_course == 0 and participants_count > 0, "Участникам назначены дистанции", f"Без дистанции: {participants_without_course}", "participants-module")
        add(stages_count > 0, "Этапы/отсечки настроены", f"Этапов: {stages_count}. Для ориентирования может быть не обязательно.", "timing-module")
        add(gps_points > 0, "GPS уже поступает", f"Точек GPS: {gps_points}. До старта может быть 0.", "results-module")
        return checks

    def readiness_html(self, db: sqlite3.Connection, event_id: str) -> str:
        checks = self.event_readiness_checks(db, event_id)
        ok_count = len([c for c in checks if c["ok"]])
        out = [f"<details open><summary>Чек-лист готовности события: {ok_count}/{len(checks)}</summary>"]
        out.append("<div class='readiness-list'>")
        for c in checks:
            cls = "ok" if c["ok"] else "warn"
            icon = "✓" if c["ok"] else "⚠"
            link = f" <button type='button' class='mini tab-btn' data-tab='{esc(c['tab'])}'>Открыть раздел</button>" if c.get("tab") else ""
            out.append(f"<div class='ready-line {cls}'><b>{icon} {esc(c['title'])}</b><span>{esc(c['detail'])}</span>{link}</div>")
        out.append("</div></details>")
        return "".join(out)

    # ---------------- Admin actions ----------------

    def handle_admin_action(self, db: sqlite3.Connection, form: Dict[str, str], org: Dict[str, Any]) -> str:
        action = form.get("action", "")
        event_id = form.get("event_id", "")
        if action == "confirm_organizer":
            if not org.get("is_admin"):
                raise HttpError(403, "ADMIN_ONLY", "Подтверждать организаторов может только администратор")
            self.confirm_organizer(db, form.get("organizer_id") or "")
            return event_id or self.first_event_id(db)
        if action == "create_event":
            data = {
                "event_name": form.get("event_name") or "Новое соревнование",
                "event_id": form.get("new_event_id") or new_id("event"),
                "server_url": form.get("server_url") or public_base_url(),
                "start_mode": form.get("start_mode") or "SELF_START",
                "finish_cp_id": form.get("finish_cp_id") or "FINISH",
                "max_course_time_sec": to_int(form.get("max_course_time_sec"), 7200),
                "after_timeout_behavior": form.get("after_timeout_behavior") or "ACCEPT_WITH_LATE_FLAG",
                "min_mark_interval_sec": to_int(form.get("min_mark_interval_sec"), 10),
                "max_gps_accuracy_m": to_float(form.get("max_gps_accuracy_m")) or 100,
                "organizer_id": org["organizer_id"],
                "visibility": form.get("visibility") or "PUBLIC",
                "event_type": normalize_event_type(form.get("event_type")),
                "location": form.get("location") or "",
                "start_date": form.get("start_date") or "",
                "description": form.get("description") or "",
            }
            event = self.create_or_update_event(db, data)
            return event["event_id"]

        if not event_id:
            raise HttpError(400, "EVENT_REQUIRED", "Сначала выберите соревнование")
        event = get_event(db, event_id)
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Соревнование не найдено")
        if not self.event_belongs_to_organizer(event, org):
            raise HttpError(403, "EVENT_FORBIDDEN", "Это мероприятие принадлежит другому организатору")

        if action == "update_event":
            data = dict(event)
            data.update({
                "event_name": form.get("event_name") or event["event_name"],
                "event_id": event_id,
                "event_token": event["event_token"],
                "server_url": mobile_server_url(form.get("server_url") or event.get("server_url") or ""),
                "start_mode": form.get("start_mode") or event["start_mode"],
                "finish_cp_id": form.get("finish_cp_id") or event["finish_cp_id"],
                "max_course_time_sec": to_int(form.get("max_course_time_sec"), int(event["max_course_time_sec"])),
                "after_timeout_behavior": form.get("after_timeout_behavior") or event["after_timeout_behavior"],
                "min_mark_interval_sec": to_int(form.get("min_mark_interval_sec"), int(event["min_mark_interval_sec"])),
                "max_gps_accuracy_m": to_float(form.get("max_gps_accuracy_m")) or event["max_gps_accuracy_m"],
                "organizer_id": event.get("organizer_id") or org["organizer_id"],
                "visibility": form.get("visibility") or event.get("visibility") or "PUBLIC",
                "event_type": normalize_event_type(form.get("event_type") or event.get("event_type")),
                "location": form.get("location") or event.get("location") or "",
                "start_date": form.get("start_date") or event.get("start_date") or "",
                "description": form.get("description") or event.get("description") or "",
            })
            self.create_or_update_event(db, data)
            return event_id

        if action == "add_course":
            self.upsert_course(db, event, {
                "course_id": form.get("course_id"),
                "course_name": form.get("course_name"),
                "session_id": form.get("session_id"),
                "session_name": form.get("session_name"),
                "session_date": form.get("session_date"),
                "session_time": form.get("session_time"),
                "session_order": form.get("session_order"),
                "finish_cp_id": form.get("finish_cp_id"),
                "max_course_time_sec": form.get("max_course_time_sec"),
                "course_type": form.get("course_type"),
                "choice_mode": form.get("choice_mode"),
                "target_control_count": form.get("target_control_count"),
                "default_control_score": form.get("default_control_score"),
                "late_penalty_per_started_minute": form.get("late_penalty_per_started_minute"),
            })
            return event_id

        if action == "add_course_control":
            self.add_course_control(db, event, {
                "course_id": form.get("course_id"),
                "sequence": form.get("sequence"),
                "cp_id": form.get("cp_id"),
                "min_time_from_previous_sec": form.get("min_time_from_previous_sec"),
                "is_finish": form.get("is_finish"),
                "score_points": form.get("score_points"),
            })
            return event_id

        if action == "add_course_controls_bulk":
            self.add_course_controls_bulk(
                db,
                event,
                form.get("course_id") or "",
                form.get("controls_list") or "",
                mode=form.get("bulk_mode") or "append",
                last_is_finish=form.get("last_is_finish") == "1",
            )
            return event_id

        if action == "delete_course_control":
            course_id = form.get("course_id") or ""
            db.execute("DELETE FROM course_controls WHERE event_id=? AND course_id=? AND id=?", (event_id, course_id, to_int(form.get("control_id"), 0)))
            self.normalize_course_sequences(db, event_id, course_id)
            return event_id

        if action == "delete_course":
            db.execute("DELETE FROM courses WHERE event_id=? AND course_id=?", (event_id, form.get("course_id") or ""))
            db.execute("UPDATE participants SET course_id='' WHERE event_id=? AND course_id=?", (event_id, form.get("course_id") or ""))
            return event_id

        if action == "add_stage":
            self.upsert_event_stage(db, event_id, {
                "stage_code": form.get("stage_code"),
                "stage_name": form.get("stage_name"),
                "stage_type": form.get("stage_type") or "TOURISM",
                "course_id": form.get("course_id") or "",
                "sequence": form.get("sequence") or 0,
                "unit_label": form.get("unit_label") or "",
                "is_active": "1",
            })
            return event_id

        if action == "delete_stage":
            db.execute("DELETE FROM event_stages WHERE event_id=? AND stage_id=?", (event_id, form.get("stage_id") or ""))
            return event_id

        if action == "clear_stage_results":
            db.execute("DELETE FROM stage_results WHERE event_id=?", (event_id,))
            return event_id

        if action == "set_group_course":
            self.upsert_group_course_setting(
                db,
                event_id,
                form.get("group_name") or "",
                form.get("course_id") or "",
                apply_existing=form.get("apply_existing") == "1",
            )
            return event_id

        if action == "apply_group_courses":
            self.apply_group_course_settings_to_participants(db, event_id, overwrite=form.get("overwrite") == "1")
            return event_id

        if action == "add_participant":
            self.upsert_participant(db, event_id, {
                "bib_number": form.get("bib_number"),
                "last_name": form.get("last_name"),
                "first_name": form.get("first_name"),
                "middle_name": form.get("middle_name"),
                "birth_date": form.get("birth_date"),
                "gender": form.get("gender"),
                "group_name": form.get("group_name"),
                "organization": form.get("organization"),
                "qualification": form.get("qualification"),
                "team_number": form.get("team_number"),
                "birth_year": form.get("birth_year"),
                "chip_number": form.get("chip_number"),
                "territory": form.get("territory"),
                "course_id": form.get("course_id"),
                "participant_color": form.get("participant_color"),
                "planned_start_time": form.get("planned_start_time"),
                "registration_type": form.get("registration_type") or "PRE_REGISTERED",
                "status": form.get("status") or "REGISTERED",
            }, allow_existing=True)
            return event_id

        if action == "import_participants":
            text = form.get("participants_csv", "")
            self.import_participants_from_text(db, event_id, text)
            return event_id

        if action == "import_sportorg_startlist_xml":
            xml_text = form.get("startlist_xml_file") or form.get("startlist_xml") or ""
            self.import_sportorg_startlist_xml(db, event_id, xml_text, replace_existing=form.get("replace_existing") == "1")
            return event_id

        if action == "import_wo":
            text = form.get("wo_file") or form.get("wo_csv") or ""
            self.import_wo_participants_from_text(db, event_id, text, use_group_as_course=form.get("use_group_as_course") == "1")
            return event_id

        if action == "set_participant_color":
            db.execute(
                "UPDATE participants SET participant_color=? WHERE event_id=? AND participant_id=?",
                (normalize_hex_color(form.get("participant_color") or ""), event_id, form.get("participant_id") or ""),
            )
            return event_id

        if action == "add_cp":
            self.upsert_control_point(db, event, {
                "cp_id": form.get("cp_id"),
                "cp_name": form.get("cp_name"),
                "lat": form.get("lat"),
                "lon": form.get("lon"),
                "radius_m": form.get("radius_m") or 35,
                "order_index": form.get("order_index"),
                "min_time_from_previous_sec": form.get("min_time_from_previous_sec"),
                "is_finish": form.get("is_finish"),
                "placement_accuracy_m": form.get("placement_accuracy_m"),
                "placed_by_device": "admin-panel",
                "placement_source": "ADMIN_PANEL",
            })
            return event_id

        if action == "delete_cp":
            db.execute("DELETE FROM control_points WHERE event_id=? AND cp_id=?", (event_id, form.get("cp_id")))
            return event_id

        if action == "clear_marks":
            if form.get("confirm") == "yes":
                db.execute("DELETE FROM marks WHERE event_id=?", (event_id,))
            return event_id

        if action == "accept_mark":
            mark_id = form.get("mark_id") or ""
            mark = db.execute("SELECT flags_json FROM marks WHERE event_id=? AND mark_id=?", (event_id, mark_id)).fetchone()
            if not mark:
                raise HttpError(404, "MARK_NOT_FOUND", "Отметка не найдена")
            try:
                flags = json.loads(mark["flags_json"] or "[]")
                if not isinstance(flags, list):
                    flags = []
            except Exception:
                flags = []
            if "ADMIN_ACCEPTED" not in flags:
                flags.append("ADMIN_ACCEPTED")
            db.execute(
                "UPDATE marks SET status='OK', flags_json=? WHERE event_id=? AND mark_id=?",
                (json.dumps(flags, ensure_ascii=False), event_id, mark_id),
            )
            return event_id

        if action == "create_demo_data":
            self.create_demo_data(db, event)
            return event_id

        if action == "delete_participant":
            participant_id = form.get("participant_id") or ""
            if form.get("confirm") == "yes" and participant_id:
                db.execute("DELETE FROM marks WHERE event_id=? AND participant_id=?", (event_id, participant_id))
                db.execute("DELETE FROM track_points WHERE event_id=? AND participant_id=?", (event_id, participant_id))
                db.execute("DELETE FROM stage_results WHERE event_id=? AND participant_id=?", (event_id, participant_id))
                db.execute("DELETE FROM team_entries WHERE event_id=? AND participant_id=?", (event_id, participant_id))
                db.execute("DELETE FROM participants WHERE event_id=? AND participant_id=?", (event_id, participant_id))
            return event_id

        if action == "delete_participants_bulk":
            ids_raw = form.get("participant_ids") or ""
            ids = [x.strip() for x in ids_raw.split(",") if x.strip()]
            if form.get("confirm") == "yes" and ids:
                for participant_id in ids:
                    db.execute("DELETE FROM marks WHERE event_id=? AND participant_id=?", (event_id, participant_id))
                    db.execute("DELETE FROM track_points WHERE event_id=? AND participant_id=?", (event_id, participant_id))
                    db.execute("DELETE FROM stage_results WHERE event_id=? AND participant_id=?", (event_id, participant_id))
                    db.execute("DELETE FROM team_entries WHERE event_id=? AND participant_id=?", (event_id, participant_id))
                    db.execute("DELETE FROM participants WHERE event_id=? AND participant_id=?", (event_id, participant_id))
            return event_id

        if action == "clear_participants":
            if form.get("confirm") == "yes":
                db.execute("DELETE FROM marks WHERE event_id=?", (event_id,))
                db.execute("DELETE FROM track_points WHERE event_id=?", (event_id,))
                db.execute("DELETE FROM stage_results WHERE event_id=?", (event_id,))
                db.execute("DELETE FROM team_entries WHERE event_id=?", (event_id,))
                db.execute("DELETE FROM participants WHERE event_id=?", (event_id,))
            return event_id

        if action == "restore_event_backup":
            backup_text = form.get("event_backup_file") or form.get("event_backup_json") or ""
            mode = form.get("restore_mode") or "replace"
            report = self.import_event_backup(db, event_id, backup_text, mode=mode)
            return report.get("event_id") or event_id

        if action == "import_resultlist_xml":
            xml_text = form.get("resultlist_xml_file") or form.get("resultlist_xml") or ""
            self.import_resultlist_xml(db, event_id, xml_text, replace_marks=form.get("replace_marks") == "1")
            return event_id

        if action == "set_participant_status":
            db.execute(
                "UPDATE participants SET status=? WHERE event_id=? AND participant_id=?",
                (form.get("status") or "REGISTERED", event_id, form.get("participant_id")),
            )
            return event_id

        raise HttpError(400, "UNKNOWN_ACTION", f"Неизвестное действие: {action}")

    def split_fio(self, fio: str) -> Tuple[str, str, str]:
        parts = [p for p in str(fio or "").strip().split() if p]
        last = parts[0] if len(parts) > 0 else ""
        first = parts[1] if len(parts) > 1 else ""
        middle = " ".join(parts[2:]) if len(parts) > 2 else ""
        return last, first, middle

    def gender_from_wo_group(self, group_name: str) -> str:
        g = str(group_name or "").strip().lower()
        if g.startswith("ж"):
            return "F"
        if g.startswith("м"):
            return "M"
        return ""

    def course_id_from_group(self, group_name: str) -> str:
        return str(group_name or "").strip()

    def import_wo_participants_from_text(self, db: sqlite3.Connection, event_id: str, text: str, use_group_as_course: bool = False) -> int:
        text = text.strip("\ufeff\n\r ")
        if not text:
            return 0
        reader = csv.reader(io.StringIO(text), delimiter=";")
        imported = 0
        for row in reader:
            if not row or len([c for c in row if str(c).strip()]) == 0:
                continue
            row = [(c or "").strip() for c in row]
            if len(row) < 2:
                continue
            while len(row) < 9:
                row.append("")
            group_name = row[0]
            fio = row[1]
            if not fio or fio.lower() in ("фио", "f.i.o."):
                continue
            last, first, middle = self.split_fio(fio)
            if not last and not first:
                continue
            birth_year = row[5]
            self.upsert_participant(db, event_id, {
                "bib_number": "",
                "last_name": last,
                "first_name": first,
                "middle_name": middle,
                "birth_date": birth_year,
                "gender": self.gender_from_wo_group(group_name),
                "group_name": group_name,
                "organization": row[2],
                "qualification": row[3],
                "team_number": row[4],
                "birth_year": birth_year,
                "chip_number": row[6],
                "wo_aux": row[7],
                "territory": row[8],
                "course_id": self.course_id_from_group(group_name) if use_group_as_course else "",
                "participant_color": "",
                "planned_start_time": "",
                "registration_type": "WO_IMPORT",
                "status": "REGISTERED",
            }, allow_existing=True)
            imported += 1
        return imported

    def local_xml_name(self, tag: str) -> str:
        return str(tag or "").rsplit("}", 1)[-1]

    def child_text(self, node: Any, path: str) -> str:
        if node is None:
            return ""
        cur = node
        for part in path.split("/"):
            found = None
            for ch in list(cur):
                if self.local_xml_name(ch.tag) == part:
                    found = ch
                    break
            if found is None:
                return ""
            cur = found
        return (cur.text or "").strip()

    def split_given_name(self, given: str) -> Tuple[str, str]:
        parts = [p for p in str(given or "").strip().split() if p]
        if not parts:
            return "", ""
        return parts[0], " ".join(parts[1:])

    def parse_sportorg_startlist_xml(self, xml_text: str) -> List[Dict[str, Any]]:
        raw = str(xml_text or "").strip()
        if not raw:
            raise HttpError(400, "XML_EMPTY", "XML-файл пустой")
        try:
            root = ET.fromstring(raw.encode("utf-8"))
        except Exception as exc:
            raise HttpError(400, "XML_PARSE_ERROR", "Не удалось прочитать XML: " + str(exc))
        if self.local_xml_name(root.tag) != "StartList":
            raise HttpError(400, "XML_NOT_STARTLIST", "Это не StartList XML. Нужен экспорт стартового протокола из SportOrg.")

        result: List[Dict[str, Any]] = []
        for class_start in root.iter():
            if self.local_xml_name(class_start.tag) != "ClassStart":
                continue
            class_node = None
            for ch in list(class_start):
                if self.local_xml_name(ch.tag) == "Class":
                    class_node = ch
                    break
            group_name = self.child_text(class_node, "Name")
            group_id = self.child_text(class_node, "Id")
            for person_start in list(class_start):
                if self.local_xml_name(person_start.tag) != "PersonStart":
                    continue
                person_node = None
                org_node = None
                start_node = None
                for ch in list(person_start):
                    lname = self.local_xml_name(ch.tag)
                    if lname == "Person":
                        person_node = ch
                    elif lname == "Organisation":
                        org_node = ch
                    elif lname == "Start":
                        start_node = ch
                if person_node is None or start_node is None:
                    continue
                bib = to_int(self.child_text(start_node, "BibNumber"), 0)
                if bib <= 0:
                    continue
                family = self.child_text(person_node, "Name/Family")
                given = self.child_text(person_node, "Name/Given")
                first, middle = self.split_given_name(given)
                birth_date = self.child_text(person_node, "BirthDate")
                birth_year = birth_date[:4] if re.match(r"^\d{4}", birth_date or "") else ""
                result.append({
                    "bib_number": bib,
                    "last_name": family,
                    "first_name": first,
                    "middle_name": middle,
                    "birth_date": birth_date,
                    "birth_year": birth_year,
                    "gender": "",
                    "group_name": group_name,
                    "organization": self.child_text(org_node, "Name"),
                    "team_number": self.child_text(org_node, "Id"),
                    "qualification": "",
                    "chip_number": self.child_text(start_node, "ControlCard"),
                    "planned_start_time": self.child_text(start_node, "StartTime"),
                    "course_id": "",
                    "wo_aux": group_id,
                    "territory": "",
                    "registration_type": "SPORTORG_XML_STARTLIST",
                    "status": "REGISTERED",
                })
        return result

    def import_sportorg_startlist_xml(self, db: sqlite3.Connection, event_id: str, xml_text: str, replace_existing: bool = False) -> Dict[str, Any]:
        rows = self.parse_sportorg_startlist_xml(xml_text)
        if not rows:
            raise HttpError(400, "XML_NO_PARTICIPANTS", "В XML не найдено участников стартового протокола")
        if replace_existing:
            db.execute("DELETE FROM participants WHERE event_id=?", (event_id,))
        created = 0
        updated = 0
        groups: set[str] = set()
        for item in rows:
            before = db.execute(
                "SELECT participant_id FROM participants WHERE event_id=? AND bib_number=?",
                (event_id, int(item["bib_number"])),
            ).fetchone()
            self.upsert_participant(db, event_id, item, allow_existing=True)
            if before:
                updated += 1
            else:
                created += 1
            if item.get("group_name"):
                groups.add(str(item.get("group_name")))
        return {
            "total": len(rows),
            "created": created,
            "updated": updated,
            "groups": len(groups),
            "group_names": sorted(groups),
            "replaced": bool(replace_existing),
        }

    def import_participants_from_text(self, db: sqlite3.Connection, event_id: str, text: str) -> int:
        text = text.strip("\ufeff\n\r ")
        if not text:
            return 0
        sample = text[:1024]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=";,\t")
        except Exception:
            dialect = csv.excel
            dialect.delimiter = ";"
        reader = csv.DictReader(io.StringIO(text), dialect=dialect)
        imported = 0
        for row in reader:
            if not row:
                continue
            normalized = {str(k).strip().lower(): (v or "").strip() for k, v in row.items() if k is not None}
            bib = normalized.get("bib_number") or normalized.get("номер") or normalized.get("нагрудный") or normalized.get("bib")
            fio = normalized.get("fio") or normalized.get("фио") or ""
            last = normalized.get("last_name") or normalized.get("фамилия") or ""
            first = normalized.get("first_name") or normalized.get("имя") or ""
            middle = normalized.get("middle_name") or normalized.get("отчество") or ""
            if fio and not (last and first):
                last, first, middle = self.split_fio(fio)
            if not bib and not (last or first):
                continue
            self.upsert_participant(db, event_id, {
                "bib_number": bib,
                "last_name": last,
                "first_name": first,
                "middle_name": middle,
                "birth_date": normalized.get("birth_date") or normalized.get("дата_рождения") or normalized.get("др") or "",
                "gender": normalized.get("gender") or normalized.get("пол") or "",
                "group_name": normalized.get("group_name") or normalized.get("группа") or "",
                "organization": normalized.get("organization") or normalized.get("коллектив") or normalized.get("команда") or "",
                "qualification": normalized.get("qualification") or normalized.get("квалификация") or "",
                "team_number": normalized.get("team_number") or normalized.get("номер_коллектива") or "",
                "birth_year": normalized.get("birth_year") or normalized.get("год_рождения") or "",
                "chip_number": normalized.get("chip_number") or normalized.get("номер_чипа") or normalized.get("чип") or "",
                "territory": normalized.get("territory") or normalized.get("территория") or "",
                "course_id": normalized.get("course_id") or normalized.get("дистанция") or "",
                "participant_color": normalized.get("participant_color") or normalized.get("цвет") or normalized.get("color") or "",
                "planned_start_time": normalized.get("planned_start_time") or normalized.get("старт") or "",
                "registration_type": "PRE_REGISTERED",
                "status": "REGISTERED",
            }, allow_existing=True)
            imported += 1
        return imported

    def create_demo_data(self, db: sqlite3.Connection, event: Dict[str, Any]) -> None:
        event_id = event["event_id"]
        for p in [
            {"bib_number": 101, "last_name": "Иванов", "first_name": "Иван", "middle_name": "Сергеевич", "birth_date": "2010-05-14", "gender": "M", "group_name": "М14", "course_id": "course_short"},
            {"bib_number": 102, "last_name": "Петрова", "first_name": "Анна", "middle_name": "Олеговна", "birth_date": "2011-02-20", "gender": "F", "group_name": "Ж14", "course_id": "course_long"},
        ]:
            p["registration_type"] = "PRE_REGISTERED"
            self.upsert_participant(db, event_id, p, allow_existing=True)
        for cp in [
            {"cp_id": "31", "cp_name": "КП-31", "lat": 56.012345, "lon": 92.812345, "radius_m": 35, "order_index": 1},
            {"cp_id": "32", "cp_name": "КП-32", "lat": 56.013000, "lon": 92.813000, "radius_m": 35, "order_index": 2, "min_time_from_previous_sec": 60},
            {"cp_id": "33", "cp_name": "КП-33", "lat": 56.013500, "lon": 92.813500, "radius_m": 35, "order_index": 3},
            {"cp_id": event["finish_cp_id"], "cp_name": "Финиш", "lat": 56.014000, "lon": 92.814000, "radius_m": 35, "order_index": 99, "is_finish": True},
        ]:
            self.upsert_control_point(db, event, cp)

        self.upsert_course(db, event, {"course_id": "course_short", "course_name": "Короткая", "finish_cp_id": event["finish_cp_id"]})
        self.add_course_control(db, event, {"course_id": "course_short", "sequence": 1, "cp_id": "31"})
        self.add_course_control(db, event, {"course_id": "course_short", "sequence": 2, "cp_id": "32", "min_time_from_previous_sec": 60})
        self.add_course_control(db, event, {"course_id": "course_short", "sequence": 3, "cp_id": event["finish_cp_id"], "is_finish": True})

        self.upsert_course(db, event, {"course_id": "course_long", "course_name": "Длинная", "finish_cp_id": event["finish_cp_id"]})
        self.add_course_control(db, event, {"course_id": "course_long", "sequence": 1, "cp_id": "31"})
        self.add_course_control(db, event, {"course_id": "course_long", "sequence": 2, "cp_id": "33"})
        self.add_course_control(db, event, {"course_id": "course_long", "sequence": 3, "cp_id": "32"})
        self.add_course_control(db, event, {"course_id": "course_long", "sequence": 4, "cp_id": event["finish_cp_id"], "is_finish": True})

    # ---------------- Admin UI ----------------

    def admin_organizer_requests_section(self, db: sqlite3.Connection) -> List[str]:
        pending = db.execute("SELECT * FROM organizers WHERE is_confirmed=0 ORDER BY created_at").fetchall()
        out: List[str] = []
        out.append("<section class='card'><h2>Заявки организаторов</h2>")
        if not pending:
            out.append("<p class='muted'>Неподтверждённых заявок нет.</p>")
        else:
            out.append("<div class='table-wrap'><table><thead><tr><th>Email</th><th>Имя</th><th>Организация</th><th>Создан</th><th></th></tr></thead><tbody>")
            for r in pending:
                out.append(f"<tr><td>{esc(r['email'])}</td><td>{esc(r['display_name'])}</td><td>{esc(r['organization'])}</td><td>{esc(r['created_at'])}</td><td><form method='post' action='/admin/action' class='inline-form'><input type='hidden' name='action' value='confirm_organizer'><input type='hidden' name='event_id' value='{esc(self.first_event_id(db))}'><input type='hidden' name='organizer_id' value='{esc(r['organizer_id'])}'><button class='primary'>Подтвердить</button></form></td></tr>")
            out.append("</tbody></table></div>")
        out.append("</section>")
        return out

    def first_event_id(self, db: sqlite3.Connection) -> str:
        row = db.execute("SELECT event_id FROM events ORDER BY created_at DESC LIMIT 1").fetchone()
        return row["event_id"] if row else ""

    def admin_page(self, db: sqlite3.Connection, query: Dict[str, List[str]], org: Dict[str, Any]) -> None:
        if org.get("is_admin"):
            events = db.execute("SELECT * FROM events ORDER BY created_at DESC").fetchall()
        else:
            events = db.execute("SELECT * FROM events WHERE organizer_id=? ORDER BY created_at DESC", (org["organizer_id"],)).fetchall()
        selected_id = query.get("event_id", [""])[0]
        if not selected_id and events:
            selected_id = events[0]["event_id"]
        selected = get_event(db, selected_id) if selected_id else None

        html_parts: List[str] = [self.admin_header()]
        html_parts.append("<div class='layout'>")
        html_parts.append("<aside class='sidebar'>")
        html_parts.append("<h2>Мои мероприятия</h2>")
        html_parts.append("<details class='card compact sidebar-create'><summary>+ Создать мероприятие</summary>")
        html_parts.append("<form method='post' action='/admin/action'>")
        html_parts.append("<input type='hidden' name='action' value='create_event'>")
        html_parts.append(f"<label>Название<input name='event_name' value='Тестовая тренировка'></label><label>Дата старта<input name='start_date' type='date'></label><label>Место проведения<input name='location' placeholder='город / район'></label><label>Тип мероприятия{event_type_select_html('event_type','Ориентирование')}</label><label>Видимость<select name='visibility'><option value='PUBLIC'>Публичное</option><option value='PRIVATE'>Скрытое</option></select></label>")
        html_parts.append("<label>Режим старта<select name='start_mode'><option value='SELF_START'>Самостарт</option><option value='PROTOCOL_START'>Старт по протоколу</option></select></label>")
        html_parts.append("<label>Финишный КП<input name='finish_cp_id' value='FINISH'></label>")
        html_parts.append("<input type='hidden' name='max_course_time_sec' value='7200'>")
        html_parts.append("<input type='hidden' name='after_timeout_behavior' value='ACCEPT_WITH_LATE_FLAG'>")
        html_parts.append("<input type='hidden' name='min_mark_interval_sec' value='10'>")
        html_parts.append("<input type='hidden' name='max_gps_accuracy_m' value='100'>")
        html_parts.append("<button class='primary' type='submit'>Создать соревнование</button>")
        html_parts.append("</form></details>")
        html_parts.append("<div class='event-list'>")
        for e in events:
            active = " active" if e["event_id"] == selected_id else ""
            html_parts.append(
                f"<a class='event-link{active}' href='/admin?event_id={urllib.parse.quote(e['event_id'])}'>"
                f"<b>{esc(e['event_name'])}</b><span>{esc(e['start_mode'])}</span></a>"
            )
        html_parts.append("</div></aside>")
        html_parts.append("<main class='content'>")
        html_parts.append("<div class='workspace-head'><div><h1>Рабочий стол организатора</h1><p class='muted'>Подготовка старта, участники, дистанции и результаты — в одном месте.</p></div>")
        html_parts.append(f"<div class='workspace-user'><a href='/admin/account'>{esc(org.get('display_name'))}</a><a href='/logout'>Выйти</a></div></div>")
        html_parts.append("")
        if org.get("is_admin"):
            html_parts.extend(self.admin_organizer_requests_section(db))
        if not selected:
            html_parts.append("<section class='card'><h2>Нет соревнований</h2><p>Создайте соревнование слева.</p></section>")
        else:
            html_parts.extend(self.admin_event_sections(db, selected))
        html_parts.append("</main></div>")
        html_parts.append(self.admin_footer())
        self.send_text("".join(html_parts), 200, "text/html; charset=utf-8")

    def admin_tab_input(self, tab: str) -> str:
        return f"<input type='hidden' name='tab' value='{esc(tab)}'>"


    def admin_event_sections(self, db: sqlite3.Connection, event: Dict[str, Any]) -> List[str]:
        event_id = event["event_id"]
        participants = db.execute("SELECT * FROM participants WHERE event_id=? ORDER BY bib_number", (event_id,)).fetchall()
        cps = db.execute("SELECT * FROM control_points WHERE event_id=? ORDER BY COALESCE(order_index,999999), cp_id", (event_id,)).fetchall()
        courses = db.execute("SELECT * FROM courses WHERE event_id=? ORDER BY course_id", (event_id,)).fetchall()
        course_controls = db.execute(
            "SELECT * FROM course_controls WHERE event_id=? ORDER BY course_id, sequence",
            (event_id,),
        ).fetchall()
        stages = db.execute("SELECT * FROM event_stages WHERE event_id=? ORDER BY sequence, stage_code", (event_id,)).fetchall()
        marks = db.execute(
            """
            SELECT m.*, p.last_name, p.first_name, p.middle_name, p.group_name, p.organization, p.birth_year, p.chip_number, p.territory, p.course_id
            FROM marks m LEFT JOIN participants p ON p.participant_id=m.participant_id
            WHERE m.event_id=? ORDER BY m.received_at DESC LIMIT 200
            """,
            (event_id,),
        ).fetchall()
        suspicious = [m for m in marks if m["status"] != "OK"]
        participants_without_course = db.execute("SELECT COUNT(*) AS c FROM participants WHERE event_id=? AND COALESCE(course_id,'')=''", (event_id,)).fetchone()["c"]
        courses_without_controls = db.execute("""
            SELECT COUNT(*) AS c FROM courses c
            WHERE c.event_id=? AND NOT EXISTS (
                SELECT 1 FROM course_controls cc WHERE cc.event_id=c.event_id AND cc.course_id=c.course_id
            )
        """, (event_id,)).fetchone()["c"]
        cps_without_coords = db.execute("SELECT COUNT(*) AS c FROM control_points WHERE event_id=? AND (lat IS NULL OR lon IS NULL)", (event_id,)).fetchone()["c"]
        gps_active = db.execute("SELECT COUNT(DISTINCT participant_id) AS c FROM track_points WHERE event_id=?", (event_id,)).fetchone()["c"]
        stats = {
            "participants": len(participants),
            "cps": len(cps),
            "courses": len(courses),
            "stages": len(stages),
            "marks": db.execute("SELECT COUNT(*) AS c FROM marks WHERE event_id=?", (event_id,)).fetchone()["c"],
            "suspicious": db.execute("SELECT COUNT(*) AS c FROM marks WHERE event_id=? AND status!='OK'", (event_id,)).fetchone()["c"],
            "gps_active": gps_active,
        }
        live_rows = self.public_results_payload(db, event_id).get("participants", [])
        waiting_rows = [p for p in live_rows if not p.get("first_mark_time") and not p.get("actual_start_time")]
        finished_rows = [p for p in live_rows if p.get("finish_time")]
        course_rows = [p for p in live_rows if (p.get("first_mark_time") or p.get("actual_start_time")) and not p.get("finish_time")]
        latest_marks = marks[:6]
        attention: List[Tuple[str, str, str]] = []
        if suspicious:
            attention.append(("Спорные отметки", str(len(suspicious)), "results-module"))
        if participants_without_course:
            attention.append(("Без дистанции", str(participants_without_course), "participants-module"))
        if courses_without_controls:
            attention.append(("Дистанции без КП", str(courses_without_controls), "courses-module"))
        if cps_without_coords:
            attention.append(("КП без координат", str(cps_without_coords), "cp-module"))
        event_payload = json.dumps(self.event_qr_payload(event), ensure_ascii=False, indent=2)
        pwa_url = self.join_event_url_for_request(event)
        pwa_path = self.join_event_path(event)

        out: List[str] = []
        out.append("<section id='overview-dashboard' class='card module-card tab-panel active'>")
        out.append("<div class='module-head'><div><div class='eyebrow'>Центр управления</div><h2>Событие сейчас</h2><p class='module-desc'>Старт, финиш, отметки и ситуации, которые требуют внимания организатора.</p></div><div class='overview-refresh'><label class='auto-refresh'><input id='overviewAutoRefresh' type='checkbox' checked> авто, <span id='overviewCountdown'>30</span> сек</label><button type='button' onclick='location.reload()'>↻ Обновить</button></div></div>")
        out.append("<div class='hero'>")
        out.append(f"<div><h2>{esc(event['event_name'])}</h2><p class='muted'>ID: <code>{esc(event_id)}</code></p></div>")
        out.append("<div class='stats'>")
        out.append(f"<div><b>{stats['participants']}</b><span>участников</span></div>")
        out.append(f"<div><b>{stats['cps']}</b><span>КП</span></div>")
        out.append(f"<div><b>{stats['courses']}</b><span>дистанций</span></div>")
        out.append(f"<div><b>{stats['stages']}</b><span>этапов</span></div>")
        out.append(f"<div><b>{stats['marks']}</b><span>отметок</span></div>")
        out.append(f"<div class='{'warn' if stats['suspicious'] else ''}'><b>{stats['suspicious']}</b><span>спорных</span></div>")
        out.append(f"<div><b>{stats['gps_active']}</b><span>GPS активных</span></div>")
        out.append("</div></div>")
        out.append("<div class='live-state-grid'>")
        out.append(f"<button type='button' class='live-state waiting tab-btn' data-tab='participants-module'><span>Ожидают старта</span><b>{len(waiting_rows)}</b><small>из {len(live_rows)} участников</small></button>")
        out.append(f"<a class='live-state course' target='_blank' href='/public/{urllib.parse.quote(event_id)}/map'><span>На дистанции</span><b>{len(course_rows)}</b><small>открыть GPS-карту</small></a>")
        out.append(f"<button type='button' class='live-state finished tab-btn' data-tab='results-module'><span>Финишировали</span><b>{len(finished_rows)}</b><small>результаты и протокол</small></button>")
        out.append(f"<button type='button' class='live-state attention tab-btn' data-tab='results-module'><span>Требуют внимания</span><b>{len(suspicious)}</b><small>спорные отметки</small></button>")
        out.append("</div>")
        out.append("<div class='operations-grid'>")
        out.append("<section class='operations-card'><div class='operations-head'><h3>Последние отметки</h3><button type='button' class='mini tab-btn' data-tab='results-module'>Все отметки</button></div>")
        if latest_marks:
            out.append("<div class='activity-list'>")
            for mark in latest_marks:
                mark_name = " ".join(filter(None, [str(mark["last_name"] or ""), str(mark["first_name"] or "")])).strip() or "Участник"
                mark_ok = str(mark["status"] or "") == "OK"
                out.append(f"<div class='activity-row'><span class='activity-icon {'ok' if mark_ok else 'warn'}'>{'✓' if mark_ok else '!'}</span><div><b>КП {esc(mark['cp_id'])} · №{esc(mark['bib_number'])}</b><small>{esc(mark_name)}</small></div><time>{esc(str(mark['timestamp_device'] or ''))}</time></div>")
            out.append("</div>")
        else:
            out.append("<div class='empty-state'>Отметок пока нет. Они появятся здесь сразу после синхронизации участника.</div>")
        out.append("</section>")
        out.append("<section class='operations-card'><div class='operations-head'><h3>Требует внимания</h3><span class='muted'>проверка готовности</span></div>")
        if attention:
            out.append("<div class='attention-list'>")
            for label, count, target in attention:
                out.append(f"<button type='button' class='attention-row tab-btn' data-tab='{esc(target)}'><span>{esc(label)}</span><b>{esc(count)}</b><i>Открыть →</i></button>")
            out.append("</div>")
        else:
            out.append("<div class='empty-state success'>✓ Критичных проблем не найдено</div>")
        out.append("</section></div>")
        out.append("<div class='readiness-grid'>")
        out.append("<div class='ready-card ok'>✓ Основные данные события созданы</div>")
        out.append(f"<div class='ready-card {'warn' if courses_without_controls else 'ok'}'>{'⚠' if courses_without_controls else '✓'} Дистанций без КП: {courses_without_controls}</div>")
        out.append(f"<div class='ready-card {'warn' if cps_without_coords else 'ok'}'>{'⚠' if cps_without_coords else '✓'} КП без координат: {cps_without_coords}</div>")
        out.append(f"<div class='ready-card {'warn' if participants_without_course else 'ok'}'>{'⚠' if participants_without_course else '✓'} Участников без дистанции: {participants_without_course}</div>")
        out.append("</div>")
        out.append(self.readiness_html(db, event_id))
        out.append("<div class='quick-grid'>")
        out.append("<button type='button' class='quick-action tab-btn' data-tab='participants-module'>👥 Участники</button>")
        out.append("<button type='button' class='quick-action tab-btn' data-tab='courses-module'>🧭 Дистанции</button>")
        out.append("<button type='button' class='quick-action tab-btn' data-tab='cp-module'>🏁 КП / QR</button>")
        out.append(f"<a class='quick-action' target='_blank' href='/public/{urllib.parse.quote(event_id)}/map'>🛰 GPS-карта</a>")
        out.append(f"<a class='quick-action' target='_blank' href='/event/{urllib.parse.quote(event_id)}'>🌐 Карточка события</a>")
        out.append(f"<a class='quick-action' target='_blank' href='/admin/qr-print?event_id={urllib.parse.quote(event_id)}&kind=pwa'>📱 QR подключения</a>")
        out.append("<a class='quick-action' href='/download/android/judge.apk'>🧑‍⚖️ Скачать постановщика</a>")
        out.append("</div>")
        out.append("</section>")

        out.append("<nav class='section-nav admin-tabs'><div class='section-nav-title'>Разделы панели</div><div class='section-nav-links'>"
                   "<button type='button' class='tab-btn active' data-tab='overview-dashboard'>🏠 Обзор</button>"
                   "<button type='button' class='tab-btn' data-tab='event-settings'>⚙️ Мероприятие</button>"
                   "<button type='button' class='tab-btn' data-tab='participants-module'>👥 Участники</button>"
                   "<button type='button' class='tab-btn' data-tab='courses-module'>🧭 Дистанции</button>"
                   "<button type='button' class='tab-btn' data-tab='cp-module'>🏁 КП / QR</button>"
                   "<button type='button' class='tab-btn' data-tab='timing-module'>⏱ Тайминг</button>"
                   "<button type='button' class='tab-btn' data-tab='results-module'>📊 Результаты</button>"
                   "<button type='button' class='tab-btn' data-tab='service-module'>🔧 Служебное</button>"
                   "</div></nav>")

        out.append("<section id='event-settings' class='card module-card tab-panel'><div class='module-head'><div><h2>1. Настройки мероприятия</h2><p class='module-desc'>Название, дата, место, тип мероприятия, режим старта, финишный КП и ограничения отметки.</p></div></div>")
        out.append("<form method='post' action='/admin/action' class='grid-form'>")
        out.append("<input type='hidden' name='action' value='update_event'><input type='hidden' name='tab' value='event-settings'>")
        out.append(f"<input type='hidden' name='event_id' value='{esc(event_id)}'>")
        out.append(f"<label>Название<input name='event_name' value='{esc(event['event_name'])}'></label>")
        out.append(f"<label>Дата старта<input name='start_date' type='date' value='{esc(event.get('start_date') or '')}'></label>")
        out.append(f"<label>Место проведения<input name='location' value='{esc(event.get('location') or '')}'></label>")
        out.append(f"<label>Тип мероприятия{event_type_select_html('event_type', event.get('event_type') or 'Ориентирование')}</label>")
        out.append("<label>Видимость<select name='visibility'>")
        out.append(self.option("PUBLIC", "Публичное", event.get("visibility") or "PUBLIC"))
        out.append(self.option("PRIVATE", "Скрытое", event.get("visibility") or "PUBLIC"))
        out.append("</select></label>")
        out.append(f"<label>Описание<textarea name='description'>{esc(event.get('description') or '')}</textarea></label>")
        out.append("<label>Режим старта<select name='start_mode'>")
        out.append(self.option("SELF_START", "Самостарт", event["start_mode"]))
        out.append(self.option("PROTOCOL_START", "Старт по протоколу", event["start_mode"]))
        out.append("</select></label>")
        out.append(f"<label>Финишный КП<input name='finish_cp_id' value='{esc(event['finish_cp_id'])}'></label>")
        out.append(f"<label>Контрольное время, сек<input name='max_course_time_sec' type='number' value='{esc(event['max_course_time_sec'])}'></label>")
        out.append("<label>После контрольного времени<select name='after_timeout_behavior'>")
        for value, label in [
            ("ACCEPT_WITH_LATE_FLAG", "Принимать и помечать как поздние"),
            ("WARNING_ONLY", "Только предупреждать"),
            ("BLOCK_NEW_MARKS", "Принимать только финиш"),
            ("AUTO_DNF", "Автоматически DNF"),
        ]:
            out.append(self.option(value, label, event["after_timeout_behavior"]))
        out.append("</select></label>")
        out.append(f"<label>Мин. интервал между отметками, сек<input name='min_mark_interval_sec' type='number' value='{esc(event['min_mark_interval_sec'])}'></label>")
        out.append(f"<label>Макс. погрешность GPS, м<input name='max_gps_accuracy_m' type='number' step='0.1' value='{esc(event['max_gps_accuracy_m'])}'></label>")
        out.append("<div class='form-actions'><button class='primary' type='submit'>Сохранить настройки</button></div></form>")
        out.append("</section>")

        # Участники, группы и импорт отдельно от дистанций и КП.
        group_counts: Dict[str, int] = {}
        for p in participants:
            g = str(p["group_name"] or p["course_id"] or "Без группы")
            group_counts[g] = group_counts.get(g, 0) + 1
        group_html = "".join([f"<span class='group-chip'>{esc(g)} <span>{count}</span></span>" for g, count in sorted(group_counts.items())]) or "<span class='muted'>Группы пока не сформированы</span>"

        out.append("<section id='participants-module' class='card module-card tab-panel'><div class='module-head'><div><h2>2. Участники и группы</h2><p class='module-desc'>Здесь добавляются участники, импортируются списки WO/CSV и видно распределение по группам. Дистанции настраиваются отдельно ниже.</p></div></div>")
        out.append(f"<div class='group-chips'>{group_html}</div>")
        out.append("<div class='subnav'><span>Рабочие блоки:</span><a href='#participants-module'>Группы → дистанции</a><a href='#participants-module'>Добавление</a><a href='#participants-module'>Импорт</a><a href='#participants-list'>Список</a></div>")
        out.append(self.participants_controls(db, event, courses))
        out.append("<div id='participants-list'></div>")
        out.append(self.participants_table(participants, event_id, live_rows))
        out.append("</section>")

        out.append("<section id='courses-module' class='card module-card tab-panel'><div class='module-head'><div><h2>3. Дистанции и порядок прохождения</h2><p class='module-desc'>Дистанция собирается из уже созданных КП. У каждого участника указывается course_id, и порядок проверяется именно по этой дистанции.</p></div></div>")
        out.append("<div class='subnav'><span>Рабочие блоки:</span><a href='#courses-module'>Создание</a><a href='#courses-module'>КП дистанции</a><a href='#courses-module'>Добавление КП списком</a></div>")
        out.append(self.courses_controls(event, courses, cps, course_controls))
        out.append("</section>")

        out.append("<section id='cp-module' class='card module-card tab-panel'><div class='module-head'><div><h2>4. КП, QR и NFC</h2><p class='module-desc'>Создание физических КП, координаты постановки, радиусы, многоразовые QR/NFC-метки и печать комплектов.</p></div></div>")
        out.append("<p class='muted'>QR/NFC физического КП содержит только постоянный cp_id. Координаты назначаются на это соревнование через судейское приложение на месте установки или вручную здесь.</p>")
        out.append("<div class='subnav'><span>Рабочие блоки:</span><a href='#cp-module'>Добавить КП</a><a href='#cp-list'>База КП</a><a href='#qr-print-block'>Печать QR</a></div>")
        out.append(self.cp_controls(event))
        out.append("<div id='cp-list'></div>")
        out.append(self.cp_table(cps, event))
        out.append("<details id='qr-print-block'><summary>Печать QR и ссылки подключения</summary>")
        out.append("")
        out.append("<h3>QR для Android/iOS-приложения</h3>")
        out.append(f"<textarea readonly onclick='this.select()'>{esc(event_payload)}</textarea>")
        out.append("<h3>QR для Web/PWA участника</h3>")
        out.append(f"<p class='muted'>Этот QR открывает универсальную страницу подключения участника.</p><input readonly onclick='this.select()' value='{esc(pwa_url)}'>")
        out.append("<div class='toolbar'>")
        out.append(f"<a class='button' href='/api/events/{urllib.parse.quote(event_id)}?token={urllib.parse.quote(event['event_token'])}' target='_blank'>Открыть JSON соревнования</a>")
        out.append(f"<a class='button primary' target='_blank' href='/admin/qr-print?event_id={urllib.parse.quote(event_id)}&kind=event'>QR приложения для печати</a>")
        out.append(f"<a class='button primary' target='_blank' href='/admin/qr-print?event_id={urllib.parse.quote(event_id)}&kind=pwa'>QR подключения участника</a>")
        out.append(f"<a class='button' target='_blank' href='/admin/qr-print?event_id={urllib.parse.quote(event_id)}&kind=cps'>QR всех КП для печати</a>")
        out.append(f"<a class='button' target='_blank' href='/admin/qr-print?event_id={urllib.parse.quote(event_id)}&kind=all'>Весь комплект QR</a>")
        out.append(f"<a class='button' target='_blank' href='{esc(pwa_path)}'>Открыть PWA участника</a>")
        out.append("</div></details>")
        out.append("</section>")

        out.append("<section id='timing-module' class='card module-card tab-panel'><div class='module-head'><div><h2>5. Веб-тайминг этапов и отсечек</h2><p class='module-desc'>Секретные ссылки для судей, старт участника, туристские этапы и беговые отсечки.</p></div></div>")
        out.append(self.stage_admin_section(event, stages))
        out.append("</section>")

        out.append("<section id='results-module' class='card module-card tab-panel'><div class='module-head'><div><h2>6. Результаты, GPS и отметки</h2><p class='module-desc'>Экспорт отметок, спорные отметки, последние отметки, live-результаты и GPS-трансляция.</p></div></div>")
        out.append("<style>.marks-tools{display:grid;grid-template-columns:minmax(220px,1fr) 220px auto;gap:10px;align-items:center;margin:16px 0}.marks-table{min-width:1050px}.marks-table tbody tr:hover td{background:#f8fbff}@media(max-width:700px){.marks-tools{grid-template-columns:1fr}}</style>")
        out.append("<div class='toolbar'>")
        out.append(f"<a class='button primary' target='_blank' href='/public/{urllib.parse.quote(event_id)}'>Публичные live-результаты</a>")
        out.append(f"<a class='button' target='_blank' href='/public/{urllib.parse.quote(event_id)}/map'>GPS-трансляция</a>")
        out.append(f"<a class='button' href='/api/events/{urllib.parse.quote(event_id)}/marks/export.csv?token={urllib.parse.quote(event['event_token'])}'>Скачать CSV для Excel</a>")
        out.append(f"<a class='button' href='/api/events/{urllib.parse.quote(event_id)}/marks/export.json?token={urllib.parse.quote(event['event_token'])}'>Скачать JSON</a>")
        out.append(f"<a class='button primary' href='/admin/results-export.xml?event_id={urllib.parse.quote(event_id)}'>Экспорт результатов XML для SportOrg</a>")
        out.append("</div>")
        out.append("<details><summary>Импорт результатов SportOrg XML</summary>")
        out.append("<p class='muted'>Поддерживается IOF XML 3.0 ResultList. Импорт создаёт/обновляет участников по стартовому номеру, записывает старт, финиш и статус результата.</p>")
        out.append("<form method='post' action='/admin/action' enctype='multipart/form-data'>")
        out.append("<input type='hidden' name='action' value='import_resultlist_xml'><input type='hidden' name='tab' value='results-module'>")
        out.append(f"<input type='hidden' name='event_id' value='{esc(event_id)}'>")
        out.append("<label>XML-файл результатов<input type='file' name='resultlist_xml_file' accept='.xml,text/xml,application/xml'></label>")
        out.append("<label class='checkbox'><input type='checkbox' name='replace_marks' value='1'> очистить текущие отметки события перед импортом</label>")
        out.append("<button class='primary' type='submit'>Импортировать результаты XML</button>")
        out.append("</form>")
        out.append("<form method='post' action='/admin/action'>")
        out.append("<input type='hidden' name='action' value='import_resultlist_xml'><input type='hidden' name='tab' value='results-module'>")
        out.append(f"<input type='hidden' name='event_id' value='{esc(event_id)}'>")
        out.append("<label>Или вставьте XML текстом<textarea name='resultlist_xml' placeholder='&lt;ResultList xmlns=&quot;http://www.orienteering.org/datastandard/3.0&quot;&gt;...&lt;/ResultList&gt;'></textarea></label>")
        out.append("<label class='checkbox'><input type='checkbox' name='replace_marks' value='1'> очистить текущие отметки события перед импортом</label>")
        out.append("<button class='primary' type='submit'>Импортировать XML из текста</button>")
        out.append("</form></details>")
        out.append("<div class='marks-tools'><input id='marksSearch' type='search' placeholder='Номер, участник или КП'><select id='marksStatus'><option value=''>Все статусы</option><option value='problem'>Только спорные</option><option value='OK'>Только принятые</option></select><span class='muted' id='marksVisibleCount'></span></div>")
        if suspicious:
            out.append("<h3>Спорные отметки</h3>")
            out.append("<p class='muted'>Проверьте расстояние, точность GPS и флаги. Принятие отметки фиксируется флагом ADMIN_ACCEPTED.</p>")
            out.append(self.marks_table(suspicious, compact=False, event_id=event_id))
        out.append("<h3>Последние отметки</h3>")
        out.append(self.marks_table(marks, compact=True, event_id=event_id))
        out.append("""<script>
(function(){
  const search=document.getElementById('marksSearch'), status=document.getElementById('marksStatus'), count=document.getElementById('marksVisibleCount');
  if(!search||!status)return;
  function filterMarks(){
    const q=search.value.trim().toLowerCase(), wanted=status.value; let visible=0;
    document.querySelectorAll('.marks-table tbody tr[data-mark]').forEach(row=>{
      const okSearch=!q||row.dataset.search.includes(q);
      const okStatus=!wanted||(wanted==='problem'?row.dataset.status!=='OK':row.dataset.status===wanted);
      const show=okSearch&&okStatus; row.style.display=show?'':'none'; if(show)visible++;
    });
    if(count)count.textContent='Показано: '+visible;
  }
  search.addEventListener('input',filterMarks); status.addEventListener('change',filterMarks); filterMarks();
})();
</script>""")
        out.append("</section>")

        out.append("<section id='service-module' class='card module-card tab-panel'><div class='module-head'><div><h2>7. Служебные действия</h2><p class='module-desc'>Очистка данных, демоданные и действия, которые лучше не смешивать с рабочими настройками соревнования.</p></div></div>")
        out.append("<details open><summary>Резервная копия события</summary>")
        out.append("<p class='muted'>Скачайте JSON-резервную копию перед массовым импортом, удалением участников или реальным стартом.</p>")
        out.append("<div class='toolbar'>")
        out.append(f"<a class='button primary' href='/admin/event-backup.json?event_id={urllib.parse.quote(event_id)}'>Скачать резервную копию события</a>")
        out.append("</div>")
        out.append("<form method='post' action='/admin/action' enctype='multipart/form-data' onsubmit=\"return confirm('Восстановить событие из резервной копии? Текущие данные события могут быть заменены.')\">")
        out.append("<input type='hidden' name='action' value='restore_event_backup'><input type='hidden' name='tab' value='service-module'>")
        out.append(f"<input type='hidden' name='event_id' value='{esc(event_id)}'>")
        out.append("<label>Файл резервной копии JSON<input type='file' name='event_backup_file' accept='.json,application/json'></label>")
        out.append("<label>Режим восстановления<select name='restore_mode'><option value='replace'>Заменить данные выбранного события</option><option value='merge'>Добавить/обновить без предварительной очистки</option></select></label>")
        out.append("<button class='danger' type='submit'>Восстановить из резервной копии</button>")
        out.append("</form>")
        out.append("<form method='post' action='/admin/action' onsubmit=\"return confirm('Восстановить событие из вставленного JSON?')\">")
        out.append("<input type='hidden' name='action' value='restore_event_backup'><input type='hidden' name='tab' value='service-module'>")
        out.append(f"<input type='hidden' name='event_id' value='{esc(event_id)}'>")
        out.append("<label>Или вставьте JSON резервной копии<textarea name='event_backup_json' placeholder='{...}'></textarea></label>")
        out.append("<label>Режим восстановления<select name='restore_mode'><option value='replace'>Заменить данные выбранного события</option><option value='merge'>Добавить/обновить без предварительной очистки</option></select></label>")
        out.append("<button class='danger' type='submit'>Восстановить из текста</button>")
        out.append("</form></details>")
        out.append("<div class='toolbar'>")
        out.append("<form method='post' action='/admin/action' onsubmit=\"return confirm('Удалить все отметки этого соревнования?')\" class='inline-form'>")
        out.append("<input type='hidden' name='action' value='clear_marks'><input type='hidden' name='tab' value='service-module'><input type='hidden' name='confirm' value='yes'>")
        out.append(f"<input type='hidden' name='event_id' value='{esc(event_id)}'><button class='danger' type='submit'>Очистить отметки</button></form>")
        out.append("<form method='post' action='/admin/action' class='inline-form'>")
        out.append("<input type='hidden' name='action' value='create_demo_data'><input type='hidden' name='tab' value='service-module'>")
        out.append(f"<input type='hidden' name='event_id' value='{esc(event_id)}'><button type='submit'>Добавить демоданные</button></form>")
        out.append("</div>")
        out.append("<h3>Приложения для организаторов</h3>")
        out.append("<div class='toolbar'>")
        out.append("<a class='button primary' href='/download/android/judge.apk'>Скачать Android-приложение постановщика КП</a>")
        out.append("<a class='button' href='/download/android/participant.apk'>Скачать Android-приложение участника</a>")
        out.append("</div>")
        out.append("<p class='muted'>Ссылка на приложение постановщика показывается только в панели организатора. На публичной карточке события участники её не видят.</p>")
        out.append("<pre>Файл постановщика на VPS: /opt/sportorg-mobile-marking/backend/downloads/judge-android.apk</pre>")
        out.append("</section>")
        return out

    def admin_qr_print_page(self, db: sqlite3.Connection, query: Dict[str, List[str]]) -> None:
        event_id = query.get("event_id", [""])[0]
        kind = query.get("kind", ["all"])[0]
        event = get_event(db, event_id) if event_id else None
        if not event:
            raise HttpError(404, "EVENT_NOT_FOUND", "Соревнование не найдено")
        cps = db.execute("SELECT * FROM control_points WHERE event_id=? ORDER BY COALESCE(order_index,999999), cp_id", (event_id,)).fetchall()
        cards: List[str] = []

        def add_card(title: str, subtitle: str, payload: Any, note: str) -> None:
            raw = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            img = svg_data_uri(qr_svg(raw, box_size=8, border=3))
            cards.append(
                "<div class='qr-card'>"
                f"<h2>{esc(title)}</h2>"
                f"<p>{esc(subtitle)}</p>"
                f"<img src='{img}' alt='QR'>"
                f"<div class='note'>{esc(note)}</div>"
                f"<pre>{esc(raw)}</pre>"
                "</div>"
            )

        if kind in ("event", "all"):
            add_card("QR подключения", event["event_name"], self.event_qr_payload(event), "Сканируется участником в Android/iOS-приложении один раз для подключения к соревнованию.")
        if kind in ("pwa", "all"):
            add_card("QR подключения участника", event["event_name"], self.join_event_url_for_request(event), "Открывает универсальную страницу: Android-приложение, скачивание APK или PWA для iPhone/Safari.")
        if kind in ("cps", "all"):
            for cp in cps:
                cp_dict = row_to_dict(cp)
                add_card(f"КП {cp['cp_id']}", str(cp["cp_name"] or ""), cp_qr_payload(cp_dict), "Многоразовый QR КП без координат. Координаты берутся из базы секретариата.")

        html_doc = f"""<!doctype html><html lang='ru'><head><meta charset='utf-8'>
<title>QR для печати — {esc(event['event_name'])}</title>
<style>
body{{font-family:Arial,Helvetica,sans-serif;margin:0;padding:18px;background:#f8fafc;color:#111827}}
.header{{display:flex;justify-content:space-between;align-items:center;gap:20px;margin-bottom:16px}}
button,a.button{{border:0;border-radius:10px;background:#2563eb;color:white;padding:10px 14px;text-decoration:none;font-weight:700;cursor:pointer}}
.grid{{display:grid;grid-template-columns:repeat(2, minmax(260px, 1fr));gap:14px}}
.qr-card{{background:white;border:1px solid #d1d5db;border-radius:14px;padding:16px;page-break-inside:avoid;text-align:center}}
.qr-card h2{{margin:0;font-size:28px}} .qr-card p{{margin:4px 0 10px;color:#4b5563}}
.qr-card img{{width:240px;height:240px;object-fit:contain}}
.note{{font-size:12px;color:#374151;margin:8px 0}}
pre{{white-space:pre-wrap;word-break:break-word;text-align:left;font-size:10px;background:#f3f4f6;border-radius:8px;padding:8px;max-height:80px;overflow:hidden}}
@media print{{body{{background:white;padding:0}}.header{{display:none}}.grid{{grid-template-columns:repeat(2, 1fr);gap:8mm}}.qr-card{{box-shadow:none;border:1px solid #000;border-radius:0}}pre{{display:none}}}}
</style></head><body>
<div class='header'><div><h1>QR для печати</h1><p>{esc(event['event_name'])}</p></div><button onclick='window.print()'>Печать / сохранить в PDF</button></div>
<div class='grid'>{''.join(cards)}</div>
</body></html>"""
        self.send_text(html_doc, 200, "text/html; charset=utf-8")


    def option(self, value: str, label: str, selected: str) -> str:
        s = " selected" if value == selected else ""
        return f"<option value='{esc(value)}'{s}>{esc(label)}</option>"

    def courses_controls(self, event: Dict[str, Any], courses: Iterable[sqlite3.Row], cps: Iterable[sqlite3.Row], course_controls: Iterable[sqlite3.Row]) -> str:
        event_id = event["event_id"]
        courses_list = list(courses)
        cps_list = list(cps)
        controls_by_course: Dict[str, List[sqlite3.Row]] = {}
        for cc in course_controls:
            controls_by_course.setdefault(str(cc["course_id"]), []).append(cc)

        cp_options = "".join([f"<option value='{esc(cp['cp_id'])}'>{esc(cp['cp_id'])} — {esc(cp['cp_name'])}</option>" for cp in cps_list])
        out: List[str] = []
        out.append("""
        <details open><summary>Создать / обновить дистанцию</summary>
        <form method='post' action='/admin/action' class='grid-form'>
          <input type='hidden' name='action' value='add_course'><input type='hidden' name='tab' value='courses-module'>
        """)
        out.append(f"<input type='hidden' name='event_id' value='{esc(event_id)}'>")
        out.append("<label>Название дистанции<input name='course_name' required placeholder='Дистанция-пешеходная-группа'></label>")
        out.append("<label>Дата проведения дистанции<input name='session_date' type='date' required></label>")
        out.append("<label>Время проведения дистанции<input name='session_time' type='time'></label>")
        out.append("<label>Финишный КП<input name='finish_cp_id' placeholder='FINISH'></label>")
        out.append("<label>Тип дистанции<select name='course_type'><option value='ORDERED'>Заданное направление</option><option value='CHOICE'>По выбору</option></select></label>")
        out.append("<label>Задача дистанции по выбору<select name='choice_mode'><option value='TARGET_COUNT'>Собрать заданное количество КП быстрее всех</option><option value='ALL_CONTROLS'>Собрать все КП за контрольное время</option></select></label>")
        out.append("<label>Сколько КП нужно собрать<input name='target_control_count' type='number' min='1' placeholder='только для заданного количества'></label>")
        out.append("<label>Баллы за КП по умолчанию<input name='default_control_score' type='number' min='0' value='1'></label>")
        out.append("<label>Штраф за каждую начатую минуту опоздания, баллов<input name='late_penalty_per_started_minute' type='number' min='0' value='0'></label>")
        out.append("<details><summary>Дополнительно: технические ID и порядок</summary>")
        out.append("<p class='muted'>Обычно эти поля заполнять не нужно. ID дистанции и ID блока создаются автоматически из даты, времени и названия.</p>")
        out.append("<label>ID дистанции вручную<input name='course_id' placeholder='оставьте пустым для автосоздания'></label>")
        out.append("<label>Название блока вручную<input name='session_name' placeholder='оставьте пустым для автосоздания'></label>")
        out.append("<label>ID блока вручную<input name='session_id' placeholder='оставьте пустым для автосоздания'></label>")
        out.append("<label>Порядок блока<input name='session_order' type='number' placeholder='1, 2, 3'></label>")
        out.append("</details>")
        out.append("<label>Контрольное время дистанции, сек<input name='max_course_time_sec' type='number' placeholder='пусто = как в соревновании'></label>")
        out.append("<div class='form-actions'><button class='primary' type='submit'>Создать / обновить дистанцию</button></div></form></details>")

        if not courses_list:
            out.append("<p class='muted'>Дистанций пока нет. Создайте дистанцию, затем добавьте в неё КП в нужном порядке.</p>")
            return "".join(out)

        sessions: Dict[str, List[sqlite3.Row]] = {}
        for c in sorted(courses_list, key=lambda x: (to_int(x["session_order"] if "session_order" in x.keys() else 0, 0), str(x["session_date"] if "session_date" in x.keys() else ""), str(x["session_name"] if "session_name" in x.keys() else ""), str(x["course_name"]))):
            label = str((c["session_name"] if "session_name" in c.keys() else "") or " ".join([str(c["session_date"] if "session_date" in c.keys() else ""), str(c["session_time"] if "session_time" in c.keys() else "")]).strip() or "Без блока программы")
            sessions.setdefault(label, []).append(c)
        out.append("<details open><summary>Программа мероприятия: дни / блоки / дистанции</summary>")
        out.append("<p class='muted'>Один старт может содержать несколько дней или блоков. Например: 14.05 — ориент-шоу, 16.05 — кросс-спринт, 17.05 — дистанция-пешеходная-группа. Внутри одного дня можно создать несколько дистанций.</p>")
        for label, items in sessions.items():
            out.append(f"<div class='program-block'><h3>{esc(label)}</h3><div class='course-chips'>")
            for c in items:
                date = c["session_date"] if "session_date" in c.keys() else ""
                tm = c["session_time"] if "session_time" in c.keys() else ""
                out.append(f"<span class='course-chip'><b>{esc(c['course_name'])}</b><small>{esc(c['course_id'])}{(' · ' + esc(date)) if date else ''}{(' ' + esc(tm)) if tm else ''}</small></span>")
            out.append("</div></div>")
        out.append("</details>")

        for course in sorted(courses_list, key=lambda x: (to_int(x["session_order"] if "session_order" in x.keys() else 0, 0), str(x["session_date"] if "session_date" in x.keys() else ""), str(x["course_name"]))):
            course_id = str(course["course_id"])
            out.append("<div class='course-card'>")
            session_label = str((course["session_name"] if "session_name" in course.keys() else "") or " ".join([str(course["session_date"] if "session_date" in course.keys() else ""), str(course["session_time"] if "session_time" in course.keys() else "")]).strip() or "")
            out.append(f"<h3>{esc(course['course_name'])} <code>{esc(course_id)}</code></h3>")
            if session_label:
                out.append(f"<p class='muted'><b>Блок программы:</b> {esc(session_label)}</p>")
            course_type = str(course["course_type"] if "course_type" in course.keys() else "ORDERED")
            if course_type == "CHOICE":
                mode = str(course["choice_mode"] if "choice_mode" in course.keys() else "TARGET_COUNT")
                task = (f"собрать {esc(course['target_control_count'] or 0)} КП" if mode == "TARGET_COUNT" else "собрать все КП")
                out.append(f"<p><b>По выбору:</b> {task}; баллы за КП: {esc(course['default_control_score'] or 0)}; штраф/начатую минуту: {esc(course['late_penalty_per_started_minute'] or 0)} баллов.</p>")
            else:
                out.append("<p><b>Заданное направление:</b> КП проходятся строго по порядку.</p>")
            out.append(f"<p class='muted'>Финиш: {esc(course['finish_cp_id'] or event['finish_cp_id'])}; контрольное время: {esc(course['max_course_time_sec'] or 'как в соревновании')}</p>")
            out.append("<form method='post' action='/admin/action' class='grid-form'>")
            out.append("<input type='hidden' name='action' value='add_course_control'><input type='hidden' name='tab' value='courses-module'>")
            out.append(f"<input type='hidden' name='event_id' value='{esc(event_id)}'>")
            out.append(f"<input type='hidden' name='course_id' value='{esc(course_id)}'>")
            out.append("<label>Порядок<input name='sequence' type='number' placeholder='пусто = в конец'></label>")
            out.append("<label>КП<select name='cp_id'>")
            out.append(cp_options or "<option value=''>Сначала добавьте КП</option>")
            out.append("</select></label>")
            out.append("<label>Мин. время от предыдущего, сек<input name='min_time_from_previous_sec' type='number'></label>")
            out.append("<label>Стоимость КП, баллов<input name='score_points' type='number' min='0' placeholder='пусто = значение дистанции'></label>")
            out.append("<label class='checkbox'><input name='is_finish' type='checkbox' value='1'> Это финиш дистанции</label>")
            out.append("<div class='form-actions'><button type='submit'>Добавить КП в дистанцию</button></div></form>")

            out.append("<details><summary>Добавить КП списком</summary>")
            out.append("<p class='muted'>Можно вставить КП через пробел, запятую или по одному в строке: <code>31 32 33 34</code>. Расширенный формат строки: <code>КП;мин_время;finish</code>.</p>")
            out.append("<form method='post' action='/admin/action'>")
            out.append("<input type='hidden' name='action' value='add_course_controls_bulk'><input type='hidden' name='tab' value='courses-module'>")
            out.append(f"<input type='hidden' name='event_id' value='{esc(event_id)}'>")
            out.append(f"<input type='hidden' name='course_id' value='{esc(course_id)}'>")
            out.append("<textarea name='controls_list' placeholder='31 32 33 34&#10;или&#10;31;0&#10;32;60&#10;FINISH;0;finish' required></textarea>")
            out.append("<div class='grid-form'>")
            out.append("<label>Режим<select name='bulk_mode'><option value='append'>Добавить в конец</option><option value='replace'>Заменить весь список КП дистанции</option></select></label>")
            out.append("<label class='checkbox'><input name='last_is_finish' type='checkbox' value='1'> Последний КП в списке — финиш</label>")
            out.append("<div class='form-actions'><button class='primary' type='submit'>Сохранить список КП</button></div>")
            out.append("</div></form></details>")

            controls = controls_by_course.get(course_id, [])
            if not controls:
                out.append("<p class='muted'>В этой дистанции пока нет КП.</p>")
            else:
                out.append("<div class='table-wrap'><table><tr><th>№</th><th>КП</th><th>Баллы</th><th>Мин. время</th><th>Тип</th><th></th></tr>")
                for cc in controls:
                    out.append("<tr>")
                    score = cc['score_points'] if 'score_points' in cc.keys() and cc['score_points'] is not None else course['default_control_score']
                    out.append(f"<td>{esc(cc['sequence'])}</td><td><b>{esc(cc['cp_id'])}</b></td><td>{esc(score if not cc['is_finish'] else '—')}</td><td>{esc(cc['min_time_from_previous_sec'] or '')}</td><td>{'Финиш' if cc['is_finish'] else 'Обычный'}</td>")
                    out.append("<td><form method='post' action='/admin/action' onsubmit=\"return confirm('Удалить КП из дистанции?')\">")
                    out.append("<input type='hidden' name='action' value='delete_course_control'><input type='hidden' name='tab' value='courses-module'>")
                    out.append(f"<input type='hidden' name='event_id' value='{esc(event_id)}'>")
                    out.append(f"<input type='hidden' name='course_id' value='{esc(course_id)}'>")
                    out.append(f"<input type='hidden' name='control_id' value='{esc(cc['id'])}'>")
                    out.append("<button class='danger' type='submit'>Удалить из дистанции</button></form></td>")
                    out.append("</tr>")
                out.append("</table></div>")
            out.append("<form method='post' action='/admin/action' onsubmit=\"return confirm('Удалить всю дистанцию? У участников она будет очищена.')\" class='toolbar'>")
            out.append("<input type='hidden' name='action' value='delete_course'><input type='hidden' name='tab' value='courses-module'>")
            out.append(f"<input type='hidden' name='event_id' value='{esc(event_id)}'>")
            out.append(f"<input type='hidden' name='course_id' value='{esc(course_id)}'>")
            out.append("<button class='danger' type='submit'>Удалить дистанцию</button></form>")
            out.append("</div>")
        return "".join(out)

    def participants_controls(self, db: sqlite3.Connection, event: Dict[str, Any], courses: Iterable[sqlite3.Row]) -> str:
        event_id = event["event_id"]
        courses_list = list(courses)
        course_options = "<option value=''>— не назначать —</option>" + "".join(
            f"<option value='{esc(c['course_id'])}'>{esc(c['course_id'])} — {esc(c['course_name'])}</option>" for c in courses_list
        )
        distinct_groups = [str(r["group_name"] or "") for r in db.execute(
            """
            SELECT group_name FROM (
                SELECT DISTINCT group_name FROM participants WHERE event_id=? AND COALESCE(group_name,'')<>''
                UNION
                SELECT DISTINCT group_name FROM group_course_settings WHERE event_id=? AND COALESCE(group_name,'')<>''
            ) ORDER BY group_name
            """,
            (event_id, event_id),
        ).fetchall()]
        settings = self.group_course_map(db, event_id)
        group_rows: List[str] = []
        if distinct_groups:
            for group_name in distinct_groups:
                current = settings.get(group_name, "")
                opts = "<option value=''>— не назначать —</option>" + "".join(
                    f"<option value='{esc(c['course_id'])}'{' selected' if str(c['course_id']) == current else ''}>{esc(c['course_id'])} — {esc(c['course_name'])}</option>" for c in courses_list
                )
                group_rows.append(
                    "<tr>"
                    f"<td><b>{esc(group_name)}</b></td>"
                    f"<td><form method='post' action='/admin/action' class='inline-form'><input type='hidden' name='action' value='set_group_course'><input type='hidden' name='tab' value='participants-module'><input type='hidden' name='event_id' value='{esc(event_id)}'><input type='hidden' name='group_name' value='{esc(group_name)}'><select name='course_id'>{opts}</select></td>"
                    "<td><label class='checkbox'><input type='checkbox' name='apply_existing' value='1'> применить к текущим участникам группы</label></td>"
                    "<td><button class='primary' type='submit'>Сохранить</button></form></td>"
                    "</tr>"
                )
        else:
            group_rows.append("<tr><td colspan='4' class='muted'>Групп пока нет. Они появятся после добавления или импорта участников.</td></tr>")

        group_settings_html = f"""
        <details open><summary>Настройки групп: группа → дистанция</summary>
        <p class='muted'>Здесь задаётся, какая дистанция назначается участникам определённой группы. Если при импорте или ручном добавлении поле course_id пустое, дистанция подставится автоматически по группе.</p>
        <div class='table-wrap'><table><tr><th>Группа</th><th>Дистанция</th><th>Применить</th><th></th></tr>{''.join(group_rows)}</table></div>
        <form method='post' action='/admin/action' class='grid-form'>
          <input type='hidden' name='action' value='set_group_course'><input type='hidden' name='tab' value='participants-module'>
          <input type='hidden' name='event_id' value='{esc(event_id)}'>
          <label>Новая группа<input name='group_name' placeholder='М14'></label>
          <label>Дистанция<select name='course_id'>{course_options}</select></label>
          <label class='checkbox'><input type='checkbox' name='apply_existing' value='1'> сразу применить к участникам этой группы</label>
          <div class='form-actions'><button class='primary' type='submit'>Добавить настройку группы</button></div>
        </form>
        <form method='post' action='/admin/action' class='toolbar'>
          <input type='hidden' name='action' value='apply_group_courses'><input type='hidden' name='tab' value='participants-module'>
          <input type='hidden' name='event_id' value='{esc(event_id)}'>
          <button type='submit'>Заполнить пустые дистанции по группам</button>
          <label class='checkbox'><input type='checkbox' name='overwrite' value='1'> перезаписать уже назначенные дистанции</label>
        </form>
        </details>
        """

        return f"""
        {group_settings_html}
        <details open><summary>Ручное добавление участника</summary>
        <p class='muted'>Если поле «Дистанция / course_id» оставить пустым, она будет назначена автоматически по настройке группы.</p>
        <form method='post' action='/admin/action' class='grid-form'>
          <input type='hidden' name='action' value='add_participant'><input type='hidden' name='tab' value='participants-module'>
          <input type='hidden' name='event_id' value='{esc(event_id)}'>
          <label>Номер<input name='bib_number' type='number' required></label>
          <label>Фамилия<input name='last_name' required></label>
          <label>Имя<input name='first_name' required></label>
          <label>Отчество<input name='middle_name'></label>
          <label>Дата рождения<input name='birth_date' placeholder='2010-05-14'></label>
          <label>Пол<select name='gender'><option value=''>—</option><option value='M'>М</option><option value='F'>Ж</option></select></label>
          <label>Группа<input name='group_name' placeholder='М14'></label>
          <label>Коллектив<input name='organization' placeholder='МБОУ ...'></label>
          <label>Квалификация<input name='qualification' placeholder='0'></label>
          <label>№ коллектива<input name='team_number' placeholder='1'></label>
          <label>Год рождения<input name='birth_year' placeholder='2010'></label>
          <label>№ чипа<input name='chip_number' placeholder='0'></label>
          <label>Территория<input name='territory' placeholder='г. Красноярск'></label>
          <label>Дистанция / course_id<select name='course_id'>{course_options}</select></label>
          <label>Цвет на GPS-карте<input name='participant_color' type='color' value='#1565c0'></label>
          <label>Старт по протоколу<input name='planned_start_time' placeholder='2026-05-15T10:24:00+07:00'></label>
          <input type='hidden' name='registration_type' value='PRE_REGISTERED'>
          <div class='form-actions'><button class='primary' type='submit'>Добавить / обновить участника</button></div>
        </form></details>
        <details><summary>Импорт участников CSV</summary>
        <p class='muted'>Вставьте CSV с заголовками: bib_number;last_name;first_name;middle_name;birth_date;gender;group_name;course_id;planned_start_time. Если course_id пустой, он будет назначен по группе.</p>
        <form method='post' action='/admin/action'>
          <input type='hidden' name='action' value='import_participants'><input type='hidden' name='tab' value='participants-module'>
          <input type='hidden' name='event_id' value='{esc(event_id)}'>
          <textarea name='participants_csv' placeholder='bib_number;last_name;first_name;middle_name;birth_date;gender;group_name;course_id;planned_start_time&#10;101;Иванов;Иван;Сергеевич;2010-05-14;M;М14;;2026-05-15T10:24:00+07:00'></textarea>
          <button class='primary' type='submit'>Импортировать участников</button>
        </form></details>
        <details open><summary>Импорт стартового протокола SportOrg XML</summary>
        <p class='muted'>Поддерживается IOF XML 3.0 StartList, который экспортируется из SportOrg. Импортируются: стартовый номер, ФИО, дата/год рождения, группа, коллектив, номер чипа/SI-карты и старт по протоколу. Дистанции назначаются отдельно через «группа → дистанция».</p>
        <form method='post' action='/admin/action' enctype='multipart/form-data'>
          <input type='hidden' name='action' value='import_sportorg_startlist_xml'><input type='hidden' name='tab' value='participants-module'>
          <input type='hidden' name='event_id' value='{esc(event_id)}'>
          <label>XML-файл стартового протокола<input type='file' name='startlist_xml_file' accept='.xml,text/xml,application/xml'></label>
          <label class='checkbox'><input type='checkbox' name='replace_existing' value='1'> очистить текущих участников перед импортом</label>
          <button class='primary' type='submit'>Импортировать SportOrg XML</button>
        </form>
        <form method='post' action='/admin/action'>
          <input type='hidden' name='action' value='import_sportorg_startlist_xml'><input type='hidden' name='tab' value='participants-module'>
          <input type='hidden' name='event_id' value='{esc(event_id)}'>
          <label>Или вставьте XML текстом<textarea name='startlist_xml' placeholder='&lt;StartList xmlns=&quot;http://www.orienteering.org/datastandard/3.0&quot;&gt;...&lt;/StartList&gt;'></textarea></label>
          <label class='checkbox'><input type='checkbox' name='replace_existing' value='1'> очистить текущих участников перед импортом</label>
          <button class='primary' type='submit'>Импортировать XML из текста</button>
        </form>
        </details>
        <details><summary>Импорт WO</summary>
        <p class='muted'>Формат без заголовков, разделитель «;». Колонки: A — группа, B — ФИО, C — коллектив, D — квалификация, E — номер коллектива, F — год рождения, G — номер чипа, H — игнор/служебное, I — территория. Если настройка группы задана, дистанция будет назначена автоматически.</p>
        <form method='post' action='/admin/action' enctype='multipart/form-data'>
          <input type='hidden' name='action' value='import_wo'><input type='hidden' name='tab' value='participants-module'>
          <input type='hidden' name='event_id' value='{esc(event_id)}'>
          <label>Файл CSV WO<input type='file' name='wo_file' accept='.csv,.txt'></label>
          <label class='checkbox'><input type='checkbox' name='use_group_as_course' value='1'> Игнорировать настройки и использовать группу как course_id</label>
          <button class='primary' type='submit'>Импорт WO из файла</button>
        </form>
        <form method='post' action='/admin/action'>
          <input type='hidden' name='action' value='import_wo'><input type='hidden' name='tab' value='participants-module'>
          <input type='hidden' name='event_id' value='{esc(event_id)}'>
          <label>Или вставьте содержимое WO CSV<textarea name='wo_csv' placeholder='ж-Ю-Д 14-15;Иванова Анна Петровна;МБОУ СОШ;0;1;2010;0;.1;г. Красноярск'></textarea></label>
          <label class='checkbox'><input type='checkbox' name='use_group_as_course' value='1'> Игнорировать настройки и использовать группу как course_id</label>
          <button class='primary' type='submit'>Импорт WO из текста</button>
        </form></details>
        <details><summary>Опасные действия с участниками</summary>
        <p class='muted'>Удаление участников также удаляет связанные отметки, GPS-треки, результаты этапов и заявки представителей по этим участникам.</p>
        <form method='post' action='/admin/action' onsubmit="return confirm('Удалить ВСЕХ участников этого события вместе с отметками, треками и результатами?')" class='toolbar'>
          <input type='hidden' name='action' value='clear_participants'><input type='hidden' name='tab' value='participants-module'>
          <input type='hidden' name='event_id' value='{esc(event_id)}'><input type='hidden' name='confirm' value='yes'>
          <button class='danger' type='submit'>Удалить всех участников события</button>
        </form></details>
        """

    def participants_table(self, participants: Iterable[sqlite3.Row], event_id: str, live_rows: Optional[Iterable[Dict[str, Any]]] = None) -> str:
        participants_list = list(participants)
        live_by_id = {str(row.get("participant_id") or ""): row for row in (live_rows or [])}
        out = []
        out.append("<form method='post' action='/admin/action' id='bulkParticipantsForm' onsubmit=\"return prepareBulkParticipantsDelete() && confirm('Удалить выбранных участников и связанные с ними отметки/треки?')\">")
        out.append("<input type='hidden' name='action' value='delete_participants_bulk'><input type='hidden' name='tab' value='participants-module'>")
        out.append(f"<input type='hidden' name='event_id' value='{esc(event_id)}'><input type='hidden' name='confirm' value='yes'><input type='hidden' name='participant_ids' id='bulkParticipantIds'></form>")
        out.append("<div class='toolbar'><button class='danger' type='submit' form='bulkParticipantsForm'>Удалить выбранных</button><button type='button' onclick=\"document.querySelectorAll('.participant-check').forEach(x=>x.checked=true)\">Выбрать всех</button><button type='button' onclick=\"document.querySelectorAll('.participant-check').forEach(x=>x.checked=false)\">Снять выбор</button></div>")
        out.append("<div class='table-wrap'><table class='participants-table'><tr><th><input type='checkbox' onclick=\"document.querySelectorAll('.participant-check').forEach(x=>x.checked=this.checked)\"></th><th>Участник</th><th>Группа / дистанция</th><th>Коллектив</th><th>Старт</th><th>Сейчас</th><th>Данные</th><th>GPS</th><th>Управление</th></tr>")
        for p in participants_list:
            fio = " ".join([str(p["last_name"] or ""), str(p["first_name"] or ""), str(p["middle_name"] or "")]).strip()
            live = live_by_id.get(str(p["participant_id"]), {})
            if live.get("finish_time"):
                live_text, live_class = "Финишировал", "ok"
            elif live.get("first_mark_time") or live.get("actual_start_time"):
                live_text, live_class = "На дистанции", "course"
            elif str(p["status"] or "") in ("BLOCKED", "DNF", "DSQ"):
                live_text, live_class = str(p["status"]), "warn"
            else:
                live_text, live_class = "Ожидает старта", "waiting"
            out.append("<tr>")
            color = normalize_hex_color(p['participant_color'] if 'participant_color' in p.keys() else '') or '#1565C0'
            color_form = f"<form method='post' action='/admin/action' class='inline-form'><input type='hidden' name='action' value='set_participant_color'><input type='hidden' name='tab' value='participants-module'><input type='hidden' name='event_id' value='{esc(event_id)}'><input type='hidden' name='participant_id' value='{esc(p['participant_id'])}'><input type='color' name='participant_color' value='{esc(color)}' style='width:54px;padding:2px'><button type='submit'>OK</button></form>"
            out.append(f"<td><input class='participant-check' type='checkbox' value='{esc(p['participant_id'])}'></td>")
            participant_url = f"/public/{urllib.parse.quote(event_id)}/participant/{urllib.parse.quote(str(p['participant_id']))}"
            out.append(f"<td><a class='participant-name' target='_blank' href='{participant_url}'><b>№{esc(p['bib_number'])} · {esc(fio or 'Без имени')}</b></a><small>ID: {esc(p['participant_id'])}<br>{esc(p['birth_year'] or p['birth_date'] or '')} · чип {esc(p['chip_number'] or '—')}</small></td>")
            out.append(f"<td><b>{esc(p['group_name'] or 'Без группы')}</b><small>{esc(p['course_id'] or 'Дистанция не назначена')}</small></td>")
            out.append(f"<td>{esc(p['organization'] or '—')}<small>{esc(p['territory'] or '')}</small></td>")
            out.append(f"<td>{esc(p['planned_start_time'] or '—')}</td>")
            out.append(f"<td><span class='live-badge {live_class}'>{esc(live_text)}</span></td>")
            out.append(f"<td><b>{int(live.get('marks_count') or 0)} КП</b><small>{esc(p['registration_type'] or '')}</small></td>")
            out.append(f"<td><b>{int(live.get('track_points_count') or 0)} точек</b>{color_form}</td>")
            out.append("<td><div class='row-actions'>")
            out.append(f"<a class='button mini' target='_blank' href='{participant_url}'>Карточка</a>")
            out.append("<form method='post' action='/admin/action' class='inline-form'>")
            out.append("<input type='hidden' name='action' value='set_participant_status'><input type='hidden' name='tab' value='participants-module'>")
            out.append(f"<input type='hidden' name='event_id' value='{esc(event_id)}'>")
            out.append(f"<input type='hidden' name='participant_id' value='{esc(p['participant_id'])}'>")
            out.append("<select name='status'><option value='REGISTERED'>REGISTERED</option><option value='BLOCKED'>BLOCKED</option><option value='DNF'>DNF</option><option value='DSQ'>DSQ</option></select>")
            out.append("<button type='submit'>Статус</button></form>")
            out.append("<form method='post' action='/admin/action' class='inline-form' onsubmit=\"return confirm('Удалить участника и его отметки/трек?')\">")
            out.append("<input type='hidden' name='action' value='delete_participant'><input type='hidden' name='tab' value='participants-module'><input type='hidden' name='confirm' value='yes'>")
            out.append(f"<input type='hidden' name='event_id' value='{esc(event_id)}'><input type='hidden' name='participant_id' value='{esc(p['participant_id'])}'>")
            out.append("<button class='danger' type='submit'>Удалить</button></form>")
            out.append("</div></td>")
            out.append("</tr>")
        if not participants_list:
            out.append("<tr><td colspan='9' class='muted'>Участников пока нет.</td></tr>")
        out.append("</table></div>")
        out.append("""<script>
function prepareBulkParticipantsDelete(){
  const ids = Array.from(document.querySelectorAll('.participant-check:checked')).map(x => x.value).filter(Boolean);
  if(!ids.length){ alert('Сначала выберите участников для удаления'); return false; }
  document.getElementById('bulkParticipantIds').value = ids.join(',');
  return true;
}
</script>""")
        return "".join(out)

    def cp_controls(self, event: Dict[str, Any]) -> str:
        return f"""
        <form method='post' action='/admin/action' class='grid-form'>
          <input type='hidden' name='action' value='add_cp'><input type='hidden' name='tab' value='cp-module'>
          <input type='hidden' name='event_id' value='{esc(event['event_id'])}'>
          <label>Номер КП<input name='cp_id' required placeholder='31 или FINISH'></label>
          <label>Название<input name='cp_name' placeholder='КП-31'></label>
          <label>Широта постановки<input name='lat' placeholder='можно оставить пустым'></label>
          <label>Долгота постановки<input name='lon' placeholder='можно оставить пустым'></label>
          <label>Радиус, м<input name='radius_m' type='number' value='35'></label>
          <label>Порядок в общем списке<input name='order_index' type='number'></label>
          <label>Мин. время от пред. КП, сек<input name='min_time_from_previous_sec' type='number'></label>
          <label>Точность постановки, м<input name='placement_accuracy_m' type='number' step='0.1'></label>
          <label class='checkbox'><input name='is_finish' type='checkbox' value='1'> Это финишный КП</label>
          <div class='form-actions'><button class='primary' type='submit'>Добавить / обновить КП</button></div>
        </form>
        """

    def cp_table(self, cps: Iterable[sqlite3.Row], event: Dict[str, Any]) -> str:
        out = ["<div class='table-wrap'><table><tr><th>Порядок</th><th>Физический КП</th><th>Постановка на этом соревновании</th><th>Радиус</th><th>Мин. время</th><th>Тип</th><th>QR для печати</th><th>NFC payload</th><th></th></tr>"]
        for cp in cps:
            cp_dict = row_to_dict(cp)
            qr_payload = cp_qr_payload(cp_dict)
            nfc_payload = cp_nfc_payload(event, cp_dict)
            placed = cp['lat'] is not None and cp['lon'] is not None
            placed_status = "<span class='badge ok'>размещён</span>" if placed else "<span class='badge warn'>без координат</span>"
            coords = f"{esc(cp['lat'])}<br>{esc(cp['lon'])}" if placed else "—"
            placement_meta = f"<br><span class='muted'>точн.: {esc(cp['placement_accuracy_m'] or '')} м<br>{esc(cp['placed_at'] or '')}</span>" if placed else ""
            out.append("<tr>")
            out.append(f"<td>{esc(cp['order_index'])}</td><td><b>{esc(cp['cp_id'])}</b><br>{esc(cp['cp_name'])}</td>")
            out.append(f"<td>{placed_status}<br>{coords}{placement_meta}</td><td>{esc(cp['radius_m'])} м</td><td>{esc(cp['min_time_from_previous_sec'])}</td>")
            out.append(f"<td>{'Финиш' if cp['is_finish'] else 'Обычный'}</td>")
            out.append(f"<td><textarea readonly onclick='this.select()' class='small-ta'>{esc(json.dumps(qr_payload, ensure_ascii=False))}</textarea><p class='muted'>Многоразовый QR: только номер КП.</p></td>")
            out.append(f"<td><textarea readonly onclick='this.select()' class='small-ta'>{esc(json.dumps(nfc_payload, ensure_ascii=False))}</textarea><p class='muted'>Многоразовая NFC: только номер КП.</p></td>")
            out.append("<td><form method='post' action='/admin/action' onsubmit=\"return confirm('Удалить КП?')\">")
            out.append("<input type='hidden' name='action' value='delete_cp'><input type='hidden' name='tab' value='cp-module'>")
            out.append(f"<input type='hidden' name='event_id' value='{esc(event['event_id'])}'>")
            out.append(f"<input type='hidden' name='cp_id' value='{esc(cp['cp_id'])}'>")
            out.append("<button class='danger' type='submit'>Удалить</button></form></td>")
            out.append("</tr>")
        out.append("</table></div>")
        return "".join(out)

    def marks_table(self, marks: Iterable[sqlite3.Row], compact: bool, event_id: str = "") -> str:
        rows = list(marks)
        if not rows:
            return "<p class='muted'>Отметок пока нет.</p>"
        out = ["<div class='table-wrap'><table class='marks-table'><thead><tr><th>№</th><th>ФИО</th><th>КП</th><th>Время</th><th>Тип</th><th>Гео</th><th>Статус</th><th>Флаги</th><th></th></tr></thead><tbody>"]
        for m in rows:
            fio = " ".join([str(m["last_name"] or ""), str(m["first_name"] or ""), str(m["middle_name"] or "")]).strip()
            status_class = "badge ok" if m["status"] == "OK" else "badge warn"
            search_text = f"{m['bib_number']} {fio} {m['participant_id']} {m['cp_id']}".lower()
            out.append(f"<tr data-mark='{esc(m['mark_id'])}' data-status='{esc(m['status'])}' data-search='{esc(search_text)}'>")
            participant_url = f"/public/{urllib.parse.quote(event_id)}/participant/{urllib.parse.quote(str(m['participant_id']))}" if event_id and m["participant_id"] else ""
            name_html = f"<a class='participant-name' target='_blank' href='{participant_url}'>{esc(fio or m['participant_id'])}</a>" if participant_url else esc(fio or m["participant_id"])
            out.append(f"<td>{esc(m['bib_number'])}</td><td>{name_html}</td><td><b>{esc(m['cp_id'])}</b></td><td>{esc(m['timestamp_device'])}</td><td>{esc(m['mark_type'])}</td>")
            out.append(f"<td>расст.: {fmt_float(m['distance_to_cp_m'])} м<br>точн.: {fmt_float(m['device_accuracy_m'])} м</td>")
            out.append(f"<td><span class='{status_class}'>{esc(m['status'])}</span></td><td><code>{esc(m['flags_json'])}</code></td>")
            if m["status"] != "OK" and event_id:
                out.append("<td><form method='post' action='/admin/action' onsubmit=\"return confirm('Принять спорную отметку как корректную?')\"><input type='hidden' name='action' value='accept_mark'><input type='hidden' name='tab' value='results-module'>")
                out.append(f"<input type='hidden' name='event_id' value='{esc(event_id)}'><input type='hidden' name='mark_id' value='{esc(m['mark_id'])}'><button class='primary mini' type='submit'>Принять</button></form></td>")
            else:
                out.append("<td></td>")
            out.append("</tr>")
        out.append("</tbody></table></div>")
        return "".join(out)

    def export_csv(self, db: sqlite3.Connection, event_id: str) -> None:
        rows = db.execute(
            """
            SELECT m.*, p.last_name, p.first_name, p.middle_name, p.course_id
            FROM marks m
            LEFT JOIN participants p ON p.participant_id=m.participant_id
            WHERE m.event_id=?
            ORDER BY m.bib_number, m.timestamp_device
            """,
            (event_id,),
        ).fetchall()
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";")
        writer.writerow([
            "bib_number", "participant_id", "fio", "group_name", "organization", "birth_year", "chip_number", "territory", "course_id", "cp_id", "timestamp_device", "mark_type",
            "device_lat", "device_lon", "device_accuracy_m", "distance_to_cp_m", "status", "flags",
        ])
        for r in rows:
            fio = " ".join([str(r["last_name"] or ""), str(r["first_name"] or ""), str(r["middle_name"] or "")]).strip()
            writer.writerow([
                r["bib_number"], r["participant_id"], fio, r["group_name"], r["organization"], r["birth_year"], r["chip_number"], r["territory"], r["course_id"], r["cp_id"], r["timestamp_device"], r["mark_type"],
                r["device_lat"], r["device_lon"], r["device_accuracy_m"], r["distance_to_cp_m"], r["status"], r["flags_json"],
            ])
        self.send_text(buf.getvalue(), 200, "text/csv; charset=utf-8")

    def admin_header(self) -> str:
        return """
<!doctype html><html lang='ru'><head><meta charset='utf-8'>
<meta name='viewport' content='width=device-width, initial-scale=1'>
<title>Мобильная отметка — панель секретариата</title>
<style>
:root{--bg:#f5f7fb;--card:#fff;--text:#172033;--muted:#68758a;--line:#dfe5ef;--primary:#2563eb;--danger:#dc2626;--warn:#f59e0b;--ok:#16a34a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font-family:Arial,Helvetica,sans-serif;font-size:15px}.layout{display:grid;grid-template-columns:320px 1fr;min-height:100vh}.sidebar{background:#111827;color:white;padding:22px;position:sticky;top:0;height:100vh;overflow:auto}.sidebar h2{margin-top:0}.content{padding:28px;max-width:1300px}.card{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:20px;margin:0 0 18px;box-shadow:0 8px 24px rgba(15,23,42,.06)}.module-card{scroll-margin-top:18px}.section-nav{position:sticky;top:0;z-index:20;background:rgba(245,247,251,.94);backdrop-filter:blur(10px);border:1px solid var(--line);border-radius:18px;padding:12px;margin:0 0 18px;box-shadow:0 8px 22px rgba(15,23,42,.05)}.section-nav-title{font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);font-weight:900;margin:0 0 8px}.section-nav-links{display:flex;gap:8px;flex-wrap:wrap}.section-nav a,.section-nav button{display:inline-flex;align-items:center;gap:6px;padding:9px 12px;border:1px solid var(--line);border-radius:999px;background:#fff;color:#1e3a8a;text-decoration:none;font-weight:800;cursor:pointer}.section-nav button.active{background:var(--primary);color:#fff;border-color:var(--primary)}.tab-panel{display:none}.tab-panel.active{display:block}.readiness-grid{display:grid;grid-template-columns:repeat(4,minmax(180px,1fr));gap:10px;margin:16px 0}.ready-card{border-radius:14px;padding:12px;font-weight:800}.ready-card.ok{background:#dcfce7;color:#166534}.ready-card.warn{background:#fef3c7;color:#92400e}.readiness-list{display:grid;gap:8px;margin:12px 0}.ready-line{display:grid;grid-template-columns:1.1fr 1.4fr auto;gap:10px;align-items:center;border:1px solid var(--line);border-radius:14px;padding:10px;background:#fff}.ready-line.ok{border-color:#bbf7d0}.ready-line.warn{border-color:#fde68a;background:#fffbeb}.ready-line span{color:var(--muted)}.mini{padding:6px 9px;border-radius:999px;border:1px solid var(--line);background:#fff;color:#1e3a8a;font-weight:800;cursor:pointer}.ready-card.warn{background:#fef3c7;color:#92400e}.quick-grid{display:grid;grid-template-columns:repeat(3,minmax(160px,1fr));gap:10px;margin-top:14px}.quick-action{display:block;text-align:center;border:1px solid var(--line);border-radius:16px;background:#fff;padding:14px;text-decoration:none;color:#1e3a8a;font-weight:900}.subnav{display:flex;gap:8px;flex-wrap:wrap;align-items:center;background:#f8fafc;border:1px solid var(--line);border-radius:14px;padding:10px;margin:0 0 14px}.subnav span{font-weight:900;color:var(--muted);font-size:12px}.subnav a{background:#eef4ff;color:#1e3a8a;text-decoration:none;border-radius:999px;padding:7px 10px;font-weight:800}.module-head{display:flex;align-items:flex-start;justify-content:space-between;gap:14px;margin:0 0 14px}.module-head h2{margin:0}.module-desc{margin:6px 0 0;color:var(--muted);max-width:760px}.group-chips{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 14px}.group-chip{background:#eef4ff;border:1px solid #dbeafe;border-radius:999px;padding:7px 10px;font-weight:800;color:#1e3a8a}.group-chip span{color:var(--muted);font-weight:700}.compact{padding:14px}.event-list{display:flex;flex-direction:column;gap:10px}.event-link{display:block;color:white;text-decoration:none;border:1px solid rgba(255,255,255,.14);padding:12px;border-radius:14px;background:rgba(255,255,255,.06)}.event-link.active{background:#2563eb}.event-link span{display:block;color:#cbd5e1;font-size:12px;margin-top:4px}.hero{display:flex;justify-content:space-between;align-items:center;gap:20px}.stats{display:grid;grid-template-columns:repeat(4,120px);gap:10px}.stats div{border:1px solid var(--line);border-radius:14px;padding:12px;text-align:center}.stats b{display:block;font-size:24px}.stats span{color:var(--muted);font-size:12px}.stats .warn b{color:var(--warn)}label{display:flex;flex-direction:column;gap:6px;font-weight:700;color:#334155}input,select,textarea{width:100%;border:1px solid var(--line);border-radius:12px;padding:10px;font:inherit;background:white}textarea{min-height:110px;font-family:Consolas,monospace;font-size:13px}.small-ta{min-height:70px;max-width:340px}.grid-form{display:grid;grid-template-columns:repeat(3,minmax(180px,1fr));gap:14px}.form-actions{grid-column:1/-1;display:flex;gap:10px}.toolbar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:12px 0}.inline-form{display:inline-flex;gap:8px;align-items:center;margin:0}button,.button{border:0;border-radius:12px;padding:10px 14px;background:#e5e7eb;color:#111827;text-decoration:none;cursor:pointer;font-weight:700;display:inline-block}button.primary,.button.primary{background:var(--primary);color:white}button.danger,.button.danger{background:var(--danger);color:white}.muted{color:var(--muted)}.table-wrap{overflow:auto;border:1px solid var(--line);border-radius:14px}table{border-collapse:collapse;width:100%;background:white}th,td{border-bottom:1px solid var(--line);padding:9px;text-align:left;vertical-align:top}th{background:#f1f5f9;font-size:13px}code{background:#eef2ff;padding:2px 5px;border-radius:6px}.badge{display:inline-block;padding:4px 8px;border-radius:999px;font-weight:700;font-size:12px}.badge.ok{background:#dcfce7;color:#166534}.badge.warn{background:#fef3c7;color:#92400e}.checkbox{justify-content:center}.checkbox input{width:auto}details{border:1px dashed var(--line);border-radius:14px;padding:12px;margin:12px 0}summary{cursor:pointer;font-weight:700}.program-block{border:1px solid var(--line);border-radius:14px;padding:12px;margin:10px 0;background:#f8fafc}.course-chips{display:flex;gap:8px;flex-wrap:wrap}.course-chip{display:grid;gap:2px;border:1px solid var(--line);background:#fff;border-radius:999px;padding:8px 12px}.course-chip b{color:#1d4ed8}.course-chip small{color:var(--muted)}.course-card{border:1px solid var(--line);border-radius:16px;padding:14px;margin:12px 0;background:#fbfdff}.course-card h3{margin:0 0 6px}.admin-topnav{display:flex;justify-content:space-between;align-items:center;gap:12px;background:#0f172a;color:#fff;padding:12px 22px;border-bottom:1px solid rgba(255,255,255,.12)}.admin-brand{color:#fff;text-decoration:none;font-weight:900}.admin-topnav nav{display:flex;gap:10px;flex-wrap:wrap}.admin-topnav a{color:#fff;text-decoration:none;background:rgba(255,255,255,.10);padding:8px 12px;border-radius:10px}.admin-topnav a:hover{background:rgba(255,255,255,.18)}@media(max-width:980px){.layout{grid-template-columns:1fr}.sidebar{position:static;height:auto;padding:14px}.content{padding:12px}.grid-form{grid-template-columns:1fr}.hero{display:block}.stats{grid-template-columns:repeat(2,1fr);margin-top:14px}.readiness-grid,.quick-grid{grid-template-columns:1fr}.section-nav{position:static;border-radius:14px;overflow:auto}.section-nav-links{display:flex;flex-wrap:nowrap;overflow-x:auto;padding-bottom:4px}.section-nav a,.section-nav button{white-space:nowrap}.admin-topnav{display:block;padding:12px}.admin-topnav nav{margin-top:10px;overflow-x:auto;flex-wrap:nowrap}.card{border-radius:14px;padding:14px}.table-wrap{max-width:100%;overflow-x:auto}th,td{font-size:13px;padding:7px}.toolbar{align-items:stretch}.toolbar .button,.toolbar button,.toolbar form{width:100%}.inline-form{display:flex;flex-wrap:wrap;width:100%}input,select,textarea{font-size:16px}}
</style><style>
.admin-topnav{position:sticky;top:0;z-index:100}.admin-brand{font-size:18px}.layout{grid-template-columns:280px minmax(0,1fr)}.sidebar{background:linear-gradient(180deg,#0f172a,#172554);padding:18px}.sidebar h2{font-size:13px;text-transform:uppercase;letter-spacing:.08em;color:#94a3b8}.sidebar .card{background:rgba(255,255,255,.08);border-color:rgba(255,255,255,.12);box-shadow:none}.sidebar label{color:#dbeafe}.sidebar input,.sidebar select{background:#fff}.event-link{transition:background .15s ease,border-color .15s ease}.event-link:hover{background:rgba(255,255,255,.12);text-decoration:none}.event-link.active{box-shadow:0 8px 24px rgba(37,99,235,.32)}.content{max-width:1500px;width:100%}.workspace-head{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;margin-bottom:18px}.workspace-head h1{margin:0 0 6px}.workspace-user{display:flex;gap:8px;flex-wrap:wrap}.workspace-user a{background:#fff;border:1px solid var(--line);border-radius:999px;padding:8px 12px;text-decoration:none}.sidebar-create summary{cursor:pointer;color:#fff;font-weight:900;padding:4px 0}.sidebar-create[open] summary{margin-bottom:14px}.section-nav{top:66px}.tab-panel>.card:first-child{border-top:4px solid var(--primary)}.eyebrow{font-size:11px;text-transform:uppercase;letter-spacing:.1em;font-weight:900;color:var(--primary);margin-bottom:5px}.overview-refresh{display:flex;align-items:center;gap:10px}.auto-refresh{display:flex;flex-direction:row;align-items:center;gap:5px;font-size:12px;color:var(--muted);white-space:nowrap}.auto-refresh input{width:auto}.live-state-grid{display:grid;grid-template-columns:repeat(4,minmax(150px,1fr));gap:12px;margin:18px 0}.live-state{display:grid;gap:5px;text-align:left;border:1px solid var(--line);border-radius:18px;padding:16px;background:#fff;text-decoration:none;box-shadow:0 5px 16px rgba(15,23,42,.05);color:var(--text)}.live-state span{font-weight:800}.live-state b{font-size:34px;line-height:1}.live-state small{color:var(--muted)}.live-state.waiting{border-top:4px solid #64748b}.live-state.course{border-top:4px solid #2563eb}.live-state.finished{border-top:4px solid #16a34a}.live-state.attention{border-top:4px solid #f97316}.live-state.attention b{color:#c2410c}.operations-grid{display:grid;grid-template-columns:1.4fr 1fr;gap:14px;margin:18px 0}.operations-card{border:1px solid var(--line);border-radius:18px;background:#fff;padding:16px}.operations-head{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:12px}.operations-head h3{margin:0}.activity-list,.attention-list{display:grid;gap:8px}.activity-row{display:grid;grid-template-columns:auto 1fr auto;gap:10px;align-items:center;padding:10px;border-radius:13px;background:#f8fafc}.activity-row small,.participants-table small{display:block;color:var(--muted);margin-top:4px;line-height:1.35}.activity-row time{font-size:12px;color:var(--muted);text-align:right}.activity-icon{display:grid;place-items:center;width:30px;height:30px;border-radius:50%;font-weight:900}.activity-icon.ok{background:#dcfce7;color:#166534}.activity-icon.warn{background:#ffedd5;color:#9a3412}.attention-row{display:grid;grid-template-columns:1fr auto auto;gap:10px;align-items:center;width:100%;text-align:left;background:#fff7ed;border:1px solid #fed7aa}.attention-row b{font-size:18px;color:#9a3412}.attention-row i{font-style:normal;font-size:12px;color:#9a3412}.empty-state{padding:22px;border:1px dashed var(--line);border-radius:14px;text-align:center;color:var(--muted);background:#f8fafc}.empty-state.success{background:#f0fdf4;border-color:#bbf7d0;color:#166534}.participants-table{min-width:1080px}.participants-table tr:hover td{background:#f8fbff}.participant-name{color:#172033;text-decoration:none}.participant-name:hover{color:var(--primary)}.live-badge{display:inline-block;border-radius:999px;padding:6px 9px;font-size:12px;font-weight:900;white-space:nowrap}.live-badge.ok{background:#dcfce7;color:#166534}.live-badge.course{background:#dbeafe;color:#1d4ed8}.live-badge.waiting{background:#f1f5f9;color:#475569}.live-badge.warn{background:#ffedd5;color:#9a3412}.row-actions{display:grid;gap:7px;min-width:205px}.row-actions .inline-form{display:grid;grid-template-columns:1fr auto}.row-actions .button{width:100%;text-align:center}@media(max-width:1100px){.live-state-grid{grid-template-columns:repeat(2,1fr)}.operations-grid{grid-template-columns:1fr}}@media(max-width:980px){.admin-topnav{position:static}.workspace-head{display:block}.workspace-user{margin-top:12px}.sidebar-create:not([open]){padding:12px}.section-nav{top:0}.overview-refresh{margin-top:10px;flex-wrap:wrap}.live-state-grid{grid-template-columns:1fr 1fr}.activity-row{grid-template-columns:auto 1fr}.activity-row time{grid-column:2;text-align:left}.operations-grid{grid-template-columns:1fr}}@media(max-width:520px){.live-state-grid{grid-template-columns:1fr}}
</style></head><body><header class='admin-topnav'><a class='admin-brand' href='/'>Мобильная отметка</a><nav><a href='/admin'>Рабочий стол</a><a href='/'>Публичная страница</a><a href='/participant'>Экран участника</a><a href='/logout'>Выйти</a></nav></header>
        """

    def admin_footer(self) -> str:
        return """
<script>
document.querySelectorAll('textarea[readonly]').forEach(t=>{t.title='Нажмите, чтобы выделить текст';});
(function(){
  const buttons = Array.from(document.querySelectorAll('.tab-btn'));
  const panels = Array.from(document.querySelectorAll('.tab-panel'));
  if (!buttons.length || !panels.length) return;
  function showTab(id, push=true){
    panels.forEach(p => p.classList.toggle('active', p.id === id));
    buttons.forEach(b => b.classList.toggle('active', b.dataset.tab === id));
    if (push) {
      const url = new URL(window.location.href);
      url.searchParams.set('tab', id);
      history.replaceState(null, '', url.toString());
    }
    const nav = document.querySelector('.section-nav');
    // Не прокручиваем страницу: вкладки переключаются на месте.
  }
  buttons.forEach(b => b.addEventListener('click', () => showTab(b.dataset.tab)));
  const params = new URLSearchParams(window.location.search);
  const initial = params.get('tab') || (location.hash ? location.hash.slice(1) : '') || 'overview-dashboard';
  if (panels.some(p => p.id === initial)) showTab(initial, false);
  const autoRefresh = document.getElementById('overviewAutoRefresh');
  const countdown = document.getElementById('overviewCountdown');
  let seconds = 30;
  if (autoRefresh && countdown) setInterval(() => {
    if (!autoRefresh.checked || !document.getElementById('overview-dashboard')?.classList.contains('active')) {
      seconds = 30;
      countdown.textContent = String(seconds);
      return;
    }
    seconds -= 1;
    countdown.textContent = String(seconds);
    if (seconds <= 0) location.reload();
  }, 1000);
})();
</script></body></html>
        """

    def error_page(self, message: str) -> str:
        return f"""<!doctype html><html><head><meta charset='utf-8'><title>Ошибка</title></head><body style='font-family:Arial;padding:30px'><h1>Ошибка</h1><p>{esc(message)}</p><p><a href='/admin'>Вернуться в панель</a></p></body></html>"""


class StableThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128

    def __init__(self, server_address: Tuple[str, int], request_handler_class: Any):
        max_workers = max(4, min(128, to_int(os.environ.get("MOBILE_MARKING_MAX_WORKERS"), 32)))
        self._worker_slots = threading.BoundedSemaphore(max_workers)
        self.max_workers = max_workers
        super().__init__(server_address, request_handler_class)

    def process_request(self, request: Any, client_address: Any) -> None:
        self._worker_slots.acquire()
        try:
            super().process_request(request, client_address)
        except Exception:
            self._worker_slots.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._worker_slots.release()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--open", action="store_true", help="Открыть панель секретариата в браузере")
    args = parser.parse_args()
    init_db()
    httpd = StableThreadingHTTPServer((args.host, args.port), Handler)
    local_url = f"http://127.0.0.1:{args.port}/admin"
    lan_url = f"http://{get_lan_ip()}:{args.port}/admin"
    print(f"Мобильная отметка server")
    print(f"Local: {local_url}")
    print(f"LAN:   {lan_url}")
    print(f"DB:    {DB_PATH}")
    if args.open:
        threading.Timer(1.0, lambda: webbrowser.open(local_url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStop")


if __name__ == "__main__":
    main()
