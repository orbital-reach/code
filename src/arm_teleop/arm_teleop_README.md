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

**buttons[6]** (int, edge-triggered: 1 for one publish cycle per press):

| index | meaning                          |
|-------|-----------------------------------|
| 0     | orientation_lock_horizontal       |
| 1     | orientation_lock_vertical         |
| 2     | orientation_lock_free (clear lock)|
| 3     | mode_toggle (manual/assisted)     |
| 4     | next_step (assisted mode)         |
| 5     | grasp (assisted mode)             |

Buttons 0-5 aren't consumed by `cartesian_teleop` yet - they're reserved
for the orientation-lock and assisted-mode work described in `CLAUDE.md`
at the workspace root.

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
  unreachable target (past a joint limit or the workspace edge) is
  discarded - the arm holds rather than jumping or erroring. See the
  module docstring in `cartesian_teleop.py` for why this is preferred
  over MoveIt Servo (mainly CLAUDE.md's Python preference - Servo remains
  a viable fallback). Orientation-lock and assisted-mode buttons (indices
  0-5 above) are not yet consumed.

  Parameters:

  | name | default | meaning |
  |------|---------|---------|
  | `linear_scale` | `0.10` | m/s at full axis deflection |
  | `angular_scale` | `0.5` | rad/s at full axis deflection |
  | `closed_loop` | `false` | re-seed IK from measured `/joint_states` every tick instead of chaining our own commands. Leave `false` for mock hardware; set `true` for real servos, which lag behind what they were told |
  | `orientation_weight` | `0.01` | how hard IK holds orientation relative to position. KDL's default; lowering it trades wrist angle for position near a singularity, and is the hook the future `GROUND_PARALLEL` / `GROUND_PERP` modes will use |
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
