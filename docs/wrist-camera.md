# The wrist camera

> STATUS: EMPIRICAL — measured on the WSL2 dev machine, September 2026.

A USB camera on a bracket between `link6`'s flange and the end effector,
looking along the tool axis at whatever the gripper is pointed at. It rides
the wrist, not the claw, so the view does not swing when the jaws move.

## The short version

| | |
|---|---|
| Watch it | the **WristCamera** Image panel in RViz, or `image_view:=true` for a detached rqt window |
| Topics | `/wrist_camera/image_raw`, `/wrist_camera/camera_info` |
| Turn it off | `camera_mount:=none` (removes the bracket too) or `camera:=false` (keeps the bracket, drops the bridge) |
| Real camera instead | `source:=usb` in `arm_bringup/launch/camera.launch.xml` |
| Costs nothing when unwatched | sensor is `always_on 0`, bridge is lazy - no subscriber, no rendering |
| Moves the tcp | yes, 6 mm further out, and turns the gripper half a turn about the tool axis. Both are real |
| Something to look at | three graspable objects on the enclosure floor, drawn live in RViz too; `objects:=false` to leave them out (section 6) |
| Real-time factor | 0.74-0.91 with the camera and objects, against 1.00 without (section 3c) |

## 1. Where images come from

`arm_bringup/launch/camera.launch.xml` is the only file that answers this, and
`source` is the only thing that changes between simulation and hardware:

```
source:=sim   Gazebo's <sensor> -> ros_gz_bridge -> /wrist_camera/*
source:=usb   the real Arducam  -> v4l2_camera   -> /wrist_camera/*
source:=none  nothing
```

Everything downstream subscribes to the same two topics and cannot tell which
produced them. This is the same seam `hardware_plugin` already provides for the
joints, applied to the camera.

**The frames match on purpose.** `v4l2_camera` is configured with
`camera_frame_id: wrist_optical_frame`, the same REP-103 frame the Gazebo
sensor stamps its messages with. If those ever disagree, anything calibrated in
simulation is silently wrong on hardware in a way that reads as a bad
extrinsic.

The one place simulation flatters reality: `camera_info` is exact by
construction in Gazebo, while the real camera publishes a plausible guess until
somebody runs a calibration and points `camera_info_url` at the result.

## 2. Geometry, and the 6 mm

```
link6
 |-- camera_mount_joint (z = 1.7 mm, the measured flange face)
 |     `-- camera_mount_base           the bracket: plate + riser
 |           `-- camera_joint
 |                 `-- camera_link             +x = optical axis, +z = image up
 |                       `-- wrist_optical_frame    REP-103: +z fwd, +x right, +y down
 `-- tool_flange_joint  (z = plate_thickness = 6 mm)
       `-- tool_flange  -> the end effector mounts here
```

