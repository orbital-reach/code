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

**buttons[11]** (int, edge-triggered: 1 for one publish cycle per press):

| index | meaning                          | keyboard |
|-------|-----------------------------------|----------|
| 0     | orientation_lock_horizontal       | `1`      |
| 1     | orientation_lock_vertical         | `2`      |
| 2     | orientation_lock_free (clear lock)| `0`      |
| 3     | mode_toggle (manual/assisted)     | `3`      |
| 4     | next_step (assisted mode)         | `4`      |
| 5     | grasp (assisted mode)             | `5`      |
| 6     | **halt** (latching stop/resume)   | `SPACE`  |
| 7     | joint_edit_toggle (CARTESIAN <-> JOINT_EDIT) | `TAB` |
| 8     | joint_prev (select previous joint)| `[`      |
| 9     | joint_next (select next joint)    | `]`      |
| 10    | go_home (press again to cancel)   | `h`      |

Halt latches: press once to stop, again to resume. It stops **every** mode,
HOME included. It is not a hold-to-run deadman - that is the safer pattern
for a real pendant, but on a keyboard it would mean holding a key through
every second of every jog, and an operator who tapes that key down is worse
than no deadman at all.

Buttons 0-5 aren't consumed by `cartesian_teleop` yet - they're reserved
for the orientation-lock and assisted-mode work described in `CLAUDE.md`
at the workspace root. Button 3 in particular is the future manual/assisted
switch, a different kind of "mode" from JOINT_EDIT, which is why joint edit
got a new index instead of reusing it.

Buttons 7-10 were **appended**, and that is backward-compatible: every read
is bounds-checked, so a device that only sends the original seven reports
"not pressed" for the rest. A new driver may send as few buttons as it
likes. It must not reorder them.

In JOINT_EDIT, **axis 0** (`w`/`s`) jogs the selected joint instead of
moving the end effector forward and back. A mode changes what the sticks
*mean*, not how many there are, so the contract stays at six axes.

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

## Modes: CARTESIAN, JOINT_EDIT, HOME

`cartesian_teleop` runs one of three modes at a time:

| mode | what drives the arm | IK? |
|---|---|---|
| `CARTESIAN` | axes 0-5 move the end effector (the default) | yes |
| `JOINT_EDIT` | one selected joint at a time, from `w`/`s` or an RViz ring | **no** |
| `HOME` | the arm goes back to the home pose by a path that stays inside the enclosure, then returns to `CARTESIAN` | no |

**JOINT_EDIT is the way out of a tangle.** Cartesian jogging can drive the arm
into a pose it cannot drive itself back out of (see "Why jogging stops"
below). Joint space has no such wall: there is no IK to fail, so every
joint can always move within its limits. Turning one joint leaves every
other joint's angle relative to its own parent link exactly unchanged.
Nothing in the code has to arrange that; it is what a joint angle *is*.
`test_joint_edit.py` asserts it bit-for-bit.

To use it:

- **In RViz:** a column of joint names stands beside the base, `joint1` at
  the bottom. Click a name (the Interact tool, the default). That selects the
  joint, turns its name green, switches to JOINT_EDIT, and puts a rotation
  ring on that joint on the arm. Drag the ring. The joint goes to where you
  drop it and finishes the move even if you let go early. If the enclosure
  would stop it on the way, the drag is dropped with a message saying which
  link would hit what; drag back the other way.
- **On the keyboard:** `TAB` enters JOINT_EDIT, `[` / `]` pick a joint (the
  green name and the ring in RViz follow), and `w` / `s` jog it. `TAB` goes
  back. Keys only reach the keyboard window, and clicking a name in RViz
  takes focus away from it. The window says **NOT FOCUSED** in red when
  that has happened; click back into it.
- **`h`** sends the arm home from any mode. Press it again to cancel. If the
  straight line home would put a link through a wall, the ceiling or the
  floor, HOME plans a way round first (RRT-Connect in joint space, then
  shortcut). Planning typically takes under a second, and the log says when
  it is detouring.

