# The RPLIDAR C1

> STATUS: EMPIRICAL — measured on the camera Pi (Pi 4B) with the lidar on the
> powered camera hub, 2026-10-12, and the slice view and point cloud on the
> OptiPlex (sections 9 and 10). Section 7 lists what is still unknown. The
> lidar's taped mount was checked on the arm (yaw -90 deg, section 10).
> Section 14 (2026-11-02): the operator's new mount, 20.66 mm off the flange
> beside the wrist camera and the flashlight; its arrow (+45 deg), from the
> operator's words, checked by a hand held at its sides.
> Section 12 (2026-10-31, D-054): the scanning modes, the simulated lidar and
> the LIDAR views, measured in tests, offscreen and in a private twin;
> **the automatic scan has not been run on the arm.**
> Section 13 (2026-11-02): the beams drawn in the ARM VIEW, measured in a
> scratch RViz with a stand-in scan, and counted on 1,736 real scans; not
> yet seen from the icon.
> Section 15 (2026-11-02): the simulated lidar was turned 180 deg from where
> the station placed its scans, measured on the station's own scans; fixed
> in the description, not yet seen live.
> Section 16 (2026-11-02): the real C1's scatter measured (about 1 mm), the
> simulated lidar's noise set to it, and the LIDAR menu renamed SCAN OPTIONS.
> Section 17 (2026-11-02): the lidar drawn as it looks, from Slamtec's
> drawing, and its scan plane at the drawing's 29.8 mm.
> Section 12, "Paused at the start" (2026-11-05): the cloud starts paused
> until Record scan; the twin's start-up swing it answers is worked out
> from code and logs, **not measured**.
> Section 18 (2026-11-06): the lidar on the arm's Jetson, beside the
> flashlight's ESP32, read through a relay piped over ssh. Measured with
> scratch scripts and the installed `lidar_remote`; **not yet run from the
> icon.**
> Section 20 (2026-11-21, D-078): the LIDAR side's corner and overhead
> views off (kept in code), a choice to remember only the last 10, 50 or
> 200 sweeps, and an empty cloud sent as the lidar's nodes stop. Tested in
> unit tests, offscreen, with the node run as a process, and in a scratch
> RViz; **not yet seen from the icon.**
> Section 22 (2026-12-04): a scan stopped by the lidar's cord coming out,
> and SCAN THE ROOM refused by the self check. SCAN now turns joint 6
> clear, and the MISSION LOG says when the lidar stops answering and why
> a scan did not start. Tested in unit tests; **not yet run on the arm.**

A Slamtec RPLIDAR C1: a 2D lidar that spins one laser and measures distance
around a single flat circle, ten times a second. It is here to try an idea
(section 8): mount it on the arm so students sweep that circle through the
enclosure and build up a 3D picture of it.

## The short version

| | |
|---|---|
| Plugged into | the arm's Jetson, on the self-powered strip that also holds the flashlight's ESP32. **Which socket is not known now** (the user, 2026-12-01). It was port 2 (`1-2.3.2`) from 2026-11-06 (s18); since 2026-11-16 the wrist and overhead cameras are on the strip's ports 2 and 3 (`camera-pipeline.md` s7, "What fits"), and in s19's run (2026-11-20) the Jetson's kernel saw the lidar at `1-2.3.4.4`, on the strip's second chip. Nothing depends on it: `lidar_relay.py` finds the lidar by its `by-id` name in any socket. Before: camera Pi, powered camera hub, second chip port 4 (`usb-0:1.1.4.4`), and `ARM_LIDAR_ON=pi` uses it again |
| Device | on the Jetson, the one `usb-Silicon_Labs_CP2102N_*` in `/dev/serial/by-id` (s18); on the Pi, `/dev/serial/by-path/...1.1.4.4:1.0-port0` |
| Driver | **ours**: `arm_hardware`'s `rplidar_c1` (Python). The apt one cannot scan a C1 |
| Run it | the station, with Lidar as the TOOL on the real arm (`lidar_remote`, s11, s18); by hand on the Pi, `ros2 launch arm_hardware lidar.launch.xml` |
| Publishes | `/lidar/scan`, `sensor_msgs/LaserScan`, frame `lidar_link`, 360 beams |
| Which way | the arrow on its lid is forward (0°, +x), its left is +90°; the cord is behind |
| Measured | on the Pi 10.13 Hz, every revolution, node 14.5% of one Pi core; on the Jetson 10.05 Hz, every revolution, its relay about 3% of one Jetson core (s18) |
| On screen | camera `lidar` ("Lidar" tile): `ros2 launch arm_lidar lidar_views.launch.xml` on the station host, D-029; since D-054 on the cameras window's LIDAR side, with the cloud from five places (s12) |
| Scanning | Manual, Semi-auto (the old Step & scan) or Automatic, in the ARM VIEW's SCAN OPTIONS menu (LIDAR until 2026-11-02, s16); Automatic is teleop's SCAN (s12, D-054) |
| Simulated | the twin's `gpu_lidar`, `/lidar/sim/scan`, 10.00 Hz, 360 beams; the screen arm scans with it (s12); turned 180 deg until 2026-11-02 (s15) |
| Beams | a see-through fan and 36 rays from the lidar to its returns, in the ARM VIEW, `/lidar/beams` (s13) |

## 1. Power and the hub

**Since 2026-11-06 the lidar is on the arm's Jetson (s18).** This
section is the camera Pi's hub, where it was.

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
ways.** (That was the taped mount. Its successor, section 14, has not had
these two checks yet.) The first guess was 0 ("the way the GPIO pins face" could not be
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
gripper's pose would leave the lidar 2.8 mm into the table. (All with the
lidar taped on the face; on the mount of section 14, 35.0 mm and 17.6 mm up.)

**Step & scan** (on by default): a held push moves 0.4 s, then holds 1.0 s
for the cloud builder's 0.5 s still wait and a scan, and repeats. Off, the
panel drives normally and every scan with a fresh pose is kept.
**Superseded 2026-10-31 (D-054, s12):** it is Semi-auto now, one of three
ways to scan, and with it off (Manual) only still scans are kept.

**Checked, not on the arm:** `lidar_remote` against the real Pi (9.98 Hz;
SIGTERM to it left the lidar silent, its port free and nothing on the Pi);
the mock stack with `lidar_mount:=rplidar_c1` on a private domain (teleop's
PARK key `lidar`, `lidar_link` 31.7 mm out, turned -90 deg; the Pi's driver
stopped with the stack).

**Traps found building it**, both caught by test_lidar_remote.py before the
Pi: a background job in a bash with no job control gets `/dev/null` for its
stdin, so a watch on the link's stdin saw it close at once; and that watch's
`cat` then held the link's output open after the driver had gone.

## 12. Three ways to scan, a simulated lidar, and the LIDAR views (built 2026-10-31, D-054)

**To switch it on, from the icon:**

