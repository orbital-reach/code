# Flexible gripper meshes

`gripper_base.stl`, `finger_left.stl` and `finger_right.stl` are generated from
Elephant Robotics' own CAD for the myCobot Flexible Gripper by
`scripts/flexible_gripper_from_step.py`. Don't hand-edit them; re-run the script.

**Source:** Elephant Robotics Downloads page (myCobot 280 docs, "Downloads" →
"Accessory 3D Models - myCobot Series" → Flexible gripper), file
`柔性夹爪_230708.STEP` ("flexible gripper"), SolidWorks 2018 export, millimetres:
<https://download.elephantrobotics.com/Product_3d_files/myCobot%20280%20%E9%85%8D%E4%BB%B6/%E6%9F%94%E6%80%A7%E5%A4%B9%E7%88%AA/%E6%9F%94%E6%80%A7%E5%A4%B9%E7%88%AA_230708.STEP>

The STEP was fetched 2026-09-15. Elephant publishes it for customers; it is not
under an open licence. Keep that in mind before making this repository public.

## What is exact and what is a judgement call

The STEP is a simplified export. It is **one fused solid** (housing, both fins
and the linkage together), **frozen in the open pose**. A URDF needs the jaws as
separate moving links, so the script makes the following calls:

| | how | confidence |
|---|---|---|
| Housing mesh | everything inside the housing's D-shaped outline | exact CAD |
| Fin meshes | the triangle between each fin's two long faces | exact CAD |
| Linkage bars | **left out**: they don't move rigidly with either the housing or a fin | omitted |
| Mounting face | the flat bottom with the 7-hole LEGO pin pattern; matches Elephant's installation photo | confident |
| Open pose | as drawn in the STEP; gripping faces lean 45° | exact CAD |
| Closed pose | gripping faces vertical and touching on the centreline, as in Elephant's photos | confident |
| Motion between them | **one rotation per jaw** about a fitted pivot. The real drive is a four-bar linkage, which a URDF joint cannot express; the path between open and closed is approximate | approximate |
| Bracket plates under the fins | a box of estimated height (8 mm); fused into the linkage in the STEP | estimated |
| Red rubber pads | a thin box along each gripping face; the STEP doesn't separate them | visual only |

When the gripper arrives, check the closed pose and the stroke against the
real thing. The four-bar can be modelled properly if Elephant supplies a STEP
with separate parts.

## The half digger (the team's scoop, fitted in the fins' place)

`half_digger_left.stl` and `half_digger_right.stl` are the team's printed
clamshell scoop, one half on each jaw, from their SolidWorks part
`additional cad/half digger 3.0.SLDPRT` (2026-12-01), by
`scripts/half_digger_from_solidworks.py`. Don't hand-edit them; re-run the
script. `fingers` in `config/end_effectors/flexible_gripper.yaml` says which
set the model wears; `fin` puts Elephant's fins and pads back.

The two files are the same part, the second turned half a turn round. The
triangles are SolidWorks' own display tessellation of the part, exact to
that (524 triangles). Where each half sits is not in the CAD:

| | how | confidence |
|---|---|---|
| Shape | the part as drawn: a 2 mm half-cylinder shell, 69 x 42 x 31 mm, with a mounting tab | exact CAD |
| Which way it faces | hollow toward the other jaw, so the two close into one scoop (the parts catalog: "two curved scoop halves close together") | confident |
| Open side, closed | on the plane of the fin's pad face, so the halves' back plates meet on the centreline; the far lips stand 2.5 mm off it each, as drawn | ESTIMATED |
| Tab | its end on the top of the jaw's bracket, where the fin's base was; the tip lands 0.9 mm short of the fin's | ESTIMATED |
| Across | centred on the fin it replaces | ESTIMATED |
| Motion | the fins' pivots and stroke, unchanged | as the fins |

Check it against the real gripper: if the tab sits lower on the linkage, or
the halves meet with a gap, change `place()` in the script and re-run.
