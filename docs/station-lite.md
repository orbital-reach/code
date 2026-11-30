# Station Lite: the station on school laptops, all simulated

> **STATUS: FORWARD-LOOKING INTENT, except sections 6 and 9, which are
> EMPIRICAL (2026-11-12 to 2026-11-22, the OptiPlex).** Designed with the
> user on 2026-11-12 (D-069). **Step 1 is done (2026-11-21):** `python3
> lite/run_lite.py` runs the station's own GUI, flying the screen arm, with
> no ROS on the path, on this Linux machine. **Step 2 is done
> (2026-11-22):** the SIMULATION views and the ARM VIEW are drawn without
> a graphics card, and Block Tower Training was finished through the GUI.
> **Step 3 is done (2026-11-22):** one window that fits a 1366x768 laptop,
> no control that needs the trailer. **Step 4 is under way:** Lite
> packaged by PyInstaller and flown from the package (2026-11-23), here, as
> a Linux package. Nothing has run on Windows,
> and no school laptop has been seen. Section 7 says what is built; when a
> step has been run, say so there and in this banner, with the date and
> what was seen. **NOT DONE: the raised floor (2026-11-30).** The station
> and its twin stand on the enclosure's floor, 70 mm up, and Lite was left
> as it was, at the user's word: section 7, "Not done".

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
- "people should just be able to hit install and it work" (2026-11-22,
  choosing Lite's own arm maths, s7): nothing for whoever installs Lite to
  do but install it. Anything Lite must do to suit a slow laptop, it works
  out for itself as it runs.
- "controls for lite should be keyboard based, not mouse/gui, so it
  shouldnt take up room on the view" (2026-11-22): the CONTROLS panel is
  hidden, and the arm is flown from the station's keys (s4).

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
- **Lite cannot reach the real arm.** Its stand-in for ROS opens no
  socket, so that nothing Lite publishes leaves its process and there is
  no `/joy` it could put on the station's graph. Asked of the machine on
  Linux (2026-11-21, s6, "Lite whole"): no socket of any kind and no child
  process while the arm flew. Still to be asked on Windows (s5).
- **Lite keeps its own files.** Its missions, settings and PIN go in a
  folder of its own, never the station's `~/.local/share/arm_station` or
  `~/.config/arm_station`, so that on a machine with both (the OptiPlex,
  while Lite is developed) neither changes the other's. Built
  (2026-11-21, `station_lite/home.py`): `%LOCALAPPDATA%\StationLite` on
  Windows, `~/.local/share/station_lite` elsewhere.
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
  reads or changes the other's missions or settings. Built 2026-11-21;
  the bullet above has where.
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
| GStreamer | pygame's mixer; a mission's music converted to OGG when the Lite bundle is made | pygame publishes Windows builds that carry their own decoders, so the laptop's codecs do not matter. Built 2026-11-22 (`station_lite/sound.py`); not run on Windows or a speaker yet |
| Piper, the voice | Voice lines made on the OptiPlex when the bundle is made, with the station's own voice | Nothing about speech runs on the laptop. Built 2026-11-22 (`lite/tools/make_voice.py`) |
| PyQt5 from apt | PyQt5 from PyPI | It publishes Windows builds. Not yet run by us |
| xacro at launch | The description expanded ahead, one URDF per tool | A text file |
| `colcon`, launch files, the desktop icon | One packaged program (PyInstaller) in an installer IT can push | A common route for PyQt programs. Built and flown here as a Linux package, 2026-11-23 (s6); not yet on Windows, nor in an installer |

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
and the MISSION LOG. Not the SIMULATION views, since 2026-11-28 (below).

Hidden, not greyed: SWITCH TO REAL ARM, TURN ARM ON, RESTART CAMERAS, the
TOOL choices that need hardware, SCAN OPTIONS, the Flashlight slider and
everything else in "left out" above. A control that can never work on a
laptop is not shown.

**As built (2026-11-22, `station_lite/laptop.py`):** the station's own
`single_window` layout, maximized, with as many camera views at once as
the screen's width takes (4 on a 1366-wide laptop, the other two in the
strip under them), only the twin's six views, and hidden: RESTART
CAMERAS, the CAMERAS / SIMULATION switch, SHUT DOWN (Lite ends with its
window), BLOCK CODE, the Flashlight, and the Startup switches page.
SWITCH TO REAL ARM, TURN ARM ON, the TOOL list and SCAN OPTIONS were in
none of Lite's grabs. The TOOL list waits for arm_power to say what is
fitted (`ui/views.py`), and SCAN OPTIONS for a lidar cloud, neither of
which Lite has; why the other two do not show was not read. The
station's code is unchanged.

