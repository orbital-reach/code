# arm_teleop

Input-device drivers and the mode-aware mapper that turns them into arm
motion commands. This file documents the one contract every input device
in this package must agree on.

## The `/joy` contract

Every input driver node (keyboard now, joystick/wheel/touchscreen later)
publishes `sensor_msgs/Joy` on `/joy` using this fixed layout, regardless
of the physical device behind it. Nothing downstream of this topic knows
or cares which device produced a given message.

**axes[10]** (float, roughly -1.0 to 1.0). The second column is what the
axis means in `CARTESIAN`; the third is what the same axis means in `HEAD`,
where the basis swivels with the tool:

| index | CARTESIAN | HEAD | keyboard |
|-------|-----------|------|----------|
| 0     | linear_x  (forward + / back -) | translate along control **forward** | `w` `s` |
| 1     | linear_y  (left + / right -)   | translate along control **left**    | `a` `d` |
| 2     | linear_z  (up + / down -)      | translate along control **up**      | `q` `e` |
| 3     | angular_x (roll)               | **gripper spin** (direct joint jog) | `u` `o` |
| 4     | angular_y (pitch)              | **tilt** about the frame's left     | `i` `k` |
| 5     | angular_z (yaw)                | **yaw** about the frame's up        | `j` `l` |
| 6     | *(unused)* | **turn** the head - direct jog on the base swivel | `←` `→` |
| 7     | *(unused)* | **nod** the head - direct jog on the wrist pitch  | `↑` `↓` |
| 8     | *(unused)* | **swing** the head - direct jog on the wrist yaw  | `,` `.` |
| 9     | **gripper** - open (+) / close (-) while held, every mode (`gripper_teleop`) | same | `r` `v` |

**buttons[19]** (int, edge-triggered: 1 for one publish cycle per press):

