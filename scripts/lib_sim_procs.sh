#!/usr/bin/env bash
#
# Shared process-discovery helpers for run_sim.sh, run_robot.sh and
# kill_sim.sh.
#
# The patterns cover BOTH stacks - the Gazebo one and the mock/real-hardware
# one - on purpose. They share most of their nodes, they must never run at the
# same time (two robot_state_publishers means duplicate /tf), and you should
# not have to remember which reaper matches which launch.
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
SIM_PUBLISHER_EXES='(ros_gz_bridge/bridge_node|ros_gz_sim/gzserver|robot_state_publisher/robot_state_publisher|tf2_ros/static_transform_publisher|controller_manager/ros2_control_node)$'
# enclosure_markers moved from a loose arm_gazebo script to an arm_teleop
# console_script, so it is matched by the arm_teleop/ pattern now rather than
# by a filename. ros2_control_node is the non-Gazebo stack's controller
# manager; under Gazebo the controller manager lives inside gzserver instead,
# so only one of the two is ever present.
# joint_edit_markers is here, not just in SIM_ALL: it publishes /joint_jog,
# and an orphan still holding a pending ring drag would push that joint in
# the NEXT sim the moment its cartesian_teleop came up. gripper_teleop is here
# for the same reason: an orphan would drive the next sim's gripper.
# ros2 launch arm_hardware is joint_control.launch.xml run on its own - the
# real-arm stack without teleop - whose launch process was not matched until
# 2026-10-02. The myCobot bridges are here because the arm's relay takes ONE client: an
# orphaned bridge holds it, and every later launch fails behind it - which
# is what happened on 2026-10-01 (docs/mycobot-teleop-investigation.md).
SIM_PUBLISHER_PY='(scene_object_markers[.]py|arm_teleop/(cartesian_teleop|gripper_teleop|joint_edit_markers|enclosure_markers)|arm_hardware/mycobot_(state_)?bridge|ros2 launch arm_(gazebo|bringup|hardware))'

# The control stack's own publishers, WITHOUT Gazebo: what run_robot.sh checks
# when the station starts or swaps the arm's stack (RUN_ROBOT_STRAYS=stack,
# scripts/arm_stack.sh). The station's twin (D-019) runs a gzserver and a
# ros_gz_bridge in a private partition, and must not count as a second stack.
STACK_PUBLISHER_EXES='(robot_state_publisher/robot_state_publisher|tf2_ros/static_transform_publisher|controller_manager/ros2_control_node)$'
STACK_PUBLISHER_PY='(arm_teleop/(cartesian_teleop|gripper_teleop|joint_edit_markers|enclosure_markers)|arm_hardware/mycobot_(state_)?bridge|ros2 launch arm_(bringup|hardware))'

# Everything a sim run starts, viewers included. The wrist camera's bridge
# needs no entry of its own: it is another ros_gz_bridge/bridge_node, already
# matched above and below. rqt_image_view is a viewer, so it is here and not
# in the publisher list.
SIM_ALL_EXES='(ros_gz_bridge/bridge_node|ros_gz_sim/gzserver|robot_state_publisher/robot_state_publisher|tf2_ros/static_transform_publisher|controller_manager/ros2_control_node|v4l2_camera/v4l2_camera_node|rviz2/rviz2|joy/game_controller_node)$'
# controller_manager/spawner is a PYTHON script, so it belongs in this list
# and not the exe one above - it is matched by argv[0]==python3 plus its
# path in the args. Spawners exit on their own once the controller is
# active; they are here so a launch killed mid-startup leaves none behind.
# arm_bringup's spawner_retry.py runs each spawner, and again if it fails
# (2026-12-02): it is here so one waiting between two runs is taken too.
# twin_follower.py, twin_scene.py, sim_objects.py and sim_view_objects.py
# are the station's SIMULATION-views twin (D-019, D-038, D-053). The station
# stops the twin itself, and its gzserver and bridge are matched above; this
# is for a twin orphaned when that could not happen. On 2026-11-30 the
# kernel killed an out-of-memory station, and the three after the follower,
# not yet in this list, ran on with no parent.
# The station's gamepad reader, joy/game_controller_node, is in the exe list
# above so that run_station.sh's teardown takes it too (D-027).
# The operator station's GUI, supervisor, camera_pi_power, arm_power, screen_tool (D-083), lights, sound, object_radar (D-064), shake_view (D-065), panel_driver, panel_speaker (D-060) and block_bridge, its tag detectors (D-052), its tag localiser (D-053), its flashlight_driver (D-056) and its jetson_cameras (D-071) are here so
# that run_station.sh's teardown - which is this list - takes them too. It
# has to find them by name: they are started with `ros2 run`, whose node is
# a CHILD of the PID the script holds, and outlives that wrapper's kill.
SIM_ALL_PY='(scene_object_markers[.]py|(twin_follower|twin_scene|sim_objects|sim_view_objects)[.]py|arm_teleop/((cartesian|keyboard|gripper)_teleop|joint_edit_markers|enclosure_markers)|arm_hardware/(mycobot_(state_)?bridge|flashlight_driver|jetson_cameras)|arm_station/(station|station_supervisor|camera_pi_power|arm_power|screen_tool|lights|sound|object_radar|shake_view|panel_driver|panel_speaker|block_bridge)|arm_vision/tag_(detector|objects)|controller_manager/spawner|arm_bringup/spawner_retry[.]py|rqt_image_view|ros2 launch arm_(gazebo|bringup|hardware))'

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