**One view of the arm, the ARM VIEW** (the user, 2026-11-28, after the
first run on the dev laptop: "i dont want the 6 camera views "window"
anymore. the only view i want of the arm is the 3d view (this is also
where all the mission objects should be seen too ..."). Superseded above:
the camera views at once and the twin's six. The GUI is built with no
cameras, so no tile is made and the twin draws no picture (0 in
lite_drive's run); the cameras' side is only PATH's tab, 34 px, and its
list when open, and the ARM VIEW and the mission pane share the rest. The
open mission's scene is drawn in the ARM VIEW (`station_lite/arm_view.py`):
its scenery, platforms, blocks and done light, as the twin's cameras drew
them, without its sky; the bridge's plain box for each of its things is
left out there, and their names stay. That box was what turned green
while held (`ros/object_markers.py`, HELD_COLOUR); whether the scene's own
block shows holding was not looked at. Block Tower
Training was finished through the GUI with it (test_tower_runs.py, 1
passed in 84.4 s, 2026-11-28). **No Custom missions tab** (the user, the
same day: "there should no longer be a custom missions tab because there
is no way to create custom missions anymore"). Superseded the same day
("remove make a new mission and change this mission from options and get
rid of the simulations tab which is rduant"): All missions alone, its tab
row hidden, and Options without "Make a new mission..." or "Change this
mission...", the only ways into the mission editor (`laptop.fit_mission_list`).
Delete, the songs, the lighting and the rest of Options stay.

**The arm drawn from both sides** (the user, the same day: "the arm seems
to have holes in it in places"). `reduce_meshes.py`'s vertex clustering
leaves faces wound the wrong way round, and Lite dropped every face facing
away, so such a face was a hole: 8,053 pixels of background inside the
adaptive gripper's arm over 72 views at 640 x 480, measured 2026-11-28,
and none drawn from both sides, at 9.5 ms a picture against 6.4
(`station_lite/robot_view.py` has the counts). VTK's quadric decimation
kept the parts' volumes (link4 24.9 cm3 of 24.0, clustering 6.0) but
still wound some faces wrong (link6, 49 edges), and would make VTK a
need of the mesh tool; not taken.

**Each scene's own world in the ARM VIEW** (the user, 2026-11-28:
"the moon base builder one does not generate moon scenery -- still shows
in space lol"). A scene's ground and sky (sim_scenes' `ground` and `sky`:
the Moon's grey and black, Mars's red and dust, the launch pad's grass
and blue) were never drawn from the ARM VIEW's own view: each is a few
huge triangles, nearly always with a corner behind the camera, and
view3d dropped such a triangle. From the default view, each of the six
(Moon, Mars, launch: ground and sky) left the whole picture background.
They are now cut at the camera (`view3d._clip_near`), and a scene with a
sky hides the ARM VIEW's own starfield. Seen in grabs of the three
missions at 1366 x 700; the sky shows once the view is turned towards
the horizon. **Its cost**, 560 x 420 on the dev laptop: the arm alone 12
ms a picture, Moon Base Builder 97 ms as first drawn here, 38-42 ms
once a scene's still parts were made once and merged by colour
(`scene_view.SceneItems`) and triangles off the picture left out. And the
ARM VIEW paces itself: the next picture waits until drawing has had at
most 0.4 of the GUI thread (`arm_view.BUSY_SHARE`), about ten pictures a
second for Moon Base there. Not left out: the 4,203 of its 18,369
triangles under half a pixel, which would take small far rocks whole.

**The station's CONTROLS panel, with its keys on it** (the user,
2026-11-28: "can we add a controls tab like in the real gui, except this
one shows what controls the keyboard buttons map too", then, after a list
of keys was tried and turned down, "could we have a control layout
similar to manual mode in normal gui but labeled with keyboard buttons so
we know what does what? not a fan of current layout because it requires a
lot of reading"). Superseded below: the panel hidden. It is shown, open,
and each control wears its keys as small caps (`station_lite/key_caps.py`):
a stick a key at each edge it pushes towards, a slider at its ends, a
button in its top right corner. Worked out from the keys, the /joy
contract and each control's semantics, so Manual, Assisted and Single
joint mode are each dressed as the panel lays them out
(`lite/tests/test_key_caps.py`); the keys drive the panel as before, so a
held key's stick moves under its cap. At 1366 x 728 the controls needed
271 px of height and the station's split gave 263, a scroll bar; the
panel is given what they need, from the ARM VIEW, which keeps at least
200 px (`laptop.room_for_controls`): 275 px there, no scroll bar.

**BLOCK CODE, in the right half** (the user, 2026-11-28: "you dont have
to use turbo warp -- whatever we use, i want it to be in the right side of
the screen where mission stuff normally is, and the arm view still be on
the left side ... ultimately i leave that decision up to you").
`station_lite/block_pane.py`: BLOCK CODE in the mission pane's title row
puts the blocks in that pane's place, the ARM VIEW out on the left, and
MISSIONS puts the missions back. Chosen: Lite's own blocks, drawn with Qt.
Not TurboWarp (a second program in a window of its own, for IT to approve,
that cannot sit in half of Lite's), and not Blockly in Qt's web engine
(not installed here; a copy of Chromium in the package, wanting a graphics
card). A palette in Scratch's colours, a program a block is dragged or
clicked into, repeat holding blocks of its own, RUN, STOP, CLEAR; the block
running lit; the program kept in Lite's folder. Each block is one of
block_bridge's requests, run by `station_lite/block_engine.py` through the
station's own `blocks/runner.py`, its feed on /station/code/joy as the
bridge's, and the GUI's own BLOCK CODE switch (its button hidden; no
TurboWarp started, `app.stand_in_for_turbowarp`) letting it reach the
CONTROLS. No socket. Measured 2026-11-28 (`lite/tests/blocks_drive.py`,
offscreen): down 1, left 1 twice, close, wait 0.5 s, up 1 square finished
in 8 runs of 8, the tool 9.8 cm left (10 asked) and back within 2 mm of
its height. Going to the blocks folds CONTROLS to its title row and gives
the blocks 0.6 of the width; MISSIONS puts both back.

**Every block of the station's that Lite can run, in sections** (the user,
the same day: "the block code you added is super minimimal. i want you to
add all the blocks that existed befor that pertained to our system,
including the background change stuff. the code blocks should also be
well organized, including sections for general blocks like while and if
and sections for arm specific blocks"). `station_lite/block_catalogue.py`:
the station's own blocks in its sections and words (arm_blocks.js's
GROUPS: Arm, Gripper, Things, World, Mission) and Scratch's general ones
in Scratch's (Control: wait, wait until, repeat, repeat until, while,
forever, if, if/else, stop; Operators: + - x /, pick random, round, > < =,
and, or, not; Variables: set, change, and the variable), 55 blocks, each
section its colour. Value blocks (rounded) and yes-or-no blocks (square)
are dropped into slots. The engine runs a program as a generator, pausing
at each arm block, wait, and turn of a loop, so "forever" never holds the
robot side; a failing block ends the program, as the station's do. The
Things and World blocks are twin_scene's SimEdit and reset, done by Lite's
scene player on the same SceneWorld calls (`scene_player.edit`, `reset`);
with BLOCK CODE on, a scene has the floor grid and no walls drawn, and
with no mission open block code has its own scene, as the twin does. The
ARM VIEW draws each change, and its light follows "set the light". Left
out, as Lite cannot do them: the flashlight, the magnet and changing the
tool, the arm picture on TurboWarp's stage, "say my own words" (its PIN
setting and word filter), and the hat "when the mission's tower is built"
("wait until tower built?" does its work). "say" sends the station's
phrase to the sound node and shows it in the pane; Lite's voice speaks
only what was spoken ahead (s7), so it is very likely not heard (inferred
from that, not tried).

**No walls** (the user, 2026-11-28: "can we get rid of the walls in
lite", and, asked, both the drawn walls and the arm's limits there, the
floor kept). Teleop's `ee_bounds` and `body_bounds` are opened sideways
and up to 10 m and keep enclosure.yaml's floor (`stack.NO_WALLS`,
`open_walls`); `test_launch_params.py` now holds those four as the only
parameters that differ from robot.launch.xml's, and was not run here (it
needs the station host). The enclosure's markers are not made, so no
wall is drawn. Key B (and the panel's Invisible walls) now switch only
the floor. Whether teleop lets the arm past the old walls was read from
its parameters, not flown.

**Flown from the keyboard** (the user, 2026-11-22, s1; `station_lite/keyboard.py`).
The CONTROLS panel is hidden (superseded 2026-11-28, above), and the mission panel has its height. The
keys are the station's own (arm_teleop's keyboard_teleop.py: W S A D Q E
to move, SPACE to stop, F and R V for the gripper, H home, M Head mode, 3
Assisted mode, and the rest), with Z and X added for the previous and
next waypoint, which had none. Each drives the hidden panel through its
public calls, as the station's gamepad does, so the panel still sends the
one /joy frame. F1 shows every key over the window, and the title says
so; nothing else takes room. Keys are taken only while the window has the
focus and no text box or dialog does, and SPACE does not also click a
button. Before this, at 1366 wide with PATH open, CONTROLS had under 500 px
and its STOP was behind a sideways scroll bar.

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

**The station's own teleop on the stand-ins, against itself on ROS**
(2026-11-13; with no walls, it turned out: see "What a teleop tick costs"
below, which has the runs redone with them). `lite/tests_against_real/teleop_drive.py` puts
`cartesian_teleop`, from `src/`, through one script of stick pushes, calling
its own callbacks in a fixed order (a joint state, a `/joy`, one tick), once
under a sourced ROS and once on the stand-ins, each in its own process.

- **The commands agree.** Over a 920-tick form of the script (860
  trajectories published in each world), the joint angles commanded
  differed by 1.1e-12 rad at most with the adaptive gripper, 5.5e-13 with
  the flexible one and 4.7e-13 with a bare flange. The test's limit is
  1e-6.
- **Held forward until the arm can reach no further**, it stops in the
  same place in both, within the test's 1e-3 rad (not read more finely).
  That run is asked for with `LITE_SLOW=1`: 52 s.

**What a teleop tick costs, in the station's configuration** (2026-11-21:
the same script, flown with the station screen arm's parameters and start
pose, each `_tick` timed, the median of each 100 ticks; each world pinned
to one core, `taskset -c 7`, while other sessions' test suites ran, load
average 2.7 to 3.8 on 8 cores). The tick's budget is 20 ms, 50 a second.
Held forward, three tools:

| Medians of 100 ticks | on ROS (PyKDL) | in Lite (numpy) |
|---|---|---|
| Moving freely (ticks 0-399) | 0.76-1.27 ms | 4.49-5.77 ms |
| Held against the enclosure, nothing moving | 16.6-22.6 ms | 94-125 ms |
| Pulled back off it (the last 60 ticks) | 0.84-1.07 ms | 5.19-9.80 ms |

It met the enclosure at tick 494 (adaptive gripper), 440 (flexible) and
616 (bare flange); teleop's `blocked` was true for 624, 678 and 502 of the
1,160 ticks, the same in both worlds. The largest step in every 100 ticks
before then was the full 0.0043 rad; whether the steps shrank just before
it stopped was not looked at. The commands in
the two worlds differed by 1.0e-14, 8.0e-15 and 1.5e-14 rad at most; and by
9.5e-15 over the short script (adaptive gripper, 620 ticks, none blocked,
0.78-0.88 ms a tick on ROS and 4.72-5.16 ms in Lite).

**So flying freely, the numpy PyKDL fits: about 5 ms of 20.** A tick is
over budget only while the stick holds the arm against a wall, where
nothing moves, and where the station itself is at or over its budget on
this machine.

**Superseded:** the 2026-11-13 table that stood here (0.66-14.4 ms on ROS,
4.2-157 ms in Lite, a tick over budget "near the end of its reach", "the
arm would slow to a third of its speed or less there") was measured with
teleop flying on its defaults: walls at +/-10 m, no floor, from the generic
arm's start pose. `teleop_drive.py` had handed it the enclosure markers'
section of enclosure.yaml (s9, 2026-11-21). No one flies that arm. The
"commands agree" figures above it were taken the same way; with the walls,
1.5e-14 rad or closer in each run measured (above).

And a finding about the station itself: held against a wall, teleop on real
ROS spends 16.6-22.6 ms of each 20 ms tick, on this OptiPlex, on one core,
under the load above. Not measured on the station as it runs.

**The window while teleop is slow** (2026-11-21, `lite/tests/lite_drive.py
25 "Forward and back"`: Lite whole, offscreen, the CONTROLS slider held at
full for 25 s, about 15 of them with teleop `blocked`; not pinned, load
2.4). A 20 ms timer in the GUI's own thread ran on time: gaps of median
20.1 ms, 95th percentile 20.8 and worst 24.1 while teleop was held at the
wall (765 gaps), and 20.1, 20.9 and 46.6 while it flew free (485). So a
100 ms teleop tick does not freeze the window, in one process. What it
costs is teleop's own rate at a wall, about 10 ticks a second, and a core.

**Lite whole** (2026-11-21, `lite/tests/test_lite_runs.py` and
`lite_drive.py`): from `main()`, the windows were up in 0.65-0.71 s and the
splash had lifted by 0.66-0.73 s (three runs; the probe looks every 50 ms).
The on-screen controls moved the arm. While it flew, /proc listed no socket
of any kind and no child process. Afterwards the empty HOME it was given
held nothing, and Lite's own folder held what the station copies out on a
first start, its missions and objects. Qt said it would use
`/tmp/runtime-<user>`, as it does with `XDG_RUNTIME_DIR` unset; whether it
wrote there was not looked at. Its memory, as a 10 s push ended: 110,600 kB
resident, the most it held (VmHWM, one run, offscreen, the adaptive
gripper, and no drawn ARM VIEW yet).

**Not measured:** the station GUI's own memory as the station runs it,
with RViz.

**Lite's screen arm beside the real one** (2026-11-22, with the user's
leave; `lite/tests_against_real/test_mock_arm.py`, `LITE_REAL_MOCK=1`).
mock_arm_drive.py starts the four programs control.launch.xml starts for
the screen arm, on a private ROS domain, LOCALHOST, each in its own
session, and stops each by its process group; then Lite's ScreenArm; and
puts each through a 0.5 s step, a teleop-like stream (a point every 20 ms,
20 ms out, joint1 at 0.4 rad/s), a gripper move and a trajectory for the
wrong joints.

| | real, run 1 | real, run 2 | Lite before | Lite after |
|---|---|---|---|---|
| Half of the step at | 254.2 ms | 253.7 ms | 265.6 ms | 255.3 ms |
| Share of the step at 0.25 s | 0.501 | 0.503 | 0.473 | 0.499 |
| Behind the stream, median and 90th percentile | 5.34, 8.01 mrad | 5.34, 8.0 | 12.46, 12.64 | 5.25, 8.0 |
| /joint_states' names | sorted | sorted | the description's order | sorted |

Rate (10.0 ms), starting positions, velocity (0, -0 on a negative mimic),
effort (0, NaN where a joint has no effort interface), the gripper's mimic
joints and the refusal (nothing moved) agreed from the first run. "Lite
before" is the first comparison, on 2026-11-21's screen arm; "Lite after"
is with the trajectory started where the joints were commanded as it
arrived and sampled one period ahead, and the names sorted. The step's
delay, fitted by least squares to its straight part, says it best: real
-0.73 and -1.32 ms, Lite now 0.52, 0.30 and 0.32, Lite sampling at the
update again 10.33 and 10.32. The test holds that within 5 ms, the stream
within 1.5 mrad and the share at 0.25 s within 0.02; an unbroken copy
passed all 9, the copy sampling at the update failed the step and stream
tests, and one with the old name order failed 3 (of 8, before the 9th,
below). Each real run's programs were stopped, and none of their names was
left in `ps`.

Once, a copy with the break passed every test, under the same stream limit
it fails now; why was not found. The 9th test since asserts that Lite's
side imported the workspace's own screen_arm.py (CLAUDE.md, "A mutation
patched into a module the tests load by file path lands in a second copy").

**The window on a laptop** (2026-11-22, offscreen, Block Tower Training
open, PATH open; each window's least width, `minimumSizeHint`):

| | least width |
|---|---|
| The station's `single_window` as it is | 1,574 px |
| ...with the trailer-only controls hidden (laptop.py) | 1,476 px |
| ...and 4 camera views at once in place of 6 | 1,268 px |
| ...and 2 views at once (two bigger tiles) | 1,524 px |

So a 1366x768 laptop (about 1,356 px inside the frame) gets 4 at once, and
the window fits; its least height is 608 px. Of the 1,574: the operations
side 556, the cameras side 1,014 (its grid of three across 630, PATH 330).
A grab at 1356x700 showed every part, CONTROLS scrolling sideways (s4).

**The voice spoken ahead** (2026-11-22, `lite/tools/make_voice.py`): the 13
seed missions have 100 pages, all different; Piper (`en_US-ljspeech-high`,
the station's) spoke them in 6 min 14 s on the OptiPlex, at most 455 MB of
memory, into 43.9 MB of WAV. Too big to leave so in an installer:
converting to OGG, which pygame plays, is the packaging's to do.

**The package** (`lite/packaging/station_lite.spec`; PyInstaller 6.22.3
in a venv over this machine's Python 3.12.3, so with apt's PyQt5 5.15.10
(Qt 5.15.13), numpy 1.26.4 and pygame 2.5.2. A Linux package: none of
these sizes is Windows'):

| | on disk (`du -sh`) |
|---|---|
| The first build, 2026-11-22, with everything `collect_submodules` reaches | 521 MB |
| ...with OpenCV left out, 2026-11-23 | 228 MB, 991 files |
| of which `data/` (the voice, as WAV, 43 MB of it) | 44 MB |

OpenCV came in only because the spec gathers every module of arm_station
and arm_vision: four import it (`radar/draw.py`, `shake/draw.py`,
`tag_detector.py`, `tags.py`), and a running Lite loads none of them (592
modules with Block Tower Training open, OpenCV not among them, one run).
A second run listed what else it loads besides its own code and Python's:
PyQt5, numpy, pygame and PyYAML; and `pkg_resources`, which pygame tries
and does without (`pygame/pkgdata.py`), and what Ubuntu's Python loads at
its own start (apport's hook, matplotlib's `mpl_toolkits`), which a bare
`python3` loads too. The largest single file left is Qt's ICU data,
30 MB, from apt's Qt. Three builds were timed: 22.1, 22.2 and 25.6 s.

Built from a shell with ROS sourced, the package had 11 more files and
236 MB: Gazebo's transport (`gz.transport13`), with protobuf and ZeroMQ,
through an import `twin_scene.py` makes inside the method Lite replaces.
With `gz` left out as well, the builds from the two shells held the same
991 files.

**The selftest from the package** (2026-11-23, offscreen; five runs, each
of its own build, the last with its stdout and stderr closed): ready
0.95-1.05 s after `station_lite/app.py` loaded, and Q held for 1 s moved a
joint 0.206-0.219 rad. From source, one run: 0.98 s and 0.193 rad. With
stdout and stderr closed, the package wrote its log (18 `[INFO]` lines and
the selftest's) to `lite.log` and the line to `selftest.json`.

**Step 2: the twin and the ARM VIEW drawn** (2026-11-22, the OptiPlex, load
average under 1 unless said):

- **The meshes**, reduced by `lite/tools/reduce_meshes.py`: 17 files, from
  about 97,000 triangles for the arm alone to 4,135 in all, 92 KB. The
  adaptive gripper's arm is about 3,200 of them.
- **A simulated camera's picture** (320x240, Block Tower Training's scene,
  5,263 triangles in it, 27 items): 21.2 ms with a new QPolygonF, three
  QPointFs and a QColor for each triangle, 10.4 ms with one triangle
  reused through numpy, colours cached, and see-through faces culled (ten
  pictures each, one run). On their own, the two loops cost 4.62 and 1.84
  us a triangle (2,500 small random triangles).
- **Block Tower Training through the GUI** (`lite/tests/tower_drive.py`,
  offscreen): goal met in each of three runs. In the second, timed: 77.2 s
  of CPU over 100.3 s, three quarters of one core for all of Lite, of
  which drawing the twin's 1,706 pictures took 28.8 s, 16.9 ms each,
  slower than alone while it shared the process. Each of the six steps
  took 13.1-19.0 s. The third run was the test's: 1 passed in 99.9 s.
- **The window's own timers with the mission open** (lite_drive.py, 12 s,
  one run; its scene up and the six SIMULATION tiles watched, but the arm
  did not move, so the twin drew 8 pictures and re-sent the rest; the
  ARM VIEW, behind its closed drawer, does not redraw): gaps of median
  20.4 ms, 95th percentile 46.6, worst 72.1, against 20.1, 20.9 and 46.6
  with no scene (s6 above). Why later was not looked into.
- **Memory**, as a run with the mission open ended: 128,492 kB resident at
  most (VmHWM, one run).

## 7. Steps, and what is built

**Not done: the raised floor (2026-11-30).** The enclosure's floor moved
from base_link's 0 (the bottom of the arm's base) to 0.070 m, where joint 1
begins, for the station, the twin and the missions (`station-roadmap.md`,
"The floor raised for everything"). The user: "dont do lite yet. make a
note that lite has not been done". Nothing in `lite/` was changed, but Lite
reads three things the change touched, so it is now half on the new floor.
Read from the code, NOT RUN, and `lite/tests` not run since:

- **Raised, from the shared files:** its teleop's bounds (from
  `enclosure.yaml`, through `params.py`), so the screen arm stops 70 mm
  higher; its walls (`scene_view.enclosure_items`), from 0.070 up; and its
  scenes' things (`sim_scenes`, whose floor is read from `enclosure.yaml`
  through Lite's ament stand-in), standing at 0.070, with the five tower
  missions in their new places.
- **Not raised, Lite's own:** the floor it draws (`scene_view.floor_items`,
  at z 0), so the things float 70 mm over it and the walls stand 70 mm
  off it; and its block code (`block_engine.py`), which counts a program's
  z from base_link's 0 where the station's now counts from the floor
  (`runner.parse`'s and `World`'s `floor`, left at 0.0 there).
