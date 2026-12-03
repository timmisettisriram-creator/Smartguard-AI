/*
  Smart Guard AI ESP32 prototype

  Required Arduino libraries:
    - SparkFun MAX3010x Pulse and Proximity Sensor Library
    - Adafruit MPU6050
    - Adafruit Unified Sensor
    - Adafruit SSD1306
    - Adafruit GFX Library
    - ArduinoJson

  Wiring (ESP32 default I2C pins):
    ESP32 3V3 -> MAX30102 VIN, MPU6050 VIN, OLED VCC
    ESP32 GND -> all GND pins
    ESP32 GPIO 21 (SDA) -> all SDA pins
    ESP32 GPIO 22 (SCL) -> all SCL pins

  Use a MAX30102 breakout that supports 3.3V logic. Never connect I2C
  sensor boards to 5V logic. This is a learning prototype, not a medical device.
*/

#include <Adafruit_GFX.h>
#include <Adafruit_MPU6050.h>
#include <Adafruit_SSD1306.h>
#include <ArduinoJson.h>
#include <HTTPClient.h>
#include <MAX30105.h>
#include <WiFi.h>
#include <Wire.h>
#include <math.h>
#include <spo2_algorithm.h>

// Fill these locally. Do not share or publish real Wi-Fi credentials or keys.
const char *WIFI_SSID = "YOUR_WIFI_NAME";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
// Copy the complete URL from Smart Guard AI > Settings (never localhost).
const char *API_BASE_URL = "http://YOUR_COMPUTER_LAN_IP:5000";
// Generate/copy a device key in Smart Guard AI > Settings.
const char *DEVICE_TOKEN = "PASTE_DEVICE_KEY_HERE";

constexpr uint8_t SDA_PIN = 21;
constexpr uint8_t SCL_PIN = 22;
constexpr uint8_t OLED_ADDRESS = 0x3C;
constexpr uint16_t OLED_WIDTH = 128;
constexpr uint16_t OLED_HEIGHT = 64;
constexpr size_t PPG_BUFFER_SIZE = 100;
constexpr uint32_t TELEMETRY_INTERVAL_MS = 5000;
constexpr uint32_t ACCEL_INTERVAL_MS = 20;
constexpr float SHAKE_THRESHOLD_MS2 = 2.8f;
constexpr float SHAKE_RESET_MS2 = 1.2f;
constexpr uint32_t SHAKE_GAP_TOLERANCE_MS = 500;

MAX30105 particleSensor;
Adafruit_MPU6050 mpu;
Adafruit_SSD1306 display(OLED_WIDTH, OLED_HEIGHT, &Wire, -1);
uint32_t irBuffer[PPG_BUFFER_SIZE];
uint32_t redBuffer[PPG_BUFFER_SIZE];
int32_t heartRateSamples[3] = {0, 0, 0};
int32_t oxygenSamples[3] = {0, 0, 0};
uint8_t heartRateSampleCount = 0;
uint8_t oxygenSampleCount = 0;
uint8_t heartRateSampleIndex = 0;
uint8_t oxygenSampleIndex = 0;

bool maxReady = false;
bool mpuReady = false;
bool oledReady = false;
bool shakeLatched = false;
bool shakeInProgress = false;
uint32_t shakeTotal = 0;
uint32_t pendingShakeDelta = 0;
uint32_t eventShakeDelta = 0;
uint32_t lastShakeAt = 0;
uint32_t shakeStartedAt = 0;
uint32_t lastAboveThresholdAt = 0;
uint32_t shakeIncidentSequence = 0;
uint32_t lastAccelAt = 0;
uint32_t lastTelemetryAt = 0;
uint32_t eventSequence = 0;
uint32_t bootId = 0;
bool eventPrepared = false;
String preparedBody;
int32_t heartRate = 0;
int32_t oxygenEstimate = 0;
bool heartRateValid = false;
bool oxygenValid = false;
uint16_t max30102Collected = 0;
uint32_t max30102IrAverage = 0;
bool max30102HeartRateAlgorithmValid = false;
bool max30102OxygenAlgorithmValid = false;
String max30102Diagnostic = "starting";
bool accelerometerValid = false;
float accelerationX = 0;
float accelerationY = 0;
float accelerationZ = 0;
float rotationX = 0;
float rotationY = 0;
float rotationZ = 0;
String deviceStatus = "Starting";
String shakeIncidentId;

