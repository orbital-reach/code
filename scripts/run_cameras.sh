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
#   2. A CAMERA MUST BE PLUGGED IN AND POWERED BEFORE ITS DRIVER STARTS.
#      /dev/v4l/by-path/ entries appear on plug, so a Pi that boots before its
#      powered hub is switched on has no devices at all. gscam does not treat
#      that as fatal: it logs "Failed to initialize gscam stream!" and then
#      runs forever, publishing nothing. So each camera's driver starts only
#      once its own device is there.
#
# EACH CAMERA IS RUN AND RETRIED ON ITS OWN (2026-10-28). One loop per camera:
# wait for its device, start its launch and a watchdog for it, and when either
# stops, stop that camera and go round again. The others are not touched. It
# used to be one launch for every camera, and any one camera stopping, or
# missing at start, restarted or held up all of them: switching one camera off
# at the hub blacked out every tile. A full reset is RESTART CAMERAS's job.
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
#   scripts/run_cameras.sh --print-service   # print that unit, install nothing
#                                            # (scripts/new_camera_pi_setup.py
#                                            # installs it with its own sudo)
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
# A camera's own retry, after it stops. Not bounded: a camera switched off at
# the hub is waited for as long as it is off, and says so once in the journal.
RETRY_S="${ARM_CAMERA_RETRY_S:-5}"

CHECK_ONLY=0
WITH_WATCHDOG=1
INSTALL_SERVICE=0
PRINT_SERVICE=0

while [ $# -gt 0 ]; do
  case "$1" in
    --check) CHECK_ONLY=1; shift ;;
    --no-watchdog) WITH_WATCHDOG=0; shift ;;
    --install-service) INSTALL_SERVICE=1; shift ;;
    --print-service) PRINT_SERVICE=1; shift ;;
    -h|--help) sed -n '2,/^set -eu$/p' "$0" | sed '$d'; exit 0 ;;
    *) echo "run_cameras.sh: unknown argument: $1" >&2; exit 2 ;;
  esac
done

say() { echo "run_cameras: $*"; }
die() { echo "run_cameras: $*" >&2; exit 1; }

# --- the systemd unit -------------------------------------------------------

# The unit, for the user running this. Printed, not installed: install_service
# and new_camera_pi_setup.py both take it from here, so there is one copy.
service_unit() {
  cat <<UNIT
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
# active local seat. At a GDM login prompt that is the user gdm, so a service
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
}

install_service() {
  [ -w /etc/systemd/system ] || [ "$(id -u)" = 0 ] || say 'this needs sudo'
  local unit
  unit="$(mktemp)"
  service_unit > "$unit"
  sudo install -m 0644 "$unit" "$SERVICE_PATH"
  rm -f "$unit"
  sudo systemctl daemon-reload
  sudo systemctl enable --now "$SERVICE_NAME"
  say "installed and started $SERVICE_NAME"
  say "watch it with:  journalctl -u $SERVICE_NAME -f"
}

if [ "$PRINT_SERVICE" = 1 ]; then
  service_unit
  exit 0
fi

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

# --- 2. the cameras ---------------------------------------------------------