Going back to CARTESIAN re-aims the Cartesian target at wherever the edit
left the arm. If it didn't, the target would still point at the pre-edit
pose, and the first jog key would drag the arm back toward it, undoing the
untangle. `_reseed_target()` is the line that prevents this.

Joint edit still enforces the per-joint velocity ceiling, the joint limits
(the joint clamps at its stop instead of refusing to move), halt, and both
watchdogs.

**Every mode keeps the whole arm inside the enclosure**, not just the end
effector. Each link's collision box is checked against `body_bounds` (the
enclosure interior less `body_margin`), and a step that would take any link
further outside is refused, with a message naming the link and the surface.
A step that stays level or comes back in is always allowed, so a guard can
never trap an arm that starts outside. This replaced a check on the EE point
alone, which let the elbow and wrist fold down into the floor: 6.9% of poses
with the EE safely inside `ee_bounds` had a link below `z = 0`.

**When the arm is not following** (`closed_loop` only): if a joint is more
than 0.35 rad off its command, the node stops adding to the command. If the
joint is still moving it waits for it to catch up. If it has stalled,
something is blocking it, so the node **lets go**: it adopts the measured
pose as the command, which stops the servo pushing, and carries on from
there. Jog away from whatever it hit. This used to hold forever instead,
which blocked every mode with no way out.

**Speed.** Commands use at most 60% of each joint's URDF velocity limit
(`JOINT_SPEED_HEADROOM`), and every trajectory point is one tick out. Both
were measured to matter. A command at the limit leaves the arm no way to
catch up, and in Gazebo a joint whose tracking lag passes ~0.08 rad
saturates at its velocity cap and runs on past its command, a full radian
in one test, which looked exactly like the arm moving on its own.

### Topics

`cartesian_teleop` owns mode and selection. The input devices send requests
and read the answer back, so the keyboard and RViz cannot disagree about
which joint is selected.

| topic | type | publisher | notes |
|---|---|---|---|
| `/joy` | `sensor_msgs/Joy` | `keyboard_teleop` | the contract above |
| `/joint_jog` | `control_msgs/JointJog` | `joint_edit_markers` | ring drags, one message per drag event; `displacements` relative to the joint's measured position. Ignored outside JOINT_EDIT |
| `/arm_teleop/select_joint` | `std_msgs/String` | `joint_edit_markers` | a click on a joint's name (a request) |
| `/arm_teleop/mode` | `std_msgs/String` | `cartesian_teleop` | latched, authoritative |
| `/arm_teleop/selected_joint` | `std_msgs/String` | `cartesian_teleop` | latched, authoritative |

