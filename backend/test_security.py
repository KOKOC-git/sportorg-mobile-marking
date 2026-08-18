import json
import http.cookiejar
import os
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from unittest import mock

import server


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test.db")
        self.db_patch = mock.patch.object(server, "DB_PATH", self.db_path)
        self.db_patch.start()

    def tearDown(self):
        self.db_patch.stop()
        self.temp_dir.cleanup()

    def test_empty_database_requires_explicit_admin_credentials(self):
        with mock.patch.dict(
            os.environ,
            {"MOBILE_MARKING_ADMIN_EMAIL": "", "MOBILE_MARKING_ADMIN_PASSWORD": ""},
            clear=False,
        ):
            with self.assertRaisesRegex(RuntimeError, "requires MOBILE_MARKING_ADMIN_EMAIL"):
                server.init_db()

    def test_weak_initial_admin_password_is_rejected(self):
        with mock.patch.dict(
            os.environ,
            {"MOBILE_MARKING_ADMIN_EMAIL": "admin@example.com", "MOBILE_MARKING_ADMIN_PASSWORD": "short"},
            clear=False,
        ):
            with self.assertRaisesRegex(RuntimeError, "at least 12 characters"):
                server.init_db()

    def test_inline_script_json_cannot_close_script_tag(self):
        payload = {"name": "</script><script>alert('xss')</script>", "note": "a&b"}
        encoded = server.json_for_script(payload)
        self.assertNotIn("</script", encoded.lower())
        self.assertNotIn("<", encoded)
        self.assertNotIn("&", encoded)
        self.assertIn("\\u003c/script\\u003e", encoded)

    @contextmanager
    def running_server(self):
        with mock.patch.dict(
            os.environ,
            {
                "MOBILE_MARKING_ADMIN_EMAIL": "admin@example.com",
                "MOBILE_MARKING_ADMIN_PASSWORD": "correct-horse-battery-staple",
            },
            clear=False,
        ):
            server.init_db()
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{httpd.server_port}"
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)

    @staticmethod
    def post_json(url, payload):
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read())
            finally:
                exc.close()

    def test_legacy_event_creation_requires_organizer_login(self):
        with self.running_server() as base_url:
            status, body = self.post_json(base_url + "/api/events", {"event_name": "Injected"})
        self.assertEqual(401, status)
        self.assertEqual("ORGANIZER_LOGIN_REQUIRED", body["code"])

    def test_authenticated_mobile_organizer_can_create_event(self):
        with self.running_server() as base_url:
            status, login = self.post_json(
                base_url + "/api/organizer/mobile/login",
                {"email": "admin@example.com", "password": "correct-horse-battery-staple"},
            )
            self.assertEqual(200, status)
            status, created = self.post_json(
                base_url + "/api/organizer/mobile/events/create",
                {"event_name": "Authorized", "organizer_token": login["organizer_token"]},
            )
        self.assertEqual(200, status)
        self.assertTrue(created["ok"])
        self.assertEqual("Authorized", created["event"]["event_name"])

    def test_mobile_organizer_can_correct_actual_start_time(self):
        with self.running_server() as base_url:
            status, login = self.post_json(
                base_url + "/api/organizer/mobile/login",
                {"email": "admin@example.com", "password": "correct-horse-battery-staple"},
            )
            token = login["organizer_token"]
            status, created = self.post_json(
                base_url + "/api/organizer/mobile/events/create",
                {"event_name": "Self start", "start_mode": "SELF_START", "organizer_token": token},
            )
            event_id = created["event"]["event_id"]
            with server.connect() as db:
                db.execute(
                    """INSERT INTO participants(
                        participant_id,event_id,bib_number,last_name,first_name,status,created_at
                    ) VALUES(?,?,?,?,?,?,?)""",
                    ("p-start", event_id, 7, "Иванов", "Иван", "REGISTERED", server.utc_now()),
                )
            status, corrected = self.post_json(
                base_url + "/api/organizer/mobile/participant/start-time",
                {
                    "organizer_token": token, "event_id": event_id, "participant_id": "p-start",
                    "start_time": "2026-08-17T10:15:32+07:00",
                },
            )
        self.assertEqual(200, status)
        self.assertEqual("2026-08-17T10:15:32+07:00", corrected["participant"]["actual_start_time"])
        self.assertEqual("ON_COURSE", corrected["participant"]["status"])

    def test_admin_forms_require_session_csrf_token(self):
        with self.running_server() as base_url:
            opener = urllib.request.build_opener(
                urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
            )
            login = urllib.request.Request(
                base_url + "/login",
                data=urllib.parse.urlencode(
                    {"email": "admin@example.com", "password": "correct-horse-battery-staple"}
                ).encode("utf-8"),
                method="POST",
            )
            with opener.open(login) as response:
                admin_html = response.read().decode("utf-8")

            match = re.search(r"name='csrf_token' value='([^']+)'", admin_html)
            self.assertIsNotNone(match)
            csrf_token = match.group(1)

            missing_token = urllib.request.Request(
                base_url + "/admin/action",
                data=urllib.parse.urlencode(
                    {"action": "create_event", "event_name": "Forged"}
                ).encode("utf-8"),
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                opener.open(missing_token)
            self.assertEqual(403, rejected.exception.code)
            rejected.exception.close()

            valid = urllib.request.Request(
                base_url + "/admin/action",
                data=urllib.parse.urlencode(
                    {
                        "action": "create_event",
                        "event_name": "Protected",
                        "csrf_token": csrf_token,
                    }
                ).encode("utf-8"),
                method="POST",
            )
            with opener.open(valid) as response:
                self.assertEqual(200, response.status)

        with server.connect() as db:
            row = db.execute("SELECT event_name FROM events WHERE event_name='Protected'").fetchone()
        self.assertIsNotNone(row)


if __name__ == "__main__":
    unittest.main()
