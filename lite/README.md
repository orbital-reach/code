# Station Lite

The station for school laptops: Windows, one process, all simulated
(D-069). The design, what is built and what has been measured are in
`docs/station-lite.md`; read that first.

This folder is not a ROS package. `COLCON_IGNORE` keeps `colcon build`
out of it, and nothing here is installed on the station.

    python3 lite/run_lite.py     # from a shell with no ROS in it

- `run_lite.py` starts Lite: the path set, then `station_lite.app.main()`.
- `station_lite/` is Lite's own code: the robot side (`stack.py`,
  `screen_arm.py`, `supervisor.py`), the twin and the ARM VIEW drawn
  without a graphics card (`view3d.py`, `scene_player.py`,
  `sim_cameras.py`, `arm_view.py`, `twin.py`), the numpy PyKDL (`kdl.py`),
  rclpy in one process (`ros/`), and Lite's own folder (`home.py`).
- `data/` holds what Lite carries ready-made: the descriptions expanded
  (`urdf/`, by `tools/expand_urdf.py`), the meshes reduced (`meshes/`, by
  `tools/reduce_meshes.py`), and the message definitions (`interfaces/`).
- `standins/` stands in for what only the trailer's Linux machine has
  (`rclpy`, the message types, `PyKDL`). It goes first on Lite's
  `sys.path` and never on the station's.
- `tests/` runs anywhere; `tests_against_real/` holds Lite up against ROS,
  so it needs the station host.
- `tools/` holds scripts run by hand.
- `packaging/station_lite.spec` builds Lite into one folder, with
  PyInstaller; the spec's docstring says how, and with which Python:

      cd lite/packaging
      pyinstaller --noconfirm station_lite.spec
      STATION_LITE_SELFTEST=30 dist/StationLite/StationLite