1. ARM VIEW, **TOOL**: Lidar (it asks for the PIN).
2. Beside it, **SCAN OPTIONS ▾** (LIDAR ▾ until 2026-11-02, s16): Manual
   scan, Semi-auto scan or Automatic scan.
   Semi-auto is ticked until something else is (it was D-031's default).
3. With Automatic ticked, **SCAN THE ROOM** appears beside SCAN OPTIONS ▾. While
   the arm scans it reads **STOP SCAN n%**, and pressing it stops the arm.
4. In the cameras window, **LIDAR** appears beside CAMERAS and SIMULATION
   once the lidar's nodes run. Its own **CLEAR SCAN** shows only while a
   tile there draws the cloud: none since D-078 (s20).

On the arm on the screen the scans come from the simulated lidar, on the
real arm from the real one. Nothing else to set.

### The three ways

The lidar reads well only stopped (the operator: "you need to move slightly,
and then stop"), so in every mode `cloud_builder` keeps a scan only once the
arm has held still 0.5 s. The modes differ in who stops it:

| Mode | Who stops the arm | How |
|---|---|---|
| Manual | the operator | the panel drives normally; stop, and the scans after are kept |
| Semi-auto | the station | D-031's Step & scan: a held push goes out as 0.4 s moves and 1.0 s holds (`lidar_mode.StepGate`) |
| Automatic | the arm | SCAN THE ROOM presses `/joy` 22; teleop's SCAN does the rest (below) |

Before D-054 the unticked Step & scan box kept every scan, moving or not;
`/station/lidar/step_mode` is retired. The choice is kept in
`~/.config/arm_station/lidar_scan_mode`; an old `lidar_step_mode` file is
read once, on as Semi-auto and off as Manual.

### Record and pause (D-059, 2026-11-05)

With the lidar fitted, the gripper's OPEN and CLOSE in CONTROLS say Pause
scan and Record scan (the user: "presing one starts accepting input from
lidar and the other disables input"). `arm_teleop`'s `lidar_teleop` reads
them, as `magnet_teleop` does with the magnet fitted, and asks on
`/lidar/cloud/record`; `cloud_builder` says which on
`/lidar/cloud/recording`, latched, which lights Record scan. Paused, no scan
is added and the cloud is kept; the live slice and the beams go on. SCAN
THE ROOM records too. It starts paused since the same evening (below).
Tested only in unit tests (`test_lidar_teleop.py`, `test_cloud_builder.py`).

**Paused at the start (2026-11-05, the same evening).** The user: "when
the lidar is first opened a wierd point cloud is genrated that does not
resemble the actual environment", and, told the likely cause, asked for
the cloud not to start "until activated by the gui control". So
`cloud_builder` starts paused (its `recording` parameter, now false), on
the screen arm and the real arm alike: after TOOL: Lidar the cloud stays
empty until **Record scan** (CLOSE, from any input), the toggle or SCAN
THE ROOM. The beams and the live slice show from the start, as before.
The toggle (`/joy` 14) now takes "not heard yet" as paused.

The likely cause, worked out from the code and the 21:42 start's logs,
**NOT MEASURED**. The twin's arm appears with every joint at 0, straight
up (`twin_description.py`), at 21:41:59.72 that evening, and is driven to
the screen arm's pose at the joints' 0.5 rad/s, which
`twin_description.py`'s comment says Gazebo's controller keeps to (only
the compiled plugin is installed here, so that is unread). The screen
arm's `joint_state_broadcaster` came up at 21:42:03.25, the arm at its
starting pose (`initial_positions.yaml`), and it could not move before
its trajectory controller came up at 21:42:44.33. So `cloud_builder`
would have counted it still from about 21:42:03.75 and kept every scan of
the twin's swing, placed at the screen arm's pose. Joint 3 alone had 1.33
rad to go, about 2.7 s at that limit (ESTIMATED). The cloud was cleared
at 22:08:10 (1,934 points) and the tool changed to the magnet at
22:08:35, so it was gone before this session could look at it.

**Tests**, run from `src/` on a private domain: `arm_lidar` 122 passed, 1
skipped, with `test_it_starts_paused_and_says_so` new (the node's own
`__init__`, rclpy's `Node` stubbed); `arm_teleop`'s `test_lidar_teleop.py`,
`test_lidar_scan.py` and its lint tests, 18 passed, 1 skipped. Two
negative controls, each printing which module it loaded: the new toggle
test against the installed `arm_teleop`, then identical to HEAD, failed
(`[False, False, True]`); the new `cloud_builder` test on a copy of
`arm_lidar` with HEAD's `cloud_builder.py` failed (`recording` True), and
on an unbroken copy, run first, passed. `arm_teleop` built at 22:25:14;
`arm_lidar` runs from `src/`. **Not yet seen from the icon**: the next
TOOL: Lidar starts a stack with both.

**Not covered:** Record scan pressed within those first seconds; and a
twin started again under a running stack (the station restarts one that
died while wanted, `cameras/twin.py`), whose arm appears straight up again
while the cloud may be recording. Either would keep a swing as before.
What would cover both: the twin holding back its scans until its arm has
reached the screen arm's pose; offered to the user, not built. Measuring
the swing needs the screen arm with the lidar fitted while something
listens, or a private twin, with the operator's go-ahead (`block-coding.md`
s9.5). By reading `run_robot.sh`, a twin is not counted when the station
starts or swaps its stack, so it would not stop TURN ARM ON/OFF or a TOOL
change; the station's close reaps one by name (lessons at the end of this
file; not tried).

**Why a menu.** The first build put a dropdown, SCAN THE ROOM and CLEAR
SCAN on the ARM VIEW's title row. Measured offscreen in the theme at
1280x800, without SWITCH TO SIMULATION showing (which adds about 197 px,
`station-gui-testing.md` s4), the lidar row needed 605 px at HEAD and 775 in
Automatic with that build. With the menu, then named LIDAR ▾ (SCAN
OPTIONS ▾ since s16 is 63 px wider): 466 in Manual and
Semi-auto, 609 in Automatic, 619 with STOP SCAN 100%.

### Automatic: teleop's SCAN

A mode of `cartesian_teleop`, as HOME and PARK are, so the arm keeps one
commander and every step goes through its guard (`_tick_scan`).

1. HOME's planner takes the arm to joints 2-4 at +30, -60, +30 deg. Joints
   2-4 then sum to zero, joint 5's axis is vertical and the flange points
   sideways, so the lidar's circle stands on edge: the operator's idea,
   checked by FK. Joint 1 stays where it was. Joint 6 does too if every
   stop is clear there; otherwise (since 2026-12-04, s22) it turns to
   the nearest angle, by 5 deg, where every stop is.
2. Joint 5 goes from -120 to +120 deg by 4, 61 stops. At each it waits for
   the measured joints to come within 0.02 rad of the command (2 s at
   most), then holds 1.0 s, for the cloud builder's 0.5 s and about five
   revolutions.
3. Joint 5 goes back to 0, then joint 6 back to where it was if it
   turned, and teleop returns to the mode it came from.

**Checked by FK and teleop's own body guard, 2026-10-31**, the lidar's
description: straight up (all zero) puts the lidar's body 9 mm through
`body_bounds`' ceiling at the end of the sweep. The zigzag keeps the highest
point 19 mm under it at every stop and, with joint 1 at 0, every link at
least 81 mm off the walls; at 1.5 rad no stop broke the guard either. The
scan plane is 77 mm off joint 5's axis, so 240 deg sees everything more
than 155 mm from it (half a turn would leave a wedge unseen), and 4 deg a
step is 28 mm between slices at a wall 0.4 m off. The step, the range and
the hold are ESTIMATED: chosen, not tuned.

Before anything moves, every stop is checked against the limits and the
body guard from the real joint 1, so a scan that would meet a wall refuses
at the start instead of stopping halfway. STOP (halt) pauses it; SCAN again
or TAB stops it. Without the lidar fitted the button does nothing.
`/arm_teleop/scan/progress` (latched, 0 to 1) drives STOP SCAN's
percentage.

`test_lidar_scan.py`, 10 tests on the PARK harness. Four negative controls,
each on a copy of `arm_teleop` with its unbroken copy run first (9 passed,
before the tenth, TAB, was added):
no hold, no lidar check, no up-front stop check and no settling wait were
caught by 2, 1, 1 and 1 failures, each by the test written for it.

**NOT RUN ON THE ARM.** Before it is: the cord, since joint 5 turns 240
deg; and a watched run, asked for as text (CLAUDE.md).

### The simulated lidar

A Gazebo `gpu_lidar` on `lidar_link` (`arm.gazebo.xacro`), in any Gazebo
description with the lidar mount, numbers in `rplidar_c1.yaml`'s `sim`:
360 beams, 10 Hz, 0.05-12 m, 0.001 m of noise (measured on the real C1,
s16; 0.01 m, ESTIMATED as a third of the listed +-30 mm, until then). `lidar_mount_joint` and `lidar_scan_joint` are kept from
lumping, or the sensor would have nowhere to attach.

**Its own topic, `/lidar/sim/scan`**, bridged by the twin: the twin is on
the station's graph beside the real lidar, and one topic with two sensors
would build one cloud out of two rooms. `robot.launch.xml` gives
`lidar_views` driver `sim` on the screen arm (remapping the slice view and
cloud builder onto it) and `pi` on the real arm. Before D-054 the screen
arm ran the real lidar and placed the room's scans at the screen arm's pose.
Checked 2026-10-31 with both expressions copied into a launch file holding
no node: the mock plugin gives driver `sim` and `/lidar/sim/scan`, the real
arm's plugin `pi` and `/lidar/scan` (`station-gui-testing.md` s4, D-054).

**The twin runs whenever the lidar is fitted and the screen arm flown**,
whatever the cameras window shows (`SimulationViews.lidar_needs_twin`); it
is the only source of scans then. Its views are still subscribed only while
shown.

**Measured 2026-10-31**, a private twin (domain 94, localhost only, its own
partition) with the lidar, its arm held at HOME by a stand-in
`/joint_states`: the first scan 1.3 s after subscribing, then **60 in 6.0 s =
10.00 Hz**, 360 beams, angle_min -3.1416, increment 0.01745, all 360 finite
(0.069-0.615 m: it sees the enclosure's walls, translucent as they are).
Frame id `arm/lidar_link/lidar`, Gazebo's own; nothing here reads it.

### The LIDAR views

**Off since D-078 (2026-11-21, s20)**, kept in code: the LIDAR side holds
the slice view alone. What follows is how they work when on.

`arm_lidar`'s `cloud_views`: one picture per SIMULATION corner view and the
top-down, `lidar_front_left` ... `lidar_overhead`, `source: render`, group
`lidar`. Each view's place and lens are read from the twin's own Gazebo
description, built with xacro at start, so a LIDAR tile and its SIMULATION
twin look from the same spot; `test_cloud_views.py` holds the projection to
`sim_view_objects`' model of the twin's cameras. Drawn at 640x480 with the
same field of view (Gazebo's are 320x240).

What is drawn: the cloud, coloured by height from the table (blue) to the
ceiling (red), dimmed with distance, each point a square about 0.7 of a
voxel's apparent size (1-4 px), nearest wins; the live slice in green on
top; the lidar as a yellow dot; and "Nothing scanned yet" while the cloud is
empty. The slice view's `lidar` tile moved here from CAMERAS.

The window's title row, with a third switch button and CLEAR SCAN, needs
882 px on the LIDAR side, against 688 before (SIMULATION offered, camera Pi
up; measured offscreen in the theme, 2026-10-31): inside a 1280 px window.

camera_info goes out twice a second for every view while `/lidar/cloud` has
a publisher, so the tiles are live but dark before a scan, and STANDBY with
no lidar. A picture is drawn only for a watched view, when something
changed, at most 5 a second.

**Cost, measured on the OptiPlex 2026-10-31**, one 640x480 view, synthetic
clouds, best of three: redrawing the cloud's layer 12-14 ms at 5,000-32,000
points and 41 ms at 200,000 (the builder's limit), only when the cloud
changes (twice a second at most); each picture after it, with a 360-point
live slice, 0.30-0.40 ms, at up to 5 Hz. Found on the way, by profiling: OpenCV's
round min-filter took 12.7 ms of a 27 ms picture (four dot sizes, 3.2 ms
each), and a square one is 1.5-5 times cheaper (0.46-1.15 ms against
0.67-5.83 at radius 1-4); painting only the lit pixels cost 11 of a 17 ms
picture, against one lookup for the whole picture; and composing every
picture from the layer's nearest-dot image cost 9.4 ms at 32,000 points,
against 0.3-0.4 for copying the layer's own picture and testing only the
live slice's dots against its depths.

**End to end, without teleop, 2026-10-31.** A private twin carrying the
lidar and `lidar_views` with driver `sim` (domain 94, localhost only), and
a probe in the arm's place: SCAN's 61 stops on `/joint_states` (0.2 s moves
of 4 deg, 1.0 s holds) and the lidar's pose on `/tf` from FK, all six LIDAR
tiles subscribed. Teleop was not in the loop: a private arm stack trips the
station's preflight, which finds stacks by process name on any domain
(CLAUDE.md), so that run waits for the user's go-ahead.

| | run 1 | run 2 (after the cached picture, cloud cleared first) |
|---|---|---|
| cloud over the sweep | 2,908 -> 32,638 points | 1,463 -> 31,328 (after stops 10, 30, 61: 6,189, 17,298, 30,447) |
| sweep | 79.0 s | 79.6 s |
| pictures a second | 4.73-4.90 a view; slice tile 9.57 | 4.75-4.96; slice tile 9.85 |
| `cloud_views` | 56.4% of a core | **33.3%** |
| `cloud_builder` | 13.2% | 18.9% |
| `slice_view` | 5.6% | 8.1% |
| the twin's `gzserver` (its lidar read, no SIMULATION view watched) | 17.3% | 23.7% |

The pictures came out as they should: before the sweep each corner view
held one standing slice of the enclosure; after it, the walls, the table,
the scene's things, the live slice, and a dark patch on the table where the
arm shadows it. SIGTERM to `cloud_views`: exit 0, no traceback. The two
`ros2 launch`es ignored SIGINT (s6, re-hit) and were stopped by PID.

**Trap, found by the first render:** OpenCV's turbo colour map starts near
black, and the table, the lowest thing there is, came out the background's
colour. The palette now starts at turbo's 40th entry.

### Unknown, 2026-10-31

- The whole chain from the icon on the screen arm, SCAN THE ROOM to a
  filled LIDAR side: teleop's SCAN ran in tests, the rest end to end
  above, not yet together on the station.
- The twin's CPU with the lidar and its SIMULATION views watched at once.
- Whether the twin's `gpu_lidar` renders with nothing subscribed.
- SCAN on the real arm, and whether 1.0 s holds are enough for its servos
  to settle.

## 13. The beams, in the ARM VIEW (built 2026-11-02)

The user: "show in the 3d view what the lidar rays would look like being
projected out from the lidar ... either a translucent plane or individual
beams ... i want the students to be able to visualize the lidar beams".
Both are drawn, because each says something the other does not:

- **The fan**: a see-through red sheet from the lidar out to where every
  second beam (2 deg) came back. It is the shape of what the lidar sees: it
  stops at the walls and at anything in the way, and leaves a gap, a shadow,
  behind each thing and wherever a beam got nothing back.
- **The rays**: a thin red line along every tenth beam (36 of the 360),
  from the lidar to its return, counted from the beam straight ahead, so
  the arrow on the lid always has one.
- The green dots (LidarLive, s10) are where the beams came back, as before.

Red because everyone draws a laser red. The C1's own laser is infrared and
cannot be seen, which is worth telling the students.

**To see them, from the icon:** TOOL: Lidar, as for the cloud. They show as
soon as scans arrive: the simulated lidar's on the screen arm, the real
one's on the real arm. Nothing to switch on. The station reads its RViz
config when it starts, so it has to be closed and opened once after this
change; `arm_lidar` and the RViz configs are symlink-installed, so nothing
needs building.

**How.** `cloud_builder` publishes `/lidar/beams`, a `MarkerArray` with
namespaces `lidar_fan` (a triangle list) and `lidar_rays` (a line list), in
`lidar_link`, stamped zero and frame-locked: RViz places them with the
latest pose it has and keeps moving them with the lidar between sends. So
they sit wherever the description (or `lidar_mount`'s stopgap) puts
`lidar_link`, and need no TF in the node. Only a scan the cloud would place
draws any (fresh `/joint_states`, the mount on TF), and each send asks RViz
to drop it 0.6 s later (`beam_lifetime_s`), so a lidar that stops leaves no
beams behind: checked once, gone 1.5 s after the scans stopped (below). The
display is **LidarBeams**, after LidarLive, in `station_arm.rviz` and
`view_arm.rviz` alike.

| Parameter | Default | |
|---|---|---|
| `ray_every` | 10 | a ray every this many beams; 0 for none |
| `fan_every` | 2 | the fan joins every this many beams |
| `beam_period_s` | 0.2 | at most one send per this many seconds |
| `beam_lifetime_s` | 0.6 | how long RViz keeps a send |

The colours are `FAN_RGBA` and `RAY_RGBA` at the top of `cloud_builder.py`.
They are a first choice, not tuned on the trailer's monitor.

**Trap: RViz draws a triangle list from one side only.** At the station's
HOME the lidar faces straight down, and the first preview, looking down on
it, showed the rays and no fan at all, and RViz logged nothing about it.
The fan now goes out with every triangle twice, once each way round.

**Cost, measured on the OptiPlex 2026-11-02.** A private domain (localhost
only), a scratch node ray-casting a 360-beam scan at 10 Hz from HOME
against the enclosure and two blocks, `cloud_builder` and a scratch RViz on
`station_arm.rviz`; `cloud_builder`'s CPU from `/proc` over 20 s, each case
twice, against HEAD's file in the same rig:

| `cloud_builder` | % of a core |
|---|---|
| before the beams | 3.4, 3.4, 3.5, 3.5 |
| beams on every scan, a 1 deg fan: 2,232 points, 54,053 bytes a send | 14.7, 15.3 |
| as built: a 2 deg fan, at most 5 sends a second: 1,152 points, 28,133 bytes | 6.1, 6.1 |

The first version's markers took 2.50 ms to build and 1.33 ms to serialize
a send, which predicted about 4% of a core at 10 a second; the node
measured 11.3 and 11.9 points more than before. Where the rest went was not
measured. As built, a send takes 1.34 ms to work out and build and 0.71 ms
to serialize. The still scene keeps the
cloud at one slice, so these are the beams' share, not a sweep's whole
cost (s12 has those).

**Previewed, not on the station.** In the same rig, captured with `xwd`
(`station-gui-testing.md` s4): at HOME, `lidar_link` at (0.201, -0.065,
0.191) m facing down, a level fan out to the four walls, stopping at both
blocks with their shadows on the walls behind; at SCAN's stance (joint 5 at
30 deg), `lidar_link` at (0.060, -0.026, 0.384) m, a standing fan meeting
the ceiling, the table and both walls. The stand-in scan ignores the arm's
own body, so its beams passed through the arm; the real and simulated
lidars see it. Stopping the scans: 1.5 s later the beams were gone and the
built cloud was still there.

**On the real C1's own scans (2026-11-02, later the same evening).** The
preview's stand-in scan, cast in a closed box, had all 360 beams back
(0.099-0.619 m at HOME). The real driver puts about 444 samples a turn into
360 bins (`rplidar_c1.py`), and an empty bin is "nothing back", so a real
fan has holes the preview could not show. `beam_geometry(ranges, ...,
0.05, 12.0, 10, 2)`, the node's defaults and the driver's range limits, run
over the 1,736 real scans s14's hand test recorded (a scratch file, not
kept):

| Per scan | Of | min / median / max |
|---|---|---|
| beams back | 360 | 332 / 347 / 355 |
| fan triangles | 180 | 153 / 169 / 178 |
| rays | 36 | 33 / 35 / 36 |

So at the median 11 of the fan's 180 triangles are missing. On 2026-10-12,
on the Pi, 262-302 beams of 360 came back (s5), which would leave more;
inside the enclosure, not measured. The simulated lidar returned all 360
from inside the box (s12).

`test_cloud_builder.py`, 15 new tests. Six negative controls, each on a
copy of `arm_lidar` with its unbroken copy run first (48 passed): one face
only, a fan that never wraps, a fan with no gaps, not frame-locked, no rate
cap, and beams sent before the cloud's checks, caught by 1, 4, 5, 1, 1 and 1
failures.

### Lessons (s13)

- **Read a recipe to the end of its section.** The preview's capture script
  was written from `station-gui-testing.md` s4's `xwd` recipe, read as far
  as its decoder, just short of "Mutter's frame window has the client's
  title", there since 2026-09-29. It took the first window with RViz's
  title and captured Mutter's frame (`0x1000004`, 1228x912, decorations and
  all) rather than RViz (`0xa00013`, 1168x756). Matching `("rviz2"
  "rviz2")`, as that paragraph says, fixed it in the next run. The two
  windows also came back at different depths, 24 and 32 bits per pixel; s4
  now says so.
- **Time the node, not its functions.** The first version's build (2.50 ms)
  and serialization (1.33 ms), timed alone, predicted about 4% of a core at
  ten sends a second; `/proc` gave 11.3 and 11.9 points. It was measured
  before the send rate was chosen, so it cost a second pass, not a slow
  station. Where the rest went was not measured.
- **A stand-in input is a claim about the real one.** The preview's scan
  had a return on every beam; the real driver's empty bins make holes no
  preview showed, and s5 had said since 2026-10-12 that 58 to 98 of a
  turn's 360 beams came back empty. Counted on a real recording only while
  writing these lessons (above), from s14's hand test, made after
  `5738c19`. Before calling a preview the real thing's look, check its
  input against what the real thing sends.
- **A parameter was said as a measurement.** The session's closing message
  told the user the beams "disappear within about half a second if the
  lidar stops", and this section said they "vanish 0.6 s after the last
  send", shipped in `5738c19`. Both are `beam_lifetime_s`, what each send
  asks of RViz, and both were written before the only check, which looked
  once, 1.5 s after the stop. Found while writing these lessons; the
  section now says what was measured.
- **Test either side of a boundary, never on it.** The rate cap's test sent
  at 10.0 and 10.2 with a 0.2 s period and counted 10.2 as a send. In
  floating point 10.2 - 10.0 is 0.1999999999999993, under the period, so
  that send was refused and the test failed on correct code. It now sends
  at 10.19 and 10.21.

### Unknown, 2026-11-02

- How the beams look from the icon, on the screen arm and the real arm, and
  on the trailer's monitor; whether the colours suit.
- RViz's own cost with them.

## 14. On the operator's mount, beside the camera and the flashlight (2026-11-02)

The operator moved the lidar off the tape onto a mount of their own, with
the wrist camera and the flashlight (D-056) beside it. Their words:

- "the base of the lidar is now 20.66mm away from teh face of teh end of teh
  arm"
- "i added the camera in the same position as on the gripper"
- "if i am lookng in the direction the camera is looking, the front arrow of
  the lidar points to the right (90 degrees clockwise from up)", and, asked
  which way up was: "up points from lidar center to camera center"
- the flashlight is on it too, "but the precise where does not matter"
- "the lidar is not super well attached, so its base might not be perfectly
  parallel to the end of the arm"

**What changed.** `rplidar_c1.yaml` gained `standoff: 0.02066`, and the
stopgap's `c1_flange_temp` the same (an optional key, 0 when absent, in
`lidar_mount.py`). The body's bottom is now 22.4 mm out along link6 +z, the
scan plane 52.4 mm, the lid 63.7 mm. Centred on the flange axis is
ESTIMATED: no side offset was given.

**The arrow, +45 deg about link6 +z from link6 +x (`mount_yaw` 0.7854, was
-1.5708). CHECKED by a hand test, below.** The wrist camera sits at -45 deg
(`arducam_flange.yaml`), so up, from the lidar's centre to the camera's, is
-45 deg, and 90 deg clockwise from it, looking the way the camera looks, is
+45. In the camera's picture that is to the right once the tile is flipped,
and to the left as it comes off the sensor. `test_lidar_mount_urdf.py` holds
the arrow against the camera's frames. Run with the generated URDF patched
in memory, it passed unpatched and at +45 deg, and failed at 225 deg (the
other reading of up) and at -90 (the tape's).

**Tilt: not measured, left flat** in both files. The stopgap's roll and
pitch experiment (section 10) was the tape's and is set back to 0.

**The camera** needed nothing: `arm_stack.sh` fits `wrist_camera:=arducam_flange`
whatever the tool. ESTIMATED from the box sizes, not seen: the lidar's
nearest side is about 11 mm from the camera's axis, toward the flange
centre, from 5 mm to 46 mm in front of the lens, so it may fill the edge of
the picture nearer the flange centre (the top as it comes off the sensor),
from about 13 deg off centre.

**The flashlight is not in the description.** The twin's spotlight rides on
`tcp`, which with the lidar is `ee_mount`, on the axis 75 mm out from link6
(itself UNVERIFIED, `kinematics.yaml`), 11.3 mm past the lidar's lid. The
body guard sees the lidar's box and nothing under it: not the mount, the
camera board or the flashlight.

**PARK, by FK** (a scratch script using the test's own hull, the standoff and
yaw patched into the generated URDF, before the edit): the lidar's lowest
corner at rest is 35.0 mm above the table on `park_positions_lidar` and 34.9
on the operator's saved rest pose (`rest_poses.yaml`), its lowest on the
line from HOME both times; taped, it was 16.1. The same at 225 deg, as a
square box would be. The gripper's pose would now leave it 17.6 mm up (was
2.8 mm into the table), so `test_the_other_parks_would_put_the_lidar_into_the_table`
lost that case and is now `test_the_bare_park_would_put_the_lidar_into_the_table`
(46.3 mm in, was 37.4). The magnet borrows this pose: it now sits under
the lidar rather than inside its box, so its own clearance test, not the
containment, is what holds it (`mycobot_teleop.yaml`).

**Evidence**, on the station host, snap env stripped (`env -i`):

```bash
# in src/arm_teleop: the lidar, magnet, flange camera, park, home, scan,
# camera mount and gripper tests, and the lint tests
python3 -m pytest -q test/test_lidar_mount_urdf.py ... test/test_pep257.py   # -> 148 passed
# in src/arm_lidar
python3 -m pytest -q test/                  # -> 119 passed, 1 skipped
# in src/arm_gazebo
python3 -m pytest -q test/test_twin.py      # -> 24 passed
```

**The hand test (2026-11-02, the same evening).** The lidar alone, through
`lidar_remote` run by hand on private domain 94 with the station closed,
recorded on the station host for 180 s: 1,736 scans. The operator held a
hand at the arrow's side, then at the camera's side, moving it in and out.
Counted as the hand: a return under 0.45 m and at least 0.08 m nearer than
the nearest on that beam in a 15 s run just before, with no hand test
running. In 2-second windows:

| | When | Mean angle, per window | Every hand return | Range |
|---|---|---|---|---|
| Arrow side | 52.8-74.8 s | 0.0 to 5.0 deg | -33 to 36 deg | 0.087-0.254 m |
| Camera side | 76.8-108.8 s | -70.9 to -88.6 deg | -118 to -28 deg | 0.079-0.449 m |

The window between (74.8-76.8 s) held both, as the hand moved. Expected on
the camera side: -90 deg if the reading of up was right, +90 if not; no
hand return in that phase was at a positive angle. A hand is wide and was
placed by eye, so this settles which reading, not the yaw to a few degrees.
Afterwards `lidar_remote` stopped on SIGTERM, the driver exited 0, and
nothing was left running on the Pi. Nothing was run on the arm.

### Lessons (s14)

**"Up" beside an upside-down camera has two meanings, 180 deg apart.** The
wrist camera's picture comes off the sensor upside down and the tile's flip
button turns it back, so "looking the way the camera looks, the arrow points
right, 90 degrees clockwise from up" fitted an arrow at +45 deg and one at
225 deg. The rule for directions given against a view (work them out from
the view) needs the view's up; nothing said which, so it was asked, in words
that did not lean on "up": toward the lidar's middle, or away from it. The
answer, "from lidar center to camera center", matched neither option's label
and settled it anyway. Both readings put the box's corners in the same
places (a square turned half a turn), so PARK's clearance was measured
before the answer came; only the scans depended on it.

**A hand at the arrow cannot test the arrow's turn.** A scan's angles are
counted from the arrow, so a hand where the arrow points shows at 0 deg
whatever `mount_yaw` says. The operator offered the arrow side alone; what
told the readings apart was a second thing whose place the description
already knew, the camera: a hand on its side shows at -90 deg one way and
+90 the other. CLAUDE.md's "verifying with the wrong tool" in another form:
a check that reads the same for every candidate measures nothing.

**A run with no hand first is three checks in one.** The hand test's 15 s
run before it showed that scans reached the station on a private domain,
that stopping `lidar_remote` by its PID left nothing on the Pi, and what was
already near the lidar (something 0.21-0.50 m off at +90 to +135 deg, never
identified). A hand was then any return under 0.45 m and at least 0.08 m
nearer than that run's nearest on the same beam, so the fixed thing never
counted. The recipe, for the next check of a mount (the scripts were
scratch, not kept):

- the station closed, so nothing else holds the lidar's port;
- `ROS_DOMAIN_ID=94` set, then `/opt/ros/jazzy/setup.bash`,
  `install/setup.bash` and `scripts/station_env.sh` sourced, in that order:
  the domain is kept and the wired DDS profile applied;
- `install/arm_lidar/lib/arm_lidar/lidar_remote` run directly in the
  background, its `$!` kept (not `ros2 run`, which does not pass a stop
  signal on, s10);
- an rclpy recorder on `/lidar/scan` with `qos_profile_sensor_data`, every
  scan to a JSON-lines file; the first scan came 6.6 and 6.8 s after the
  start;
- `kill -TERM` that PID, then on the Pi `ps -eo pid=,comm=` for a `python3`
  or `timeout` left over: none, both times.

**Moving a tool moves its negative tests.** The standoff raised the lidar at
rest (16.1 to 35.0 mm by FK) and made a negative case false: the gripper's
park no longer sinks it (17.6 mm up). And the magnet's borrowed park leant
on "the magnet's box is inside the lidar's", false once the lidar stood off
the face. The first showed in a scratch FK run on a patched URDF, using the
test's own hull code, before any file was edited; the second by grepping
for every file that reads the lidar's numbers.

**The twin's different parent was seen and not checked.** Making s14's edit,
the session saw that the twin hangs the lidar off the bracket's
`tool_flange`, not `link6`, and set it aside as an old offset. The bracket
also turns half a turn, and the twin's lidar had faced the other way since
D-054 (s15, found by the operator's "the lidar scans look wierd" and fixed
by a peer session the same afternoon). Where the twin and the station hang
one thing off different frames, compare FK of both descriptions, turn as
well as offset, as s15 did.

**The `set -u` trap, re-hit** (`station-gui-testing.md` s4, "Lessons from
mission lighting"). The hand test's first wrapper began with `set -u` and
died sourcing ROS. Nothing had started, and the Pi showed no driver. Fixed
from the message, without the grep that would have found it written up:

```
/opt/ros/jazzy/setup.bash: line 8: AMENT_TRACE_SETUP_FILES: unbound variable
```

**"A copy", written for a patch in memory.** s14's draft said "a copy with
the arrow at 225 deg" failed the new test; the URDF had been patched in
memory, through the test module's own `_expand`. CLAUDE.md's trap table has
the same slip from 2026-10-31. Caught on re-reading the draft against the
script, before the commit.

### Unknown, 2026-11-02 (s14)

- The yaw to a few degrees: the hand settles the reading only. s10's other
  check, the slice landing on the arm's own column, would.
- Whether the lidar's base is parallel to the flange (the operator thinks it
  may not be), and whether it is centred on it.
- Whether the wrist camera sees the lidar's side, as the box sizes suggest
  (ESTIMATED above).
- What the fixed thing 0.21-0.50 m off at +90 to +135 deg was.

## 15. The simulated lidar was turned half a turn (found and fixed 2026-11-02)

The operator: "the lidar scans match what my room looks like for the real
arm. however, for the sim, the lidar scans look wierd."

**Cause.** The twin wears the wrist camera's bracket (`camera_mount`
arducam_wrist, `twin.launch.xml`'s default) only so its `sim_wrist` view has
somewhere to sit; the station's own description has no bracket
(`arm_stack.sh`: `camera_mount:=none`). The bracket's `tool_flange` is
link6's flange moved out by the plate (6 mm) and turned by the bracket's
`mount_yaw`, half a turn, and the lidar went on top of it turned by its own
`mount_yaw` as well. So the twin's lidar faced the other way from the one
the station places scans with, and every simulated scan was put down turned
180 deg about the lidar's spin axis. The flexible gripper had the same bug,
fixed on 2026-10-20 (`5b22a52`, `bracket_yaw` in `arm.urdf.xacro`); the lidar
and the magnet hang off the same frame and never had the turn taken off.
Worked out from the code, not measured: it has been so since the simulated
lidar was built (D-054, 2026-10-31); taped, the station's lidar was at -90
deg and the twin's at +90.

**Measured on the station, 2026-11-02**, the operator's station on the
screen arm with the lidar fitted, listening only (a scratch rclpy recorder
on domain 16, subscribing and nothing else): 194 scans in 19.3 s from
`/lidar/sim/scan`, the arm still at joints 0, 30, -60, 30, 56.3, 5.7 deg,
each placed with the station's latest `base_link -> lidar_link`, as
`cloud_builder` does, and scored by the distance to the nearest face of the
enclosure's inside (`enclosure.yaml` as it then was: +-0.30 by +-0.30 m, 0 to 0.45 m up; the real box's size since 2026-11-10).
69,840 returns:

| Placed with | Within 2 cm of a wall | Within 1 cm | Median distance | More than 3 cm outside the enclosure |
|---|---|---|---|---|
| the station's `lidar_link` (what the cloud and the beams used) | 5.4% | 2.7% | 124.7 mm | 48.2% |
| that, turned 180 deg about its z and 6 mm out along it (the twin's) | 93.1% | 75.8% | 5.2 mm | 0.0% |

What the second row's other 6.9% hit (the arm, a scene's things) was not
looked at. FK of both descriptions, the station's from `arm_stack.sh`'s args
and the twin's from `twin_description.py` with `twin.py`'s: on the twin,
`lidar_link` 6.0 mm out and turned 180.0 deg; `magnet_body` and the
magnet's `tcp` the same; the flexible gripper 6.0 mm out and not turned.

**The fix.** `rplidar_c1` and `adafruit_3872` take `bracket_yaw` (0 unless
given) and go on less it, as the flexible gripper does. On the station
nothing changes: its descriptions for all four tools, with the mock plugin
and with Gazebo's, expanded before and after the edit, have the same
elements, and only the lidar's differs at all, in a comment's text. On the
twin, the lidar and the magnet are now turned as the station draws them,
and still 6 mm out, on the bracket's plate, as the gripper has been. So the
twin's scan plane is 6 mm further along the spin axis than the station
places it: under the cloud's 1 cm voxel (and, until s16, under the
simulated 10 mm of noise), and left.