- **To do it:** the floor drawn at `sim_scenes.enclosure_floor()`, hiding
  the base under it as the twin's floor does (the floor is a back layer in
  `view3d`, so it hides nothing as it is); `block_engine` given the floor
  for `br.parse`, `br.World` and its tool and thing reporters, as
  `blocks/node.py`; then `lite/tests`, the tower run among them.

Steps 1 to 3 need no Windows machine.

1. **The stand-ins, on the OptiPlex.** `rclpy` and the messages, the numpy
   PyKDL, the screen arm. Done when the station's GUI flies the arm with
   no ROS on the path. *Done, 2026-11-21: `python3 lite/run_lite.py`, and
   the on-screen controls fly the screen arm (`lite/tests/test_lite_runs.py`;
   s6, "Lite whole"). Built: the numpy PyKDL and each tool's URDF
   (2026-11-12); the message types, rclpy and the URDF reader (2026-11-13);
   the screen arm, the supervisor, the stack with robot.launch.xml's
   parameters (held against the launch file and the real rcl), Lite's own
   folder and the launcher (2026-11-21). 94 passed in `lite/tests`, 197
   passed and 2 skipped in `lite/tests_against_real`. Not built: a TF
   listener (only nodes Lite leaves out use one), the lidar and the magnet
   as tools.*

   *The screen arm compared with the real mock stack, 2026-11-22, with the
   user's leave (s6, "Lite's screen arm beside the real one"), and made to
   match it.*

   **The arm maths: Lite's own numpy PyKDL, the user's choice on
   2026-11-22.** With the station's walls, Lite's tick is about 5 ms of 20
   flying freely and 94-125 ms only while held against a wall, and the
   window keeps time then (s6, "What a teleop tick costs"). Step 4
   measures it again on a machine slowed to a school laptop's guess (a
   laptop's core is slower than the OptiPlex's by a factor nobody has
   measured): a measurement made while Lite is built, never a step for
   whoever installs it (s1). Not taken: the real PyKDL from conda-forge
   (whether it packages cleanly was unknown); making the numpy one faster
   (ESTIMATED at perhaps half, not tried); teleop in a second process
   (measured not needed for the window, s6).
