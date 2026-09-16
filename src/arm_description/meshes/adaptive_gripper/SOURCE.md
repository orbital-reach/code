# Adaptive gripper meshes

`base.stl` and the six `{left,right}_{crank,rocker,finger}.stl` are generated
from Elephant Robotics' own ROS description of the myCobot 280 Adaptive
Gripper by `scripts/adaptive_gripper_from_urdf.py`. Don't hand-edit them;
re-run the script. It is deterministic: two runs give byte-identical files.

**Source:** `github.com/elephantrobotics/mycobot_ros2`, commit
`d42ff61a78122c79246623391540d75738b03b23` (branch `humble`, fetched
2026-09-15), directory `mycobot_description/urdf/adaptive_gripper/`: seven
COLLADA meshes exported from Rhino 7 in millimetres, plus
`mycobot_adaptive_gripper.urdf`. The same gripper mounted on the arm is
`mycobot_description/urdf/mycobot_280_m5/mycobot_280_m5_adaptive_gripper.urdf`.

**Licence:** that package's `package.xml` declares BSD. The repository has no
LICENSE file of its own. Check this before making this repository public.

## What was taken, and what was not

Only the **meshes** and the **joint tree** (joint origins, axes, mimic
multipliers). Every other part of Elephant's URDF is unusable:

| Elephant's URDF | problem | here |
|---|---|---|
| no `<inertial>` anywhere | sdformat drops massless links and their joints | ESTIMATED masses totalling the published 110 g |
| effort 1000, velocity 0 | placeholders | ESTIMATED 0.3 N·m, 1.0 rad/s |
| collision = the whole mesh | cartesian_teleop's guard reads primitives only, so the gripper would be invisible to it | one box per link, tested to contain its mesh |
| finger mimic limits ±0.5 rad | the linkage needs 0.74; the fingers would stop part-way, and a joint on its limit freezes in Gazebo | multiplier × driven range, plus 0.01 rad |
| mount `rpy="1.579 0 0"` | 1.579 is not π/2: a 0.47° tilt | exactly the rotation, in the script |
| mount on the gripper frame's origin | 1.85 mm off the LEGO pin pattern that actually locates it | origin at the measured pattern centre |
| driven joint named `gripper_controller` | reads as a controller | `gripper_joint`, like every gripper here |
| standalone file: closed = -0.70 rad | their on-arm URDF and driver say -0.74 | -0.74 |

## What is exact and what is a judgement call

| | how | confidence |
|---|---|---|
| Link shapes | Elephant's meshes, scene transforms and unit applied | exact |
| Linkage | Elephant's joint tree: one driven crank, five mimics | exact as modelled by Elephant. Checked: the fingers stay parallel through the stroke |
| Mounting face and centre | the flat face with the 7-hole LEGO pattern and 4 screw holes; centre of the 7 holes, found by the script | measured |
| Mount distance | 1.7 mm, link6's measured flange face. Elephant's own 34 mm lands 1.68 mm out | two independent measurements agree |
| Closed / open | -0.74 / 0.15 rad: pads 3.57 / 43.45 mm apart | Elephant's range; published maximum opening is 45 mm |
| tcp | centre of the closed pads | judgement: the pads slide 18 mm as they open |
| Masses, speed, effort | see the YAML | estimated |

When the gripper arrives, check the opening at both ends, the 20 mm minimum
the spec sheet mentions, which way round it mounts (`mount_yaw`), and its
weight.
