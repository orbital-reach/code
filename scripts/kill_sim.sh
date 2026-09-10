#!/usr/bin/env bash
#
# Reap every process belonging to an arm_ws simulation run.
#
# Use this when a launch has leaked. Orphans are not cosmetic: a stray
# ros_gz_bridge re-attaches to the NEXT gzserver (gz-transport discovery is by
# topic name and is not scoped to a launch), so several processes end up
# republishing gz /clock into ROS /clock. Their scheduling jitter makes ROS
# time step backwards, RViz clears its TF buffer hundreds of times a second,
# and the robot model blinks OK/Error and jumps between poses.
#
# See docs/gazebo-physics.md, "Orphaned nodes poison the clock".
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib_sim_procs.sh
source "$SCRIPT_DIR/lib_sim_procs.sh"

mapfile -t pids < <(sim_find_procs "$SIM_ALL_EXES" "$SIM_ALL_PY")

if [ ${#pids[@]} -eq 0 ]; then
  echo "nothing to kill."
  exit 0
fi

echo "killing ${#pids[@]} process(es):"
sim_describe "${pids[@]}"

kill -TERM "${pids[@]}" 2>/dev/null || true

# Give them a moment to exit cleanly, then insist.
for _ in $(seq 20); do
  mapfile -t alive < <(sim_find_procs "$SIM_ALL_EXES" "$SIM_ALL_PY")
  [ ${#alive[@]} -eq 0 ] && break
  sleep 0.25
done

mapfile -t stubborn < <(sim_find_procs "$SIM_ALL_EXES" "$SIM_ALL_PY")
if [ ${#stubborn[@]} -gt 0 ]; then
  echo "SIGKILLing ${#stubborn[@]} straggler(s): ${stubborn[*]}"
  kill -KILL "${stubborn[@]}" 2>/dev/null || true
fi

# The ros2 daemon caches the node graph and will report dead nodes for a while
# afterwards, which makes "did it work?" unanswerable. Restart it so that
# `ros2 topic info /clock` tells the truth immediately.
if command -v ros2 >/dev/null 2>&1; then
  ros2 daemon stop >/dev/null 2>&1 || true
  ros2 daemon start >/dev/null 2>&1 || true
fi

echo "done."
