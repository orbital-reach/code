# Station Lite: the station on school laptops, all simulated

> **STATUS: FORWARD-LOOKING INTENT, except sections 6 and 9, which are
> EMPIRICAL (2026-11-12, the OptiPlex).** Designed with the user on
> 2026-11-12 (D-069). **Built so far: the numpy PyKDL**, the first part of
> step 1 (section 7), checked against the real PyKDL here. Nothing has run
> on Windows, and no school laptop has been seen. Section 7 says what is
> built; when a step has been run, say so there and in this banner, with
> the date and what was seen.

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
- "dont forget this new "lite" program should be indepent in its operation
  from the original" (the same day, while the first code was being
  written). How that is read: "Independent of the station", in section 2.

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

### Independent of the station

The user's rule, as this session read it (the user said no more than the
sentence in section 1): Lite shares the station's source in this repo, and
nothing else. Running, the two know nothing of each other.

- **Lite needs nothing of the station's to run**: no ROS, no trailer, no
  network. The packaged program carries its own copy of the station code
  it uses, as that code was when that Lite was built.
- **Lite cannot reach the real arm.** Its stand-in for ROS (not built
  yet) is to open no socket, so that nothing Lite publishes leaves its
  process and there is no `/joy` it could put on the station's graph. To
  be shown by asking the machine (section 5), not by this sentence.
- **Lite keeps its own files.** Its missions, settings and PIN go in a
  folder of its own, never the station's `~/.local/share/arm_station` or
  `~/.config/arm_station`, so that on a machine with both (the OptiPlex,
  while Lite is developed) neither changes the other's. Not built yet:
  step 1's launcher is where it is done.
- **The station never loads Lite.** `lite/` is not a ROS package, is not
  installed, and is on no path the station uses. `lite/standins` holds
  modules named `rclpy` and `PyKDL` on purpose, which is why it must never
  be on the station's path.

If the rule meant more, that Lite should not share the station's source
either, the picture above becomes a second program and D-069 changes.

### Lite runs on its own

The user, 2026-11-12, while the first stand-in was being written: "this
new 'lite' program should be indepent in its operation from the original".
Read here as four rules (the reading is this session's; the user gave the
sentence):

- **Nothing of the station has to be installed or running** where Lite
  runs: no ROS, no `~/arm_ws`, no station. The packaged program carries
  its own copy of the station's code it uses, taken when it is built.
- **Lite and the station never talk.** The stand-in for ROS delivers
  inside one process and opens no socket, so a laptop running Lite beside
  the trailer cannot reach the arm or be reached.
- **Lite keeps its own files.** Not the station's `~/.config/arm_station`
  or `~/.local/share/arm_station`: on a machine that has both, neither
  reads or changes the other's missions or settings. Not built yet.
- **Nothing in `lite/` is loaded by the station,** and no change is made
  to the station for Lite's sake that changes what the station does.

What stays shared is the source in this repo, so that a fix is made once.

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

**The numpy PyKDL beside the real one** (`lite/station_lite/kdl.py`;
PyKDL 1.5.1). The same IK problems in both, of the size teleop asks for
every tick: 300 goals about a hundredth of a radian away, on the adaptive
gripper's chain, with teleop's weights (1 1 1 0.01 0.01 0.01) and its
`ik_eps`, 1e-10.

```bash
env -i HOME="$HOME" PATH=/usr/bin:/bin taskset -c 0 python3 lite/tools/kdl_bench.py
```

| | Ours | PyKDL |
|---|---|---|
| One IK solve | 1.87 ms, and 1.80 ms in a second run | 0.131 ms, both runs |
| Steps a solve | 18.1 | PyKDL does not say |
| One forward kinematics | 20.0 and 19.5 us | 1.0 us |

All 300 return codes were the same, and where both solved, the joint
values were within 1.28e-12 rad. So ours gives PyKDL's answers and takes
about 14 times as long (14.3 and 13.7). At teleop's 50 ticks a second,
one solve a tick would be about 9% of one of this machine's cores, where
PyKDL's is under 1%: arithmetic on the row above, not a measurement of
teleop. **Not measured:** how many solves teleop makes a tick, and so
what a held stick costs. That waits for teleop running on the stand-ins.

