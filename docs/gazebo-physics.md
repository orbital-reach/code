# Gazebo physics: what is real and what is not

> STATUS: EMPIRICAL — measured on the WSL2 dev machine, September 2026. Numbers
> here do not transfer to the Pi; take new ones there.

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
| Can I stream position commands at full speed? | **No.** Past ~0.08 rad of lag a joint runs on past its command - see section 4 |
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

**Orphaned nodes poison the clock.** The worst one so far, and the one that
looks least like what it is. Symptoms: the RViz robot model **blinks between OK
and Error**, **jumps between poses** instead of moving, and the whole stack
feels laggy. It looks like a TF bug, a URDF bug, or a teleop bug. It is none of
those - it is leftover processes.

`ros2 launch` does not reliably reap its tree. Kill the launcher and the
grandchildren can be reparented to init and survive. A surviving
`ros_gz_bridge` is not idle: gz-transport discovery is by topic name and is
**not scoped to a launch**, so it re-attaches to the *next* `gzserver` and
republishes gz `/clock` into ROS `/clock` alongside the new bridge. Do this a
few times and you have ten publishers on `/clock`, each with its own scheduling
jitter, so ROS time steps backwards constantly. Measured on one such session:

```
$ ros2 topic info /clock
Publisher count: 10          <-- must be 1
$ ros2 node list | sort | uniq -c
     10 /gz_clock_bridge     <-- 9 orphans, up to 81 min old
      3 /enclosure_markers
```

RViz reacts to every backward step by resetting itself and clearing its TF
buffer, which empties every transform and drops RobotModel to Error until the
next `/tf` arrives:

```
436,858  "Detected jump back in time"  in 871 s  ==  ~500 log lines/s
218,439  "[rviz2]: Resetting RViz."              ==  ~250 resets/s
218,453  "[tf2_buffer]: Clearing TF buffer."
```

Those were the *only* WARN/ERROR lines in a 49 MB `launch.log`. The orphans also
cost ~430% CPU between them and forced `gzserver` to fan a 1 kHz clock out to
ten subscribers: **clearing them took RTF from ~0.25 back to ~0.95.**

Diagnosis is one command, and it is worth reaching for early:

```bash
ros2 topic info /clock                  # Publisher count MUST be 1
ros2 node list | sort | uniq -d         # MUST be empty
grep -c 'jump back in time' ~/.ros/log/latest/launch.log   # MUST NOT climb
```

The fix is `scripts/run_sim.sh`, which runs the launch in its own process group
and reaps the group on exit, and refuses to start when publishers are already
on the graph. Use it instead of bare `ros2 launch` for anything backgrounded.
`scripts/kill_sim.sh` clears an existing mess. Note that the `ros2` daemon
caches the node graph and will report dead nodes for a while after they die -
`kill_sim.sh` restarts it so the checks above tell the truth immediately.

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

**A joint at its velocity cap stops obeying position commands.** This is
what "the arm moves on its own" turned out to be in the first joint-edit user
test. Section 1's velocity setpoint is `gain x error x rate`, and the joint is
clamped at its URDF `<limit velocity>` (asked for 3.3 rad/s, the myCobot does
1.000). Once the error passes `v_limit / (gain x rate)` (0.08 rad at 0.125 and
100 Hz), the setpoint exceeds the cap. A joint pinned there with gravity
helping it then **ignores a stopped command**. Measured with the trajectory
controller's own `controller_state` reference and output both holding 1.2 rad:
joint3 ran on at exactly 1.00 rad/s to past 2.0 before swinging back. It is
all-or-nothing. Streaming joint3 through vertical with the wrist folded gave
overshoot 0.000 rad at 0.058 rad of lag and 1.079 rad at 0.108.

The lag comes mostly from how the command is streamed, not from the plant. Every
new trajectory point is interpolated from the *measured* state, so the
horizon sets the lag. At 0.8 rad/s: 0.090 rad with a 20 ms horizon, 0.178 at
40 ms, 0.322 at 100 ms. `cartesian_teleop` therefore streams one-tick-out
points and caps joint speed at 60% of the URDF limit (`JOINT_SPEED_HEADROOM`),
which puts the lag at an estimated ~0.066 rad (0.058 measured at 0.5 rad/s). Anything else that streams positions into
this sim must keep `speed x ~0.11 s` under 0.08 rad too, or it will see the
same runaways. This does not contradict section 2: the arm still holds itself
up at rest. What fails is braking from the velocity cap.

**Fixed joints get lumped by default.** Without
`<preserveFixedJoint>true</preserveFixedJoint>`, `ee_mount` is merged into
`link6` under a `_fixed_joint_lump__` name and the frame disappears from
Gazebo - though `robot_state_publisher` still publishes it, so ROS-side TF
looks fine and hides the discrepancy.

**Gazebo loaded no mesh at all, and nothing looked wrong.** Found 2026-09-16 when
the wrist camera became the first thing ever to look at Gazebo's own picture:
every arm link and gripper part logged `Unable to find file
[model://arm_description/meshes/...]` at startup, and had since the meshes
existed. Invisible for the same reason the lumping trap above is: physics uses
the box collisions, `gz_server` is headless, and RViz resolves `package://`
itself, so the arm moved correctly and looked right everywhere anyone was
looking. Cause and one-line fix (a `gazebo_ros` export in
`arm_description/package.xml`) are in `docs/wrist-camera.md` section 3b. **The
check:** `grep -c "Unable to find file"` on the sim log must be 0.

