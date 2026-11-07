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
#include <Arduino.h>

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

const int MAGNET_OFF = 0, MAGNET_ON = 1, MAGNET_REVERSE = 2;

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
  if (!vibOn) {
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
  Serial.begin(115200);
  Serial.println("FLASHLIGHT BOOT");
  report();
  reportMagnet();
  reportDoor();
}

void loop() {
  watchDoor();
  watchVibration();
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
