# Assisted mode

> STATUS: MIXED. **EMPIRICAL** (2026-10-29, the OptiPlex): the object-pose
> topic `/objects`, fed by the twin's truth, checked live on a private twin
> with Block Tower Training; its drawing in the ARM VIEW, tested offscreen
> (the markers built from a live message), **not yet seen in the station's
> RViz**; stage 1, teleop's ASSIST mode (section 6), flown end to end
> through `/joy` on the station's mock stack and a private twin; and stage
> 2, PATH in the cameras window (section 7), offscreen-tested and checked
> against a live teleop; and stage 3, right-clicking things in the camera
> views (section 8), checked against a private twin's own pictures; and
> stage 4, missions that bring waypoints (section 9): Block Tower Training's
> six flown to the end by script on a private twin, the editor and PATH
> offscreen-tested. Stages 2 to 4 **not yet used from the desktop icon**.
> And the tag-fed `/objects` for the real arm (section 10): placement
> tested on drawn pictures, the node on a private domain with fake tags.
> **Not yet run on a real camera picture.** And 2026-10-30 (section 11),
> after the operator flew Block Tower Training and the real arm: every
> step a GO TO, Follow a path in the mode list, EXIT PATH, GO TO ➜ by the
> next step, and a GO TO that tilts towards what pointing straight down
> cannot reach; and Forward and back, Previous, Next and Going to in the
> controls (section 12); and PLACE THE TAG ON THE MODEL, a tag's square
> dragged over its 3D model (section 13). Offscreen-tested and probed on
> the URDF; **not yet used from the desktop icon or on the real arm.**
> Section 14: the operator's report of jitter near a tagged thing on the
> real arm, its log read and the back and forth reproduced offscreen. Why
> the estimate moved is not known; its first proposal is section 16's
> fix. Section 15 (2026-11-10): a path's first step puts the arm in
> Follow a path, offscreen-tested and installed, not yet used. Section 16 (2026-11-10): Forward
> and back did nothing on the real arm while its leg kept being planned
> again; within 3 cm of the stop it no longer is. Offscreen-tested and
> built into the install, **not yet flown**. Section 17 (2026-11-11): one
> Forward and back, along the path far away and along the head once
> there, and Point the head's Move at any time. Offscreen-tested, **not
> built into the install, not yet flown**. **FORWARD-LOOKING INTENT**:
> stage 5, the overhead camera's anchor tag, and the real arm's tagged
> things in the SIMULATION views.

*D-053, started 2026-10-29.*

The arm does the hard part of a task, and a child says when: the
station knows where the things are, plans the path to pick one up and put
it somewhere, and the child holds a button to go along it. Manual flying
stays as it is, beside it.

The operator, 2026-10-29: "we should prob do assisted in sim first to test
and then move to arm". So it is built against the screen arm's twin, whose
blocks are where its own rules put them, with no camera error at all, and
only then fed from the cameras' printed tags (`fiducial-tags.md`).

## 1. One topic, whoever knows

```
/objects   arm_interfaces/SceneObjects   base_link, the whole list each time
```

Each `SceneObject` is a thing's name, its printed tag (-1 for none), where
the place came from (`sim`, or a camera id), `object` (can be picked up) or
`place` (things go on it), its box (pose of the centre and its sides), its
shape (box, cylinder, or a teacher's STL/OBJ mesh with its scale and
centre), whether it is held, when it was last seen and how far off it may
be (0 for the sim's truth). The message files say each field exactly.

**The planner reads only this**, so it cannot tell the simulation from the
real arm, and the move from one to the other changes the feeder alone.
(Since D-075 it reads `/objects/vicinity` too, only to look for a thing
with the arm camera, never to go to it: s18.)

| Feeder | When | Status |
|---|---|---|
| `arm_gazebo/scripts/sim_objects.py` | with every twin (`twin.launch.xml`): the scene's `SceneState` turned into `/objects` | built |
| a tag localiser | on the real arm: `tag_detector`'s poses, through TF (`wrist_optical_frame` is in the description since 2026-10-29), and each object's box from OBJECTS AND TAGS | not built |

**Checked live** (2026-10-29, a private twin: domain 92, its own Gazebo
partition, localhost only, `/station/sim_scene` naming `block_stacking`):
three `/objects` messages in base_link. The three blocks as `object` boxes
of 30 mm at the scene file's places, the pad and three pedestals as
`place` cylinders, all `source sim`, none held. Every process of the launch
stopped afterwards; `sim_objects` exited cleanly.

## 2. Seen in the ARM VIEW

The station's bridge turns each `/objects` into markers on
`/station/objects/markers` (`arm_station/ros/object_markers.py`), which
`station_arm.rviz` draws as its `Objects` display: a box or cylinder of the
thing's size, or its mesh, with its name above. Each message replaces the
last drawing; silence for 2 s clears it, so a stopped feeder leaves nothing
floating. Held: green. A measured place (`error_m` over 0): a little
see-through. Tests: `test_object_markers.py`, 6.

## 3. Waypoints: the operator's design (2026-10-29)

In the operator's words, cut to the requirements:

- "a mouse is used to select a selectable object (in sim, something that is
  pick up able, or in real life something with a fiducial tag). these things
  ought to be selectable in the camera/fixed sim views window"
- "when right clicked, there will be the option to approach and grab object
  if deemed possible, or simply just move to it. this will set a waypoint
  marker at the object, potentially colored by purpose"
- "clicking a series of markers and making waypoints determines the goals
  of the path, and the software computes the path to connect the goals"
- "moving a joystick forward moves forward along the path/set of actions,
  and moving it back moves back along the path"
- "waypoint numbering determines order of visit, and numbering can be
  changed. there needs to be a way to select and delete waypoints as well,
  and a way to clear all waypoints"
- "once a waypoint is reached, the user must confirm with a button press
  that it was reached successfully"
- "the user should be able to pause the assisted mode/traversal of
  waypoints to switch to manual control to more precisely access objects,
  like if they unexpectedly tip over"
- "for certain simulated missions, waypoints should already be generated
  (obviously you should still be able to edit them like normal)"
- "the buttons to move to next/previous waypoint should be clickable by the
  user at any time (giving them control over when they decide they want to
  move toward or away from the previous or next. like if they have grabbed
  an object)"
- "i obviously expect the grabbed object option to be finicky -- but the
  move to one should be relatively... robust"

