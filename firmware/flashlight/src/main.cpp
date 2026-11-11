// The flashlight: an ESP32 dimming a flashlight's LED through a 2N3904
// (D-056). docs/flashlight.md has the wiring and the reasons.
//
//   GPIO27 (silkscreen D27) -> 4.7k -> base; 10k base to emitter, which
//   keeps the light off while this board boots. Emitter to GND, collector to
//   the flashlight's -, its + to VIN. PWM at 20 kHz, so the wrist camera
//   sees a steady light rather than bands.
//
// Serial at 115200, one command per line:
//
//   LIGHT <n>   n from 0 (off) to 255 (full), the PWM duty
//   STATE       change nothing, just report
//   DOOR        just the door's line (D-061)
//
//   MAGNET ON   the electromagnet on: L298N IN1 high, IN2 low
//   MAGNET OFF  and off: both low (D-058)
//   MAGNET REVERSE <ms>
//               reversed, IN1 low and IN2 high, for <ms> (1 to 5000), then
//               off by itself (D-059); ON or OFF ends it sooner
//
// A LIGHT is answered with "LIGHT <n> <ms>", a MAGNET with "MAGNET ON <ms>",
// "MAGNET OFF <ms>" or "MAGNET REVERSE <ms>", and STATE with those two lines
// and "DOOR OPEN <ms>" or "DOOR CLOSED <ms>"; <ms> is the time since this
// board started, so a reset shows up as that number going back. A reverse's
// end is said too, as "MAGNET OFF <ms>", and so is every change of the door,
// unasked. At start it prints "FLASHLIGHT BOOT" and then its state: LIGHT 0,
// MAGNET OFF, and the door.
//
// Anything else is ignored, on purpose, as the magnet's firmware does: the
// arm's Jetson, which this board may plug into, runs ModemManager, and that
// may probe a new serial port with modem commands ("AT...").
//
// The magnet (D-058): GPIO25 (D25) to the L298N's IN1 and GPIO26 (D26) to
// IN2, each with 10k to GND, which keep it off while this board boots; ENA
// jumpered; OUT1 and OUT2 to the magnet. docs/electromagnet.md has the rest.
// Reversed (D-059) is IN2 high with IN1 low. This board ends a reverse
// itself, so a lost link cannot leave it reversed; it holds plain steel just
// as ON does, and pushes away only a magnet.
//
// The enclosure door (D-061): a magnetic reed switch from GPIO33 (D33) to
// GND, read with the internal pull-up. For a switch that is closed while the
// door's magnet is beside it, a shut door reads LOW, and an open door and a
// cut wire both read HIGH, OPEN. A reading counts once it has held for
// DOOR_SETTLE_MS, so the contacts' bounce is not reported.
//
// A vibration sensor, on trial (2026-11-07): a Phidgets 1104 powered from
// VIN, its output through 10k to GPIO34 (D34) and 15k from there to GND, so
// its 0-5 V reach the pin as 0-3 V. Nothing in the station asks for it yet.
//
//   VIB <ms>    for <ms> (1 to 60000), read D34 every VIB_SAMPLE_US, and
//               every VIB_WINDOW_MS say "VIB <min> <max> <mean> <n> <ms>":
//               the window's lowest, highest and mean reading in mV, and
//               how many readings it took. Then "VIB END <ms>". A new VIB
//               starts over.
//
//   VIBREC <ms> a recording (2026-11-10): for <ms> (1 to 2000), read D34
//               every VIBREC_SAMPLE_US (10 kHz) into memory, then say
//               "VIBREC <n> <us> <late> <ms>": n readings, <us> from the
//               first to the last, and how many came a whole step late
//               (the board's own count of whether the rate held). Then the
//               readings, VR_PER_LINE a line, as "VR <i> <hex>": i is the
//               first reading's place, and each reading is three hex
//               digits. Then "VIBREC END <ms>". A VIB running meanwhile
//               pauses, and goes on after the END; a VIBREC while one runs
//               is ignored. The light, magnet and door work throughout.
//
//               Each reading is adc1_get_raw's, kept raw, and turned into
//               mV only as it is sent, with the calibration
//               analogReadMilliVolts uses, worked out once at start. The
//               Arduino calls were too slow for 10 kHz (esp32-hal-adc.c,
//               core 2.0.17, measured 2026-11-10): analogReadMilliVolts
//               works the calibration out again on every call, 4982
//               readings a second; analogReadRaw sets the pin up again on
//               every call (pinMode, attenuation), 6439 a second.
//
// A BNO055 motion sensor (D-067, 2026-11-10): Adafruit's breakout, its VIN
// from 3V3, SDA to GPIO21 (D21), SCL to GPIO22 (D22), ADR open (address
// 0x28). I2C at 100 kHz: the chip holds the clock low while it works, and a
// slow bus is the usual answer on an ESP32 (from memory; not tried faster). The
// chip runs its own fusion in its IMU mode, accelerometer and gyroscope
// with no magnetometer, which the electromagnet and the motors beside it
// would mislead (not measured). Registers and scales from Adafruit's
// Adafruit_BNO055 library, read 2026-11-10.
//
//   IMU <ms>    for <ms> (1 to 60000), read the chip every IMU_SAMPLE_MS
//               (its fusion's 100 Hz) and say each sample as
//               "IMU <ax> <ay> <az> <gx> <gy> <gz> <ms>": the acceleration
//               with gravity taken out, in 1/100 m/s^2, and the turn
//               rates, in 1/16 deg/s, in the chip's own axes. After every
//               IMU_SLOW_EVERY-th sample, "IMUQ <w> <x> <y> <z> <sys>
//               <gyro> <accel> <late> <us> <ms>": its orientation, a
//               quaternion in 1/16384; its own calibration, 0 to 3 each;
//               how many samples came a whole step late since the last
//               IMUQ; and the longest read since then, in us. Then
//               "IMU END <ms>". A new IMU moves the end to its own.
//
//               The first IMU after a start sets the chip up, about 80 ms
//               during which nothing else here runs. A chip that does not
//               answer is said as "IMU NONE <ms>", and nothing streams; so
//               is one that stops answering mid-stream, five reads in a
//               row. The next IMU tries again. A VIBREC pauses it, as it
//               pauses a VIB. Each read takes the loop's time, so a VIB
//               running beside it takes fewer readings a window (it says
//               how many).
//
// The chip's calibration (D-067, 2026-11-10). The chip calibrates itself as
// it runs, and forgets it all at every power-on; Bosch's datasheet (3.10)
// says a saved profile, written back at the start, gives correct
// orientation at once. This board keeps one in its own flash (NVS) and
// writes it into the chip at every set-up, in CONFIG mode as the datasheet
// says (3.10.4). scripts/imu_calibrate.py makes one.
//
//   IMUCAL      say what is kept: "IMUCAL STORED <hex> <ms>", the 22 bytes
//               of offsets and radii (0x55 to 0x6A) as 44 hex digits, or
//               "IMUCAL EMPTY <ms>"
//   IMUCAL SAVE read the chip's profile (CONFIG mode for a moment, setting
//               the chip up first if need be) and keep it: "IMUCAL SAVED
//               <hex> <sys> <gyro> <accel> <ms>", with the calibration the
//               chip reported just before. The chip has to be calibrated
//               first (3.10.4); that is the script's to check, not this
//               board's. "IMU NONE <ms>" with no chip, "IMUCAL FAILED <ms>"
//               if the flash would not take it
//   IMUCAL CLEAR
//               forget it: "IMUCAL CLEARED <ms>". The chip keeps what it
//               has until its next set-up.
//
// At each set-up the board says "IMUCAL LOADED <ms>" when it wrote a kept
// profile into the chip, or "IMUCAL EMPTY <ms>" when it had none.
#include <Arduino.h>
#include <Preferences.h>
#include <Wire.h>
#include <driver/adc.h>
#include <esp_adc_cal.h>