int32_t medianRecent(const int32_t *samples, uint8_t count) {
  int32_t sorted[3] = {samples[0], samples[1], samples[2]};
  for (uint8_t i = 0; i < count; i++) {
    for (uint8_t j = i + 1; j < count; j++) {
      if (sorted[j] < sorted[i]) {
        const int32_t value = sorted[i];
        sorted[i] = sorted[j];
        sorted[j] = value;
      }
    }
  }
  return sorted[count / 2];
}

void updateDisplay() {
  if (!oledReady) return;
  display.clearDisplay();
  display.setTextColor(SSD1306_WHITE);
  display.setTextSize(1);
  display.setCursor(0, 0);
  display.println(F("Smart Guard AI"));
  display.fillCircle(113, 4, 3, SSD1306_WHITE);
  display.fillCircle(119, 4, 3, SSD1306_WHITE);
  display.fillTriangle(110, 5, 122, 5, 116, 11, SSD1306_WHITE);
  display.drawLine(0, 11, 127, 11, SSD1306_WHITE);
  display.setCursor(0, 16);
  display.print(F("HR: "));
  if (heartRateValid) {
    display.print(heartRate);
    display.println(F(" BPM"));
  } else {
    display.println(F("-- BPM"));
  }
  display.setCursor(0, 27);
  display.print(F("SpO2: "));
  if (oxygenValid) {
    display.print(oxygenEstimate);
    display.println(F("%"));
  } else {
    display.println(F("--%"));
  }
  display.setCursor(0, 38);
  display.print(F("MPU: "));
  if (accelerometerValid) {
    display.printf("%.1f %.1f %.1f", accelerationX, accelerationY, accelerationZ);
  } else {
    display.print(F("-- -- --"));
  }
  display.setCursor(0, 46);
  display.printf("Move: %lu", static_cast<unsigned long>(shakeTotal));
  display.setCursor(0, 55);
  display.print(F("Link: "));
  display.print(deviceStatus);
  display.display();
}

