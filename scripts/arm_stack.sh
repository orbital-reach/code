#!/usr/bin/env bash
#
# The arm half of the station's control stack: which backend runs, started and
# stopped by PID, never by name.
#
#     scripts/arm_stack.sh real     # stop what runs; start the relay and the real-arm stack
#     scripts/arm_stack.sh mock     # stop what runs (stack, then relay); start the mock stack
#     scripts/arm_stack.sh stop     # stop the stack, then the relay
#     scripts/arm_stack.sh status   # print real, mock or none
#
# TWO USERS. run_station.sh SOURCES this file for its functions and starts the
# stack with them when the icon opens. arm_power, the station's TURN ARM ON /
# TURN ARM OFF, RUNS it to swap the backend while the station stays up. `real`
# exits 0 on the real arm and 3 when the arm could not be reached and it fell
# back to mock, which is D-021's behaviour at launch, unchanged.
#
# WHY POWER-ON IS A WHOLE NEW STACK, not a reconnect (D-024): mycobot_bridge
# has no reconnect, and its divergence guard is armed only until its first
# accepted command. A controller still holding the last target would drive a
# freshly powered arm to it - the 75-degree move nobody asked for on
# 2026-10-01. A fresh stack is the path the icon already uses: relay, then the
# bridge, then the controller spawners delayed until it publishes.
#
# BY PID (CLAUDE.md: signal the PID you captured at launch, never a pattern).
# run_robot.sh's PID, the ssh session carrying the relay, and which backend is
# up, live in $TMPDIR. Stopping run_robot.sh is SIGTERM to it alone: its own
# cleanup() then stops its launch group, as it does under the icon. The STACK
# goes first and the RELAY last, because the bridge puts the arm's refresh
# mode back through the relay on its way out.

# Set when sourced by run_station.sh; worked out when run on its own.
SCRIPT_DIR="${SCRIPT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"

arm_state_file() { printf '%s/arm_station_%s\n' "${TMPDIR:-/tmp}" "$1"; }

arm_die() { echo "error: $*" >&2; exit 1; }

# What is on the flange, as description args (D-031). none,
# flexible_gripper and adaptive_gripper (D-063) are end effectors. lidar is
# NO end effector plus the lidar
# mount, because every launch file reads "end_effector is not none" as "a
# gripper to drive", and magnet the same with the magnet mount (D-037).
# camera_mount none: no wrist bracket is fitted.
tool_args() {
  case "$1" in
    none|flexible_gripper|adaptive_gripper) TOOL_ARGS=(end_effector:="$1" camera_mount:=none) ;;
    lidar) TOOL_ARGS=(end_effector:=none camera_mount:=none lidar_mount:=rplidar_c1) ;;
    magnet) TOOL_ARGS=(end_effector:=none camera_mount:=none magnet_mount:=adafruit_3872) ;;
    *) arm_die "ARM_END_EFFECTOR=$1 is not a tool the station knows. Use none, flexible_gripper, adaptive_gripper, lidar or magnet." ;;
  esac
  # The real arm camera stays on the flange whatever tool is on it
  # (arm_description/config/camera_mounts/arducam_flange.yaml): its frames
  # only, so tags it sees are placed relative to the arm. ARM_WRIST_CAMERA
  # in ros.env, none to leave it out.
  TOOL_ARGS+=(wrist_camera:="${ARM_WRIST_CAMERA:-arducam_flange}")
}

