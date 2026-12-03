# Smart Guard AI

A learning prototype for an ESP32 smartwatch-style project. It includes a Flask
website, SQLite accounts and telemetry storage, a live dashboard, history graphs,
shake-event totals, an animated 3D-style watch display, profile names, manual
contact alerts, configurable sensor-alert rules, alert history, optional email
alerts through SMTP, separate Overview/History/Alerts/Settings pages, a
threshold-based animated heart-rate range display, live MAX30102 and MPU6050
monitor panels, a heart-rate liquid animation, OLED value preview, telemetry
payload history, device connection history, and Arduino firmware.

> **Safety:** this is not a medical device. MAX30102 readings are estimates that
> may be inaccurate. Do not use this project for diagnosis, treatment, or
> emergency decisions. The shake detector counts movement events; it does not
> diagnose tremors or other conditions.

## Hardware

- ESP32 development board
- MAX30102 pulse-oximeter sensor breakout
- MPU6050 accelerometer/gyroscope
- SSD1306 128×64 I²C OLED
- Jumper wires and a suitable power source

Wire all modules to the ESP32's 3.3V logic, GND, SDA GPIO 21, and SCL GPIO 22.
Check the pinout of each breakout before powering it. Some boards need a
different I²C address or separate power wiring. The firmware scans the I²C bus
at startup; the expected addresses are usually `0x57` (MAX30102), `0x68` or
`0x69` (MPU6050), and `0x3C` (OLED).

## Run the website

Python 3.10+ is recommended.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -r requirements.txt
$env:SECRET_KEY = (py -c "import secrets; print(secrets.token_hex(32))")
$env:HOST = "0.0.0.0"
py app.py
```

Open `http://127.0.0.1:5000` in a browser and create an account with your name.
The dashboard's **Raise an alert** button asks for confirmation, then records an
alert and attempts to email the configured alert recipient (or the account email
if no fixed recipient is configured) when SMTP is configured. It does not
contact emergency services. Sensor-triggered alerts can
be turned on or off in Settings. The SQLite
database is created at `instance/smartwatch.sqlite3`. To let the ESP32 connect,
copy the ESP32 API base URL from Settings. Allow the website's TCP port through
the computer firewall for your private network only. Do not expose this
development server directly to the public internet.

The app binds to `0.0.0.0` by default so an ESP32 on the same private network can
reach it. Use the API base URL shown on the Settings page rather than
`localhost`. For any internet-facing deployment, use HTTPS behind a
production WSGI server and set `COOKIE_SECURE=true`; do not send the device token
over an untrusted network.

## Pair and configure the ESP32

1. Sign in, open **Settings**, and copy the displayed **ESP32 API base URL**.
   The website stores device keys as hashes, so a key cannot be displayed again:
   generate a device or use **New key** for an existing device. Copy that key
   immediately; it is displayed once and regenerating it revokes the old key.
2. Open `firmware/esp32_smartwatch.ino` in Arduino IDE.
3. Install these Arduino libraries using Library Manager:
   - SparkFun MAX3010x Pulse and Proximity Sensor Library
   - Adafruit MPU6050
   - Adafruit Unified Sensor
   - Adafruit SSD1306
   - Adafruit GFX Library
   - ArduinoJson (version 6 or later)
4. Enter the four configuration values at the top of the sketch:
   - `WIFI_SSID`: your Wi-Fi network name.
   - `WIFI_PASSWORD`: that network's password.
   - `API_BASE_URL`: paste the URL shown in Settings (not `localhost` or
     `127.0.0.1`).
   - `DEVICE_TOKEN`: paste the one-time device key shown in Settings. If it was
     lost or exposed, generate a new key and use the replacement.
5. Select your ESP32 board and upload the sketch. Open Serial Monitor at 115200
   baud to inspect connection and sensor status. The Wi-Fi network must support
   2.4 GHz; the ESP32 cannot connect to a 5 GHz-only network.

The API URL uses the server's selected LAN IPv4 address and the port serving the
website. Keep the computer and ESP32 on the same trusted Wi-Fi/LAN. If Windows
Firewall prompts, allow the Python app on the trusted network profile and limit
the rule to the local network. If the detected address belongs to a VPN or
another adapter, use the computer's actual Wi-Fi IPv4 address followed by the
same port instead.

The MAX30102, MPU6050, and OLED are optional at runtime. If they are not found,
the sketch still connects and sends telemetry with null heart-rate/oxygen
values and zero shake events. The Arduino libraries are still needed to compile
the sketch. A negative HTTP result such as `-1` means the ESP32 could not reach
the server; check the URL, Wi-Fi/subnet, server port, and firewall. HTTP 401
means the device key was rejected; HTTP 404 usually means the URL or port is
incorrect.