**Filled in here, and open to change** (not the operator's words):

- **Three purposes**, not two: MOVE TO (hover above it), PICK UP (down to
  it, and the confirm closes the jaws), and PUT DOWN (onto a place or
  another object, and the confirm opens them). Pick-and-place needs the
  third. A purpose is offered only where it can apply: PICK UP on things
  narrower than the open jaws, PUT DOWN while the plan holds something.
  **Superseded 2026-10-30 (section 11)**: the station offers only GO TO,
  and the child picks up and puts down by hand. Teleop still does all
  three.
- **One leg at a time.** The plan is the waypoint list; the arm travels one
  LEG, from wherever it is to the current waypoint: up to a travel height,
  across, down. Forward on the stick goes along the leg, back goes back
  along it. Arriving stops it, and nothing goes further until the confirm.
- **The buttons, on /joy** as everything that moves the arm is: 3 (reserved
  "Manual / assisted") pauses to manual and resumes; 4 (reserved "Next
  step") confirms a waypoint reached; two new ones, 20 and 21, make the
  previous or next waypoint the target, at any time. A leg is re-planned
  from where the arm is whenever it starts: on resume, on a new target, on
  a confirm.
- **Teleop owns the motion** (`cartesian_teleop`, a new ASSIST mode, through
  its own IK and enclosure guard); the GUI owns the list, and sends it as a
  plan. The gripper takes its open/close from teleop on a topic of its own:
  button 5's reservation was for exactly this ("the assisted-mode
  sequencer's grasp STEP, which will want to decide for itself when to
  close", gripper_teleop.py).
- **Robust MOVE TO, finicky PICK UP**: the hover height leaves the jaws well
  clear of the object, so a few mm of error cost nothing; a pick-up has no
  such margin, which is why its confirm is the child's.

## 4. Stages

1. **Teleop's ASSIST mode, on the screen arm**: the plan and state
   messages, legs planned and checked, stick along a leg, confirm, pause,
   previous and next, the gripper on confirm. Driven in tests and by a
   script on a private twin.
2. **The GUI's waypoint list**: numbered, reorderable, delete, clear all,
   and the buttons above.
3. **Choosing on the camera views**: right-click a sim view's object (the
   objects projected through each sim camera) or a real tile's tag; the
   menu of purposes; numbered waypoint markers on the tiles and in the ARM
   VIEW, coloured by purpose.
4. **Missions that bring their waypoints**, editable as any others
   (built, section 9).
5. **The real arm**: below.

## 5. To the real arm

The tag localiser above; the overhead camera's place in the enclosure
(an anchor tag); the arm camera's mount checked with a tag at a known spot;
and each first motion only with the operator's written go-ahead.

## 6. Stage 1: teleop's ASSIST mode (built 2026-10-29)

`arm_teleop/assist.py` (the legs and the waypoint bookkeeping, pure, against
callables) and `cartesian_teleop`'s new `ASSIST` mode, which wires it to
`/joy`, its IK and its enclosure guard.

| Topic | Type | Who | What |
|---|---|---|---|
| `/arm_teleop/assist/plan` | `arm_interfaces/AssistPlan`, latched | the station (stage 2) | the waypoints in visiting order: id, object, `move_to` / `pick_up` / `put_down` |
| `/arm_teleop/assist/state` | `arm_interfaces/AssistState`, latched | teleop | active, paused, target, phase, progress along the leg, a line for the operator, each waypoint's status and why, what is held |
| `/arm_teleop/gripper_command` | `std_msgs/String`, volatile | teleop | `close` on a confirmed PICK UP, `open` on a PUT DOWN; gripper_teleop runs the full stroke, magnet_teleop switches ON / OFF; halt stops either |
| `/joy` button 3 | | | into ASSIST from flying (with a plan), or back out: paused |
| `/joy` button 4 | | | confirm the waypoint reached (only when arrived) |
| `/joy` buttons 20, 21 | | | the previous / next waypoint becomes the target, at any time |
| `/joy` axis 0, in ASSIST | | | forward along the leg, back along it; full deflection is each joint's step ceiling at the speed level |

**A waypoint id is never given to another waypoint**: a reused one
inherits "reached" (the message says so). Found by a probe that reused id 1.

**How a leg is made, and what it was measured to need** (the station's
description: flexible gripper, the real arm camera, tcp; the enclosure on):

- **Pointing straight down reaches only so high**: at 0.2 m out, up to
  about 0.14-0.15 m (measured on the URDF). So the travel height is only
  what clears the tallest top, and what is carried, by `TRAVEL_CLEAR`
  (0.03 m), never "as high as the tool started": the screen arm starts with
  the tcp at 0.207 m, and the first version planned nothing from there.
  **Superseded 2026-10-29 (section 9)**: even that was out of reach over a
  two-block tower, so the height is now searched downward from it, and the
  leg takes the highest the arm reaches.
- **From a tool aimed forward**, the IK cannot find "pointing down" in one
  jump from where the arm is: the planner also tries HOME, 16 seeded
  restarts and the box's four jaw turns, and keeps the answer nearest the
  arm's joints. From a tool already pointing down (after a grasp), the rise
  and the crossing are straight lines.
- **The joint-space way there keeps the tcp over the things**, not only the
  walls inside: from one start (found by search, `test_assist.py`'s
  `DIPPING_START`) the walls alone let it sweep down to 0.0687 m; with the
  rule, 0.0977 m. **Only the tcp and what it carries**: the links and jaws
  are not checked against the things. On the real arm that wants more.
- **The final drop goes as far as the guard allows**: the guard takes the
  jaws' worst case over their swing, so with the tcp at 0.05 m a finger is
  4.9 mm through the 0.02 m floor. A PICK UP stopped at tcp 0.055 m, inside
  the block (0.035-0.065 m); one that cannot get `MIN_GRIP_DEPTH` (8 mm,
  ESTIMATED) inside a thing's top is refused, as a 60 mm block standing on
  the table is. A PUT DOWN may stop up to `MAX_DROP` (15 mm, ESTIMATED)
  above exact; it stopped 0.5 mm above.

**A leg follows its target.** The operator, the same evening: "on the
real arm, marker position might become more accurate the closer the arm
gets to them, so it's okay for the path to update with better position".
When `/objects` puts the current waypoint's thing more than 5 mm
(`ASSIST_REPLAN_SHIFT`) from where its leg was planned, the leg is planned
again from where the arm is, at most once each 0.5 s
(`ASSIST_REPLAN_EVERY_S`); an arrived leg too, so a closer look while
hovering becomes a small correction before the confirm (**Superseded**
2026-11-10: not within 3 cm of the stop, section 16). Both numbers are
ESTIMATED, for a tag estimate's jitter. Back on the stick then goes back
along the new leg, not the old one. Which estimate to believe (the close
arm camera's over the far overhead one) is the tag localiser's to decide
when it is built; teleop follows whatever `/objects` says. In the sim
nothing moves but what is held, and the end-to-end flight re-planned 0
times. Tests: 3, and three negative controls each caught.

**Flown end to end** (2026-10-29, `ROS_DOMAIN_ID=94`, localhost only; the
station's mock stack from `arm_stack.sh`'s tool args with `keyboard:=false`,
and `twin.launch.xml` in its own partition with Block Tower Training): a
script that only sent the plan and `/joy`, as a student's controls would.
Leg 1 planned in 0.4 s and arrived after 6.8 s of full stick; button 4: the
gripper closed and the twin logged "picked up red_block". Leg 2 arrived
after 11.8 s; button 4: the gripper opened, the twin logged "let go of
red_block", and the block stood at (0.170, -0.110, 0.050), on the pad (its
top is 0.035 m). Both waypoints `reached`, phase `done`. The rig's first run
toggled button 3 twice: `robot.launch.xml` starts `keyboard_teleop` unless
told not to, and its all-zero `/joy` interleaved with the script's held
button, making extra rising edges. Any second `/joy` publisher does that.

**Tests**: `test_assist.py`, 24: the stepping, the bookkeeping, and a live
node on the station's description with the scene's things. Eight negative
controls on a copy: seven caught after three new tests (the right start for
the over-the-things rule, a too-tall block, a floor raised mid-leg); the
eighth, a second "stop at the waypoint" in the tick, was a duplicate of the
one in `advance()`, and was removed. Gripper and magnet: 3 more.

## 7. Stage 2: PATH, the waypoint list (built 2026-10-29)

**How to use it:** the cameras window's header, **PATH** (top right, beside
CAMERAS AT ONCE). The list opens on the right of the cameras. Pick a thing
and a purpose in the bottom row and **ADD**; each row is numbered in
visiting order, coloured by purpose (blue MOVE TO, yellow PICK UP, green PUT
DOWN ON). Select a row for **up / down / DELETE**, or **CLEAR ALL**. Then
**FOLLOW THE PATH**, and the stick along the path in the controls
("Along the path"); **REACHED** when the arm is there; **PREVIOUS** and
**NEXT** at any time; **FLY BY HAND** to pause.

- **The list is the station's** (`arm_station/assist/waypoints.py`): every
  change sends it whole to teleop (`publish_assist_plan`), and the rows are
  drawn from teleop's `AssistState`: `▶` current, `✓` reached, `✗`
  unreachable with the reason in the row's tooltip, and the leg's progress
  as a bar. Ids are never reused, not even after CLEAR ALL.
- **Only the purposes that can work are offered**: PICK UP on an `object`,
  PUT DOWN ON while something earlier is picked up and not yet put down, and
  not onto the thing held; MOVE TO on anything.
- **The four buttons are /joy presses** through the control panel's own
  frame (`ControlPanel.press`), peers of the gamepad and the physical panel.
- **The controls in ASSIST** (`resources/schemes/default.yaml`): "Along the
  path", "Open and close" (to open a grab that missed), **Reached** and
  **Fly by hand**. Previous and Next are in PATH only: a second row of
  buttons made the layout scroll at the station's 1260 x 350 by 15 px, and
  `test_control_panel.py` now holds ASSIST to the same no-scroll and
  STOP-in-one-place rules as the other modes. ASSIST is not in the mode
  list; Follow the path is PATH's (a button in Point the head made that
  layout scroll too). **Superseded 2026-10-30 (section 11)**: ASSIST is
  Follow a path in the mode list, which opens PATH; PATH has no FLY BY
  HAND, and EXIT PATH ends it. The controls keep Fly by hand.