# Which arm. ONE knob still selects the backend: robot.launch.xml derives the
# bridge and the delayed controller spawners from hardware_plugin, so this
# only has to pass the plugin - and say where the arm is.
select_arm() {
  ARM_HARDWARE="${ARM_HARDWARE:-mock}"
  ROBOT_ARGS=()
  case "$ARM_HARDWARE" in
    mock)
      # The arm on the screen carries whatever the station says is on the
      # flange (D-031), so a tool switch shows on it too. It stands in for
      # the real arm, so GO HOME and GO TO REST POSE take it where the real
      # arm's would: the real arm's poses, and the ones SET HOME and SET
      # REST POSE saved for it, read only - robot.launch.xml lets only the
      # real arm's stack write them (D-035; 2026-11-02). With nothing said
      # - a development machine - robot.launch.xml's own defaults.
      if [ -n "${ARM_END_EFFECTOR:-}" ]; then
        tool_args "$ARM_END_EFFECTOR"
        ROBOT_ARGS=("${TOOL_ARGS[@]}"
                    real_arm_poses:=true
                    park_store:="${XDG_CONFIG_HOME:-$HOME/.config}/arm_station/rest_poses.yaml")
      fi
      ;;
    mycobot)
      # What is on the flange: ARM_END_EFFECTOR in ros.env, none (a bare
      # flange) unless it says a gripper. It has to match the arm. A
      # description with a gripper that is not fitted draws one that is not
      # there and moves teleop's tip ~105 mm out from the real flange; a
      # fitted gripper the description does not have is invisible to the
      # body guard. With either gripper the bridge drives it too
      # (docs/gripper-handoff.md; the adaptive one, docs/adaptive-gripper.md).
      # lidar (D-031): the lidar on the flange, its own PARK pose.
      ARM_END_EFFECTOR="${ARM_END_EFFECTOR:-none}"
      tool_args "$ARM_END_EFFECTOR"
      # Where SET REST POSE keeps the rest poses it sets, one per tool
      # (D-035). Only this stack writes it; the screen arm's (mock, above)
      # reads it, so a pose set on the screen arm never becomes the real
      # one's. power/rest_pose.py names the same file.
      ROBOT_ARGS=(hardware_plugin:=joint_state_topic_hardware_interface/JointStateTopicSystem
                  "${TOOL_ARGS[@]}"
                  park_store:="${XDG_CONFIG_HOME:-$HOME/.config}/arm_station/rest_poses.yaml")
      # The enclosure's door holds the arm still unless it is reported shut
      # (D-061, amended 2026-11-30), where a board reads it: the flashlight's
      # ESP32, which run_station.sh drives only while flashlight.toml exists.
      # Without one nothing says the door is shut, so nothing holds the arm.
      if [ -f "${XDG_CONFIG_HOME:-$HOME/.config}/arm_station/flashlight.toml" ]; then
        ROBOT_ARGS+=(door_freeze:=true)
      fi
      [ -n "${MYCOBOT_HOST:-}" ] || arm_die "ARM_HARDWARE=mycobot, but no MYCOBOT_HOST says where the arm is.
       Set it in ${ARM_STATION_ROS_ENV:-~/.config/arm_station/ros.env} (docs/mycobot-hardware.md section 2)."
      ;;
    *) arm_die "ARM_HARDWARE=$ARM_HARDWARE is not an arm this script knows. Use mock or mycobot." ;;
  esac
}

# The arm's TCP relay, started here so that the icon brings up everything. It
# is piped in over ssh and writes nothing on the arm (scripts/jetson_relay.py),
# and its own session, so closing the terminal does not end it before the
# bridge is done with it - stop_relay ends it, after the stack.
ARM_SSH=(ssh -o BatchMode=yes -o ConnectTimeout=5 "er@${MYCOBOT_HOST:-}")
relay_listening() {
  "${ARM_SSH[@]}" "ss -tlnH | grep -q ':${MYCOBOT_PORT:-9000} '" 2>/dev/null
}
# The exhibit must still run when the arm is unplugged or has gone home, so a
# missing arm is a loud warning and mock hardware, never a station that will
# not open. The terminal the icon opens is where whoever is standing there
# reads it. Any relay this script half-started is stopped first.
arm_fallback() {
  echo "warning: $1." >&2
  echo "         Running on MOCK hardware instead: the station works, the arm will not move." >&2
  echo "         Is the arm powered on, and on the switch? docs/mycobot-hardware.md section 2." >&2
  if [ -n "${RELAY_PID:-}" ]; then
    kill -TERM "$RELAY_PID" 2>/dev/null || true
    RELAY_PID=
    rm -f "$(arm_state_file relay.pid)"
  fi
  ARM_HARDWARE=mock
  ROBOT_ARGS=()
}
start_arm() {
  if ! "${ARM_SSH[@]}" true 2>/dev/null; then
    arm_fallback "cannot reach the arm's computer at $MYCOBOT_HOST over ssh"
    return
  fi
  if relay_listening; then
    echo "the arm's relay is already running; using it."
    return
  fi
  echo "starting the arm's relay on $MYCOBOT_HOST..."
  setsid "${ARM_SSH[@]}" '/usr/bin/python3 -' < "$SCRIPT_DIR/jetson_relay.py" \
    > "${TMPDIR:-/tmp}/arm_station_relay.log" 2>&1 &
  RELAY_PID=$!
  echo "$RELAY_PID" > "$(arm_state_file relay.pid)"
  for _ in $(seq 20); do
    relay_listening && return
    if ! kill -0 "$RELAY_PID" 2>/dev/null; then
      arm_fallback "the arm's relay stopped at once (see ${TMPDIR:-/tmp}/arm_station_relay.log)"
      return
    fi
    sleep 0.5
  done
  arm_fallback "the arm's relay never started listening (see ${TMPDIR:-/tmp}/arm_station_relay.log)"
}

