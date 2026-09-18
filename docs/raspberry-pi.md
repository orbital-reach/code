# Running on the Raspberry Pi

The arm stack has two homes now: the WSL2 development machine, where the Gazebo
simulation lives, and a **Raspberry Pi 4B**, which is the robot's own compute.
This is the reference for the second one.

The short version: `git clone`, `scripts/bootstrap.sh`, `scripts/run_robot.sh`.
Everything below is why, and what to do when that is not enough.

---

## 1. What runs where

```
  ┌─────────────────────┐   Ethernet   ┌──────────────────┐   internal   ┌────────┐
  │ Raspberry Pi 4B     │◄────────────►│ myCobot's Jetson │◄────────────►│ joint  │
  │ Ubuntu 24.04, Jazzy │              │ vendor OS, NO ROS│    serial    │ boards │
  │                     │              │                  │              └────────┘
  │ • ros2_control      │              │ • angle relay    │
  │ • cartesian_teleop  │              │ • camera capture │◄── Arducams on a USB hub
  │ • RViz              │              └──────────────────┘
  │ • the custom GUI    │
  └──────────┬──────────┘
             │ USB serial
      ┌──────┴───────┐
      │ Arduino      │◄── physical control panel: buttons, switches
      └──────────────┘
```

The Pi is the only machine in this picture running ROS 2. That is deliberate:
the myCobot's onboard computer ships a different Ubuntu and a different ROS,
and the way to avoid that question entirely is not to put ROS on it. It relays joint
angles and nothing else.

**None of the three links above exist yet.** Today the Pi runs the same stack
against `mock_components/GenericSystem`, which echoes commands back as state.
That is the point of stage one: prove the build, the control loop, the IK, the
teleop and the safety guard all work on this hardware before anything can move.

## 2. First-time setup

On a freshly flashed Ubuntu 24.04 (64-bit) Pi:

```bash
git clone <this repo> ~/arm_ws        # GT enterprise GitHub - needs a PAT
cd ~/arm_ws
scripts/bootstrap.sh                  # auto-detects the 'pi' profile on aarch64
```

`bootstrap.sh` adds the ROS 2 apt repository (a fresh Pi has no
`ros-jazzy-*` packages available at all), installs ROS, resolves this
workspace's dependencies with rosdep, and builds. It is safe to re-run.

Then, in `~/.bashrc`:

```bash
source /opt/ros/jazzy/setup.bash
source ~/arm_ws/install/setup.bash
export ROS_DOMAIN_ID=42     # see section 5 - this one matters on a shared LAN
```

### Updating after that

```bash
cd ~/arm_ws && git pull && colcon build --symlink-install
```

Re-run `scripts/bootstrap.sh` only when dependencies change. `--symlink-install`
means edits to launch files, YAML, URDFs and Python take effect without a
rebuild; only `arm_gazebo`'s generated world SDFs need one.

## 3. Running it

```bash
scripts/run_robot.sh                    # full stack: controllers, teleop, RViz
scripts/run_robot.sh rviz:=false        # no viewport - lighter, and SSH-safe
scripts/run_robot.sh keyboard:=false    # drive /joy from somewhere else
scripts/run_robot.sh camera:=usb        # a UVC camera plugged into the Pi
scripts/kill_sim.sh                     # reap it (despite the name, both stacks)
```

`run_robot.sh` is `run_sim.sh`'s sibling and tears down the same way — its own
process group plus a watchdog — because `keyboard_teleop` ignores SIGTERM and an
orphaned `cartesian_teleop` would drive the *next* run. Always `kill_sim.sh`
between runs.

**`keyboard_teleop` opens a pygame window, so it needs the desktop session.**
It works on the Pi with a monitor attached. It does **not** work over a plain
SSH connection — there is no window to take key events. Use `keyboard:=false`
and publish `/joy` from elsewhere in that case.

## 4. What is deliberately absent, and what replaces it

| On the dev machine | On the Pi | Why |
|---|---|---|
| Gazebo physics (`gz_ros2_control`) | `mock_components/GenericSystem`, later the real driver | One xacro arg, `hardware_plugin`. Nothing downstream notices. |
| The simulated world and its walls | `enclosure.yaml` bounds only | The walls were collision geometry; on hardware the software guard is all there is. See section 6. |
| Scene objects (the graspable blocks) | nothing | Sim-only, no hardware analogue. Lives entirely in `arm_gazebo`. |
| The simulated wrist camera | `camera:=usb`, later the Jetson stream | `arm_bringup/launch/camera.launch.xml` owns this choice and publishes identical topics either way. |

