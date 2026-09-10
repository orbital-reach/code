# arm_teleop

Input-device drivers and the mode-aware mapper that turns them into arm
motion commands. This file documents the one contract every input device
in this package must agree on.

## The `/joy` contract

Every input driver node (keyboard now, joystick/wheel/touchscreen later)
publishes `sensor_msgs/Joy` on `/joy` using this fixed layout, regardless
of the physical device behind it. Nothing downstream of this topic knows
or cares which device produced a given message.

**axes[6]** (float, roughly -1.0 to 1.0):

| index | meaning      |
|-------|--------------|
| 0     | linear_x  (forward + / back -)  |
| 1     | linear_y  (left + / right -)    |
| 2     | linear_z  (up + / down -)       |
| 3     | angular_x (roll)                |
| 4     | angular_y (pitch)               |
| 5     | angular_z (yaw)                 |

**buttons[7]** (int, edge-triggered: 1 for one publish cycle per press):

| index | meaning                          | keyboard |
|-------|-----------------------------------|----------|
| 0     | orientation_lock_horizontal       | `1`      |
| 1     | orientation_lock_vertical         | `2`      |
| 2     | orientation_lock_free (clear lock)| `0`      |
| 3     | mode_toggle (manual/assisted)     | `3`      |
| 4     | next_step (assisted mode)         | `4`      |
| 5     | grasp (assisted mode)             | `5`      |
| 6     | **halt** (latching stop/resume)   | `SPACE`  |

Button 6 is the only one `cartesian_teleop` consumes today. It latches:
press once to stop, again to resume. It is not a hold-to-run deadman -
that is the safer pattern for a real pendant, but on a keyboard it would
mean holding a key through every second of every jog, and an operator who
tapes that key down is worse than no deadman at all.

Buttons 0-5 aren't consumed by `cartesian_teleop` yet - they're reserved
for the orientation-lock and assisted-mode work described in `CLAUDE.md`
at the workspace root.

Both `/joy` and `/joint_states` are published and subscribed **best-effort**
with a shallow queue. Reliable QoS is wrong for teleop: over a lossy link it
retransmits, so a dropped command arrives late rather than not at all, and
the arm acts on stale input. For both topics only the newest sample matters.

One measured caution for that work: `GROUND_PARALLEL` / `GROUND_PERP` are
worth having for *ergonomics* (a predictable gripper attitude), but they
do not buy reach. Pinning EE pitch to a preset only moves the joint5 wall
described below - measured summed jog range 1.966 m for a ground-parallel
pin and 1.624 m for ground-perpendicular, against 2.597 m for the shipping
behaviour. What buys reach is *relaxing* an orientation axis, not pinning
it to a different value.

## Why keyboard mapping is hardcoded, not YAML

For a real joystick, the raw axis/button order comes from the hardware
and its driver, not from us - a YAML remap layer earns its keep there.
For the keyboard driver, we own the whole mapping, so it lives directly
in `keyboard_teleop.py` as a plain dict. If a second keyboard layout or
config-driven remap becomes genuinely useful later, promote it to YAML
then - not preemptively.

## Nodes

- **`keyboard_teleop`** - reads keyboard state via a small `pygame`
  window, publishes `/joy` per the contract above. Only sees keys typed
  into that window - keep it focused while testing. (An earlier version
  used `pynput` for global key capture; that didn't work reliably under
  WSLg, hence the pygame window instead.) Press Esc or close the window
  to stop.
- **`cartesian_teleop`** - subscribes `/joy`, integrates axes[0:6] into a
  target end-effector pose (translation in the fixed `base_link` frame,
  so a key means the same physical direction regardless of wrist
  rotation), solves position IK for it every tick with KDL's
  Levenberg-Marquardt solver, and streams the result to
  `arm_trajectory_controller` as a `trajectory_msgs/JointTrajectory`. An
  unreachable target is first retried at smaller step sizes and then at
  progressively looser orientation weights - giving up wrist angle to keep
  the EE moving along the commanded line - and only discarded if none of
  that works, in which case the arm holds rather than jumping or erroring.
  See "Why jogging stops" below and the
  module docstring in `cartesian_teleop.py` for why this is preferred
  over MoveIt Servo (mainly CLAUDE.md's Python preference - Servo remains
  a viable fallback). Orientation-lock and assisted-mode buttons (indices
  0-5 above) are not yet consumed.

  Parameters:

  | name | default | meaning |
  |------|---------|---------|
  | `linear_scale` | `0.10` | m/s at full axis deflection |
  | `angular_scale` | `0.5` | rad/s at full axis deflection |
  | `closed_loop` | `false` | re-seed IK from measured `/joint_states` every tick instead of chaining our own commands, and enable the command-vs-measurement divergence watchdog. Leave `false` for mock hardware; set `true` for real servos, which lag behind what they were told. Note this seeds the IK **only** — the per-tick step ceiling is always measured against the last command, never against the measurement, or plant lag would eat the command's own velocity budget |
  | `orientation_weight` | `0.01` | how hard IK holds orientation relative to position, for the *exact* solve. KDL's default. `ORIENTATION_RELAXATION` in the node adds four looser rungs below it, tried only when the exact solve fails outright |
  | `ee_bounds_min` / `ee_bounds_max` | +/-10 m | workspace box in `base_link`, clamped before IK. Wide enough to be inert by default - set something real before driving hardware |

  `closed_loop` and `orientation_weight` are exposed as launch arguments:

  ```bash
  ros2 launch arm_bringup teleop.launch.py closed_loop:=true orientation_weight:=0.001
  ```