const int LIGHT_PIN = 27;
const int MAGNET_IN1 = 25, MAGNET_IN2 = 26;
const int DOOR_PIN = 33;
const unsigned long DOOR_SETTLE_MS = 50;
const int PWM_CHANNEL = 0;
const int PWM_HZ = 20000;
const int PWM_BITS = 8;
const size_t MAX_LINE = 24;   // longer than any command; a longer line is junk
const long MAX_REVERSE_MS = 5000;
const int VIB_PIN = 34;
const unsigned long VIB_SAMPLE_US = 500;
const unsigned long VIB_WINDOW_MS = 10;
const long MAX_VIB_MS = 60000;
const unsigned long VIBREC_SAMPLE_US = 100;
const long MAX_VIBREC_MS = 2000;
const size_t VIBREC_MAX = MAX_VIBREC_MS * 1000 / VIBREC_SAMPLE_US;
const size_t VR_PER_LINE = 32;
const int IMU_SDA = 21, IMU_SCL = 22;
const uint8_t IMU_ADDRESS = 0x28;           // ADR open; 0x29 with it high
const uint32_t IMU_I2C_HZ = 100000;
const uint16_t IMU_I2C_TIMEOUT_MS = 20;
const unsigned long IMU_SAMPLE_MS = 10;
const int IMU_SLOW_EVERY = 10;
const long MAX_IMU_MS = 60000;
const int IMU_FAILS_TO_LOSE = 5;
// The BNO055's registers (Adafruit_BNO055.h). One read from BNO_GYRO takes
// the turn rates (offset 0), the Euler angles (6, not sent), the quaternion
// (12, w x y z) and the acceleration without gravity (20): 0x14 to 0x2D.
const uint8_t BNO_CHIP_ID = 0x00, BNO_ID = 0xA0, BNO_PAGE_ID = 0x07;
const uint8_t BNO_GYRO = 0x14, BNO_CALIB_STAT = 0x35, BNO_UNIT_SEL = 0x3B;
const uint8_t BNO_OPR_MODE = 0x3D, BNO_PWR_MODE = 0x3E, BNO_SYS_TRIGGER = 0x3F;
const uint8_t BNO_MODE_CONFIG = 0x00, BNO_MODE_IMUPLUS = 0x08;
const uint8_t BNO_POWER_NORMAL = 0x00;
const size_t BNO_BURST = 26;
// The calibration profile: accelerometer, magnetometer and gyroscope
// offsets, then the two radii, 22 registers in a row (Adafruit_BNO055.h and
// the datasheet's 4.3.67 to 4.3.88).
const uint8_t BNO_PROFILE = 0x55;
const size_t BNO_PROFILE_BYTES = 22;
const char *CAL_SPACE = "imu";      // the NVS namespace, and its one key
const char *CAL_KEY = "profile";

