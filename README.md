# orbital_reach-capstone-fall26

Code repo for the Nickijack Elementary space-themed trailer refurbishment capstone
project.

This workspace holds the **robot arm** part of that project: a ROS 2 Jazzy
control stack for an Elephant Robotics myCobot 280, built so the input devices,
the arm hardware and the simulator can each be swapped without touching the
others.

---

## Quick start

```bash
git clone <this repo> ~/arm_ws
cd ~/arm_ws
scripts/bootstrap.sh          # ROS 2, dependencies, build. Safe to re-run.
```

Then give this machine its ROS domain, once. Pick 0-101, different on each
machine unless you want their graphs joined (docs/raspberry-pi.md section 5):

```bash
mkdir -p ~/.config/arm_station
echo 'ROS_DOMAIN_ID=42' > ~/.config/arm_station/ros.env
```

and add to `~/.bashrc`:

```bash
source /opt/ros/jazzy/setup.bash
source ~/arm_ws/install/setup.bash
source ~/arm_ws/scripts/station_env.sh   # the domain, from ros.env above
```

The domain lives in that file, not in `~/.bashrc`, because the station's
desktop icon never reads `~/.bashrc`. `run_station.sh` reads the same file, so
the icon and every terminal are on the same graph.

### Running it

There are two stacks. They share the same controllers, the same URDF, the same
teleop nodes and the same safety bounds; they differ only in what is on the
other end of `ros2_control`.

| | |
|---|---|
| `scripts/run_sim.sh` | Gazebo physics. Development machine. |
| `scripts/run_robot.sh` | Mock or real hardware. The Raspberry Pi. |
| `scripts/kill_sim.sh` | Reaps either one. Run it between runs. |

Both take launch arguments, e.g. `scripts/run_robot.sh rviz:=false`.

**Always `kill_sim.sh` between runs.** Neither stack reaps its own tree
reliably, and an orphaned node will drive the next run.

### Controls

Keyboard teleop opens a pygame window that must have focus. `W`/`A`/`S`/`D` and
friends jog the end effector in Cartesian space; `m` toggles control modes,
`TAB` cycles joints in joint-edit mode, `f`/`r`/`v` work the gripper, `b`
toggles the workspace guard. See `src/arm_teleop/arm_teleop_README.md` for the
full map.

## Layout

| Package | What it is |
|---|---|
| `arm_description` | The robot: URDF/xacro, meshes, the enclosure definition. No simulator or vendor dependencies — it has to run on the Pi. |
| `arm_bringup` | Bringup against mock or real hardware, the teleop layer, the camera source chooser, and the controller config. |
| `arm_teleop` | The nodes: keyboard input, Cartesian jogging and IK, gripper control, the RViz control surfaces. |
| `arm_gazebo` | Everything simulator-only: the world, the scene objects, the sim launch files. |
| `arm_moveit_config` | Setup-Assistant output. Not used at runtime — see the note in its `package.xml`. |

## Documentation

| | |
|---|---|
| [docs/raspberry-pi.md](docs/raspberry-pi.md) | Deploying to the Pi: setup, what runs where, what is deliberately absent. |
| [docs/gazebo-physics.md](docs/gazebo-physics.md) | What the simulation actually models, and what it only appears to. |
| [docs/teleop-jog-limits.md](docs/teleop-jog-limits.md) | Why Cartesian jogging used to hit a wall, and the fix. |
| [docs/kinematics-fix.md](docs/kinematics-fix.md) | The URDF→KDL chain bug. |
| [docs/wrist-camera.md](docs/wrist-camera.md) | The wrist camera: geometry, rendering, traps. |
| [src/arm_teleop/arm_teleop_README.md](src/arm_teleop/arm_teleop_README.md) | The teleop layer in detail, including every key. |

## Development

```bash
colcon build --symlink-install
colcon test --packages-select arm_teleop arm_gazebo && colcon test-result --verbose
```

`--symlink-install` means edits to *existing* launch files, YAML, URDFs and
Python take effect without rebuilding (`arm_gazebo`'s generated world SDFs
excepted). A *new* file, node or package, or a new dependency, reaches
`install/` only when its package is built, while an edit that names it is
live at once: that is how new features kept stopping the desktop icon. The
icon now builds the whole workspace itself when `src/` has changed (D-081,
`scripts/install_sync.py`); anything else you start by hand needs
`colcon build --symlink-install` first.

A caution from experience, worth repeating: **the comments in this repo are
claims, not facts.** Several confidently-stated numbers have been wrong.
Re-measure before building on one.