bool readPulseOx() {
  if (!maxReady) {
    heartRateValid = false;
    oxygenValid = false;
    max30102Collected = 0;
    max30102IrAverage = 0;
    max30102Diagnostic = "sensor_not_detected";
    Serial.println(F("MAX30102: not detected on I2C."));
    return false;
  }
  size_t collected = 0;
  max30102Collected = 0;
  uint64_t irTotal = 0;
  max30102HeartRateAlgorithmValid = false;
  max30102OxygenAlgorithmValid = false;
  max30102Diagnostic = "sample_timeout";
  const uint32_t deadline = millis() + 6000;
  while (collected < PPG_BUFFER_SIZE && static_cast<int32_t>(deadline - millis()) > 0) {
    detectShake();
    particleSensor.check();
    while (particleSensor.available() && collected < PPG_BUFFER_SIZE) {
      const uint32_t ir = particleSensor.getIR();
      const uint32_t red = particleSensor.getRed();
      irBuffer[collected] = ir;
      redBuffer[collected] = red;
      irTotal += ir;
      particleSensor.nextSample();
      collected++;
      max30102Collected = collected;
    }
    delay(1);
  }
  max30102IrAverage = collected ? irTotal / collected : 0;
  if (collected != PPG_BUFFER_SIZE) {
    heartRateValid = false;
    oxygenValid = false;
    heartRateSampleCount = 0;
    oxygenSampleCount = 0;
    max30102Diagnostic = "sample_timeout";
    Serial.printf(
      "MAX30102: collected %u/%u samples in 6000 ms; IR average=%lu.\n",
      static_cast<unsigned>(max30102Collected),
      static_cast<unsigned>(PPG_BUFFER_SIZE),
      static_cast<unsigned long>(max30102IrAverage)
    );
    return false;
  }

  int8_t validHeartRate = 0;
  int8_t validOxygen = 0;
  int32_t calculatedHeartRate = 0;
  int32_t calculatedOxygen = 0;
  maxim_heart_rate_and_oxygen_saturation(
    irBuffer, PPG_BUFFER_SIZE, redBuffer, &calculatedOxygen, &validOxygen,
    &calculatedHeartRate, &validHeartRate
  );

  const bool fingerPresent = max30102IrAverage > 5000;
  max30102HeartRateAlgorithmValid = validHeartRate == 1
    && calculatedHeartRate >= 30 && calculatedHeartRate <= 220;
  max30102OxygenAlgorithmValid = validOxygen == 1
    && calculatedOxygen >= 70 && calculatedOxygen <= 100;
  heartRateValid = fingerPresent && max30102HeartRateAlgorithmValid;
  oxygenValid = fingerPresent && max30102OxygenAlgorithmValid;
  if (!fingerPresent) {
    max30102Diagnostic = "no_finger";
  } else if (heartRateValid && oxygenValid) {
    max30102Diagnostic = "ok";
  } else if (heartRateValid) {
    max30102Diagnostic = "heart_rate_only";
  } else if (oxygenValid) {
    max30102Diagnostic = "spo2_only";
  } else {
    max30102Diagnostic = "invalid_result";
  }
  if (heartRateValid) {
    heartRateSamples[heartRateSampleIndex] = calculatedHeartRate;
    heartRateSampleIndex = (heartRateSampleIndex + 1) % 3;
    if (heartRateSampleCount < 3) heartRateSampleCount++;
    heartRate = medianRecent(heartRateSamples, heartRateSampleCount);
  } else {
    heartRateSampleCount = 0;
    heartRateSampleIndex = 0;
  }
  if (oxygenValid) {
    oxygenSamples[oxygenSampleIndex] = calculatedOxygen;
    oxygenSampleIndex = (oxygenSampleIndex + 1) % 3;
    if (oxygenSampleCount < 3) oxygenSampleCount++;
    oxygenEstimate = medianRecent(oxygenSamples, oxygenSampleCount);
  } else {
    oxygenSampleCount = 0;
    oxygenSampleIndex = 0;
  }
  Serial.printf(
    "MAX30102: IR avg=%lu, finger=%s, HR=%ld valid=%s, SpO2=%ld valid=%s, status=%s.\n",
    static_cast<unsigned long>(max30102IrAverage),
    fingerPresent ? "yes" : "no",
    static_cast<long>(calculatedHeartRate),
    max30102HeartRateAlgorithmValid ? "yes" : "no",
    static_cast<long>(calculatedOxygen),
    max30102OxygenAlgorithmValid ? "yes" : "no",
    max30102Diagnostic.c_str()
  );
  return heartRateValid || oxygenValid;
}

void detectShake() {
  const uint32_t now = millis();
  if (!mpuReady || now - lastAccelAt < ACCEL_INTERVAL_MS) return;
  lastAccelAt = now;

  sensors_event_t acceleration;
  sensors_event_t rotation;
  sensors_event_t temperature;
  mpu.getEvent(&acceleration, &rotation, &temperature);
  accelerationX = acceleration.acceleration.x;
  accelerationY = acceleration.acceleration.y;
  accelerationZ = acceleration.acceleration.z;
  rotationX = rotation.gyro.x;
  rotationY = rotation.gyro.y;
  rotationZ = rotation.gyro.z;
  accelerometerValid = true;
  const float magnitude = sqrtf(
    acceleration.acceleration.x * acceleration.acceleration.x
    + acceleration.acceleration.y * acceleration.acceleration.y
    + acceleration.acceleration.z * acceleration.acceleration.z
  );
  const float dynamicAcceleration = fabsf(magnitude - 9.80665f);

  if (dynamicAcceleration >= SHAKE_THRESHOLD_MS2) {
    if (!shakeInProgress) {
      shakeInProgress = true;
      shakeStartedAt = now;
      shakeIncidentSequence++;
      shakeIncidentId = String(bootId, HEX) + "-shake-" + String(shakeIncidentSequence);
    }
    lastAboveThresholdAt = now;
    if (!shakeLatched && now - lastShakeAt >= 800) {
      shakeTotal++;
      pendingShakeDelta++;
      lastShakeAt = now;
      shakeLatched = true;
      updateDisplay();
    }
  } else if (dynamicAcceleration <= SHAKE_RESET_MS2) {
    shakeLatched = false;
  }

  if (shakeInProgress && now - lastAboveThresholdAt > SHAKE_GAP_TOLERANCE_MS) {
    shakeInProgress = false;
    shakeIncidentId = "";
  }
}

