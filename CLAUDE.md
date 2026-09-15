# Robot Arm Control — Project Overview

## Goal
ROS 2-based, modular robot-arm control system:
- Arm: scratch-built or prebuilt; ~5–7 DOF; joint servos/actuators + position feedback (architecture TBD)
- Target compute: likely Raspberry Pi
- Control stack should be hardware-agnostic/modular → easy later motor-driver/controller integration
- Dev/test first in simulation, then physical arm
- Input: modular teleop layer → keyboard now; joysticks/buttons/steering wheels/touch UI later

## Current Dev Setup
- Windows + WSL2
- Ubuntu 24.04
- ROS 2 Jazzy
- Workspace: `~/arm_ws`
- GitHub repo already set up

## Teleop — First Priority
Build/test the controller interface **before Gazebo**.

### Input abstraction
Keyboard should emulate future physical controls:
- `W/A/S/D` → joystick-like axes
- buttons → discrete actions (e.g. rotate L/R)
- future inputs: joysticks, buttons, steering wheels, touchscreen controls, etc.

**Requirement:** input device/interface must be swappable without changing downstream arm-control logic.

### Desired manual control
End-effector (EE) control in Cartesian space:
- Position: X/Y/Z = fwd/back, L/R, up/down
- Orientation: roll/pitch/yaw
- Actual available DOF may depend on final arm geometry.

Potential future simplification:
- Fewer simultaneous control axes / fewer physical controls
- Preset orientation modes, e.g.:
  - `GROUND_PARALLEL`: EE stays parallel to ground; yaw still allowed
  - `GROUND_PERP`: EE stays perpendicular to ground; yaw/spin still allowed

## Future: Assisted Control
Possible second control mode:

**Manual**
- Direct EE Cartesian control

**Assisted**
- Arm follows predefined/task-specific trajectories
- Joystick may control path progression/direction (speed vs. direction TBD)
- Buttons advance/trigger task steps
- Example task:
  1. Move to part
  2. Grasp
  3. Move to destination
  4. Release

Goal: reduce operator control complexity while retaining manual mode.

## Architecture Direction
Keep these concerns modular:
`Input → Teleop/Command Mapping → EE/Task Command → Motion/Control → Robot Interface`

Simulation should use the same command/control interfaces as the eventual physical robot.

Likely ROS 2 components/packages will be separated by responsibility; exact package split + supplementary packages (e.g. MoveIt Servo) TBD.

## Constraints / Preferences
- Python preferred over C++ where practical
- XML launch files
- Architecture should tolerate changing:
  - arm hardware/DOF
  - input devices
  - control mappings
  - manual vs. assisted behavior
  - simulation vs. physical robot

  ## Other
  - Let me know if there way you need me interact with gui test stuff...
  - Sometimes comments lie. Beware.
