#!/usr/bin/env bash
#
# Bring the camera Pi's cameras up, and keep them up. This is what systemd runs.
#
# WHY A SCRIPT AND NOT JUST ExecStart=ros2 launch: three things have to be true
# before that command can work, none of them are true at boot, and each fails
# differently and quietly.
#
#   1. THE WIRED ADDRESS MUST BE UP FIRST. scripts/station_env.sh applies the
#      Fast DDS profile only if every <address> in it is on this machine AT THE
#      MOMENT IT IS SOURCED, and a node keeps whatever it started with. Sourced
#      one second before DHCP answers, the profile is silently skipped and the
#      cameras publish over Wi-Fi as well as the switch - which is not an error
#      anywhere, just a third of the video going the slow way (measured
#      2026-09-28). At boot that race is the normal case, not the rare one.
#
#   2. THE CAMERAS MUST BE PLUGGED IN AND POWERED. /dev/v4l/by-path/ entries
#      appear on plug, so a Pi that boots before its powered hub is switched on
#      has no devices at all. gscam does not treat that as fatal: it logs
#      "Failed to initialize gscam stream!" and then runs forever, publishing
#      nothing. So waiting here, and failing if they never arrive, is what
#      turns "silently dead" into "systemd retries until the hub is on".
#
#   3. NOTHING IS SOURCED FOR A SERVICE. No ROS_DISTRO, no overlay, no
#      ~/.bashrc - the same trap run_station.sh documents for a desktop icon.
#      Every path here is absolute on purpose.
#
# TEST IT THE WAY SYSTEMD WILL RUN IT, never from your own terminal, where your
# shell has already done the work for it:
#
#     env -i HOME="$HOME" PATH=/usr/bin:/bin scripts/run_cameras.sh --check
#
# Usage:
#   scripts/run_cameras.sh                  # what systemd runs
#   scripts/run_cameras.sh --check          # verify everything, start nothing
#   scripts/run_cameras.sh --no-watchdog    # launch only, for debugging
#   scripts/run_cameras.sh --install-service # install + enable the systemd unit
set -eu

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WS_ROOT="$(dirname "$SCRIPT_DIR")"
ROS_DISTRO_SETUP="${ROS_DISTRO_SETUP:-/opt/ros/jazzy/setup.bash}"
OVERLAY_SETUP="$WS_ROOT/install/setup.bash"
STATION_ENV="$SCRIPT_DIR/station_env.sh"
WATCHDOG="$SCRIPT_DIR/camera_watchdog.py"
LAUNCH_FILE="$WS_ROOT/src/arm_bringup/launch/cameras.launch.py"
SERVICE_NAME="arm-cameras.service"
SERVICE_PATH="/etc/systemd/system/$SERVICE_NAME"

# Bounded, because systemd retrying the whole script is a better loop than one
# hidden inside it: each attempt leaves a dated line in the journal saying what
# was missing, and `systemctl status` shows the failure instead of "running".
WAIT_ADDRESS_S="${ARM_WAIT_ADDRESS_S:-45}"
WAIT_DEVICES_S="${ARM_WAIT_DEVICES_S:-30}"

CHECK_ONLY=0
WITH_WATCHDOG=1
INSTALL_SERVICE=0

while [ $# -gt 0 ]; do
  case "$1" in
    --check) CHECK_ONLY=1; shift ;;
    --no-watchdog) WITH_WATCHDOG=0; shift ;;
    --install-service) INSTALL_SERVICE=1; shift ;;
    -h|--help) sed -n '2,36p' "$0"; exit 0 ;;
    *) echo "run_cameras.sh: unknown argument: $1" >&2; exit 2 ;;
  esac
done

say() { echo "run_cameras: $*"; }
die() { echo "run_cameras: $*" >&2; exit 1; }

# --- the systemd unit -------------------------------------------------------

