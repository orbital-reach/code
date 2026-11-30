# The real arm's printed end: plate, camera, flashlight, and the tools' pins

> STATUS: MIXED, 2026-11-28. Section 2 is EMPIRICAL about the files: the
> decoder was checked against SolidWorks' own previews and against a
> measurement on the arm (below). Every number section 3 puts into the
> description is CAD, where the operator's design puts a part, **not a
> measurement of the printed one**, and none of it has been looked at on the
> arm. Section 4's PARK poses are taken as they are, at the operator's word.
> Section 6's twin was rendered on the dev machine (EMPIRICAL there), never
> on the station.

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

## 5. Re-making the meshes

```bash
python3 scripts/arm_end_from_solidworks.py "additional cad/arm end assem" --report
# put the numbers it prints into the YAMLs, then:
python3 scripts/arm_end_from_solidworks.py "additional cad/arm end assem"
source /opt/ros/jazzy/setup.bash && source install/setup.bash
python3 lite/tools/expand_urdf.py && python3 lite/tools/reduce_meshes.py
```

The meshes are placed by the YAMLs' frames, so the YAMLs go first.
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