**To see it**, close the station and open it again from the icon. The twin
builds its description each time it starts, and every changed file is
symlink-installed, so nothing needs building. `cloud_builder` starts empty
with the station; a twin restarted any other way (a TOOL change) leaves the
old cloud, so press CLEAR SCAN.

**Test**: `test_twin.py`'s `test_the_twins_tool_is_turned_as_the_station_draws_it`,
one case per tool the twin puts on the bracket (flexible gripper, lidar,
magnet): turned on link6 as the station's, and out by exactly the plate.
Run before the fix, the lidar and the magnet failed at 180.0 deg and the
gripper passed. After it: `arm_gazebo` 281 passed; `arm_lidar` 119 passed, 1
skipped; `arm_teleop`'s lidar, magnet and camera-mount tests with its lint
tests, 71 passed.

**Why it lasted.** The 2026-10-20 fix took the bracket's turn off the
flexible gripper by name (`ee_yaw`), though the lidar and the magnet, older,
sat on the same `tool_flange`; a fix to a frame is a fix to everything on
it. And D-054's end-to-end run (s12) put the lidar's pose on `/tf` from a
probe's own FK, not from the station's `robot_state_publisher`, and which
description that FK used was not written down. The check that found it
places the twin's scans with the station's own TF, which is what the cloud
does.

