#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Export Мобильная отметка marks from SQLite DB to CSV/JSON.

Usage:
    python export_marks.py --db ../backend/mobile_marking.db --event event_xxx --csv marks.csv --json marks.json
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    parser.add_argument("--event", required=True)
    parser.add_argument("--csv", default="mobilemarking_marks.csv")
    parser.add_argument("--json", default="mobilemarking_marks.json")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT m.*, p.last_name, p.first_name, p.middle_name, p.group_name
        FROM marks m
        LEFT JOIN participants p ON p.participant_id=m.participant_id
        WHERE m.event_id=?
        ORDER BY m.bib_number, m.timestamp_device
        """,
        (args.event,),
    ).fetchall()

    data = []
    for r in rows:
        item = {k: r[k] for k in r.keys()}
        data.append(item)

    Path(args.json).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    with open(args.csv, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow([
            "bib_number",
            "participant_id",
            "fio",
            "group_name",
            "cp_id",
            "timestamp_device",
            "mark_type",
            "distance_to_cp_m",
            "accuracy_m",
            "status",
            "flags",
        ])
        for r in rows:
            fio = " ".join([str(r["last_name"] or ""), str(r["first_name"] or ""), str(r["middle_name"] or "")]).strip()
            writer.writerow([
                r["bib_number"],
                r["participant_id"],
                fio,
                r["group_name"],
                r["cp_id"],
                r["timestamp_device"],
                r["mark_type"],
                r["distance_to_cp_m"],
                r["device_accuracy_m"],
                r["status"],
                r["flags_json"],
            ])
    print(f"Exported {len(rows)} marks")
    print(args.csv)
    print(args.json)


if __name__ == "__main__":
    main()
