# The real arm's printed end: plate, camera, flashlight, and the tools' pins

> STATUS: MIXED, 2026-11-28. Section 2 is EMPIRICAL about the files: the
> decoder was checked against SolidWorks' own previews and against a
> measurement on the arm (below). Every number section 3 puts into the
> description is CAD, where the operator's design puts a part, **not a
> measurement of the printed one**, and none of it has been looked at on the
> arm. Section 4's PARK poses are taken as they are, at the operator's word.
> Section 6's twin was rendered on the dev machine (EMPIRICAL there), never
> on the station. Section 7's self check (2026-11-30) is EMPIRICAL on the
> files and in teleop's tests on the OptiPlex, never run on the arm.

## 1. What it is

On 2026-11-28 the operator added `additional cad/arm end assem/` to the
repo (committed 2026-11-30, without SolidWorks' `~$` lock files): their
SolidWorks assembly of what is printed and fitted to the myCobot's flange. A plate, pressed over the flange, carries the
Arducam on four standoffs, the flashlight (D-056) in a ring, and a strain
relief for the camera's cable down the arm's side. Two LEGO pins go through
it into the flange's holes; every tool goes on them. For the lidar and the
magnet, an intermediate mount sits on the pins' collar, four 12 mm spacers
stand on that, and the tool's own printed plate on those. The operator: "the
lidar and magnet can be swapped. the claws can also be mounted via the lego
pegs in the same way as the magnet and lidar -- i just did not have the cad
for the claw". `arm_end_v1.SLDPRT` is their stand-in for the arm's end, "to
mimic the mounting holes".

Files: `assem_arm-end_lidar_v1.SLDASM` (the plate with the lidar on),
`assem_arm-end_empty_v1.SLDASM` (no tool), `assem_magnet_v1.SLDASM` (the
magnet's stack, saved on its own), and the parts. The assemblies also hold
the parts not supplied as files: `camera-mount_v4`, `lidar-mount_v3`,
`RPLIDAR_C1`, `intermediate-mnt_v1`, `magnet-mnt_v1`, `magnet_v2`.

## 2. Reading SolidWorks without SolidWorks

`scripts/arm_end_from_solidworks.py` (numpy only). Its docstring has the
format; in short, every file is deflated chunks with nibble-swapped names, a
part's triangles are in `Contents/DisplayLists`, an assembly keeps every
component's in `FaceTessellations/*`, and each component's placement is in
the `swXmlContents/COMPINSTANCETREE` XML. The triangles are SolidWorks' own
display tessellation, as precise as its screen, not the exact solid.

How each step was checked, 2026-11-28:

- **Strips.** Every triangle read as a strip agreed with the stored normals
  at its corners (100% of `arm_end_v1`'s faces) once the strip lengths were
  read too; each part, drawn, matched its SolidWorks preview picture.
- **Transforms.** Read untransposed, the plate stood on its edge, 46 mm
  tall on top of the arm's end; transposed, the parts stack as in the
  preview.
- **Sub-assemblies.** Left in the sub-assembly's frame, the lidar's mount sat
  under the plate's face, inside the arm's end; with the sub-assembly's own
  transform composed in (a 135 deg turn about the flange axis and 14.9 mm
  up) its stack is centred on the axis and the C1's base comes out 22.7 mm
  off the flange face, against the operator's 20.66 measured on the arm
  (2026-11-02; section 3 says why the drawn C1 rests at 20.67).
- **The turn about the flange axis** is not in the CAD (`arm_end_v1` is a
  round disc). Taken from the camera, which the operator gave as the anchor
  ("everything is in relatively the same position ... with respect to the
  camera"): link6 is the arm_end turned 90 deg. Checked independently: so
  turned, the C1's cable connector points opposite the lid arrow that
  `rplidar_c1.yaml`'s mount_yaw (CHECKED by hand, 2026-11-02) puts at
  +45 deg. (Reading the arrow from the connector is an inference about the
  C1 model, not a look at its lid.)
- **Clashes.** A generalised-winding-number test, up to 400 sampled faces
  of each part against each other part whose bounds it overlapped, found
  only fits: pins in their holes, spacer posts in plates and the camera
  board, the flashlight in its ring.

The vendor models are clustered to fewer triangles (the camera 89,698 to
8,778, the C1 40,710 to 12,231), and Station Lite's copies further
(`lite/tools/reduce_meshes.py`).

## 3. What the description takes from it

`wrist_camera:=arducam_flange` is now the plate, not the camera alone
(`config/camera_mounts/arducam_flange.yaml`). In link6's frame, the flange
face at z 1.7 mm:

| | before | now | source |
|---|---|---|---|
| lens axis off the flange axis | 38.89 mm | 39.08 mm | CAD |
| lens axis angle | 225.0 deg | 225.2 deg | CAD |
| lens top off the flange face | 15.6 mm | **27.54 mm** | CAD |
| a gripper's mounting face | the flange face | the pins' collar, **4.78 mm** out (`tool_flange`) | CAD for the collar; that a gripper seats there is ESTIMATED |
| the C1's base | 20.66 mm | 20.66 mm | MEASURED, and the CAD's mount top is 20.67 |
| the magnet's face (tcp) | 16.7 mm (bare magnet) | **111.4 mm**, on a 90 mm post | CAD |
| collision | the lidar's and magnet's boxes | plus the plate, flashlight, strain relief, its clamp, the camera, each tool's stack, the post's foot | CAD |

- **The camera's 12 mm.** 3.3 + 7.75 + 4.55 mm was given on 2026-10-29;
  the CAD puts the lens top 27.54 mm out. The operator, 2026-11-28: "use
  what is in the cad (i never actually measured that before i think. the new
  stuff should be close to accurate at least, so go with it". The camera's
  frames, and the tag poses the station computes through them, follow
  `lens_out`.
- **The C1 floats 2.04 mm in the CAD**, above its mount's top, with nothing
  holding it there. Drawn resting on the mount, at the measured 20.66.
- **Grippers move 4.78 mm out with the plate**, tcp included. Their PARK
  clearance went up, 17.8 to 20.3 mm, by FK.
- **The lidar and the magnet hang on link6**, not on `tool_flange`: their
  YAMLs measure their stacks from the flange face through the plate, and
  the lidar's TF stopgap (`arm_lidar/config/mounts.yaml`) agrees unchanged.
- **The twin wears the plate** since the same day (section 6).
- **The C1's cable connector** sticks 9.2 mm out of its back past its listed
  size; boxed on its own, so the guard sees it.
- **Masses** are ESTIMATED from the CAD volumes as solid PLA.

## 4. PARK with the plate on: taken as it is

By FK, with the plate's boxes, **every PARK pose puts the plate under z 0**
(the table, as every tool's PARK test takes it). Lowest corner at rest:

| PARK | cable strain relief | plate |
|---|---|---|
| lidar's (the operator's rest pose, read off the real arm 2026-10-13, before the plate) | -59.2 mm | -8.7 mm |
| the grippers' | -62.3 mm | -25.4 mm |

and the camera's box -16.3 mm in the grippers'. Every tool itself stays
clear (grippers 20.3 mm, lidar 24.6, magnet 29.9), and HOME is clear.

Why this is not called a collision: PARK runs with the guard off (D-024),
and in the lidar's pose the arm's own link4 and link5 boxes are under z 0
too (-13.9 and -18.6 mm), as D-024 already says of link5. A pose read off
the real arm cannot put its own links into the table, so near the wrist z 0
is not the table, or the arm's boxes are generous there, and the plate's
numbers cannot be read as millimetres into anything. The strain relief runs
80 mm back down the arm's side from the flange and reaches 40 mm below
link5's box.

**The operator, 2026-11-28: "assume they are fine for now -- i can reset
manually easily if need be".** So no pose was changed. If the plate is ever
seen to touch at rest, these numbers are where to start; the adaptive
gripper's and the magnet's PARK have not been run on the arm at all
(`mycobot_teleop.yaml`). `test_arm_end_meshes.py` holds the plate's PARK
clearance as a strict xfail, so a change to the poses or the plate is
seen.

**2026-11-30:** the arm's own boxes are not where its meshes are (s7), and
the self check built that day tests the arm's links as boxes around their
meshes instead.

## 5. Re-making the meshes

```bash
python3 scripts/arm_end_from_solidworks.py "additional cad/arm end assem" --report
# put the numbers it prints into the YAMLs, then:
python3 scripts/arm_end_from_solidworks.py "additional cad/arm end assem"
source /opt/ros/jazzy/setup.bash && source install/setup.bash
python3 lite/tools/expand_urdf.py && python3 lite/tools/reduce_meshes.py
```

The meshes are placed by the YAMLs' frames, so the YAMLs go first.

**The manual's drawings** (2026-12-01: "The arm's printed end", in
Hardware) come from the same files, by `scripts/arm_end_drawings.py`, which
draws with matplotlib and the parts as this script places them:

```bash
python3 scripts/arm_end_drawings.py ~/arm_manual/docs/hardware/images/arm-end
```

The manual's names for the parts are its `NAMES`: the camera plate
(`camera-mount_v4`), the flashlight strap (`camera-mount-bottom_v1`), the
cable guard (`cable-reinforce-top_v1`), the guard clamp bars
(`cable-reinforce-bottom_v1`, two bodies in one file), the tool adapter
(`intermediate-mnt_v1`). Those names, and the order of assembly the manual
gives, were read off the drawings, not given by the operator: the manual
marks them to check.
`test_arm_end_meshes.py` fails if a mesh and its frame disagree by more than
0.5 mm, or a drawn part leaves its link's boxes. A v2 of an assembly with a
new file name needs the names at the top of the script.

## 6. The twin wears it (the SIMULATION views)

Since 2026-11-28 the station's twin wears the plate as the station's arm
does (`twin.launch.xml`: `wrist_camera:=arducam_flange`, `camera_mount:=none`;
`twin_description.py` the same by default), drawn, not hidden, so the
SIMULATION views show the plate, the camera, the flashlight and the strain
relief, and each tool where the station's arm has it. Until then the twin
wore the sim bracket for its `sim_wrist` view, drawn hidden, which put its
tools further out than the station's: the bracket's 6 mm, less the plate's
4.78 mm pin seat for a gripper.

`sim_wrist` now rides on `wrist_camera_link` itself, the real camera's frame,
with the real camera's field of view: 61.8 deg, 2 atan(800 / fx) from its
calibration (`arducam_flange.yaml` `sensor`). It sees what the real camera
does, upside down as it does, so its tile opens flipped as the real one's
does (`camera_view.FLIPPED_AT_START`). Its lens's distortion is not
simulated. The bracket is still there to ask a twin for, and drawn hidden if
it is.

**Rendered on the dev machine, 2026-11-28**, a private twin (its own
partition and ROS domain), flexible gripper, the station's command: the
corner view showed the plate on the wrist and the strain relief up the arm;
at HOME, fed through `/joint_states`, `sim_wrist`'s raw picture had the
gripper's fins in its top half and the floor below, as the operator said of
the real camera's picture. Not seen on the station.

The dev machine's full sim (`scripts/run_sim.sh`) still wears the bracket and
its Gazebo `wrist` camera, aimed at the grasp point; it was not changed.

## 7. The self check: the arm kept out of its own plate (2026-11-30)

The operator, 2026-11-30: "arm is running into camera mouhnt??? is collision
boundaries updated for it on real arm?" The plate's boxes were in the real
arm's description, read from the running teleop's parameters that evening
(five `<collision>` boxes on `wrist_camera_mount_base`), but teleop's guard
only ever held each box inside the enclosure. Nothing kept one part of the
arm out of another. Built on branch `self-collision`, at the operator's
"go ahead" and "lets do what you recommend".

**What it does.** `LinkHull.check_self` tests every pair of boxes on two
parts of the arm that are not neighbours (the two sides of one moving joint
always meet at it), by the separating-axis test, and reads how deep the
deepest pair overlaps. The guard holds that depth by the walls' own rule, no
deeper than where the move began, with each test against its own start
(`_guard_limit`): read as one number, an arm resting a few millimetres into
itself could have spent that on a wall. Every place the walls are held, the
self check is held too: CARTESIAN, HEAD, JOINT_EDIT, HOME's, PARK's and
SCAN's planners, the head locks, assisted mode's legs. It rides the
enclosure's switch. SET HOME refuses a pose with the arm in itself
(`INTO_ITSELF`, its words in the station's `views.py`). Parameters:
`self_collision`, `self_collision_margin` (0), `self_collision_ignore`,
`self_collision_boxes` (`arm_teleop_README.md`).

**Which boxes.** The plate's and the tools' collision boxes are their CAD
boxes, and they hold their meshes: every vertex of `plate.stl`,
`flashlight.stl`, `camera.stl`, both grippers', the lidar's and the
magnet's within 0.2 mm of a box. The myCobot's own collision boxes
(2026-09-10, no reason written down) do not. In each link's own frame, the
mesh placed by its `<visual>` origin:

| link | its mesh | its collision box | mesh vertices outside the box |
|---|---|---|---|
| link2 | z 29.8 to 85.3 mm | z -24 to 24 | 12220 of 12220 |
| link4 | y -36.6 to 19.7 mm | y -81.5 to 7.5 (it reaches over joint 5's housing, which the meshes draw as link5's) | 3132 of 10697, up to 12.2 mm |
| link3, link5, link6 | | | 1345 of 3284, 2153 of 4907, 2331 of 4800, up to 14.0 mm |

So the self check tests the arm's own seven links as two boxes around each
of their meshes instead (`arm_teleop/mesh_boxes.py`; written into
`arm_teleop/config/self_collision_boxes.yaml` by
`scripts/self_collision_boxes.py`, keyed by the mesh's URI and placed by
its `<visual>` origin). **The walls guard and Gazebo still use the
collision boxes**: link2 is not guarded against the walls where its mesh
is. Fixing the description's boxes is open, and bigger (the PARK clearances
and many tests are measured on them).

**Evidence, on the OptiPlex, 2026-11-30**, the real arm's description
(adaptive gripper and the plate, as `arm_stack.sh` fits them), joints 1-4
at 0, 0.1, -1.27, 0.33, with joints 5 and 6 swept. The meshes' distances are
nearest vertex to nearest vertex.

- **The collision boxes** would have held joint 6 within -78 to -12 deg
  (straight is -45) at joint 5 0 and +-90, and nowhere at all at joint 5
  +-45: the strain relief and the flashlight in link4's box. **The meshes**:
  at joint 5 0 nothing on the plate comes within 6 mm of link4, whatever
  joint 6; with joint 5 at 90 and the camera straight, the plate comes
  within 1 mm of link3.
- **The mesh boxes**: joint 6 free over its whole range at joint 5 0; at
  joint 5 +-45 with joint 6 at -60 to -30, link4 2 mm into the flashlight's
  box (the meshes 6-7 mm apart); at joint 5 90, link3 3-10 mm into the
  plate's box for joint 6 from -75 to 0. One box a mesh had link4 12 mm into
  the flashlight there; four boxes a mesh gave the same 2 mm as two.
- **Poses in use**: the shipped HOME and every shipped PARK, the operator's
  four saved HOMEs, and the URDF's start pose are clear. Two of the
  operator's saved rest poses (`rest_poses.yaml`, flexible gripper and
  magnet) read link3 8.4 and 8.6 mm into the plate's box, where the meshes
  are 1.1 and 1.2 mm apart: the boxes overstate there by 9.5 and 9.8 mm. PARK's
  line runs without the guard, and every move from a pose is held to that
  pose's own depth, so the arm still leaves them.
- **Cost**: one guard check 156 us for the walls alone, 437 us with the self
  check (190 box pairs), 500 random poses, with the station running on the
  same machine. From 30 starts drawn clear of the walls and of itself, with
  the operator's adaptive-gripper HOME: HOME planned from all 30 both ways,
  in a median 0.05 s of CPU on `main` and 0.48 s with the check (90th
  percentile 2.50, worst 3.39); the planner has 10 ms of each 20 ms tick, so
  the wait before the arm moves is about twice that (inferred, not timed).
  Point down's lock was found from 24 of the 30 on `main` and 14 with the
  check: of the 10 lost, 5 refused for link4 1.05-1.10 mm into the
  flashlight's box, 2 for link3 into the plate's, 2 for link2 into the
  flashlight's or the gripper's, and 1 on the floor. From the operator's
  saved HOMEs, both locks are found with either gripper. Four boxes a mesh
  found 14 and eight found 15, and planned HOME slower still (medians 0.65
  and 1.28 s), so two it is.
- **Tests**: `test_self_collision.py`, 24, on the box test against a plain
  separating-axis test, the boxes holding every mesh whole, the file being
  what the meshes give, the pairs chosen, a fold stopped short of the plate
  and joint 6 not stopped, each test against its own start, SET HOME, and
  the file missing. On a scratch copy the 24 passed unbroken, and each of 9
  breaks failed at least one (one anchor for both tests, the self check
  left out, edge axes not normalised, neighbours tested, the margin, the
  URDF's names, the mesh boxes never used, the visual origin dropped,
  clipping that drops the triangles it cuts). `test_assist.py`'s
  `DIPPING_START` (found 2026-10-29) has joint 6 at 126.8 deg, 82 past its
  stop since 2026-11-18, and link4 26 mm into the strain relief: that one
  test runs with the self check off.

**Not done:**

- Nothing has been run on the real arm, or on the station's screen arm from
  the icon.
- **Where the real arm hit is not known.** The meshes point to the plate and
  link3 with the wrist folded towards the plate's side (joint 5 near 90).
  The operator's account of it is the check to make against this.
- The boxes are bigger than the meshes, so the arm stops short of its own
  plate by more than it needs to: they overstate how close by about 8-9 mm
  at link4 and the flashlight (2 mm in, the meshes 6-7 mm apart) and 9.5-9.8
  mm at link3 and the plate in the two rest poses. `self_collision_margin`
  is 0, and the meshes are the vendor's and the operator's CAD, not measured
  parts.
- The description's own collision boxes (and so the walls guard and
  Gazebo) are unchanged.
- **Station Lite is not done**: it builds this teleop, and was neither
  changed nor tested with the self check (the operator, 2026-11-30: "dont do
  lite right now").

**Lessons.**

- **A check is only as good as the shapes it checks.** The first build
  tested the description's boxes, and its first finding, the strain relief
  into link4 33 deg either side of straight, was about to be
  offered as the likely cause. Comparing the boxes with the meshes showed
  link4's box covering part of link5, and the meshes 6 mm apart there.
  Section 4 had already said "the arm's boxes are generous there". Before
  building on collision geometry, set it beside the meshes.
- **More boxes are not more truth.** Eight boxes a mesh found one lock more
  than two and made HOME's planning nearly three times slower (median 1.28 s
  of CPU against 0.48); what was left in the way was mostly 1 mm past the
  skin, at the plate's own CAD boxes and the corners of rounded parts.
- **A copy without its siblings**, once more (CLAUDE.md's table): the
  scratch copy for the breaks failed at collection, and was caught by
  running the unbroken copy first:

  ```
  E   FileNotFoundError: [Errno 2] No such file or directory: '<scratchpad>/nc/arm_hardware/config/mycobot_teleop.yaml'
  ```

**On the real arm, and the strip's words (2026-12-04).** The first holds
of the self check on the real arm on file: the station's teleop, started
13:01:57 with the lidar as its tool (`self check: 150 box pairs` in its
log), held nine times from 13:08:03 to 13:08:23 as the head was turned,
each `link4 would go 1.00 mm into wrist_camera_mount_base:flashlight`. That
is the pair whose boxes this section measured overstating closeness by
8-9 mm, so the parts were very likely still millimetres apart (inferred,
not seen). The station's strip said ARM AT THE INVISIBLE
WALL, and the operator said it was "clearly not" at the walls. Teleop now
publishes `/arm_teleop/blocked_by_self`, and the strip says ARM WOULD BUMP
INTO ITSELF (D-013, amended). How far apart the real link4 and flashlight
were at those holds was not seen. The walls were then switched off, which
turns this check off too.
