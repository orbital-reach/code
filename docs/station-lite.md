# Station Lite: the station on school laptops, all simulated

> **STATUS: FORWARD-LOOKING INTENT, except section 6, which is EMPIRICAL
> (2026-11-12, the OptiPlex).** Designed with the user on 2026-11-12
> (D-069). Nothing here has run on Windows, and no school laptop has been
> seen. Section 7 says what is built; when a step has been run, say so
> there and in this banner, with the date and what was seen.

## 1. What was asked

The station serves one group at a time, because there is one arm and one
computer. The user was asked about scaling it so that more children can
use it, and on 2026-11-12 asked for a simpler version for school laptops.
The user's rules, in the order they were given:

- "it should be purely local, not a website. it will likely be something a
  schools it department will have to approve to run"
- "a lightweight version of what we already have that is all simulated
  that can run on windows"
- "you are welcome to swap the programs we use for something analogous
  that we know will work on this new system"
- "lets assume/require that a computer that uses our software has an 8gb
  of ram (but we still want to make this program as lightweight as
  possible)"

No school laptop can be borrowed yet, so nothing below may depend on
testing on one. A first plan, a web page, was turned down by the first
rule.

## 2. The design in one picture

Station Lite is not a second program. It is the station's own GUI and the
station's own arm logic, in one Windows process, with everything that
only exists on the trailer's Linux machine swapped for a stand-in.

```
the station today (Linux, about a dozen processes)    Station Lite (Windows, one process)

station GUI (PyQt5)  ---------------------------->    the same files
   |  ros/bridge.py, the GUI's only way to ROS         the same file
   v
ROS 2 (rclpy, DDS, messages, TF)  --------------->    lite/standins: the same names, in-process
   |
cartesian_teleop, gripper_teleop  --------------->    the same files
   |  PyKDL  ------------------------------------>    a numpy PyKDL, checked against the real one
   v
ros2_control mock arm + controllers  ------------>    the screen arm: joints follow what teleop sends
   |
RViz (ARM VIEW), Gazebo twin (SIMULATION views) ->    one 3D view drawn with Qt's painter
   |  sim_scenes.py, the pick-up rules  --------->    the same file
sound node: GStreamer, Piper  ------------------->    pygame's mixer; voice lines made ahead
```

Why this and not a rewrite: a student who has used Lite then knows the
station's controls, and a fix or a new mission on the station reaches Lite
without being written twice. Section 6 has the counts that make it
practical.

## 3. What replaces what

| On the station | In Lite | Why it is safe on Windows |
|---|---|---|
| ROS 2: `rclpy`, the message types, TF | `lite/standins`: plain-Python modules with the same names, handing messages over inside the one process. Nothing goes on the network | No compiled part. The station's own code runs against it here, on the OptiPlex, with ROS off the path |
| PyKDL | A numpy module named `PyKDL` with the ten names the station uses (section 6) | numpy publishes Windows builds. Checked against the real PyKDL in the tests here |
| The mock arm, `ros2_control`, its controllers, `robot_state_publisher` | A "screen arm" node in Lite: joints follow the trajectory teleop publishes, and it says `/joint_states` | Plain Python |
| RViz, and Gazebo's camera pictures | One 3D view drawn with Qt's ordinary painter (QPainter), from numpy. No OpenGL | It uses no graphics card and no driver: what draws the buttons draws the arm. Measured in section 6 |
| Gazebo's twin and `twin_scene.py` | `sim_scenes.py` unchanged (its rules are not physics), feeding the drawn view | It imports numpy and yaml only |
| GStreamer | pygame's mixer; a mission's music converted to OGG when the Lite bundle is made | pygame publishes Windows builds that carry their own decoders, so the laptop's codecs do not matter. Not yet run by us |
| Piper, the voice | Voice lines made on the OptiPlex when the bundle is made, with the station's own voice | Nothing about speech runs on the laptop |
| PyQt5 from apt | PyQt5 from PyPI | It publishes Windows builds. Not yet run by us |
| xacro at launch | The description expanded ahead, one URDF per tool | A text file |
| `colcon`, launch files, the desktop icon | One packaged program (PyInstaller) in an installer IT can push | A common route for PyQt programs. Not yet run by us |

Swapped out because the station's choice was the risk, not because it
cannot work: PyKDL has a Windows build on conda-forge and none was found
on PyPI (web search, 2026-11-12), and Qt's OpenGL falls back from the
card's driver to Direct3D to a software renderer, but whether PyQt5's
Windows package carries the fallback files was not confirmed. The numpy
PyKDL and the painter-drawn view have no such question.

**Left out of Lite altogether:** the real arm and its power, the cameras,
the lidar, the room's lights, the flashlight, printed tags, the control
panel, the gamepad at first, SHUT DOWN's plugs, the Lunar Lander until
asked for, and block coding until the rest works (TurboWarp is a second
program for IT to approve).

## 4. What a student sees

The station's screen arm: the mission list, a mission's briefing, steps
and MISSION ACCOMPLISHED, the ARM VIEW, the CONTROLS with the same keys,
the SIMULATION views and the MISSION LOG.

Hidden, not greyed: SWITCH TO REAL ARM, TURN ARM ON, RESTART CAMERAS, the
TOOL choices that need hardware, SCAN OPTIONS, the Flashlight slider and
everything else in "left out" above. A control that can never work on a
laptop is not shown.

New work, not yet designed: a layout for a laptop screen. The station's
window opens at 1280x800 (`ui/shell.py`) and its layouts were measured at
1920x1080.

## 5. What IT gets

- One program, installed from one file, with no drivers, no services and
  nothing running in the background.