- **The F310 in ASSIST**: left stick forward/back along the path, A
  Reached, d-pad left/right Previous/Next, LB/RB the jaws, B STOP, d-pad
  up/down speed. **Going in and pausing are on the screen only**, for now:
  the stick clicks are unmapped in the operator's layout and X is Free
  aim's alone (`test_gamepad.py`); which gamepad buttons should do it is
  the operator's call. The physical control panel has no ASSIST layout yet.
- **On start the station sends its own, empty list**, over any plan a
  teleop kept latched from an earlier GUI.

**Checked live** (2026-10-29, the private mock stack and twin of section 6,
domain 94): a real `StationBridge` and `WaypointsPanel`, offscreen. The add
row filled from `/objects` with the scene's seven things in 0.3 s; three
waypoints added, and within 0.1 s teleop's state was in the rows: "▶ 1.
Pick up Red block" current, "2. Put down on Pad" pending, "✗ 3. Move to
Far away" unreachable, "far_away is not where anything can see it".

**Tests**: `test_waypoints_panel.py`, 15 (the bridge's plan with its
publisher stubbed: a real latched plan on the station's own domain would
land in a running station's teleop). The station suite: 2180 passed.

## 8. Stage 3: right-click a thing in a camera view (built 2026-10-29)

**How to use it:** on the cameras window's SIMULATION side, every thing of
the scene has a dark dashed outline; right-click one for a menu of what it
can be (Move to, Pick up, Put down on) and, if it has waypoints already,
"Remove waypoint N". Choosing adds it at the end of PATH and opens PATH. A
thing with waypoints wears their numbers, on discs of their purposes'
colours, in every view; so does the ARM VIEW, stacked over the thing. On
the CAMERAS side the same works on any printed tag a tile has outlined
(D-052), as the thing `tag_<n>`, named from `tags.yaml`; until a tag
localiser puts tags on `/objects`, teleop marks such a waypoint unreachable.

- **Where things are in a SIMULATION picture**:
  `arm_gazebo/scripts/sim_view_objects.py`, started with every twin. From
  the twin's own description, each view's optical frame and lens (its
  Gazebo sensor's `horizontal_fov`, width and height: a pinhole with fx =
  width / (2 tan(hfov / 2))); from `/joint_states`, where the moving arm
  camera is; from `SceneState`, every thing's box. It publishes
  `/cameras/<id>/objects` (`arm_interfaces/ObjectsInView`) for each of the
  six views at 10 Hz: each thing's outline, the hull of its box's corners,
  and its distance. Nothing hides anything: an outline is drawn through the
  arm. The lens is the description's, not `camera_info`, which would make
  Gazebo render a view for nobody.
- **Checked by eye against Gazebo's own pictures** (2026-10-29, a private
  twin, domain 95): one frame from the overhead, front-left and arm cameras
  with the outlines drawn on, and every outline sat on its thing. The arm
  camera's first frame did not match: it was taken before the twin's arm
  had reached the pose sent, while the outlines used that pose. After a 6 s
  wait it matched too.
- **Then the real cameras window and bridge** on the same twin, switched to
  SIMULATION: the front-left tile showed all seven things; "Pick up Red
  block" and "Put down on Pad" from the menu's own entries put 1 (yellow)
  on the red block and 2 (green) on the pad in all six views, and PATH read
  "1. Pick up Red block", "2. Put down on Pad". The first outline colour,
  a faint white, could not be seen on the sim's light floor; it is a dark
  dashed line now.
- **A right-click is not a tap**: only the left button starts a press, so a
  right-click on a thumbnail opens the menu without bringing it up. Where
  two things overlap the nearer one is found.

**Tests**: `arm_gazebo/test/test_sim_view_objects.py` 8 (the pinhole, the
hull, the twin's six views, the overhead view's things); the station's
`test_waypoint_picking.py` 11. Seven negative controls on a copy, each
caught, one only after its test was made to count the outline's colour
apart from the badge's. Station suite 2190 + 1 after a fix: the bridge
kept PATH's plan only from `start()`, so a plan sent before it would have
raised; it is set in the constructor now.

## 9. Stage 4: missions that bring their waypoints (built 2026-10-29)

**How to use it:** choose a mission in the list, then Options, Change this
mission (the PIN). Below "Offer Lunar Lander on the finished page" is
**Waypoints for assisted mode (PATH)**, rows of a
purpose (Move to, Pick up, Put down on) and a thing, with Add a waypoint and
Remove. The things offered are the mission's simulation scene's (its blocks
and platforms, from `arm_gazebo/config/sim_scenes/<scene>.yaml`); a name can
be typed instead, "Tag 12" say, which is saved as `tag_12`, for a real-arm
mission's tagged thing. When a student opens the mission, PATH opens with
the list in it; the student can change it as any other. Closing the mission
takes the list away, changed or not. A mission with no waypoints leaves
PATH as it was.

- **The schema**: version 6 adds `"waypoints": [{"object": ..., "action":
  ...}]` to `mission.json`, in visiting order, at most 30; the actions are
  PATH's own (`move_to`, `pick_up`, `put_down`). A version 5 mission reads as
  bringing none. A bad entry is refused by its number ("waypoint 3: 'throw'
  must be one of ..."), as the editor shows any problem.
- **The seeds**: Block Tower Training brings its tower: pick up the red
  block, put it down on the pad, the green onto the red, the blue onto the
  green. The others bring none. **Superseded 2026-10-30 (section 11)**:
  the same six things, each a GO TO.
- **A station seeded before this has its own copy**: seeds are copied out
  once, ever (`missions/store.py`, `seeded.txt`), so the OptiPlex's Block
  Tower Training, copied long ago, brings no waypoints. Add the six in the
  editor; or delete the mission and its line in `seeded.txt` to have the
  new seed copied in at the next start, which loses a teacher's edits to it.
- **Each opening gets new waypoint ids**, so nothing teleop remembers of an
  earlier list (a "reached", AssistWaypoint.msg) carries over.

**What the tower took in the planner** (`arm_teleop/assist.py`, its
module docstring): flown by `drive_tower.py`, the seed's six through `/joy`
on the mock stack and a private twin (domain 94, 2026-10-29), the first run
stopped at waypoint 4:

```
  42.9s  4. put_down red_block: BLOCKED "cannot get to red_block: the arm cannot point straight down above red_block"
```

The hover over a two-block tower with a block in the jaws was at 0.155 m,
and pointing straight down the arm does not reach that at 0.2 m out (s6).
So the point above a waypoint is now searched, from the best height down to
one that leaves MIN_CLEAR (15 mm) over the tallest thing, in 5 mm steps,
and the leg takes the highest the arm reaches. With it, the same script:

```
   8.3s  1. pick_up red_block: arrived "at red_block: press confirm if it is right"
  10.7s     twin holds "red_block", tower [], goal met False
  17.7s  2. put_down pad: arrived "at pad: press confirm if it is right"
  20.0s     twin holds "", tower ['red_block'], goal met False
  29.6s  3. pick_up green_block: arrived "at green_block: press confirm if it is right"
  31.9s     twin holds "green_block", tower ['red_block'], goal met False
  42.5s  4. put_down red_block: arrived "at red_block: press confirm if it is right"
  44.9s     twin holds "", tower ['red_block', 'green_block'], goal met False
  56.8s  5. pick_up blue_block: arrived "at blue_block: press confirm if it is right"
  59.2s     twin holds "blue_block", tower ['red_block', 'green_block'], goal met False
  69.8s  6. put_down green_block: arrived "at green_block: press confirm if it is right"
  72.1s     twin holds "", tower ['red_block', 'green_block', 'blue_block'], goal met True
  72.1s  final: done ['reached', 'reached', 'reached', 'reached', 'reached', 'reached']
```

The script holds the stick full forward and confirms at once, so 72 s is
the arm's time, not a child's. The second change: teleop notes at a pick
up's confirm how far above the thing's centre the jaws closed (the guard
stops a descent short of it, s6), and a put down allows for it. Without it
a put down aims the held block's bottom 4 mm (PUT_GAP) over the surface
while the block hangs lower by that shortfall, which the guard's limit
makes about as large: calculated, not seen in the twin.

**Tests**: the station's `test_mission_waypoints.py` 18 (the schema, the
seeds' waypoints against their own scenes and against what PATH's menu
would offer, the editor, PATH as a mission opens and closes);
`arm_teleop`'s `test_assist.py` 32, three new (the height search, a tower's
third block, the grip noted and forgotten). Negative controls on copies:
eight in the station, each caught, after one test was added (a mission's
list replacing what PATH held, which nothing tested) and one fixed (with no
seed bringing waypoints the parametrised tests failed at collection, an
error and not a catch); two in teleop, both caught. Station suite 2209,
`arm_teleop` 845 and 1 skipped.