# The recorded PID, only if that process is still the one recorded: a stale
# file must never get an unrelated process signalled. $2 is a word its
# command line has to contain.
recorded_pid() {
  local file pid
  file="$(arm_state_file "$1")"
  [ -f "$file" ] || return 1
  pid="$(cat "$file" 2>/dev/null)"
  case "$pid" in '' | *[!0-9]*) return 1 ;; esac
  case "$(ps -o args= -p "$pid" 2>/dev/null)" in
    *"$2"*) echo "$pid" ;;
    *) return 1 ;;
  esac
}

# The control stack, in a session of its own, with the args select_arm and
# start_arm settled on. rviz off: the station starts its own RViz for the ARM
# VIEW (D-018), on a config without the joint-edit rings, and a second one
# would only cost frames. keyboard off: the on-screen panel is the operator's
# input, and a second /joy publisher would fight it. RUN_ROBOT_STRAYS=stack:
# run_robot.sh refuses to start over a running stack, and must not count the
# station's twin (D-019, its own Gazebo) as one.
start_stack() {
  RUN_ROBOT_STRAYS=stack setsid "$SCRIPT_DIR/run_robot.sh" rviz:=false keyboard:=false \
    ${ROBOT_ARGS[@]+"${ROBOT_ARGS[@]}"} \
    > "${TMPDIR:-/tmp}/arm_station_stack.log" 2>&1 < /dev/null &
  echo "$!" > "$(arm_state_file stack.pid)"
  if [ "$ARM_HARDWARE" = mycobot ]; then
    echo real > "$(arm_state_file stack.mode)"
  else
    echo mock > "$(arm_state_file stack.mode)"
  fi
}

# Wait up to $2 seconds for PID $1 to exit. 0 once it has.
wait_gone() {
  local i
  for i in $(seq "$(( $2 * 4 ))"); do
    kill -0 "$1" 2>/dev/null || return 0
    sleep 0.25
  done
  ! kill -0 "$1" 2>/dev/null
}

# SIGTERM to run_robot.sh alone; its cleanup() stops its group, giving the
# nodes ~5 s and then insisting. Fails, rather than starting a second stack
# over it, if it is still there after that.
stop_stack() {
  local pid
  if pid="$(recorded_pid stack.pid run_robot.sh)"; then
    kill -TERM "$pid" 2>/dev/null || true
    if ! wait_gone "$pid" 15; then
      echo "error: the control stack (run_robot.sh, PID $pid) did not stop" >&2
      return 1
    fi
  fi
  rm -f "$(arm_state_file stack.pid)" "$(arm_state_file stack.mode)"
}

# Ending the ssh session is what stops the relay on the arm (jetson_relay.py's
# die_with_session).
stop_relay() {
  local pid
  if pid="$(recorded_pid relay.pid ssh)"; then
    kill -TERM "$pid" 2>/dev/null || true
    wait_gone "$pid" 5 || kill -KILL "$pid" 2>/dev/null || true
  fi
  rm -f "$(arm_state_file relay.pid)"
}

arm_stack_status() {
  if recorded_pid stack.pid run_robot.sh >/dev/null; then
    cat "$(arm_state_file stack.mode)" 2>/dev/null || echo none
  else
    echo none
  fi
}

arm_stack_main() {
  set -eu
  # The environment a ROS node's subprocess may not have: the machine's
  # settings, then ROS and the workspace for run_robot.sh's own checks.
  # shellcheck source=station_env.sh
  source "$SCRIPT_DIR/station_env.sh"
  # ARM_SSH was built when this file was read, before ros.env said where the
  # arm is; build its address again now that it has.
  ARM_SSH=("${ARM_SSH[@]:0:5}" "er@${MYCOBOT_HOST:-}")
  case "${1:-}" in
    real)
      stop_stack
      stop_relay
      ARM_HARDWARE=mycobot
      select_arm
      start_arm
      start_stack
      [ "$ARM_HARDWARE" = mycobot ] || exit 3
      ;;
    mock)
      stop_stack
      stop_relay
      ARM_HARDWARE=mock
      select_arm
      start_stack
      ;;
    stop)
      stop_stack
      stop_relay
      ;;
    status) arm_stack_status ;;
    *) echo "usage: $0 real|mock|stop|status" >&2; exit 2 ;;
  esac
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  arm_stack_main "$@"
fi