- No network use: the stand-in for ROS opens no socket. To be shown on a
  Windows machine by asking the machine, not by reading the code
  (CLAUDE.md, "Never claim what a program does to a machine without
  asking the machine").
- It writes only under one folder in the user's profile. No accounts, and
  nothing about a student is collected.
- A signed installer and a one-page description. Open: who obtains the
  signing certificate.
- Licences: this repo is Apache-2.0 and PyQt5 is GPL v3, so the packaged
  program is given out under the GPL, with its source. Not checked by
  anyone who decides such things.

**The required computer** (the user, 2026-11-12): 8 GB of RAM. ASSUMED
besides, until a school laptop is seen: Windows 10 or 11, 64-bit; two
cores; no usable graphics card; a 1366x768 screen.

## 6. Measured (EMPIRICAL, 2026-11-12, OptiPlex 5060, i5-8500)

**How far ROS reaches into the code** (grep, at `fcd6a24`):

- `src/arm_station/arm_station` has 131 Python files, 31,509 lines. Ten
  import `rclpy`: `ros/bridge.py`, and nine node programs
  (`blocks/node.py`, `health/supervisor.py`, `lights/node.py`,
  `panel/node.py`, `power/arm_power.py`, `power/camera_pi_power.py`,
  `radar/node.py`, `shake/node.py`, `sound/node.py`).
- `cartesian_teleop.py` is one class, `CartesianTeleop(Node)`. The file
  says `create_publisher` 17 times, `create_subscription` 17,
  `create_timer` once and `declare_parameter` 26 times, and builds one
  `TransformBroadcaster`. No service and no action.
- PyKDL, in `arm_teleop` and `arm_station`: `Vector`, `Frame`, `Rotation`,
  `Joint`, `JntArray`, `dot`, `ChainIkSolverPos_LMA`, `Segment`,
  `ChainFkSolverPos_recursive`, `Chain`. Ten names.
- `sim_scenes.py` imports `dataclasses`, `math`, `pathlib`, `re`, `sys`,
  `xml.etree`, `numpy` and `yaml`.
- 10 of the 13 seed missions name a simulation scene. The three that do
  not: `first_flight`, `invisible_wall`, `satellite_panel`.
- Linux-only imports in the station: GStreamer (`gi`) in `sound/music.py`
  and `sound/object_player.py`; X11 through `ctypes` in `ui/x11.py`;
  `fcntl` in `power/plug.py` and `power/switches_app.py`; `piper` and
  `speechd` in the voice.

**The arm's models:** the seven files in `meshes/mycobot_280/` are
14,199,448 bytes and 96,938 faces (their `<triangles count>` summed).

**A 3D picture drawn with QPainter, no graphics card.** Flat-shaded
triangles: numpy turns and projects them, drops the back faces and sorts
far to near, and QPainter fills each one into a QImage.

```bash
env -i HOME="$HOME" PATH=/usr/bin:/bin QT_QPA_PLATFORM=offscreen taskset -c 0 python3 lite/tools/draw_bench.py /tmp
```

| Picture | Triangles in the scene | Drawn after culling | ms a frame |
|---|---|---|---|
| 640x480 | 960 | 406 | 1.8 |
| 640x480 | 2,880 | 1,242 | 5.2 |
| 640x480 | 6,080 | 2,633 | 10.5 |
| 640x480 | 12,160 | 5,262 | 21.3 |
| 1000x700 | 6,080 | 2,633 | 10.4 |
| 1000x700 | 12,160 | 5,262 | 21.6 |

One core (`taskset -c 0`), 20 frames each, offscreen. A second run the
same hour read within 0.3 ms of every row. The saved picture
was looked at: a shaded spiral of spheres. **What this does not say:** the
spheres covered a small part of the picture, so a floor and walls, which
fill more of it, will cost more per triangle; and a school laptop's core
is slower than this one by a factor nobody has measured.

What follows from it, as a budget and not a finding: about 6,000
triangles for the arm and a scene together. The arm's models must come
down from 96,938 faces to a few thousand, drawn flat-shaded. A sort by
depth, with no depth buffer, can draw two touching parts in the wrong
order for a moment (a block between the jaws). A view on the graphics
card can be added later as an option; nothing else would change.

**Not measured:** the station GUI's own memory (it was not running), and
the numpy arm maths' speed.

## 7. Steps, and what is built

Steps 1 to 3 need no Windows machine.

1. **The stand-ins, on the OptiPlex.** `rclpy` and the messages, the numpy
   PyKDL, the screen arm. Done when the station's GUI flies the arm with
   no ROS on the path. *Not started.*
2. **The drawn ARM VIEW and scenes, on the OptiPlex.** Done when Block
   Tower Training can be finished. *Not started.*
3. **The laptop layout,** and the hardware-only controls hidden. *Not
   started.*
4. **Windows.** Sound, file paths, packaging, and a run in a small Windows
   virtual machine with no graphics card. *Not started.*
5. **The IT package,** and a school laptop when one can be had. *Not
   started.*

Later, and only if wanted: block coding, a gamepad, moving missions from
the station to the laptops.

## 8. Where the code lives

`lite/` at the top of this repo. It is not a ROS package: it has no
`package.xml`, and a `COLCON_IGNORE` so that `colcon build` never looks in
it. The station's packages are imported from `src/`, not copied.

- `lite/standins/` goes FIRST on Lite's `sys.path`, and never on the
  station's: its modules are named `rclpy`, `PyKDL` and so on, on purpose.
- `lite/tools/` holds what is run by hand: `draw_bench.py` (section 6).

`.gitignore` ignores any folder named `build`, `bin` or `lib`, at any
depth: do not name one so under `lite/`.

## 9. Lessons

None yet.