2. **The drawn ARM VIEW and scenes, on the OptiPlex.** Done when Block
   Tower Training can be finished. *Done, 2026-11-22: finished through the
   GUI in assisted mode, the tower red, green, blue on the pad and the goal
   met (`lite/tests/test_tower_runs.py`, LITE_SLOW=1; s6). Built:*

   - *The twin's own descriptions, per tool (`expand_urdf.py`, through
     arm_gazebo's `twin_description.py`), and the meshes reduced
     (`reduce_meshes.py`).*
   - *`view3d.py`, the painter-drawn 3D; `robot_view.py`, the arm from a
     description and joints; `scene_view.py`, the twin's world.*
   - *`scene_player.py`, twin_scene.py's job: the scene played by
     `sim_scenes.py`'s rules, its state sent by twin_scene's own
     `_send_state`; arm_gazebo's `sim_objects.py` and `sim_view_objects.py`
     run unchanged on it, so `/objects` (assisted mode, the ARM VIEW's
     objects) and each view's outlines are there.*
   - *`sim_cameras.py`, the SIMULATION views on `/cameras/sim_*`: only the
     watched ones, at most two a tick, a still one re-sent every 0.5 s.*
   - *`arm_view.py`, the ARM VIEW as station_arm.rviz says: its Orbit view,
     the RobotModel, every enabled MarkerArray topic with its own QoS.*
   - *`twin.py`; and the station's own `enclosure_markers` in the stack.*

   *Not drawn yet: line markers (the joint highlight in JOINT_EDIT) and
   mesh markers; the flashlight; block code's edits to the scene. Open: the
   window's timers run late with a mission open (s6); the first leg of a
   mission is planned before its things are on /objects (s9).*