**`tool_flange` is `link6`'s flange frame shifted out, not the plate's top
face,** and the difference is 1.7 mm. Each gripper macro adds its own measured
`mount_offset` (1.7 mm, `link6`'s flange face) to whatever parent it is handed.
Defining `tool_flange` this way leaves that number true and untouched:
`gripper_base` lands at `flange_offset + plate_thickness` from `link6`, which
*is* the plate's top face. The alternative would have been a second,
mount-dependent offset in every end effector's YAML forever.

Both joints off `link6` also carry **`mount_yaw` = pi**, which turns the whole
assembly - bracket, camera and gripper together - half a turn about the tool
axis. See "On top" below for why.

So fitting the mount does exactly two things to the tool: moves it 6 mm further
out along the tool axis, and turns it about that axis. Verified in
`test_camera_mount.py` to 1e-12. The turn swings the adaptive gripper's tcp,
which sits 10 mm off the joint6 axis, round to the other side; teleop cannot
tell, because `cartesian_teleop` and `control_frame` only ever read the tool's
+z.

`plate_thickness: 0.0` and `mount_yaw: 0.0` together degenerate the mount into
a pure branch that changes nothing about the tool.

> **Nothing about this bracket is CAD.** It does not exist yet. Every dimension
> in `config/camera_mounts/arducam_wrist.yaml` is a design intent, which is why
> the geometry is boxes and not an invented STL. `plate_thickness` is the one
> that moves the robot - re-measure it first when the real part arrives.

### On top - which the first version was not

The camera sits on the mount's **+y**, because the adaptive gripper's housing
bulges to -y (its base box reaches -35.9 mm) and would fill the view from that
side.

The first version stopped there, and was wrong. **Measured at the arm's start
pose** (`initial_positions.yaml`): world-up is `link6` **-y**. With no turn,
+y was the underside of the wrist - the camera hung below the tool and the
picture came out upside down (image-up . world-up = -0.79). The brief was a
camera on top.

Moving only the camera to the top does not work: that is the housing's side.
Turning the whole assembly half a turn does, and the gripper's LEGO pin pattern
allows it, so the real adapter plate carries its top pin pattern rotated 180
deg from its bottom one. At the start pose the horizon is now level and sky is
up; `test_the_camera_is_on_top_and_the_picture_is_upright_at_the_start_pose`
fails if either regresses.

"Up" in a wrist camera's picture turns with the wrist - spin joint6 and the
picture spins. That is physically right, not a bug; "on top" is defined at the
start pose.

### Aim - where the tool is heading, not the jaw gap

The tilt is **derived, not stored**: the macro computes it from `camera_xyz` and
`aim_point` with `atan2`, so moving the camera cannot leave a stale angle.

`aim_point` is **300 mm out along the tcp line**. The camera is 55 mm off the
axis, so the tilt is **8.76 deg**. What that gives, at the shipped numbers:

| | |
|---|---|
| middle of the picture | where the tool is heading |
| grasp point (tcp) | about pixel (161, 188) of 320x240 - lower third, jaws visible |
| gripper linkage and housing | bottom band only; no collision-box corner reaches the top half |
| board-to-finger clearance | 17.5 mm (the tightest in the design - check it first on the real part) |

**The first aim was the grasp point itself, and it was wrong in a way that took
a working renderer to see.** Aimed at the tcp from 45 mm off-axis, the lens
tilted 18.35 deg straight across the gripper. While Gazebo could not load any
mesh (section 3b) that looked fine - the tests passed, the tcp was dead centre.
Once the meshes rendered, the gripper's linkage and housing covered **~57% of
the frame**: estimated by projecting every gripper collision box through the
camera, and confirmed against a rendered frame. That estimate was also a
correction of its own: the first framing check projected only link *origins*,
which put `gripper_base` "far below the frame" while its 62 mm housing reached
straight into it.

| aim | tilt | gripper coverage (box-corner upper bound) | tcp pixel |
|---|---|---|---|
| tcp, camera 45 mm out (first version) | 18.4 deg | 56.7% | (161, 120) |
| 200 mm out on tcp line | 10.3 deg | 41.2% | (161, 157) |
| 300 mm out, camera 45 mm out | 6.8 deg | 34.6% | (161, 174) |
| **300 mm out, camera 55 mm out (shipped)** | **8.8 deg** | **27.7%, none in top half** | **(161, 188)** |
| parallel to the tool | 0 deg | 20.8% | (162, 208) - jaws near the edge |

Parallel shows the least gripper but pushes the jaws to the bottom edge, where
lining up a grasp gets hard. The shipped row is the trade.

Verified against a rendered frame with the objects spawned: the blue cylinder
and red block sit either side of the jaws, the gripper stays in the bottom
third, and the rest of the picture is scene.

## 3. Rendering: the blocker that was real and is now a knob

`arm_world.sdf.xacro` used to omit `gz-sim-sensors-system` deliberately, on the
grounds that it initialises Ogre2, GL resolves to llvmpipe here, and that is the
documented gz-sim black-screen/crash path under WSLg. The comment closed with
"Adding a camera or lidar later means solving the rendering problem first."

That was true when written and is still true by default. What changed is that
the problem has an answer. **Measured 2026-09-15**, by creating an EGL
surfaceless context and reading `glGetString` directly:

| environment | `GL_RENDERER` | `GL_VERSION` |
|---|---|---|
| as-is | `llvmpipe (LLVM 20.1.2, 256 bits)` | 4.5 compat - software |
| `GALLIUM_DRIVER=d3d12` | `D3D12 (AMD Radeon (TM) Graphics)` | 4.2 compat |
| + `MESA_D3D12_DEFAULT_ADAPTER_NAME=NVIDIA` | `D3D12 (NVIDIA GeForce RTX 3050 Ti Laptop GPU)` | 4.6 compat |

`/dev/dxg` is present and `d3d12_dri.so` is installed. What fails is GLX/DRI3
(`libEGL warning: DRI3 error: Could not get DRI3 device`), not GPU access.

**It is still off by default, and that is deliberate.** `docs/gazebo-physics.md`
section 5 measured `GALLIUM_DRIVER=d3d12 rviz2` **segfaulting** on this machine.
With `DISPLAY` set, gzserver is another GLX application, and whether Ogre2
survives the same override is untested. So:

- the override is set **inside a scoped `<group>` around `gz_server`** in
  `sim.launch.xml`, which restores the environment on the way out, so it
  reaches the simulation's renderer and never reaches RViz;
- it is behind `gpu_render:=true`;
- it must **not** be exported from `run_sim.sh`, because everything that script
  launches shares one environment. There is a comment there saying so.

The camera is 320x240 at 10 Hz so that llvmpipe is a working default rather
than a placeholder. Raise it in the YAML once `gpu_render:=true` is shown to
come up cleanly.

### 3b. Gazebo had never rendered a single mesh

The first camera frames showed **only an orange cube**. The cube was `ee_mount`'s
marker - but the real finding was why it was the only thing there: it is a
primitive box, and **every mesh in the robot was failing to load in Gazebo**.
The gzserver log had carried `Unable to find file [model://arm_description/meshes/...]`
for every arm link and every gripper part, the whole time.

Nobody could have noticed. Physics uses box collisions, so the arm moved
correctly; `gz_server` is headless, so nobody looked at Gazebo's own picture;
and RViz resolves `package://` URIs itself, so the arm always looked right
there. The wrist camera was the first thing ever to look.

The cause: sdformat rewrites `package://arm_description/...` to
`model://arm_description/...`, which Gazebo resolves against
`GZ_SIM_RESOURCE_PATH` - and that was only `/opt/ros/jazzy/share`. `<gz_server>`
builds the path from `<gazebo_ros gazebo_model_path="..."/>` exports in package
manifests, and `arm_description` had none. **Fixed with one declarative export
in `arm_description/package.xml`**, which adds no dependency - the package
still has to run on the Pi. Measured after: 0 mesh errors, and the gzserver
process's `GZ_SIM_RESOURCE_PATH` now ends in `install/arm_description/share`.

Also resolved: the orange cube itself. It now appears only when **no** end
effector is fitted, because only then is `ee_mount` the tool point. With a
gripper on, it floated among the linkage marking an unverified 75 mm and
covered ~12% of the picture. Collision and inertial stay either way.

### 3c. What rendering costs, and a startup race it exposed

Steady-state real-time factor, `sim.launch.xml`, measured 2026-09-16 (40 samples
of `/stats` each, no RViz):

| camera | objects | RTF |
|---|---|---|
| none | no | 1.00 |
| none | yes | 0.98 |
| fitted | no | 0.92 |
| fitted | yes | 0.74-0.91 over five launches (0.84, 0.88, 0.74, 0.87, 0.91) |

Whether anything is watching the camera made no measurable difference (0.65
against 0.66 in one loaded run), so the cost is Gazebo keeping the render scene
up to date, not drawing frames. One launch measured 0.65 while other processes
were competing for the CPU; treat the table as a quiet-machine figure.

**The race.** The sensors system initialises Ogre2 and builds the render scene -
now every real mesh - on Gazebo's update loop at startup, and the
controller_manager lives in that same process and switches controllers from
that same loop. Activating `joint_state_broadcaster` measured **4.84-4.85 s**
every time, against the spawner's **5.00 s** default timeout. One launch in three
tipped over: no controllers, an arm that loads and looks fine in RViz and
ignores every key. `sim.launch.xml` and `gravity_drop.launch.xml` now pass
`--switch-timeout 30 --service-call-timeout 40` - both, because they are
different clocks. 3 of 3 launches came up with all controllers active after.

### If the camera has to stay on software and is too slow

In order: drop `update_rate`, then `width`/`height` - both in
`config/camera_mounts/arducam_wrist.yaml`. Only then reach for `gpu_render`.

## 4. Traps

**A lumped `camera_link` is an invisible camera.** sdformat lumps fixed joints
by default, which deletes the child link and folds its visual into the parent
under a mangled name. A lumped `camera_link` means `<gazebo reference="camera_link">`
names a link that no longer exists and the sensor is silently never created:
no error, no topic, no picture. `arm.gazebo.xacro` sets
`<preserveFixedJoint>true</preserveFixedJoint>` on `camera_mount_joint` and
`camera_joint` for exactly this reason. `tool_flange_joint` is left to lump on
purpose - it has no geometry, like `tcp_joint`.

**No subscriber means no frames.** The sensor is `always_on 0` and the bridge is
lazy, so an unwatched camera costs nothing - which is worth real real-time
factor when Gazebo renders on the CPU. The ROS topics are always advertised, but
nothing flows until something subscribes and nothing anywhere says so. `ros2
topic hz` counts as a subscriber; so does the RViz Image panel.

**One element sets both frame_ids, and it is `<optical_frame_id>`.** sdformat
1.11 documents it only as "the frame id to be used in the camera_info message
header", which reads as though the image gets its frame from somewhere else.
Measured 2026-09-16: with `<optical_frame_id>` as the only frame setting, both
`/wrist_camera/image_raw` and `/wrist_camera/camera_info` come back stamped
`wrist_optical_frame`.

This was got wrong first. An earlier version also set `<gz_frame_id>`, on the
theory that the image read the generic gz-sensors element and only camera_info
read the sdformat one. That cost a warning on every startup (`XML
Element[gz_frame_id] ... not defined in SDF`) and bought nothing.

**The world is generated at build time.** Editing `arm_world.sdf.xacro` needs
`colcon build --packages-select arm_gazebo`; launch and rviz edits do not.

## 4b. Joint 6 is kept within 90 deg of the camera's straight (2026-11-18)

The user asked that the wrist never turn the camera more than about 90 deg
either way from where it sits "straight" relative to the top of the arm. The
real arm read joint6 = -41.5 deg in that position; the user's guess was "a 45
degree offset", so the centre is **-45 deg** and joint6's URDF limit is now
**-135 .. +45 deg** (`lim_table` in `mycobot_280_macro.xacro`). It is a soft
limit well inside the firmware's +/-180: teleop, HOME, PARK, the IK, the twin
and Station Lite read it; the bridge and firmware never see it. To move the
centre, shift both numbers by the same amount and rerun
`lite/tools/expand_urdf.py`.

What it changed, and what to know:

- **The shipped lidar and magnet rest poses had joint6 at +151.8 deg.** Both
  are now -28.2 deg (the same pose, tool turned half a turn about its axis);
  the table-floor tests (`test_lidar_mount_urdf.py`, `test_magnet_mount_urdf.py`)
  still pass. Not yet run on the arm.
- **Saved poses were cleared.** `~/.config/arm_station/rest_poses.yaml` was
  deleted at the user's request (lidar's saved rest pose was +65.5 deg, out of
  range). Backup: `~/arm_ws_parked/rest_poses-2026-11-18.yaml`. Every tool uses
  the shipped rest pose until SET REST POSE is pressed again.