### Unknown, 2026-11-02 (s15)

- The fix seen live: the operator's twin running when it was made still had
  the old description, and was left alone.
- Whether the magnet's half turn showed anywhere: its box is square and its
  tool point on the axis.

## 16. How thick the simulated cloud is, and SCAN OPTIONS (2026-11-02)

The operator, once s15's fix showed: "why are the points so thick and
granular for the simulation?" And: "the button that says lidar for the scan
modes should say scan mode or scan options instead".

**The simulated lidar scattered ten times as much as the real one.** Each
beam's scan-to-scan standard deviation, with the lidar held still:

| | Scans | Beams used (a return in 90% of scans) | Their ranges | Per-beam std, median |
|---|---|---|---|---|
| the twin, `noise_stddev` 0.01 (s15's recording, on the station) | 194 | 360 | 0.066-0.568 m | 9.9 mm |
| the real C1 on the arm (s14's hand test, before the hand came, t < 50 s) | 434 | 331 | 0.334-2.600 m | 2.3 mm |
| the real C1, its beams under 1 m | | 42 | | 1.04 mm |
| the real C1, its beams at 1-2 m | | 264 | | 2.4 mm |

What that does to the cloud, worked out from s15's recording (the arm
still, one 1 cm voxel kept per return, as `cloud_builder` does): the twin's
scans as recorded, against the same beams' medians with the real C1's 1.04
mm of scatter added, and with none:

| Still scans | The twin's noise | Real C1's scatter | None |
|---|---|---|---|
| 1 (0.1 s) | 283 voxels | 250 | 244 |
| 10 (1 s, one of Semi-auto's holds) | 911 | 362 | 244 |
| 194 (19 s) | 1,513 | 429 | 244 |

Each kept voxel is drawn as an 8 mm square (`station_arm.rviz`'s
LidarCloud), so after 19 s the twin's walls were drawn with 6.2 times the
squares the same scans give with no noise, scattered through a slab. `rplidar_c1.yaml`'s `sim.noise_stddev` is now 0.001, the real C1's
under 1 m. Gazebo's noise is the same at every range, the real C1's grows
with it; nothing in the enclosure is a metre off. Every file involved is
symlink-installed: a twin started after the change has it, so close the
station and open it again. Not yet seen.

**SCAN OPTIONS.** The ARM VIEW's LIDAR ▾ is now SCAN OPTIONS ▾ (the menu
holds Clear scan as well as the modes; `views.py`'s `LIDAR_MENU_TEXT`, and
`test_arm_view.py`'s `test_the_menu_says_scan_options`). The cameras
window's LIDAR side keeps its name: it is a different button. Measured
offscreen in the theme, the title row at its widest (the lidar fitted,
Automatic, STOP SCAN 100%, SWITCH showing), `arm_station` imported from
`src/`, the drawer opened first (`station-gui-testing.md` s4):

| Window | Row needs, LIDAR / SCAN MODE / SCAN OPTIONS | Mission pane beside it |
|---|---|---|
| 1920x1080 (the station's monitor, DP-2) | 697 / 738 / 760 px, with SWITCH TO SIMULATION; 16 less with SWITCH TO REAL ARM | 948 px in every case |
| 1680x1050 | the same | 828 px in every case |
| 1280x800 | the same | 521 / 480 / 458 px with SWITCH TO SIMULATION |

At 1280x800 the row is wider than half the window, and the ARM VIEW takes
the difference from the mission pane; at the station's 1920x1080 it fits
with 150 px over. **Superseded the same evening:** that probe had ARM POSES
hidden. With it showing, as on the screen arm since `56f003e`, the ARM
VIEW cannot be dragged narrower than 891 px, since its title row is its
floor: 57 px below an even split, from 120 with LIDAR
(`station-gui-testing.md` s4, "Lessons from SCAN OPTIONS").

## 17. Drawn as it looks (2026-11-02)

The operator: "can you make the lidar look like a cylinder with a
rectangular base like it actually looks".

**From Slamtec's own drawing**, the C1 datasheet v1.0, "Mechanical
Dimensions" (page 18; units mm, +-0.2): a square base 55.6 x 55.6, 23.1
tall; the round "Optical Enclosure" on it, 18.2 (41.3 in all); "Laser
Receiving and Emitting Height (29.8)" from the bottom; four M2.5 holes in
the bottom, 43 apart each way, screws "no longer than 4mm" into it. The
enclosure's width is not dimensioned: rendered at 600 dpi and measured row
by row in the side view, its outline is 600 px wide against the base's 652
px for 55.6 mm, so 51 mm, to about a millimetre. The drawing is to scale
(41.3 mm measured 493-494 px tall, 11.95 px/mm, and the line along the
base's top edge spans rows 276-287, where 23.1 mm puts row 283). Its top edge is chamfered; that is not drawn.

**What changed** (`rplidar_c1.yaml`, `rplidar_c1_macro.xacro`):

- `lidar_body` is drawn as two pieces: a box 55.6 x 55.6 x 23.1 mm on the
  bottom, and a cylinder 51 mm across and 18.2 mm tall on it, the
  enclosure a little darker. RViz, the twin's views and the block stage's
  3D arm (`blocks/picture.py` reads every visual, cylinders included) all
  draw it from the description, on the screen arm and the real arm alike.
- **Its collision is still the whole 55.6 x 55.6 x 41.3 box**, so
  teleop's body guard, PARK's clearance and every number in s14's PARK
  paragraph are unchanged.
- `scan_height` 0.0298, the drawing's 29.8 mm (was 0.030, ESTIMATED), in
  `rplidar_c1.yaml` and the stopgap's `mounts.yaml` alike. The scan plane
  is now 52.2 mm out along link6 +z, not s14's 52.4, and inside
  the enclosure, where its window is. The stopgap still draws a box: it
  runs only for a lidar run by hand (`mount:=c1_flange_temp`), never from
  the icon.

**Test**: `test_lidar_mount_urdf.py`'s
`test_it_is_drawn_as_a_square_base_with_a_round_enclosure_on_it`: the base
the body's width and 23.1 mm on the bottom, the enclosure on it up to the
lid and narrower than the base, the scan plane inside the enclosure, and
the collision still the listed box. `arm_teleop`'s lidar, magnet and
camera-mount tests with its lint, 72 passed; `arm_lidar` 119 passed, 1
skipped; `arm_gazebo` 281; `arm_station`'s `test_blocks.py` 119.

### Unknown, 2026-11-02 (s16, s17)

- All three changes from the icon: the description's files are symlinked,
  so a station closed and opened again has them, and `arm_station` was
  built for SCAN OPTIONS. Not yet seen.
- Whether the twin's `gpu_lidar` still sees out from inside the cylinder,
  as it did from inside the box (s12: all 360 beams finite). Check the
  first simulated scans after the restart.

### Lessons, 2026-11-02 (s15-s17)

- **A fix to a frame is a fix to everything on it.** `5b22a52` took the
  wrist bracket's half turn off the flexible gripper by name. The lidar and
  the magnet, on the same `tool_flange`, kept it for 13 more days, and the
  lidar's showed in every simulated scan since D-054. `test_twin.py`'s
  `TWIN_TOOLS` lists each tool the twin puts on the bracket: a new tool on
  `ee_parent` goes in it.
- **Place the twin's scans with the station's own TF**, as the cloud does.
  One 19 s recording, placed with each candidate pose and scored by distance
  to the enclosure's faces, told the two apart (5.4% against 93.1% within 2
  cm of a wall) before any code was read for a cause. D-054's end-to-end run
  had placed them with a probe's own FK.
- **Prove "the station is unchanged" on the expanded description.** The
  station's URDF for every tool, with the mock plugin and Gazebo's, before
  and after, compared element by element. It caught `${-bracket_yaw}`
  writing `rpy="0 0 -0.0"` where HEAD has `0 0 0`: equal as a number, not as
  text. `${-bracket_yaw if bracket_yaw else 0}` writes `0`.
- **A listed accuracy is not a noise figure.** The simulated noise was a
  third of the C1's listed +-30 mm, 10 mm. The real C1's scan-to-scan
  scatter, held still, is about 1 mm under 1 m. Accuracy bounds the error
  against the truth, offsets included; what thickens a cloud is the scatter
  between scans, measured by holding still (s16). The estimate stood two
  days, until the operator called the cloud "so thick and granular".
- **Another session's recording may already hold the measurement.** The
  real C1's scatter came from the hand test's 1,736 scans, still in that
  session's scratchpad (found with `find /tmp/claude-1000/-home-orbitalreach-arm-ws/
  -newermt <date> -name '*.jsonl'`), without spinning the lidar up beside a
  running station. Scratchpads do not last: the numbers are in s16.
- **A datasheet drawing WebFetch cannot read can still be measured.** The
  PDF's text is compressed. The saved file, rendered with `pdftoppm -r 600`
  and read as a picture, gave the dimensions, and an undimensioned width
  came from its pixels against a dimensioned one on the same axis, the scale
  checked on a second dimension (s17). Thin grey drawing lines need a
  threshold of 200-225 out of 255: at 128 the outlines were not found.
- **s16's width claim was wrong for the operator's screen:**
  `station-gui-testing.md` s4, "Lessons from SCAN OPTIONS and the ARM VIEW's
  floor".

### Lessons, 2026-11-05 (s12, paused at the start)

- **The still rule watched the arm that does not carry the lidar.** On the
  screen arm the scans come from the twin's lidar, and "held still" from
  the screen arm's `/joint_states`: two arms, which agree only once the
  twin has caught up. s15's lesson, place the twin's scans with the
  station's own TF, holds only from then on. Where a sensor rides on a
  copy, a check on the original says nothing about the copy. (The swing
  itself is worked out, not measured: s12.)
- **A report that says "first" asks for the start-up order, and the launch
  logs keep it.** Each `~/.ros/log/<date>-<pid>/launch.log` stamps every
  process's start and every controller's activation in epoch seconds
  (`date -d @1793932923.25 '+%H:%M:%S.%2N'` gives 21:42:03.25), and the
  twin's holds its spawn's `Entity creation successful`. Read in minutes,
  they gave s12's timeline; `cloud_builder`'s own log held one line,
  `cleared 1934 points`.
- **Ask for the cloud to be left alone before reading the code.** It was
  cleared at 22:08:10 and the tool changed at 22:08:35, while this session
  read code. A cloud is never saved, so nothing was left to look at, and
  the cause stayed unmeasured. When a cloud looks wrong, ask first for no
  CLEAR SCAN and no TOOL change, then read `/lidar/cloud`, which is
  latched, listening only.
- **Said to the user, from a comment: that `run_robot.sh` exempts the
  station's own twin "by its partition".** It was given as the reason a
  private twin could stop TURN ARM ON/OFF and TOOL changes on the real
  arm. Under the station (`RUN_ROBOT_STRAYS=stack`, set by `arm_stack.sh`)
  the check counts `STACK_PUBLISHER_EXES` and `STACK_PUBLISHER_PY`, which
  name no Gazebo at all: no twin is counted, private or the station's.
  The words came from `lib_sim_procs.sh`'s comment ("runs a gzserver and a
  ros_gz_bridge in a private partition, and must not count") read without
  the `if` in `run_robot.sh` that picks the list. Found writing these
  lessons. Read the line that chooses, not the comment beside it.

### Unknown, 2026-11-05 (s12)

- Whether the twin's swing is what the user saw, and how long the twin
  takes to reach the screen arm's pose (its 0.5 rad/s cap is a comment's
  word).
- Whether a cloud recorded once the twin has settled looks right from the
  icon: the paused start has run only in unit tests.
- How often the station restarts a twin under a running stack, which the
  paused start does not cover.

## 18. On the arm's Jetson (2026-11-06)

**Where it is now.** The user, 2026-11-06: "i plugged lidar into 2nd port of
usb strip powering flashlight esp32. can we make that be the place where it
plugs in?" The strip is a hub on the arm's Jetson, "self powered like the
camera one" (the user). Read on the Jetson over ssh, read only:

| | |
|---|---|
| The strip | Genesys `05e3:0610` at `1-2.3`, on the Jetson's VIA hub (`2109:2817`, `1-2`); a second `05e3:0610` on its port 4 (`1-2.3.4`). `bmAttributes` `e0`, which says self-powered |
| The lidar | `1-2.3.2`: CP2102N, serial `a2621b78ed31f111ac6e8d5f30d20014`, `/dev/ttyUSB1`, `root dialout`, and `er` is in `dialout` |
| The flashlight's ESP32 | `1-2.3.1`: CP2102, serial `0001`, `/dev/ttyUSB0` |
| by-id names | `usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_a2621b78ed31f111ac6e8d5f30d20014-if00-port0` and `usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0` |

The user's "2nd port" is the kernel's port 2 of the strip's first chip; what
the strip's own labels call its other sockets was not read. The Jetson's
kernel log has no line after the lidar's attach, through every run below.

**How it is read.** The Jetson has no ROS (its `/usr/bin/python3` is 3.8.10,
with pyserial 3.4), so the driver cannot run there as it does on the Pi:

    rplidar_c1 <-> pty <-> lidar_link <-> ssh <-> lidar_relay <-> /dev/ttyUSB1
    (on the station, in lidar_remote's own process)                (the Jetson)

- `arm_hardware/lidar_relay.py` is piped over ssh as the flashlight's relay
  is, writes nothing there, and passes bytes both ways without reading them.
  It finds the lidar as the one `usb-Silicon_Labs_CP2102N_*` in
  `/dev/serial/by-id`, which the ESP32's CP2102 does not match, so another
  socket on the Jetson should do as well (only port 2 tried). It sends the
  lidar STOP on every way out, as the driver does on its own.
- `arm_hardware/lidar_link.py` makes a raw pty (a new one echoes, and an
  echo would go back to the lidar as a request), keeps the relay running
  (again every 5 s while ssh fails, the reason logged once) and passes bytes.
- `lidar_remote` with `where` jetson runs the unchanged driver in its own
  process on that pty, once the relay has first said READY.
- `robot.launch.xml` takes the real arm's `driver` from `ARM_LIDAR_ON` in
  `ros.env`: `jetson`, which no line means too; `pi`, the camera Pi as in
  s1-s5; `none`, no real lidar. The screen arm keeps the twin's (s12).
  `run_station.sh --check` prints it as `real lidar`. The station host's
  `ros.env` says `jetson` since 2026-11-07.

**What it costs.** The lidar has power only while the arm does: the strip
is on the arm's plug. So there are no real scans with the arm off, which is
also when there is nothing for them to place. Scans are stamped on the
station host, not the Jetson, whose clock read Jun 17 on 2026-11-06.

**What it would have broken.** The flashlight's relay, with `device =
"auto"`, takes the one `usb-Silicon_Labs_CP210*` and refuses two
(`flashlight.md` s7), so with the lidar beside it the next station start
would have left the light, the magnet and the door unanswered. That is from
its code; it was not seen. `flashlight.toml` on the station host names the
ESP32's by-id path since 2026-11-07, and the driver's own reader takes it.
Not yet run with the station.

### Evidence (2026-11-07, the station closed, the arm on and still)

Scratch scripts on the station host; nothing moved the arm. First the
driver's session code (`run_session`) read the lidar through the link, in
20 s windows:

| | as first written | with `BATCH_S` 0.02 |
|---|---|---|
| revolutions | 201 in 20.00 s = 10.05 Hz | 201 in 20.00 s = 10.05 Hz |
| gap min / median / max | 0.096 / 0.100 / 0.103 s | 0.081 / 0.105 / 0.112 s |
| samples a revolution, min / median / max | 476 / 508 / 520 | 448 / 508 / 532 |
| finite beams of 360, min / median / max | 269 / 320 / 337 | 312 / 327 / 341 |
| bytes the link dropped | 0 | 0 |
| the relay's CPU on the Jetson | 300 ticks, 3.0 s | 62 ticks, 0.62 s |

The CPU is `utime` + `stime` from the relay's `/proc/<pid>/stat`, at 100
ticks a second, read over ssh just before and just after each window. 3.0 s
in 20 s is about 15% of one of the Jetson's four cores, and 0.62 s about 3%:
the first relay woke for every few bytes, hence `BATCH_S`. The Pi gave
"about 444" samples a revolution (s2); 508 here is unexplained.

Then the installed `lidar_remote`, `where:=jetson`, on a private domain (93,
localhost only), with a listener on `/lidar/scan`, after the fixes below:

- 121 scans in 12.0 s (10.08 Hz), frame `lidar_link`, 360 beams,
  `angle_min` -3.1416, finite beams 300 / 324 / 335. Its log held three INFO
  lines: the link, `LIDAR RELAY READY`, and the lidar's model and health
  GOOD. SIGINT: exit 0, and no python3 left on the Jetson.
- In the run before the fixes, the node took 13 ticks of the station host's
  CPU in 5.01 s, about 2.6% of one core. Not measured after them.
- With `jetson_host:=192.0.2.1`, where nothing answers, for 18 s: one WARN,
  no driver started, exit 0:

  ```
  [lidar_remote]: jetson: ssh: connect to host 192.0.2.1 port 22: Connection timed out
  ```

- A fresh relay that sent nothing read 0 bytes in 2 s, after the second
  window and after the last node run: the lidar was not left scanning. A
  scan left running sent 35,968 bytes in 3.5 s on the Pi (s2).

Tests, from `src/`, snap env stripped: `arm_hardware` 293 passed, 1
skipped; `arm_lidar` 125 passed, 1 skipped. Negative controls in a copy,
the unbroken copy run first (22 and 3 passed): the pty left echoing; no STOP
from the relay on its way out (6 failed); ssh in the node's session;
`ready` never set; `auto` matching the ESP32's CP2102 too; the real arm
defaulting to `pi`; and `lidar_remote` never told `where`. Each failed a
test.

### Lessons (s18)

- **An edit after the build, once more** (CLAUDE.md's copy-install row).
  `lidar_link.py` changed after `arm_hardware` was built, and the
  symlink-installed `lidar_remote` imported the installed copy. `arm_lidar`
  is symlinked and `arm_hardware` copied, so half of one change was live:

  ```
  AttributeError: 'JetsonLink' object has no attribute 'ready'
  ```

  Rebuilt, and `diff -q` of each changed file against `install/` before the
  next run. The crash path cleaned up: no python3 was left on the Jetson.
- **`timeout(1)` signals the whole process group, not just its child.**
  `timeout -s INT 30 lidar_remote` reached ssh too, which died at once,
  before the driver's STOP had crossed:

  ```
  [lidar_remote] lost the lidar relay on the Jetson (exit 255); trying again every 5 s
  ```

  The relay's own STOP, on its stdin closing, covered it. Ctrl-C in a
  terminal does the same. ssh now starts in a session of its own
  (`start_new_session`), and the next run shut down in order.
- **A driver started before its link asked into nothing.** The first run's
  driver started with the node, 0.7 s before the relay said READY, and
  logged `no reply within 1.0 s; retrying in 1 s` at every start. It now
  starts on the link's first READY, which also keeps it quiet while the arm
  is off.
- **Passing bytes along in Python is not free on the Jetson.** About 25 KB
  a second (508 samples of 5 bytes, ten times a second) took 15% of a core;
  a 20 ms wait after each read brought it to 3%. Measure the cheap-looking
  part on the machine that runs it.
- **A negative control "caught" by pytest's exit 4.** The control script
  ran `arm_lidar`'s test file from `arm_bringup`'s folder and printed CAUGHT
  for `no tests ran in 0.00s`. Run again from the right folder, it failed a
  test. A catch is a failed test: read the line, not the exit code.

### Unknown, 2026-11-07 (s18)

- Whether the lidar's relay slows the arm's own relay (`jetson_relay.py`)
  on the same Jetson: the arm's stack was not running.
- The station from the icon with Lidar as the TOOL on the real arm, and the
  flashlight's driver with the ESP32's port named: neither run.
- The first relay after the arm is switched on, with the Jetson booting and
  the lidar just powered.
- The strip's brick, and what the lidar and the ESP32 draw from it.
- Another socket on the strip: only port 2 tried.
- Why 508 samples a revolution here and about 444 on the Pi.

## 19. No scan when the lidar came up after the station (2026-11-20)

EMPIRICAL. The station was open on the real arm with Lidar as the TOOL,
and the ARM VIEW drew no scan. `/lidar/scan` had no publisher, and there
was no `rplidar_c1` node. `lidar_remote`'s log held one line after its
start:

```
[WARN] [1795215806.207305709] [lidar_remote]: jetson: LIDAR RELAY ERROR no lidar found (/dev/serial/by-id/usb-Silicon_Labs_CP2102N_*) - is it plugged in?
```

By the Jetson's uptime its kernel saw the CP2102N about 43 s after that
line, at `1-2.3.4.4` this time, not `1-2.3.2` (s18). Whether someone
plugged it in then is not known. The link's next retry started a relay
2 s later. That relay opened the port and sat in its pass-bytes loop,
so it had printed READY. But nothing logged READY, and the driver never
started.

**Cause: rclpy lets one call site log at only one severity.**
`LidarRemote.log` sent every level through one line, `{'info': ...,
'warn': ...}[level](text)`. Its first call was the warning above. The
next, READY at info, raised this in the link's stderr thread:

```
ValueError: Logger severity cannot be changed between calls.
```

(`rclpy/impl/rcutils_logger.py:313`). That thread died before
`ready.set()`. The ssh process still held the thread's pipe open, and the
thread was gone from `/proc/<pid>/task`. Reproduced in a scratch node:
the same line at warn and then info raises. If the lidar answers first,
READY is the first line and is logged at info. Then any later warning,
such as `lost the lidar relay`, raises the same way. Inferred, not
checked: that is why the first run in s18 did not show it.

**Fixed:** one logger call per level, each on its own line.
`test_every_level_can_be_logged_in_any_order` logs warn, info, error,
info and warn. It fails with that ValueError on a copy holding the old
`lidar_remote.py`, siblings symlinked, and passes on the unbroken copy.
`arm_lidar`'s suite: 126 passed, 1 skipped.

- **Lesson:** never route several log levels through one rclpy logger
  call. `getattr(logger, level)(text)` on one line breaks the same way.
  Only `lidar_remote.py` did it (`grep -rnE '\}\[level\]\('` over
  `src/`; a grep for `getattr(...log` found none).

## 20. The slice alone, a cloud that forgets, and a cloud that leaves with its tool (2026-11-21, D-078)

Built and tested on 2026-11-21, in unit tests, in offscreen renders, and
with the real `cloud_builder` run as a process on a private domain. **Not
yet seen from the icon.** `arm_lidar` and `arm_station` are both linked
into `install/` from `src/` (`build/arm_lidar/arm_lidar` and
`build/arm_station/arm_station` are symlinks there), and nothing here
adds an entry point. So the next start from the icon runs it, with no
build.

### The corner and overhead views, off and kept

The user: "can we get rid of those specific views from the gui (but keep
in code in case we want to read later). i still want to keep that view
that shows the lidar slice tho in that like radar ping kinda format".

- `cameras.yaml`: the five `lidar_*` entries are commented out where
  they were, whole, under a note on how to bring them back. The
  registry's LIDAR group is now `lidar` alone: the slice view (s9).
- `lidar_views.launch.xml`: `cloud_views` starts only with
  `cloud_views:=true` (default false). `robot.launch.xml`'s include
  passes only `driver`, so the station never starts it.
- `cloud_views.py` and `test_cloud_views.py` are kept and still run.

**To bring them back:** uncomment the five entries, and add
`<arg name="cloud_views" value="true"/>` to `robot.launch.xml`'s include
of `lidar_views.launch.xml`. `test_the_views_wait_in_the_registry_commented_out`
reads the entries back out of the comments, so they stay whole, and
`test_the_views_are_not_started_unless_asked` holds the launch.

Rendered offscreen at 1280x800 from the tree's `cameras.yaml`, with a
drawn slice, the LIDAR side holds one tile, 1246x727, and no strip. The
LIDAR button's tooltip now says "What the lidar sees around it right now".

**The LIDAR side's CLEAR SCAN is hidden (2026-11-22).** It empties the
cloud, now drawn only in the ARM VIEW, so pressing it changed nothing in
the cameras window: the slice view draws the lidar's last five turns,
never the cloud. Asked whether to hide it, the user said "sure". It shows
only while a tile on that side is not in `camera_view.py`'s
`LIDAR_LIVE_IDS` (the slice, `lidar`), so it comes back with the cloud
views if they are uncommented. Clear scan stays in SCAN OPTIONS, in the
ARM VIEW. `test_clear_scan_stays_hidden_beside_the_slice_alone` and
`test_the_shipped_lidar_side_has_no_clear_scan` hold it; on a copy with
the old rule (shown on every LIDAR side), both fail and the unbroken
copy, run first, passes. Rendered offscreen as before: the header holds
RESTART CAMERAS, the switch and CAMERAS AT ONCE, no CLEAR SCAN.

What it saves, from s12's measurements, not re-measured: `cloud_views`
used 33-56% of a core with all six tiles watched, and it sent
`camera_info` twice a second for each of five views whenever the cloud
builder ran.

### Remember only the last n sweeps

The user: "for the gui for the lidar, can we add an option that when on
causes the lidar to "forget" scans as it records them, so you only see
the most recent X sweeps?"

**In SCAN OPTIONS ▾**, under the three scan modes and over Clear scan,
are four more ticks, one on at a time: Remember every sweep (as before,
and the default), and Remember only the last 10, 50 or 200 sweeps. They
are live whenever the menu shows, the lidar fitted or not. The choice is
kept in `~/.config/arm_station/lidar_keep_sweeps` (one number, 0 for
every sweep), as the scan mode is in `lidar_scan_mode`. It goes to
`cloud_builder` on `/station/lidar/keep_sweeps` (`std_msgs/Int32`),
latched, so the builder each TOOL change starts hears it.

**A sweep** is one scan, one turn of the lidar (ten a second), counted
only when the cloud keeps it: recording, the arm still, a fresh pose
(s12). A paused scan, or one taken moving, forgets nothing. Each voxel
notes the last sweep that saw it, and its point goes once none of the
last n sweeps has seen it again. So holding still keeps a wall, and a
place left behind goes n sweeps after the lidar stops seeing it.
Turning the choice on forgets at once what no recent sweep saw; turning
it off forgets nothing more.

**The counts are ESTIMATED**: chosen, not tuned. In Semi-auto, the 1.0 s
hold less `still_s` (0.5 s) keeps about 5 sweeps a stop. That is worked
out from the settings, not measured. So 10 is the last stop or two, 50
the last ten or so, and 200 most of SCAN THE ROOM's 61 stops. With 200
ticked, SCAN THE ROOM keeps only its last 200 or so sweeps, not the whole
room (worked out, not seen). The radar tile is unchanged: it always
shows the last five scans (s9).

**Cost, measured on this machine (an i5-8265U), 2026-11-21.** The run
was 600 synthetic sweeps of 360 points, a new place every 5 sweeps, with
the first 100 left out. Median `add()` time was 0.565 ms keeping every
sweep, and 0.548, 0.611 and 0.643 ms keeping 10, 50 and 200. The slowest
were 13.4 ms keeping every sweep and 1.0-2.3 ms otherwise. Turning on 10
over a 42,898-point cloud took 36 ms, once, and forgot 42,188 points.

### The cloud leaves with its tool

The user: "when switching to another end effector after using the lidar,
the most recent lidar scan stays onteh 3d sim view and cant be cleared
because the end effector has been switched already..."

**Cause.** Read from the code, and shown by the test and the scratch RViz
below; not seen on the station. RViz shows the last `/lidar/cloud` and `/lidar/live` it was
sent for as long as it runs (`station_arm.rviz`, Decay Time 0), and only
`cloud_builder` sends them. A TOOL change stops the old stack with
SIGTERM to its process group (`run_robot.sh`'s `cleanup`, about 5 s
before SIGKILL). `cloud_builder` ran with rclpy's own signal handlers,
which shut its context down; it exited 0 having sent nothing. The new
stack has no `cloud_builder` to send an empty cloud. SCAN OPTIONS, with
its Clear scan, goes away with the tool.

**Fixed.** `cloud_builder` now takes SIGINT and SIGTERM as a flag, as
`cloud_views` does. As it stops it sends an empty cloud, an empty live
slice and the beams' delete. Then it waits up to `LEAVE_WAIT_S` (1.5 s,
for all three together) for every reliable subscriber to acknowledge
them; RViz's three lidar displays are. It logs `stopping: sent the ARM VIEW an empty
cloud` and exits. A new builder starts with an empty cloud too, so any
stop of the stack (TURN ARM OFF, a switch of arm) leaves the view as a
new start would.

**Test.** `test_cloud_builder_stop.py` runs the real node as its own
process on domain 211, localhost only, without the shell's DDS profile.
It gives the node one scan to keep, then sends SIGTERM (and, in a second
case, SIGINT). Subscribers with `station_arm.rviz`'s QoS for LidarCloud
and LidarLive must each get exactly one empty message after the signal,
and the node must exit 0 with no traceback. Both cases pass. **Negative
control**: a copy of `arm_lidar` with HEAD's `main()`, the unbroken copy
run first (2 passed). Both cases fail, `assert [] == [0]`, and each
failure's output names the copy's `cloud_builder.py` as the one loaded:
the old node exits 0 without sending anything, which is the user's
report.

**Seen in RViz, 2026-11-22.** A scratch `rviz2` on `station_arm.rviz`,
the station's own config, ran on private domain 212, localhost only,
started under `env -i`. A stand-in node put `lidar_link` 0.18 m above
`base_link` and sent a ring scan for 12 s, and `cloud_builder` ran from
`src/` with `recording:=true`. RViz's own window (`("rviz2" "rviz2")`,
1200x846, 32 bits per pixel) was captured with `xwd`, and the pixels
whose channels spread more than 120 apart were counted. While scanning
there were 16,142: the green live slice, drawn over the cloud's same
points, and the red beams.
Three seconds after SIGTERM there were 434, and the 3D view was black;
by eye, the rest are the toolbar's icons. The same rig with the
`cloud_builder` from before the fix (`78ecfa3~1`) gave 16,142 while
scanning and 18,690 after SIGTERM: the ring still drawn and the beams
gone, which is the user's report. CLEAR SCAN rests on the same RViz
behaviour, an empty cloud replacing the one drawn, which until then only
the node's own log had shown ("cleared 1278 points", s10).

**Not covered:** a builder that is SIGKILLed, or dies, still leaves its
last cloud. So would a stack the station stops some other way than
SIGTERM or SIGINT; none was looked for.

### Tests and negative controls (s20)

Run from `src/` on private domain 97, localhost only, without the
shell's DDS profile.

- `arm_lidar`: 143 passed, 1 skipped, lint included.
- `arm_station`, the whole suite: 3240 passed, 1 skipped, with the new
  `test_lidar_keep.py` (22) in it. Other sessions' uncommitted files were
  in the tree during that run.
- The other packages' tests that read `cameras.yaml`: 268 passed, none failed, in 8 files of `arm_bringup`, `arm_gazebo`, `arm_hardware` and `arm_vision`.
- Negative controls on a copy of `arm_lidar` in a scratch folder, its
  unbroken copy run first (64 passed, loaded from the copy). No
  forgetting: 8 failed. Forgetting after the add: 1
  (`test_forgetting_makes_room_under_the_limit`). No refresh of a voxel
  seen again: 2. The keep subscription not latched: 1. A paused scan
  counted as a sweep: 1. On a copy of `arm_station`, siblings symlinked
  and the unbroken copy run first (23 passed): the bridge's publisher not
  latched, 1 (`test_the_count_is_latched_for_a_cloud_builder_that_starts_later`).

### Lessons (s20)

- **The first version forgot after it added**, so a full cloud refused
  a new sweep's points while forgetting was about to free room.
  `test_forgetting_makes_room_under_the_limit` caught it on its first
  run. The order is now: refresh what this sweep saw again, forget, add.
- **A test that could not tell two cases apart was taken out.** It
  checked that the three acknowledgement waits share one deadline, by
  comparing waits from fakes that return at once. A deadline per
  publisher passes that as well.
- Three edit scripts stopped before writing. One had a comment line
  retyped from memory ("how far" for "how far it is"). One had a plain
  miscount (`self.keep_sweeps_actions`, 4 for 5). One forbade "six
  STANDBY" as a phrase, where the SIMULATION side keeps two of its own.
  Copy a quoted line from the file, and forbid the exact line replaced.
- **What the ARM VIEW draws, its sender must take away.** RViz drew the
  last cloud it was sent after `cloud_builder` had gone, and once the
  stack had changed, nothing on the screen could clear it. The beams were
  safe only because their markers have a lifetime (s13). A new node that
  draws there sends its empty picture as it stops, or gives its markers a
  lifetime.
- The session's other lessons, which are not the lidar's own
  (`python3 -I`, D403, a passing test's hidden output, a capture that
  could not tell the cloud from the slice, an edit chained to its
  commit), are in
  `station-gui-testing.md` s4, "Lessons from the lidar's slice, its
  forgetting and its leaving".

### Unknown, 2026-11-21 (s20)

- Anything seen from the icon: the LIDAR side, the ticks, the forgetting
  in the ARM VIEW, and a TOOL change away from the lidar leaving it
  empty.
- Whether 10, 50 and 200 are useful counts on the arm.

## 21. Drawn from the operator's CAD (2026-11-28)

The C1 and its printed mount are drawn from the operator's SolidWorks
assembly, and the stack under the C1 (intermediate mount, four spacers, the
lidar's plate, from the LEGO pins' collar 4.78 mm out to its base) is boxed
for the guard. The C1's height is unchanged, the measured 20.66 mm, which
the CAD's mount top (20.67) agrees with. With the stack boxed, the lidar
PARK's lowest corner is the stack's, 24.6 mm up at rest by FK (was 35.0).
`docs/arm-end.md` has the rest, and an open question about the printed
plate itself in every PARK pose (its s4).

## 22. A scan that stopped, and a SCAN THE ROOM that did nothing (2026-12-04)

The operator, on the real arm: a scan "captures one or two slices of
points in the 3d view and then freezes/stops". Then, with the lidar
plugged back in: "scan the room button not working". These were two faults,
one after the other. Neither one showed on the screen.

### The freeze: the lidar's cord came out

Teleop logged `SCAN: standing up, then 61 stops of joint5 ...` at
13:02:31.476. 9.8 s later `lidar_remote` logged this:

```
[WARN] [1796407361.253270749] [lidar_remote]: jetson: LIDAR RELAY ERROR the lidar went away (its port hung up)
```

0.36 s before it came `stream out of step: 1 bytes skipped so far`. After
it, every 5 s:

```
jetson: LIDAR RELAY ERROR no lidar found (/dev/serial/by-id/usb-Silicon_Labs_CP2102N_*) - is it plugged in?
```

The Jetson's kernel, on its own clock (seconds since its boot):

```
[  287.896225] usb 1-2.3.4.4: USB disconnect, device number 9
```

```
[  289.067060] usb 1-2.3.4.4: device not accepting address 10, error -71
```

`error -71` came on every retry after that. The wrist and overhead cameras
on the same strip kept streaming, and the flashlight's board stayed up, so
the strip had not lost power. The operator found the lidar's cord
unplugged, put it back and gave it slack. The relay said READY at
13:11:32, lost the lidar 0.17 s later, and was READY again at 13:12:30,
with the lidar's health GOOD.

Why the cord came out is **inferred, not measured**. SCAN's first move
turns joint 5 from about 0 to -120 deg, the furthest it ever turns the
head, and the drop came during that move. The 3D view kept the slices it
already had, and nothing told the operator anything more. The relay's "is
it plugged in?" went only to `lidar_remote`'s log.

### The dead button: SCAN's stops ran into the camera plate

From then on, every press was refused before anything moved. The refusals
went to teleop's log and nowhere else:

```
[WARN] [1796407822.949410217] [cartesian_teleop]: SCAN: a stop would put link4 1 mm into wrist_camera_mount_base:flashlight. Nothing moved.
```

| When, 2026-12-04 | Teleop (`~/.ros/log`) | Refused | The line said |
|---|---|---|---|
| 13:10:22 to 13:13:13 | the real arm's, started 13:01:59 (`python3_10628_...`) | 8 | link4 1 mm into `...:flashlight` |
| 13:14:50 to 13:15:42 | the screen arm's: the station reopened at 13:13, and `arm_power` said `ON_SCREEN` (`python3_15470_...`) | 10 | link3 0 mm into `...:plate` |
| 13:16:12 to 13:16:38 | the real arm's: `arm_power` said "the real arm again requested" at 13:15:50 (`python3_17067_...`) | 3 | link4 1 mm into `...:flashlight` |

On 2026-12-03, from 16:05 to 16:11, eight more presses were refused the
same way (link4 into the flashlight), in `python3_75858_...`. Nobody looked
up which arm that teleop flew.

Here is why. The self check (`358820a`, 2026-11-30, `arm-end.md` s7)
holds any pose where the boxes of two of the arm's parts overlap. SCAN
checks every stop before it moves (D-054), and SCAN kept joint 6 where it
was. With the wrist camera's plate and the flashlight on the flange, few
joint 6 angles clear all 61 stops. This was measured on the station's
description (lidar, camera plate, joint 1 at 0.19 rad), trying joint 6
every 5 deg. Only -130 to -105 deg and +25 to +40 deg cleared every stop.

From the operator's lidar HOME (joint 6 at -40 deg), link3 went up to
9 mm into the plate's box at joint 5 +120. The "0 mm" in the log line
was the first stop that failed, not the deepest one. Whether the real
parts would touch there is not known. SCAN's tests had never fitted the
plate. The real arm's pose at each refused press is not in its log.

### What changed

- **SCAN chooses its joint 6** (`cartesian_teleop`, `SCAN_TWIST_JOINT`).
  - It tries joint 6 where it is first, then 5 deg (`SCAN_TWIST_STEP`)
    further each way, + before -, nearest first, within the joint's
    limits.
  - It takes the first angle at which every stop is in reach, inside the
    walls and clear of the self check.
  - The sweep runs at that angle. Once joint 5 is back at 0, joint 6 turns
    back to where it was. With joint 5 at 0 in the bend, every joint 6 in
    its range is clear.
  - The search runs before anything moves, in a new phase, `choosing`. It
    is spread over ticks and takes at most `PLAN_BUDGET_S` (10 ms) of each
    one.
  - If no angle clears, nothing moves, and the refusal says so: `SCAN:
    <why>, and turning joint6 clears it at no angle. Nothing moved.`
- **What the search checks.** It checks the stops, every fourth one
  first, but not the walks between them. Of 716 joint 6 angles (every
  0.5 deg, at two joint 1s), the walks, checked every 1 deg, were clear
  wherever the stops were. Checking them stretched the search from the
  lidar HOME from 13 ticks to 44, and it chose the same angle. The walk's
  own guard still holds every step.
- **Every press gets an answer** on `/arm_teleop/scan_result`, one word
  from `SCAN_RESULTS`:
  - `STARTED`
  - `NO_LIDAR`
  - `NO_POSITION`
  - `OUT_OF_REACH`
  - `OUTSIDE_WALLS`
  - `INTO_ITSELF`
  - `NO_WAY`: there is no path to the first stop.
  - `STOPPED`: the guard ended the scan partway.
- **`lidar_remote` reports whether scans are arriving**, on `/lidar/state`
  (latched).
  - `ONLINE` once a scan arrives.
  - `OFFLINE` when no scan has come for 2 s (`QUIET_S`), or none has come
    in the first 15 s (`FIRST_SCAN_S`, ESTIMATED).
  - Its log says `no scan from the lidar for ...: OFFLINE (is its cord
    in?)`.
- **The MISSION LOG shows these lines:**
  - LIDAR CONNECTED and NO CONTACT WITH THE LIDAR, once for each change.
  - THE SCAN DID NOT START, for every refused press.
  - THE SCAN STOPPED PARTWAY.
  - `STARTED` and `NO_LIDAR` say nothing, because SCAN THE ROOM shows only
    while the lidar is fitted.

### Measured

These runs used the tests' arm, with the station's description and the
plate. **None was on the real arm.**

| Starting from | Joint 6 | Ticks |
|---|---|---|
| The lidar HOME | -39.8 to 25.2 deg | 13 choosing, then 3 planning |
| The screen arm's pose that afternoon | 5.7 to 25.7 deg | 9 choosing |

From the lidar HOME, joint 6 turns about 65 deg on the way into the scan
and the same on the way back. The lidar's cord now has to allow for that,
as well as joint 5's 240 deg.

Tests:

| File | Tests |
|---|---|
| `arm_teleop`'s `test_lidar_scan.py` | 15: five new, two changed to wait out the search |
| `arm_lidar`'s `test_lidar_remote.py` | 4 new |
| `arm_station`'s `test_lidar_state.py` | 16, new |

Each negative control was a broken scratch copy, with its unbroken copy
run first:

| Broken how | Result |
|---|---|
| Joint 6 only as it is | 3 failed |
| Joint 6 never turned back | 1 failed |
| Farthest angle first | caught |
| The shell logs no scan answer | 8 failed |
| `station_app` not wired | 1 failed |
| The bridge not subscribed | 1 failed |
| The lidar's state logged on every repeat | 1 failed |
| The watch never says OFFLINE | 2 failed |

The farthest-first copy also once ended a scan with `STOPPED`. The
planner checks its path every 0.02 rad (`PLAN_RESOLUTION`), and the
walk's guard, which allows no overlap at any step, held one step of it.
HOME and PARK plan and walk the same way. From 60 random clear starts,
the unbroken code reached the sweep every time.

### Lessons (s22)

- **A button that does nothing is a refusal nobody can see.** SCAN's
  refusals had gone only to teleop's log since the self check went in on
  2026-11-30. Eight presses on 2026-12-03 and 21 on 2026-12-04 went
  unseen. A request that can be refused now gets an answer the station
  shows, as `set_home` already did.
- **A check added to the arm changes what every mode refuses.** The self
  check's own tests fitted the plate, but SCAN's did not, so nothing
  caught the change. This is the same lesson as CLAUDE.md's row on a
  configuration the user does not run: test a mode on the arm as the
  station fits it.
- **A count taken from part of a log.** The fix's commit message
  (`ed7178c`) says "8 on the real arm and 9 on the screen arm". Those were
  counted from a printed stretch of the screen arm's log, 13:14:50 to
  13:14:56. Counted whole, the screen arm had 10, and 3 more came after
  the switch back to the real arm, as listed above. A test docstring
  said "nine" too; it is corrected. Count from the whole list.

### Unknown, 2026-12-04 (s22)

- SCAN on the real arm with joint 6 turned, watched. This needs the user's
  approval as text (CLAUDE.md).
- Whether the cord's new slack covers joint 6's turn of about 65 deg,
  together with joint 5's 240 deg.
- Whether the real parts touch where the boxes overlap.
- How long after a station start the first scan comes. `FIRST_SCAN_S` is
  an estimate.
- The new MISSION LOG lines seen from the icon.
- The teachers' manual's "What the MISSION LOG says" page needs the four
  new lines. `~/arm_manual` is not on the OptiPlex, so this was not
  checked.