3. **The laptop layout,** and the hardware-only controls hidden. *Done,
   2026-11-22 (s4, "As built"): `station_lite/laptop.py`, applied to the
   window the station builds. test_lite_runs.py checks it on the real
   window: one maximized window, each trailer-only control a widget the
   station builds and none showing, only the twin's six tiles, no Startup
   switches; four breaks of a copy each failed it. Not on a real laptop:
   sized offscreen at 1356x700. Flown from the keyboard since the same day
   (s4): Block Tower Training finished by keys alone (test_tower_runs.py, 1
   passed in 101.1 s), and four breaks of the keyboard each failed
   test_keyboard.py or test_lite_runs.py.*
4. **Windows.** Sound, file paths, packaging, and a run in a small Windows
   virtual machine with no graphics card. *In progress. Done 2026-11-22:
   what would have stopped Lite starting on Windows, found by reading every
   module Lite loads (167): station_app named `signal.SIGHUP`, and
   children.py called `ctypes.CDLL(None)` as it was imported, both errors on
   Windows. Mended in the station, nothing changed on Linux (the station's
   suite: 3,358 passed, 1 skipped); `lite/tests/test_windows.py` acts both
   out and loads Lite and the station's GUI, and fails with either mend
   undone. And `run_lite.py` starts Python in UTF-8 mode on Windows, whose
   own code page would misread the station's files.*

   *Sound, 2026-11-22: the station's own sound node runs in Lite with every
   rule of it, handed pygame players through the arguments its tests use
   (`station_lite/sound.py`): the music on pygame's mixer, and the voice
   reading pages Piper spoke ahead, here, with the station's own helper,
   voice and settings (`lite/tools/make_voice.py`; s6). LISTEN on a seed
   mission's page reads it (test_lite_runs.py). Not yet: a teacher's
   objects' sounds (Lite gives the node a player that plays nothing), a
   page a teacher writes in Lite (not spoken ahead: not read, said once in
   the log), and any sound from a real speaker (the tests use SDL's dummy
   output).*

   *Packaging, 2026-11-23: `lite/packaging/station_lite.spec` builds one
   folder, `StationLite`, holding Lite, the station's code, the stand-ins
   and `lite/data`, and no ROS, OpenCV or Gazebo (s6). Built and run here,
   as a Linux package. Its selftest (`STATION_LITE_SELFTEST=<seconds>`,
   `station_lite/app.py`) is what is to be run on Windows: once the station
   is up it holds Q for a second, and one line says how far the arm moved
   and where rclpy and PyKDL came from, on stdout and in `selftest.json` in
   Lite's folder. The package is windowed, so on Windows it has no
   console, and Python no stdout or stderr: Lite then keeps its log in
   `lite.log` there. Run here with both closed, the package did so (s6).
   `lite/tests/test_package.py` runs the selftest from source, also with
   stdout and stderr gone, and, given a PyInstaller
   (`STATION_LITE_PYINSTALLER`), builds the package and flies it: the Lite
   suite with it, 150 passed and 1 skipped (the slow tower run). Five breaks
   of a copy each failed it: OpenCV let back in, `lite/data` left out, Q
   never pressed, no `lite.log`, no `selftest.json`. And Lite now checks its
   stand-ins by what they are, not by where their files are (s9).*

   *SAVE TAG AS, in the station's OBJECTS AND TAGS, needs OpenCV. In the
   package it says so in the station's own words: "arm_vision is not
   installed here, so tags cannot be drawn (No module named 'cv2')".
   Printed tags are left out of Lite (s3), but Lite hides nothing in that
   editor, which opens after the teacher's PIN as on the station (read in
   `mission_view.py`, not tried in Lite). Which of it Lite should show is
   open.*

   *Not yet: the voice as OGG (43 MB of WAV in the package), and a run on
   Windows itself, which needs a Windows machine or virtual machine: the
   spec run there by a Windows Python (its docstring says which), the
   selftest, and s5's questions asked of the machine.*
5. **The IT package,** and a school laptop when one can be had. *Not
   started.*

Later, and only if wanted: a gamepad, moving missions from the station to
the laptops. (Block coding was asked for on 2026-11-28: s4.)

## 8. Where the code lives

`lite/` at the top of this repo. It is not a ROS package: it has no
`package.xml`, and a `COLCON_IGNORE` so that `colcon build` never looks in
it. The station's packages are imported from `src/`, not copied.

- `lite/run_lite.py` starts Lite. It puts `lite/standins` first on the
  path, then `lite/`, then the station's own packages from `src/`
  (`arm_station`, `arm_teleop`, `arm_vision`), and calls
  `station_lite.app.main()`: Lite's folder set (`home.py`), a refusal to
  start on a real rclpy or PyKDL, the robot side started (`stack.py`), and
  the station's own `station_app.main()`, whose bridge joins Lite's rclpy.
