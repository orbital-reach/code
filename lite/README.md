# Station Lite

The station for school laptops: Windows, one process, all simulated
(D-069). The design, what is built and what has been measured are in
`docs/station-lite.md`; read that first.

This folder is not a ROS package. `COLCON_IGNORE` keeps `colcon build`
out of it, and nothing here is installed on the station.

- `standins/` stands in for what only the trailer's Linux machine has
  (`rclpy`, the message types, `PyKDL`). It goes first on Lite's
  `sys.path` and never on the station's.
- `tools/` holds scripts run by hand.