const int MAGNET_OFF = 0, MAGNET_ON = 1, MAGNET_REVERSE = 2;
const int REC_IDLE = 0, REC_RECORDING = 1, REC_SENDING = 2;

int level = 0;
int magnet = MAGNET_OFF;
unsigned long reverseUntil = 0;
bool doorOpen = true;         // what was last said
bool doorReading = true;      // what the pin read last
unsigned long doorSince = 0;  // when doorReading last changed
char line[MAX_LINE + 1];
size_t lineLength = 0;
bool lineTooLong = false;
bool vibOn = false;
unsigned long vibUntil = 0;       // millis()
unsigned long vibWindowEnd = 0;   // millis()
unsigned long vibNextSample = 0;  // micros()
uint32_t vibMin, vibMax, vibSum, vibCount;
uint16_t recReadings[VIBREC_MAX];  // 40 KB
int recState = REC_IDLE;
size_t recWanted = 0, recCount = 0, recSent = 0;
uint32_t recLate = 0;
unsigned long recNext = 0;                 // micros()
unsigned long recFirstUs = 0, recLastUs = 0;
esp_adc_cal_characteristics_t adcCal;      // D34's, at 11 dB and 12 bits
adc1_channel_t vibChannel;                 // D34's ADC1 channel
bool imuReady = false;            // the chip set up in its IMU mode
bool imuOn = false;
unsigned long imuUntil = 0;       // millis()
unsigned long imuNext = 0;        // millis()
int imuFails = 0;                 // reads failed in a row
uint32_t imuCount = 0;            // samples said in this stream
uint32_t imuLate = 0;             // since the last IMUQ
uint32_t imuReadMaxUs = 0;        // since the last IMUQ
Preferences prefs;

