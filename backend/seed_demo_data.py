#!/usr/bin/env python3
"""Скрипт для заполнения базы демонстрационными данными для наглядной проверки интерфейса."""
import os
import sys

backend_dir = os.path.dirname(os.path.abspath(__file__))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

os.environ["MOBILE_MARKING_ADMIN_EMAIL"] = "admin@example.com"
os.environ["MOBILE_MARKING_ADMIN_PASSWORD"] = "admin12345678"

import server

def seed():
    server.init_db()
    now = server.utc_now()
    with server.connect() as db:
        org = db.execute("SELECT * FROM organizers WHERE email='admin@example.com'").fetchone()
        if not org:
            print("Ошибка: администратор не найден.")
            return

        event_row = db.execute("SELECT * FROM events LIMIT 1").fetchone()
        if not event_row:
            event_id = "event_demo_cup"
            db.execute("""
                INSERT INTO events(
                    event_id, event_name, event_token, server_url, start_mode,
                    finish_cp_id, max_course_time_sec, after_timeout_behavior,
                    min_mark_interval_sec, max_gps_accuracy_m, organizer_id,
                    visibility, event_type, location, start_date, description, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                event_id, "Кубок парков — 1 этап (Демо)", "token_demo_12345",
                "http://127.0.0.1:8080", "SELF_START", "FINISH", 7200,
                "ACCEPT_WITH_LATE_FLAG", 10, 100, org["organizer_id"],
                "PUBLIC", "Ориентирование", "Центральный парк культуры и отдыха",
                "2026-10-26", "Демонстрационное соревнование для проверки интерфейса секретариата.",
                now
            ))
            event = server.get_event(db, event_id)
        else:
            event_id = event_row["event_id"]
            event = event_row

        # 1. КП
        cps = [
            {"cp_id": "31", "cp_name": "КП-31 (Беседка)", "lat": 56.012345, "lon": 92.812345, "radius_m": 35, "order_index": 1},
            {"cp_id": "32", "cp_name": "КП-32 (Мостик)", "lat": 56.013000, "lon": 92.813000, "radius_m": 35, "order_index": 2, "min_time_from_previous_sec": 45},
            {"cp_id": "33", "cp_name": "КП-33 (Родник)", "lat": 56.013500, "lon": 92.813500, "radius_m": 35, "order_index": 3},
            {"cp_id": "FINISH", "cp_name": "Финиш (Судейская палатка)", "lat": 56.014000, "lon": 92.814000, "radius_m": 30, "order_index": 99, "is_finish": 1},
        ]
        for cp in cps:
            db.execute("""
                INSERT INTO control_points(event_id, cp_id, cp_name, lat, lon, radius_m, order_index, is_finish, created_at)
                VALUES(?,?,?,?,?,?,?,?,?)
                ON CONFLICT(event_id, cp_id) DO UPDATE SET
                    cp_name=excluded.cp_name, lat=excluded.lat, lon=excluded.lon, radius_m=excluded.radius_m
            """, (event_id, cp["cp_id"], cp["cp_name"], cp["lat"], cp["lon"], cp["radius_m"], cp["order_index"], cp.get("is_finish", 0), now))

        # 2. Дистанции
        db.execute("""
            INSERT INTO courses(event_id, course_id, course_name, finish_cp_id, course_type, created_at)
            VALUES(?,?,?,?,?,?)
            ON CONFLICT(event_id, course_id) DO UPDATE SET course_name=excluded.course_name
        """, (event_id, "course_short", "Короткая (1.8 км, 3 КП)", "FINISH", "ORDERED", now))

        db.execute("""
            INSERT INTO courses(event_id, course_id, course_name, finish_cp_id, course_type, created_at)
            VALUES(?,?,?,?,?,?)
            ON CONFLICT(event_id, course_id) DO UPDATE SET course_name=excluded.course_name
        """, (event_id, "course_long", "Длинная (3.2 км, 4 КП)", "FINISH", "ORDERED", now))

        # КП для дистанций
        db.execute("DELETE FROM course_controls WHERE event_id=?", (event_id,))
        for seq, cp_id in enumerate(["31", "32", "FINISH"], 1):
            db.execute("INSERT INTO course_controls(event_id, course_id, sequence, cp_id, is_finish, created_at) VALUES(?,?,?,?,?,?)",
                       (event_id, "course_short", seq, cp_id, 1 if cp_id=="FINISH" else 0, now))
        for seq, cp_id in enumerate(["31", "33", "32", "FINISH"], 1):
            db.execute("INSERT INTO course_controls(event_id, course_id, sequence, cp_id, is_finish, created_at) VALUES(?,?,?,?,?,?)",
                       (event_id, "course_long", seq, cp_id, 1 if cp_id=="FINISH" else 0, now))

        # 3. Участники с разными статусами
        db.execute("DELETE FROM participants WHERE event_id=?", (event_id,))
        participants = [
            ("p_101", 101, "Иванов", "Иван", "Сергеевич", "М14", "СШОР Лидер", "course_short", "1001", "2010", "M", "REGISTERED"),
            ("p_102", 102, "Петрова", "Анна", "Олеговна", "Ж14", "КСО Ермак", "course_long", "1002", "2011", "F", "REGISTERED"),
            ("p_103", 103, "Сидоров", "Алексей", "Викторович", "М14", "ЦДЮТиЭ", "course_short", "1003", "2010", "M", "REGISTERED"),
            ("p_104", 104, "Смирнова", "Елена", "Дмитриевна", "Ж14", "Ориентир", "course_long", "1004", "2011", "F", "REGISTERED"),
            ("p_105", 105, "Ковалёв", "Дмитрий", "Павлович", "М14", "СШОР Лидер", "course_short", "1005", "2010", "M", "REGISTERED"),
            ("p_106", 106, "Новикова", "Ольга", "Игоревна", "Ж14", "Лично", "", "1006", "2011", "F", "REGISTERED"),
        ]
        for p in participants:
            db.execute("""
                INSERT INTO participants(
                    participant_id, event_id, bib_number, last_name, first_name, middle_name,
                    group_name, organization, course_id, chip_number, birth_year, gender, status, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (p[0], event_id, *p[1:], now))

        # 4. Отметки
        db.execute("DELETE FROM marks WHERE event_id=?", (event_id,))
        marks = [
            # 101 Иванов — финишировал
            ("m_1", "p_101", 101, "31", "QR", "2026-10-26T10:05:12Z", "OK", "[]", 56.012340, 92.812340, 4.2, 5.1),
            ("m_2", "p_101", 101, "32", "QR", "2026-10-26T10:11:45Z", "OK", "[]", 56.013002, 92.813005, 5.0, 3.8),
            ("m_3", "p_101", 101, "FINISH", "QR", "2026-10-26T10:16:30Z", "OK", "[]", 56.014001, 92.814002, 3.5, 2.0),

            # 102 Петрова — на дистанции (отметила 31 и 33)
            ("m_4", "p_102", 102, "31", "NFC", "2026-10-26T10:07:00Z", "OK", "[]", 56.012346, 92.812344, 2.1, 1.5),
            ("m_5", "p_102", 102, "33", "NFC", "2026-10-26T10:14:22Z", "OK", "[]", 56.013501, 92.813502, 3.0, 2.8),

            # 105 Ковалёв — на дистанции (только стартовал и взял 31)
            ("m_6", "p_105", 105, "31", "QR", "2026-10-26T10:18:05Z", "OK", "[]", 56.012350, 92.812360, 6.0, 8.4),

            # 104 Смирнова — спорная отметка (слишком большое расстояние до КП)
            ("m_7", "p_104", 104, "31", "GPS", "2026-10-26T10:09:15Z", "PROBLEM", '["DISTANCE_TOO_FAR"]', 56.012900, 92.812900, 18.0, 78.5),
        ]
        for m in marks:
            db.execute("""
                INSERT INTO marks(
                    mark_id, event_id, participant_id, bib_number, cp_id, mark_type,
                    timestamp_device, received_at, status, flags_json,
                    device_lat, device_lon, device_accuracy_m, distance_to_cp_m, raw_json
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (m[0], event_id, m[1], m[2], m[3], m[4], m[5], now, m[6], m[7], m[8], m[9], m[10], m[11], "{}"))

        db.commit()
        print(f"Демо-данные успешно созданы для события '{event['event_name']}' ({event_id})!")
        print("Администратор: admin@example.com / admin12345678")

if __name__ == "__main__":
    seed()
