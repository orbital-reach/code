#!/bin/bash
# The station computer's half of the control panel's switches 1 and 2 (D-071):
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
# will only apply the profile while it is there: started before DHCP has
# answered, this would come up without it and the station, started later,
# with it (camera-pipeline.md s9). Two minutes at most, then on regardless.
for _ in $(seq 60); do
  if ( source "$SCRIPT_DIR/station_env.sh" >/dev/null 2>&1
       [ -z "${ARM_DDS_PROFILE:-}" ] || [ -n "${FASTRTPS_DEFAULT_PROFILES_FILE:-}" ] ); then
    break
  fi
  sleep 2
done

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