void setLevel(int value) {
  level = value;
  ledcWrite(PWM_CHANNEL, value);
}

void setMagnet(int mode) {
  magnet = mode;
  // Both low first, so the two are never high together on the way.
  digitalWrite(MAGNET_IN1, LOW);
  digitalWrite(MAGNET_IN2, LOW);
  if (mode == MAGNET_ON) {
    digitalWrite(MAGNET_IN1, HIGH);
  } else if (mode == MAGNET_REVERSE) {
    digitalWrite(MAGNET_IN2, HIGH);
  }
}

void report() {
  Serial.print("LIGHT ");
  Serial.print(level);
  Serial.print(' ');
  Serial.println(millis());
}

void reportMagnet() {
  if (magnet == MAGNET_ON) {
    Serial.print("MAGNET ON ");
  } else if (magnet == MAGNET_REVERSE) {
    Serial.print("MAGNET REVERSE ");
  } else {
    Serial.print("MAGNET OFF ");
  }
  Serial.println(millis());
}

void reportDoor() {
  Serial.print(doorOpen ? "DOOR OPEN " : "DOOR CLOSED ");
  Serial.println(millis());
}

bool readDoor() {
  return digitalRead(DOOR_PIN) == HIGH;
}

// Say the door's state once a new reading has held for DOOR_SETTLE_MS.
void watchDoor() {
  bool open = readDoor();
  if (open != doorReading) {
    doorReading = open;
    doorSince = millis();
  } else if (open != doorOpen && millis() - doorSince >= DOOR_SETTLE_MS) {
    doorOpen = open;
    reportDoor();
  }
}

void startVibWindow() {
  vibMin = UINT32_MAX;
  vibMax = 0;
  vibSum = 0;
  vibCount = 0;
  vibWindowEnd = millis() + VIB_WINDOW_MS;
}

// Read D34 on time while a VIB runs, and say each window as it closes.
void watchVibration() {
  if (!vibOn || recState != REC_IDLE) {
    return;
  }
  unsigned long now = micros();
  if ((long)(now - vibNextSample) >= 0) {
    vibNextSample += VIB_SAMPLE_US;
    if ((long)(now - vibNextSample) >= 0) {
      vibNextSample = now + VIB_SAMPLE_US;  // fell a whole step behind
    }
    uint32_t mv = analogReadMilliVolts(VIB_PIN);
    vibMin = min(vibMin, mv);
    vibMax = max(vibMax, mv);
    vibSum += mv;
    vibCount++;
  }
  if ((long)(millis() - vibWindowEnd) >= 0) {
    if (vibCount > 0) {
      Serial.printf("VIB %u %u %u %u %lu\n", vibMin, vibMax,
                    vibSum / vibCount, vibCount, millis());
    }
    if ((long)(millis() - vibUntil) >= 0) {
      vibOn = false;
      Serial.print("VIB END ");
      Serial.println(millis());
    } else {
      startVibWindow();
    }
  }
}

void startRecording(long ms) {
  recWanted = (size_t)ms * 1000 / VIBREC_SAMPLE_US;
  recCount = 0;
  recSent = 0;
  recLate = 0;
  recNext = micros();
  recState = REC_RECORDING;
}

