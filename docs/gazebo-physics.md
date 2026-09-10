# Gazebo physics: what is real and what is not

Notes from standing up `gz sim` (Harmonic) behind `gz_ros2_control`. Everything
here was measured on this workspace, not taken from documentation. Where a
number appears, the command that produced it is given.

## The short version

| Question | Answer |
|---|---|
| Does the arm hold itself up? | Yes, at any pose, regardless of effort limits |
| Can I read gravity load per joint? | **Yes** - `/joint_states` effort, exact to 4 dp |
| Will the arm sag if I undersize the servos? | **No.** gz ignores `<effort>` here |
| Can I watch it fall? | Yes - `gravity_drop.launch.xml` |
| Does the Gazebo GUI work on this machine? | Almost certainly not; use RViz |

## 1. `position` command interfaces are velocity commands underneath

`gz_ros2_control`'s `GazeboSimSystem::write()` does not hand Gazebo a position
target. For a `position` command interface it computes

```
target_vel = -position_proportional_gain * (current_pos - cmd_pos) * update_rate
```

and writes `JointVelocityCmd`. DART turns that into a **SERVO actuator**.

Consequences:

- The servo is a discrete first-order lag with time constant
  `T = 1 / (gain * update_rate)`. At the plugin default gain of 0.1 and our
  100 Hz controller manager that is **0.1 s**, roughly 10 mm of lag at a
  0.1 m/s jog. We set gain to **0.5** (T = 0.02 s). Above 1.0 it oscillates;
  above 2.0 it is unstable.
- `hold_joints` defaults to true, which commands zero velocity on unclaimed
  actuated joints. The arm therefore holds itself up even with **no controller
  loaded at all**.

## 2. `<effort>` limits are NOT enforced (measured)

This is the finding that changed the plan, and it contradicts the natural
reading of the SDF spec.

Run the sim with every joint's effort limit cut to a fifth:

```bash
ros2 launch arm_gazebo sim.launch.xml rviz:=false effort_scale:=0.2
```

The running model really does carry the reduced limits - confirmed by reading
`/robot_description` off the wire:

```
joint2 effort limit in RUNNING model = 1.6 N.m
joint3 effort limit in RUNNING model = 0.8 N.m
joint5 effort limit in RUNNING model = 0.2 N.m
```

And yet:

```
joint2  position 0.1000   effort -3.1159 N.m
```

joint2 delivered **3.1159 N.m against a stated 1.6 N.m ceiling** and held the
ready pose exactly. gz-physics does not push the SDF `<effort>` value into
DART's joint force limit for velocity-commanded joints.

**So do not size effort limits hoping to see droop, and do not read a
successfully-held pose as evidence that your servos are adequate.** The limits
are still worth maintaining - they document what the real arm must supply, and
the real hardware plugin will enforce them - but in simulation they are inert.

## 3. What *does* make gravity observable

### The effort state interface (use this)

Adding `<state_interface name="effort"/>` makes `joint_state_broadcaster`
publish the torque each joint actually carries. It is backed by DART's
transmitted joint wrench and it is accurate. At the `ready` pose, measured
against an independent analytic calculation (cross product of gravity about
each joint axis, summed over distal links):

| joint | analytic N.m | Gazebo N.m | delta |
|---|---|---|---|
| joint1 | 0.0000 | 0.0000 | 0.0000 |
| joint2 | 3.1159 | -3.1159 | 0.0000 |
| joint3 | 2.7733 | -2.7733 | 0.0000 |
| joint4 | 0.0000 | 0.0000 | 0.0000 |
| joint5 | 0.1314 | -0.1314 | 0.0000 |
| joint6 | 0.0000 | 0.0000 | 0.0000 |

Exact on all six. joint1/4/6 read zero because their axes are vertical and
gravity exerts no torque about a vertical axis.

**This is how you answer "are my servos big enough?"** - jog to the worst pose,
read the number, compare it to the datasheet. You do not get to watch it fail,
you get to measure what it would take.

Worst case for this arm, fully extended horizontal: **joint2 needs 6.36 N.m**
(~65 kg.cm). A 20 kg.cm hobby servo will not hold it.

### The free-fall drop test

```bash
ros2 launch arm_gazebo gravity_drop.launch.xml
```

`hold_joints:=false` plus only `joint_state_broadcaster` spawned leaves the
joints unclaimed and uncommanded, so DART holds them in FORCE mode with zero
force and the arm falls. Measured: from (0.100, 1.850, 0.850) it settles at
(0.4523, 2.2606, 0.4536) with `max|velocity| = 0.00000`.

