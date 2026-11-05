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
//
//   MAGNET ON   the electromagnet on: L298N IN1 high, IN2 low
//   MAGNET OFF  and off: both low (D-058)
//
// A LIGHT is answered with "LIGHT <n> <ms>", a MAGNET with "MAGNET ON <ms>"
// or "MAGNET OFF <ms>", and STATE with both lines; <ms> is the time since
// this board started, so a reset shows up as that number going back. At
// start it prints "FLASHLIGHT BOOT" and then its state: LIGHT 0, MAGNET OFF.
//
// Anything else is ignored, on purpose, as the magnet's firmware does: the
// arm's Jetson, which this board may plug into, runs ModemManager, and that
// may probe a new serial port with modem commands ("AT...").
//
// The magnet (D-058): GPIO25 (D25) to the L298N's IN1 and GPIO26 (D26) to
// IN2, each with 10k to GND, which keep it off while this board boots; ENA
// jumpered; OUT1 and OUT2 to the magnet. docs/electromagnet.md has the rest.
// IN2 stays low: on and off only, as D-037 decided. Reversing, to free a
// part leftover magnetism holds, would be IN2 high with IN1 low.
#include <Arduino.h>

const int LIGHT_PIN = 27;
const int MAGNET_IN1 = 25, MAGNET_IN2 = 26;
const int PWM_CHANNEL = 0;
const int PWM_HZ = 20000;
const int PWM_BITS = 8;
const size_t MAX_LINE = 16;   // longer than any command; a longer line is junk

int level = 0;
bool magnetOn = false;
char line[MAX_LINE + 1];
size_t lineLength = 0;
bool lineTooLong = false;

void setLevel(int value) {
  level = value;
  ledcWrite(PWM_CHANNEL, value);
}

void setMagnet(bool on) {
  magnetOn = on;
  digitalWrite(MAGNET_IN2, LOW);
  digitalWrite(MAGNET_IN1, on ? HIGH : LOW);
}

void report() {
  Serial.print("LIGHT ");
  Serial.print(level);
  Serial.print(' ');
  Serial.println(millis());
}

void reportMagnet() {
  Serial.print(magnetOn ? "MAGNET ON " : "MAGNET OFF ");
  Serial.println(millis());
}

// "LIGHT " and then 1 to 3 digits, 255 at most; anything else is not ours.
bool parseLight(const char *command, int *value) {
  if (strncmp(command, "LIGHT ", 6) != 0) {
    return false;
  }
  const char *digits = command + 6;
  size_t count = strlen(digits);
  if (count < 1 || count > 3) {
    return false;
  }
  int n = 0;
  for (size_t i = 0; i < count; i++) {
    if (!isdigit((unsigned char)digits[i])) {
      return false;
    }
    n = n * 10 + (digits[i] - '0');
  }
  if (n > 255) {
    return false;
  }
  *value = n;
  return true;
}

void handle(const char *command) {
  int value;
  if (parseLight(command, &value)) {
    setLevel(value);
    report();
  } else if (strcmp(command, "MAGNET ON") == 0) {
    setMagnet(true);
    reportMagnet();
  } else if (strcmp(command, "MAGNET OFF") == 0) {
    setMagnet(false);
    reportMagnet();
  } else if (strcmp(command, "STATE") == 0) {
    report();
    reportMagnet();
  }
  // Anything else is not ours: say nothing, change nothing.
}

void setup() {
  pinMode(MAGNET_IN1, OUTPUT);
  pinMode(MAGNET_IN2, OUTPUT);
  setMagnet(false);
  ledcSetup(PWM_CHANNEL, PWM_HZ, PWM_BITS);
  ledcAttachPin(LIGHT_PIN, PWM_CHANNEL);
  setLevel(0);
  Serial.begin(115200);
  Serial.println("FLASHLIGHT BOOT");
  report();
  reportMagnet();
}

void loop() {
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
