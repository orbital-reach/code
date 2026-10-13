# The RPLIDAR C1

> STATUS: EMPIRICAL — measured on the camera Pi (Pi 4B) with the lidar on the
> powered camera hub, 2026-10-12, and the slice view and point cloud on the
> OptiPlex (sections 9 and 10). Section 7 lists what is still unknown. The
> lidar's taped mount was checked on the arm (yaw -90 deg, section 10).

A Slamtec RPLIDAR C1: a 2D lidar that spins one laser and measures distance
around a single flat circle, ten times a second. It is here to try an idea
(section 8): mount it on the arm so students sweep that circle through the
enclosure and build up a 3D picture of it.

## The short version

| | |
|---|---|
| Plugged into | camera Pi, powered camera hub, second chip port 4 (`usb-0:1.1.4.4`) |
| Device | `/dev/ttyUSB0` today; bind by `/dev/serial/by-path/...1.1.4.4:1.0-port0` |
| Driver | **ours**: `arm_hardware`'s `rplidar_c1` (Python). The apt one cannot scan a C1 |
| Run it | `ros2 launch arm_hardware lidar.launch.xml` (nothing starts it automatically) |
| Publishes | `/lidar/scan`, `sensor_msgs/LaserScan`, frame `lidar_link`, 360 beams |
| Which way | the arrow on its lid is forward (0°, +x), its left is +90°; the cord is behind |
| Measured | 10.13 Hz, every revolution; node 14.5% of one Pi core |
| On screen | camera `lidar` ("Lidar" tile): `ros2 launch arm_lidar lidar_views.launch.xml` on the station host, D-029 |

## 1. Power and the hub

On the hub's second chip, port 4. The hub is self-powered, so the lidar draws
from the hub's brick, not the Pi's (`camera-pipeline.md` section 8).

| | declared (`bMaxPower`) | listed |
|---|---|---|
| each Arducam | 500 mA | - |
| the lidar's USB adapter (Silicon Labs CP2102N, `10c4:ea60`) | 100 mA | 230 mA at 5 V (retail listings; Slamtec's sheet not found) |

The adapter's 100 mA declares less than the lidar is listed to draw, so budget
the 230. Two cameras and the lidar: about 1.25 A. Five cameras and the lidar:
about 2.75 A, which `camera-pipeline.md` section 8 already says needs a 4 A+
brick or two hubs. **The hub brick's rating is not recorded anywhere**; read
its label before adding cameras.

Plugging it in and running every test below, 2026-10-12: both cameras stayed
`configured`, `arm-cameras` stayed `active`, and the Pi logged no
undervoltage. Camera frame drops were NOT checked.

## 2. What the C1 answered

Stdlib scripts piped over SSH, 460800 baud:

- `GET_INFO`: model `0x41`, firmware 1.02, hardware 18, serial
  `D70BE18AC1EA9ED2B29C92F554AF466C`
- `GET_HEALTH`: GOOD, error code 0
- legacy `SCAN` (`A5 20`): descriptor `a5 5a 05 00 00 40 81`, then 5-byte
  samples, about 444 a revolution, none out of step in 4620

**It takes about 2.1 s to start.** Three starts from rest: the descriptor came
back in 3 ms, the first sample 2.04-2.17 s after `SCAN`, the first start flag
0.015-0.065 s after that. Then revolutions every 0.1004 s (median, all three).

**Closing the port does not stop a scan.** `SCAN`, close without `STOP`,
reopen: 35,968 bytes arrived unasked in 3.5 s. After `STOP`: 0 in 1 s. So a
driver killed outright (SIGKILL, a power cut to the Pi but not the hub) leaves
the lidar spinning until something sends `STOP` - our driver does, first thing
on every start - or the hub loses power.

## 3. The apt driver cannot scan a C1

`ros-jazzy-rplidar-ros` 2.1.0 is built on Slamtec's SDK 1.12.0, which predates
the C1, and ships no C1 launch file. Installed on the Pi on 2026-10-12, it read
the serial number, firmware and health, then failed to start a scan. Default
scan mode:

```
[rplidar_node]: Cannot start scan: '80008002'
```

With `scan_mode:=Standard`, the mode the raw `SCAN` above uses:

