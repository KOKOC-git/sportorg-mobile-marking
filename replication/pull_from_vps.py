#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pull Мобильная отметка data from VPS to a home/local SQLite database.

Home PC does NOT need a public IP. It makes an outgoing HTTPS request to VPS,
gets a replication dump, and upserts it into the local SQLite database.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

TABLES = [
    "events",
    "participants",
    "control_points",
    "courses",
    "course_controls",
    "marks",
    "track_points",
    "app_events",
]

DELETE_ORDER = list(reversed(TABLES))
UPSERT_ORDER = TABLES


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def init_local_db(db_path: Path) -> None:
    backend_dir = project_root() / "backend"
    sys.path.insert(0, str(backend_dir))
    import server  # type: ignore

    server.DB_PATH = str(db_path)
    server.init_db()


def fetch_dump(vps_url: str, token: str, event_id: str = "") -> Dict[str, Any]:
    base = vps_url.rstrip("/")
    params = {"token": token}
    if event_id:
        params["event_id"] = event_id
    url = base + "/api/replication/export?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as response:
        raw = response.read().decode("utf-8")
    data = json.loads(raw)
    if not data.get("ok"):
        raise RuntimeError(f"Replication export failed: {data}")
    return data


def table_columns(db: sqlite3.Connection, table: str) -> List[str]:
    return [r[1] for r in db.execute(f"PRAGMA table_info({table})").fetchall()]


def upsert_rows(db: sqlite3.Connection, table: str, rows: List[Dict[str, Any]]) -> int:
    if not rows:
        return 0
    columns = set(table_columns(db, table))
    count = 0
    for row in rows:
        filtered = {k: v for k, v in row.items() if k in columns}
        if not filtered:
            continue
        cols = list(filtered.keys())
        placeholders = ",".join(["?"] * len(cols))
        col_sql = ",".join(cols)
        values = [filtered[c] for c in cols]
        db.execute(f"INSERT OR REPLACE INTO {table} ({col_sql}) VALUES ({placeholders})", values)
        count += 1
    return count


def main() -> int:
    parser = argparse.ArgumentParser(description="Pull Мобильная отметка data from VPS")
    parser.add_argument("--vps-url", default=os.environ.get("MOBILE_MARKING_VPS_URL", ""), help="Example: https://marks.24virtual-tour.ru")
    parser.add_argument("--token", default=os.environ.get("MOBILE_MARKING_REPLICATION_TOKEN", ""), help="Replication token")
    parser.add_argument("--db", default=os.environ.get("MOBILE_MARKING_MOBILE_DB", str(project_root() / "backend" / "mobile_marking.db")), help="Local SQLite DB path")
    parser.add_argument("--event-id", default=os.environ.get("MOBILE_MARKING_REPLICATION_EVENT_ID", ""), help="Optional: sync only one event_id")
    parser.add_argument("--replace-all", action="store_true", help="Delete local data for selected scope before import")
    args = parser.parse_args()

    if not args.vps_url:
        print("ERROR: --vps-url is required")
        return 2
    if not args.token:
        print("ERROR: --token is required")
        return 2

    db_path = Path(args.db).resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    init_local_db(db_path)

    dump = fetch_dump(args.vps_url, args.token, args.event_id)
    tables = dump.get("tables") or {}

    with sqlite3.connect(str(db_path)) as db:
        db.row_factory = sqlite3.Row
        if args.replace_all:
            for table in DELETE_ORDER:
                if args.event_id and table != "events":
                    db.execute(f"DELETE FROM {table} WHERE event_id=?", (args.event_id,))
                elif args.event_id and table == "events":
                    db.execute("DELETE FROM events WHERE event_id=?", (args.event_id,))
                else:
                    db.execute(f"DELETE FROM {table}")
        imported = {}
        for table in UPSERT_ORDER:
            imported[table] = upsert_rows(db, table, tables.get(table) or [])
        db.commit()

    print("Replication pull completed")
    print(f"VPS: {args.vps_url}")
    print(f"DB:  {db_path}")
    for table in UPSERT_ORDER:
        print(f"  {table}: {imported.get(table, 0)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