install_service() {
  [ -w /etc/systemd/system ] || [ "$(id -u)" = 0 ] || say 'this needs sudo'
  local unit
  unit="$(mktemp)"
  cat > "$unit" <<UNIT
[Unit]
Description=Arm exhibit camera capture (docs/camera-pi-runbook.md)
Documentation=file://$WS_ROOT/docs/camera-pi-runbook.md
# The wired link must exist before the DDS profile can be applied; see the
# header of run_cameras.sh. network-online is not a guarantee that DHCP has
# answered on eth0, which is why the script waits as well.
After=network-online.target
Wants=network-online.target
# Never give up. The default is 5 starts in 10s then a permanent stop, and a
# permanent stop here means an exhibit that is dark until someone notices.
StartLimitIntervalSec=0

[Service]
Type=simple
User=$(id -un)
# WITHOUT THIS THE CAMERAS ARE PERMISSION DENIED AT BOOT. /dev/video* is
# root:video 0660, and on a desktop install nobody is in the video group -
# access comes from an ACL that systemd-logind grants to whoever holds the
# active local seat. At a GDM login prompt that is the user `gdm`, so a service
# starting at boot is locked out, and gscam reports only "Failed to initialize
# gscam stream!". Naming the group here makes access a property of the service
# rather than of who happens to be sitting at the screen.
SupplementaryGroups=video
ExecStart=$SCRIPT_DIR/run_cameras.sh
# Restart=always, not on-failure: gscam exits 0 in cases where it has still
# stopped producing frames, and the watchdog's own clean stop is an exit 1
# that must also lead to a restart.
Restart=always
RestartSec=5
# ros2 launch spawns the drivers as children; the whole cgroup goes.
KillMode=control-group
TimeoutStopSec=20

[Install]
WantedBy=multi-user.target
UNIT
  sudo install -m 0644 "$unit" "$SERVICE_PATH"
  rm -f "$unit"
  sudo systemctl daemon-reload
  sudo systemctl enable --now "$SERVICE_NAME"
  say "installed and started $SERVICE_NAME"
  say "watch it with:  journalctl -u $SERVICE_NAME -f"
}

if [ "$INSTALL_SERVICE" = 1 ]; then
  install_service
  exit 0
fi

# --- 1. wait for the wired address ------------------------------------------

# The addresses the DDS profile names, read from the same ros.env that
# station_env.sh reads, so there is one place that says which link ROS uses.
dds_addresses() {
  local env_file="${XDG_CONFIG_HOME:-$HOME/.config}/arm_station/ros.env"
  [ -f "$env_file" ] || return 0
  local profile
  profile="$(sed -n 's/^ARM_DDS_PROFILE=//p' "$env_file" | tail -1)"
  [ -n "$profile" ] || return 0
  profile="${profile/#\~\//$HOME/}"
  [ -f "$profile" ] || return 0
  sed -n 's:.*<address>\([^<]*\)</address>.*:\1:p' "$profile"
}

have_address() {
  local want="$1" have
  have=" $(hostname -I 2>/dev/null || true) "
  case "$have" in *" $want "*) return 0 ;; *) return 1 ;; esac
}

wait_for_addresses() {
  local addrs missing deadline
  addrs="$(dds_addresses)"
  if [ -z "$addrs" ]; then
    say 'no Fast DDS profile configured; not waiting for a wired address'
    return 0
  fi
  deadline=$(( $(date +%s) + WAIT_ADDRESS_S ))
  while :; do
    missing=''
    for addr in $addrs; do
      have_address "$addr" || missing="$missing $addr"
    done
    [ -z "$missing" ] && { say "wired address up:$(echo "$addrs" | tr '\n' ' ')"; return 0; }
    [ "$(date +%s)" -ge "$deadline" ] && \
      die "no wired address after ${WAIT_ADDRESS_S}s (missing:$missing). The DDS profile names an address this machine does not have, so ROS would fall back to every interface including Wi-Fi. Check the cable and the switch."
    sleep 2
  done
}

# --- 2. wait for the cameras ------------------------------------------------