**Not done of stage 4**: the gamepad's way in and out of ASSIST (the
operator's choice of buttons), and the physical panel's ASSIST layout.

## 10. The tag localiser: printed tags onto /objects (built 2026-10-29)

**How to use it:** nothing to switch on. While the station flies the real
arm (after TURN ARM ON or SWITCH TO REAL ARM: `/station/arm/power` ON or
ON_PARKED), the station's `tag_objects` puts every tagged
thing its cameras can place on `/objects`, as `tag_<n>`, and PATH, the
right-click menus and the ARM VIEW take them as they take the twin's
blocks. Its log, `${TMPDIR:-/tmp}/arm_station_tag_objects.log`, says every
5 s what it has placed, from which camera, and how far off it may be. For
a teacher's object to be pickable it needs a 3D model, and where its tag
is on it (below); the test cube, tag 501, has its box in `tags.yaml`
already: stand it **tag up**.

**Where the tag is on the thing.** The operator, 2026-10-29: "earlier we
asssociated fiducial tags with cad objects with that dropdown in options --
but i dont think we actually made a way to say where the tag exists on teh
model itself so you knowwher the model is relative to the tag". Right: the
dropdown named a face, and took the tag as centred on it, but said nothing
of which way the tag was turned, so the model's heading was unknown. OBJECTS
AND TAGS (OPTIONS, the PIN) now asks three things under the 3D model, in
the model's own axes as the CAD program drew them (top +Z, back +Y, right
+X):

- **the face** the tag is on, as before;
- **which way the tag's printed top points**, along that face: one of the
  four faces beside it, "(the usual way)" marked: towards the top for a
  tag on a side, the back for one on top, the front for one underneath;
- **its centre from the face's centre**, mm right and mm up, as someone
  looking straight at the tag sees them. Usually 0 and 0; one past the
  face's edge is refused, in those words.

`object.json` gains `tag_up`, `tag_offset_mm` and `model_centre_mm` (the
model's box centre, which the store works out, so the ARM VIEW can draw the
mesh on its box); older files read as centred, the usual way. A
`tags.yaml` entry can say the same (`box_mm`, `face`, `up`, `offset_mm`).
`arm_vision/placement.py` is the one definition.

**A thing stands upright.** The thing's box is set level, turned as the
tag says, and placed so the tag's measured centre stays where it was
seen: the planner takes things as boxes standing on their bottoms and
turned about the vertical only, and a small square seen nearly face on can
fit its corners tilted the wrong way (`fiducial-tags.md` s4, the
`ambiguity`), while its centre and its turn in its own plane hold up. So a
thing lying on its side, or a model whose bottom is not its -Z, is placed
wrong.

**Without a model** a teacher's tag is a flat `place` the size of its
printed square with its white margin, 2 mm high: Move to and Put down on,
never Pick up, since nobody has said how big the thing is.

**Which cameras.** A camera is used only where TF knows it. On the real
arm that is the arm camera, `wrist_optical_frame`, which follows the
joints (the flange mount, `fiducial-tags.md` s9). The overhead camera has
no place in the description yet: its tags are logged once ("no place for
'overhead_optical_frame' in base_link") and left out. An anchor tag at a
measured spot is what would give it one (s5). TF is looked up at the
picture's own stamp, which comes from the camera Pi's clock; if that has no
transform, the latest is used, with a warning once, and that is off by as
much as the arm moved since.

**Which sighting.** A new one replaces the one held if that is older than
0.5 s or less exact, so close up the arm camera's estimate wins, which is
the operator's "marker position might become more accurate the closer the
arm gets", and teleop's legs follow it (s6). A thing out of sight keeps its
last place for 300 s (ESTIMATED): the arm hides it as it reaches for it.
`error_m` is the synthetic worst case for the tag's size in pixels times
its distance (`fiducial-tags.md` s4): ESTIMATED for a real lens, and the
camera's own place (the mount, the joints' 1 degree) is not in it.

**One feeder at a time.** `/station/arm/power` ON or ON_PARKED:
`tag_objects` publishes and `sim_objects` falls quiet; anything else (or
no `arm_power`, as under `run_sim.sh`): the other way round. Without it the
twin, which also runs while the cameras window shows SIMULATION, would put
its blocks on `/objects` beside the real ones.

