#!/usr/bin/env bash
#
# Launch the NON-Gazebo stack (mock or real hardware) so that killing it
# actually kills all of it.
#
# This is run_sim.sh's sibling. Same teardown machinery, same reasons, minus
# everything Gazebo: no gzserver, no /clock bridge, no world.
#
# The teardown still matters without a simulator. `ros2 launch` does not
# reliably reap its own tree, and two of these nodes (keyboard_teleop above
# all) ignore SIGTERM. An orphaned cartesian_teleop or joint_edit_markers
# survives, keeps publishing, and drives the NEXT run - and an orphaned
# robot_state_publisher means two publishers on /tf, which makes RViz blink
# between poses exactly the way a duplicated /clock does.
#
# Two mechanisms, because one is not enough - see run_sim.sh for the full
# argument; it applies here unchanged.
#
# Usage:
#   scripts/run_robot.sh                          # mock hardware, RViz on
#   scripts/run_robot.sh rviz:=false              # no RViz (SSH, scripted runs)
#   scripts/run_robot.sh keyboard:=false          # drive /joy from elsewhere
#   scripts/run_robot.sh camera:=usb              # a real UVC camera
#   scripts/run_robot.sh hardware_plugin:=...     # the real arm, one day
#   PKG=arm_bringup LAUNCH_FILE=control.launch.xml scripts/run_robot.sh
set -eu

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WS_ROOT="$(dirname "$SCRIPT_DIR")"
PKG="${PKG:-arm_bringup}"
LAUNCH_FILE="${LAUNCH_FILE:-robot.launch.xml}"
ROS_DISTRO_SETUP="${ROS_DISTRO_SETUP:-/opt/ros/jazzy/setup.bash}"

# shellcheck source=lib_sim_procs.sh
source "$SCRIPT_DIR/lib_sim_procs.sh"

if [ ! -f "$WS_ROOT/install/setup.bash" ]; then
  echo "error: $WS_ROOT/install is missing - run 'colcon build' first." >&2
  exit 1
fi
if [ ! -f "$ROS_DISTRO_SETUP" ]; then
  echo "error: $ROS_DISTRO_SETUP not found. Is ROS 2 installed?" >&2
  echo "       Run $SCRIPT_DIR/bootstrap.sh first." >&2
  exit 1
fi
# ROS's generated setup scripts read unset variables, so -u must be off here.
set +u
# shellcheck disable=SC1090
source "$ROS_DISTRO_SETUP"
# shellcheck disable=SC1091
source "$WS_ROOT/install/setup.bash"
set -u

# NOTE: no GPU/rendering environment is set here, deliberately. run_sim.sh has
# a long comment about GALLIUM_DRIVER; none of it applies to this stack, which
# renders nothing but RViz, and on the Raspberry Pi RViz gets a real GL driver
# rather than WSLg's llvmpipe.

# ---- preflight: refuse to add to an existing mess -------------------------
# The matchers cover the sim stack too, on purpose: running both at once gives
# you two robot_state_publishers on /tf and two controller managers.
#
# Except under the station, which sets RUN_ROBOT_STRAYS=stack (arm_stack.sh).
# There a Gazebo can legitimately be running: the SIMULATION views' twin
# (D-019), with its own gzserver and camera bridge in a private partition and
# no robot_state_publisher. Counting it would make turning the arm on or off
# refuse whenever someone was looking at the simulation views.
if [ "${RUN_ROBOT_STRAYS:-all}" = stack ]; then
  mapfile -t strays < <(sim_find_procs "$STACK_PUBLISHER_EXES" "$STACK_PUBLISHER_PY")
else
  mapfile -t strays < <(sim_find_procs "$SIM_PUBLISHER_EXES" "$SIM_PUBLISHER_PY")
fi

if [ ${#strays[@]} -gt 0 ]; then
  {
    echo "refusing to start: ${#strays[@]} publishing process(es) already running."
    echo
    sim_describe "${strays[@]}"
    echo
    echo "Starting a second stack on top of these gives you duplicate publishers"
    echo "on /tf or duplicate controller managers fighting over the same joints."
    echo "Clear them first:  $SCRIPT_DIR/kill_sim.sh"
  } >&2
  exit 1
fi

# ---- launch in its own process group, and reap the group on exit ----------
PGID=""

group_alive() {
  [ -n "$PGID" ] && pgrep -g "$PGID" >/dev/null 2>&1
}

cleanup() {
  local rc=$?
  trap - EXIT INT TERM
  if group_alive; then
    echo
    echo "shutting down process group $PGID ..."
    kill -TERM -- "-$PGID" 2>/dev/null || true
    # keyboard_teleop ignores SIGTERM; give the well-behaved nodes ~5 s to
    # leave cleanly, then insist on the rest.
    for _ in $(seq 20); do
      group_alive || break
      sleep 0.25
    done
    if group_alive; then
      echo "SIGKILLing survivors in group $PGID: $(pgrep -g "$PGID" | tr '\n' ' ')"
      kill -KILL -- "-$PGID" 2>/dev/null || true
    fi
  fi
  exit "$rc"
}
trap cleanup EXIT INT TERM

echo "launching $PKG $LAUNCH_FILE ${*:-}"

# setsid makes the child a session AND process-group leader, so PID == PGID.
# The watchdog lives inside that session: it ignores the group's own SIGTERM so
# it survives to escalate, and tears the session down if this script vanishes.
setsid bash -c '
  wrapper=$1; pkg=$2; launch_file=$3; shift 3
  ros2 launch "$pkg" "$launch_file" "$@" &
  launch_pid=$!
  (
    while kill -0 "$wrapper" 2>/dev/null; do sleep 1; done
    # The wrapper is gone, so nothing else will escalate. Survive the SIGTERM
    # we are about to send to our own group so we live to send the SIGKILL.
    trap "" TERM
    kill -TERM 0 2>/dev/null || true
    for _ in $(seq 20); do
      pgrep -g "$$" >/dev/null 2>&1 || exit 0
      sleep 0.25
    done
    kill -KILL 0 2>/dev/null || true
  ) &
  watchdog=$!
  wait "$launch_pid"; rc=$?
  kill "$watchdog" 2>/dev/null || true
  exit "$rc"
' _ "$$" "$PKG" "$LAUNCH_FILE" "$@" &

PGID=$!
wait "$PGID"