# Asks cameras.launch.py itself which devices it will open, rather than parsing
# cameras.yaml a second time here. One parser, so this cannot drift from what
# actually gets launched.
camera_devices() {
  PYTHONDONTWRITEBYTECODE=1 python3 - "$LAUNCH_FILE" <<'PY'
import importlib.util
import sys

spec = importlib.util.spec_from_file_location('cameras_launch', sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
for camera in module.usb_cameras():
    print(camera['device'])
PY
}

wait_for_devices() {
  local devices missing deadline
  devices="$(camera_devices)" || die 'could not read the camera list from cameras.launch.py'
  if [ -z "$devices" ]; then
    say 'no usb cameras declared in cameras.yaml; nothing to start'
    exit 0
  fi
  deadline=$(( $(date +%s) + WAIT_DEVICES_S ))
  while :; do
    missing=''
    for device in $devices; do
      [ -e "$device" ] || missing="$missing $device"
    done
    if [ -z "$missing" ]; then
      say "all cameras present: $(echo "$devices" | tr '\n' ' ')"
      # Present is not the same as openable, and the difference is invisible
      # in gscam's error. /dev/video* is root:video 0660 and access on a
      # desktop install comes from a logind ACL for the active seat, so a
      # service at a login prompt is denied while the same path works by hand
      # from a logged-in session. Say which it is, here, once.
      for device in $devices; do
        [ -r "$device" ] && [ -w "$device" ] && continue
        die "cannot open $device: Permission denied. /dev/video* is root:video 0660 and $(id -un) is not in the video group, so access depends on a logind ACL for whoever holds the local seat. Fix it for good with: sudo usermod -aG video $(id -un)"
      done
      return 0
    fi
    [ "$(date +%s)" -ge "$deadline" ] && \
      die "camera device missing after ${WAIT_DEVICES_S}s:$missing - is the powered hub switched on? Exiting so the supervisor retries; gscam would sit there publishing nothing."
    sleep 2
  done
}

# --- 3. the environment -----------------------------------------------------

[ -f "$ROS_DISTRO_SETUP" ] || die "no ROS at $ROS_DISTRO_SETUP"
[ -f "$OVERLAY_SETUP" ] || die "no workspace overlay at $OVERLAY_SETUP - run colcon build"
[ -x "$WATCHDOG" ] || die "no watchdog at $WATCHDOG"

set +u
# shellcheck disable=SC1090
. "$ROS_DISTRO_SETUP"
# shellcheck disable=SC1090
. "$OVERLAY_SETUP"
set -u

wait_for_addresses
# Sourced AFTER the address is up, which is the whole point of waiting: the
# profile is applied or skipped once, here, and every node inherits that.
set +u
# shellcheck disable=SC1090
. "$STATION_ENV"
set -u

say "ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-unset} profile=${FASTRTPS_DEFAULT_PROFILES_FILE:-none}"
[ -n "${FASTRTPS_DEFAULT_PROFILES_FILE:-}" ] || \
  say 'WARNING: no DDS profile applied - ROS will use every interface, Wi-Fi included'

wait_for_devices

if [ "$CHECK_ONLY" = 1 ]; then
  say 'check passed; starting nothing'
  exit 0
fi

# --- 4. run -----------------------------------------------------------------

LAUNCH_PID=
WATCHDOG_PID=

cleanup() {
  trap - TERM INT EXIT
  [ -n "$WATCHDOG_PID" ] && kill "$WATCHDOG_PID" 2>/dev/null || true
  [ -n "$LAUNCH_PID" ] && kill "$LAUNCH_PID" 2>/dev/null || true
  wait 2>/dev/null || true
}
trap cleanup TERM INT EXIT

say 'starting the cameras'
ros2 launch arm_bringup camera.launch.xml source:=usb &
LAUNCH_PID=$!

if [ "$WITH_WATCHDOG" = 0 ]; then
  wait "$LAUNCH_PID"
  exit $?
fi

"$WATCHDOG" &
WATCHDOG_PID=$!

# Whichever stops first ends the unit, and systemd starts it again. The launch
# exiting is the ordinary crash; the watchdog exiting means the launch is still
# up but has stopped producing frames, which is the case nothing else catches.
# set +e around it: `wait -n` returns the exited job's status, and under
# `set -e` a non-zero one would kill this script before STATUS is ever read -
# losing the exit code that tells systemd what happened.
set +e
wait -n "$LAUNCH_PID" "$WATCHDOG_PID"
STATUS=$?
set -e
say "exiting with $STATUS so the supervisor restarts the stack"
exit "$STATUS"