// While a VIBREC runs: one reading on time, or, once they are all in, one
// VR line a pass, so the door and a reverse's end are still seen between.
void watchRecording() {
  if (recState == REC_RECORDING) {
    unsigned long now = micros();
    if ((long)(now - recNext) < 0) {
      return;
    }
    if (recCount == 0) {
      recFirstUs = now;
    }
    recLastUs = now;
    recReadings[recCount++] = (uint16_t)adc1_get_raw(vibChannel);
    recNext += VIBREC_SAMPLE_US;
    if ((long)(now - recNext) >= 0) {
      recNext = now + VIBREC_SAMPLE_US;  // fell a whole step behind
      recLate++;
    }
    if (recCount >= recWanted) {
      recState = REC_SENDING;
      Serial.printf("VIBREC %u %lu %u %lu\n", (unsigned)recCount,
                    recLastUs - recFirstUs, recLate, millis());
    }
  } else if (recState == REC_SENDING) {
    if (recSent < recCount) {
      static const char HEX_DIGITS[] = "0123456789ABCDEF";
      char text[VR_PER_LINE * 3 + 1];
      size_t n = min(VR_PER_LINE, recCount - recSent);
      for (size_t i = 0; i < n; i++) {
        uint32_t mv = min(esp_adc_cal_raw_to_voltage(recReadings[recSent + i],
                                                     &adcCal),
                          (uint32_t)0xFFF);
        text[i * 3] = HEX_DIGITS[(mv >> 8) & 0xF];
        text[i * 3 + 1] = HEX_DIGITS[(mv >> 4) & 0xF];
        text[i * 3 + 2] = HEX_DIGITS[mv & 0xF];
      }
      text[n * 3] = '\0';
      Serial.printf("VR %u %s\n", (unsigned)recSent, text);
      recSent += n;
    } else {
      Serial.print("VIBREC END ");
      Serial.println(millis());
      recState = REC_IDLE;
      if (vibOn) {  // the paused VIB goes on, its end where it was
        vibNextSample = micros();
        startVibWindow();
      }
    }
  }
}

bool bnoWrite(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(IMU_ADDRESS);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

bool bnoRead(uint8_t reg, uint8_t *buffer, size_t length) {
  Wire.beginTransmission(IMU_ADDRESS);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) {
    return false;
  }
  if (Wire.requestFrom(IMU_ADDRESS, length, true) != length) {
    return false;
  }
  for (size_t i = 0; i < length; i++) {
    buffer[i] = Wire.read();
  }
  return true;
}

int16_t bnoWord(const uint8_t *buffer, size_t at) {
  return (int16_t)((uint16_t)buffer[at] | ((uint16_t)buffer[at + 1] << 8));
}

void sayImuNone() {
  Serial.print("IMU NONE ");
  Serial.println(millis());
}

// The profile this board keeps, if it keeps one.
bool storedProfile(uint8_t *profile) {
  if (!prefs.begin(CAL_SPACE, true)) {  // no namespace yet: nothing kept
    return false;
  }
  bool kept = prefs.getBytesLength(CAL_KEY) == BNO_PROFILE_BYTES &&
              prefs.getBytes(CAL_KEY, profile, BNO_PROFILE_BYTES) ==
                  BNO_PROFILE_BYTES;
  prefs.end();
  return kept;
}

// Write a profile into the chip, one register at a time in order, as
// Adafruit's setSensorOffsets does. The chip must be in CONFIG mode.
bool writeProfile(const uint8_t *profile) {
  for (size_t i = 0; i < BNO_PROFILE_BYTES; i++) {
    if (!bnoWrite(BNO_PROFILE + i, profile[i])) {
      return false;
    }
  }
  return true;
}

