import hashlib
import ipaddress
import json
import math
import os
import secrets
import sqlite3
import smtplib
import socket
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from functools import wraps

from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


load_dotenv(os.path.join(os.path.dirname(__file__), ".env"), override=False)

app = Flask(__name__, instance_relative_config=True)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    DATABASE=os.environ.get(
        "DATABASE_PATH", os.path.join(app.instance_path, "smartwatch.sqlite3")
    ),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "").lower() == "true",
)
os.makedirs(app.instance_path, exist_ok=True)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    heart_rate_low INTEGER NOT NULL DEFAULT 50,
    heart_rate_high INTEGER NOT NULL DEFAULT 120,
    spo2_low INTEGER NOT NULL DEFAULT 92,
    alerts_enabled INTEGER NOT NULL DEFAULT 1,
    shake_alerts_enabled INTEGER NOT NULL DEFAULT 1,
    sensor_alert_cooldown_minutes INTEGER NOT NULL DEFAULT 5,
    shake_alert_interval_seconds INTEGER NOT NULL DEFAULT 10,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    last_seen TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    heart_rate REAL,
    spo2 REAL,
    shake_delta INTEGER NOT NULL DEFAULT 0,
    shake_active INTEGER NOT NULL DEFAULT 0,
    shake_duration_ms INTEGER NOT NULL DEFAULT 0,
    shake_incident_id TEXT NOT NULL DEFAULT '',
    accel_x REAL,
    accel_y REAL,
    accel_z REAL,
    gyro_x REAL,
    gyro_y REAL,
    gyro_z REAL,
    max30102_ready INTEGER,
    max30102_diagnostic TEXT,
    max30102_sample_count INTEGER,
    max30102_ir_average INTEGER,
    max30102_hr_valid INTEGER,
    max30102_spo2_valid INTEGER,
    mpu6050_ready INTEGER,
    oled_ready INTEGER,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS device_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    details TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    device_id INTEGER REFERENCES devices(id) ON DELETE SET NULL,
    alert_type TEXT NOT NULL,
    message TEXT NOT NULL,
    delivery_status TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS readings_user_created
    ON readings(user_id, created_at);
CREATE INDEX IF NOT EXISTS alerts_user_created
    ON alerts(user_id, created_at);
CREATE INDEX IF NOT EXISTS device_events_user_created
    ON device_events(user_id, created_at);
