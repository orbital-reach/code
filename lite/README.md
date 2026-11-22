# Station Lite

The station for school laptops: Windows, one process, all simulated
(D-069). The design, what is built and what has been measured are in
`docs/station-lite.md`; read that first.

This folder is not a ROS package. `COLCON_IGNORE` keeps `colcon build`
out of it, and nothing here is installed on the station.

    python3 lite/run_lite.py     # from a shell with no ROS in it

- `run_lite.py` starts Lite: the path set, then `station_lite.app.main()`.
- `station_lite/` is Lite's own code: the robot side (`stack.py`,
  `screen_arm.py`, `supervisor.py`), the numpy PyKDL (`kdl.py`), rclpy in
  one process (`ros/`), and Lite's own folder (`home.py`).
- `standins/` stands in for what only the trailer's Linux machine has
  (`rclpy`, the message types, `PyKDL`). It goes first on Lite's
  `sys.path` and never on the station's.
- `tests/` runs anywhere; `tests_against_real/` holds Lite up against ROS,
  so it needs the station host.
- `tools/` holds scripts run by hand.