**Controller activation can lose a race with the renderer.** With a camera
fitted, the sensors system builds the render scene on Gazebo's update loop at
startup, the same loop the in-process controller_manager switches controllers
on. Activation measured 4.85 s against the spawner's 5.00 s default, and
failed 1 launch in 3 - an arm that looks fine and ignores every key. The
spawners now wait 30 s; see `docs/wrist-camera.md` section 3c.

## 5. Rendering on this machine

**RViz really is software-rendering, but not for the reason first recorded
here.** The earlier version of this section said GL falls back to llvmpipe
*because* `/dev/dri` does not exist. The conclusion is right; the reasoning is
not, and it matters, because it made GPU acceleration look impossible when it
is merely untested.

What is actually true here:

| | |
|---|---|
| `/dev/dri` | absent - but WSLg does not use it |
| `/dev/dxg` | **present** - this is WSLg's GPU path |
| `/usr/lib/wsl/lib/libd3d12.so` | **present** (and `/usr/lib/wsl/lib` is on the ld path) |
| `/usr/lib/x86_64-linux-gnu/dri/d3d12_dri.so` | **present** (Mesa 25.2.8) |
| What RViz loaded | **llvmpipe** |

Measured against the running process rather than inferred:

```bash
grep -c libLLVM  /proc/$(pgrep -x rviz2)/maps   # > 0  -> llvmpipe
grep -c libd3d12 /proc/$(pgrep -x rviz2)/maps   # 0    -> GPU path unused
```

Every piece needed for Mesa's d3d12 Gallium driver is installed and simply is
not being selected. **Forcing it was tried, and it does not work here:**

| attempt | result |
|---|---|
| `GALLIUM_DRIVER=d3d12 rviz2` | **segfaults** on startup |
| `MESA_LOADER_DRIVER_OVERRIDE=d3d12 rviz2` | starts, reports `OpenGl version: 4.5`, but `libd3d12` is **not** mapped and `libLLVM` still is - the override is silently ignored and it is still llvmpipe |

So RViz stays on llvmpipe, at roughly 150-160% of a core, and neither variable
belongs in `run_sim.sh`. That is a real cost but a survivable one; if it ever
needs solving, the lead is the Mesa/WSLg d3d12 GLX path, not the ROS side.

Note how the second attempt fails: it *looks* like it worked. It starts, it
renders, it prints a plausible GL version. Only `/proc/<pid>/maps` shows it
silently fell back. **Do not record "it works" here without that evidence.**

**Superseded in part, 2026-09-15: the world now loads the sensors system.** The
wrist camera needed it, and the driver question was reopened - see
`docs/wrist-camera.md` section 3 for the measurement. Short version: forcing
d3d12 through an **EGL surfaceless** context does work and reaches the discrete
GPU at GL 4.6. That does not contradict the RViz result above, which is a
**GLX** path; both are true. So the override is scoped to the `gz_server`
process alone, inside a `<group>` in `sim.launch.xml`, behind
`gpu_render:=true`, and **off by default** precisely because of the segfault
recorded above. It still must not go in `run_sim.sh`.

Ogre2 on llvmpipe remains the documented gz-sim black-screen/crash path under
WSLg, which is why the camera is deliberately small (320x240 at 10 Hz) - the
software path has to stay usable.

The stack is otherwise headless by construction:
- `<gz_server>` is a server-only node and never creates a render window.
- `arm_world.sdf.xacro` loads `gz-sim-sensors-system` (it did not until the
  camera existed; the comment there records why that changed).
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

**Zero `holding: no reachable step ...` warnings** over the whole run.

*Superseded — the reasoning here was right about the symptom and wrong about
the cause.* This used to read "lowering the gain will produce this warning,
because arm lag exceeds `MAX_JOINT_STEP`". That was true, and it was a bug in
`cartesian_teleop`, not a property of the plant: the per-tick step ceiling was
measured against the MEASURED joint state under `closed_loop`, so plant lag
counted against the command's own velocity budget. The ceiling is now measured
against `q_cmd` (see `_ik_seed`), and the ceiling itself is derived per joint
from the URDF rather than being a flat 0.04 rad.

Re-verified after that change on a deliberately slow plant —
`position_proportional_gain: 0.125`, an 80 ms time constant chosen to model the
myCobot 280 — with `closed_loop:=true`: a 6 s +x jog tracked the commanded line
with y and z unchanged to 4 decimal places, clamped exactly on the bound, and
logged **zero** warnings of any kind. Lowering the gain no longer produces this
warning, which is why a slow plant is now the sim default.

Note the apparent speed: 0.094 m of travel in 5 wall-seconds looks like
0.019 m/s against a configured 0.10 m/s. That is correct - `linear_scale` is
metres per SIMULATED second. Check the RTF before concluding teleop is slow.

**That run was measured with the orphan clock storm of section 4 in progress**,
which is why it showed RTF ~0.25. Cleaned up, the same machine holds **RTF
~0.95**, so the discrepancy above should now be far smaller. Re-measure rather
than trusting either number:

```bash
# sim-seconds elapsed per wall-second
ros2 topic echo /clock | ...   # compare first and last stamp over a known window
```