## Kinematics

`build_chain()` converts the URDF into a `PyKDL.Chain` by hand, because
there is no `kdl_parser_py` on Jazzy. It mirrors the C++ `kdl_parser`
exactly, and the reason it must is subtle enough to have already cost
this project a long debugging detour:

KDL evaluates a segment as `Joint.pose(q) * frame` - rotate, *then*
translate. URDF means the opposite: `<origin>` places a joint *before* it
turns. Building the chain the obvious-looking way (joint origin left at
`(0,0,0)`, URDF `<origin>` handed to the segment) yields a chain that is
perfectly self-consistent - its own FK and IK agree, nothing raises - but
that describes a *different robot*, with link lengths shifted by one
joint. For this arm that was a 0.22 m average error, which showed up as
straight-line jogs curving away and pure-rotation commands translating
the end effector by over 200 mm.

`test/test_kinematics.py` guards this by comparing `build_chain()`'s FK
against a from-scratch numpy implementation that deliberately never
touches KDL. Any chain that agrees only with itself fails.

## Why jogging stops ("it hits a wall")

Holding a jog key and having the arm simply stop, with nothing in the way,
is expected behaviour at the edge of what the arm can do while holding EE
orientation - but where that edge sits depends on how the arm is bent,
which is what makes it feel arbitrary.

The mechanism, measured rather than assumed:

- A translate command holds the EE's **full orientation** fixed.
- `joint2`, `joint3` and `joint5` all turn about `y`, so EE pitch is exactly
  `joint2 + joint3 + joint5`.
- Holding pitch fixed therefore pins `joint5 = EE_pitch - (joint2 + joint3)`.
  Reaching anywhere changes `joint2 + joint3`, so **translating in any
  direction spends `joint5`'s +/-1.57 range** until it hits the stop.
- That was the wall in **9 of the 12** jog directions from the home pose.
  `+z` stopped after 0.198 m; `+pitch` after 37.7 deg.
- The arm cannot unwind itself: a 4000-seed global IK search finds **exactly
  one** in-limit branch for a given EE pose, because `joint2 +/-1.57` and
  `joint5 +/-1.57` together rule out elbow-down and wrist-flip.

Because the wall's position is set by EE pitch, **re-bending the wrist moves
it**. Same start point, same `+z` command:

| first do this | `joint5` after | then `+z` travels |
|---|---|---|
| pitch EE up 1.0 s | 1.406 | 0.048 m |
| nothing | 0.850 | 0.198 m |
| pitch EE down 2.0 s | -0.485 | 0.418 m |

The node now degrades instead of stopping: once the exact pose is
unreachable at every step size it walks `ORIENTATION_RELAXATION`, giving up
wrist angle (capped per tick, and resynced so no orientation debt
accumulates) to keep the EE on the commanded line. Summed jog range from
home went **1.883 m -> 2.597 m**, with off-axis drift still under 1 mm and
mid-workspace straight-line tracking unchanged. When it genuinely cannot
move it now says which joint is against which stop, and that rotating the
EE will free it.

The price is that **orientation drift is one-way**: wrist angle given up at
a wall is not recovered by jogging back, so the EE returns pointing
somewhere else (measured 28.2 deg after a `+z`-to-the-wall-and-back, against
0.3 deg for the old exact-only behaviour). Re-aim with the rotation keys.
It is not a trap - from the worst corner found, 8 of the 12 directions still
move, roll and yaw among them.

Two other walls exist and are real, not solver artifacts (confirmed by a
bounded least-squares solve on the Jacobian that never touches the IK):
`-x` runs `joint3` into +2.5 (elbow folded), `-z` runs `joint2` into -1.57
(shoulder), and `+x` reaches a genuine elbow singularity with the arm nearly
straight (`joint3` -> 0.004, Jacobian condition number ~3947).