```
[rplidar_node]: Cannot start scan: '80008000'
```

Both end `Failed to set scan mode`, and the lidar reported GOOD afterwards. The
package is still installed on the Pi and unused: `sudo apt remove
ros-jazzy-rplidar-ros` takes it off. Slamtec's own `sllidar_ros2` names the C1,
but is C++ to build from source on a Pi whose supply sags under CPU load; the
user's call was Python first, and that only if Python proves too slow.

The install itself first failed with `dpkg was interrupted`; that is
`remote-power.md` section 15, and was not the lidar's doing.

## 4. Our driver

`src/arm_hardware/arm_hardware/rplidar_c1.py`. Its docstring has the protocol
and the reasons; in short:

- Sends `STOP`, checks health (an ERROR gets `RESET` and a retry, never a
  scan), logs `GET_INFO`, sends `SCAN`, and cuts the stream into revolutions.
- One `LaserScan` per revolution. Slamtec measures clockwise; ROS
  counter-clockwise, so lidar angle `a` is published at `-a`. Samples go into
  360 one-degree bins, each keeping the sample nearest its centre; an empty bin
  is `inf`.
- Gives the first revolution 5 s (`SPINUP_S`), then restarts the session if 2 s
  (`STALL_S`) pass with none. A missing or unplugged port is retried every
  second.
- `STOP` on every way out of a session, including SIGINT and SIGTERM.
- Stdlib, `rclpy` and `sensor_msgs` only, so it can be piped to the Pi before
  a change is pushed, as `scripts/jetson_relay.py` reaches the arm:

```bash
ssh orbitalreach@192.168.0.246 'source /opt/ros/jazzy/setup.bash; python3 - --ros-args -r __ns:=/lidar' < src/arm_hardware/arm_hardware/rplidar_c1.py
```

The Pi's own checkout was at `3914bf5` (2026-09-30) on 2026-10-12, so it does
not have this driver until it is pulled and built there.

`test/test_rplidar_c1.py` runs the real serial code against `FakeC1`, a fake
lidar on a pseudo-terminal, and decodes against an encoder written separately
from the protocol table. Both negative controls (the angle sign flipped and the
final `STOP` removed; the spin-up allowance removed) were caught, by 6 tests
and 1.

## 5. Measured on the Pi, 2026-10-12

The node piped in as above, on a private localhost-only domain (77), with the
`arm-cameras` service running. 10 s window, after the first scan:

| | |
|---|---|
| scans | 102 in 10.1 s = **10.13 Hz**: every revolution, none dropped |
| arrival gap | 0.080 / 0.100 / 0.104 s (min / median / max) |
| finite beams of 360 | 262 / 291 / 302 |
| node CPU | 1.46 s over 10.1 s = **14.5% of one core** (`/proc/<pid>/stat`) |
| undervoltage | 0 before, 0 after |
| after SIGINT | exit 0; the port then carried 0 unasked bytes in 1 s |

The undervoltage check covers this run only; a 10 s run says nothing about
hours. Whether 14.5% of a core is "too slow" is a judgement for when the Pi
is also streaming five cameras.

**Not yet checked on the real lidar:** the launch file, and SIGTERM. Both were
run against `FakeC1` on the OptiPlex: the launch file installs, starts the
node and publishes `/lidar/scan`; SIGTERM sent to the node's PID got `STOP`
to the fake and exit 0.

**Which way is which, checked 2026-10-12.** A deodorant stick right in front
of the arrow on the lidar's lid (the side away from the cord) read as an arc
0.057-0.068 m out, from -18 to +36 degrees, 0.067 m at 0. Moved to the left
(seen from the cord side, with the arrow pointing away), it read from +71 to
+115 degrees, centred near +93, and its old place went clear. So the arrow is
+x and left is +y, as REP 103 wants, and the driver's `-a` is right. Each
placement is the median of 30 scans. The stick sat inside 7 cm, near the
0.05 m minimum range, and still read cleanly.

## 6. Traps