- `lite/station_lite/` is Lite's own code: `kdl.py`, the numpy PyKDL;
  `ros/messages.py`, which builds the message classes from `.msg` files as
  it is imported; `stack.py`, what robot.launch.xml starts for the screen
  arm, with its parameters; `screen_arm.py`, in place of ros2_control's
  mock arm, its controllers and robot_state_publisher; `supervisor.py`,
  the station's readiness rules on what Lite gathers; `params.py`, a ROS
  params file read as rcl types it; `home.py`, Lite's own folder.
- `lite/data/interfaces/` holds those `.msg` files: ours from
  `src/arm_interfaces`, all of them, and the ROS ones the station's code
  imports. `lite/tools/sync_interfaces.py` copies them in and writes the
  small packages under `lite/standins` (`std_msgs`, `sensor_msgs`, ...)
  that give the classes their ROS names; `--check` says what is out of
  date. Run it after a message is added or changed.
- `lite/standins/` goes FIRST on Lite's `sys.path`, and never on the
  station's: its modules are named `rclpy`, `PyKDL` and so on, on purpose.
  `PyKDL.py` there only re-exports `station_lite.kdl`. `rclpy/`,
  `tf2_ros/`, `urdf_parser_py/` and `ament_index_python/` are the same:
  names over `station_lite/ros/core.py`, `station_lite/urdf.py` and
  `station_lite/paths.py`.
- `station_lite/ros/core.py` is rclpy in one process: a published message
  goes straight to the subscribers' queues, and a callback runs when its
  node is spun. No socket. Its rules are tested against themselves only
  (`lite/tests/test_ros_core.py`), not against rclpy.
- `station_lite/paths.py` answers `get_package_share_directory` with
  `src/<package>` here, under `STATION_LITE_PACKAGES`, or, packaged, the
  package's `packages/<package>`, and only for the packages Lite carries
  (`CARRIED`). Not `arm_gazebo`: where its
  `twin.launch.xml` is found, the GUI starts a Gazebo twin.
- `lite/data/urdf/` holds the arm's description for each tool, expanded
  ahead by `lite/tools/expand_urdf.py`. That one is run with ROS sourced,
  and with `--check` it writes nothing and says which files are out of
  date.
- `lite/tools/` holds what is run by hand: `draw_bench.py` and
  `kdl_bench.py` (section 6), and `expand_urdf.py`.
- `lite/tests/` is what a school laptop could run too.
  `lite/tests/lite_drive.py` runs Lite whole and reports what it saw, as
  JSON; `lite/tests/test_lite_runs.py` is step 1's test.
  `lite/tests_against_real/launch_params_dump.py` evaluates
  robot.launch.xml with launch's own parser, for `test_launch_params.py`.
  `lite/tests_against_real/` compares a stand-in with the real library, so
  it needs the station host. There the stand-ins go LAST on the path, so
  `PyKDL` is the real one and the message packages are ours; ROS's own
  messages answer from a second process. Both from a shell with no ROS in
  it:

  ```bash
  env -i HOME="$HOME" PATH=/usr/bin:/bin QT_QPA_PLATFORM=offscreen python3 -m pytest lite/tests
  env -i HOME="$HOME" PATH=/usr/bin:/bin python3 -m pytest lite/tests_against_real
  ```

- `lite/data/meshes/` holds the reduced meshes (`lite/tools/reduce_meshes.py`,
  `--check` like expand_urdf), and `lite/data/urdf/twin_<tool>.urdf` the
  twin's descriptions.
- The twin and the ARM VIEW: `station_lite/view3d.py` (drawing),
  `robot_view.py`, `scene_view.py`, `scene_player.py`, `sim_cameras.py`,
  `arm_view.py` and `twin.py`. `app.stand_in_for_gazebo_and_rviz` hands the
  station's GUI the last two in the places it looks them up: no change to
  the station's code. `run_lite.py` puts `src/arm_gazebo/scripts` on the
  path, for `sim_scenes.py`, `twin_scene.py`, `sim_objects.py` and
  `sim_view_objects.py`; the package finder still never finds arm_gazebo.
- `lite/tests/tower_drive.py` finishes Block Tower Training through the
  GUI, by keys; `lite/tests/tower.py` builds the tower through the scene
  alone.
- `station_lite/laptop.py` fits the station's window to one screen, and
  `station_lite/keyboard.py` flies the arm from the keys (s4), and
  `station_lite/key_caps.py` puts each key on the CONTROLS it drives.
- `station_lite/block_pane.py`, BLOCK CODE's pane, and
  `station_lite/block_engine.py`, which runs its programs, and
  `station_lite/block_catalogue.py`, the blocks and their sections (s4);
  `lite/tests/blocks_drive.py` runs one through the whole window.
- `station_lite/sound.py` gives the station's sound node pygame players;
  `lite/tools/make_voice.py` speaks every seed mission's page ahead into
  `lite/data/voice`, which is not in git (`lite/.gitignore`): run it on the
  station host, where Piper is, and the packaging will.

- `lite/packaging/station_lite.spec` builds the package (PyInstaller, one
  folder), run from `lite/packaging`, into `dist/` there, which git
  ignores; its docstring has the commands, the Python to run it with, and
  what goes in where. `lite/tests/test_package.py` builds it and flies it.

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

### 2026-11-13, rclpy, and teleop running on it

**Compare the whole thing as well as the parts.** Each stand-in had its own
comparison. Driving the station's teleop on all of them at once, against
itself on ROS, found what none of those could: that a tick near the end of
the arm's reach is several times over its budget. And it found what
the parts' tests had missed on the way: teleop reads each link's
`collisions`, which a grep for the attributes it uses had not listed
(`self._links[name].collisions` has no `link.` in front of it). The
stand-in failed at that line, with the attribute's name.

**A comparison is blind where its tolerance is.** Four stand-ins were
broken in a copy. The teleop comparison failed for three (the URDF
reader's `rpy` dropped, the IK stopped at 5 steps, a parameter override
ignored). The fourth, float64 lists kept as float32, passed all 9: the
commands moved by less than the 1e-6 allowed. The message comparison
catches that one (25 failed).