void printHex(const uint8_t *bytes, size_t length) {
  static const char HEX_DIGITS[] = "0123456789ABCDEF";
  for (size_t i = 0; i < length; i++) {
    Serial.print(HEX_DIGITS[bytes[i] >> 4]);
    Serial.print(HEX_DIGITS[bytes[i] & 0x0F]);
  }
}

void sayCal(const char *word) {
  Serial.print("IMUCAL ");
  Serial.print(word);
  Serial.print(' ');
  Serial.println(millis());
}

// Set the chip up in its IMU mode: Adafruit's begin(), less its reset,
// after which it waits for the chip to boot again ("can take 850 ms", its
// comment) with everything here waiting too.
bool startImu() {
  uint8_t id = 0;
  if (!bnoRead(BNO_CHIP_ID, &id, 1) || id != BNO_ID) {
    return false;
  }
  if (!bnoWrite(BNO_OPR_MODE, BNO_MODE_CONFIG)) {
    return false;
  }
  delay(30);
  uint8_t units = 0;
  if (!bnoWrite(BNO_PWR_MODE, BNO_POWER_NORMAL)) {
    return false;
  }
  delay(10);
  if (!bnoWrite(BNO_PAGE_ID, 0) || !bnoRead(BNO_UNIT_SEL, &units, 1)) {
    return false;
  }
  // Bit 0 clear is m/s^2, bit 1 clear is deg/s; the rest left as it is.
  if (!bnoWrite(BNO_UNIT_SEL, (uint8_t)(units & ~0x03))) {
    return false;
  }
  if (!bnoWrite(BNO_SYS_TRIGGER, 0x00)) {  // its own oscillator
    return false;
  }
  delay(10);
  // Still in CONFIG mode: the kept profile goes in here (datasheet 3.10.4).
  uint8_t profile[BNO_PROFILE_BYTES];
  bool kept = storedProfile(profile);
  if (kept && !writeProfile(profile)) {
    return false;
  }
  if (!bnoWrite(BNO_OPR_MODE, BNO_MODE_IMUPLUS)) {
    return false;
  }
  delay(30);
  sayCal(kept ? "LOADED" : "EMPTY");
  return true;
}

void reportProfile() {
  uint8_t profile[BNO_PROFILE_BYTES];
  if (!storedProfile(profile)) {
    sayCal("EMPTY");
    return;
  }
  Serial.print("IMUCAL STORED ");
  printHex(profile, BNO_PROFILE_BYTES);
  Serial.print(' ');
  Serial.println(millis());
}

// Read the chip's profile in CONFIG mode and keep it (datasheet 3.10.4).
void saveProfile() {
  if (!imuReady) {
    imuReady = startImu();
  }
  uint8_t calib = 0;
  uint8_t profile[BNO_PROFILE_BYTES];
  bool ok = imuReady && bnoRead(BNO_CALIB_STAT, &calib, 1) &&
            bnoWrite(BNO_OPR_MODE, BNO_MODE_CONFIG);
  if (ok) {
    delay(30);
    ok = bnoRead(BNO_PROFILE, profile, BNO_PROFILE_BYTES) &&
         bnoWrite(BNO_OPR_MODE, BNO_MODE_IMUPLUS);
    delay(30);
  }
  if (!ok) {
    imuReady = false;  // perhaps left in CONFIG mode: set it up again
    imuOn = false;
    sayImuNone();
    return;
  }
  bool kept = prefs.begin(CAL_SPACE, false);
  if (kept) {
    kept = prefs.putBytes(CAL_KEY, profile, BNO_PROFILE_BYTES) ==
           BNO_PROFILE_BYTES;
    prefs.end();
  }
  if (!kept) {
    sayCal("FAILED");
    return;
  }
  Serial.print("IMUCAL SAVED ");
  printHex(profile, BNO_PROFILE_BYTES);
  Serial.printf(" %u %u %u %lu\n", (calib >> 6) & 0x03, (calib >> 4) & 0x03,
                (calib >> 2) & 0x03, millis());
}

