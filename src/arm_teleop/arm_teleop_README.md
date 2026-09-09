# arm_teleop

Input-device drivers and (soon) the mode-aware mapper that turns them into
arm motion commands. See `ARCHITECTURE.md` at the workspace root for the
full picture; this file documents the one contract every input device in
this package must agree on.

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

Buttons 3-5 aren't consumed by anything yet - they're reserved for the
assisted-mode work described in `ARCHITECTURE.md`.

## Why keyboard mapping is hardcoded, not YAML

For a real joystick, the raw axis/button order comes from the hardware
and its driver, not from us - a YAML remap layer earns its keep there.
For the keyboard driver, we own the whole mapping, so it lives directly
in `keyboard_teleop.py` as a plain dict. If a second keyboard layout or
config-driven remap becomes genuinely useful later, promote it to YAML
then - not preemptively.

## Nodes

- **`keyboard_teleop`** - reads keyboard state via `pynput`, publishes
  `/joy` per the contract above. Listens globally (not just when its
  terminal has focus) - press Esc or Ctrl+C to stop.
- **`teleop_mapper`** *(not yet implemented)* - will subscribe `/joy`,
  apply orientation-lock/mode state, and publish `geometry_msgs/TwistStamped`
  to MoveIt Servo's input topic.