Run this first against any change to masses or inertias. It depends on nothing
but gravity and the inertial properties.

Two gotchas:
- Spawning *no* controllers at all leaves you with no `/joint_states` and
  nothing to observe. Spawn `joint_state_broadcaster`; it claims only state
  interfaces.
- `JointVelocityCmd` is a persistent ECS component. Once created, DART keeps
  the joint in SERVO mode, so toggling `hold_joints` at runtime does not do
  what you expect. Restart the sim between modes.

## 4. Traps that cost real time

**A stale `ros2_control_node`.** A leftover mock-hardware bringup owns
`/controller_manager`, and the spawners silently talk to *it* instead of the one
inside Gazebo. Symptom: `Controller already loaded, skipping load_controller`
immediately followed by `Could not configure controller ... because no
controller with this name exists`. Check with:

```bash
ros2 node list | grep controller_manager    # must be exactly one
```

**Two spawner processes starve each other.** Running one spawner per controller
makes them hammer `/controller_manager/list_controllers` concurrently, and under
Gazebo's load one retries until it gives up. Use a single spawner with both
controller names - it also guarantees ordering.

**XML launch YAML-parses parameter values.** Two separate failures from this:
- `gz_server`'s `world_sdf_string` cannot carry an SDF document. The world is
  expanded at build time by CMake instead.
- `<param name="robot_description" value="..."/>` breaks if *any* URDF comment
  contains `": "`. Needs `type="str"`. This was a latent bug in
  `arm_bringup/control.launch.xml` too.

**`$(eval ...)` does not exist in ROS 2 XML launch.** It is a ROS 1 thing.

**Massless links are deleted, not warned about.** sdformat drops a link with no
`<inertial>` *and the joint attaching it*. `ee_mount` needed mass before it
could exist in the SDF at all, and `<collision>` before the arm's tip could
touch anything.

**Fixed joints get lumped by default.** Without
`<preserveFixedJoint>true</preserveFixedJoint>`, `ee_mount` is merged into
`link6` under a `_fixed_joint_lump__` name and the frame disappears from
Gazebo - though `robot_state_publisher` still publishes it, so ROS-side TF
looks fine and hides the discrepancy.

## 5. Rendering on this machine

`/dev/dxg` exists and `nvidia-smi` sees an RTX 3050 Ti, but **`/dev/dri` does
not exist**, so GL falls back to llvmpipe. Ogre2 on llvmpipe is the documented
gz-sim black-screen/crash path under WSLg.

The stack is therefore headless by construction:
- `<gz_server>` is a server-only node and never creates a render window.
- `arm_world.sdf.xacro` deliberately omits `gz-sim-sensors-system`, which would
  initialise Ogre2. Adding a camera or lidar later means solving rendering
  first.
- RViz is the viewport. It uses Ogre 1.x via `rviz_ogre_vendor` and works.

Physics is identical either way.

## 6. Still open

- **Visible droop under load** would need the `effort` command interface plus a
  PID controller. That changes the control path away from the position
  interface the real arm will use, so it has not been done.
- **Contact sensors on `<static>` links** are wired into the world but not yet
  confirmed to report. If they do not, drop `<static>` and weld the enclosure to
  the world with a fixed joint instead.
(Teleop under physics is no longer open - see below.)

## 7. Teleop under physics: verified

Driven by publishing `/joy` directly (`sim_teleop.launch.xml keyboard:=false`),
holding +X against the enclosure wall:

```
start EE: (0.3219, 0.0000, 0.1915)
  t =  5 s   EE x = 0.4158
  t = 10 s   EE x = 0.4500
  t = 15 s   EE x = 0.4500
  t = 20 s   EE x = 0.4500
```

The arm stops at **exactly** `ee_bounds_max[0] = 0.45`, which is
`interior_max (0.50) - ee_margin (0.05)`, and holds there under continuous
input with no drift in y or z. `_candidate_target` clamps the target rather
than the solution, so there is no wind-up: releasing the key and jogging back
resumes immediately.

**Zero `holding: no reachable step ...` warnings** over the whole run. That
message would mean arm lag exceeded `MAX_JOINT_STEP` (0.04 rad) and would be
misreported as a kinematic singularity; `position_proportional_gain: 0.5`
keeps lag well under it. If you lower the gain, expect this warning.

Note the apparent speed: 0.094 m of travel in 5 wall-seconds looks like
0.019 m/s against a configured 0.10 m/s. That is correct - `linear_scale` is
metres per SIMULATED second, and this machine runs the sim well below real
time. Check the RTF before concluding teleop is slow.
