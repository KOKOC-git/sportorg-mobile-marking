#!/usr/bin/env python3
"""Local concurrent load test for Mobile Marking.

Uses a temporary SQLite database and an ephemeral localhost port. Production data
and the configured development database are never opened.
"""

import argparse
import concurrent.futures
import datetime as dt
import json
import os
import statistics
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid

import server


class QuietHandler(server.Handler):
    def log_message(self, fmt, *args):
        return


class Metrics:
    def __init__(self):
        self.lock = threading.Lock()
        self.values = {}
        self.errors = []

    def add(self, operation, elapsed_ms, error=None):
        with self.lock:
            self.values.setdefault(operation, []).append(elapsed_ms)
            if error:
                self.errors.append((operation, error))


def percentile(values, percent):
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int((percent / 100) * len(ordered) + 0.9999) - 1))
    return ordered[index]


def request_json(metrics, operation, url, payload=None):
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"} if body else {},
        method="POST" if body else "GET",
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            response_body = json.loads(response.read())
            if response.status != 200 or not response_body.get("ok"):
                raise RuntimeError(f"HTTP {response.status}: {response_body}")
            metrics.add(operation, (time.perf_counter() - started) * 1000)
            return response_body
    except Exception as exc:
        metrics.add(operation, (time.perf_counter() - started) * 1000, str(exc))
        return None


def seed_database(participants):
    now = server.utc_now()
    with server.connect() as db:
        db.execute(
            """INSERT INTO events(
                event_id,event_name,event_token,start_mode,finish_cp_id,max_course_time_sec,
                after_timeout_behavior,min_mark_interval_sec,max_gps_accuracy_m,created_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            ("load-event", "Нагрузочный тест", "load-token", "SELF_START", "FINISH", 7200, "ACCEPT_WITH_LATE_FLAG", 1, 100, now),
        )
        db.execute(
            """INSERT INTO control_points(event_id,cp_id,cp_name,lat,lon,radius_m,created_at)
               VALUES(?,?,?,?,?,?,?)""",
            ("load-event", "31", "Тестовый КП", 56.01, 92.85, 100, now),
        )
        for index in range(participants):
            db.execute(
                """INSERT INTO participants(
                    participant_id,event_id,bib_number,last_name,first_name,status,created_at
                ) VALUES(?,?,?,?,?,?,?)""",
                (f"participant-{index}", "load-event", index + 1, f"Участник{index}", "Тест", "REGISTERED", now),
            )


def participant_worker(index, iterations, base_url, metrics):
    participant_id = f"participant-{index}"
    bib = index + 1
    for cycle in range(iterations):
        timestamp = dt.datetime.now(dt.timezone.utc).isoformat()
        points = []
        for point_index in range(5):
            points.append({
                "track_point_id": f"trk-{index}-{cycle}-{point_index}",
                "participant_id": participant_id,
                "bib_number": bib,
                "timestamp_device": timestamp,
                "lat": 56.01 + index * 0.000001,
                "lon": 92.85 + point_index * 0.000001,
                "accuracy_m": 8.0,
            })
        request_json(metrics, "tracks_bulk", f"{base_url}/api/events/load-event/tracks/bulk", {
            "event_token": "load-token", "track_points": points,
        })
        if cycle % 4 == 0:
            request_json(metrics, "marks_bulk", f"{base_url}/api/events/load-event/marks/bulk", {
                "event_token": "load-token",
                "marks": [{
                    "mark_id": f"mark-{index}-{cycle}", "participant_id": participant_id,
                    "bib_number": bib, "cp_id": "31", "mark_type": "QR",
                    "timestamp_device": timestamp, "actual_start_time": timestamp,
                    "device_lat": 56.01, "device_lon": 92.85, "device_accuracy_m": 8.0,
                }],
            })


def dashboard_worker(iterations, base_url, metrics):
    for _ in range(iterations):
        request_json(metrics, "public_results", f"{base_url}/api/public/events/load-event/results")
        request_json(metrics, "health", f"{base_url}/api/health")
        time.sleep(0.05)


def main():
    parser = argparse.ArgumentParser(description="Concurrent local backend load test")
    parser.add_argument("--participants", type=int, default=50)
    parser.add_argument("--iterations", type=int, default=8)
    parser.add_argument("--dashboard-readers", type=int, default=3)
    parser.add_argument("--dashboard-iterations", type=int, default=30)
    args = parser.parse_args()
    if args.participants < 1 or args.iterations < 1:
        parser.error("participants and iterations must be positive")

    metrics = Metrics()
    with tempfile.TemporaryDirectory(prefix="mobile-marking-load-") as temp_dir:
        old_db = server.DB_PATH
        server.DB_PATH = os.path.join(temp_dir, "load.db")
        try:
            os.environ.setdefault("MOBILE_MARKING_ADMIN_EMAIL", "load-test@example.test")
            os.environ.setdefault("MOBILE_MARKING_ADMIN_PASSWORD", "load-test-password-2026")
            server.init_db()
            seed_database(args.participants)
            httpd = server.StableThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{httpd.server_port}"
            started = time.perf_counter()
            try:
                with concurrent.futures.ThreadPoolExecutor(max_workers=args.participants + args.dashboard_readers) as pool:
                    futures = [pool.submit(participant_worker, i, args.iterations, base_url, metrics) for i in range(args.participants)]
                    futures.extend(pool.submit(dashboard_worker, args.dashboard_iterations, base_url, metrics) for _ in range(args.dashboard_readers))
                    for future in concurrent.futures.as_completed(futures):
                        future.result()
            finally:
                httpd.shutdown(); httpd.server_close(); thread.join(timeout=3)
            elapsed = time.perf_counter() - started
            with server.connect() as db:
                tracks = db.execute("SELECT COUNT(*) FROM track_points").fetchone()[0]
                marks = db.execute("SELECT COUNT(*) FROM marks").fetchone()[0]

            total_requests = sum(len(values) for values in metrics.values.values())
            print(f"Participants: {args.participants}; requests: {total_requests}; elapsed: {elapsed:.2f}s; throughput: {total_requests / elapsed:.1f} req/s")
            for operation, values in sorted(metrics.values.items()):
                print(
                    f"{operation:16} count={len(values):4d} "
                    f"avg={statistics.fmean(values):7.1f}ms p50={percentile(values, 50):7.1f}ms "
                    f"p95={percentile(values, 95):7.1f}ms p99={percentile(values, 99):7.1f}ms"
                )
            expected_tracks = args.participants * args.iterations * 5
            expected_marks = args.participants * ((args.iterations - 1) // 4 + 1)
            print(f"Database: tracks={tracks}/{expected_tracks}; marks={marks}/{expected_marks}; errors={len(metrics.errors)}")
            if metrics.errors:
                for operation, error in metrics.errors[:10]:
                    print(f"ERROR {operation}: {error}")
            if metrics.errors or tracks != expected_tracks or marks != expected_marks:
                raise SystemExit(1)
        finally:
            server.DB_PATH = old_db


if __name__ == "__main__":
    main()