`arm_gazebo` is still **built** on the Pi — it needs only `ament_cmake` and
`xacro` to build, so nothing is excluded and no launch file goes missing. What
the `pi` profile skips is the ~2.6 GB of *runtime* Gazebo and MoveIt drag in
(measured: ~1.9 GB for `ros-gz` + `gz_ros2_control`, ~1.1 GB for MoveIt, beyond
the core control/RViz stack). `bootstrap.sh --with-sim` installs it if you want
to try. Expect it to be slow: with the camera and objects loaded the dev
machine measures a real-time factor of 0.74–0.92 (`docs/wrist-camera.md` section 3c),
and a Pi 4B is a long way below that machine.

## 5. Two machines on one network

ROS 2 discovers peers by multicast, and **every host on the LAN using the same
`ROS_DOMAIN_ID` joins the same graph**. Leave both machines on the default and
the Pi will discover the dev box's nodes: two `robot_state_publisher`s on `/tf`,
two controller managers, an RViz that blinks between poses. Set a different
`ROS_DOMAIN_ID` on each machine (0–101) unless you *want* them joined.

If you do want RViz on the dev machine watching the Pi's stack, that is what
sharing a domain id is for — set both to the same value and run
`run_robot.sh rviz:=false` on the Pi.

## 6. The safety guard, which is now the only guard

`cartesian_teleop` clamps its IK target to the box in
`arm_description/config/enclosure.yaml`. Under Gazebo this was a soft limit in
front of a hard one: the walls were real collision geometry, so even switching
the guard off could not drive the arm through them.

**On hardware there is nothing behind it.** The bounds are the only thing
between the arm and whatever is actually around it, and `b` switches them off
at runtime. Verify they are loaded before trusting them:

```bash
ros2 param get /cartesian_teleop ee_bounds_max    # expect [0.25, 0.25, 0.4]
```

If that returns `[10.0, 10.0, 10.0]` the params file did not match and the
guard is inert. The usual cause is the node name: it must stay `cartesian_teleop`
to match the top-level key in the YAML.

Measured on the mock stack, driving +X into the wall from the home pose: the
tcp stops at x = 0.2499997 m against a bound of 0.25 m.

## 7. Performance notes, and what is not yet measured

What is measured, on the **dev machine**, and should travel:

- The workspace compiles **no C++ at all** — four `ament_cmake` packages that
  install files and expand xacro, one `ament_python`. A build is quick and
  low-memory even on a Pi.
- A clone is ~19 MB, 17 MB of which is meshes.
- `/joint_states` runs at exactly 100 Hz on the mock stack; `cartesian_teleop`
  commands at 50 Hz.

What is **not** measured and should not be assumed:

- **RViz performance on the Pi.** The Pi 4B has a real GL driver (Mesa/V3D)
  rather than WSLg's llvmpipe software path, so it *may* do better than the
  dev machine per-clock. That is an expectation, not a measurement — nobody has
  run it yet. The mycobot meshes are 14 MB of `.dae`; if RViz is slow, lower its
  quality settings or run `rviz:=false` before blaming the CPU.
- Controller activation timing. On the dev machine `joint_state_broadcaster`
  took 4.84–4.85 s against the spawner's 5.00 s default, and roughly one launch
  in three failed. `control.launch.xml` now passes `switch-timeout 30` and
  `service-call-timeout 40` on every spawner for that reason. A Pi is slower, so
  if controllers still fail to come up, raise those two numbers — they are two
  different clocks and both matter.

**The measurement logs in `docs/gazebo-physics.md` section 5 and `docs/wrist-camera.md`
section 3 are about the WSL2 machine specifically** — llvmpipe, `/dev/dxg`, the d3d12
driver, the RTX 3050 Ti. None of it transfers to the Pi. Do not port those
numbers; take new ones.

## 8. The three seams, for later stages

Each of these is a place the architecture already opens, not work to be done
first.

**The arm driver.** `hardware_plugin` is a xacro arg with exactly one job.
Today it is `mock_components/GenericSystem`; the real driver replaces that one
string and nothing downstream changes. Two decisions already made: stream
**joint angles** (`send_angles`/`get_angles`), never Cartesian poses —
`cartesian_teleop`'s KDL IK stays authoritative and the arm's own firmware
solver is an unverifiable black box. And set `closed_loop:=true` for real
servos, which genuinely lag their commands, unlike mock where `q_meas == q_cmd`
exactly. The plant is roughly 25 Hz with a ~40 ms round trip, so the network hop
to the Jetson is small next to what is already in the budget.

**The camera.** `arm_bringup/launch/camera.launch.xml` owns the single question
of where images come from, and everything downstream subscribes to
`/wrist_camera/image_raw` without knowing the answer. It has `usb` and `none`
today (and `sim`, reached through the sim launch files). The Jetson's network
stream becomes a third branch **in that file** — not a second pipeline.

**The control panel.** The Arduino panel is another `/joy` publisher, alongside
`keyboard_teleop`. `cartesian_teleop` ignores the `Joy` header stamp and
timestamps arrival with its own clock, so a new input source needs no downstream
change at all. Run with `keyboard:=false` once the panel exists.
