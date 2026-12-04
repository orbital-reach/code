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
| collision | the lidar's and magnet's boxes | plus the plate, flashlight (a cylinder since 2026-12-04, s7), strain relief, its clamp, the camera, each tool's stack, the post's foot | CAD |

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
  parts. (link4 and the flashlight: closer since 2026-12-04, below.)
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

### link4 and the flashlight, closer to their shapes (2026-12-04)

The operator, the same day: "you said the flashlight collision box is
a little oversized? could you make it exact, or close to it?", and to the
offer of every link: "just build teh colliding one first". Branch
`link4-spheres`.

**Where the room went.** 60 poses that `main` held at link4 and the
flashlight, drawn at random with no tool (60 of 385 draws, each 0.05-1.98
mm into the boxes): the meshes were 5.97-9.99 mm apart, median 6.25 (link4's
nearest vertex to the flashlight's cylinder). Of that, link4's boxes took a
median 6.78 mm and the flashlight's box 0.08. link4's nearest points were
all on its joint-5 housing: in link4's mesh frame a disc about the mesh's z
axis, centred at (0, -33.4) mm, 19.22 mm in radius, z -36.64 to -20.81 mm,
on joint 5's own axis (0.16 mm off it).
Its square box stands 7.96 mm past a disc that size at the corners
(19.22 (sqrt 2 - 1), worked out).

**What changed.**

- **link4's joint-5 housing is a star** of 4 thin boxes, turned 45 deg
  apart about the disc's axis (`mesh_boxes.star_boxes`). Each is as long as
  the disc is wide and 2 r sin(22.5 deg) across, so together they hold the
  disc and stand past it only at their ends: r (sqrt(1 + sin^2(22.5 deg)) -
  1), 1.36 mm at 19.22, by the formula. As written to the file, their
  corners are at most 20.76 mm from the axis, 1.54 mm past (the rest from
  rounding each box outward to 0.1 mm, inferred). The flat faces are exact
  either way. Which meshes get a star is `STARS` in `mesh_boxes.py`, link4's
  alone; which part of one is round is `round_axis` (square across the axis
  to 0.95, no point over 3% past the half-width). link4 has 5 boxes, the
  other six meshes 2 each as before. A box in `self_collision_boxes.yaml`
  may now carry an `rpy`.
- **The flashlight is a URDF cylinder** (`collision_cylinders` in
  `arducam_flange.yaml`, the macro `arm_end_cylinder`): about its mesh's
  own centre line, 12.71 mm in radius and 25.42 mm long, the CAD's 12.700
  and 25.400 rounded outward 0.01 mm. The self check tests a cylinder as 4
  boxes the same way (`SELF_CYLINDER_STAR`): 0.90 mm past it at most, where
  its square box stood 5.26 mm (both by the formula). The walls test reads
  a cylinder as its bounding box, as before. Gazebo, which reads the
  plate's collision too, now has a cylinder there (not run in the twin).

**Evidence, on the OptiPlex, 2026-12-04**, the real arm's description, the
final shapes:

- **The sweep above** (joints 1-4 at 0, 0.1, -1.27, 0.33, the adaptive
  gripper), joint 5 from -150 to 150 deg by 5, joint 6 at -60, -45 and -30:
  on `main` link4 was into the flashlight's box at 32, 43 and 32 of the 61
  steps, 2.31 mm at the deepest. On the branch, at none: its boxes 3.90 and
  4.15 mm clear at the closest, where the meshes are 6-7 mm apart.
- **40,000 random poses** in the joints' limits, no tool: link4's boxes
  into the flashlight's at none. Of `main`'s 60 holds above, 32 are free and
  28 are still held, all by pairs whose boxes did not change: link3 and the
  plate 9, base_link and link3 7, link2 and the strain relief 4, link2 and
  the plate 2, link2 and link5 2, and one each of base_link with the strain
  relief, link2 and the camera, and link1 with link3. Random poses are not
  the poses the arm is flown in.
- **Both sides were needed.** With link4's star alone, the flashlight's
  square corners took over: holds came 60 in 1284 draws (against 60 in
  385), the meshes 5.97-6.28 mm apart at them, link4's boxes now taking a
  median 1.91 mm and the flashlight's 0.84 (up to 4.76).
- **Cost**: the self check tests 292 box pairs with the adaptive gripper,
  against 190. One guard check 576-635 us on the branch, 490-571 on `main`
  (500 random poses, the best of 5 passes in each of 3 runs taken in
  turn, load average 17.7), on the cylinder before its 0.01 mm rounding,
  the same pairs. HOME's planning was not timed again: it runs this check
  at every step, so it is very likely slower by about as much (inferred).
- **Tests** (`test_self_collision.py`): a star holds a disc and stands past
  it no more than its formula (3, 4 and 6 boxes); a square is not taken for
  round; link4's housing is the only star; the hull places link4's turned
  boxes round its mesh; the flashlight is a cylinder its star holds, every
  vertex; and the sweep above, every one of the 20 link4-flashlight pairs
  at every step, none into another and the closest within 5 mm, so the
  sweep does pass close by. `test_arm_end_meshes.py` reads a cylinder.
  Full suites on the commit merged with `main`:
  `arm_teleop` 1156 passed, 1 skipped, 4 xfailed; `arm_lidar` 147 passed;
  `arm_bringup` 106; `arm_gazebo` 319 passed, 2 skipped. Before that merge
  `arm_teleop`'s linters failed on 10 lines of this change (fixed), and
  `arm_lidar`'s `test_closing_the_link_stops_the_driver_with_sigterm`
  failed once on the branch's older copy of it (`driver exited 143`),
  which nothing here touches; not looked into.
- **Breaks**, each restored from its saved bytes and its hash checked
  after: the file without the star (8 failed); the cylinder tested as its
  box (4); the star half as wide (4); the hull ignoring a box's turn (9);
  the cylinder's 4 boxes left unturned (1); the loader dropping `rpy` (12);
  the generator's own inside test ignoring the turn (4). Out of 58 tests
  and 4 xfails in `test_self_collision.py` and `test_arm_end_meshes.py`,
  which all passed unbroken. The unturned cylinder's was run again after
  the lint fix reshaped its line, and failed 1 again.

**Not done:**

- Not run on the real arm, or from the icon.
- **The plate's other neighbours keep their room.** At the sweep's joint 6
  -45, by joint 5: link3 is up to 5.1 mm into the plate's box from 60 to
  135 deg (2.3 at 60), where the meshes are 1.2-11.9 mm apart; link4's
  boxes are 0.4-1.2 mm into it from 45 to 135 deg except at 90, where the
  meshes are 6.0-12.5 mm apart. `main` reads the same at every step.
- The walls guard and the description's other boxes, as above. Station
  Lite, as above.

**Lessons.**

- **Two shapes share one overlap: measure each one's share.** The hold was
  link4's boxes and the flashlight's box together. Measured, link4's took
  a median 6.78 mm and the flashlight's 0.08, which pointed at link4; once
  link4's was a star, the flashlight's corners were what was left (0.84,
  up to 4.76). Measure again after fixing the first side.
- **A test's expectation is a claim too.** The first version of the sweep
  test asserted that only link3 and the plate would hold as joint 5 swept,
  written before the sweep was read; link4 and the plate hold too, from 45
  deg, as on `main` (box room this change did not touch). It failed on
  correct code:

  ```
  E       AssertionError: [(45, 'link4', 'wrist_camera_mount_base:plate'), (50, 'link4', 'wrist_camera_mount_base:plate'), (55, 'link4', 'wrist_...ount_base:plate'), (65, 'link4', 'wrist_camera_mount_base:plate'), (70, 'link4', 'wrist_camera_mount_base:plate'), ...]
  ```

  It now reads the link4-flashlight pairs themselves, and asserts there are
  5 x 4 of them, so it cannot pass by testing none.
- **A part's centre from its mesh, not from a number rounded for a box.**
  The cylinder's first centre was the old box's, (-25.23, 25.23) mm; the
  mesh's own is (-25.2259, 25.2259), and from the first the mesh stood
  0.006 mm past the radius. Found by measuring the mesh against the
  cylinder before its test was written.
- **xacro writes a cylinder's `length` before its `radius`**: a probe
  asserting `<cylinder radius=` in the expanded URDF failed on a correct
  file. Check the parsed geometry, not the text.