- **The first live run never published.** The stall timer counted 2 s from
  `SCAN`, the C1 needs ~2.1 s to spin up, and the `STOP` on the way out spun
  it down again, every second. Nothing in the log said why:

  ```
  [lidar.rplidar_c1]: lidar on /dev/ttyUSB0: no revolution for 2.0 s; retrying in 1 s
  ```

  Fixed with `SPINUP_S`; `test_the_motor_spin_up_is_waited_out` pins it.
- **A backgrounded `ros2 launch` in a script: SIGINT is ignored, and SIGTERM
  kills the launch but not its node.** `kill -INT` did nothing (lesson 33 in
  `mycobot-teleop-investigation.md`, re-hit). `kill -TERM` ended the launch
  with exit 143 and passed nothing on: the node ran on, re-parented, still
  holding the port. Signal the node's own PID, or the whole process group
  (Ctrl-C in a terminal does; so does systemd, which signals every process
  in the unit).

## 7. Unknown

- ~~Which way it really turns, and where its 0 degrees is on the body.~~
  **Checked 2026-10-12** (section 5): the arrow is forward, left is +90°.
- **Whether the motor spins at power-on with no driver.** The case is sealed,
  so it cannot be seen. Listen or feel while a scan starts, then re-plug it
  and compare.
- The hub brick's rating (section 1).
- Camera frame drops while the lidar runs.
- The CPU cost with five cameras streaming, and over hours.

## 8. The idea it is for (FORWARD-LOOKING INTENT)

A mount on the arm's end effector, so students move the lidar around the
enclosure, "scan it", and see the point cloud build up - possibly as an extra
view beside the cameras. Notes for whoever designs it, none of them built or
decided:

- **One flat slice per scan.** The 3D picture comes only from moving that
  slice, which is the arm's job, and could be the lesson.
- **Rough detail.** Listed accuracy is +-30 mm, minimum range 0.05 m. Blocks
  will look blurry.
- **Stop and scan.** The lidar is on the Pi and the arm's pose comes from the
  OptiPlex. A scan taken while still needs no agreement between their clocks;
  one taken while moving does, and also per-beam times this driver does not
  give (its docstring says why). Plugging the lidar into the OptiPlex instead
  is the other way out.
- **Weight and cable.** 110 g (listed) before the mount; the cable winds up if
  the wrist turns too far.
- **The view.** A live slice can be drawn as an ordinary image and shown in
  the camera window with nothing new there; the accumulated cloud suits RViz,
  which the station already runs. `/lidar/scan` is not in
  `station-contracts.md`, and should go in before the station reads it.

## 9. The slice view (built 2026-10-12)

`arm_lidar`'s `slice_view` draws each `/lidar/scan` from above and publishes
it as the camera `lidar` (`source: render` in `cameras.yaml`, D-029), so the
cameras window shows it as a tile named "Lidar". Forward, the arrow on the
lid, is up; left is left. Rings every 0.25 m out to `range_m` (1.5 m), and
the last five scans, the older fading, so a moving thing leaves a short
trail. The background is the station theme's `bg_deep`, the colour a tile
letterboxes with.

Measured 2026-10-12, the lidar node on the camera Pi and the view on the
OptiPlex, on a private test domain, one subscriber watching:

| | |
|---|---|
| pictures | 99 in 10.1 s = **9.82 fps** (9.99 in an earlier run), a `camera_info` for every scan |
| CPU | **8.0% of one OptiPlex core**; 24.4% before the dots were stamped all at once |
| frame | 640x480 `rgb8`, `lidar_optical_frame` |

The real cameras panel, built from the source tree's `cameras.yaml` and
rendered offscreen, drew that frame in the Lidar tile and let it be swapped
into the grid. `slice_view` has not yet been seen in the running station:
nothing starts it, and the installed `arm_station` and `arm_description` are
older than this.

**Raw or JPEG?** Raw, for now. A side test the same day, one picture at 10 Hz
to a best-effort subscriber on the same machine: raw (0.9 MB) cost the
publisher 4.5% of a core and the subscriber got 93 of 100; JPEG (28 KB,
encoded every frame) cost 4.9% and arrived 100 of 100. If the tile is ever
seen to skip, switch the camera to `transport: compressed` and publish JPEG.

To start it by hand on the station host, with the lidar node running on the
Pi on the same domain:

```bash
ros2 launch arm_lidar lidar_views.launch.xml
```

