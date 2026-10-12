#!/usr/bin/env bash
#
# Turn the camera Pi on from a clean halt, by power-cycling the Matter smart
# plug its power brick is plugged into (docs/remote-power.md section 15).
#
#     scripts/pi_wake.sh            # check, cycle the plug, report whether the Pi answers
#
# Halt the Pi first with `sudo shutdown -h now`. Until 2026-10-11 this pressed
# an ESP32 relay on GPIO3, which did nothing to a running Pi. CUTTING POWER IS
# NOT LIKE THAT: on a Pi still writing to its SD card it can corrupt it. So
# this refuses while the Pi answers ping, and before cutting it waits until
# the Pi has been silent for HALT_SETTLE_S, the same margin the station's
# RESTART CAMERAS uses (arm_station/power/sequence.py). A plug that is already
# off is simply switched on.
#
# chip-tool's output must go through a pipe, never a file: the snap is denied
# any file it inherits, prints nothing, and still exits 0. So every answer is
# read from $(...) and judged by its content, never by the exit code.
#
# Override with CAMERA_PI_HOST, PLUG_NODE (Matter node id, default 1) or
# CHIP_TOOL.
#
# One chip-tool at a time on this host: every call takes the lock the
# station's power nodes take (arm_station/power/plug.py, CHIP_TOOL_LOCK), so
# this cannot share chip-tool's state files with them mid-run. `flock -o`, so
# chip-tool does not inherit the lock file: the snap is denied any file it
# inherits.

set -euo pipefail

pi=${CAMERA_PI_HOST:-192.168.0.246}
node=${PLUG_NODE:-1}
chip_tool=${CHIP_TOOL:-/snap/bin/chip-tool}
lock="$HOME/.cache/arm_station/chip-tool.lock"
mkdir -p "$(dirname "$lock")"
HALT_SETTLE_S=30
OFF_S=5

answers() { ping -c1 -W1 "$pi" >/dev/null 2>&1; }

plug_state() {      # prints on, off, or unknown
  local out
  out=$(flock -o "$lock" "$chip_tool" onoff read on-off "$node" 1 2>&1 | sed 's/\x1b\[[0-9;]*m//g' || true)
  case $(grep -o 'Data = \(true\|false\),' <<<"$out" | head -1) in
    'Data = true,') echo on ;;
    'Data = false,') echo off ;;
    *) echo unknown ;;
  esac
}

switch() {          # switch on|off; fails unless the plug reports SUCCESS
  local out
  out=$(flock -o "$lock" "$chip_tool" onoff "$1" "$node" 1 2>&1 | sed 's/\x1b\[[0-9;]*m//g' || true)
  grep -q 'status = 0x00 (SUCCESS)' <<<"$out"
}

if [[ ! -x $chip_tool ]]; then
  echo "pi_wake: no $chip_tool - see docs/remote-power.md section 15" >&2
  exit 1
fi

state=$(plug_state)
case $state in
  unknown)
    echo "pi_wake: the plug (Matter node $node) did not answer - is it powered and on arm-wireless?" >&2
    exit 1 ;;
  off)
    echo "pi_wake: the plug is off; switching it on" ;;
  on)
    if answers; then
      echo "pi_wake: $pi answers ping, so it is running. Not cutting its power." >&2
      echo "pi_wake: halt it first: ssh orbitalreach@$pi sudo shutdown -h now" >&2
      exit 1
    fi
    echo "pi_wake: making sure $pi stays silent for ${HALT_SETTLE_S}s before cutting power..."
    deadline=$((SECONDS + HALT_SETTLE_S))
    while ((SECONDS < deadline)); do
      if answers; then
        echo "pi_wake: $pi answered again, so it is running. Not cutting its power." >&2
        exit 1
      fi
      sleep 1
    done
    switch off || { echo "pi_wake: the plug did not confirm OFF; nothing changed" >&2; exit 1; }
    echo "pi_wake: plug off; on again in ${OFF_S}s"
    sleep "$OFF_S" ;;
esac

for try in 1 2 3; do
  if switch on; then
    echo "pi_wake: plug on. The Pi answers ping about 40 s later; then try: ping $pi"
    exit 0
  fi
  echo "pi_wake: the plug did not confirm ON (try $try of 3)" >&2
done
echo "pi_wake: THE PLUG MAY BE LEFT OFF, and the Pi with no power. Check it by hand: $chip_tool onoff read on-off $node 1" >&2
exit 1