The ESP32 samples the optical sensor, uses the MAX3010x library's
`maxim_heart_rate_and_oxygen_saturation` algorithm, and sends readings every
five seconds. It requires the average IR level in the sample window to exceed a
finger-presence threshold, accepts only the algorithm's valid results within
the configured plausible ranges, and applies a median filter over up to the
three latest valid windows to reduce one-off spikes. Invalid samples are sent
as `null`, not as a repeated stale value. Filtering can reduce noise but does
not make the sensor medically accurate; wear position, motion, skin contact,
lighting, and the breakout board affect readings. Validate against a suitable
reference device under controlled conditions.

Telemetry retries preserve the exact event ID and payload until the server
acknowledges them, preventing duplicate shake counts and mismatched retried
readings. MPU6050 movement bursts over the configured acceleration threshold
are counted as shake events. This threshold is a prototype setting and will
need tuning for the enclosure, wear position, and intended activity.

By default, the MPU6050 sustained-shake warning starts after 10 seconds above
the motion threshold, allowing gaps up to 0.5 seconds between samples. In
Settings, the first warning/email interval can be set from 5 to 60 seconds in
5-second steps. If movement continues, the server sends at most three emails,
one at each configured interval. The dashboard shows a red animated warning
while fresh device data says the shake is still active; **Stop red alert**
dismisses that incident's warning in the current browser. Turn off
**Sustained-shake alert** in Settings to suppress both the red warning and shake
emails. Movement detection can confuse other vigorous activity for shaking and
is not an emergency detector.

## Email alerts

Copy `.env.example` to `.env` in the project root and fill in
`SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM_EMAIL`, `SMTP_USERNAME`, and
`SMTP_PASSWORD`. Set `SMTP_TO_EMAIL` if alerts should always go to a specific
recipient; otherwise they go to the account's registration email. The
application loads `.env` when it starts; restart the server after changing it.
The `.env` file is ignored by Git. TLS via STARTTLS is
enabled by default on port 587; with `SMTP_USE_TLS=true`, port 465 uses implicit
TLS. Set `SMTP_USE_TLS=false` only when your SMTP server explicitly requires an
unencrypted connection (not recommended). Alerts are saved in alert
history if email delivery is not configured or fails. The sensor-email cooldown
can be set to 1–60 minutes per alert type in Settings (default: 5 minutes);
manual alerts have a one-minute cooldown. Keep SMTP credentials server-side and
never put them in the browser or ESP32 sketch. Use your own provider-issued
credentials; if a real SMTP password was previously committed or shared, revoke
it and create a replacement.
Emails use an urgent warning subject and include the alert type and details in
the message body. Health threshold emails use an `URGENT HEALTH WARNING` subject
and include the latest available heart-rate and oxygen estimates. Respiratory
rate is identified as unavailable because this device does not measure it.
These are prototype warnings, not confirmed emergencies or medical assessments.

For Gmail, use `smtp.gmail.com`, port `587`, your full Gmail address as the
username/from address, and a Google App Password (not your normal account
password). Paste the App Password without its display spaces into `.env`.
Alternatively, in PowerShell, set the values before starting Flask:

```powershell
$env:SMTP_HOST = "smtp.gmail.com"
$env:SMTP_PORT = "587"
$env:SMTP_USERNAME = "your-email@gmail.com"
$env:SMTP_PASSWORD = "your-google-app-password"
$env:SMTP_FROM_EMAIL = "your-email@gmail.com"
$env:SMTP_TO_EMAIL = "recipient@example.com"
$env:SMTP_USE_TLS = "true"
py app.py
```

Other email providers have different SMTP hostnames, ports, and authentication
requirements; use the settings documented by your provider.
Manual alerts have a one-minute cooldown. A successful record does not mean a
person has received or acknowledged the email. Email delivery is not an
emergency notification service.

## Data and privacy

Passwords are stored as salted hashes. Device tokens are stored as SHA-256
hashes. Sensor readings, shake-event counts, configured thresholds, and alert
delivery status are stored in the local SQLite database. This prototype does not
include password reset, email verification, account deletion, or encrypted
database storage; do not use it to store sensitive health data.
Accepted telemetry payloads are saved with each sample so the History page can
show the sensor values the server received. Device connection events are inferred
from telemetry and a 30-second timeout; their timestamps are estimates, not
hardware-level Wi-Fi disconnect reports.

## API for the device

`POST /api/device/telemetry` expects a JSON body and an authorization header:

```json
{
  "event_id": "boot-id-sequence",
  "heart_rate": 72,
  "spo2": 98,
  "shake_delta": 1,
  "shake_active": true,
  "shake_duration_ms": 12000,
  "shake_incident_id": "boot-id-shake-1",
  "accel_x": 0.12,
  "accel_y": -0.34,
  "accel_z": 9.81,
  "gyro_x": 0.012,
  "gyro_y": -0.034,
  "gyro_z": 0.098,
  "max30102_ready": true,
  "mpu6050_ready": true,
  "oled_ready": true
}
```

Acceleration is measured in m/s² and gyroscope rotation in rad/s. Use `null` for
unavailable sensor readings and provide each available set of three axes
together. The device token must be sent as
`Authorization: Bearer <device-token>`. `event_id` is an idempotency key, so the
ESP32 retries a failed request without double-counting movement events.
