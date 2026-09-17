#!/usr/bin/env bash
#
# Shared process-discovery helpers for run_sim.sh and kill_sim.sh.
#
# Matching is done on argv[0] (the executable) rather than the whole command
# line. `pgrep -f` scans the full cmdline, which false-positives on any shell,
# editor or grep that merely mentions a node's path - including the very script
# doing the search. Compiled nodes are matched by their executable path; Python
# nodes are matched by "argv[0] is a python interpreter AND the script name
# appears in the arguments".

# Executables that PUBLISH into the shared graph. A second one of these means
# duplicate publishers on /clock or /tf, which is the failure this guards
# against (see docs/gazebo-physics.md, "Orphaned nodes poison the clock").
SIM_PUBLISHER_EXES='(ros_gz_bridge/bridge_node|ros_gz_sim/gzserver|robot_state_publisher/robot_state_publisher|tf2_ros/static_transform_publisher)$'
# joint_edit_markers is here, not just in SIM_ALL: it publishes /joint_jog,
# and an orphan still holding a pending ring drag would push that joint in
# the NEXT sim the moment its cartesian_teleop came up. gripper_teleop is here
# for the same reason: an orphan would drive the next sim's gripper.
SIM_PUBLISHER_PY='(enclosure_markers[.]py|scene_object_markers[.]py|arm_teleop/(cartesian_teleop|gripper_teleop|joint_edit_markers)|ros2 launch arm_gazebo)'

# Everything a sim run starts, viewers included. The wrist camera's bridge
# needs no entry of its own: it is another ros_gz_bridge/bridge_node, already
# matched above and below. rqt_image_view is a viewer, so it is here and not
# in the publisher list.
SIM_ALL_EXES='(ros_gz_bridge/bridge_node|ros_gz_sim/gzserver|robot_state_publisher/robot_state_publisher|tf2_ros/static_transform_publisher|rviz2/rviz2)$'
SIM_ALL_PY='(enclosure_markers[.]py|scene_object_markers[.]py|arm_teleop/((cartesian|keyboard|gripper)_teleop|joint_edit_markers)|rqt_image_view|ros2 launch arm_gazebo)'

# sim_find_procs <exe_regex> <python_regex> -> PIDs, one per line.
# Skips this shell and its parent so a script never matches itself.
sim_find_procs() {
  ps -eo pid=,args= | awk -v me="$$" -v pp="${PPID:-0}" \
                          -v exere="$1" -v pyre="$2" '
    $1 == me || $1 == pp { next }
    {
      pid = $1; exe = $2
      rest = ""
      for (i = 2; i <= NF; i++) rest = rest " " $i
      if (exe ~ exere) { print pid; next }
      if (exe ~ /python3?$/ && rest ~ pyre) { print pid }
    }'
}

# sim_describe <pid...> -> one trimmed ps line each.
sim_describe() {
  local pid
  for pid in "$@"; do
    ps -o pid=,etimes=,args= -p "$pid" 2>/dev/null | cut -c1-110
  done
}