- **Downward head mode on a long sideways move:** joint6 counter-turns joint1
  to hold the head's heading, reaches +45 and stops; the hand's path then
  curves round to the edge of reach, head still locked (simulated).

Lessons, so they are not re-derived:

- **A configured rest pose outside the limits stops teleop starting**
  (`RuntimeError ... outside its limits`, `cartesian_teleop.py` near the
  park-pose check). A *saved* one (rest_poses.yaml) outside them is only
  warned about and ignored. So narrowing any joint limit means checking every
  `park_positions*` in `arm_hardware/config/mycobot_teleop.yaml` first.
- **`arm_description` is symlink-installed, `arm_hardware`'s config is not.**
  Editing the xacro is live for the next station start without a build;
  editing `mycobot_teleop.yaml` needs `colcon build --packages-select
  arm_hardware`. Half of a change can go live without the other half.

## 5. Mass: what the camera costs the arm

The bracket and camera are about 35 g hanging off the wrist permanently. That
is not free, and it invalidates the payload table that was derived without it.
Re-derived the same way (worst-case static gravity torque over random in-limit
poses), the numbers are in the `effort_table` comment in
`mycobot_280_macro.xacro`. joint2 still binds, as it does without the camera;
the margin narrows. **Worth knowing before hanging anything else off the end.**