| index | meaning                          | keyboard |
|-------|-----------------------------------|----------|
| 0     | heading_lock_horizontal (Stay upright: held parallel to the ground) | `1` |
| 1     | heading_lock_down (Point down: held facing the ground)              | `2` |
| 2     | heading_lock_free (Free aim: release it)    | `0`      |
| 3     | mode_toggle (manual/assisted)     | `3`      |
| 4     | next_step (assisted mode)         | `4`      |
| 5     | grasp (assisted mode)             | `5`      |
| 6     | **halt** (latching stop/resume)   | `SPACE`  |
| 7     | joint_edit_toggle (CARTESIAN <-> JOINT_EDIT) | `TAB` |
| 8     | joint_prev (select previous joint)| `[`      |
| 9     | joint_next (select next joint)    | `]`      |
| 10    | go_home (press again to cancel)   | `h`      |
| 11    | head_mode_toggle (CARTESIAN <-> HEAD) | `m`  |
| 12    | gravity_lock (level the control frame; keyboard only since 2026-10-15) | `g` |
| 13    | enclosure (workspace limits on/off) | `b` |
| 14    | **gripper_toggle** (open fully / close fully; `gripper_teleop`) | `f` |
| 15    | speed_slow                        | `7`      |
| 16    | speed_normal (every start is normal) | `8`   |
| 17    | speed_fast                        | `9`      |
| 18    | park (the tool to rest, then HOME, then the slow line into `park_positions`; press again to cancel) | `p` |
| 19    | speed_fastest (one past Fast, 2026-10-28) | `-` |
| 20    | assist_prev (assisted mode's previous waypoint, D-053) | - |
| 21    | assist_next (assisted mode's next waypoint, D-053) | - |
| 22    | lidar_scan (the lidar's automatic scan, `SCAN`; press again to stop. Only with the lidar fitted, D-054) | - |
| 23    | assist_look (assisted mode's LOOK AROUND, for a thing only a fixed camera has seen, D-075) | - |

Halt latches: press once to stop, again to resume. It stops **every** mode,
HOME included. It is not a hold-to-run deadman - that is the safer pattern
for a real pendant, but on a keyboard it would mean holding a key through
every second of every jog, and an operator who tapes that key down is worse
than no deadman at all.

**Speed** is one button per level, so a press says which level it wants.
It scales every way `cartesian_teleop` moves the arm at once - the stick
scales and the per-joint ceiling that HOME, ring drags and the IK ladder step
by - so Slow is slower and Fast is faster in every mode and every direction.
Normal is the speed the operator chose on 2026-10-01, unchanged. Fast is the
whole ceiling, 0.6 of what the myCobot's slowest joint was timed at on
2026-10-07 (17.2 deg/s per joint). Fastest, added 2026-10-28 on button 19
(key `-`), is 1.2x Fast, 20.6 deg/s, just under `mycobot_bridge`'s 21 deg/s
slew ceiling. `SPEED_SHARES` in `cartesian_teleop.py` has the reasoning and
the measurements.

Buttons 0-2 were reserved for the orientation-lock work described in
`CLAUDE.md` and are now claimed by it, on exactly the indices and keys they
were reserved on - which is the point of reserving them. Buttons 3-5 stay
reserved for the assisted-mode work. Button 3 in particular is the future
manual/assisted switch, a different kind of "mode" from JOINT_EDIT and
HEAD, which is why both of those got new indices instead of reusing it.

Buttons 7-17 were **appended**, and that is backward-compatible: every read
is bounds-checked, so a device that only sends the original seven reports
"not pressed" for the rest. A new driver may send as few buttons as it
likes. It must not reorder them.

Button 14 and axis 9 are the gripper's, and are read by a **different node**,
`gripper_teleop`, from the same `/joy` message - see "The gripper" below.
Two consumers of one contract is why `test_keyboard_contract.py` checks that
no index is claimed by both. The gripper did not take button 5 ("grasp"):
that stays reserved for the assisted-mode sequencer's grasp *step*, the same
reasoning that kept JOINT_EDIT and HEAD off button 3.

In JOINT_EDIT, **axis 0** (`w`/`s`) jogs the selected joint instead of
moving the end effector forward and back. Reusing an axis rather than
claiming a new one is the rule wherever a mode can manage it: a mode
changes what the sticks *mean*, not how many there are.

**HEAD is where that rule ran out, and axes 6-8 were appended.** It is
worth being straight about why rather than pretending otherwise. HEAD needs
three translations, three orientation controls *and* three aim controls
live simultaneously, because aiming the head is a separate act from moving
it and an operator lining up a grasp wants both under their hands at once.
Nothing legitimate was left to overload. Axes append under the same
bounds-checked rule as buttons, so a six-axis device keeps working
untouched and simply never asks the head to turn.

A real two-stick gamepad has eight axes (two sticks, two triggers, a hat),
and the contract now has ten, so at least two pairs will have to land on a
shift layer when a physical controller arrives. The gripper hold (axis 9) is
the natural fit for the triggers, which is why it is an axis at all.
Recorded here now rather than discovered at integration.

**The gamepad arrived on 2026-10-12** (D-027, `docs/gamepad.md`), a Logitech
F310 on the station host. It does not publish `/joy`. It drives the
station's on-screen panel, which stays the one publisher, and its layout is
the station's (`arm_station/resources/gamepads/f310.yaml`), not this
package's. The prediction above held, with one change. The shift layer is
there: in HEAD the left stick aims, with LT it moves, and with RT it tilts
and turns. But the triggers became the layer selectors, so the gripper hold
went on the bumpers, held to open or close.

Both `/joy` and `/joint_states` are published and subscribed **best-effort**
with a shallow queue. Reliable QoS is wrong for teleop: over a lossy link it
retransmits, so a dropped command arrives late rather than not at all, and
the arm acts on stale input. For both topics only the newest sample matters.

## Modes: CARTESIAN, HEAD, JOINT_EDIT, HOME

`cartesian_teleop` runs one of these modes at a time (PARK, ASSIST and SCAN
came later than the heading says):

| mode | what drives the arm | IK? |
|---|---|---|
| `CARTESIAN` | axes 0-5 move the end effector along **fixed base axes** (the default) | yes |
| `HEAD` | axes 0-5 move it along the axes of a frame that **swivels with the tool**, and axes 6-8 aim that tool | translation yes, aiming **no** |
| `JOINT_EDIT` | one selected joint at a time, from `w`/`s` or an RViz ring | **no** |
| `HOME` | the arm goes back to the home pose by a path that stays inside the enclosure, then returns to whichever driving mode you came from | no |
| `SCAN` | the lidar's automatic scan (D-054, button 22): HOME's planner takes the arm to joints 2-4 at +30, -60, +30 deg (joint 5's axis vertical, the lidar's slice on edge), then joint 5 goes -120 to +120 deg by 4, settling and holding still 1 s at each stop, and back to 0. Joint 1 stays put; joint 6 too, unless a stop is refused there, when SCAN first turns it to the nearest angle, by 5 deg, where every stop is clear, and turns it back after (2026-12-04). Every press is answered on `/arm_teleop/scan_result`. Every stop is checked against the body guard before anything moves; the planner's rule guards each step. Halt pauses it; the button again, or TAB, stops it. Only with the lidar fitted (`end_effector` lidar). `_tick_scan` | no |

## HEAD mode

Press `m`. In `CARTESIAN`, `w` means "+x in the world" however the gripper
is pointing. In `HEAD`, link6 is treated as a head: the direction it looks
defines a **control frame**, and `w` means forward *from where the tool is
pointing*. At the myCobot's home pose the tool looks 56 deg below
horizontal, so those two are 56 deg apart and the difference is obvious.
(It was 52 deg before the gripper moved home. Several measurements in this
section were taken from that earlier pose, with the tip at `ee_mount`, and
say so.)

**With the wrist camera fitted, the translation keys follow its picture**
(since 2026-09-30): right is right in the camera image, up is up in it, and
forward is along its line of sight. So when the head spins (joint6) and the
picture rolls, the directions roll with it. Without a camera
(`camera_mount:=none`), or with the gravity lock or Stay upright on, they
come from the heading as described below. Tilt and yaw turn about the same
camera frame's left and up, so they pitch and pan the camera in its own
picture - except while a heading lock is on: then there is no tilt, and yaw
turns about world vertical, the one axis that cannot tip the head off the
lock (2026-10-15; it used the heading-derived frame, whose up is horizontal
when the head faces down, so under Point down it tipped the head). The camera frame comes from the
`camera_frame` parameter (default `wrist_optical_frame`), and its rotation
from the tip is read from the URDF once, at startup. The camera sits rolled
180 deg from `tcp` with the gripper fitted and 0 deg without it, which is
why the tip's own x/y cannot stand in for it.

The frame is drawn in RViz as a three-arrow triad at the end effector -
red forward, green left, blue up - with a text label saying which mode is
live and what is locked. **The arrows show the current mode's own move
directions** (since 2026-09-30): base_link's fixed axes in CARTESIAN, this
frame in HEAD, and nothing in JOINT_EDIT and HOME, which have no move
controls. It used to show the HEAD frame in every mode so you could see
where forward would point before switching, which meant that in CARTESIAN
the arrows disagreed with the keys. The `control_frame` TF is still
broadcast in every mode.

### Aiming is not IK, on purpose

The arrow keys and `,`/`.` jog the base swivel, the wrist pitch and the
wrist yaw **directly**, with no IK in the loop. That is the requirement,
not a shortcut: holding the EE orientation is precisely what the operator
is asking to stop doing when they reach for these keys. Run through IK
with orientation held, the solver would dutifully counter-rotate the wrist
to preserve the very attitude the aim was trying to change, and the head
would appear not to turn at all.

Measured on the myCobot 280 over 4000 random in-limit poses, which is how
these three joints were chosen:

| joint | role | measurement |
|---|---|---|
| `joint1` | **turn** | pure azimuth; heading elevation never changes |
| `joint4` | **nod** | its axis is horizontal at every pose, `max abs(axis . worldZ) = 3.7e-06` |
| `joint5` | **swing** | always perpendicular to the heading, so it turns the head 1:1 - but *which way* depends on the pose (sideways at home) |
| `joint6` | **gripper spin** | pure spin about the heading, `max abs(axis x heading) = 0.0`, and `ee_mount` moves **0.0 mm** (the `tcp` is a different matter - see "The gripper") |

`joint5` is a neck joint, but it is the "shake", not the "nod". `joint4` is
the nod. And because `joint6` spins about the heading for free, the "rotate
the gripper, don't roll it" control is wired straight onto that joint
rather than asked of IK.

Aiming **pre-empts** translation within a tick: a joint jog and an IK solve
would both be writing `q_cmd`, and the per-joint step ceiling is measured
against `q_cmd`, so a joint carrying both could exceed its velocity limit
without either half noticing. The visible consequence is that holding `w`
while tapping an arrow key stutters the translation. If that grates, the
fix is a shared step budget, not dropping the guard.

### Gravity lock (`g`) is not a heading lock

Two different things wear the word "lock" and conflating them is the
likeliest way to misread this mode:

- **gravity lock** (`g`) changes only how the translation keys are *read*.
  Off (the default), the keys follow the wrist camera's picture, or with
  no camera, forward is exactly where the head looks, tilt included, so
  forward loses height when the head is looking down. On, forward is the
  heading flattened to horizontal and up/down is true world up/down. **The tool does not move when you press it** - only the lens.
  It was the station's "Stay upright" switch until 2026-10-15, and looked
  broken there for exactly that reason, and because nothing lit it. It is
  the keyboard's alone now.
- **heading lock** (`1` Stay upright, `2` Point down, released with `0`
  Free aim) constrains the arm's actual commanded orientation: `1` holds
  the heading parallel to the ground, `2` holds it facing the ground. On
  the station the three are one three-way switch, and Stay upright is what
  the old switch's name promised: it holds the head level AND reads the
  keys levelled, as the gravity lock does.

### Taking a lock is a joint move, not an IK solve

Pressing `1` or `2` solves once for the **nod and swing angles** that put
the heading at that elevation, then walks the two joints there - hands off
for a second or so - and holds it with IK from then on. The EE moves while
it does (92 mm for ground-facing, 165 mm for level, measured at `ee_mount`
from the pre-gripper home; the `tcp` sits ~34 mm further out, so expect
a little more); that is the cost of re-aiming a head that is attached to an
arm.

That acquisition is deliberately not an IK problem, and the first version
getting it wrong is instructive. Asking IK to rotate the tool while holding
the EE position **exactly** pins the parallel-pitch joint: the
ground-parallel lock at the home pose walked `joint4` into its +2.88 stop
and stalled ~14 deg short of level, with the ladder bisecting to a step so
small the arm would have taken minutes to arrive. Driving the aim joints has
no IK to fail. Measured, both locks now come out under 0.9 rad on either
joint and arrive in 1-2 s.

One joint is not enough, either: the nod's axis is not perpendicular to the
heading in general, so it sweeps a small circle. From the pre-gripper home
pose that circle bottoms out at **-84 deg**, and a nod-only acquisition of the
ground-facing lock runs to the joint stop without ever reaching -90.

`aim_joints_for_lock` is **Newton on elevation with a minimum-norm step**,
over an escalating ladder of joint groups. The first implementation searched
a grid instead and was bad at both of its jobs: 423 ms per press - twenty
control ticks, inside the `/joy` callback - and it still found no solution
for the level lock from 38 of 60 sampled poses, which is exactly the
"sometimes I have to move the arm first" that got reported. That was never a
reachability limit: Newton solves 400 of 400 of the same poses with the same
two joints, in 1.3 ms.

Minimum-norm is what keeps the move small without searching for the smallest
one - the step spreads across the allowed joints in proportion to how much
each actually changes elevation, so the wrist does nearly all the work. The
ladder widens toward the base only when the wrist genuinely cannot get
there, which over 400 poses was 11 times out of 400.

**When the wrist's walk would meet a wall, the whole arm takes the lock**
(2026-10-15, `_plan_lock`). All of the above was measured on the bare arm
with walls that never bind. With the flexible gripper in the station's
enclosure, levelling the head on the wrist swings the gripper into a wall
from both places Stay upright is first pressed: a finger 12.8 mm through
the ceiling from the screen arm's start pose (the walk stopped at -3.5 deg
and let go), and through the +x wall from the real arm's HOME, which points
the head straight down, after 4 deg. So Stay upright was refused from HOME
on both, after moving, and it read as the button not working.

Now the walk's whole path is checked against the box before anything moves
(HOME's rule: never further outside than where it started). If the wrist's
is blocked, IK finds a whole-arm pose for the head with the tool tip
settling nearby, nearest first (`LOCK_TIP_SHIFTS`, up to 16 cm along the
heading and up or down), free to turn about world vertical so the compass
direction goes wherever the arm reaches easiest, seeded from where the arm
is, the wrist-only goal and HOME. A goal that keeps the base still wins over
one that turns it. If nothing is clear, the lock is refused and **nothing
moves**. Turning the head about its own tip, the obvious first try, wants
`joint4` past its stop (3.85 rad of 2.61) from the real HOME.

This is a bigger automatic move than a wrist turn. Measured by FK on
2026-10-15, Stay upright pressed at HOME moves the tool tip:

| From | Tip moves | Base turns | Largest joint move | Planning |
|---|---|---|---|---|
| the screen arm's start pose | 15.8 cm back, 8.0 cm up | 2 deg | 1.23 rad | 45 ms |
| the real arm's HOME | 12.0 cm back, 12.0 cm up | 27 deg (no clear pose kept it still) | 2.51 rad | 87 ms |

Point down from either stays on the wrist. It walks at the joints' ceiling,
like HOME, along a path checked against the walls. **Not yet run on the
real arm.** The slowest press found planned for 117 ms in the `/joy`
callback (the real arm, switching from Stay upright to Point down), against
the grid's 423 ms above.

### While a lock is held

**A lock holds until another is chosen** (user, 2026-10-15). Nothing the
operator pushes tips the head off it:

- **Nod, swivel and tilt do nothing**, the three controls that change
  elevation. No point is even sent.
- **Turn, gripper spin and the translation keys** stay live, and **yaw**
  turns about world vertical: under Stay upright it pans the level head,
  under Point down it spins the gripper where it is.
- **Under Stay upright the translation keys are levelled**, as the gravity
  lock levels them: up is world up even with the gripper spun. Point down
  keeps the camera's picture, which looking at the floor slides the gripper
  across it like a claw machine (the user's choice).
- **At the edge of reach the arm stops** rather than tip the head more than
  `LOCK_HOLD_TOL` (1 deg) off the lock. Every IK rung is held to it, the
  exact one included, because `_solve`'s joint-limit clamp bends its answer
  too: with `joint4` on its stop, Stay upright driven down crept 0.03 deg a
  tick to 15.7 deg before that. Let go there, and the trim back onto the
  lock stops after one idle tick that gets no closer, rather than sending a
  point every tick.
- It lets go by itself only when the pose cannot take it, and **when the arm
  leaves HEAD**: HOME, PARK and JOINT_EDIT all move the head on purpose, so
  coming back is Free aim. A lock asked for outside HEAD is refused, not
  remembered.

**Superseded 2026-10-15:** "**Nod or swivel releases the lock.** Both mean
'point the head somewhere else', and elevation is the one thing a lock
holds, so the intent is honoured rather than refused or reinterpreted." On
the gamepad the nod is the Aim stick, so a lock rarely outlived its first
push: the station's log that day has one taken and released 4 s later.

Refusing nod and swivel was the very first design, and made both controls
look like they did not exist - which is exactly how they were reported.
What is different now is a Free aim on every input, the gamepad's X
included, and a lit button saying a lock is on. Quietly routing the swivel
into the IK yaw instead kept elevation, but made `,` and `.` do precisely
what `j` and `l` already do, which is not a swivel at all. **The aim
controls are direct joint jogs and the end effector is allowed to move when
you use them** - that is the whole difference between them and the IK
orientation keys.

### Turning the enclosure off (`b`)

`b` releases the workspace limits entirely - both the end-effector box and
the whole-body limits - so the arm has its full reach. Measured on the
myCobot in the shipped ±0.3 m enclosure: horizontal reach goes from 288 mm
to 330 mm. Press `b` again to put the guard back, and the RViz label says
`ENCLOSURE OFF` the whole time it is off.

Both boxes go together on purpose. The EE box is what actually caps reach,
but leaving the body box on would still hold every link 20 mm off the floor
and inside the wall planes, so half a release is not the "extend the arm
fully" this exists for.

The walls in RViz **ghost out** while the guard is off, so "bounds off" is
visible rather than something you have to remember. That matters more than
it sounds: with the walls still drawn solid, the arm stops a few centimetres
further out for a completely unrelated reason - it has run out of reach -
and it reads as the toggle not having worked.

**`b` alone does NOT give you the arm's full reach in the sim.** The Gazebo
walls are real collision geometry with contact sensors. `b` switches off the
*soft* limit, which stops the teleop guard binding first - and the arm then
drives into a solid wall instead, a few centimetres further out. Unchecking
the marker display in RViz does even less: that only hides the drawing.

For the full reach, launch without the enclosure at all:

```bash
scripts/run_sim.sh enclosure:=false
```

That selects a world built with no walls (`arm_world_open.sdf`, generated
next to the walled one at build time), skips the wall markers, and starts
the teleop guard off to match. `b` still toggles the soft limit at runtime
within whichever world you launched.

### What stops the arm when it is not a wall

Two of the low-level rejection messages are true but misleading on their
own, and both mean "the end of the workspace":

- `IK did not converge (near-singular pose)`
- `<joint> would exceed its velocity limit this tick`

At the edge of reach a millimetre of tool motion costs an unbounded amount
of joint motion, so these are what running out of arm looks like from
inside the solver. The message now appends how far the tool is from the
base axis, and says explicitly when the enclosure guard is off, so the two
causes cannot be confused.

There is also a gap worth knowing about between what is drawn and what
binds: the enclosure markers show the **interior** (the shipped one is
+/-0.30 m), while `body_bounds` is +/-0.28 and `ee_bounds` +/-0.25. Those
insets are `body_margin` and `ee_margin` in `enclosure.yaml`. So the arm
always stops 20-50 mm short of the wall you can see, by design.

### One measured caution

**Locks cost reach, and are for ergonomics rather than workspace.** Pinning
EE pitch to a preset only moves the wall described below - measured summed
jog range 1.966 m for a ground-parallel pin and 1.624 m for
ground-perpendicular, against 2.597 m for unpinned. What buys reach is
*relaxing* an orientation axis, not pinning it to a different value.

### Going somewhere and coming back

`TAB` into JOINT_EDIT or `h` to go HOME from HEAD mode, and you come back to
**HEAD**. Both used to hard-code a return to CARTESIAN however you got
there, so the arm came home and then silently drove along base axes. A
heading lock does not come back with you: leaving HEAD releases it
(2026-10-15).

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
- **`h`** sends the arm home from any mode. Press it again to cancel. It
  goes up first, so as not to drag the tool through whatever stands in the
  enclosure: the tool straight up from where it is, then across with the
  arm no lower than both ends, then straight down into HOME
  (`home_route.py`, D-076). From the rest pose, or anywhere on PARK's
  line, it goes straight back up that line; from close by, straight. Every
  way stays inside the walls, the ceiling and the floor (RRT-Connect in
  joint space where it must, then shortcut). Planning typically takes
  well under a second, and the log says which way it is going.

Going back to CARTESIAN re-aims the Cartesian target at wherever the edit
left the arm. If it didn't, the target would still point at the pre-edit
pose, and the first jog key would drag the arm back toward it, undoing the
untangle. `_reseed_target()` is the line that prevents this.

Joint edit still enforces the per-joint velocity ceiling, the joint limits
(the joint clamps at its stop instead of refusing to move), halt, and both
watchdogs.

"At its stop" means 5 mrad short of the URDF limit (`JOINT_LIMIT_MARGIN`),
in every mode. Commanded exactly onto its limit, a joint in Gazebo can
freeze there: `joint6` driven to its +3.124 stop would not come back off it
with `s` or with HOME, and the log blamed "something blocking it". Any other
joint moving frees it, which is also the way out on an older build.

**Every mode keeps the whole arm inside the enclosure**, not just the end
effector. Each link's collision box is checked against `body_bounds` (the
enclosure interior less `body_margin`), and a step that would take any link
further outside is refused, with a message naming the link and the surface.
A step that stays level or comes back in is always allowed, so a guard can
never trap an arm that starts outside. This replaced a check on the EE point
alone, which let the elbow and wrist fold down into the floor: 6.9% of poses
with the EE safely inside `ee_bounds` had a link below `z = 0`.

**And keeps the arm out of itself** (2026-11-30). Every pair of boxes on two
parts of the arm that are not neighbours is tested against each other
(`LinkHull.check_self`): base and links, links and the plate on the flange
(`docs/arm-end.md` s7), links and a gripper's jaws. The myCobot's own links
are tested as two boxes around each of their meshes
(`config/self_collision_boxes.yaml`, written by `scripts/self_collision_boxes.py`),
because their collision boxes are not where the meshes are; everything else
as its collision boxes. A round part is tested as a star of four thin boxes
turned about its axis, which stands past it far less than its square box:
link4's joint-5 housing (`mesh_boxes.STARS`), and any URDF cylinder, the
flashlight on the plate (`SELF_CYLINDER_STAR`; 2026-12-04, `docs/arm-end.md`
s7). The depth two boxes overlap is held by the same rule
as the walls: no deeper than where the move began, each test against its own
start, so an arm resting with two boxes touching cannot spend that on a wall.
Pairs that overlap in every pose tried are left out at start, and the log
names them. It rides the enclosure's switch: walls off, self check off.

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
| `/arm_teleop/select_joint` | `std_msgs/String` | `joint_edit_markers`, the station's "Pick a joint" buttons | a click on a joint's name (a request) |
| `/arm_teleop/mode` | `std_msgs/String` | `cartesian_teleop` | latched, authoritative |
| `/arm_teleop/selected_joint` | `std_msgs/String` | `cartesian_teleop` | latched, authoritative |
| `/arm_teleop/joint_highlight` | `visualization_msgs/MarkerArray` | `joint_highlight` | latched. In JOINT_EDIT: each link tinted by the joint that moves it, plus a sphere and a ring about the axis of the selected joint. A lone DELETEALL in every other mode. Colors from `config/joint_colors.yaml`, by position in the chain |
| `/arm_teleop/halted` | `std_msgs/Bool` | `cartesian_teleop` | latched, authoritative; `gripper_teleop` obeys it |
| `/arm_teleop/heading_lock` | `std_msgs/String` | `cartesian_teleop` | latched, authoritative: `none`, `ground-parallel` or `ground-facing`. Republished whenever the lock changes, including when it releases itself (a pose that cannot reach it, or leaving HEAD; aiming the head released it until 2026-10-15) |
| `/arm_teleop/speed` | `std_msgs/String` | `cartesian_teleop` | latched, authoritative: `slow`, `normal` or `fast`. The station's speed row is lit from it |
| `/arm_teleop/set_speed` | `std_msgs/String` | anything | `slow`, `normal` or `fast`, absolute; unknown words ignored with a warning. Same setter as buttons 15-17 |
| `/arm_teleop/scan/progress` | `std_msgs/Float32` | `cartesian_teleop` | latched: how far a `SCAN` has got, 0 to 1, the share of its stops scanned (D-054). The station's STOP SCAN shows it |
| `/arm_teleop/scan_result` | `std_msgs/String` | `cartesian_teleop` | volatile: what a press of SCAN came to, one word from `SCAN_RESULTS` (`STARTED`; a reason it did not start, with nothing moved; or `STOPPED`, ended partway by the guard). The station logs it (2026-12-04, `docs/lidar.md` s22) |
| `/arm_teleop/blocked` | `std_msgs/Bool` | `cartesian_teleop` | latched; true when the enclosure refused (or clamped) the last move asked for, and stays true until a move gets through or the enclosure is switched off. The operator station reads it. See `_set_blocked` |
| `/arm_teleop/blocked_by_self` | `std_msgs/Bool` | `cartesian_teleop` | latched; true while `blocked` is and the self check (the arm's own parts), not the walls, refused the move. The station names the hold apart from the walls with it (2026-12-04). See `_set_blocked` |
| `/arm/contact` | `arm_interfaces/ArmContact` | `mycobot_bridge` | latched there, read VOLATILE here (D-036): on the change into `HARD`, `cartesian_teleop` commands the message's hold pose - where the arm measured, so the servos stop pushing - then latches the halt. Not in PARK; a hold more than 10 deg from the command is not sent. See `_on_contact` |
| `/gripper_controller/joint_trajectory` | `trajectory_msgs/JointTrajectory` | `gripper_teleop` | one point, one tick out, as for the arm |
| `/arm_teleop/tool_rest` | `std_msgs/Empty` | `cartesian_teleop` | volatile, a request (D-035 amended, 2026-11-11): PARK's first live tick asks the fitted tool to rest, and again every 0.5 s while it waits for jaws. `gripper_teleop` closes the jaws, `magnet_teleop` switches the magnet off, `lidar_teleop` pauses the cloud. See `_rest_tool` |
| `/arm_teleop/tool_rested` | `std_msgs/Empty` | `gripper_teleop` | volatile, the answer: the jaws PARK asked to close are closed, 0.2 s after the command got there. With jaws fitted the arm holds still until it comes, or for 3 s at most |
| `/wrist_camera/image_raw` | `sensor_msgs/Image` | the camera layer | nothing in `arm_teleop` reads it; watch it in RViz's WristCamera panel. See `docs/wrist-camera.md` |
| `/wrist_camera/camera_info` | `sensor_msgs/CameraInfo` | the camera layer | stamped `camera_optical_frame`, same in sim and on hardware |

The two `/wrist_camera` topics are listed for orientation only - no teleop
node publishes or subscribes to them. They come from whichever source
`arm_bringup/launch/camera.launch.xml` was given (the Gazebo sensor, or a real
Arducam), and the names are identical either way so nothing downstream can
tell which.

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

## The gripper

Three end effectors, chosen with `end_effector:=`:

| value | what | opens to |
|---|---|---|
| `adaptive_gripper` | **the default.** Elephant Robotics' myCobot 280 Adaptive Gripper: two parallel fingers on a gear-coupled pair of parallelograms | 3.6 - 43.5 mm between the pads |
| `flexible_gripper` | Elephant Robotics' myCobot Flexible Gripper: two fin-ray fingers | pads together - 132 mm across the tips |
| `none` | the bare arm, exactly as it was | - |

Both grippers are built from **Elephant's own CAD**, and every number, where
it came from, and what to measure when the real one arrives are in
`arm_description/config/end_effectors/<name>.yaml`, with the mesh provenance
and the vendor defects that were fixed in
`arm_description/meshes/<name>/SOURCE.md`. Either way the keys, the
controller and the node below are the same - the gripper's one driven joint
is `gripper_joint` whichever is fitted.

| key | sends | does |
|---|---|---|
| `f` | button 14, `gripper_toggle` | open fully, or close fully. Pressed while the jaws are moving, it reverses them |
| `r` / `v`, held | axis 9, `gripper` +/- | open / close gradually for as long as the key is down; on an analog trigger the speed follows the pull. Overrides a toggle in progress |

- **One command DOF**, like the real gripper. `gripper_joint` is commanded
  through `gripper_controller`; every other gripper joint is a URDF
  `<mimic>` that the hardware layer drives - one on the flexible gripper
  (the other jaw), five on the adaptive one (its cranks, rockers and
  fingers). Closed and open are 5 mrad inside the joint's lower and upper
  limits - never on them, for the reason under JOINT_EDIT below; closed
  exactly on its limit, the flexible jaw froze shut in Gazebo. That range
  maps linearly onto pymycobot's `set_gripper_value(0-100, speed,
  gripper_type=N)` with 0 = closed, `N` = 1 for the adaptive gripper and 4
  for the flexible one; the log reports "% open" on that scale.
- **Its own node, `gripper_teleop`.** `cartesian_teleop` keeps its modes in
  one process because it is the only writer of the arm's command; the
  gripper has its own joint and controller, so none of that applies, and the
  arm node stays gripper-agnostic. The gripper still follows the arm node's
  rules: halt (`/arm_teleop/halted`) stops it and cancels a toggle; stale
  `/joy` stops a hold but lets a toggle finish, the same rule HOME follows;
  stale `/joint_states` holds; commands move at 60% of the URDF velocity.
- **The point you jog moved.** Cartesian and HEAD jogging now move and
  rotate the `tcp`, between the fingertip pads, ~109 mm past `link6` (34 mm
  past `ee_mount`) with either gripper, so `u o i k j l` turn the gripper
  about what it is holding rather than about the wrist. `ee_bounds` binds on
  the `tcp` too. `tip_link:=ee_mount` at launch gives back the old
  wrist-flange pivot.
- **The adaptive gripper's `tcp` is ~10 mm off the `joint6` axis**, because
  the real gripper is: its body hangs to one side of the flange and its
  fingers to the other. So "gripper spin" swings the grasp point round a
  ~10 mm circle instead of turning it in place. That is the hardware, not a
  modelling slip; the flexible gripper is nearly centred (2.6 mm).
- **The enclosure guard sees the gripper**, every link of it, across the
  whole stroke - not at whatever angle it happens to be - so opening the
  gripper beside a wall can never be what puts a finger through it. It
  follows the `<mimic>`s too: the adaptive gripper's fingers are checked
  where its linkage can actually put them, not at every tilt their own
  joint limits would allow.
- **Home was moved** for the flexible gripper's first, box-shaped model and
  is no longer forced by either gripper - see `initial_positions.yaml`,
  which records the clearance measured with each of the three.
- **Not yet: holding things in Gazebo.** gz does not enforce `<effort>` on a
  position-commanded joint (`docs/gazebo-physics.md` section 2), so closing
  on a rigid object pushes with unbounded force. The jaws open and close
  and collide; grasping a simulated object is follow-up work.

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
  the reserved `3 4 5` say "not wired up yet", so nothing you press goes
  silently unacknowledged.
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
  instead of a handover between nodes. The assisted-mode buttons (indices
  3-5 above) are not yet consumed.

  Parameters:

  | name | default | meaning |
  |------|---------|---------|
  | `tip_link` | `ee_mount` | the link jogging moves and rotates. Every launch file sets it to `tcp` (between the fingertips with the gripper, on `ee_mount` without); the node's own default is kept for callers that pass nothing |
  | `linear_scale` | `0.10` | m/s at full axis deflection |
  | `angular_scale` | `0.5` | rad/s at full axis deflection |
  | `closed_loop` | `false` | re-seed IK from measured `/joint_states` every tick instead of chaining our own commands, and enable the command-vs-measurement divergence watchdog. Leave `false` for mock hardware; set `true` for real servos, which lag behind what they were told. Note this seeds the IK **only** — the per-tick step ceiling is always measured against the last command, never against the measurement, or plant lag would eat the command's own velocity budget |
  | `orientation_weight` | `0.01` | how hard IK holds orientation relative to position, for the *exact* solve. KDL's default. `ORIENTATION_RELAXATION` in the node adds four looser rungs below it, tried only when the exact solve fails outright |
  | `ee_bounds_min` / `ee_bounds_max` | +/-10 m | workspace box for the EE target in `base_link`, clamped before IK (never pulled in past where the target already is, so a target left outside can move along or back in). Wide enough to be inert by default - set something real before driving hardware |
  | `body_bounds_min` / `body_bounds_max` | +/-10 m | box in `base_link` that every link's collision geometry must stay inside, in every mode. `sim_teleop.launch.xml` loads it from `enclosure.yaml` |
  | `joint_jog_scale` | `0.5` | rad/s at full axis deflection in JOINT_EDIT. Always capped again by the joint's velocity ceiling (60% of its URDF limit) |
  | `home_positions` | *(unset)* | HOME target, in chain order base to tip. Unset means the pose the arm started in, which is that model's `initial_positions.yaml` via the URDF's `initial_value`, so it is right for whichever model is loaded. **Caveat:** restart the node while the arm is tangled and the tangle becomes home. Set this explicitly if that matters |
  | `enforce_body_bounds_in_joint_edit` | `true` | apply `body_bounds` during JOINT_EDIT and HOME. CARTESIAN always applies it. Turn off only if a collision shape is wrong for the real robot |
  | `self_collision` | `true` | keep the arm's own collision boxes out of each other, in every mode the walls are kept in. Turn off only if a box is wrong for the real robot |
  | `self_collision_margin` | `0.0` | m added all round every box for the self check |
  | `self_collision_ignore` | *(unset)* | pairs the self check leaves alone, each `"<a> <b>"`: a box's label as the start-up log prints it (`wrist_camera_mount_base:cable_relief`) or a link's name for all its boxes |
  | `self_collision_boxes` | `''` | the self check's boxes for links whose meshes have them: empty for this package's installed `config/self_collision_boxes.yaml`, `none` to test every link as its collision boxes |

  `closed_loop` and `orientation_weight` are exposed as launch arguments:

  ```bash
  ros2 launch arm_bringup robot.launch.xml closed_loop:=true orientation_weight:=0.001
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

- **`gripper_teleop`** - turns `/joy` button 14 and axis 9 into
  `gripper_joint` commands on `/gripper_controller/joint_trajectory`. Reads
  the joint's range and speed from `robot_description`; refuses to start
  with a clear message if there is no gripper, or if pointed at a mimic
  joint. Only launched when `end_effector` is not `none`. See "The gripper"
  above. Parameters: `joint` (default `gripper_joint`) and
  `trajectory_topic`.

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
