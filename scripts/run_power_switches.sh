#!/usr/bin/env bash
#
# POWER SWITCHES: the station's smart plugs, read and switched from a window
# of their own, with the station closed (D-055). This is what its desktop
# icon runs.
#
# For when the station has been force-quit, or will not respond. Its power
# nodes go with it, and the arm, the camera Pi and the room lights are left
# on. The window reads each plug and switches it off the way SHUT DOWN
# would: each computer shut down over ssh first, its plug cut only once it
# has gone quiet. arm_station/power/switches.py has the rules.
#
# Like run_station.sh, it builds its own environment, because an icon reads
# no ~/.bashrc. It needs no ROS graph: only arm_station's Python, ros.env for
# the arm's plug and address (ARM_PLUG_NODE, MYCOBOT_HOST), and lights.toml
# for the lights' plug. Test it the way the icon runs it:
#
#     env -i HOME="$HOME" PATH=/usr/bin:/bin scripts/run_power_switches.sh --check
#
# Usage:
#   scripts/run_power_switches.sh                    # the window
#   scripts/run_power_switches.sh --check            # which plugs; starts and reaches nothing
#   scripts/run_power_switches.sh --install-launcher # icon on the desktop AND in the menu
#
# Its log is APPENDED to ${TMPDIR:-/tmp}/arm_station_power_switches.log, so
# the next click does not empty it (the station's logs hold one launch only:
# docs/station-gui-testing.md s4).
set -eu

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WS_ROOT="$(dirname "$SCRIPT_DIR")"
ROS_DISTRO_SETUP="${ROS_DISTRO_SETUP:-/opt/ros/jazzy/setup.bash}"
DESKTOP_TEMPLATE="$SCRIPT_DIR/power-switches.desktop.in"
DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
DESKTOP_FILE="$DESKTOP_DIR/power-switches.desktop"
LOG="${TMPDIR:-/tmp}/arm_station_power_switches.log"

CHECK_ONLY=0
INSTALL_LAUNCHER=0

while [ $# -gt 0 ]; do
  case "$1" in
    --check) CHECK_ONLY=1; shift ;;
    --install-launcher) INSTALL_LAUNCHER=1; shift ;;
    -h|--help) sed -n '2,27p' "$0"; exit 0 ;;
    *) echo "error: unknown argument $1" >&2; exit 2 ;;
  esac
done

# Said in a box as well when started from the icon: with no terminal, a
# message only on stderr would be a click that does nothing.
die() {
  echo "error: $*" >&2
  if [ "$CHECK_ONLY" -eq 0 ] && [ "$INSTALL_LAUNCHER" -eq 0 ] \
     && { [ -n "${WAYLAND_DISPLAY:-}" ] || [ -n "${DISPLAY:-}" ]; } \
     && command -v zenity >/dev/null 2>&1; then
    zenity --error --title="Power Switches" --no-wrap --no-markup --text="$*" 2>/dev/null || true
  fi
  exit 1
}

# ---- install the desktop entry, then stop ----------------------------------
# The same steps as run_station.sh --install-launcher, which says why each.
if [ "$INSTALL_LAUNCHER" -eq 1 ]; then
  [ -f "$DESKTOP_TEMPLATE" ] || die "$DESKTOP_TEMPLATE is missing."
  mkdir -p "$DESKTOP_DIR"
  sed "s|@WS_ROOT@|$WS_ROOT|g" "$DESKTOP_TEMPLATE" > "$DESKTOP_FILE"
  chmod +x "$DESKTOP_FILE"
  command -v update-desktop-database >/dev/null 2>&1 \
    && update-desktop-database "$DESKTOP_DIR" 2>/dev/null || true
  echo "installed $DESKTOP_FILE"
  echo "  -> $WS_ROOT/scripts/run_power_switches.sh"
  DESKTOP_HOME="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
  if [ -d "$DESKTOP_HOME" ]; then
    ICON="$DESKTOP_HOME/power-switches.desktop"
    cp "$DESKTOP_FILE" "$ICON"
    chmod +x "$ICON"
    # GNOME runs a desktop launcher only once it is marked trusted.
    if command -v gio >/dev/null 2>&1; then
      gio set "$ICON" metadata::trusted true 2>/dev/null \
        && echo "installed $ICON (trusted)" \
        || echo "installed $ICON (could not mark trusted - right-click it and choose Allow Launching)"
    else
      echo "installed $ICON"
      echo "  note: gio is not available, so it is not marked trusted."
      echo "        Right-click it and choose Allow Launching."
    fi
  else
    echo "  (no desktop folder at $DESKTOP_HOME - menu entry only)"
  fi
  exit 0
fi

# ---- the environment a desktop icon does not give us -----------------------
[ -f "$ROS_DISTRO_SETUP" ] || die "$ROS_DISTRO_SETUP not found. Is ROS 2 installed?"
[ -f "$WS_ROOT/install/setup.bash" ] || die "$WS_ROOT/install is missing - run 'colcon build' first."

# ROS's generated setup scripts read unset variables, so -u must be off.
set +u
# shellcheck disable=SC1090
source "$ROS_DISTRO_SETUP"
# shellcheck disable=SC1091
source "$WS_ROOT/install/setup.bash"
set -u

# ros.env: ARM_PLUG_NODE and MYCOBOT_HOST, as run_station.sh hands them to
# arm_power. station_env.sh says why it is read here and not in ~/.bashrc.
# shellcheck source=station_env.sh
source "$SCRIPT_DIR/station_env.sh"

if [ "$CHECK_ONLY" -eq 1 ]; then
  # Imports the installed module and lists what it would show, reading
  # ros.env and lights.toml: no plug, ping or ssh.
  python3 - <<'PYEOF' || die "arm_station's power switches would not load (rebuild arm_station?)"
import os
from arm_station.lights.settings import load_settings
from arm_station.power import switches as sw
from arm_station.power import plug
print(f'ok: arm_station from {os.path.dirname(sw.__file__)}')
print(f'    chip-tool       : {plug.CHIP_TOOL}' + ('' if sw.chip_tool_present() else ' (MISSING)'))
for device in sw.devices(os.environ, load_settings()[0]):
    where = f', computer {device.host}' if device.has_computer else ''
    print(f'    {device.title.lower():<16}: Matter plug node {device.plug_node}{where}')
PYEOF
  echo "    log             : $LOG"
  exit 0
fi

if [ -z "${WAYLAND_DISPLAY:-}" ] && [ -z "${DISPLAY:-}" ]; then
  die "neither WAYLAND_DISPLAY nor DISPLAY is set - the window has nowhere to draw."
fi

echo "=== $(date '+%F %T') power switches started" >> "$LOG"
# Not exec: its exit code is looked at below, and a crash is shown in a box.
set +e
ros2 run arm_station power_switches >> "$LOG" 2>&1 < /dev/null
rc=$?
set -e
echo "=== $(date '+%F %T') power switches exited $rc" >> "$LOG"
if [ "$rc" -ne 0 ]; then
  die "Power Switches stopped with an error ($rc). The end of its log, $LOG:

$(tail -n 12 "$LOG" | cut -c1-160)"
fi