`/joint_jog` uses the standard `control_msgs/JointJog` on purpose, since it
is what MoveIt Servo's joint-jog input consumes. `cartesian_teleop` converts
each displacement into an absolute goal on arrival and walks toward it.
Re-applying the displacement every tick is the obvious alternative, and it
was measured to be wrong: it treats a position error as a rate, so a 0.35
rad drag landed at 0.56. The goal is kept until it is reached, refused by
the enclosure guard, overridden by `w`/`s` on that joint, or cancelled by a
mode change, a selection change or halt. It does not go stale, so the marker
node sends once per drag event instead of repeating itself. Its old 30 Hz
resend was the cause of a goal that could never be reached blocking the
keyboard indefinitely. Mode and selection are `std_msgs/String` only
because `arm_teleop` is an `ament_python` package and cannot generate
message types. A real message belongs in an interface package once the
manual/assisted modes arrive.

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
  to stop. The window lists held movement keys and, for two seconds after
  any other key, what that key sent. Keys that aren't controls say so, and
  the reserved `1 2 0 3 4 5` say "not wired up yet", so nothing you press
  goes silently unacknowledged.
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
  a viable fallback). Also owns JOINT_EDIT and HOME (see "Modes" above);
  all three live in this one node because it is the only writer of the
  commanded joint vector, which makes a mode switch a local state change
  instead of a handover between nodes. Orientation-lock and assisted-mode
  buttons (indices 0-5 above) are not yet consumed.

  Parameters:

  | name | default | meaning |
  |------|---------|---------|
  | `linear_scale` | `0.10` | m/s at full axis deflection |
  | `angular_scale` | `0.5` | rad/s at full axis deflection |
  | `closed_loop` | `false` | re-seed IK from measured `/joint_states` every tick instead of chaining our own commands, and enable the command-vs-measurement divergence watchdog. Leave `false` for mock hardware; set `true` for real servos, which lag behind what they were told. Note this seeds the IK **only** — the per-tick step ceiling is always measured against the last command, never against the measurement, or plant lag would eat the command's own velocity budget |
  | `orientation_weight` | `0.01` | how hard IK holds orientation relative to position, for the *exact* solve. KDL's default. `ORIENTATION_RELAXATION` in the node adds four looser rungs below it, tried only when the exact solve fails outright |
  | `ee_bounds_min` / `ee_bounds_max` | +/-10 m | workspace box for the EE target in `base_link`, clamped before IK (never pulled in past where the target already is, so a target left outside can move along or back in). Wide enough to be inert by default - set something real before driving hardware |
  | `body_bounds_min` / `body_bounds_max` | +/-10 m | box in `base_link` that every link's collision geometry must stay inside, in every mode. `sim_teleop.launch.xml` loads it from `enclosure.yaml` |
  | `joint_jog_scale` | `0.5` | rad/s at full axis deflection in JOINT_EDIT. Always capped again by the joint's velocity ceiling (60% of its URDF limit) |
  | `home_positions` | *(unset)* | HOME target, in chain order base to tip. Unset means the pose the arm started in, which is that model's `initial_positions.yaml` via the URDF's `initial_value`, so it is right for whichever model is loaded. **Caveat:** restart the node while the arm is tangled and the tangle becomes home. Set this explicitly if that matters |
  | `enforce_body_bounds_in_joint_edit` | `true` | apply `body_bounds` during JOINT_EDIT and HOME. CARTESIAN always applies it. Turn off only if a collision shape is wrong for the real robot |

  `closed_loop` and `orientation_weight` are exposed as launch arguments:

  ```bash
  ros2 launch arm_bringup teleop.launch.py closed_loop:=true orientation_weight:=0.001
  ```

- **`joint_edit_markers`** - the RViz half of JOINT_EDIT. It publishes a
  column of clickable joint names beside the base and a rotation ring on the
  selected joint, as interactive markers on `/joint_edit_markers`. The
  shipped `view_arm.rviz` already has the display for them. Like
  `keyboard_teleop`, it is an input device only: it publishes `/joint_jog`
  and selection requests, and the limits, rates and mode all belong to
  `cartesian_teleop`. Launch with `joint_markers:=false` to leave it out;
  the keyboard still drives joint edit without it. Runs on wall time.

  The selection buttons are deliberately *not* on the joints. On the myCobot
  every joint origin sits inside its link housing, so a marker there is
  buried in the mesh and cannot be clicked, and joint1 and joint2 share one
  origin exactly. The ring does go on the joint, anchored in the joint's
  *parent* link so that dragging it never moves the ring itself.

  Parameters: `selector_origin` (default `[0.0, 0.14, 0.03]`, in
  `base_link`) is where the bottom of the column stands, and
  `selector_spacing` (default `0.035` m) is the gap between names. Move the
  column if a different arm or enclosure puts something in the way.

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

When rotating the EE isn't enough, **JOINT_EDIT** is the way out: `TAB`, pick
the joint the log names as blocking, and move it directly. `h` sends the
whole arm home. Either one also fixes the one-way orientation drift above.

Two other walls exist and are real, not solver artifacts (confirmed by a
bounded least-squares solve on the Jacobian that never touches the IK):
`-x` runs `joint3` into +2.5 (elbow folded), `-z` runs `joint2` into -1.57
(shoulder), and `+x` reaches a genuine elbow singularity with the arm nearly
straight (`joint3` -> 0.004, Jacobian condition number ~3947).
