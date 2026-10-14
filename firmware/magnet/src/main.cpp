// The electromagnet end effector: an ESP32 switching an L298N's channel A
// (D-037). docs/electromagnet.md has the wiring and the reasons.
//
//   IN1 = GPIO25, IN2 = GPIO26, ENA jumper on, OUT1/OUT2 to the magnet.
//   A 10k pull-down on each of IN1 and IN2 keeps the magnet off while this
//   board boots, resets or has no power.
//
// Serial at 115200, one command per line:
//
//   ON      magnet on
//   OFF     magnet off
//   STATE   change nothing, just report
//
// Each is answered with "MAGNET ON <ms>" or "MAGNET OFF <ms>", <ms> being
// the time since this board started, so a reset shows up as that number
// going back. At start it prints "MAGNET BOOT" and then its state: OFF.
//
// Anything else is ignored, on purpose. The arm's Jetson, which this board
// plugs into, runs ModemManager, and that may probe a new serial port with
// modem commands ("AT..."). The bench sketch's one-character commands would
// have read a '1' in one of those as ON.
#include <Arduino.h>

const int IN1 = 25, IN2 = 26;
const size_t MAX_LINE = 16;   // longer than any command; a longer line is junk

bool magnetIsOn = false;
char line[MAX_LINE + 1];
size_t lineLength = 0;
bool lineTooLong = false;

void setMagnet(bool on) {
  // IN1 high and IN2 low drives OUT1 positive. Both low is the L298's
  // "fast motor stop": the magnet's current dies away through the module.
  digitalWrite(IN2, LOW);
  digitalWrite(IN1, on ? HIGH : LOW);
  magnetIsOn = on;
}

void report() {
  Serial.print(magnetIsOn ? "MAGNET ON " : "MAGNET OFF ");
  Serial.println(millis());
}

void handle(const char *command) {
  if (strcmp(command, "ON") == 0) {
    setMagnet(true);
  } else if (strcmp(command, "OFF") == 0) {
    setMagnet(false);
  } else if (strcmp(command, "STATE") != 0) {
    return;   // not ours: say nothing, change nothing
  }
  report();
}

void setup() {
  pinMode(IN1, OUTPUT);
  pinMode(IN2, OUTPUT);
  setMagnet(false);
  Serial.begin(115200);
  Serial.println("MAGNET BOOT");
  report();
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
