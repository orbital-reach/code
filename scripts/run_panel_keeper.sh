#!/bin/bash
# The station computer's half of the control panel's switches 1 and 2 (D-072):
# panel_keeper, which is panel_driver plus the screens, starting the station,
# and powering this computer off. arm_station's panel/keeper.py says what it
# does; docs/control-panel.md section 11 how it fits together.
#
#   scripts/run_panel_keeper.sh                       # what the session runs
#   scripts/run_panel_keeper.sh --install-autostart   # start it with the desktop
#
# Started with the desktop session, not at boot: it starts the GUI and blanks
# the screens, which need the session's display. With it running,
# run_station.sh leaves the panel to it rather than start a second client,
# which the panel's Pi would swap with this one every few seconds.
#
# Its log: ${TMPDIR:-/tmp}/arm_station_keeper.log; what it starts logs to
# ${TMPDIR:-/tmp}/arm_station_keeper_runs.log.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WS_ROOT="$(dirname "$SCRIPT_DIR")"
PANEL_TOML="${XDG_CONFIG_HOME:-$HOME/.config}/arm_station/panel.toml"
AUTOSTART="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/arm-panel-keeper.desktop"
LOG="${TMPDIR:-/tmp}/arm_station_keeper.log"

if [ "${1:-}" = --install-autostart ]; then
  mkdir -p "$(dirname "$AUTOSTART")"
  sed "s|@WS_ROOT@|$WS_ROOT|g" "$SCRIPT_DIR/panel-keeper.desktop.in" > "$AUTOSTART.tmp" \
    && mv "$AUTOSTART.tmp" "$AUTOSTART" && echo "installed $AUTOSTART"
  exit $?
fi

if [ ! -f "$PANEL_TOML" ]; then
  echo "panel_keeper: no $PANEL_TOML, so no control panel on this machine" >&2
  exit 0
fi

# Wait for the wired address the Fast DDS profile names, as station_env.sh
# applies the profile only while it is there, and the station this starts
# at login should have it, to keep the camera Pi's traffic on the cable
# (camera-pipeline.md s9). But only while the address can still come. In
# the six boots of 2026-11-20 to 12-01 whose wired link came within a
# minute (the onboard port), it came 6.2 to 7.5 s after the boot began, and
# 21.3 s once. So past 30 s of uptime, with no Ethernet device still being
# set up, it is not coming, and this goes on without the profile at once.
# With the Archer's cable out it used to wait the whole two minutes here,
# reading no panel (control-panel.md s14, "Switch 2 slow after a boot"). A
# node with the profile and one without hear each other while the address
# is there (measured on this OptiPlex, 2026-12-01, same section), so a
# station started once the Archer is back still hears this one. Two
# minutes at most, as before.
for _ in $(seq 60); do
  if ( source "$SCRIPT_DIR/station_env.sh" >/dev/null 2>&1
       [ -z "${ARM_DDS_PROFILE:-}" ] || [ -n "${FASTRTPS_DEFAULT_PROFILES_FILE:-}" ] ); then
    break
  fi
  _uptime="$(cut -d. -f1 /proc/uptime 2>/dev/null)"
  if [ "${_uptime:-0}" -ge 30 ]; then
    case "$(nmcli -t -f TYPE,STATE device 2>/dev/null)" in
      *ethernet:connecting*) ;;
      *) break ;;
    esac
  fi
  sleep 2
done
unset _uptime

# ROS first, then this machine's settings (station_env.sh); never set -u
# before ROS is sourced (CLAUDE.md's trap table).
source /opt/ros/jazzy/setup.bash
source "$WS_ROOT/install/setup.bash"
source "$SCRIPT_DIR/station_env.sh"

exec "$WS_ROOT/install/arm_station/lib/arm_station/panel_keeper" --ros-args \
  -p sender_script:="$SCRIPT_DIR/panel_sender.py" \
  -p station_script:="$SCRIPT_DIR/run_station.sh" \
  -p monitors_script:="$SCRIPT_DIR/monitors.sh" \
  > "$LOG" 2>&1 < /dev/null
