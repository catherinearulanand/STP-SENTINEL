// STP Sentinel - example ESP32 sender. UNTESTED: not compiled or run on a board.
// Sends one JSON object per line at 115200 baud, one sample per second:
// {"v":1,"device_id":"stp-01","seq":42,"uptime_ms":42000,"pressure_kpa":12.4}
//
// TO CONFIRM WITH THE HARDWARE TEAM before trusting any number:
//   - sensor model, supply voltage and output range (ESP32 ADC pins take max 3.3 V)
//   - units (kPa) and whether the reading is GAUGE or ABSOLUTE pressure
//   - the conversion constants below, from the sensor datasheet / a calibration
// If the sensor cannot be read, the sketch SKIPS the line rather than sending a fake value.

const char* DEVICE_ID = "stp-01";
const int SENSOR_PIN = 34;                 // ADC1 pin (example)
const unsigned long PERIOD_MS = 1000;      // one sample per second

// PLACEHOLDER linear conversion: pressure_kpa = (volts - V_ZERO) * KPA_PER_VOLT
const float V_ZERO = 0.5;                  // volts at 0 kPa  (placeholder)
const float KPA_PER_VOLT = 25.0;           // kPa per volt    (placeholder)

unsigned long seq = 0;
unsigned long nextAt = 0;

bool readPressureKpa(float &out) {
  uint32_t mv = analogReadMilliVolts(SENSOR_PIN);   // ESP32 Arduino core 2.x+
  if (mv == 0 || mv >= 3300) return false;          // open circuit / saturated: do not send
  float volts = mv / 1000.0;
  out = (volts - V_ZERO) * KPA_PER_VOLT;
  return true;
}

void setup() {
  Serial.begin(115200);
  analogReadResolution(12);
  nextAt = millis();
}

void loop() {
  unsigned long now = millis();
  if ((long)(now - nextAt) < 0) return;
  nextAt += PERIOD_MS;
  float p;
  unsigned long thisSeq = seq++;          // a skipped reading leaves a sequence gap on purpose
  if (!readPressureKpa(p)) return;
  Serial.printf("{\"v\":1,\"device_id\":\"%s\",\"seq\":%lu,\"uptime_ms\":%lu,\"pressure_kpa\":%.3f}\n",
                DEVICE_ID, thisSeq, now, p);
}