**Checked on drawn pictures** (`conftest.picture`, blur 0.8, JPEG 85; no
lens, so the arithmetic's limits): a 30 mm cube with tag 501 on top, turned
and moved, under a camera looking down, found by the detector's own code
and placed by `tag_objects.sighting`:

```
yaw   25 lens 0.250 m,  89.6 px: off  0.6 mm (error_m  1.7), heading   25.1, ambiguity 0.01
yaw  -60 lens 0.250 m,  89.6 px: off  0.6 mm (error_m  1.7), heading  -59.9, ambiguity 0.03
yaw   10 lens 0.385 m,  58.0 px: off  1.5 mm (error_m  4.4), heading    9.9, ambiguity 0.37
yaw   80 lens 0.535 m,  41.9 px: off  0.9 mm (error_m 13.1), heading   80.2, ambiguity 0.21
```

**Checked on a private domain** (96, 2026-10-29): the installed
`tag_objects` and `sim_objects`, fed tag 501 at 0.2 m from a camera 0.3 m
up, a one-block scene, and each power state in turn. What `/objects`
carried in each 3 s:

```
  4.0s  no power message {('red_block<sim>',): 2014}
  8.0s  OFF             {('red_block<sim>',): 5049}
 12.1s  ON              {('tag_501<wrist>',): 15}
 12.1s                  last: tag_501 kind object from wrist at (0.200, 0.000, 0.085) size 0.030 error 1.5 mm
 15.3s  ON, tags stop   {('tag_501<wrist>',): 11}
 19.3s  ON_SCREEN       {('red_block<sim>',): 5153}
```

(The block's count is the fake scene's rate, not the twin's.) Its first
warning, before the TF had arrived, said the camera's tags were "not put on
/objects" and was never taken back; it now says when the camera is found.

**Tests**: `arm_vision`'s `test_placement.py` 39 (every face and turn, the
offset, levelling) and `test_tag_objects.py` 18 (the catalog, the specs,
the sightings, the power gate, the drawn cube); the station's
`test_object_placement.py` 10 (`object.json`, the store, the editor, read
back by `arm_vision`) and two in `test_station_launcher.py`; two in
`arm_gazebo`'s `test_sim_objects.py`. Fourteen negative controls on copies,
each caught, once the copies' own unbroken runs passed: two tests had
asserted `/src/arm_station/` in a path, which a copy changes (they now
assert the path they inserted), and the rig's own first import took the
installed `arm_vision`. The station's tests now take `arm_vision` from
`src/` for the whole run (`test/conftest.py`), since `objects/model.py`
imports it. Suites: station 2221, `arm_vision` 115 and 1 skipped,
`arm_gazebo` 236.

**Not done**: a real picture. The first real check needs the real arm on
and the test cube, tag up, under the arm camera; it needs no motion, only
the log. Then the arm camera's mount checked with a tag at a measured spot,
the overhead camera's anchor tag, and the first assisted motion on the real
arm, each with the operator's written go-ahead (s5).

## 11. Close enough, and Follow a path in the mode list (2026-10-30)

The operator flew Block Tower Training on the screen arm, then the test
cube on the real arm, the night of 2026-10-29, and asked for these:

- "like there is a joint control and head mode, assisted should be its own
  mode in that drop down as well. when clicked, it should automatically
  open the path panel in teh views window"
- "the fly by the hand button is not necessary in the path pane, but maybe
  an exit button for this path/waypoint mode that closes the path panel and
  switches to the point head mode as default. note that this gets rid of
  waypoints, but leaving panel open and changeing dropdown in control pane
  to a new mode does not get rid of waypoints"
- "the arm seems to get stuck anytime it tries to pick up blocks in
  simulation. in hind sight, maybe dont make picking up objects a waypoint
  option -- maybe just traveling close enough to switch to manual control
  to pick them up is fine"
- "there should be something that somehow implies that the current selected
  waypoint is the next destination to head towards -- maybe like have a "go
  to ->" caption that moves to be next to each of the selected waypoints",
  and "the list of waypoints should be labeled intuitively -- ... something
  that implies steps in a path"
- "the test cube shows up in the 3d sim view when i wave it in front of the
  arm camera, but the arm does not move toward it when i add it as a
  waypoint", and "the cube does not show up in teh sim views in teh views
  window"

**How to use it now:**

1. In CONTROLS, pick **Follow a path** in the mode list. PATH opens beside
   the cameras.
2. Add the steps: right-click a thing in a camera view, **Go to ...**; or
   pick it at the bottom of PATH and **ADD**. A mission may bring them.
3. Push "Along the path" forward (**Superseded 2026-11-11**: Forward and
   back, section 17). The arm goes to the step marked
   **GO TO ➜** and stops near it: above it, pointing down, or, where it
   cannot point straight down over it, tilted towards it from nearer.
4. To pick it up, choose **Point the head** in the mode list and fly the
   rest by hand. The steps stay. Choose **Follow a path** again: the arm
   carries what it holds to the next step. **REACHED** says a step is done;
   **PREVIOUS** and **NEXT** at any time.
5. **EXIT PATH** takes the steps away, shuts PATH, and puts the arm in
   Point the head.

**What the logs said.** The screen arm's teleop, 2026-10-29 23:47 to
00:03 (`~/.ros/log/python3_275449_1793331799166.log`): five plans again in
about 5 s as the jaws went down to the red block, and the last of them:

```
[INFO] [1793332098.462154482] [cartesian_teleop]: assisted mode: red_block is 12 mm from where its leg was planned; planning again from here
[WARN] [1793332099.676419176] [cartesian_teleop]: assisted mode: no way to red_block: the jaws cannot get low enough round red_block inside the enclosure
[WARN] [1793332384.183058336] [cartesian_teleop]: assisted mode: no way to blue_block: the arm cannot point straight down above blue_block
```

Each block moved 5 to 12 mm while the jaws came down to it, pushed by
them as far as the log can say (the twin's own log was not read), and each
move planned the leg again from lower, until none was left. The real arm,
00:07, the walls switched off since 00:05:49
(`~/.ros/log/python3_283704_1793333045703.log`): `tag_objects` placed the
cube at (0.287, -0.070, 0.003) +/-1 mm, steadily from 00:06:48 to at least
00:11:13 (its log, since cleared from `/tmp`), and teleop said

```
[WARN] [1793333236.074344519] [cartesian_teleop]: assisted mode: no way to tag_501: the arm cannot point straight down above tag_501
```

**Measured on the URDF** (the station's description: flexible gripper, the
arm camera, tcp; offscreen, 2026-10-30): the heights the tcp reaches
pointing straight down, tried at 0.03, 0.05 ... 0.15 m, walls on or off
alike:

```
0.200 m out: 0.03-0.15      0.260 m out: 0.03-0.07
0.220 m out: 0.03-0.13      0.280 m out: 0.03
0.240 m out: 0.03-0.11      0.295 m out: none
```

The cube was 0.295 m out.

**Changed** (`99e6c55` in teleop):

- **A GO TO the arm cannot point straight down over looks at it from
  nearer the base** (`assist.py`, its docstring): the head tipped out 15,
  30, 45 or 60 deg towards it, 60, 90 or 120 mm back along its axis from
  the thing's top centre, the closest first. The way there keeps the tcp
  over the things as before, to a point back along that axis, then
  straight in. PICK UP and PUT DOWN still point straight down or are
  refused. Probed on the same description, from the screen arm's start:

  ```
  the cube, (0.287, -0.070, 0.003)   walls on : 45 deg, 60 mm from its top, planned in 0.25 s
                                     walls off: 15 deg, 60 mm, 0.12 s
  (0.32, 0, 0.015)                   walls on : 60 deg, 90 mm, 0.39 s;  off: 15 deg, 60 mm
  (0.26, 0.10, 0.015)                either   : 15 deg, 60 mm, 0.13 s
  (0.45, 0, 0.015)                   walls on : refused, "tag_501 is out of the arm's reach"
                                     walls off: 60 deg, 90 mm, 0.28 s
  ```

  Each arrival's tool axis passed within 0.1 mm of the top centre.
- **`set_mode` takes ASSIST**, with or without steps; a list cleared in
  ASSIST leaves the arm there with nothing to do. Button 3 still wants a
  list.
- **A thing picked up by hand is carried**: the one `/objects` says is held
  (the twin's truth), or an object whose box the tcp is inside (a cube the
  arm camera places round the jaws). It is left out of what a leg flies
  round, and how far it hangs is measured from where it is. A step to the
  thing in the jaws is refused as such.

**Changed in the station**: Follow a path in the mode list
(`default.yaml`'s `hidden_modes`, `control_panel.MODE_LABELS`), which opens
PATH whether picked or reported by the arm (`CamerasView.mode_chosen`);
PATH (`ui/waypoints_panel.py`): EXIT PATH, no FLY BY HAND, FOLLOW THE PATH
shown only while not following, STEPS ALONG THE PATH, rows "Step 2: Pad",
GO TO ➜ beside the step teleop is going to (each row's icon, one width, so
it moves down the list), ✓ and ✗, and the list's own selection (for ▲ ▼
DELETE) an outline, not a fill, so it does not read as the destination;
GO TO only, in PATH, the right-click menus ("Go to Red block", "Remove step
1") and the mission editor (`assist/waypoints.py`'s `OFFERED`); Block Tower
Training's six steps as GO TOs.

**What this does not do yet:**

- **The real arm's tagged things are not in the SIMULATION views.** The
  twin draws its mission scene only; `/objects` from the tags reaches the
  ARM VIEW and PATH, not the twin's Gazebo. Copying them into the twin, as
  things nothing collides with, would put them in those views and their
  right-click menus. Not built.
- **A cube picked up out of the arm camera's sight stays where it was
  last seen** for 300 s, as an obstacle: `tag_objects` knows nothing of the
  jaws. Only a cube seen in the jaws, placed round the tcp, counts as held.
- **A step can show no ✗ until it is tried**: the check of every step
  (`reachable`) ignores the walls, as it did before; the leg's plan does
  not.
- **Two things seen in the logs, not looked into**: the arm camera's
  pictures came stamped about 1 h 49 min before the OptiPlex's clock
  (`tag_objects`' first warning, 00:05:08), so every
  sighting was placed with the arm's latest pose (the warning in s10: off
  by however far the arm moved since the picture); and if the cube stood
  on the table, its centre belonged at 0.015 m, not 0.003 m, which would
  put the arm camera's placing 12 mm low (the mount check of s5).
- Not yet used from the desktop icon, nor on the real arm.

**Tests**: `arm_teleop`'s `test_assist.py` 38 (8 new, 1 rewritten) and the
mode list in `test_set_topics.py`; the station's `test_waypoints_panel.py`,
`test_waypoint_picking.py`, `test_mission_waypoints.py`,
`test_control_panel.py` and `test_control_schemes.py`. Negative controls on
copies: nine in teleop, each caught after two tests were tightened (an
arrival left back along the axis, and the held flag read from `/objects`);
twelve in the station, each caught.

## 12. Forward and back, and Previous and Next in the controls (2026-10-30)

The operator, after trying section 11 in the simulation: "i dont like the
fly by teh hand button in the assisted mode control panel - please
remove. also, instead of having "reached" maybe show next and previous
waypoint buttons, along with current target. also, in the sim, when going
to a specific target, the arm stops in front of it, which is good. can we
add a forward/backward joystick like in point the head to the assisted
pane so , once the arm has moved to its position along the path, the user
can jus direct the arm forward until they are in gripping distance with
the block."

**The controls in Follow a path now**: Along the path, **Forward and
back**, Open and close, **Going to** ("Step 3 of 6: Green block"), and
**◀ Previous** and **Next ▶** under STOP. No Reached, no Fly by hand.
PATH lost its REACHED as well, for the same reason.

- **Forward and back** (`/joy` axis 1 in ASSIST, `assist_approach`) moves
  the tool along its own axis, as Point the head's does, at the stick's
  speed or what the joints' step ceiling allows of it, and only once the
  arm has arrived at the step. Going straight down over a block the elbow
  limits it: the full step at Normal needs joint 3 at 2.8 times its
  ceiling (measured offscreen, 2026-10-30), so it goes about a third as
  fast as Point the head's would in the open. Each pose goes on the end of
  the leg, so Along the path back retraces it, and a leg gone closer on no
  longer follows its target, or a closer look would pull the arm back out.
  The tcp's floor and the body guard stop it, whichever comes first; over
  the red block the body guard did, at 0.054 m. **Superseded 2026-11-11
  (section 17)**: one Forward and back on axis 0 does both, and back at a
  step comes straight out along the head instead of retracing the path.
- **Next at a step the arm has reached marks it done** (✓ in PATH) and
  goes on to the next; before arriving it only moves the target, as
  before. Previous moves it back.
- **A step whose thing is in the jaws is done** when the arm sets off, so
  picking a block up by hand and choosing Follow a path again goes on to
  where it goes, with no Next needed.
- **Going to** is a new control kind, `readout` (`scheme.py`), words the
  station fills in (`ControlPanel.set_readout`), from PATH's
  `target_text`. It stands beside the sliders: a second row of buttons made
  this layout scroll before (s7).

**Tests**: `test_assist.py` 42 (4 new), the contract's new axis; the
station's control panel (2 new), the scheme (1 new), PATH (1 new).
Negative controls on copies: five in teleop and six in the station, each
caught.

## 13. Placing the tag on the model by eye (2026-10-30)

The operator: "in order for the users to determine where the tag is in
relation to teh obj/stl model, could there be an interactive window where
a square representing the tag outline is moved over a view of the stl/obj
to position where it will be on this object?"

**How to use it:** OPTIONS, Objects and tags (the PIN); pick the object,
choose its 3D model, then **PLACE THE TAG ON THE MODEL...** (under the
model's buttons; greyed out with no model). Pick the side the tag is on
(TOP, FRONT, RIGHT, BACK, LEFT, BOTTOM); the model is drawn straight on
from that side, its box's side dashed. Drag the yellow square to where the
tag is; **TURN** turns it a quarter clockwise until ▲ points the way the
printed tag's top does; **CENTRE IT** puts it in the middle. **OK** fills in
the form's face, turn and offset; SAVE keeps them, as before.

- **The view's up is the side's usual one** (the top for a side, the back
  for the top, the front for the bottom) and its right what someone
  looking straight at it sees (`ui/tag_placer.py`). The words under it say
  where the square is as seen there; the form's boxes keep the tag's own
  right and up, so with the tag turned the two read differently.
  `test_tag_placer.py` holds every side and turn against `placement.py`'s
  own `tag_in_box`: the tag's centre it works out is the point the square
  was dropped on, and ▲ is the tag's own top.
- **What is drawn**: the model's triangles (STL, or an OBJ's faces fanned
  into triangles, `shape.triangles`), nearest on top, lighter the nearer
  and the more squarely they face you. Shaded by facing alone, a step seen
  from above was the same grey as the floor under it (seen offscreen).
  The dashed square round the tag is its white margin.
- **The tag is taken to be on the box's side itself**, as `placement.py`
  always has. A tag stuck on a lower step, or in a recess, is as far off
  as it is below that side; nothing here says how far in it is.
- Models over 60,000 triangles are drawn from every k-th (ESTIMATED; no
  big CAD export has been tried).
- **Not yet used by a teacher**, nor on the station's monitor.

**Tests**: `test_tag_placer.py` 33 (the triangles, the views, the drop and
the turn against `tag_in_box`, the mouse, the drawing, the editor). Ten
negative controls on a copy, each caught, after two pixel tests were added
(the ▲ turned the wrong way, and shading by facing alone, which nothing
caught before).

## 14. Jitter near a tagged thing on the real arm (2026-10-30)

The operator: "for the assisted mode on teh real arm, when an object is
approached, once the arm gets close enough, it begins to jitter back and
forth as the move along path joystick is held, which i presume is because
there is a little bit of ambiguity with where the actual fiducial tag is
located, and so the software has to keep updating where "close" is. can we
solve this? one idea i had was to maybe create a small sphere region of
"close enough" in front of teh object where if the arm end is anywhere in
this sphere is considered close enough and the arm does not need to move
more?"

**The run, from teleop's log** (`~/.ros/log/python3_40201_1793366375459.log`,
2026-10-30 09:20 to 09:22, the 08:54 build, so before Forward and back): the
leg was planned again 43 times in 87.6 s. 24 of the 42 gaps are at the rate
limit, 0.6 s, which fits `ASSIST_REPLAN_EVERY_S` (0.5 s) rounded up to
`tag_objects`' next message at 5 Hz. The shifts: median 9 mm, up to 18 mm,
and one of 73 mm. The operator switched the walls off partway, and it went
on. At rest the night before, the same cube's estimate held within about
1 mm (s11), so the estimate moved far more than its resting wobble, and
the leg chased it.

**Not in any log**: the stick, the arm's pose, and where `tag_objects` put
the cube (its log went with `/tmp`). So neither why the estimate moved, nor
whether this leg was straight down or tilted, is known.

**Reproduced offscreen** (2026-10-31: the station's description, a perfect
plant, the stick held full from 80% along a leg for 30 s, and a thing at
block height shifted sideways +/-6 mm every 0.6 s, about the log's size and
rhythm):

```
                            steady target      target shifting
straight down, 0.20 m out   arrives, 0 mm up   not there after 30 s; 3 mm up, 235 tiny up/down reversals, 50 plans
tilted, 0.295 m out         arrives, 0 mm up   60 mm up in all, 47 up/down reversals, 48 plans
```

So the shifts alone make the back and forth, whatever causes them: the
tilted leg reverses about once per plan, and the straight-down one chases
its target and never settles. A first probe's "204 mm moved away" was
mostly the stop itself moving (`station-gui-testing.md` s4).

**Why the estimate moved is not known. One candidate, ESTIMATED**: the arm
camera's pictures are stamped about 1 h 49 min behind the OptiPlex's clock
(s11), so `tag_objects` places each sighting with the arm's pose now, not
when the picture was taken (s10's warning). While the arm moves, a sighting
is off by how far the camera moved since its picture. Nothing has measured
that. The operator's own idea, the tag's pose being uncertain close up, is
not ruled out either.

**Proposed to the operator (2026-10-30), waiting for their go-ahead:**

1. their "close enough" sphere: within about 3 cm (ESTIMATED) of the leg's
   end the target is frozen, and Forward and back does the rest. It works
   whatever moves the estimate, since it stops the re-planning this run
   shows; **built 2026-11-10, section 16**;
2. `tag_objects` keeps the last sighting taken while the camera was still,
   so a moving arm cannot move the thing;
3. a leg planned again keeps the tilt and distance it had chosen;
4. later, the camera Pi's clock: looked at first, and changed only with the
   operator's say.

The first check, whichever is built: keep `tag_objects`' log from such an
approach, out of `/tmp`, beside teleop's "planning again" lines.

## 15. The first step switches Follow a path on (2026-11-10)

The operator: "if a path is selected for the assisted mode gui (like go to
object x), tehn it should (initially) automatically switch to assisted
mode, although the user can switch off assisted mode manually".

**What the operator sees:** with the arm in Point the head (or One joint),
right-click a thing, **Go to ...**: PATH opens with Step 1, and the
controls change to Follow a path. Pick Point the head again and add more
steps: the mode stays where it was picked. CLEAR ALL or EXIT PATH, then a
new first step, and it switches again.

- **The trigger is the list going from no steps to some**
  (`ui/waypoints_panel.py`, `mode_wanted`): a right-click's Go to, ADD,
  and a mission that brings its steps (`load`, stage 4) alike. A mission's
  list replacing another never empty is not a first step.
- **Only from a mode flown by hand** (`FOLLOW_FROM`: Fly the hand, Point
  the head, One joint). Going home, Parking and Scanning the room are the
  arm moving on its own and are left to finish, and with no mode reported
  yet nothing is asked. A first step added then does not switch later.
- **It asks as the mode list does** (`ControlPanel.request_mode`,
  `/arm_teleop/set_mode`), after the plan has been sent, and the controls
  change only when teleop reports ASSIST. Nothing moves until "Along the
  path" is pushed. One joint into ASSIST is a door button 3 refuses
  ("assisted mode starts from flying the arm") and set_mode, the mode
  list's own, takes.
- **Wiring** (`station_app.py`): PATH reads the mode from the panel's
  `mode_shown`, seeded with `panel.mode`, so nothing is missed for being
  connected after `bridge.start()`. That is argued, not measured: the
  panel's own slot is connected before `bridge.start()`, and an emit
  reaches only the slots connected at that moment (`station-gui-testing.md`
  s4, 2026-10-31, which measured that); the seed covers a report the panel
  drew before PATH was connected.

**Tests**: `test_waypoints_panel.py`, 12 new (32 in all), one with the
real CONTROLS and the right-click menu. Negative controls on a scratch
copy, the unbroken copy passing first: no request, a request on every
change, Going home / Parking / a scan included, One joint left out, a
second path never switching, and the mode sent before the plan; each
caught. The station suite: 2717 passed. **Not yet used from the desktop
icon, nor on the real arm.**

**Installed** by a peer's build, `log/build_2026-11-11_00-03-02`
(`55e0d70`): the installed `waypoints_panel.py` and `station_app.py` are
the same bytes as `src/` (`cmp`, 2026-11-11).

**Lessons (2026-11-11):**

- **The three lines in `station_app.py` are not under test.**
  `test_a_right_click_go_to_asks_the_control_panel` wires a real
  ControlPanel to PATH as `main()` does, by copying those lines, so it
  tests the copy. Moving or deleting them in `main()` would pass every
  test. A source-order check like
  `test_the_station_listens_for_the_ready_before_it_subscribes` would hold
  them; not written.
- **Two sessions both meant to append a "section 15" here**, this one and
  the Forward and back session (section 16). A third session, which each
  had told what it would add, saw the clash. The section already written
  was committed first (`97b9385`), and the other went in after it as 16
  (`ed39403`). CLAUDE.md, "Claim a decision number", now says the same of
  section numbers.

## 16. Forward and back did nothing on the real arm (2026-11-10)

The operator, on the real arm: "the forward and backward joystick does
not work in assisted mode..."

**The log** (teleop's `~/.ros/log/python3_113846_1794366834632.log`,
started 22:13:53 beside `mycobot_bridge`, so the real arm): Follow a path
from 22:32:06 to 22:35:52, going to tag_501. Its leg was planned again 16
times by 22:32:47, 41 s in, the estimate 5 to 20 mm from where the leg had
been planned (median 13 mm), 0.6 to 13.6 s apart, 12 of the 15 gaps 2.0 s or
less (to 0.1 s); none after that. Not in the log: which input was used (the F310 was
plugged in), the stick, or whether the arm had arrived.

**Why that stops Forward and back.** It acts only at a step the arm has
arrived at (section 12), and a leg planned again starts from where the arm
is, un-arrived ("push forward to go to tag_501"). Offscreen, on the
station's description: arrived over the red block, the block moved 8 mm,
then Forward and back held full for 30 ticks: 0.0 mm along the tool, and
the phase back to travelling. With the fix, 8.2 mm.

**The fix is the operator's "close enough" sphere** (section 14's first
proposal). Within `ASSIST_CLOSE_ENOUGH`, 3 cm (ESTIMATED), of where its leg
ends, by the tcp's distance, a leg no longer follows its target, so an
arrival holds and Forward and back does the rest. Further out it still
follows a better estimate (section 6). A thing gone into the jaws still
goes through, so its step is done as before (section 12). Teleop logs "but
the arm is close: keeping the leg", throttled to 5 s. Whether this also
ends section 14's back and forth close in was not run.

**The gamepad had no Forward and back in Follow a path**: `f310.yaml`'s
ASSIST gave the left stick's up and down to Along the path and nothing to
`assist_approach`. It is the right stick's up and down now, as in Point
the head, where LT is held for it. (**Superseded 2026-11-11**, section 17:
the left stick is Move and the right stick's up and down the one Forward
and back.)

**The control panel has no Follow a path at all**: `panel.yaml` has no
ASSIST layout, so in that mode the panel does nothing. Not changed here.

**Tests**: `test_assist.py` 43: one new, which failed on the code before
the fix, and "an arrived leg follows a closer look" replaced by its
opposite, planned again 3.5 cm out and not 2.5 cm out. `test_gamepad.py`
89, one new. Negative controls, the radius patched in memory into the
module the tests ran (its path printed): 4 cm and 2 cm, each caught by the
boundary test; and without the jaws' exception
`test_a_block_picked_up_by_hand_is_carried_not_flown_round` failed. The
`arm_teleop` suite: 896 passed, 1 skipped, and 1 failed,
`test_jetson_relay_bus.py`'s bus-port default, from a peer session's
uncommitted change to `scripts/jetson_relay.py`. Built into the install
2026-11-11 00:03 by another session, at the user's word, with the
station closed (`55e0d70`, `log/build_2026-11-11_00-03-02`). **Not yet
flown on the real arm.** Lessons: `station-gui-testing.md` s4,
2026-11-10.

## 17. One Forward and back, and Move, in Follow a path (2026-11-11)

The operator: "for the assisted mode, when the gripper gets to a position
where forward/backward is enabled, the claw is not aligned well enough so
the gripper cannot move straight down to pick up the object. could we
maybe have forward/back on the joystick ... do fully assisted when far
away, but when close do simple forward/back? and then the other joystick
always does what the "move" joystick does in point the head (that is, up
down and left right, so the kid can align themselves as necessary?)"

**What the operator sees in Follow a path:**

| | On screen | F310 | Keyboard |
|---|---|---|---|
| **Move** (left/right, up/down in the arm camera's picture) | the Move stick, as in Point the head | left stick, no trigger | a/d, q/e |
| **Forward and back** | the slider beside it | right stick up/down, no trigger | w/s |

The sliders Along the path and the old Forward and back are gone; the
F310's sticks are Point the head's LT layer, with no trigger to hold.
Open, Close, Going to, Previous and Next are as they were.

1. **Forward goes along the path** to the step, and back along it, as
   Along the path did.
2. **Arriving stops the arm**, even with the stick held. Let go, and from
   then on Forward and back goes **straight along the head** (the tool's own
   axis), both ways: back comes straight out past where the leg stopped,
   no longer back along the path. This lasts until **Next** or **Previous**
   (or leaving the mode), which plans the next leg from wherever the arm
   is.
3. **Move works at any time** except the moment the way is being worked
   out: it slides the head in the camera's picture, as Point the head's
   does, holding the head's angle. At a step, that is the lining up the
   operator asked for, and the leg then stops following a better estimate
   of the thing, which would otherwise pull the jaws back to the leg's stop
   (a test slid the jaws more than 3.5 cm from the stop, past section
   16's 3 cm, then moved the block 10 mm: not planned again).
4. **Move before arriving takes the arm off its path.** PATH's line says
   "moved by hand: push forward to go to ... from here"; forward then plans
   the way again from where the arm is and goes on along it. Back does
   nothing until then. The same rule covers a blocked step ("cannot get
   to"): Move still works, and forward tries the plan again once the arm
   has moved, not on every push.
5. **Forward held into the floor while Move is pushed** goes on as Move
   alone, so the jaws can be slid along a block when held down on it;
   the blocked light stays on.

**Measured on the station's description** (flexible gripper, the arducam
on the flange, tcp; offscreen, 2026-11-11): the camera's line of sight is
the tool's axis, 0.0 deg apart, so Forward and back here goes the same way
as Point the head's, and Move's two ways are square to it. Move's speed is
Point the head's, or as much of it as the joints' step ceiling allows, as
Forward and back's has been since section 12; the tests hold each Move
direction above 0.3 of the stick's speed at the red block's hover.

**Changed** (`arm_teleop`): `cartesian_teleop`'s `_tick_assist`, and
`_assist_by_hand` in place of `_assist_approach`, which no longer adds its
poses to the leg; `AXIS_ASSIST_SIDE` and `AXIS_ASSIST_UP` (axes 1 and 2,
Point the head's own), `ASSIST_OFF_LEG` (1e-6 rad: the command that far
from the leg's pose is off it), `ASSIST_STILL`. The contract: axis 1 in
ASSIST is `linear_y`, axis 2 `linear_z`, and `assist_approach` is gone.
**In the station** (`arm_station`): `default.yaml`'s ASSIST layout and
`f310.yaml`'s ASSIST sticks.

**One side effect, argued, not measured**: an arm whose command was moved
under a leg some other way (teleop adopting the measured pose when the arm
is not following) is off its leg too, so forward plans again from there
rather than jumping back onto the leg.

**What this does not do yet:**

- **Not built into the install** (both packages are copied in, so the
  icon runs the old controls until `colcon build --packages-select
  arm_teleop arm_station`, with the station closed); **not flown** on the
  screen arm, the twin or the real arm.
- The physical control panel still has no Follow a path (section 16).
- Whether a child finds "stop at the step, let go, push again" natural is
  for the operator to say: the stop is there so a held stick does not
  carry the jaws on down past where they should be lined up.

**Tests**: `test_assist.py` 47 (43 before; 4 new: Move once there, the
stop on arriving, Move before arriving, a blocked step; 5 changed, for the
one stick and back coming straight out); `test_joy_contract.py` 1 new;
`test_gamepad.py` 1 and `test_waypoints_panel.py` 2 rewritten for the new
layouts; `test_control_panel.py`'s no-scroll check at the station's size
covers the new ASSIST page. Negative controls on a scratch copy, the
unbroken copy passing first (100 passed): no stop on arriving, Move not
freezing the leg, no off-the-leg check, no Move-alone fallback, a re-plan
on every push, Move's two axes swapped, Move in the gripper's frame rather
than the camera's, and back at a step retracing the path: each caught.
The `arm_teleop` suite on the final code: 921 passed, 1 skipped. The
`arm_station` suite: 2781 passed, run with peers' uncommitted files in
the tree (mission songs, the contact-stop switch), before they committed.

**Lessons (2026-11-11):**

- **A peer's hunk went missing in a file both sessions were editing.**
  The contact-stop session was in `cartesian_teleop.py` at the same time;
  one of its five hunks vanished during this session's Edit-tool edits,
  and it put the hunk back. From then on each session counted the other's
  names after every write. Committed apart: the peer staged HEAD plus its
  hunks (`d7eb1e8`), and this commit is what was left. CLAUDE.md, "Write
  a shared file by rename", now says it.
- **A count from pytest is not a count of `def` lines**: the edit
  script's gate expected 43 tests, the number section 16 gives, and the
  file has 42 `def`s (one test is parametrized). And `'closer' not in t`
  fired on a test name the edit keeps. Both stopped before writing.
- More, on the test harness and on staging a shared file's hunks:
  `station-gui-testing.md` s4, 2026-11-11.

## 18. Looking for a thing only a fixed camera has seen (D-075, 2026-11-18)

> Built and tested offscreen, against a live teleop with a perfect plant.
> Not flown: on the screen arm every thing is on `/objects`, so this never
> comes up there, and it has not been run on the real arm.

The operator, 2026-11-18 (`corner-camera-direction-handoff.md`, part 4,
and their answers to it): send the arm to where a corner camera saw a
thing, so the arm camera can see it and place it exactly; "if not
nearby, give an alert and give student option to click to go to manual
mode or give option to look around ... if next look around doesnt work,
repeat". A student could already right-click a tag a corner camera's
tile has outlined into "Go to ..." (s8). Until now teleop refused that
step ("tag_501 is not where anything can see it"), because only the arm
camera's things are on `/objects` (D-070).

1. **The arm goes to look.** Teleop reads `/objects/vicinity` too. A step
   whose thing is only there gets LOOK legs (`assist.LOOK`). Each goes to
   above a spot, pointing straight down, from as high as the arm can
   (`LOOK_CLEAR`, 0.12 m over the thing's top at best). Past where it can
   point straight down, it looks at the spot tilted, from nearer the base,
   as a GO TO does. It moves only while the stick is held forward, like
   every leg. The first spot is the rough place.
2. **It waits there** `ASSIST_LOOK_WAIT_S` (1.5 s, ESTIMATED) for the arm
   camera to put the thing on `/objects`. If it does, the step's own leg is
   planned from where the arm is, and the step goes on as any GO TO.
3. **If not, an alert.** Teleop's phase is `not_found`, and its words are
   `tag_501 was not where the arm looked: LOOK AROUND, or FLY IT YOURSELF`.
   PATH shows those two buttons under them. FLY IT YOURSELF is
   `assisted_toggle`: the arm is the student's, and going on in Follow a
   path looks again from the rough place. LOOK AROUND is `/joy` button 23,
   `assist_look`: the next ring of spots, each round `LOOK_RING_M` (0.10 m)
   further out. A round has 6, 12, 18 ... spots, going round from the side
   towards the base, with those past the walls left out. The arm visits
   them one after another while the stick is held, waiting at each, and
   then the alert comes again. With no ring left inside the walls it says
   `... was not found anywhere the arm looked: FLY IT YOURSELF`.
4. **A rough place only aims the camera.** It is never where a step's leg
   ends, and a step to a thing only roughly placed is not marked
   unreachable. A spot the arm cannot look from is passed over.

**Measured on the live teleop** (2026-11-18, a probe on the test harness,
the rough place at (0.22, -0.08) m, 0.234 m from the base): the arm
looked from straight above it, the tcp 0.12 m up, where a GO TO's hover
is 0.09 m, and 0.095 m with a LOOK's height taken as a GO TO's (a
negative control). LOOK AROUND's first ring was six spots 0.10 m out.
Three were looked at from straight above at 0.145-0.15 m. The three
past pointing straight down (0.30-0.33 m from the base) were looked at
tilted 15-30 degrees, from 1.5-3 cm nearer the base. The arm camera
sees about 0.1 m each way on the floor from there (its 62 degrees
across, from the description, ESTIMATED), which is what `LOOK_RING_M`
is set from. Whether a real tag is found from these spots is not
measured.

**Rejected:** the arm looking around by itself once the thing was not at
the rough place (the operator chose to be asked); a topic of PATH's own
for LOOK AROUND (contracts s1: PATH's buttons are `/joy` buttons); the
spots following the rough place while looking (they are fixed when the
looking begins, and a fixed camera's place jitters).

| What | Where |
|---|---|
| The LOOK leg, the spots, the rounds | `assist.py`: `LOOK`, `LOOK_CLEAR`, `LOOK_RING_M`, `look_spots`, `rings_left`, `Look`, `PHASE_LOOKING`, `PHASE_NOT_FOUND` |
| Teleop's side | `cartesian_teleop.py`: `_on_vicinity`, `_start_look`, `_plan_look`, `_look_not_found`, `_assist_look_around`, `ASSIST_LOOK_WAIT_S`, `BUTTON_ASSIST_LOOK` |
| The button | `joy_contract.yaml`: 23, `assist_look` |
| The alert | `ui/waypoints_panel.py`: `LOOK AROUND`, `FLY IT YOURSELF`, shown at `not_found` |

**To try it on the real arm** (it moves the arm: the operator's go-ahead,
and someone watching it, first). Set a tagged block where a corner
camera sees it and the arm camera does not. Right-click it in that
camera's tile and choose Go to ..., then hold forward: the arm goes to
look, and PATH says `looking for tag_N`. With the block within about
0.1 m of its rough place it should be found (not measured), and the
arm goes on to it.
To see the alert, move the block well away first.

**Tests**: `test_assist.py` 8 new (the spots, the step not unreachable,
the look from above, found, not found and LOOK AROUND, FLY IT YOURSELF,
a spot passed over, LOOK AROUND unasked); `test_waypoints_panel.py` 1
new; `test_joy_contract.py`'s map, and `test_joy_frame.py`'s and
`test_control_panel.py`'s button counts (24), set to the new button.
Eleven negative controls on copies (arm_teleop's unbroken copy 109
passed, arm_station's 35), each caught: no look at all, the arm camera's
find ignored, no next spot after the wait, the step marked unreachable,
a look confirmed as the step, the button not wired, the look kept after
FLY IT YOURSELF, an unlookable spot refusing the step, LOOK AROUND
unasked, a LOOK as high as a GO TO, and the alert's buttons never shown.
From `src/` on a private domain: arm_teleop 962 passed, 1 skipped, and its two linters failed only on a peer's uncommitted `home_route.py`; arm_station
3198 passed, 1 skipped.