void clearProfile() {
  if (prefs.begin(CAL_SPACE, false)) {
    prefs.remove(CAL_KEY);  // false when there was nothing: the same end
    prefs.end();
  }
  sayCal("CLEARED");
}

// Read the chip on time while an IMU runs, and say each sample.
void watchImu() {
  if (!imuOn || recState != REC_IDLE) {
    return;
  }
  unsigned long now = millis();
  if ((long)(now - imuUntil) >= 0) {
    imuOn = false;
    Serial.print("IMU END ");
    Serial.println(now);
    return;
  }
  if ((long)(now - imuNext) < 0) {
    return;
  }
  imuNext += IMU_SAMPLE_MS;
  if ((long)(now - imuNext) >= 0) {
    imuNext = now + IMU_SAMPLE_MS;  // fell a whole step behind
    imuLate++;
  }
  uint8_t b[BNO_BURST];
  uint8_t calib = 0;
  bool slow = imuCount % IMU_SLOW_EVERY == IMU_SLOW_EVERY - 1;
  unsigned long start = micros();
  bool ok = bnoRead(BNO_GYRO, b, BNO_BURST);
  if (ok && slow) {
    ok = bnoRead(BNO_CALIB_STAT, &calib, 1);
  }
  imuReadMaxUs = max(imuReadMaxUs, (uint32_t)(micros() - start));
  if (!ok) {
    if (++imuFails >= IMU_FAILS_TO_LOSE) {
      imuOn = false;
      imuReady = false;  // the next IMU sets it up again
      sayImuNone();
    }
    return;
  }
  imuFails = 0;
  Serial.printf("IMU %d %d %d %d %d %d %lu\n", bnoWord(b, 20), bnoWord(b, 22),
                bnoWord(b, 24), bnoWord(b, 0), bnoWord(b, 2), bnoWord(b, 4),
                millis());
  imuCount++;
  if (slow) {
    Serial.printf("IMUQ %d %d %d %d %u %u %u %u %u %lu\n", bnoWord(b, 12),
                  bnoWord(b, 14), bnoWord(b, 16), bnoWord(b, 18),
                  (calib >> 6) & 0x03, (calib >> 4) & 0x03,
                  (calib >> 2) & 0x03, imuLate, imuReadMaxUs, millis());
    imuLate = 0;
    imuReadMaxUs = 0;
  }
}

// `prefix`, then 1 to maxDigits digits making lowest..highest; anything else
// is not ours.
bool parseNumber(const char *command, const char *prefix, size_t maxDigits,
                 long lowest, long highest, long *value) {
  size_t length = strlen(prefix);
  if (strncmp(command, prefix, length) != 0) {
    return false;
  }
  const char *digits = command + length;
  size_t count = strlen(digits);
  if (count < 1 || count > maxDigits) {
    return false;
  }
  long n = 0;
  for (size_t i = 0; i < count; i++) {
    if (!isdigit((unsigned char)digits[i])) {
      return false;
    }
    n = n * 10 + (digits[i] - '0');
  }
  if (n < lowest || n > highest) {
    return false;
  }
  *value = n;
  return true;
}

