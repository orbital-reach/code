# Assisted mode

> STATUS: MIXED. **EMPIRICAL** (2026-10-29, the OptiPlex): the object-pose
> topic `/objects`, fed by the twin's truth, checked live on a private twin
> with Block Tower Training; its drawing in the ARM VIEW, tested offscreen
> (the markers built from a live message), **not yet seen in the station's
> RViz**. **FORWARD-LOOKING INTENT**: everything from section 3 on, the
> waypoints and the tag-fed `/objects` for the real arm.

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
4. **Missions that bring their waypoints**, editable as any others.
5. **The real arm**: below.

## 5. To the real arm

The tag localiser above; the overhead camera's place in the enclosure
(an anchor tag); the arm camera's mount checked with a tag at a known spot;
and each first motion only with the operator's written go-ahead.
