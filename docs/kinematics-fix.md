# Fixing Cartesian teleop: the URDF→KDL chain bug

> STATUS: EMPIRICAL — a bug that was diagnosed, fixed and verified, September 2026.

*September 2026. Reference notes for the bug that made straight-line jogging
and rotate-in-place fail.*

## Symptoms

- Commanding a straight line (hold `W` for +X) made the EE travel **diagonally**
  and bow off the line.
- Commanding a pure rotation (roll/yaw) made the EE **translate across the
  workspace** instead of spinning in place.
- Frequent `holding: no reachable step...` warnings mid-workspace.
- The startup log's `seeded from /joint_states: EE at (...)` disagreed with the
  `ee_mount` frame drawn in RViz — by 25 cm. **This was the visible tell.**

## Root cause

`build_chain()` in `arm_teleop/arm_teleop/cartesian_teleop.py` hand-rolled the
URDF→KDL conversion and inverted the joint convention.

KDL evaluates a segment as `Joint.pose(q) * frame` — **rotate, then translate**.
URDF means the opposite: `<origin>` places a joint *before* it turns.

The old code left the joint origin at zero and handed the URDF `<origin>` to the
segment:

```python
kj = kdl.Joint(j.name, kdl.Vector(0, 0, 0), kdl.Vector(*j.axis), kdl.Joint.RotAxis)
chain.addSegment(kdl.Segment(j.name, kj, frame))
```

That builds a chain whose **link lengths are shifted by one joint** — every pitch
joint rotates about an axis parked at the *previous* joint's location. It was
0.22 m off on average, up to 0.35 m.

The reason it survived so long: the bad chain is **perfectly self-consistent**.
Its own FK and IK agree with each other, and nothing raises. It simply describes
a robot the URDF does not. `cartesian_teleop` was solving IK for a phantom arm,
publishing those angles, and the real arm went elsewhere. RViz was always right —
`robot_state_publisher` parses URDF correctly; only the teleop node's private
model was wrong.

## The fix

Bake the origin into the *joint* and rotate the axis into the parent frame,
mirroring the C++ `kdl_parser` exactly (there is no `kdl_parser_py` on Jazzy):

```python
kj = kdl.Joint(j.name, frame.p, frame.M * kdl.Vector(*j.axis), kdl.Joint.RotAxis)
chain.addSegment(kdl.Segment(j.name, kj, frame))
```

Why it works: giving the joint an origin of `frame.p` makes `Joint.pose(q)` a
rotation about a line through that point, and rotating the axis by `frame.M`
cancels the segment frame's own rotation. The product collapses to
`frame * Rot(axis, q)` — which is what URDF means.

## Evidence

Measured from live TF (`base_link` → `ee_mount`) on the running stack:

| Command (3 s) | Before | After |
|---|---|---|
| Hold **+X** | diagonal: dx +0.176, **dz −0.242**, 43.4 mm bow | dy, dz **exactly 0.0000** |
| Hold **+Y** | — | 0.346 m pure, **0.018 mm** bow |
| Hold **roll** | EE translates **213.7 mm** | **0.002 mm** |
| Hold **yaw** | EE translates **77.0 mm** | **0.000 mm** |

FK agreement with textbook URDF FK: **1.67e-16** (was 0.22 m).

## Scar tissue removed at the same time

Every one of these was a workaround for the phantom arm, and each was documented
in the code as settled fact:

| Claim in the code | Reality |
|---|---|
| "MoveIt Servo unusable, best condition number ~26.7 vs hard-stop 30" | Measured on the phantom. Real arm bottoms out at **9.9**; Servo is a viable fallback. |
| joint2/joint5 limits widened ±1.57 → ±2.6 "for workspace" | Summed jog range is **identical** either way (1.786 m). Reverted to ±1.57. |
| home pose "optimized, worst-direction 0.100 m" | Optimized for the phantom. Re-derived to `[0, 0.1, 1.85, 0, 0.85, 0]` — conditioning **42.3 → 10.8**. |

## Regression guard

`arm_teleop/test/test_kinematics.py` compares `build_chain()`'s FK against a
from-scratch numpy implementation that **deliberately never touches KDL**. A
chain that agrees only with itself fails. Against the old code it fails with
0.47 m error.

```bash
colcon test --packages-select arm_teleop && colcon test-result --verbose
```

It also includes a sharp tripwire: swing `joint2` 90° and nothing else. Correct
is `(0.64, 0, 0.15)`; the buggy chain gives `(0.74, 0, 0.05)`.

## Lessons worth keeping

1. **Never hand-roll URDF→kinematics.** Successful projects delegate it —
   LeRobot loads URDF through `placo`/Pinocchio; ROS has `kdl_parser`. This bug
   lived entirely in 30 lines that shouldn't have existed.
2. **Self-consistency is not correctness.** Always cross-check against an
   *independent* implementation. The node's own FK vs TF from
   `robot_state_publisher` would have caught this on day one.
3. **Treat numeric claims in comments as hypotheses.** Several confident,
   specific-sounding measurements here were all measured against the bug and
   sent the project down dead ends (notably ruling out MoveIt Servo).
4. **Re-derive tuning after any kinematic change.** Home pose, `MAX_JOINT_STEP`,
   and `orientation_weight` are all geometry-dependent.

## Quick diagnostic for next time

If jogging misbehaves, check this first:

```bash
ros2 launch arm_bringup robot.launch.xml
# compare the node's startup log line against RViz's ee_mount frame:
#   "seeded from /joint_states: EE at (x, y, z)"
ros2 run tf2_ros tf2_echo base_link ee_mount
```

If those two disagree, the kinematic chain is wrong. Nothing downstream can be
trusted until they match.