The first version did each small matrix product with its own numpy call
and took 6.3 ms a solve (a scratch script, one run, problems of the same
kind). What brought it down is in `_Compiled`'s docstring: everything that
does not depend on the joint values is multiplied out once a chain. What
is left is about 100 us a step, in five parts of 17 to 22% each (cProfile,
one run): the chain's frames, the Jacobian, the pose error, numpy's SVD,
and the loop's own arithmetic.

How it is checked: `lite/tests_against_real/test_kdl.py` runs each call
in both libraries, 31 tests. Over that file's own problems: 1,200
teleop-sized solves on the five tools' chains, every return code the same
and joint values within 4.5e-12 rad; 800 solves from anywhere to anywhere,
the same ones solved (584) and the same ones given up on, 4 of them with
the other of the two giving-up codes (-100 and -101); 300 out of reach,
given up on by both. Each of eleven ways of breaking a copy of the module
(the blind spot taken out of `Norm`, the IK's first damping 1 for 10, one
Jacobian row's sign, and eight more) failed at least one of those tests;
the unbroken copy passed all 31, and Lite's own 5.

**Not measured:** the station GUI's own memory (it was not running).

## 7. Steps, and what is built

Steps 1 to 3 need no Windows machine.

1. **The stand-ins, on the OptiPlex.** `rclpy` and the messages, the numpy
   PyKDL, the screen arm. Done when the station's GUI flies the arm with
   no ROS on the path. *In progress. Built and checked: the numpy PyKDL
   (section 6) and each tool's description as a plain URDF, 2026-11-12;
   the message types, 2026-11-13 (60 of them, compared with ROS's own:
   168 passed in `lite/tests_against_real`, which holds the PyKDL
   comparison too). Not started: `rclpy` itself (nodes, topics, timers,
   parameters, TF), the screen arm.*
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

- `lite/station_lite/` is Lite's own code. So far `kdl.py`, the numpy
  PyKDL, and `ros/messages.py`, which builds the message classes from
  `.msg` files as it is imported.
- `lite/data/interfaces/` holds those `.msg` files: ours from
  `src/arm_interfaces`, all of them, and the ROS ones the station's code
  imports. `lite/tools/sync_interfaces.py` copies them in and writes the
  small packages under `lite/standins` (`std_msgs`, `sensor_msgs`, ...)
  that give the classes their ROS names; `--check` says what is out of
  date. Run it after a message is added or changed.
- `lite/standins/` goes FIRST on Lite's `sys.path`, and never on the
  station's: its modules are named `rclpy`, `PyKDL` and so on, on purpose.
  `PyKDL.py` there only re-exports `station_lite.kdl`.
- `lite/data/urdf/` holds the arm's description for each tool, expanded
  ahead by `lite/tools/expand_urdf.py`. That one is run with ROS sourced,
  and with `--check` it writes nothing and says which files are out of
  date.
- `lite/tools/` holds what is run by hand: `draw_bench.py` and
  `kdl_bench.py` (section 6), and `expand_urdf.py`.
- `lite/tests/` is what a school laptop could run too.
  `lite/tests_against_real/` compares a stand-in with the real library, so
  it needs the station host. There the stand-ins go LAST on the path, so
  `PyKDL` is the real one and the message packages are ours; ROS's own
  messages answer from a second process. Both from a shell with no ROS in
  it:

  ```bash
  env -i HOME="$HOME" PATH=/usr/bin:/bin QT_QPA_PLATFORM=offscreen python3 -m pytest lite/tests
  env -i HOME="$HOME" PATH=/usr/bin:/bin python3 -m pytest lite/tests_against_real
  ```

`.gitignore` ignores any folder named `build`, `bin` or `lib`, at any
depth: do not name one so under `lite/`.

## 9. Lessons

### 2026-11-12, the numpy PyKDL

**PyKDL has habits nobody would guess, and teleop was tuned on them.**
Found by running each call in both libraries, not by reading:

- `Vector.Norm()` is 0 for a vector whose x is its largest part and under
  1e-6: `Vector(9e-7, 0, 0).Norm()` is 0.0, where
  `Vector(0, 9e-7, 0).Norm()` is 9e-07. `Normalize()` makes the first one
  (1, 0, 0) and returns 0.
- `==` on a Vector, Rotation, Frame or JntArray means within 1e-6, part by
  part. Two vectors half a millionth apart are equal.
- `Rotation.GetRot()` read a turn of 1e-7 rad as none (one of 9.9e-7 was
  seen), and a turn 1e-7 short of half a turn as exactly half. Its test is
  that the matrix's three off-diagonal differences are all under 1e-6.
- `ChainFkSolverPos_recursive.JntToCart`, given a list of Frames, returns
  0 and fills none of them.
- A pickled Rotation came back 1.4e-17 off in one entry, and
  `Frame()[3, 3]` is an IndexError.

The stand-in has the first three, and `Frame()[3, 3]`'s error, on
purpose, with a test for each. It refuses a list of Frames with a
TypeError, where PyKDL fills none in silence, and its pickles are exact.

**A comparison test hit CLAUDE.md's own PyKDL trap.** The first run of the
far-goal IK test said our answer missed its goal by 0.31. Ours was right.
The test kept each tool's real solver for a later check and let that
tool's chain go when its loop moved on, and a PyKDL solver whose chain has
been collected answers wrongly with no error (the trap table, "A PyKDL
solver outlives the chain it was built on"). With the chain kept beside
its solver, the same test passed. The numpy solver holds its own chain.

**A number in a test's comment is a claim too.** Two comments in the new
test file quoted an exploring script's numbers, "4e-11 rad at worst" and
"4 in 1200 on one tool's chain", over a test that runs other problems.
That test's own, measured: 4.5e-12 over 1,200, and 4 in 800 over five
chains. Corrected before the commit.

**Fewer numpy calls, not faster ones.** The first solver, a numpy call for
each 3x3 product, took 6.3 ms a solve; the same arithmetic in far fewer
calls takes 1.8 ms (section 6). `Vector` and `Rotation` are plain Python
floats for the same reason, which was not measured on its own.

**`xacro` writes this machine's path into its first comment.**
`expand_urdf.py` leaves that comment out, and refuses a result that still
holds the workspace's path, so the URDF files are the same wherever made.

### 2026-11-13, the message types

**rclpy on Jazzy checks nothing it is given, and the stand-in was first
written to check everything.** From memory of older ROS, a float field
refused an int. The comparison with the real classes said otherwise: 24
tests failed in its first whole run, most of them a value ours refused
and ROS took. `std_msgs.Float32(data=1)` is taken, and so is
`String(data=5)`. The generated code checks only under
`ROS_PYTHON_CHECK_FIELDS=1`, which nothing on the station sets (grep of
`scripts/`, the launch files and `~/.config/arm_station`). The stand-in
now follows that switch, and every question is asked both ways. What
rclpy does refuse unchecked is what `array` refuses: `Joy(buttons=[1.0])`
is a TypeError.

**Checked, the constructor and the setter disagree, in rclpy itself.**
`Joy(axes=[1])` is taken and `msg.axes = [1]` refused: the constructor
makes the `array` before the setter's check sees the list. Copied, with a
question for each.

**Uncommitted work went out under someone else's commit.** The messages
were half-written in the tree when `b023a27`, "corner camera location
stuff", was committed whole, and carried them among its 102 files. Nothing was
lost; the history says the wrong thing about who wrote what. CLAUDE.md's
"commit your own doc edits promptly", for code as well.

**A count expected of the wrong line.** A break-a-copy script expected
`return lambda value: array.array(typecode, value)` once in
`messages.py`; `_copier` holds it too. It stopped before running
anything.