# Asks cameras.launch.py itself which cameras it will open, rather than parsing
# cameras.yaml a second time here. One parser, so this cannot drift from what
# actually gets launched. One "id device" line per camera.
camera_list() {
  PYTHONDONTWRITEBYTECODE=1 python3 - "$LAUNCH_FILE" <<'PY'
import importlib.util
import sys

spec = importlib.util.spec_from_file_location('cameras_launch', sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
for camera in module.usb_cameras():
    print(camera['id'], camera['device'])
PY
}

# Present is not the same as openable, and the difference is invisible in
# gscam's error. /dev/video* is root:video 0660 and access on a desktop install
# comes from a logind ACL for the active seat, so a service at a login prompt is
# denied while the same path works by hand from a logged-in session.
openable() {
  local device="$1"
  [ -r "$device" ] && [ -w "$device" ]
}

denied() {
  echo "cannot open $1: Permission denied. /dev/video* is root:video 0660 and $(id -un) is not in the video group, so access depends on a logind ACL for whoever holds the local seat. Fix it for good with: sudo usermod -aG video $(id -un)"
}

# --check: every camera present and openable, right now.
check_cameras() {
  local id device bad=0
  while read -r id device; do
    if [ ! -e "$device" ]; then
      say "$id: MISSING $device - is it plugged in, and its hub port switched on?"
      bad=1
    elif ! openable "$device"; then
      say "$id: $(denied "$device")"
      bad=1
    else
      say "$id: present, $device"
    fi
  done <<< "$CAMERAS"
  return "$bad"
}

# One camera, forever: wait for its device, run it, and when its launch or its
# watchdog stops, stop the other and go round again.
#
# set -m PUTS EACH LAUNCH IN A PROCESS GROUP OF ITS OWN, led by $!, so the
# whole group can be signalled. SIGTERM to `ros2 launch` alone ends it without
# stopping its node (mycobot-teleop-investigation.md lesson 33), which would
# leave a gscam holding the camera for the next round to collide with.
camera_loop() {
  local id="$1" device="$2" told=0 status
  launch_pid=
  watchdog_pid=
  set -m
  trap 'stop_camera; exit 0' TERM INT
  while :; do
    if [ ! -e "$device" ]; then
      [ "$told" = 1 ] || say "$id: waiting for $device - is it plugged in, and its hub port switched on? The other cameras carry on."
      told=1
      sleep 2
      continue
    fi
    told=0
    if ! openable "$device"; then
      say "$id: $(denied "$device")"
      sleep 30
      continue
    fi
    say "$id: starting"
    # shellcheck disable=SC2086
    ros2 launch arm_bringup camera.launch.xml source:=usb camera:="$id" $SIZE_ARGS < /dev/null &
    launch_pid=$!
    "$WATCHDOG" --camera "$id" < /dev/null &
    watchdog_pid=$!
    set +e
    wait -n "$launch_pid" "$watchdog_pid"
    status=$?
    set -e
    stop_camera
    say "$id: stopped ($status); retrying in ${RETRY_S}s. The other cameras are not touched."
    sleep "$RETRY_S"
  done
}

stop_camera() {
  local i
  if [ -n "$watchdog_pid" ]; then
    kill "$watchdog_pid" 2>/dev/null || true
  fi
  if [ -n "$launch_pid" ]; then
    kill -TERM -- "-$launch_pid" 2>/dev/null || true
    # Up to 10 s for the group to go, then KILL whatever is left of it.
    for i in 1 2 3 4 5 6 7 8 9 10; do
      kill -0 -- "-$launch_pid" 2>/dev/null || break
      sleep 1
    done
    kill -KILL -- "-$launch_pid" 2>/dev/null || true
  fi
  wait 2>/dev/null || true
  launch_pid=
  watchdog_pid=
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
# Which cameras are this board's: those whose `host` in cameras.yaml is its
# ARM_CAMERA_HOST, from ros.env (D-077). Unset is the first camera Pi's `pi`.
say "this board is host ${ARM_CAMERA_HOST:-pi} in cameras.yaml"

# The picture size, from this machine's ros.env, so trying another is an edit
# there and a restart rather than a code change. Unset, the launch default
# (640x480) applies. Whole numbers only: anything else is ignored, loudly,
# rather than handed to the driver. A camera that gives its own image_width
# and image_height in cameras.yaml keeps those (cameras.launch.py's
# camera_options): the corner cameras have no 1600x1200 at all.
SIZE_ARGS=
if [ -n "${ARM_CAMERA_WIDTH:-}${ARM_CAMERA_HEIGHT:-}" ]; then
  if [[ "${ARM_CAMERA_WIDTH:-}" =~ ^[1-9][0-9]*$ && "${ARM_CAMERA_HEIGHT:-}" =~ ^[1-9][0-9]*$ ]]; then
    SIZE_ARGS="image_width:=$ARM_CAMERA_WIDTH image_height:=$ARM_CAMERA_HEIGHT"
    say "picture size from ros.env: ${ARM_CAMERA_WIDTH}x${ARM_CAMERA_HEIGHT}, for each camera without its own in cameras.yaml"
  else
    say "WARNING: ARM_CAMERA_WIDTH and ARM_CAMERA_HEIGHT must both be whole numbers; ignoring them, launch default size"
  fi
fi
[ -n "${FASTRTPS_DEFAULT_PROFILES_FILE:-}" ] || \
  say 'WARNING: no DDS profile applied - ROS will use every interface, Wi-Fi included'

CAMERAS="$(camera_list)" || die 'could not read the camera list from cameras.launch.py'
if [ -z "$CAMERAS" ]; then
  say "no usb cameras with host ${ARM_CAMERA_HOST:-pi} in cameras.yaml; nothing to start"
  exit 0
fi

if [ "$CHECK_ONLY" = 1 ]; then
  check_cameras || die 'check failed: a camera is missing or cannot be opened (above)'
  say 'check passed; starting nothing'
  exit 0
fi

# --- 4. run -----------------------------------------------------------------

if [ "$WITH_WATCHDOG" = 0 ]; then
  # Debugging only: every camera in one launch, nothing retried.
  say 'starting every camera in one launch, no watchdog'
  exec ros2 launch arm_bringup camera.launch.xml source:=usb
fi

LOOP_PIDS=

cleanup() {
  local pid
  trap - TERM INT EXIT
  for pid in $LOOP_PIDS; do
    kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
# A stop is not a failure: exit 0 straight from the trap, or the `wait -n`
# below returns and reports the loops it just stopped as a bug.
trap 'cleanup; exit 0' TERM INT
trap cleanup EXIT

while read -r id device; do
  camera_loop "$id" "$device" < /dev/null &
  LOOP_PIDS="$LOOP_PIDS $!"
done <<< "$CAMERAS"
say "running $(echo "$CAMERAS" | wc -l) camera(s), each retried on its own"

# A camera loop never ends by itself, so one that does is a bug in this script:
# exit, and systemd starts everything again. set +e around it: `wait -n`
# returns the exited job's status, and under `set -e` a non-zero one would kill
# this script before STATUS is ever read.
set +e
# shellcheck disable=SC2086
wait -n $LOOP_PIDS
STATUS=$?
set -e
say "a camera loop ended ($STATUS), which it never should; exiting so the supervisor restarts the stack"
exit 1
