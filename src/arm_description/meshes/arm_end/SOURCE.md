# The real arm's printed end: meshes

Generated from the operator's own SolidWorks assembly (2026-11-28) by
`scripts/arm_end_from_solidworks.py`. Don't hand-edit them; re-run the script.
`docs/arm-end.md` has where every number came from and how the reading was
checked.

**Source:** `additional cad/arm end assem/` in the operator's checkout, not
committed: `assem_arm-end_lidar_v1.SLDASM` and `assem_magnet_v1.SLDASM`,
SolidWorks 2015-or-later files, read without SolidWorks. The C1 and camera
models inside them are vendor models the operator placed.

| file | what | frame |
|---|---|---|
| `plate.stl` | the plate, the flashlight's ring, the cable strain relief and its clamp, the two LEGO pins, the camera's four standoffs | `wrist_camera_mount_base` (link6's) |
| `flashlight.stl` | the flashlight | `wrist_camera_mount_base` |
| `camera.stl` | the Arducam board and lens, clustered on a 0.4 mm grid | `wrist_camera_link`, the lens's top at its origin |
| `rplidar_c1.stl` | the C1, clustered on a 0.4 mm grid, moved 2.04 mm down onto its mount | `lidar_body` |
| `lidar_mount.stl` | the intermediate mount, four spacers, the lidar's printed plate | `lidar_body` |
| `magnet.stl` | the magnet's printed post and the magnet at its tip | `magnet_body` |
| `magnet_mount.stl` | the intermediate mount, four spacers, the magnet's printed plate | `magnet_body` |

## What is exact and what is a judgement call

| | how | confidence |
|---|---|---|
| Each part's shape | SolidWorks' display triangles | as SolidWorks draws it |
| Where each part sits on the plate | the assembly's placements | the design, not the print |
| The turn about the flange axis | taken from the camera; checked by the C1's connector | confident |
| The C1 on its mount | the CAD floats it 2.04 mm; drawn resting | confident it rests |
| The detail of the vendor models | vertex clustering | visual only |