**Three expectations of mine, wrong, in one test.** That the description
files held about 100 joints (63: the other `<joint` lines are the
controller's), that teleop's `blocked` goes true when the arm stops (it
did not: see section 6), and that 500 ticks of "down" reaches the floor in
HEAD mode (the arm was still moving). Each failed the test's own
precondition, not the comparison. A precondition is a claim: measure it
before writing it.

**A long run printed nothing for ten minutes.** Its output was a pipe, so
Python kept every line until the end, and the script took minutes a tool
because of the slow ticks above. Stopped by its PIDs, read from `ps`.

### 2026-11-21, the screen arm, the GUI, and walls that were not there

**The tick-cost table described an arm nobody flies.** `teleop_drive.py`
gave teleop `enclosure.yaml`'s `enclosure:` section. A params file applies
to the node its section names, and that one is the markers node's, so
teleop flew on its own defaults: walls at +/-10 m, no floor, from the
generic arm's start pose. Found while reading what robot.launch.xml passes,
to write Lite's stack. With the walls, "slows to a third near the end of
its reach" was not there: the arm meets the enclosure first. It is
CLAUDE.md's "A check in a configuration the user does not run" once more,
and it explains the 2026-11-13 lesson's surprise that 500 ticks of "down"
never met the floor: there was none. teleop_drive now takes its parameters
from Lite's stack, which is held against the launch file.

**`1e-10` is a double to rcl and a string to Python.** robot.launch.xml
has `<param name="ik_eps" value="1e-10"/>`. Launch's XML reader makes it
the string `'1e-10'` (PyYAML's float wants a dot), writes it unquoted into
the node's params file, and rcl's C parser reads it back a double. So a
params file read in Python is typed Python's way unless told otherwise:
`params.py` follows rcl's order, and the test hands the launch's own files
to the real rcl. Real rclpy refuses an override of the wrong type, as the
stand-in does: asked of it, six mistyped overrides were refused, and a
parameter declared by type alone took its override.

**A station node can reach the network by default.** The station
supervisor's `camera_pi_host` defaults to 192.168.0.246, which it pings.
Run in Lite, it would ping a trailer address from a school laptop. Read
what a node reaches before running it in Lite, and ask the machine.

**The package finder found the simulator.** It answered `src/<package>`
for any folder there, so `arm_gazebo`'s `twin.launch.xml` was found, and
the GUI would have offered SIMULATION and run `ros2 launch` for a Gazebo
twin, onto the shell's ROS graph wherever one is sourced. It finds only
what Lite carries now.

**The machine said "socket", and it was the shell's.** Two of five runs of
the drive reported one unnamed unix socket open while the arm flew. It was
fd 0: stdin, inherited from the shell that started the run, which in a
Claude Code session can be a unix socket into the session itself (`ss
-xapn` named the far end, `claude`). Found by sampling every 100 ms from
inside and asking `ss` for the peer; `strace` of a run had shown no socket
made, because that run's stdin was /dev/null. The test now starts Lite
with stdin from /dev/null, and the drive says which fd each socket is on.
A finding from the machine still needs its source.

**Two expectations of mine, wrong, in tests.** That quiet joints withdraw
ready: the station's `is_ready` is the controllers alone, by design, and
quiet joints are a finding (`ARM_FEEDBACK_LOST`). And the screen arm's
lag, worked out in my head with a halfway sample in it: with a 20 ms point
and 10 ms updates there is none. Worked through by hand, the test now says
each update's value.

**Two breaks that proved nothing.** Dropping a mimic joint's offset passed
every test: every mimic offset in the station's descriptions is 0, so the
test's numbers could not tell. One with an offset of 0.25 catches it. And
taking out Lite's folder redirect made Lite crash (a KeyError) before it
wrote anything: six errors, which are not a catch. Sending the missions
into HOME instead failed the folder test, as it should.

**Forbid exact names, not words, once more.** An edit's check, `'HOME' not
in t` for a removed constant, fired on the new docstring's "HOME and
PARK". It stopped before writing.

**A count from memory in a commit message.** "14 breaks of a copy each
failed a test", where the outputs showed 13. Caught re-reading it after
the commit; amended before any push.

**A heredoc whose quoting broke wrote three files.** A probe nested `'`
inside `bash -c '...'`; Python's `'->'` became a shell redirect, and three
empty files with code for names appeared at the repo's root. Removed by
name. Probes go in a scratch file.

**Working out a launch file's nodes writes files.** `_perform_substitutions`
writes each node's `<param>`s to `/tmp/launch_params_*`, and they stay: 38
after three runs. `launch_params_dump.py` deletes the ones it made, and its
test checks that none it made are left.

### 2026-11-22, the twin and the ARM VIEW drawn

**Collada's up axis, asked of the files.** Six of the arm's seven meshes
say Y_UP. Whether RViz turns them was not remembered with confidence, so
the files were asked instead: read as written, each link's bounding box
fits its collision shape (link1 87 mm tall against a collision box of 88);
read as Y-up, none does. The first picture, joined end to end, agreed.

**My box was wound inward**, all 108 triangles, and back-face culling would
have drawn every box from inside. A check of each shape's normals against
its centre, run before anything drew one, said so; it is a test now.

**A node's private name was rclpy's.** The cameras node kept its timing
function as `self._clock`, which is where rclpy's Node keeps its clock, and
every tick failed at `get_clock()`: the report said 0 pictures. A test now
looks through Lite's own nodes for any `self._<name> =` of rclpy's Node's
or the stand-in's (test_stack.py).

**The station's tiles have a contract.** Sending only `camera_info` while a
view was still, to save drawing, made every tile say WAITING: the station
calls pictures that stop while info comes "a rendering problem"
(cameras/registry.py, `is_stalled`, 1.5 s). The last picture is sent again
instead, every 0.5 s, which costs no drawing. Found by looking at the
window, grabbed.

**Assisted mode only goes over a waypoint.** The first GUI run arrived at
all six and picked nothing up: the station offers GO TO, which hovers, and
"the child picks up and puts down by hand" (docs/assisted-mode.md s11).
Found in that doc after the run, not before it.

**The plan comes before the things, and stays unplanned.** Opening the
mission sends its plan; teleop plans the first leg at once, before the
scene is up, finds `red_block` nowhere and says so. When the things arrive
on /objects it says again what can be reached, but plans the leg only on
NEXT, PREVIOUS or a move: a push forward with the arm unmoved does nothing
(cartesian_teleop `_tick_assist`, `_moved_since_planned`). In Lite the
scene is up 58 ms later. On the station the twin's Gazebo has to start
first, so the same order is expected there, but it has not been looked at
on the station, and teleop is not changed for it. tower_drive.py presses
Next and then Previous, as a child shown "cannot get to red_block" would.

**A drive kept pushing a widget no longer on the screen.** The first
mission run chose its slider in HEAD mode; opening the mission switched to
ASSIST and the panel was built anew, and the old slider's pushes went
nowhere. The drive now finds its control by label at every step.

**Python's objects, not Qt's painting, were the cost.** cProfile: of 25 ms
a picture, `drawConvexPolygon` itself was 2.6 ms; building a QPolygonF,
three QPointFs and a QColor for each triangle was most of the rest. One
triangle reused through numpy, and colours cached, halved it (s6).

**Two expectations of mine in tests, wrong.** That a FLOOR-layer box nearer
the camera would show over a farther box: the layer is drawn first by
definition, whatever its depth. And that sim_objects, made after the
scene's state was sent, would hear it at the next tick with the clock
standing still: twin_scene sends it again only when it changes or each
second.

**A count in a commit message, said of two runs, came from one.** "Two runs
before it: 77.2 s of CPU" (only the second was timed). Amended before any
push.

### 2026-11-22, the real mock arm beside Lite's, and the laptop

**The real controller looks one period ahead.** Lite's screen arm had
followed a trajectory from where the joints were at the first update after
it came, sampled at the update's own time, which is how ros2_control was
remembered. Beside the real mock arm it was about 10 ms behind (half of a
0.5 s step at 265.6 ms against 254.2), and its joints came in the
description's order where the real broadcaster sorts them. Both fixed, and
the comparison is a test now (s6).

**A break passed once, and nobody knows why.** A copy with the screen arm
sampling at the update again passed every comparison test, under the same
1.5 mrad limit on the stream, where the same break, measured directly, was
2.4 mrad from the real arm's figure. Rerun with a check that Lite's side imported the workspace's own
screen_arm.py, it failed as it should. The check stays; the cause was not
found.

**One number read off samples is the wrong number.** The half-way time
of the step, read off 10 ms samples, moved 3 ms between two Lite runs with
nothing changed, and the test's first limits would have made it flaky. A
delay fitted by least squares to the whole straight part moved 0.2 ms, and
told the break (10.3 ms) from the fix (0.3 to 0.5) at once.

**Forbid exact names, not words, once more.** `'_before = None' not in t`,
to prove a lazy start gone, fired on the constructor's own `self._before =
None`. It stopped before writing; the first comparison after it ran the old
code, and showed it.

**Two measurements of the laptop window, taken too early or of nothing.**
The first width probe printed three lines and stopped: Qt 5's `findChildren`
with the name `''` finds only widgets with no name, and every view has one.
And the camera grid first chose six, from widths that were all 1,232 px:
it measured as the window first showed, when the cameras side still showed
its empty CAMERAS group. It chooses now when SIMULATION first shows.

**A probe's error in a Qt timer leaves the program running.** The first
probe hung until `timeout` killed it, and printed nothing: its exception
was in a timer callback, which Qt only reports, and its output was a pipe,
buffered. `python3 -u`, and a look at stderr, showed it at once.

**A control the station makes later.** BLOCK CODE's button exists only
after the window first shows, so hiding it as the window showed left it
there, as a grab showed. Lite's filter is on the whole application now,
by name, whenever any widget is shown.

**Two tests of mine that could not fail.** One checked that each name
laptop.py hides is hidden, taking the names from laptop.py: drop a name
there and the test drops it too. One ended `... or slots == 6`. Both
rewritten, the names fixed in the test, and each break of a copy then
failed them.

### 2026-11-22, the keyboard

**A hidden panel still sends.** Whether the station's CONTROLS panel, once
hidden, would go on sending what it was driven to was asked of it before
anything was built on it: driven and pressed while hidden, its next frames
carried the axes and the STOP. So the keys drive the hidden panel, and
there is still one sender of /joy.

**A key is taken once, at the window.** A filter on the whole application
is handed a key event for the window and again for the widget it goes to,
as Qt documents its delivery (not counted here); taking it where it
reaches the window's QWindow takes it once,
and keeps it from the widgets, so SPACE stops the arm and does not also
click the button that has the focus. Typing into a text box is left
alone, and a test types a W into one and checks the arm was not asked.

**A crash at exit, once.** The first keyboard run of the tower met the goal
and then ended in a segmentation fault (exit 139). Very likely the
keyboard's filter on the whole application, handed a deactivate as the app
quit, reaching into a panel Qt had already destroyed; both of Lite's
application filters now come off at `aboutToQuit`, and the keyboard's
checks that its panel and window still exist. Two runs after that exited
cleanly, and the test since: likely, not proven.

### 2026-11-22, Windows's start-up, and sound

**Read every module Lite loads, not the ones expected.** The two things that
would have stopped Lite starting on Windows were in station_app and
children.py, which nobody would have named: a signal Windows has not, and a
C library loaded as the module is imported. Found by listing all 167 modules
Lite loads and searching them, then acted out in a test that fails with
either mend undone.

**A station node built with seams runs whole.** The sound node already took
its music, voice, object sounds and the arm's position as arguments, for its
own tests. Lite hands it pygame players there and runs the rest unchanged:
the ducking, the volume, the muting and the state codes are the station's.

**The helper drops a page when a newer one waits.** Piper's helper, built to
follow a child clicking LISTEN on page after page, skips any request older
than the one waiting. A tool sending a hundred pages at once would have had
one spoken. make_voice.py sends one and waits for its `done`.

**A test of mine could have sounded aloud.** The tower test made its own
environment for Lite and left out the dummy audio driver the others set; it
passed, and nothing sounded because the mission has no music and the test
presses no LISTEN. It sets the dummy driver now.

### 2026-11-23, the package

**A package takes what its imports could reach, not what runs.** The first
build was 521 MB, and about 290 MB of it went with OpenCV and the
libraries apt's OpenCV links (GDAL alone 24 MB). The spec had gathered every module
of arm_station and arm_vision, and four of them import OpenCV; a running
Lite loads none of them. The question is the running program's
`sys.modules`, then what to leave out.

**The shell builds the package too.** Built from a shell with ROS sourced,
the package took in Gazebo's transport, through an import made inside the
method Lite replaces. Both builds flew; comparing their file lists is what
showed it.

**Where a module's file is says nothing in a package.** `check_path`
accepted a packaged rclpy because its file was inside the package's
folder, where a real rclpy built in by mistake would have been too. It
now asks what the module is made of, and a test puts a real-looking one
where the stand-in would be. Found by reading, before it happened.

**A selftest that only starts proves the start.** The first one said
`ready`, the mode and where rclpy came from: that Lite started, not that
the arm flies. It now holds a key and says how far the arm moved, and a
copy that never presses the key fails.

**A windowed program has nowhere to print.** The spec builds the package
without a console, so a laptop shows no black window beside Lite, and on
Windows such a program starts with no stdout or stderr, which Python then
sets to None. Lite's log and the selftest's line would have gone nowhere.
Found by reading the spec's `console=False`, not on Windows. Lite keeps
its log in its folder now: tested from source with both set to None, and
the package itself, run here with both closed, wrote `lite.log`.

**Name the clock.** The selftest's `seconds_to_ready` first counted from
the window's building and read 0.26 s, which looks like a start-up time.
From `app.py`'s loading it is about 1 s.

### 2026-11-28, one view, the keys on the controls, and block code

**Going straight up from HOME meets joint3's velocity limit.** A first
block program began "move up 2 squares", and in 5 of 10 runs the arm
slowed and the block's stall rule (2 mm in 1.5 s, blocks/runner.py) ended
it at 0.9 to 1.2 squares, with teleop's log saying "giving up wrist angle
to keep moving (0.0 deg this tick): joint3 would exceed its velocity limit
this tick". Teleop holds the gripper's angle while it translates; the
program's push was the same every tick (forward -0.828, left 0.389, up
0.404), as it should be, since the frame it is mixed in does not turn
while the angle is held. Teleop's step is a fixed `dt`, so which runs
failed is inferred to depend on where the pushes fall among teleop's
ticks; not measured. Not Lite's to mend: it is teleop's, and whether the
station's block code meets it from its own HOME was not looked at. The
whole-window test uses a path clear of it.

**A crash at exit, again, and the same kind of cause.** The first block
code runs ended in a segmentation fault once in 9, after the report was
printed. This session had added three things that could outlive the
window: an event filter making room for the CONTROLS, the block pane's
timer, and the station's BLOCK CODE switch kept in a module-level list,
past Qt's own end. All three now let go at `aboutToQuit`; 10 runs after
that, and 8 more, exited cleanly. Likely, not proven, as the first time.

**A capture that cannot see is not a check.** The first look at the block
pane showed it filling the window: the ARM VIEW, tucked to its tab as the
station opens, had not come out. Only the picture showed it; every test
had passed.
