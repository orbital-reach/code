# Assisted mode

> STATUS: MIXED. **EMPIRICAL** (2026-10-29, the OptiPlex): the object-pose
> topic `/objects`, fed by the twin's truth, checked live on a private twin
> with Block Tower Training; its drawing in the ARM VIEW, tested offscreen
> (the markers built from a live message), **not yet seen in the station's
> RViz**. **FORWARD-LOOKING INTENT**: everything from section 3 on, the
> planner, and the tag-fed `/objects` for the real arm.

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

## 3. The planner (next)

Driven only through `/joy`, as everything that moves the arm is (contracts
section 1): buttons reserved for it long ago, **3** manual/assisted, **4**
next step, **5** grasp (contracts section 2). The plan, simplest first:

1. Choose: the object to pick and the place to put it (from a mission
   step, or a tap).
2. Plan, from the object's box and the gripper's tcp: above it, straight
   down, close, straight up, above the place, down, open, up. Through the
   IK and the enclosure guard `cartesian_teleop` already has.
3. Go: holding the button moves along the plan; letting go stops. Nothing
   moves on its own.
4. Look again on the real arm, before the last few centimetres, with the
   arm camera close: the joints fall up to about a degree short
   (`mycobot-hardware.md`), and the camera's mount is hand-measured.

## 4. To the real arm

The tag localiser above; the overhead camera's place in the enclosure
(an anchor tag); the arm camera's mount checked with a tag at a known spot;
and each first motion only with the operator's written go-ahead.