"""

DEVICE_ONLINE_TIMEOUT_SECONDS = 30


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript(SCHEMA)
    user_columns = {
        row["name"] for row in db.execute("PRAGMA table_info(users)").fetchall()
    }
    if "name" not in user_columns:
        db.execute("ALTER TABLE users ADD COLUMN name TEXT NOT NULL DEFAULT ''")
    if "alerts_enabled" not in user_columns:
        db.execute(
            "ALTER TABLE users ADD COLUMN alerts_enabled INTEGER NOT NULL DEFAULT 1"
        )
    if "shake_alerts_enabled" not in user_columns:
        db.execute(
            "ALTER TABLE users ADD COLUMN shake_alerts_enabled INTEGER NOT NULL DEFAULT 1"
        )
    if "sensor_alert_cooldown_minutes" not in user_columns:
        db.execute(
            "ALTER TABLE users ADD COLUMN sensor_alert_cooldown_minutes "
            "INTEGER NOT NULL DEFAULT 5"
        )
    if "shake_alert_interval_seconds" not in user_columns:
        db.execute(
            "ALTER TABLE users ADD COLUMN shake_alert_interval_seconds "
            "INTEGER NOT NULL DEFAULT 10"
        )

    reading_columns = {
        row["name"] for row in db.execute("PRAGMA table_info(readings)").fetchall()
    }
    if "shake_active" not in reading_columns:
        db.execute(
            "ALTER TABLE readings ADD COLUMN shake_active INTEGER NOT NULL DEFAULT 0"
        )
    if "shake_duration_ms" not in reading_columns:
        db.execute(
            "ALTER TABLE readings ADD COLUMN shake_duration_ms INTEGER NOT NULL DEFAULT 0"
        )
    if "shake_incident_id" not in reading_columns:
        db.execute(
            "ALTER TABLE readings ADD COLUMN shake_incident_id TEXT NOT NULL DEFAULT ''"
        )
    for column, definition in (
        ("accel_x", "REAL"),
        ("accel_y", "REAL"),
        ("accel_z", "REAL"),
        ("gyro_x", "REAL"),
        ("gyro_y", "REAL"),
        ("gyro_z", "REAL"),
        ("max30102_ready", "INTEGER"),
        ("max30102_diagnostic", "TEXT"),
        ("max30102_sample_count", "INTEGER"),
        ("max30102_ir_average", "INTEGER"),
        ("max30102_hr_valid", "INTEGER"),
        ("max30102_spo2_valid", "INTEGER"),
        ("mpu6050_ready", "INTEGER"),
        ("oled_ready", "INTEGER"),
        ("payload_json", "TEXT NOT NULL DEFAULT '{}'"),
    ):
        if column not in reading_columns:
            db.execute(f"ALTER TABLE readings ADD COLUMN {column} {definition}")

    alert_columns = {
        row["name"]: row
        for row in db.execute("PRAGMA table_info(alerts)").fetchall()
    }
    if alert_columns.get("device_id") and alert_columns["device_id"]["notnull"]:
        db.execute("PRAGMA foreign_keys = OFF")
        try:
            db.execute("BEGIN")
            db.execute(
                "CREATE TABLE alerts_new ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
                "device_id INTEGER REFERENCES devices(id) ON DELETE SET NULL, "
                "alert_type TEXT NOT NULL, message TEXT NOT NULL, "
                "delivery_status TEXT NOT NULL, created_at TEXT NOT NULL)"
            )
            db.execute(
                "INSERT INTO alerts_new "
                "(id, user_id, device_id, alert_type, message, delivery_status, created_at) "
                "SELECT id, user_id, device_id, alert_type, message, delivery_status, created_at "
                "FROM alerts"
            )
            db.execute("DROP TABLE alerts")
            db.execute("ALTER TABLE alerts_new RENAME TO alerts")
            db.execute(
                "CREATE INDEX IF NOT EXISTS alerts_user_created "
                "ON alerts(user_id, created_at)"
            )
            db.commit()
        except sqlite3.Error:
            db.rollback()
            raise
        finally:
            db.execute("PRAGMA foreign_keys = ON")
    db.commit()


with app.app_context():
    init_db()


def csrf_value():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.context_processor
def inject_template_values():
    user = current_user()
    return {
        "csrf_token": csrf_value(),
        "user_email": session.get("email"),
        "user_name": user["name"] if user and user["name"] else session.get("email", ""),
    }


@app.before_request
def enforce_csrf():
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        if request.path == "/api/device/telemetry":
            return None
        supplied = request.headers.get("X-CSRF-Token") or request.form.get(
            "csrf_token", ""
        )
        if not secrets.compare_digest(supplied, session.get("csrf_token", "")):
            abort(400, description="The form expired. Refresh the page and try again.")
    return None


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def current_user():
    if "user_id" not in session:
        return None
    return get_db().execute(
        "SELECT id, email, name, heart_rate_low, heart_rate_high, spo2_low, "
        "alerts_enabled, shake_alerts_enabled, sensor_alert_cooldown_minutes, "
        "shake_alert_interval_seconds "
        "FROM users WHERE id = ?",
        (session["user_id"],),
    ).fetchone()


def esp32_api_base_url():
    lan_ip = ""
    try:
        candidates = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        candidates = []
    for candidate in candidates:
        address = candidate[4][0]
        parsed = ipaddress.ip_address(address)
        if parsed.is_private and not parsed.is_loopback and not parsed.is_link_local:
            lan_ip = address
            break

    if not lan_ip:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("192.0.2.1", 80))
            address = probe.getsockname()[0]
            parsed = ipaddress.ip_address(address)
            if parsed.is_private and not parsed.is_loopback and not parsed.is_link_local:
                lan_ip = address
        except OSError:
            pass
        finally:
            probe.close()

    if not lan_ip:
        lan_ip = "YOUR_COMPUTER_LAN_IP"
    port = request.environ.get("SERVER_PORT", "5000")
    scheme = "https" if request.is_secure else "http"
    return f"{scheme}://{lan_ip}:{port}"


@app.get("/")
def index():
    return redirect(url_for("dashboard" if "user_id" in session else "login"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not name or len(name) > 80:
            flash("Enter a name between 1 and 80 characters.", "error")
        elif len(email) > 254 or "@" not in email:
            flash("Enter a valid email address.", "error")
        elif len(password) < 10:
            flash("Use a password with at least 10 characters.", "error")
        else:
            try:
                db = get_db()
                cursor = db.execute(
                    "INSERT INTO users (name, email, password_hash, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (name, email, generate_password_hash(password), utc_now()),
                )
                db.commit()
            except sqlite3.IntegrityError:
                flash("An account with that email already exists.", "error")
            else:
                session.clear()
                session["user_id"] = cursor.lastrowid
                session["email"] = email
                session["name"] = name
                flash("Account created. Pair your ESP32 from Settings.", "success")
                return redirect(url_for("dashboard"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        row = get_db().execute(
            "SELECT id, name, email, password_hash FROM users WHERE email = ?", (email,)
        ).fetchone()
        if row is None or not check_password_hash(
            row["password_hash"], request.form.get("password", "")
        ):
            flash("Email or password is incorrect.", "error")
        else:
            session.clear()
            session["user_id"] = row["id"]
            session["email"] = row["email"]
            session["name"] = row["name"]
            return redirect(url_for("dashboard"))
    return render_template("login.html")


@app.post("/logout")
@login_required
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.get("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html", page="dashboard")


@app.get("/history")
@login_required
def history():
    return render_template("history.html", page="history")


@app.get("/alerts")
@login_required
def alerts_page():
    return render_template("alerts.html", page="alerts")


@app.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    db = get_db()
    user = current_user()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "save_alerts":
            try:
                low = int(request.form.get("heart_rate_low", ""))
                high = int(request.form.get("heart_rate_high", ""))
                spo2_low = int(request.form.get("spo2_low", ""))
                sensor_alert_cooldown = int(
                    request.form.get(
                        "sensor_alert_cooldown_minutes",
                        str(user["sensor_alert_cooldown_minutes"]),
                    )
                )
                shake_alert_interval = int(
                    request.form.get(
                        "shake_alert_interval_seconds",
                        str(user["shake_alert_interval_seconds"]),
                    )
                )
            except ValueError:
                flash("Enter whole numbers for all alert thresholds and timings.", "error")
            else:
                if not (
                    30 <= low < high <= 220
                    and 70 <= spo2_low <= 100
                    and 1 <= sensor_alert_cooldown <= 60
                    and 5 <= shake_alert_interval <= 60
                    and shake_alert_interval % 5 == 0
                ):
                    flash("Thresholds or timings are outside the allowed ranges.", "error")
                else:
                    name = request.form.get("name", "").strip()
                    if not name or len(name) > 80:
                        flash("Name must be between 1 and 80 characters.", "error")
                        return redirect(url_for("settings"))
                    alerts_enabled = 1 if request.form.get("alerts_enabled") else 0
                    shake_alerts_enabled = (
                        1 if request.form.get("shake_alerts_enabled") else 0
                    )
                    db.execute(
                        "UPDATE users SET name = ?, heart_rate_low = ?, "
                        "heart_rate_high = ?, spo2_low = ?, alerts_enabled = ?, "
                        "shake_alerts_enabled = ?, sensor_alert_cooldown_minutes = ?, "
                        "shake_alert_interval_seconds = ? "
                        "WHERE id = ?",
                        (
                            name,
                            low,
                            high,
                            spo2_low,
                            alerts_enabled,
                            shake_alerts_enabled,
                            sensor_alert_cooldown,
                            shake_alert_interval,
                            user["id"],
                        ),
                    )
                    db.commit()
                    session["name"] = name
                    flash("Alert settings saved.", "success")
                    return redirect(url_for("settings"))
        elif action == "add_device":
            name = request.form.get("device_name", "").strip()
            if not name or len(name) > 80:
                flash("Device name must be between 1 and 80 characters.", "error")
            else:
                token = secrets.token_urlsafe(32)
                db.execute(
                    "INSERT INTO devices (user_id, name, token_hash, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (user["id"], name, hashlib.sha256(token.encode()).hexdigest(), utc_now()),
                )
                db.commit()
                session["new_device_token"] = token
                flash("Device paired. Copy the token now; it is only shown once.", "success")
                return redirect(url_for("settings"))
        elif action == "regenerate_device_token":
            try:
                device_id = int(request.form.get("device_id", ""))
            except ValueError:
                abort(400, description="Invalid device identifier.")
            device = db.execute(
                "SELECT id, name FROM devices WHERE id = ? AND user_id = ?",
                (device_id, user["id"]),
            ).fetchone()
            if device is None:
                abort(404)
            token = secrets.token_urlsafe(32)
            db.execute(
                "UPDATE devices SET token_hash = ? WHERE id = ? AND user_id = ?",
                (
                    hashlib.sha256(token.encode()).hexdigest(),
                    device["id"],
                    user["id"],
                ),
            )
            db.commit()
            session["new_device_token"] = token
            session["new_device_name"] = device["name"]
            flash(
                "Device key regenerated. Update the ESP32 sketch; the old key is revoked.",
                "success",
            )
            return redirect(url_for("settings"))
        else:
            abort(400, description="Unknown settings action.")

    devices = db.execute(
        "SELECT id, name, last_seen, created_at FROM devices WHERE user_id = ? "
        "ORDER BY id DESC",
        (user["id"],),
    ).fetchall()
    new_device_token = session.pop("new_device_token", None)
    new_device_name = session.pop("new_device_name", None)
    return render_template(
        "settings.html",
        page="settings",
        user=user,
        devices=devices,
        new_device_token=new_device_token,
        new_device_name=new_device_name,
        esp32_api_base_url=esp32_api_base_url(),
    )


def send_alert_email(recipient, message, alert_type, heart_rate=None, spo2=None):
    host = os.environ.get("SMTP_HOST", "").strip()
    sender = os.environ.get("SMTP_FROM_EMAIL", "").strip()
    recipient = os.environ.get("SMTP_TO_EMAIL", "").strip() or recipient
    username = os.environ.get("SMTP_USERNAME", "")
    password = os.environ.get("SMTP_PASSWORD", "")
    if not (host and sender and recipient):
        return "not_configured"

    if bool(username) != bool(password):
        current_app.logger.error("SMTP_USERNAME and SMTP_PASSWORD must be configured together")
        return "failed"

    alert_labels = {
        "heart_rate_high": "High Heart Rate",
        "heart_rate_low": "Low Heart Rate",
        "spo2_low": "Low Oxygen Estimate",
        "manual": "Manual Alert",
    }
    if alert_type.startswith("shake_"):
        alert_label = "Sustained Shaking"
        subject_prefix = "URGENT MOVEMENT WARNING"
    else:
        alert_label = alert_labels.get(
            alert_type, alert_type.replace("_", " ").title()
        )
        subject_prefix = (
            "URGENT"
            if alert_type == "manual"
            else "URGENT HEALTH WARNING"
        )

    readings = [
        f"Heart rate: {heart_rate:.0f} BPM" if heart_rate is not None
        else "Heart rate: unavailable",
        f"Oxygen estimate (SpO2): {spo2:.0f}%" if spo2 is not None
        else "Oxygen estimate (SpO2): unavailable",
        "Respiratory rate: not measured by this device",
    ]
    email = EmailMessage()
    email["Subject"] = f"{subject_prefix}: Smart Guard AI - {alert_label}"
    email["From"] = sender
    email["To"] = recipient
    email.set_content(
        f"{subject_prefix}: Smart Guard AI\n"
        f"Alert type: {alert_label}\n\n"
        "Alert details:\n"
        f"{message}\n\n"
        "Latest available readings:\n"
        + "\n".join(f"- {reading}" for reading in readings)
        + "\n\n"
        "These sensor estimates are not a medical assessment. Smart Guard AI "
        "is a prototype and is not monitored by emergency services. "
        "For urgent situations, contact your local emergency service directly."
    )

    try:
        port = int(os.environ.get("SMTP_PORT", "587"))
        use_tls = os.environ.get("SMTP_USE_TLS", "true").strip().lower() == "true"
        implicit_tls = use_tls and port == 465
        smtp_class = smtplib.SMTP_SSL if implicit_tls else smtplib.SMTP
        smtp_options = {"timeout": 8}
        if implicit_tls:
            smtp_options["context"] = ssl.create_default_context()

        with smtp_class(host, port, **smtp_options) as server:
            if use_tls and not implicit_tls:
                server.ehlo()
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
            if username:
                server.login(username, password)
            refused_recipients = server.send_message(email)
            if refused_recipients:
                current_app.logger.error(
                    "SMTP server refused alert recipient(s): %s",
                    ", ".join(refused_recipients),
                )
                return "failed"
        return "sent"
    except (OSError, smtplib.SMTPException, ValueError):
        current_app.logger.exception("Email alert delivery failed")
        return "failed"


def create_alert(
    db,
    device,
    user,
    alert_type,
    message,
    now,
    cooldown_minutes=5,
    heart_rate=None,
    spo2=None,
):
    recent = db.execute(
        "SELECT id FROM alerts WHERE user_id = ? AND alert_type = ? "
        "AND created_at >= ? LIMIT 1",
        (user["id"], alert_type, _minutes_ago_iso(now, cooldown_minutes)),
    ).fetchone()
    if recent:
        return
    delivery_status = send_alert_email(
        user["email"], message, alert_type, heart_rate=heart_rate, spo2=spo2
    )
    db.execute(
        "INSERT INTO alerts (user_id, device_id, alert_type, message, "
        "delivery_status, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (user["id"], device["id"], alert_type, message, delivery_status, now),
    )


def _minutes_ago_iso(now, minutes):
    from datetime import timedelta

    return (datetime.fromisoformat(now) - timedelta(minutes=minutes)).isoformat(
        timespec="seconds"
    )


def record_device_disconnection(db, device, now):
    if not device["last_seen"]:
        return False
    last_seen = datetime.fromisoformat(device["last_seen"])
    now_datetime = datetime.fromisoformat(now)
    disconnected_at = last_seen + timedelta(seconds=DEVICE_ONLINE_TIMEOUT_SECONDS)
    if now_datetime < disconnected_at:
        return False

    latest_event = db.execute(
        "SELECT event_type, created_at FROM device_events "
        "WHERE device_id = ? ORDER BY created_at DESC, id DESC LIMIT 1",
        (device["id"],),
    ).fetchone()
    if latest_event and latest_event["event_type"] == "disconnected":
        return False

    db.execute(
        "INSERT INTO device_events (user_id, device_id, event_type, details, created_at) "
        "VALUES (?, ?, 'disconnected', ?, ?)",
        (
            device["user_id"],
            device["id"],
            f"No telemetry received for {DEVICE_ONLINE_TIMEOUT_SECONDS} seconds.",
            disconnected_at.isoformat(timespec="seconds"),
        ),
    )
    return True


def record_device_connection(db, device, now):
    record_device_disconnection(db, device, now)
    latest_event = db.execute(
        "SELECT event_type FROM device_events "
        "WHERE device_id = ? ORDER BY created_at DESC, id DESC LIMIT 1",
        (device["id"],),
    ).fetchone()
    if latest_event and latest_event["event_type"] == "connected":
        return
    db.execute(
        "INSERT INTO device_events (user_id, device_id, event_type, details, created_at) "
        "VALUES (?, ?, 'connected', ?, ?)",
        (device["user_id"], device["id"], "ESP32 telemetry received.", now),
    )


@app.post("/api/device/telemetry")
def receive_telemetry():
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        abort(401, description="Missing device token.")
    token_hash = hashlib.sha256(auth[7:].encode()).hexdigest()
    db = get_db()
    device = db.execute(
        "SELECT id, user_id, name, last_seen FROM devices WHERE token_hash = ?",
        (token_hash,),
    ).fetchone()
    if device is None:
        abort(401, description="Invalid device token.")

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        abort(400, description="Expected a JSON telemetry object.")
    event_id = payload.get("event_id")
    if not isinstance(event_id, str) or not (1 <= len(event_id) <= 100):
        abort(400, description="event_id must be a non-empty string.")
    try:
        shake_delta = int(payload.get("shake_delta", 0))
        shake_duration_ms = int(payload.get("shake_duration_ms", 0))
        heart_rate = payload.get("heart_rate")
        spo2 = payload.get("spo2")
        heart_rate = None if heart_rate is None else float(heart_rate)
        spo2 = None if spo2 is None else float(spo2)
        accel_values = [
            payload.get("accel_x"),
            payload.get("accel_y"),
            payload.get("accel_z"),
        ]
        accel_values = [
            None if value is None else float(value) for value in accel_values
        ]
        max30102_sample_count = payload.get("max30102_sample_count")
        max30102_ir_average = payload.get("max30102_ir_average")
        if max30102_sample_count is not None:
            max30102_sample_count = int(max30102_sample_count)
        if max30102_ir_average is not None:
            max30102_ir_average = int(max30102_ir_average)
        gyro_values = [
            payload.get("gyro_x"),
            payload.get("gyro_y"),
            payload.get("gyro_z"),
        ]
        gyro_values = [
            None if value is None else float(value) for value in gyro_values
        ]
    except (TypeError, ValueError):
        abort(400, description="Invalid sensor values.")
    if any(value is not None for value in accel_values) and any(
        value is None for value in accel_values
    ):
        abort(400, description="Provide all three accelerometer axis values.")
    if any(value is not None for value in gyro_values) and any(
        value is None for value in gyro_values
    ):
        abort(400, description="Provide all three gyroscope axis values.")
    sensor_status = {
        "max30102_ready": payload.get("max30102_ready"),
        "mpu6050_ready": payload.get("mpu6050_ready"),
        "oled_ready": payload.get("oled_ready"),
    }
    max30102_diagnostic = payload.get("max30102_diagnostic")
    if max30102_diagnostic is not None and (
        not isinstance(max30102_diagnostic, str)
        or max30102_diagnostic
        not in {
            "sensor_not_detected",
            "sample_timeout",
            "no_finger",
            "invalid_result",
            "heart_rate_only",
            "spo2_only",
            "ok",
        }
    ):
        abort(400, description="Invalid MAX30102 diagnostic status.")
    if (
        max30102_sample_count is not None
        and not 0 <= max30102_sample_count <= 100
    ):
        abort(400, description="MAX30102 sample count must be between 0 and 100.")
    if max30102_ir_average is not None and not 0 <= max30102_ir_average <= 1_000_000:
        abort(400, description="MAX30102 average IR value is outside the allowed range.")
    algorithm_status = {
        "max30102_hr_valid": payload.get("max30102_hr_valid"),
        "max30102_spo2_valid": payload.get("max30102_spo2_valid"),
    }
    if any(
        value is not None and not isinstance(value, bool)
        for value in algorithm_status.values()
    ):
        abort(400, description="MAX30102 algorithm validity fields must be booleans.")
    if any(
        value is not None and not isinstance(value, bool)
        for value in sensor_status.values()
    ):
        abort(400, description="Sensor readiness fields must be booleans.")
    shake_active = payload.get("shake_active", False)
    shake_incident_id = payload.get("shake_incident_id", "")
    if not isinstance(shake_active, bool):
        abort(400, description="shake_active must be a boolean.")
    if not 0 <= shake_duration_ms <= 3_600_000:
        abort(400, description="shake_duration_ms must be between 0 and 3600000.")
    if (
        not isinstance(shake_incident_id, str)
        or len(shake_incident_id) > 80
        or (shake_active and not shake_incident_id)
    ):
        abort(400, description="Invalid shake_incident_id.")
    if not 0 <= shake_delta <= 100:
        abort(400, description="shake_delta must be between 0 and 100.")
    if heart_rate is not None and not 30 <= heart_rate <= 220:
        abort(400, description="heart_rate must be between 30 and 220.")
    if spo2 is not None and not 70 <= spo2 <= 100:
        abort(400, description="spo2 must be between 70 and 100.")
    numeric_values = [heart_rate, spo2, *accel_values, *gyro_values]
    if any(value is not None and not math.isfinite(value) for value in numeric_values):
        abort(400, description="Sensor values must be finite numbers.")
    if any(value is not None and abs(value) > 80 for value in accel_values):
        abort(400, description="Accelerometer values must be within +/-80 m/s^2.")
    if any(value is not None and abs(value) > 40 for value in gyro_values):
        abort(400, description="Gyroscope values must be within +/-40 rad/s.")

    now = utc_now()
    record_device_connection(db, device, now)
    saved_payload = {
        "event_id": event_id,
        "heart_rate": heart_rate,
        "spo2": spo2,
        "shake_delta": shake_delta,
        "shake_active": shake_active,
        "shake_duration_ms": shake_duration_ms,
        "shake_incident_id": shake_incident_id,
        "max30102_diagnostic": max30102_diagnostic,
        "max30102_sample_count": max30102_sample_count,
        "max30102_ir_average": max30102_ir_average,
        **algorithm_status,
        "accel_x": accel_values[0],
        "accel_y": accel_values[1],
        "accel_z": accel_values[2],
        "gyro_x": gyro_values[0],
        "gyro_y": gyro_values[1],
        "gyro_z": gyro_values[2],
        **sensor_status,
    }
    try:
        db.execute(
            "INSERT INTO readings (event_id, user_id, device_id, heart_rate, spo2, "
            "shake_delta, shake_active, shake_duration_ms, shake_incident_id, "
            "accel_x, accel_y, accel_z, gyro_x, gyro_y, gyro_z, "
            "max30102_ready, max30102_diagnostic, max30102_sample_count, "
            "max30102_ir_average, max30102_hr_valid, max30102_spo2_valid, "
            "mpu6050_ready, oled_ready, "
            "payload_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                event_id,
                device["user_id"],
                device["id"],
                heart_rate,
                spo2,
                shake_delta,
                int(shake_active),
                shake_duration_ms,
                shake_incident_id,
                *accel_values,
                *gyro_values,
                None
                if sensor_status["max30102_ready"] is None
                else int(sensor_status["max30102_ready"]),
                max30102_diagnostic,
                max30102_sample_count,
                max30102_ir_average,
                None
                if algorithm_status["max30102_hr_valid"] is None
                else int(algorithm_status["max30102_hr_valid"]),
                None
                if algorithm_status["max30102_spo2_valid"] is None
                else int(algorithm_status["max30102_spo2_valid"]),
                None
                if sensor_status["mpu6050_ready"] is None
                else int(sensor_status["mpu6050_ready"]),
                None
                if sensor_status["oled_ready"] is None
                else int(sensor_status["oled_ready"]),
                json.dumps(saved_payload, separators=(",", ":"), allow_nan=False),
                now,
            ),
        )
    except sqlite3.IntegrityError:
        return jsonify({"ok": True, "duplicate": True})

    db.execute("UPDATE devices SET last_seen = ? WHERE id = ?", (now, device["id"]))
    user = db.execute(
        "SELECT id, email, name, heart_rate_low, heart_rate_high, spo2_low, "
        "alerts_enabled, shake_alerts_enabled, sensor_alert_cooldown_minutes, "
        "shake_alert_interval_seconds "
        "FROM users WHERE id = ?",
        (device["user_id"],),
    ).fetchone()
    if user["alerts_enabled"] and heart_rate is not None and heart_rate > user["heart_rate_high"]:
        create_alert(
            db,
            device,
            user,
            "heart_rate_high",
            f"{device['name']}: heart rate reading {heart_rate:.0f} BPM is above your configured threshold.",
            now,
            user["sensor_alert_cooldown_minutes"],
            heart_rate,
            spo2,
        )
    elif user["alerts_enabled"] and heart_rate is not None and heart_rate < user["heart_rate_low"]:
        create_alert(
            db,
            device,
            user,
            "heart_rate_low",
            f"{device['name']}: heart rate reading {heart_rate:.0f} BPM is below your configured threshold.",
            now,
            user["sensor_alert_cooldown_minutes"],
            heart_rate,
            spo2,
        )
    if user["alerts_enabled"] and spo2 is not None and spo2 < user["spo2_low"]:
        create_alert(
            db,
            device,
            user,
            "spo2_low",
            f"{device['name']}: oxygen estimate {spo2:.0f}% is below your configured threshold.",
            now,
            user["sensor_alert_cooldown_minutes"],
            heart_rate=heart_rate,
            spo2=spo2,
        )
    if user["shake_alerts_enabled"] and shake_active:
        alert_interval_ms = user["shake_alert_interval_seconds"] * 1000
        notification_number = (
            min(shake_duration_ms // alert_interval_ms, 3)
            if shake_duration_ms >= alert_interval_ms
            else 0
        )
        incident_key = hashlib.sha256(shake_incident_id.encode()).hexdigest()[:16]
        if notification_number:
            alert_type = f"shake_{incident_key}_{notification_number}"
            already_notified = db.execute(
                "SELECT id FROM alerts WHERE user_id = ? AND alert_type = ? LIMIT 1",
                (user["id"], alert_type),
            ).fetchone()
            if not already_notified:
                create_alert(
                    db,
                    device,
                    user,
                    alert_type,
                    f"{device['name']}: continuous shaking has been detected for "
                    f"at least {notification_number * user['shake_alert_interval_seconds']} seconds "
                    f"(email {notification_number} of 3).",
                    now,
                    heart_rate=heart_rate,
                    spo2=spo2,
                )
    db.commit()
    return jsonify({"ok": True, "duplicate": False})


@app.post("/api/raise-alert")
@login_required
def raise_alert():
    db = get_db()
    user = current_user()
    recent = db.execute(
        "SELECT id, created_at FROM alerts WHERE user_id = ? AND alert_type = 'manual' "
        "ORDER BY created_at DESC LIMIT 1",
        (user["id"],),
    ).fetchone()
    now = utc_now()
    if recent and datetime.fromisoformat(recent["created_at"]) > datetime.now(
        timezone.utc
    ).replace(microsecond=0) - timedelta(minutes=1):
        return jsonify({"error": "Please wait a minute before raising another alert."}), 429

    message = (
        f"{user['name'] or user['email']} raised a manual alert from Smart Guard AI. "
        "Please check in with them."
    )
    latest = db.execute(
        "SELECT heart_rate, spo2 FROM readings WHERE user_id = ? "
        "ORDER BY created_at DESC, id DESC LIMIT 1",
        (user["id"],),
    ).fetchone()
    delivery_status = send_alert_email(
        user["email"],
        message,
        "manual",
        heart_rate=latest["heart_rate"] if latest else None,
        spo2=latest["spo2"] if latest else None,
    )
    db.execute(
        "INSERT INTO alerts (user_id, device_id, alert_type, message, "
        "delivery_status, created_at) VALUES (?, NULL, 'manual', ?, ?, ?)",
        (user["id"], message, delivery_status, now),
    )
    db.commit()
    if delivery_status == "sent":
        result_message = "Alert saved and email sent to the configured alert recipient."
    elif delivery_status == "not_configured":
        result_message = (
            "Alert saved, but no email was sent because SMTP is not configured. "
            "Configure SMTP on the server to enable email alerts."
        )
    else:
        result_message = (
            "Alert saved, but email delivery failed. Check the server's SMTP "
            "settings and logs."
        )
    return jsonify(
        {
            "ok": True,
            "delivery_status": delivery_status,
            "message": result_message,
        }
    )


@app.get("/api/summary")
@login_required
def api_summary():
    db = get_db()
    user = current_user()
    user_id = user["id"]
    now = utc_now()
    devices = db.execute(
        "SELECT id, user_id, last_seen FROM devices WHERE user_id = ?", (user_id,)
    ).fetchall()
    new_disconnect = False
    for device_row in devices:
        new_disconnect = (
            record_device_disconnection(db, device_row, now) or new_disconnect
        )
    if new_disconnect:
        db.commit()
    since = _minutes_ago_iso(utc_now(), 24 * 60)
    latest = db.execute(
        "SELECT r.heart_rate, r.spo2, r.shake_delta, r.shake_active, "
        "r.shake_duration_ms, r.shake_incident_id, "
        "r.accel_x, r.accel_y, r.accel_z, r.gyro_x, r.gyro_y, r.gyro_z, "
        "r.max30102_ready, r.max30102_diagnostic, r.max30102_sample_count, "
        "r.max30102_ir_average, r.max30102_hr_valid, r.max30102_spo2_valid, "
        "r.mpu6050_ready, r.oled_ready, r.created_at, "
        "d.name AS device_name "
        "FROM readings r JOIN devices d ON d.id = r.device_id "
        "WHERE r.user_id = ? ORDER BY r.created_at DESC, r.id DESC LIMIT 1",
        (user_id,),
    ).fetchone()
    latest_data = dict(latest) if latest else None
    if latest_data:
        for field in (
            "max30102_ready",
            "max30102_hr_valid",
            "max30102_spo2_valid",
            "mpu6050_ready",
            "oled_ready",
        ):
            if latest_data[field] is not None:
                latest_data[field] = bool(latest_data[field])
    totals = db.execute(
        "SELECT COALESCE(SUM(shake_delta), 0) AS shakes, COUNT(*) AS readings "
        "FROM readings WHERE user_id = ? AND created_at >= ?",
        (user_id, since),
    ).fetchone()
    week_since = _minutes_ago_iso(utc_now(), 7 * 24 * 60)
    weekly_totals = db.execute(
        "SELECT COALESCE(SUM(shake_delta), 0) AS shakes, COUNT(*) AS readings "
        "FROM readings WHERE user_id = ? AND created_at >= ?",
        (user_id, week_since),
    ).fetchone()
    activity = db.execute(
        "SELECT substr(created_at, 1, 10) AS day, "
        "COALESCE(SUM(shake_delta), 0) AS shakes, COUNT(*) AS readings "
        "FROM readings WHERE user_id = ? AND created_at >= ? "
        "GROUP BY substr(created_at, 1, 10) ORDER BY day",
        (user_id, week_since),
    ).fetchall()
    alerts = db.execute(
        "SELECT alert_type, message, delivery_status, created_at FROM alerts "
        "WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT 8",
        (user_id,),
    ).fetchall()
    device = db.execute(
        "SELECT id, name, last_seen FROM devices WHERE user_id = ? "
        "ORDER BY last_seen DESC LIMIT 1",
        (user_id,),
    ).fetchone()
    device_data = dict(device) if device else None
    if device_data:
        last_seen = device_data["last_seen"]
        device_data["online"] = bool(
            last_seen
            and datetime.fromisoformat(now) - datetime.fromisoformat(last_seen)
            < timedelta(seconds=DEVICE_ONLINE_TIMEOUT_SECONDS)
        )
    return jsonify(
        {
            "latest": latest_data,
            "shakes_24h": totals["shakes"],
            "readings_24h": totals["readings"],
            "shakes_7d": weekly_totals["shakes"],
            "readings_7d": weekly_totals["readings"],
            "activity_7d": [dict(row) for row in activity],
            "shake_alerts_enabled": bool(
                get_db().execute(
                    "SELECT shake_alerts_enabled FROM users WHERE id = ?",
                    (user_id,),
                ).fetchone()["shake_alerts_enabled"]
            ),
            "heart_rate_low": user["heart_rate_low"],
            "heart_rate_high": user["heart_rate_high"],
            "sensor_alert_cooldown_minutes": user["sensor_alert_cooldown_minutes"],
            "shake_alert_interval_seconds": user["shake_alert_interval_seconds"],
            "device": device_data,
            "alerts": [dict(row) for row in alerts],
        }
    )


@app.get("/api/alerts")
@login_required
def api_alerts():
    try:
        limit = int(request.args.get("limit", "100"))
    except ValueError:
        abort(400, description="limit must be a number.")
    limit = min(max(limit, 1), 200)
    rows = get_db().execute(
        "SELECT a.alert_type, a.message, a.delivery_status, a.created_at, "
        "COALESCE(d.name, 'Manual alert') AS source "
        "FROM alerts a LEFT JOIN devices d ON d.id = a.device_id "
        "WHERE a.user_id = ? ORDER BY a.created_at DESC LIMIT ?",
        (session["user_id"], limit),
    ).fetchall()
    return jsonify({"alerts": [dict(row) for row in rows]})


@app.get("/api/history")
@login_required
def api_history():
    try:
        days = int(request.args.get("days", "7"))
    except ValueError:
        abort(400, description="days must be a number.")
    days = min(max(days, 1), 30)
    since = _minutes_ago_iso(utc_now(), days * 24 * 60)
    db = get_db()
    now = utc_now()
    devices = db.execute(
        "SELECT id, user_id, last_seen FROM devices WHERE user_id = ?",
        (session["user_id"],),
    ).fetchall()
    new_disconnect = False
    for device_row in devices:
        new_disconnect = (
            record_device_disconnection(db, device_row, now) or new_disconnect
        )
    if new_disconnect:
        db.commit()
    rows = db.execute(
        "SELECT event_id, heart_rate, spo2, shake_delta, shake_active, "
        "shake_duration_ms, accel_x, accel_y, accel_z, gyro_x, gyro_y, gyro_z, "
        "max30102_ready, max30102_diagnostic, max30102_sample_count, "
        "max30102_ir_average, max30102_hr_valid, max30102_spo2_valid, "
        "mpu6050_ready, oled_ready, payload_json, created_at FROM readings "
        "WHERE user_id = ? AND created_at >= ? ORDER BY created_at DESC LIMIT 1000",
        (session["user_id"], since),
    ).fetchall()
    device_events = db.execute(
        "SELECT e.event_type, e.details, e.created_at, d.name AS device_name "
        "FROM device_events e JOIN devices d ON d.id = e.device_id "
        "WHERE e.user_id = ? AND e.created_at >= ? "
        "ORDER BY e.created_at DESC, e.id DESC LIMIT 200",
        (session["user_id"], since),
    ).fetchall()
    return jsonify(
        {
            "days": days,
            "readings": [dict(row) for row in reversed(rows)],
            "device_events": [dict(row) for row in reversed(device_events)],
        }
    )


@app.errorhandler(400)
@app.errorhandler(401)
def handle_api_error(error):
    if request.path.startswith("/api/"):
        return jsonify({"error": error.description}), error.code
    return render_template(
        "error.html", page_title=f"{error.code} error", error_message=error.description
    ), error.code


if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG", "").lower() == "true",
    )
