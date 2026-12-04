"""What the real lidar and SCAN THE ROOM tell the station (docs/lidar.md s22).

Two answers the operator could not see until 2026-12-04, when the lidar's
cord came out of its socket partway through a scan and the 3D view just
stopped, and then every press of SCAN THE ROOM was refused in teleop's log
alone. Both now go to the MISSION LOG (ui/shell.py).

- **Whether the real lidar's scans are arriving**: arm_lidar's lidar_remote
  says ONLINE or OFFLINE, latched. It runs only with the lidar on the real
  arm, so the screen arm's simulated lidar never says anything.
- **What a press of SCAN came to**: cartesian_teleop's SCAN_RESULTS, one
  word, volatile, as home_result is. STARTED says nothing to the operator;
  STOPPED is a scan ended partway; every other word is one that did not
  start.

The topics and words are written again here so the GUI imports nothing from
arm_lidar or arm_teleop; test_lidar_state.py reads their files and holds the
copies together.
"""

# std_msgs/String, latched, from lidar_remote.
STATE_TOPIC = '/lidar/state'
ONLINE = 'ONLINE'
OFFLINE = 'OFFLINE'

# std_msgs/String, volatile, from cartesian_teleop.
SCAN_RESULT_TOPIC = '/arm_teleop/scan_result'
SCAN_STARTED = 'STARTED'
SCAN_STOPPED = 'STOPPED'
SCAN_NO_LIDAR = 'NO_LIDAR'