## 6. Something to look at

Three objects on the enclosure floor, from `arm_gazebo/config/scene_objects.yaml`,
spawned by `sim.launch.xml` unless `objects:=false`. Editing the YAML needs
`colcon build --packages-select arm_gazebo`, like the enclosure.

They are chosen to be **grippable**, which pins the numbers: 30 mm across (the
adaptive gripper clamps 20-45 mm), at least 65 mm tall (the tcp stops 50 mm off
the floor and the pads reach about 13 mm either side of it), and centred inside
the teleop x/y bounds. `arm_gazebo/test/test_scene_objects.py` checks all of it
against the real bounds rather than restating them.

**Placed from a measurement, not by eye:** the camera's picture at the start
pose, projected onto the floor at a 70 mm object's height, is in view and
reachable over x 0.21-0.25, y -0.23..+0.06. The red block and blue cylinder sit
either side of the jaws in that band; the green block is deliberately out of
view to the left, so there is something to go and find.

One root model with the objects nested inside, because `ros_gz_sim create`
spawns exactly one root model per call. Nested models are genuinely free
bodies - measured, not assumed: one spawned 30 mm up fell and settled at exactly
its half-height.

Worth knowing:

- **They are dynamic.** The enclosure guard knows about walls, not these, so
  the arm will shove them.
