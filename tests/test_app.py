import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app import app, get_db, init_db


class SmartGuardAITestCase(unittest.TestCase):
    def setUp(self):
        self.smtp_env_patch = patch.dict(
            os.environ,
            {
                "SMTP_HOST": "",
                "SMTP_PORT": "587",
                "SMTP_USERNAME": "",
                "SMTP_PASSWORD": "",
                "SMTP_FROM_EMAIL": "",
                "SMTP_USE_TLS": "true",
            },
        )
        self.smtp_env_patch.start()
        self.temp_dir = tempfile.TemporaryDirectory()
        app.config.update(
            TESTING=True,
            SECRET_KEY="test-secret",
            DATABASE=os.path.join(self.temp_dir.name, "test.sqlite3"),
        )
        with app.app_context():
            init_db()
        self.client = app.test_client()
        self.client.get("/register")
        self.csrf = self._csrf()
        self.client.post(
            "/register",
            data={
                "csrf_token": self.csrf,
                "name": "Test User",
                "email": "test@example.com",
                "password": "a-long-test-password",
            },
        )
        self.client.get("/dashboard")
        self.csrf = self._csrf()

    def tearDown(self):
        self.temp_dir.cleanup()
        self.smtp_env_patch.stop()

    def _csrf(self):
        with self.client.session_transaction() as session:
            return session.get("csrf_token")

    def _pair_device(self):
        response = self.client.post(
            "/settings",
            data={
                "csrf_token": self.csrf,
                "action": "add_device",
                "device_name": "Test watch",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        token = response.get_data(as_text=True).split('id="device-token">')[1].split("<")[0]
        return token

    def test_account_pages_and_summary(self):
        dashboard = self.client.get("/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn(b"Smart Guard AI", dashboard.data)
        self.assertIn(b"Live sensor monitoring", dashboard.data)
        self.assertIn(b'id="liquid-heart-clip"', dashboard.data)
        self.assertIn(b'id="accel-chart"', dashboard.data)
        self.assertIn(b'id="heart-range-meter"', dashboard.data)
        self.assertEqual(self.client.get("/settings").status_code, 200)
        self.assertEqual(self.client.get("/alerts").status_code, 200)
        history_page = self.client.get("/history")
        self.assertEqual(history_page.status_code, 200)
        self.assertIn(b"ESP32 connection history", history_page.data)
        self.assertIn(b"ESP32 DATA", history_page.data)
        summary = self.client.get("/api/summary").json
        self.assertEqual(summary["shakes_24h"], 0)
        self.assertEqual(summary["heart_rate_low"], 50)
        self.assertEqual(summary["heart_rate_high"], 120)

    def test_settings_displays_esp32_url_with_serving_port(self):
        candidates = [
            (2, 1, 6, "", ("100.127.255.253", 0)),
            (2, 1, 6, "", ("10.43.64.251", 0)),
        ]
        with patch("app.socket.getaddrinfo", return_value=candidates):
            response = self.client.get(
                "/settings", base_url="http://localhost:5058"
            )
        page = response.get_data(as_text=True)
        base_url = page.split('id="api-base-url">')[1].split("<")[0]
        self.assertEqual(base_url, "http://10.43.64.251:5058")

    def test_regenerating_device_key_revokes_old_key(self):
        old_token = self._pair_device()
        with app.app_context():
            device_id = get_db().execute(
                "SELECT id FROM devices WHERE user_id = "
                "(SELECT id FROM users WHERE email = ?)",
                ("test@example.com",),
            ).fetchone()["id"]

        response = self.client.post(
            "/settings",
            data={
                "csrf_token": self.csrf,
                "action": "regenerate_device_token",
                "device_id": str(device_id),
            },
            follow_redirects=True,
        )
        new_token = response.get_data(as_text=True).split(
            'id="device-token">'
        )[1].split("<")[0]
        self.assertNotEqual(old_token, new_token)

        old_response = self.client.post(
            "/api/device/telemetry",
            json={"event_id": "old-key"},
            headers={"Authorization": f"Bearer {old_token}"},
        )
        new_response = self.client.post(
            "/api/device/telemetry",
            json={"event_id": "new-key"},
            headers={"Authorization": f"Bearer {new_token}"},
        )
        self.assertEqual(old_response.status_code, 401)
        self.assertEqual(new_response.status_code, 200)

    def test_device_telemetry_is_authenticated_idempotent_and_summarized(self):
        token = self._pair_device()
        headers = {"Authorization": f"Bearer {token}"}
        payload = {
            "event_id": "boot-1",
            "heart_rate": 76,
            "spo2": 97,
            "shake_delta": 3,
            "accel_x": 0.12,
            "accel_y": -0.34,
            "accel_z": 9.81,
            "gyro_x": 0.012,
            "gyro_y": -0.034,
            "gyro_z": 0.098,
            "max30102_ready": True,
            "max30102_diagnostic": "ok",
            "max30102_sample_count": 100,
            "max30102_ir_average": 42_000,
            "max30102_hr_valid": True,
            "max30102_spo2_valid": True,
            "mpu6050_ready": True,
            "oled_ready": True,
        }
        first = self.client.post("/api/device/telemetry", json=payload, headers=headers)
        duplicate = self.client.post("/api/device/telemetry", json=payload, headers=headers)
        self.assertEqual(first.status_code, 200)
        self.assertFalse(first.json["duplicate"])
        self.assertTrue(duplicate.json["duplicate"])
        summary = self.client.get("/api/summary").json
        self.assertEqual(summary["latest"]["heart_rate"], 76)
        self.assertEqual(summary["latest"]["accel_y"], -0.34)
        self.assertEqual(summary["latest"]["gyro_z"], 0.098)
        self.assertEqual(summary["latest"]["max30102_diagnostic"], "ok")
        self.assertEqual(summary["latest"]["max30102_sample_count"], 100)
        self.assertEqual(summary["latest"]["max30102_ir_average"], 42_000)
        self.assertIs(summary["latest"]["max30102_hr_valid"], True)
        self.assertIs(summary["latest"]["max30102_spo2_valid"], True)
        self.assertIs(summary["latest"]["mpu6050_ready"], True)
        self.assertIs(summary["latest"]["oled_ready"], True)
        self.assertEqual(summary["shakes_24h"], 3)
        history_response = self.client.get("/api/history?days=1").json
        history = history_response["readings"]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["event_id"], "boot-1")
        self.assertEqual(history[0]["accel_z"], 9.81)
        self.assertEqual(history[0]["max30102_diagnostic"], "ok")
        self.assertEqual(history[0]["gyro_y"], -0.034)
        self.assertEqual(
            json.loads(history[0]["payload_json"])["gyro_x"], 0.012
        )
        self.assertEqual(
            [event["event_type"] for event in history_response["device_events"]],
            ["connected"],
        )

    def test_device_connection_history_records_disconnect_and_reconnect(self):
        token = self._pair_device()
        headers = {"Authorization": f"Bearer {token}"}
        first = self.client.post(
            "/api/device/telemetry",
            json={"event_id": "connection-1"},
            headers=headers,
        )
        self.assertEqual(first.status_code, 200)
        with app.app_context():
            stale_time = (
                datetime.now(timezone.utc) - timedelta(minutes=2)
            ).isoformat(timespec="seconds")
            get_db().execute(
                "UPDATE devices SET last_seen = ?",
                (stale_time,),
            )
            get_db().execute(
                "UPDATE device_events SET created_at = ? "
                "WHERE device_id = (SELECT id FROM devices LIMIT 1) "
                "AND event_type = 'connected'",
                (stale_time,),
            )
            get_db().commit()

        self.client.get("/api/summary")
        reconnect = self.client.post(
            "/api/device/telemetry",
            json={"event_id": "connection-2"},
            headers=headers,
        )
        self.assertEqual(reconnect.status_code, 200)
        events = self.client.get("/api/history?days=1").json["device_events"]
        self.assertEqual(
            [event["event_type"] for event in events],
            ["connected", "disconnected", "connected"],
        )

    def test_invalid_sensor_data_is_rejected(self):
        token = self._pair_device()
        response = self.client.post(
            "/api/device/telemetry",
            json={"event_id": "bad-1", "heart_rate": 250, "spo2": 98, "shake_delta": 0},
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("heart_rate", response.json["error"])

    def test_alert_is_recorded_when_smtp_is_not_configured(self):
        token = self._pair_device()
        self.client.post(
            "/settings",
            data={
                "csrf_token": self.csrf,
                "action": "save_alerts",
                "name": "Test User",
                "heart_rate_low": "50",
                "heart_rate_high": "100",
                "spo2_low": "92",
                "alerts_enabled": "1",
            },
        )
        response = self.client.post(
            "/api/device/telemetry",
            json={"event_id": "alert-1", "heart_rate": 130, "spo2": 98, "shake_delta": 0},
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(response.status_code, 200)
        alerts = self.client.get("/api/summary").json["alerts"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["delivery_status"], "not_configured")

    def test_manual_alert_is_recorded_without_a_paired_device(self):
        response = self.client.post(
            "/api/raise-alert",
            headers={"X-CSRF-Token": self.csrf},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["delivery_status"], "not_configured")
        self.assertIn("no email was sent because SMTP is not configured", response.json["message"])
        alerts = self.client.get("/api/alerts").json["alerts"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["alert_type"], "manual")
        self.assertEqual(alerts[0]["source"], "Manual alert")

    @patch("app.send_alert_email", return_value="failed")
    def test_manual_alert_explains_email_delivery_failure(self, send_email):
        response = self.client.post(
            "/api/raise-alert",
            headers={"X-CSRF-Token": self.csrf},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["delivery_status"], "failed")
        self.assertIn("email delivery failed", response.json["message"])
        self.assertIn("SMTP", response.json["message"])
        send_email.assert_called_once()

    def test_manual_alert_has_a_cooldown(self):
        headers = {"X-CSRF-Token": self.csrf}
        first = self.client.post("/api/raise-alert", headers=headers)
        second = self.client.post("/api/raise-alert", headers=headers)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)

    def test_sensor_alerts_can_be_disabled(self):
        self.client.post(
            "/settings",
            data={
                "csrf_token": self.csrf,
                "action": "save_alerts",
                "name": "Test User",
                "heart_rate_low": "50",
                "heart_rate_high": "100",
                "spo2_low": "92",
            },
        )
        token = self._pair_device()
        response = self.client.post(
            "/api/device/telemetry",
            json={"event_id": "disabled-alerts", "heart_rate": 130, "spo2": 98},
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/alerts").json["alerts"], [])

    def test_alert_timing_settings_are_saved_and_used(self):
        response = self.client.post(
            "/settings",
            data={
                "csrf_token": self.csrf,
                "action": "save_alerts",
                "name": "Test User",
                "heart_rate_low": "50",
                "heart_rate_high": "120",
                "spo2_low": "92",
                "sensor_alert_cooldown_minutes": "7",
                "shake_alert_interval_seconds": "15",
                "alerts_enabled": "1",
                "shake_alerts_enabled": "1",
            },
        )
        self.assertEqual(response.status_code, 302)
        summary = self.client.get("/api/summary").json
        self.assertEqual(summary["sensor_alert_cooldown_minutes"], 7)
        self.assertEqual(summary["shake_alert_interval_seconds"], 15)

        token = self._pair_device()
        for duration in (10_000, 15_000):
            response = self.client.post(
                "/api/device/telemetry",
                json={
                    "event_id": f"custom-interval-{duration}",
                    "heart_rate": 80,
                    "spo2": 98,
                    "shake_delta": 0,
                    "shake_active": True,
                    "shake_duration_ms": duration,
                    "shake_incident_id": "custom-interval-incident",
                },
                headers={"Authorization": f"Bearer {token}"},
            )
            self.assertEqual(response.status_code, 200)

        alerts = self.client.get("/api/alerts").json["alerts"]
        shake_alerts = [row for row in alerts if row["alert_type"].startswith("shake_")]
        self.assertEqual(len(shake_alerts), 1)
        self.assertIn("at least 15 seconds", shake_alerts[0]["message"])

    def test_sensor_alert_uses_configured_cooldown(self):
        token = self._pair_device()
        self.client.post(
            "/settings",
            data={
                "csrf_token": self.csrf,
                "action": "save_alerts",
                "name": "Test User",
                "heart_rate_low": "50",
                "heart_rate_high": "100",
                "spo2_low": "92",
                "sensor_alert_cooldown_minutes": "1",
                "shake_alert_interval_seconds": "10",
                "alerts_enabled": "1",
            },
        )
        fixed_time = "2026-12-02T12:00:00+00:00"
        with patch("app.utc_now", return_value=fixed_time):
            for event_id in ("cooldown-1", "cooldown-2"):
                response = self.client.post(
                    "/api/device/telemetry",
                    json={"event_id": event_id, "heart_rate": 130, "spo2": 98},
                    headers={"Authorization": f"Bearer {token}"},
                )
                self.assertEqual(response.status_code, 200)
        alerts = self.client.get("/api/alerts").json["alerts"]
        self.assertEqual(
            sum(alert["alert_type"] == "heart_rate_high" for alert in alerts), 1
        )

    @patch.dict(
        os.environ,
        {
            "SMTP_HOST": "smtp.example.test",
            "SMTP_PORT": "587",
            "SMTP_USERNAME": "mailer@example.test",
            "SMTP_PASSWORD": "test-password",
            "SMTP_FROM_EMAIL": "mailer@example.test",
            "SMTP_TO_EMAIL": "",
            "SMTP_USE_TLS": "true",
        },
    )
    @patch("app.smtplib.SMTP")
    def test_sustained_shake_sends_at_most_three_emails_per_incident(self, smtp_class):
        smtp_class.return_value.__enter__.return_value.send_message.return_value = {}
        token = self._pair_device()
        for duration in (10_000, 15_000, 20_000, 30_000, 40_000):
            response = self.client.post(
                "/api/device/telemetry",
                json={
                    "event_id": f"long-shake-{duration}",
                    "heart_rate": 80,
                    "spo2": 98,
                    "shake_delta": 1,
                    "shake_active": True,
                    "shake_duration_ms": duration,
                    "shake_incident_id": "boot-shake-1",
                },
                headers={"Authorization": f"Bearer {token}"},
            )
            self.assertEqual(response.status_code, 200)

        alerts = self.client.get("/api/alerts").json["alerts"]
        shake_alerts = [row for row in alerts if row["alert_type"].startswith("shake_")]
        self.assertEqual(len(shake_alerts), 3)
        self.assertTrue(all(row["delivery_status"] == "sent" for row in shake_alerts))
        smtp = smtp_class.return_value.__enter__.return_value
        self.assertEqual(smtp.send_message.call_count, 3)
        latest = self.client.get("/api/summary").json["latest"]
        self.assertTrue(latest["shake_active"])
        self.assertEqual(latest["shake_duration_ms"], 40_000)
        self.assertEqual(latest["shake_incident_id"], "boot-shake-1")

    def test_sustained_shake_does_not_alert_before_ten_seconds(self):
        token = self._pair_device()
        response = self.client.post(
            "/api/device/telemetry",
            json={
                "event_id": "short-shake",
                "shake_delta": 1,
                "shake_active": True,
                "shake_duration_ms": 9_999,
                "shake_incident_id": "boot-short",
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/alerts").json["alerts"], [])

    def test_sustained_shake_alerts_can_be_disabled(self):
        self.client.post(
            "/settings",
            data={
                "csrf_token": self.csrf,
                "action": "save_alerts",
                "name": "Test User",
                "heart_rate_low": "50",
                "heart_rate_high": "120",
                "spo2_low": "92",
                "alerts_enabled": "1",
            },
        )
        token = self._pair_device()
        response = self.client.post(
            "/api/device/telemetry",
            json={
                "event_id": "disabled-shake",
                "shake_delta": 1,
                "shake_active": True,
                "shake_duration_ms": 25_000,
                "shake_incident_id": "boot-disabled",
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(response.status_code, 200)
        summary = self.client.get("/api/summary").json
        self.assertFalse(summary["shake_alerts_enabled"])
        self.assertTrue(summary["latest"]["shake_active"])
        self.assertEqual(self.client.get("/api/alerts").json["alerts"], [])

    @patch.dict(
        os.environ,
        {
            "SMTP_HOST": "smtp.example.test",
            "SMTP_PORT": "587",
            "SMTP_USERNAME": "mailer@example.test",
            "SMTP_PASSWORD": "test-password",
            "SMTP_FROM_EMAIL": "mailer@example.test",
            "SMTP_TO_EMAIL": "",
            "SMTP_USE_TLS": "true",
        },
    )
    @patch("app.smtplib.SMTP")
    def test_manual_alert_emails_the_account_address(self, smtp_class):
        smtp_class.return_value.__enter__.return_value.send_message.return_value = {}
        response = self.client.post(
            "/api/raise-alert",
            headers={"X-CSRF-Token": self.csrf},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["delivery_status"], "sent")
        smtp = smtp_class.return_value.__enter__.return_value
        smtp.starttls.assert_called_once()
        smtp.login.assert_called_once_with("mailer@example.test", "test-password")
        email = smtp.send_message.call_args.args[0]
        self.assertEqual(email["To"], "test@example.com")
        self.assertEqual(email["Subject"], "URGENT: Smart Guard AI - Manual Alert")
        body = email.get_content()
        self.assertIn("URGENT: Smart Guard AI", body)
        self.assertIn("Alert type: Manual", body)
        self.assertIn("Test User raised a manual alert", body)
        self.assertIn("Heart rate: unavailable", body)
        self.assertIn("Oxygen estimate (SpO2): unavailable", body)
        self.assertIn("Respiratory rate: not measured by this device", body)

    @patch.dict(
        os.environ,
        {
            "SMTP_HOST": "smtp.example.test",
            "SMTP_PORT": "587",
            "SMTP_USERNAME": "sidduall35@gmail.com",
            "SMTP_PASSWORD": "test-password",
            "SMTP_FROM_EMAIL": "sidduall35@gmail.com",
            "SMTP_TO_EMAIL": "timmisettisriram@gmail.com",
            "SMTP_USE_TLS": "true",
        },
    )
    @patch("app.smtplib.SMTP")
    def test_manual_alert_uses_configured_recipient(self, smtp_class):
        smtp_class.return_value.__enter__.return_value.send_message.return_value = {}
        response = self.client.post(
            "/api/raise-alert",
            headers={"X-CSRF-Token": self.csrf},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["delivery_status"], "sent")
        smtp = smtp_class.return_value.__enter__.return_value
        email = smtp.send_message.call_args.args[0]
        self.assertEqual(email["From"], "sidduall35@gmail.com")
        self.assertEqual(email["To"], "timmisettisriram@gmail.com")
        self.assertIn("URGENT", email["Subject"])

    @patch.dict(
        os.environ,
        {
            "SMTP_HOST": "smtp.example.test",
            "SMTP_PORT": "587",
            "SMTP_USERNAME": "mailer@example.test",
            "SMTP_PASSWORD": "test-password",
            "SMTP_FROM_EMAIL": "mailer@example.test",
            "SMTP_TO_EMAIL": "",
            "SMTP_USE_TLS": "true",
        },
    )
    @patch("app.smtplib.SMTP")
    def test_sensor_warning_email_includes_vitals_and_threshold(self, smtp_class):
        smtp_class.return_value.__enter__.return_value.send_message.return_value = {}
        token = self._pair_device()
        response = self.client.post(
            "/api/device/telemetry",
            json={
                "event_id": "warning-vitals",
                "heart_rate": 130,
                "spo2": 88,
                "shake_delta": 0,
            },
            headers={"Authorization": f"Bearer {token}"},
        )

        self.assertEqual(response.status_code, 200)
        messages = smtp_class.return_value.__enter__.return_value.send_message.call_args_list
        self.assertEqual(len(messages), 2)
        email = messages[0].args[0]
        self.assertEqual(
            email["Subject"],
            "URGENT HEALTH WARNING: Smart Guard AI - High Heart Rate",
        )
        body = email.get_content()
        self.assertIn("heart rate reading 130 BPM", body)
        self.assertIn("Heart rate: 130 BPM", body)
        self.assertIn("Oxygen estimate (SpO2): 88%", body)
        self.assertIn("Respiratory rate: not measured by this device", body)

    @patch.dict(
        os.environ,
        {
            "SMTP_HOST": "smtp.example.test",
            "SMTP_PORT": "465",
            "SMTP_USERNAME": "mailer@example.test",
            "SMTP_PASSWORD": "test-password",
            "SMTP_FROM_EMAIL": "mailer@example.test",
            "SMTP_TO_EMAIL": "",
            "SMTP_USE_TLS": "true",
        },
    )
    @patch("app.smtplib.SMTP_SSL")
    def test_manual_alert_uses_implicit_tls_on_port_465(self, smtp_ssl_class):
        smtp_ssl_class.return_value.__enter__.return_value.send_message.return_value = {}
        response = self.client.post(
            "/api/raise-alert",
            headers={"X-CSRF-Token": self.csrf},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["delivery_status"], "sent")
        smtp_ssl = smtp_ssl_class.return_value.__enter__.return_value
        smtp_ssl_class.assert_called_once()
        smtp_ssl.starttls.assert_not_called()
        smtp_ssl.login.assert_called_once_with("mailer@example.test", "test-password")
        self.assertEqual(smtp_ssl.send_message.call_args.args[0]["To"], "test@example.com")

    def test_profile_name_is_saved_and_rendered(self):
        response = self.client.get("/dashboard")
        self.assertIn(b"Looking good, Test User.", response.data)

    def test_existing_database_is_migrated_for_names_and_manual_alerts(self):
        with tempfile.TemporaryDirectory() as directory:
            legacy_path = os.path.join(directory, "legacy.sqlite3")
            legacy = sqlite3.connect(legacy_path)
            legacy.executescript(
                """
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL, phone_number TEXT NOT NULL DEFAULT '',
                    heart_rate_low INTEGER NOT NULL DEFAULT 50,
                    heart_rate_high INTEGER NOT NULL DEFAULT 120,
                    spo2_low INTEGER NOT NULL DEFAULT 92, created_at TEXT NOT NULL
                );
                CREATE TABLE devices (
                    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
                    name TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE,
                    last_seen TEXT, created_at TEXT NOT NULL
                );
                CREATE TABLE readings (
                    id INTEGER PRIMARY KEY, event_id TEXT NOT NULL UNIQUE,
                    user_id INTEGER NOT NULL REFERENCES users(id),
                    device_id INTEGER NOT NULL REFERENCES devices(id),
                    heart_rate REAL, spo2 REAL, shake_delta INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE alerts (
                    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
                    device_id INTEGER NOT NULL REFERENCES devices(id),
                    alert_type TEXT NOT NULL, message TEXT NOT NULL,
                    delivery_status TEXT NOT NULL, created_at TEXT NOT NULL
                );
                INSERT INTO users (id, email, password_hash, created_at)
                    VALUES (1, 'legacy@example.com', 'hash', '2026-01-01T00:00:00+00:00');
                INSERT INTO devices (id, user_id, name, token_hash, created_at)
                    VALUES (1, 1, 'Legacy watch', 'token-hash', '2026-01-01T00:00:00+00:00');
                INSERT INTO alerts (id, user_id, device_id, alert_type, message,
                    delivery_status, created_at)
                    VALUES (1, 1, 1, 'manual', 'Old alert', 'not_configured',
                    '2026-01-01T00:00:00+00:00');
                """
            )
            legacy.commit()
            legacy.close()
            app.config["DATABASE"] = legacy_path
            with app.app_context():
                init_db()
                db = get_db()
                user_columns = {
                    row["name"] for row in db.execute("PRAGMA table_info(users)")
                }
                alert_columns = {
                    row["name"]: row for row in db.execute("PRAGMA table_info(alerts)")
                }
                reading_columns = {
                    row["name"] for row in db.execute("PRAGMA table_info(readings)")
                }
                self.assertIn("name", user_columns)
                self.assertIn("alerts_enabled", user_columns)
                self.assertIn("shake_alerts_enabled", user_columns)
                self.assertIn("sensor_alert_cooldown_minutes", user_columns)
                self.assertIn("shake_alert_interval_seconds", user_columns)
                self.assertIn("shake_active", reading_columns)
                self.assertIn("shake_duration_ms", reading_columns)
                self.assertIn("shake_incident_id", reading_columns)
                self.assertIn("max30102_diagnostic", reading_columns)
                self.assertIn("max30102_sample_count", reading_columns)
                self.assertIn("max30102_ir_average", reading_columns)
                self.assertIn("max30102_hr_valid", reading_columns)
                self.assertIn("max30102_spo2_valid", reading_columns)
                self.assertEqual(alert_columns["device_id"]["notnull"], 0)
                self.assertEqual(
                    db.execute("SELECT message FROM alerts WHERE id = 1").fetchone()[0],
                    "Old alert",
                )
                db.execute(
                    "INSERT INTO alerts (user_id, alert_type, message, delivery_status, "
                    "created_at) VALUES (1, 'manual', 'New manual alert', "
                    "'not_configured', '2026-01-02T00:00:00+00:00')"
                )
                db.commit()
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 2
                )


if __name__ == "__main__":
    unittest.main()
