#!/usr/bin/env bash
#
# Launch the Gazebo sim so that killing it actually kills all of it.
#
# `ros2 launch` does not reliably reap its own tree: kill the launcher and the
# grandchildren (gzserver, the /clock bridge, rviz2, the teleop nodes) can be
# reparented to init and survive. That matters because a surviving
# ros_gz_bridge re-attaches to the NEXT gzserver and republishes gz /clock into
# ROS /clock alongside the new bridge. Several publishers on /clock means ROS
# time steps backwards, RViz clears its TF buffer hundreds of times a second,
# and the robot model blinks OK/Error and jumps between poses. See
# docs/gazebo-physics.md, "Orphaned nodes poison the clock".
#
# Two mechanisms, because one is not enough:
#
#   1. The launch runs in its own process group and this script kills the whole
#      GROUP on exit - not just the launcher. Two of the nodes (bridge_node and
#      keyboard_teleop) ignore SIGTERM, so the teardown escalates to SIGKILL,
#      and it decides when to escalate by asking whether any group MEMBER is
#      left. Watching only the group leader is wrong: the leader exits early
#      and the stubborn children outlive it.
#
#   2. A watchdog inside the new session kills that session if THIS script
#      disappears. The trap in (1) cannot run if the script is SIGKILLed or its
#      terminal dies, and that is exactly when orphans are created.
#
# Usage:
#   scripts/run_sim.sh                              # sim_teleop, with RViz
#   scripts/run_sim.sh rviz:=false                  # no RViz
#   scripts/run_sim.sh keyboard:=false
#   LAUNCH_FILE=sim.launch.xml scripts/run_sim.sh   # a different launch file
set -eu

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WS_ROOT="$(dirname "$SCRIPT_DIR")"
LAUNCH_FILE="${LAUNCH_FILE:-sim_teleop.launch.xml}"

# shellcheck source=lib_sim_procs.sh
source "$SCRIPT_DIR/lib_sim_procs.sh"

if [ ! -f "$WS_ROOT/install/setup.bash" ]; then
  echo "error: $WS_ROOT/install is missing - run 'colcon build' first." >&2
  exit 1
fi
# ROS's generated setup scripts read unset variables, so -u must be off here.
set +u
# shellcheck disable=SC1091
source /opt/ros/jazzy/setup.bash
# shellcheck disable=SC1091
source "$WS_ROOT/install/setup.bash"
set -u

# NOTE ON GPU RENDERING. The wrist camera makes Gazebo render, and rendering
# here defaults to software. It is tempting to export GALLIUM_DRIVER=d3d12
# from this script - do not. docs/gazebo-physics.md section 5 measured that
# it SEGFAULTS rviz2, and everything this script launches shares its
# environment. The override is scoped to the Gazebo server alone, inside
# sim.launch.xml, behind gpu_render:=true. See docs/wrist-camera.md.

# ---- preflight: refuse to add to an existing mess -------------------------
# Only publishers are blocking. A stray viewer (rviz2) publishes nothing and is
# no reason to refuse a launch; kill_sim.sh still reaps it.
mapfile -t strays < <(sim_find_procs "$SIM_PUBLISHER_EXES" "$SIM_PUBLISHER_PY")

if [ ${#strays[@]} -gt 0 ]; then
  {
    echo "refusing to start: ${#strays[@]} publishing simulation process(es) already running."
    echo
    sim_describe "${strays[@]}"
    echo
    echo "Starting a second stack on top of these gives you duplicate publishers"
    echo "on /clock or /tf, which makes RViz blink OK/Error and jump between poses."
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
    # bridge_node and keyboard_teleop ignore SIGTERM; give the well-behaved
    # nodes ~5 s to leave cleanly, then insist on the rest.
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

echo "launching arm_gazebo $LAUNCH_FILE ${*:-}"

# setsid makes the child a session AND process-group leader, so PID == PGID.
# The watchdog lives inside that session: it ignores the group's own SIGTERM so
# it survives to escalate, and tears the session down if this script vanishes.
setsid bash -c '
  wrapper=$1; launch_file=$2; shift 2
  ros2 launch arm_gazebo "$launch_file" "$@" &
  launch_pid=$!
  (
    # Default TERM handling while the wrapper is alive, so a normal teardown
    # (which TERMs this whole group) reaps the watchdog promptly instead of
    # leaving it alive and forcing the wrapper to escalate to SIGKILL.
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
' _ "$$" "$LAUNCH_FILE" "$@" &

PGID=$!
wait "$PGID"