- **Holding one is still unsolved.** Gazebo does not enforce `<effort>` on a
  position-commanded gripper (`docs/gazebo-physics.md` section 2). Closing the
  jaws on one works; lifting it is another matter.
- **They are drawn in RViz** (the SceneObjects display) wherever Gazebo has
  them, live - see below.

### In RViz, and why their poses have to be composed

`scripts/scene_object_markers.py` takes shapes and colours from the YAML and
poses from Gazebo: a `PosePublisher` on the `scene_objects` model (nested-model
poses only, 20 Hz, one `Pose_V`), bridged lazily to `/scene_objects/poses` as a
`TFMessage`, drawn on `/scene_objects/markers`. Following Gazebo rather than
the YAML is the point - a marker left at the start pose would show a block
standing that the arm knocked down a minute ago.

**The poses that arrive are not world poses, and reading them as if they were
draws the wrong block moving.** The root `scene_objects` model has no link of
its own, so Gazebo moves it with its *first* nested model. Measured 2026-09-16
by rolling a ball off a ramp into `red_block`:

| | red_block | green_block | root |
|---|---|---|---|
| relative pose, y | -0.170, unchanged | 0.200 -> **0.315** | 0.000 -> **-0.115** |
| world pose, y | -0.170 -> **-0.285** (knocked against the wall) | 0.200, unchanged | |

So the node composes each object up through the root to the world, rotation
included, since if the first object tips over the root tips with it.
`test_a_knocked_block_is_drawn_where_it_went_not_where_it_started` replays those
exact numbers, and fails if the composing is removed (checked). Verified live
too: the red marker followed the block to the wall while the others stayed put.

Frame names after the bridge: `scene_objects/<name>` with parent
`scene_objects`, whose parent is `arm_world`. The bridge turns Gazebo's `::`
into `/`.

Two traps met on the way, both silent:

- **`ros_gz_sim create` ignores the model's own `<pose>`** and uses its `-x -y
  -z` arguments, which default to zero. A probe ball meant for 300 mm above the
  red block appeared inside the arm's base. The scene objects are unaffected -
  their root is meant to sit at zero and the real poses are on the nested
  models.
- **Gazebo ignores `set_pose` on a nested model**, by name or by entity id. It
  answers `true` and nothing moves. To disturb an object in a test, use physics.

## Regression guard

`src/arm_teleop/test/test_camera_mount.py` (14 tests) and
`src/arm_gazebo/test/test_scene_objects.py` (25), no sim and no ROS graph
needed:

```bash
colcon test --packages-select arm_teleop arm_gazebo && colcon test-result --verbose
```

The camera-on-top and gripper-out-of-the-top-half tests were checked the useful
way: put the old numbers back (`mount_yaw: 0.0`; aim at the tcp from 45 mm) and
they fail, put the fix back and they pass.

The load-bearing one is
`test_camera_mount_none_is_the_robot_that_was_there_before`. The mount defaults
to `none` in `arm.urdf.xacro` (while the launch files default it on) because
MoveIt builds its description through `MoveItConfigsBuilder` with **no xacro
mappings** and gets whatever the file defaults to, and because the gripper tests
assert absolute link counts and tcp positions. That test is what keeps the
default honest.

## Quick diagnostic for next time

**The arm ignores every key** but looks fine in RViz: `ros2 control
list_controllers`. If `joint_state_broadcaster` is `inactive`, it is the startup
race in section 3c - look for `Switch controller timed out` in the log.

**The picture shows only primitive boxes** - no arm, no gripper: Gazebo cannot
find the meshes. Look for `Unable to find file [model://...]` in the gzserver
log and check the `gazebo_ros` export in `arm_description/package.xml`
(section 3b).

**No picture at all.** In order:

1. `ros2 topic list | grep wrist` - nothing? The robot was built with
   `camera_mount:=none`, or `camera:=false`.
2. `ros2 topic hz /wrist_camera/image_raw` - this *subscribes*, so it also
   makes the camera start rendering. Nothing at all after a few seconds means
   the sensor never got created; check the gzserver log for the sensors system
   and for `camera_link`.
3. `gz topic -l | grep wrist` - present on the gz side but not in ROS means the
   bridge, not the sensor.
4. `ros2 topic info /clock` - must report **exactly one** publisher. An orphan
   bridge from a previous run poisons the clock and stalls everything
   sim-timed; `scripts/kill_sim.sh` is the fix. See `docs/gazebo-physics.md`
   section 4.
5. Black or garbled image, or gzserver died on startup - rendering. Try
   `gpu_render:=false` if it was on; if it was already off, the camera is on
   llvmpipe and the lead is Ogre2 under WSLg.