void handle(const char *command) {
  long value;
  if (parseNumber(command, "LIGHT ", 3, 0, 255, &value)) {
    setLevel((int)value);
    report();
  } else if (strcmp(command, "MAGNET ON") == 0) {
    setMagnet(MAGNET_ON);
    reportMagnet();
  } else if (strcmp(command, "MAGNET OFF") == 0) {
    setMagnet(MAGNET_OFF);
    reportMagnet();
  } else if (parseNumber(command, "MAGNET REVERSE ", 4, 1, MAX_REVERSE_MS,
                         &value)) {
    reverseUntil = millis() + (unsigned long)value;
    setMagnet(MAGNET_REVERSE);
    reportMagnet();
  } else if (strcmp(command, "STATE") == 0) {
    report();
    reportMagnet();
    reportDoor();
  } else if (strcmp(command, "DOOR") == 0) {
    reportDoor();
  } else if (parseNumber(command, "VIB ", 5, 1, MAX_VIB_MS, &value)) {
    vibOn = true;
    vibUntil = millis() + (unsigned long)value;
    vibNextSample = micros();
    startVibWindow();
  } else if (parseNumber(command, "VIBREC ", 4, 1, MAX_VIBREC_MS, &value)) {
    if (recState == REC_IDLE) {
      startRecording(value);
    }
  } else if (parseNumber(command, "IMU ", 5, 1, MAX_IMU_MS, &value)) {
    if (!imuReady) {
      imuReady = startImu();
    }
    if (!imuReady) {
      imuOn = false;
      sayImuNone();
    } else {
      if (!imuOn) {
        imuNext = millis();
        imuCount = 0;
        imuLate = 0;
        imuReadMaxUs = 0;
        imuFails = 0;
      }
      imuOn = true;
      imuUntil = millis() + (unsigned long)value;
    }
  } else if (strcmp(command, "IMUCAL") == 0) {
    reportProfile();
  } else if (strcmp(command, "IMUCAL SAVE") == 0) {
    saveProfile();
  } else if (strcmp(command, "IMUCAL CLEAR") == 0) {
    clearProfile();
  }
  // Anything else is not ours: say nothing, change nothing.
}

void setup() {
  pinMode(MAGNET_IN1, OUTPUT);
  pinMode(MAGNET_IN2, OUTPUT);
  setMagnet(MAGNET_OFF);
  ledcSetup(PWM_CHANNEL, PWM_HZ, PWM_BITS);
  ledcAttachPin(LIGHT_PIN, PWM_CHANNEL);
  setLevel(0);
  pinMode(DOOR_PIN, INPUT_PULLUP);
  delay(DOOR_SETTLE_MS);  // the pull-up charges the door's wire first
  doorOpen = doorReading = readDoor();
  doorSince = millis();
  analogSetPinAttenuation(VIB_PIN, ADC_11db);  // the 0-3 V range
  // analogReadMilliVolts' own calibration: ADC1 (D34 is its channel 6),
  // 11 dB, 12 bits, and its default 1100 mV where the chip has no eFuse
  // values.
  // ADC_ATTEN_DB_12 is the SDK's new name for 11 dB (adc_types.h).
  esp_adc_cal_characterize(ADC_UNIT_1, ADC_ATTEN_DB_12, ADC_WIDTH_BIT_12,
                           1100, &adcCal);
  // One Arduino read sets D34 up (ANALOG, its 11 dB, 12 bits), so that a
  // VIBREC can call adc1_get_raw alone.
  analogReadRaw(VIB_PIN);
  vibChannel = (adc1_channel_t)digitalPinToAnalogChannel(VIB_PIN);
  // The motion sensor's bus; nothing is sent on it until an IMU.
  Wire.begin(IMU_SDA, IMU_SCL, IMU_I2C_HZ);
  Wire.setTimeOut(IMU_I2C_TIMEOUT_MS);
  Serial.begin(115200);
  Serial.println("FLASHLIGHT BOOT");
  report();
  reportMagnet();
  reportDoor();
}

void loop() {
  watchRecording();
  watchDoor();
  watchVibration();
  watchImu();
  // A reverse ends here, by this board's own clock, whatever the link does.
  if (magnet == MAGNET_REVERSE && (long)(millis() - reverseUntil) >= 0) {
    setMagnet(MAGNET_OFF);
    reportMagnet();
  }
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') {
      continue;
    }
    if (c != '\n') {
      if (lineLength < MAX_LINE) {
        line[lineLength++] = c;
      } else {
        lineTooLong = true;
      }
      continue;
    }
    line[lineLength] = '\0';
    if (!lineTooLong) {
      handle(line);
    }
    lineLength = 0;
    lineTooLong = false;
  }
}
