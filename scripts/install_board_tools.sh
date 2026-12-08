#!/usr/bin/env bash
#
# The station's board tools: ESPHome for the lights board and PlatformIO (which
# ESPHome brings) for the flashlight board, in ~/.local/share/esp-tools/venv,
# as on the OptiPlex (docs/remote-power.md s11: esptool 5.3.1, esphome
# 2026.9.1). Then both boards' programs are built once, so everything they
# build from is downloaded now: scripts/new_board_setup.py flashes a new board
# at the exhibit, with no internet.
#
#   scripts/install_board_tools.sh
#
# No sudo. Needs the internet. Safe to run again: pip skips what is there, and
# a build of an unchanged program is quick. The serial ports also need the
# dialout group (station_restore.sh, or new_board_setup.py, adds it).
#
# Never under the workspace: nothing here is source. The lights board's build
# needs firmware/led_strips/secrets.yaml (the station kit carries it); without
# it that build is skipped, and said so.
set -euo pipefail

WS="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOOLS="$HOME/.local/share/esp-tools"
VENV="$TOOLS/venv"
ESPHOME_VERSION=2026.9.1
ESPTOOL_VERSION=5.3.1

if [ ! -x "$VENV/bin/python" ]; then
  echo "making the venv: $VENV"
  mkdir -p "$TOOLS"
  /usr/bin/python3 -m venv "$VENV"
fi
echo "installing esphome $ESPHOME_VERSION and esptool $ESPTOOL_VERSION"
env -u PYTHONPATH "$VENV/bin/pip" install --quiet --upgrade pip
env -u PYTHONPATH "$VENV/bin/pip" install --quiet "esphome==$ESPHOME_VERSION" \
  "esptool==$ESPTOOL_VERSION"

cd "$WS"
if [ -f firmware/led_strips/secrets.yaml ]; then
  echo "building the lights board's program (its toolchain downloads the first time)"
  env -u PYTHONPATH "$VENV/bin/esphome" compile firmware/led_strips/led-strips.yaml
else
  echo "NOT building the lights board's program: firmware/led_strips/secrets.yaml is missing"
fi
echo "building the flashlight board's program (its toolchain downloads the first time)"
env -u PYTHONPATH PLATFORMIO_CORE_DIR="$TOOLS/platformio" "$VENV/bin/pio" run -d firmware/flashlight
echo "done: the board tools are in $TOOLS"