## 10. The point cloud, in the ARM VIEW (built 2026-10-12)

The user's call, the same day: the cloud goes in the ARM VIEW's RViz, beside
the arm, rather than in a camera tile; maybe later a cameras-window tab of its
own (D-029, superseded in part). The lidar was taped to the arm to test it:
"the bottom of the lidar is stuck to the bottom of the mounting face of the
arm, and the lidar is pointing in the same direction that the gpio pins on the
top of the arm are facing."

**Three nodes, all on the station host** (`ros2 launch arm_lidar
lidar_views.launch.xml mount:=c1_flange_temp`):

- `lidar_mount` publishes `link6 -> lidar_link` and draws the lidar's body
  and arrow (`/lidar/markers`), from `config/mounts.yaml`. **A stopgap:** a
  TF from this node is invisible to MoveIt and to PARK's clearance, so
  nothing that plans or clamps the arm knows the lidar is there. A permanent
  mount belongs in the URDF.
- `cloud_builder` places each scan in `base_link` and publishes the live
  slice (`/lidar/live`, every scan) and the built cloud (`/lidar/cloud`,
  latched, twice a second when it changed). **CLEAR SCAN**, at the right
  of the ARM VIEW's title, starts it over: the GUI asks on
  `/station/lidar/clear` (contracts section 3), and the button shows only
  while something publishes `/lidar/cloud`. `/lidar/cloud/clear`
  (`std_srvs/Trigger`) does the same from a terminal. Checked on the
  station's graph 2026-10-12: one request, "cleared 1278 points".
- `slice_view`, the tile, as before.

**A scan is kept only once the arm has held still for 0.5 s**, judged from
`/joint_states` (any arm joint more than 0.002 rad from where it settled; the
gripper does not count), and it is placed with the arm's LATEST pose. The
scan's own stamp is never used: it is the camera Pi's clock, the pose is the
OptiPlex's, and the offset between them is not measured (an SSH estimate on
2026-10-12 was useless, its round trips 0.56-2 s). Move, pause, and the
cloud grows. One point per 1 cm voxel, up to 200,000.

`station_arm.rviz` and `view_arm.rviz` gain three displays: **Lidar** (the
body), **LidarCloud** (coloured by height) and **LidarLive** (bright green).
The installed configs are symlinks to `src/`, so the station's RViz shows
them the next time it starts, empty until the lidar runs.

**Measured 2026-10-12**, the real lidar on the Pi and the arm's URDF held at
HOME by a stand-in `/joint_states` (the real arm was not used), private
domain:

| | |
|---|---|
| `/lidar/live` | 82 in 8.0 s (10.3 Hz), 328 points the last, in `base_link` |
| `/lidar/cloud` | 17 updates in 8 s, 1,149 points: one slice, as a still arm should give |
| CLEAR | "cleared 1151 points"; 820 again 1.5 s later, the arm still being still |
| `cloud_builder` CPU | 7.6% of one OptiPlex core |

**Where the lidar really is: the yaw is -90 deg, checked 2026-10-12 two
ways.** The first guess was 0 ("the way the GPIO pins face" could not be
tied to `link6`). The arm was pointing the lidar straight down, its scan
plane level 0.186 m up, joints (deg) 1 -0.5, 2 -2.2, 3 -76.6, 4 -9.3,
5 1.4, 6 0.9.

- **The hand test.** In CARTESIAN ("world") the control triad's red arrow is
  base +x and green is base +y. The operator's hand, really opposite the red
  arrow (base -x), showed along the green one (base +y) under yaw 0: the
  lidar's left drawn as its back, off by -90 deg.
- **The arm's own body.** At that height the slice crosses the arm. The 136
  returns within 0.30 m of the lidar, re-placed under each candidate yaw,
  land 0.051 m from the arm's axis (on its column) only at -90 deg; at 0,
  +90 and 180 deg they sit 0.21-0.33 m out in empty space. After the change,
  the live slice put them at 0.051 m directly.

The scan-plane height (30 mm) is still ESTIMATED.