bool sendTelemetry() {
  if (WiFi.status() != WL_CONNECTED) {
    deviceStatus = "WiFi offline";
    Serial.println(F("Telemetry skipped: ESP32 is not connected to Wi-Fi."));
    return false;
  }
  if (DEVICE_TOKEN[0] == '\0'
      || String(DEVICE_TOKEN) == "PASTE_DEVICE_KEY_HERE"
      || String(WIFI_SSID) == "YOUR_WIFI_NAME"
      || String(WIFI_PASSWORD) == "YOUR_WIFI_PASSWORD"
      || String(API_BASE_URL).indexOf("YOUR_") >= 0
      || String(API_BASE_URL).indexOf("localhost") >= 0
      || String(API_BASE_URL).indexOf("127.0.0.1") >= 0) {
    deviceStatus = "Config needed";
    Serial.println(F(
      "Telemetry skipped: set Wi-Fi, API_BASE_URL, and DEVICE_TOKEN at the top of the sketch."
    ));
    return false;
  }

  if (!eventPrepared) {
    eventShakeDelta = pendingShakeDelta > 100 ? 100 : pendingShakeDelta;
    const uint32_t now = millis();
    StaticJsonDocument<768> payload;
    char eventId[32];
    snprintf(eventId, sizeof(eventId), "%08lx-%lu",
      static_cast<unsigned long>(bootId),
      static_cast<unsigned long>(eventSequence));
    payload["event_id"] = eventId;
    if (heartRateValid) payload["heart_rate"] = heartRate;
    else payload["heart_rate"] = nullptr;
    if (oxygenValid) payload["spo2"] = oxygenEstimate;
    else payload["spo2"] = nullptr;
    payload["shake_delta"] = eventShakeDelta;
    payload["shake_active"] = shakeInProgress;
    payload["shake_duration_ms"] = shakeInProgress
      ? min(now - shakeStartedAt, 3600000UL) : 0;
    payload["shake_incident_id"] = shakeIncidentId;
    payload["max30102_ready"] = maxReady;
    payload["max30102_diagnostic"] = max30102Diagnostic;
    payload["max30102_sample_count"] = max30102Collected;
    payload["max30102_ir_average"] = max30102IrAverage;
    payload["max30102_hr_valid"] = max30102HeartRateAlgorithmValid;
    payload["max30102_spo2_valid"] = max30102OxygenAlgorithmValid;
    payload["mpu6050_ready"] = mpuReady;
    payload["oled_ready"] = oledReady;
    if (accelerometerValid) {
      payload["accel_x"] = accelerationX;
      payload["accel_y"] = accelerationY;
      payload["accel_z"] = accelerationZ;
    } else {
      payload["accel_x"] = nullptr;
      payload["accel_y"] = nullptr;
      payload["accel_z"] = nullptr;
    }
    if (mpuReady) {
      payload["gyro_x"] = rotationX;
      payload["gyro_y"] = rotationY;
      payload["gyro_z"] = rotationZ;
    } else {
      payload["gyro_x"] = nullptr;
      payload["gyro_y"] = nullptr;
      payload["gyro_z"] = nullptr;
    }
    if (payload.overflowed()) {
      deviceStatus = "Payload error";
      Serial.println(F("Telemetry payload exceeded its JSON document capacity."));
      return false;
    }
    preparedBody = "";
    serializeJson(payload, preparedBody);
    eventPrepared = true;
  }
  Serial.printf("Telemetry payload: %s\n", preparedBody.c_str());

  HTTPClient http;
  String baseUrl = API_BASE_URL;
  while (baseUrl.endsWith("/")) {
    baseUrl.remove(baseUrl.length() - 1);
  }
  const String endpoint = baseUrl + "/api/device/telemetry";
  if (!http.begin(endpoint)) {
    deviceStatus = "Server error";
    Serial.printf("Could not initialize HTTP connection to %s\n", endpoint.c_str());
    return false;
  }
  http.setConnectTimeout(5000);
  http.setTimeout(8000);
  http.addHeader("Content-Type", "application/json");
  http.addHeader("Authorization", String("Bearer ") + DEVICE_TOKEN);
  const int statusCode = http.POST(preparedBody);
  const String httpError = statusCode < 0 ? http.errorToString(statusCode) : "";
  http.end();
  if (statusCode < 200 || statusCode >= 300) {
    deviceStatus = statusCode < 0 ? "No server" : "API error";
    if (statusCode < 0) {
      Serial.printf(
        "Telemetry POST failed: %d (%s). Check server URL, Wi-Fi, and firewall.\n",
        statusCode, httpError.c_str()
      );
    } else {
      Serial.printf("Telemetry POST failed: HTTP %d\n", statusCode);
      if (statusCode == 401) {
        Serial.println(F("Device key rejected. Generate a new key in Settings and update DEVICE_TOKEN."));
      } else if (statusCode == 404) {
        Serial.println(F("Telemetry endpoint not found. Check API_BASE_URL and the server port."));
      }
    }
    return false;
  }

  // Keep each retry's event ID and payload stable. New shake events remain
  // queued for the next event while this one is awaiting acknowledgement.
  pendingShakeDelta -= eventShakeDelta;
  eventShakeDelta = 0;
  preparedBody = "";
  eventPrepared = false;
  eventSequence++;
  deviceStatus = "Connected";
  Serial.printf("Telemetry accepted: HTTP %d\n", statusCode);
  return true;
}

void connectWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  const uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 15000) {
    delay(250);
    Serial.print('.');
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    Serial.print(F("WiFi connected, IP: "));
    Serial.println(WiFi.localIP());
    Serial.print(F("WiFi gateway: "));
    Serial.println(WiFi.gatewayIP());
  } else {
    Serial.printf(
      "WiFi connection failed (status %d). Check SSID/password and use a 2.4 GHz network.\n",
      static_cast<int>(WiFi.status())
    );
  }
}

void scanI2CBus() {
  Serial.println(F("Scanning I2C bus..."));
  for (uint8_t address = 1; address < 127; address++) {
    Wire.beginTransmission(address);
    if (Wire.endTransmission() == 0) {
      Serial.printf("I2C device found at 0x%02X\n", address);
    }
  }
}

void setup() {
  Serial.begin(115200);
  delay(100);
  bootId = esp_random();
  Wire.begin(SDA_PIN, SCL_PIN);
  scanI2CBus();

  oledReady = display.begin(SSD1306_SWITCHCAPVCC, OLED_ADDRESS);
  if (oledReady) {
    display.clearDisplay();
    display.setTextColor(SSD1306_WHITE);
    display.setTextSize(1);
    display.setCursor(0, 0);
    display.println(F("Smart Guard AI starting"));
    display.display();
  } else {
    Serial.println(F("OLED not found; continuing without display."));
  }

  maxReady = particleSensor.begin(Wire, I2C_SPEED_FAST);
  if (maxReady) {
    particleSensor.setup(0x1F, 4, 2, 100, 411, 4096);
    particleSensor.setPulseAmplitudeRed(0x24);
    particleSensor.setPulseAmplitudeIR(0x24);
    particleSensor.setPulseAmplitudeGreen(0);
  } else {
    Serial.println(F("MAX30102 not found; continuing without heart-rate/oxygen readings."));
  }

  mpuReady = mpu.begin(0x68, &Wire);
  if (!mpuReady) {
    mpuReady = mpu.begin(0x69, &Wire);
  }
  if (mpuReady) {
    mpu.setAccelerometerRange(MPU6050_RANGE_8_G);
    mpu.setFilterBandwidth(MPU6050_BAND_21_HZ);
  } else {
    Serial.println(F("MPU6050 not found; continuing without shake detection."));
  }

  Serial.printf("Telemetry endpoint: %s/api/device/telemetry\n", API_BASE_URL);
  connectWiFi();
  updateDisplay();
}

void loop() {
  detectShake();
  const uint32_t now = millis();
  if (now - lastTelemetryAt >= TELEMETRY_INTERVAL_MS) {
    lastTelemetryAt = now;
    if (WiFi.status() != WL_CONNECTED) {
      WiFi.reconnect();
    }
    readPulseOx();
    sendTelemetry();
    updateDisplay();
  }
  delay(2);
}