**The table came out tilted, about 6 deg (2026-10-12, open).** A recording
with the head tilted 48 deg forward held still at four wrist angles (joint 6
at -78, 0.6, 48 and 96 deg) shows the same straight strip in front of the arm
(x 0.23 m) at every angle, sloping 6.3-7.1 deg along y. Anything fixed to the
lidar, crooked tape or a crooked scan plane alike, would have turned with the
wrist, so the lidar sits flat on the flange within about 0.5 deg. The C1's
listed 0-1.5 deg "pitch angle" makes a shallow cone instead, which no wrist
test sees, but it is too small (at most ~5 mm at that strip's 0.19-0.26 m)
and the wrong shape. Left: the arm leaning on the table, or a joint angle
(likely joint 5) reported off. Caveats: the strip is only 27 cm, boxed in by
the lidar's own cord at one end and a drop of 30-50 cm at the other, so it
may not be level table.

**Experiment, at the operator's request:** `mounts.yaml` carries the
smallest mount tilt that levels that strip at wrist 0.6 deg, roll 9.22 deg
and pitch 2.29 deg. From the same recording it is predicted to hold only near
that wrist angle (-5.5 deg at -78, -2.2 at +48, -7.1 at +96). If the live test
agrees, set both back to 0.

**Bug, found on the first run with the real station (2026-10-12, fixed):**
TF keeps the last pose it heard for as long as nothing replaces it. With the
station closed and the arm stack gone, `lookup_transform(..., Time())` still
answered with the pose from before, and the cloud builder kept placing scans
there: 5,246 points were in the cloud when it was cleared, minutes after the
station had closed. Now, once `/joint_states` has been seen, a scan is used
only while the newest is under `fresh_s` (1 s) old; otherwise it is neither
kept nor shown live, and the builder logs:

```
no /joint_states for over 1.0 s: not placing scans (is the arm stack up?)
```

**Trap, re-hit while testing it:** `ros2 run` does not pass a stop signal on
to the program it starts (`mycobot-teleop-investigation.md`, "stop a bridge
by its own PID"). A script that started `robot_state_publisher` through
`ros2 run`, signalled it, then waited, waited until its own timeout killed
everything, and took the results with it. Start the binary itself
(`/opt/ros/jazzy/lib/robot_state_publisher/robot_state_publisher`), and
write results to a file, not only to a pipe.

## 11. The lidar as a tool, and Step & scan (built 2026-10-12, D-031)

**Picked in the station.** The ARM VIEW's TOOL dropdown (Gripper, Lidar,
Nothing) asks `arm_power`, which saves the choice
(`~/.config/arm_station/tool`), takes that tool's PARK pose and restarts the
stack. With Lidar, the stack builds the description with
`lidar_mount:=rplidar_c1` and starts the slice view, the cloud builder and
`lidar_remote`, which runs the driver on the camera Pi over SSH for as long
as the stack runs. No hand-run session is needed any more, and the TF
stopgap (`lidar_mount` node, `mounts.yaml`) is only for a lidar not in the
description.

**PARK with the lidar** is `park_positions_lidar`. Since 2026-10-13 it is the
operator's own resting pose, read from the real arm's `/joint_states`:
[-2.10, -83.40, -73.56, 28.12, 155.12, 151.78] degrees; by FK the lidar stays
>= 16.1 mm off the table all the way down, closest at rest. Superseded: the
first pose, joint4 at 25 deg, >= 23.6 mm by FK and never run on the arm. The
gripper's pose would leave the lidar 2.8 mm into the table.

**Step & scan** (on by default): a held push moves 0.4 s, then holds 1.0 s
for the cloud builder's 0.5 s still wait and a scan, and repeats. Off, the
panel drives normally and every scan with a fresh pose is kept.

**Checked, not on the arm:** `lidar_remote` against the real Pi (9.98 Hz;
SIGTERM to it left the lidar silent, its port free and nothing on the Pi);
the mock stack with `lidar_mount:=rplidar_c1` on a private domain (teleop's
PARK key `lidar`, `lidar_link` 31.7 mm out, turned -90 deg; the Pi's driver
stopped with the stack).

**Traps found building it**, both caught by test_lidar_remote.py before the
Pi: a background job in a bash with no job control gets `/dev/null` for its
stdin, so a watch on the link's stdin saw it close at once; and that watch's
`cat` then held the link's output open after the driver had gone.
