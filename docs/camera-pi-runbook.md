# The camera Pi: running it, and proving it works

> STATUS: EMPIRICAL for sections 0–5 — all run on this board on 2026-09-29,
> from the OptiPlex over SSH. **Section 0's autostart is DONE and verified by a
> cold boot**: the Pi was rebooted with nothing typed on it and came up with
> both cameras publishing at 18.24 fps, `NRestarts=0`. Section 1 remains the
> way to run it by hand. Section 6 is what remains unmeasured. **Section 7 (one
> camera on the Pi's own monitor, for field-of-view checks): its `--check` ran
> on the Pi 2026-10-22 with no monitor attached; the picture itself has not yet
> been seen on a monitor.**
> **Section 8 is the second camera Pi, `orbitalreach-pi3` (2026-11-19 and
> 20): RETIRED 2026-12-08, never given a camera. Kept as history.**
> **Section 9, replacing the camera computer (2026-12-07): FORWARD-LOOKING.
> Two programs, rehearsed on the dev laptop against stand-ins only; neither
> has run on a Pi.**

*Written 2026-09-29, as a handover.*

This is the operational half. `docs/camera-pipeline.md` is the measurement and the
budget; `docs/station-contracts.md` section 5 is the topic contract; D-016 and D-017
in `docs/station-decisions.md` are the reasoning. `docs/remote-power.md` covers
waking this board remotely: **built and working since 2026-09-29.** After a
`sudo shutdown -h now`, run `scripts/pi_wake.sh` on the OptiPlex. The station's
**RESTART CAMERAS** button does both (section 14 there; it needs a one-time sudoers
line on this Pi). Remote *reset* of a hung board is not built (on hold, section 12
there). **Since 2026-10-11 the waker is a Matter smart plug on this Pi's power
brick, not the ESP32** (section 15 there). `pi_wake.sh` now power-cycles it,
and refuses while the Pi answers ping, so halt the Pi first. Because it cuts
power, the plug also recovers a hung board. Never unplug the Pi's brick while
the Pi is running.
**This file is what to type.**

---

## 0. Cold start: the cameras come up by themselves

> **VERIFIED BY A COLD BOOT, 2026-09-29.** The Pi was rebooted with nothing typed on it; `arm-cameras.service` started at boot, waited for the wired address and the devices, and both cameras published at 18.24 fps with `NRestarts=0` and no watchdog complaints. It took two tries to get there — the first boot is the permission trap in section 5, which is worth reading before trusting this one.

Turn the setup on and the feed appears. Nothing is typed on the Pi.

**Two things had to be true on the board first, and neither is in this repo** — do them once, then this works (both are in section 5):

```bash
sudo usermod -aG video orbitalreach            # or the cameras belong to the login screen
sudo systemctl set-default multi-user.target   # no desktop: frees the cameras and the power headroom
```

Dropping the desktop did more than free the devices. Before: `gnome-shell` at 62% CPU, `ibus` at 54%, and one or two `Undervoltage detected!` events per boot with the board hard-crashing minutes after each SSH login. After: top process is `gscam` at 15%, and **zero undervoltage events**.

That is `arm-cameras.service`, a systemd unit running `scripts/run_cameras.sh`. Install it **once**, on the Pi:

```bash
cd ~/arm_ws && git pull && colcon build --symlink-install --packages-select arm_bringup
scripts/run_cameras.sh --install-service      # asks for sudo; enables and starts it
```

**That build line fails on this Pi since 2026-10-01**, and an update does not need it: section 5, "A pull needs no build here". To take new camera code, `git pull` and then `sudo systemctl restart arm-cameras`.

From then on it starts at boot, and restarts if it stops.

### Power-on order

| Order | Why |
|---|---|
| Router / switch | Both machines get their `192.168.0.x` leases from it. First, always. |
| OptiPlex | Nothing on it depends on the Pi. |
| Pi | Needs the switch up to get an address. |
| USB hub (cameras) | Any time — the service waits for the cameras, and keeps retrying until they appear. |
| Station GUI | Any time. It tolerates publishers appearing and vanishing. |

**The hub may be switched on before or after the Pi.** `/dev/v4l/by-path/` entries are created on plug and are the same strings either way (verified 2026-09-29 with the Pi up 3 minutes before the hub). Since 2026-10-28 `run_cameras.sh` waits for each camera on its own, as long as it takes, and starts each one as soon as its device appears, so a hub switched on ten minutes late just means the feed starts ten minutes late. (Before that it waited up to 30 s for **every** device, then exited and tried again, so one camera switched off at the hub held all of them back.)

### What the service does that `ros2 launch` alone cannot

Three things have to be true before the launch can work, none are true at boot, and each fails quietly. The header of `scripts/run_cameras.sh` has the full argument; in short:

1. **It waits for the wired address before sourcing `station_env.sh`.** That file applies the Fast DDS profile only if the address is up *at the moment it is sourced*, and a node keeps whatever it started with. Lose that race at boot and the cameras publish over Wi-Fi too — an error nowhere, just a third of the video going the slow way.
2. **It waits for the camera devices**, because a Pi that boots before its hub has none.
3. **It establishes everything from absolute paths**, because a systemd service reads no `~/.bashrc` — the same trap `run_station.sh` documents for the desktop icon.

### How you find out when it fails

**The station GUI is the alarm.** A camera that is not publishing shows STANDBY on its tile, within 1.5 s, whether the cause is a dead node, a pulled cable or a down link. That is the same signal whether the Pi was started by hand or by systemd, so autostart costs nothing here.

What autostart *does* cost is the driver error scrolling past on your terminal. It is in the journal instead:

```bash
ssh orbitalreach@192.168.0.246 'systemctl status arm-cameras'
ssh orbitalreach@192.168.0.246 'journalctl -u arm-cameras -n 50 --no-pager'
```

**`systemctl status` alone is not enough, and this is the important part.** `gscam` does **not** exit when its camera is missing: it logs `[FATAL] Failed to initialize gscam stream!` and then runs forever publishing nothing, and `ros2 launch` does not exit when one of its nodes dies either (both measured on this board, 2026-09-29). A supervisor watching processes would call that healthy while the screen is black. So the unit also runs `scripts/camera_watchdog.py`, which watches for `camera_info` — the same signal the GUI judges liveness with, so the two can never disagree.

**Each camera is run and retried on its own (2026-10-28).** `run_cameras.sh` runs one loop per camera: wait for its device, start its own `ros2 launch` (`camera:=<id>`) and its own watchdog (`--camera <id>`), and when either stops, stop that camera's whole process group and go round again 5 s later. The other cameras are not touched. A camera that stops publishing, or never starts within 45 s, is retried the same way.

It used to be one launch for every camera, and the watchdog restarted the whole stack when any one camera stopped. Switching one camera off at the hub then blacked out every tile, because the restart also waited for the camera that was off. Seen in the journal on 2026-10-28:

```
camera_watchdog: side_left: was publishing, silent for 8.0s. Exiting so the supervisor restarts the stack.
```

followed by `camera device missing after 30s` every 38 s, with no camera streaming. The operator's verdict: one camera going down should not reset everything, and a full reset is what RESTART CAMERAS is for (it power-cycles the Pi, `remote-power.md` s15).

So a tile stuck on STANDBY while the others are live means **check the journal**: each retry of that camera leaves a line naming it (`<id>: waiting for ...`, `<id>: stopped (...); retrying`).

Rehearsed on the OptiPlex 2026-10-28 with stand-ins (fake devices, a fake launch that leaves its child running on SIGTERM as the real one does, a fake watchdog): one camera unplugged and its watchdog fired, then replugged, and one launch killed outright; each time only that camera restarted and the other kept its PIDs, and a stop left nothing running. A copy that signalled the launch's PID instead of its process group left the old driver running. On the camera Pi the same evening: overhead started and published with side_left switched off at the hub, side_left joined by itself when switched on (`side_left: starting`, 23:51:14), and when it was switched off again its watchdog retried it alone (`side_left: was publishing, silent for 8.0s. Exiting so this camera alone is retried.`, 23:51:59) while overhead, last started 23:45:44, kept running. Read from the journal.

**The picture size comes from the Pi's `~/.config/arm_station/ros.env`** (2026-10-29), as two lines:

```
ARM_CAMERA_WIDTH=1600
ARM_CAMERA_HEIGHT=1200
```

then `sudo systemctl restart arm-cameras`. The journal says `picture size from ros.env: 1600x1200` (since 2026-11-05 followed by `, for each camera without its own in cameras.yaml`). Unset, the launch default (640x480) applies; both must be whole numbers or neither is used. It applies to every camera that does not give its own `image_width` and `image_height` in `cameras.yaml`. The Arducams' MJPEG modes are listed in `camera-pipeline.md` s6a.

**The four corner cameras give their own: 1024x576 since 2026-11-16, 1920x1080 before** (2026-11-05; 1280x720 for part of 2026-11-16). They are Innomaker U20CAM-1080p-S1 modules, which have no 1600x1200 (asked for it, `gst-launch-1.0` with the launch's caps stops `not-negotiated`), and whose 4:3 modes cut the sides off; every 16:9 mode is the whole view. `camera-pipeline.md` s7 has the measurements, and, under "Six at once", why 1024x576: it is the one whole-view mode cheap enough on USB for four of them to share this Pi.

### The hub's ports (2026-11-05)

In the operator's numbering, 1 to 7:

| Port | USB path | What |
|---|---|---|
| 1 | `1.1.1` | `overhead` (the ELP fisheye since 2026-11-13; an Arducam before). Empty since 2026-11-16: the overhead is on the arm's Jetson hub (`camera-pipeline.md` s7) |
| 2 | `1.1.2` | `wrist` (Arducam), moved from port 6 on 2026-11-05. Empty since 2026-11-16: the wrist is on the arm's Jetson hub too |
| 3 | `1.1.3` | `front_left` (Innomaker) |
| 4 | `1.1.4.1` | `front_right` (Innomaker) |
| 5 | `1.1.4.2` | `back_left` (Innomaker) |
| 6 | `1.1.4.3` | `back_right` (Innomaker) |
| 7 | `1.1.4.4` | the lidar (`docs/lidar.md`), not a camera |

**Only port 6's number is the operator's own** ("port 6, second from bottom", the wrist's, 2026-10-29). The paths `1.1.1`, `1.1.2` (2026-09-28), `1.1.4.4` (2026-10-12) and `1.1.3` (the first Innomaker, 2026-11-05) were read on the Pi, but which number each is was not asked; `1.1.4.1` and `1.1.4.2` were first seen 2026-11-16, with Innomakers in them, and that day all six camera paths were on the bus at once (read in sysfs). The table is the order that fits: ports 1 to 3 on the hub's first chip, whose port 4 links to the second chip, which has 4 to 7. **ASSUMED until checked**: with the cameras in, `ls /dev/v4l/by-path/ | grep index0` on the Pi should list all six camera paths above. A camera in a port that is not its own leaves its tile on STANDBY, and the journal names the path it is waiting for (`front_right: waiting for ...`). Front is +x, the same front as the SIMULATION corner views. **Since 2026-11-16 (D-071) this service starts only the four corners** (`running 4 camera(s)`): the overhead and the wrist are on the arm's Jetson, relayed by the station (`camera-pipeline.md` s7, "What fits").

### Triage, cheapest first

```bash
ping -c2 192.168.0.246                                      # is the Pi reachable at all?
ssh orbitalreach@192.168.0.246 'systemctl is-active arm-cameras'   # is the service up?
ssh orbitalreach@192.168.0.246 'ls /dev/v4l/by-path/'       # did the cameras enumerate?
ssh orbitalreach@192.168.0.246 'for p in /sys/bus/usb/devices/1-1.1*:1.0/*-port*; do echo "$p $(cat $p/state)"; done'   # is anything plugged in? (2026-10-12)
ros2 topic list | grep cameras                              # does it cross the link?
```

**If `by-path` has only `platform-bcm2835-*` entries, read the hub's ports
before anything else.** `not attached` on the cameras' ports (1.1.1 and
1.1.2 then; since 2026-11-05 also 1.1.3, 1.1.4.1, 1.1.4.2 and 1.1.4.3,
"The hub's ports" above) means no camera is electrically there: go to the hub, not the Pi.
`configured` means the camera enumerated and the problem is further up.
Section 5 has the case that cost a day.

An empty `ros2 topic list` (just `/parameter_events` and `/rosout`) with the service **active** means the link or the DDS profile — `docs/camera-pipeline.md` section 9. With the service **inactive or failed**, the journal says which of the three preconditions was missing.

### Running it by hand while the service is installed

**Stop the service first.** Two sets of drivers cannot open the same `/dev/video*`, and the second one fails with a busy device that reads like a hardware fault:

```bash
sudo systemctl stop arm-cameras
ros2 launch arm_bringup camera.launch.xml source:=usb     # section 1
sudo systemctl start arm-cameras
```

## 1. Bringing the cameras up

```bash
ros2 launch arm_bringup camera.launch.xml source:=usb
```

That starts **one `gscam_node` per `source: usb` camera in `cameras.yaml`** — on
2026-09-29 `overhead` and `side_left`; since 2026-11-05 `overhead`, `wrist` and
the four corners (section 0, "The hub's ports") — on the contract topics.

**Verified on this board 2026-09-29**, which closes P4's hardware half through
committed code rather than a scratch script:

```
gscam nodes:  2
v4l2 nodes:   0
[cameras.overhead.overhead]  gstreamer config: v4l2src device=/dev/video0 ... ! jpegparse
[cameras.side_left.side_left] gstreamer config: v4l2src device=/dev/video2 ... ! jpegparse
both: "Started stream."
```

Note `/dev/video0` and `/dev/video2` — the launch file resolved each camera's
by-path binding to the right node and skipped the metadata ones (section 5). Then,
from the station:

```
/cameras/overhead/image_raw/compressed     18.3 fps
/cameras/overhead/camera_info
/cameras/side_left/image_raw/compressed
/cameras/side_left/camera_info
```

All four exact, **no `camera/` sub-namespace leaking through** — so the remappings
survive a launch `Node` action, which was the one thing `test_camera_launch.py`
could not prove. The station drew both live, the other four tiles read STANDBY, and
killing one `gscam_node` dropped that tile to STANDBY within `STALE_AFTER_S` while
the other kept running.

**The checks are still worth running in this order** after any change, because each
rules out a different thing, cheapest first:

```bash
# a. does the file resolve and parse at all?
ros2 launch arm_bringup camera.launch.xml --show-args

# b. does source:=none still parse HERE, with no ros_gz_bridge installed?
#    (this board deliberately has no Gazebo runtime - that is the point of the test)
ros2 launch arm_bringup camera.launch.xml source:=none

# c. the real thing
ros2 launch arm_bringup camera.launch.xml source:=usb
```

Then verify with section 3. **Do not stop at `ros2 topic hz`** — see section 4.

**Resolution and frame rate are launch arguments**, and the defaults are the
conservative 640x480:

```bash
ros2 launch arm_bringup camera.launch.xml source:=usb \
    image_width:=1600 image_height:=1200 framerate:=30.0
```

Stay on 4:3 — 1600x1200 and 800x600 are, 1280x720 is not. `camera-pipeline.md`
section 7 explains why a 16:9 mode silently changes the field of view.

## 2. Starting and stopping

```bash
source /opt/ros/jazzy/setup.bash
source ~/arm_ws/install/setup.bash
source ~/arm_ws/scripts/station_env.sh     # ROS_DOMAIN_ID + the Fast DDS profile
```

**All three, every time.** `station_env.sh` is what puts this board on domain 16 and
pins DDS to the wired link; without it the cameras publish into a graph the station
cannot see, or over Wi-Fi. `docs/camera-pipeline.md` section 9 has the reasoning.

Stopping: `pkill` needs care on this board — see section 5.

## 3. Proving it works

Four checks. The first three can all pass while the cameras are broken.

```bash
# 1. the contract topics exist, and NOT under a camera/ sub-namespace
ros2 topic list | grep '^/cameras'
#   /cameras/overhead/camera_info
#   /cameras/overhead/image_raw/compressed

# 2. the right message type
ros2 topic type /cameras/overhead/image_raw/compressed
#   sensor_msgs/msg/CompressedImage

# 3. frames are flowing
ros2 topic hz /cameras/overhead/image_raw/compressed     # ~17 fps at 1600x1200
ros2 topic bw /cameras/overhead/image_raw/compressed     # ~0.12 MB/msg, ~2 MB/s

# 4. THE ONE THAT MATTERS - look at a picture
```

For 4, the cheapest honest check with no display and no ROS subscriber:

```bash
gst-launch-1.0 -q v4l2src device=/dev/video0 num-buffers=4 \
  ! image/jpeg,width=1600,height=1200,framerate=30/1 \
  ! jpegparse ! multifilesink location=/tmp/probe%02d.jpg
python3 -c "
from PIL import Image; import collections
im = Image.open('/tmp/probe02.jpg'); im.load()
c = collections.Counter(im.convert('RGB').getdata())
top, n = c.most_common(1)[0]
print('distinct', len(c), '| most common', top, f'{100*n/(im.size[0]*im.size[1]):.1f}%')"
#   healthy: ~21000 distinct colours, most common well under 5%
#   broken:  one colour covering 90%+
```

To check what is actually on the ROS topic rather than the device, subscribe to the
compressed topic, write `msg.data` to a file and run the same two lines on it.

## 4. Check a picture, not a rate

**The most expensive lesson of 2026-09-29.** `usb_cam` 0.8.1 was the first driver
tried. It advertised the right mode (`pixel_format: raw_mjpeg`), published the right
message type on the right topic at a healthy ~20 fps and ~2 MB/s, and emitted JPEGs
that were *structurally valid* — correct markers, correct dimensions, terminated by
`EOI`. They decoded to **~95 % solid green.**

`ros2 topic hz` and `ros2 topic bw` were perfectly healthy the entire time.

Four suspects were eliminated before the driver was blamed, and the order is worth
copying because each step is a minute's work:

| Suspect | Test | Result |
|---|---|---|
| The decoder | Decode one frame with **two** decoders (PIL and Qt) | Both said green |
| The camera | `v4l2-ctl` capture, same mode | Real image, 21 064 colours |
| Bus contention | Run a **single** camera | Still green |
| Resolution | 1600x1200, 1280x720, 640x480 | ~95 % green at each |

`gscam` over `v4l2src ! image/jpeg ! jpegparse` reads the same camera and the same
mode correctly. `docs/camera-pipeline.md` section 4 carries the full account.

## 5. Traps on this specific board

**The cameras belong to whoever is sitting at the screen.** Measured 2026-09-29, and it is the reason the first autostarted boot produced nothing:

```
Failed to open /dev/v4l/by-path/platform-fd500000.pcie-pci-0000:01:00.0-usb-0:1.1.1:1.0-video-index0: Permission denied
```

which gscam reports only as:

```
[FATAL] [cameras.overhead.overhead]: Failed to initialize gscam stream!
```

`/dev/video*` is `root:video` mode `0660`, and **the `video` group on this board is empty** — `orbitalreach` is not in it. Access comes instead from an ACL that `systemd-logind` grants to whoever holds the active local seat:

```bash
getfacl -p /dev/video0 | grep '^user:'     # user:gdm:rw-   <- the LOGIN SCREEN owns the cameras
loginctl list-sessions                     # which session holds seat0
```

So the same command works by hand while you are logged in at the Pi's desktop and fails from a service at boot, when the greeter `gdm` holds seat0. **That is why it worked at 10:18 and failed at 10:58 with nothing changed.** It also makes "it works when I SSH in" actively misleading: an SSH session inherits the ACL your *desktop* login earned.

Two fixes, and do both:

```bash
sudo usermod -aG video orbitalreach      # persistent, seat-independent; needs a re-login
sudo systemctl set-default multi-user.target   # no desktop, so no greeter to hold the devices
```

The unit also sets `SupplementaryGroups=video`, so the service is covered even where the group membership is not. `run_cameras.sh` now checks the devices are *openable* rather than merely present, and says this instead of letting gscam report a stream error.


**Power, and it has crashed the board three times.** This Pi logs
`hwmon hwmon1: Undervoltage detected!` at **every boot**, before anything runs, so the
supply is marginal at idle. Sustained per-frame pixel work finishes the job: it hard
crashed under OpenCV MJPEG decode (twice) and under `v4l2_camera`'s YUYV→rgb8
conversion (once). Pass-through is therefore a **stability** requirement here, not
only a bandwidth one.

```bash
journalctl -b -k | grep -i undervoltage        # vcgencmd does NOT work on this image
cat /sys/class/hwmon/hwmon1/in0_lcrit_alarm    # 0 = healthy
```

Keep other USB loads off the Pi's own ports — a backlit keyboard and later a backlit
mouse were each implicated. ~~The cameras themselves are on the self-powered hub and
are not the load that matters.~~ **Doubtful since 2026-09-29, below.**

**It still crashes when VS Code connects over SSH, and less with the cameras
switched off at the hub** (2026-09-29). That is after the desktop was removed, so
the fix above did not end it. The user noticed that it crashes when *they* SSH in
and never when the assistant does. The logs say why:

| | the user's logins | the assistant's logins |
|---|---|---|
| Client | **VS Code Remote-SSH**, which starts `~/.vscode-server` (Node.js, its extension host, file watchers) | plain `ssh host 'one command'` |
| Path | Tailscale (`100.79.209.103`), so over the Pi's Wi-Fi | the wired switch (`192.168.0.220`) |
| Auth | password | key |
| Crashed | 2 of the 3 in the journal | none of 7 that evening |

Each VS Code connection leaves a folder named by its start time in
`~/.vscode-server/data/logs/`. Set against the end of each boot's journal:

```
VS Code 20260929T221243 / T221246 -> journal of boot -3 ends 22:12:37 (sshd Accepted password for orbitalreach from 100.79.209.103) -> crashed
VS Code 20260929T232650 -> journal of boot -1 ends 23:26:47 -> crashed
VS Code 20260929T232827 / T232829 -> survived, still up
```

(Boot -2 ended at 22:14:13 with no login in its journal, but its last lines
record a clock jump, and VS Code log folders exist for 22:14:59 and 22:15:02.
Possibly a third case; the clock is too unreliable there to say.) Every
boot still logs `hwmon hwmon1: Undervoltage detected!`.

**So the trigger is VS Code starting its server, on a supply with no margin.**
It starts several Node.js processes at once, a burst on every core, plus a
burst of Wi-Fi traffic. Cameras on the Pi's bus add to it, and one survival out
of three is what a marginal supply looks like. This is a strong correlation,
not yet a controlled test.

**Trap: the last journal line is not when it crashed.** On a hard crash the
journal loses whatever it had not yet written to disk. Both crashed boots stop
*before* VS Code's own start time. Read on its own, boot -1's last line pointed
at WirePlumber:

```
wireplumber[1878]: <WpPortalPermissionStorePlugin:0xaaaab5484790> Failed to call Lookup: GDBus.Error:org.freedesktop.portal.Error.NotFound: No entry for camera
```

~~Suspect: the login's PipeWire/WirePlumber session probing the cameras; fix by
masking them.~~ **Superseded the same evening.** Boot -3 crashed before the user
session had even started, and the assistant's logins never crashed. Timestamps
from outside the journal (here, VS Code's log folders) are what placed the
crash.

**Possible fixes, cheapest first. None has been tried; the user has asked for them
to be held (2026-09-29), so do not run them until asked.**

1. **Use a plain terminal for the Pi, not VS Code Remote-SSH:**
   `ssh orbitalreach@192.168.0.246` from the OptiPlex. Edit code on the OptiPlex,
   commit, and `git pull` on the Pi, which the git rules in `CLAUDE.md` want
   anyway. If plain terminal logins never crash, that confirms it.
2. **Replace the power supply** (`docs/remote-power.md` section 8). This is the
   real fix. The undervoltage warning at every boot is the supply, and VS Code
   is only the load that finds its limit first.
3. **If VS Code on the Pi is needed before then:** switch the cameras off at the
   hub first, as already observed to help. Opening only a terminal in VS Code
   still starts the whole server, so it does not help.

**The station's RESTART CAMERAS button is not affected:** its login is the same
kind as the assistant's, one command over the wire with a key
(`docs/remote-power.md` section 14).

**`pkill -f <pattern>` kills the shell running it.** Already documented in
`docs/station-gui-testing.md` section 4, which splits the string to avoid it. A
bracket also works and is shorter: `pkill -f "[u]sb_cam_node_exe"`. This bit twice in
one session, both times looking like a hung command rather than a suicide.

**Process names are truncated to 15 characters**, so `pgrep -x`, `pgrep -c` and
`ps -C` all silently match nothing for `v4l2_camera_node`, `usb_cam_node_exe` and
`gscam_node` alike. `pgrep` sometimes says so and sometimes does not:

```
pgrep: pattern that searches for process name longer than 15 characters will result in zero matches
```

`ps -C` gives no warning at all, just an empty result:

```bash
pgrep -xc v4l2_camera_node        # 0, always - and no error
pgrep -fc "[v]4l2_camera_node"    # correct
ps -o pcpu= -p "$(pgrep -f '[g]scam_node' | paste -sd,)"   # CPU, by pid
```

Reading that 0 as "nothing is running" is how you conclude a launch failed when it
did not.

**Not the same on the OptiPlex (2026-10-22, procps-ng 4.0.4):** there `ps -C`
compares only the first 15 characters of the name it is given, so long names
match. Measured there, not re-checked on this Pi. And on either host, a ROS
node started from its Python entry point is named after its script, never
`python3`: `station-gui-testing.md` s4, "Lessons from SET HOME and ARM POSES".

**And `pgrep -fc` can return a phantom 1 the same way `pkill -f` kills its own shell.**
`-f` matches the whole command line, and the shell running the pipeline has the pattern
in *its* command line, so it counts itself:

```bash
ssh pi 'pgrep -fc gscam'          # 1, with NOTHING running - the ssh shell matched itself
ssh pi 'G="gsc""am"; pgrep -fc "$G"'   # 0, correct: the literal never appears
```

This is nastier than the truncation trap above, because a false **1** reads as success.
It cost a wrong conclusion on 2026-09-29: "1 gscam survived" when the real answer was
zero and every camera was dead. `pgrep` never matches itself, but it happily matches
the shell that invoked it. Split the string or bracket it, exactly as for `pkill`.

**`timeout N <cmd> | tail` prints nothing**, which reads as "the command produced no
output" rather than "the output was thrown away":

```bash
timeout 12 ros2 topic hz /cameras/overhead/image_raw | tail -3   # SILENT, always
timeout 12 ros2 topic hz /cameras/overhead/image_raw | head -2   # works
```

`tail` cannot print until the stream ends, and `timeout` ends it with a signal, so the
buffer dies with it. Any command you intend to cut short must be piped to `head`.

**Background launches die with their shell** unless detached:
`setsid nohup <cmd> > /tmp/x.log 2>&1 < /dev/null &`. Check with `pgrep` before
concluding anything.

**`/dev/v4l/by-path/` entries are RELATIVE symlinks** (`../../video0`). `v4l2_camera`
resolves them; `usb_cam` did not, and tried to open `/dev/../../video0`.
`cameras.launch.py`'s `device_for()` resolves at launch for every driver. Bind by port
path regardless — these modules **all report `SerialNumber: SN0001`**, so
`/dev/v4l/by-id/` holds an entry for only one of them and the other is silently
absent.

**Each camera claims two video nodes** (capture at `index0`, metadata at `index1`), so
two cameras enumerate `video0`+`video1` and `video2`+`video3`. The pair to open is
`video0` and `video2`. Check `.../index0` in `by-path`, never count `/dev/video*`.

**This `v4l2-ctl` build has no `--stream-to-pattern`.** Use `--stream-to=file` and
split on the `FFD8` start-of-image marker.

**`curl` to `https://packages.ros.org` fails** with a certificate-name mismatch on
this board's Wi-Fi, though `apt` is fine because it uses plain HTTP. Unresolved;
suspect interception on that network. It will bite anything doing HTTPS from here.

**A pull needs no build here, and building `arm_bringup` fails (2026-11-05).**
`arm_bringup` has named `arm_hardware` as an `exec_depend` since `3100260`
(2026-10-01, for the station's real-arm launch), and this board has never
built `arm_hardware` or `arm_interfaces`. So the install line in section 0
stops with:

```
[5.570s] ERROR:colcon.colcon_cmake.task.cmake.build:Failed to find the following files: - /home/orbitalreach/arm_ws/install/arm_interfaces/share/arm_interfaces/package.sh - /home/orbitalreach/arm_ws/install/arm_hardware/share/arm_hardware/package.sh
```

(colcon prints it over three lines; joined here so a grep finds it.) It fails
before writing anything. It does not matter for an update: `arm_bringup` and
`arm_description` are installed with `--symlink-install`, so the launch files
and `cameras.yaml` under `install/` are links into `src/`, and a `git pull`
is live at once. `run_cameras.sh` reads the camera list from `src/` itself.
Seen 2026-11-05: after the pull to `80949f2`, with the build failed, `run_cameras.sh --check` listed the six new cameras, and a dry
run of the installed `cameras.launch.py` gave the corners 1920x1080 and the
Arducams ros.env's 1600x1200. The running service still has the list it
started with: `sudo systemctl restart arm-cameras` makes it read the new one.
A build is needed only for a NEW file in either package, and
`arm_description` builds alone (`--packages-select arm_description`
finished, the same run). Building `arm_bringup` here would mean building
`arm_hardware` and `arm_interfaces` first, which has not been tried.
The same error is in `demo-laptop.md` s3 with the opposite fix, build the
whole workspace: there the station needs those packages, and here the
camera service ran without them (15:33, below).

The command that found this chained the build and the restart with `&&`, as
section 0's line does, so the failed build also skipped the restart. Keep
the restart its own command.

**With no internet on the Pi, give it the commits as a git bundle
(2026-11-16).** `git fetch` there failed (git prints this over two lines;
joined here so a grep finds it):

```
Please make sure you have the correct access rights and the repository exists.
```

and the cause was no internet, not a key (`ssh -T git@github.gatech.edu`,
from the Pi), which is also why its clock was 3.5 days slow that day:

```
ssh: Could not resolve hostname github.gatech.edu: Temporary failure in name resolution
```

Nothing is copied into the checkout by hand: the OptiPlex bundles the
commits the Pi lacks, and the Pi fast-forwards to them, so its hashes are the
ones GitHub gets when they are pushed. Push them unchanged, or the Pi holds
commits nobody else has:

```bash
git bundle create /tmp/pi.bundle <the Pi's HEAD>..main     # on the OptiPlex
scp /tmp/pi.bundle orbitalreach@192.168.0.246:/tmp/pi.bundle
ssh orbitalreach@192.168.0.246 'cd ~/arm_ws && test -z "$(git status --short)" && git bundle verify -q /tmp/pi.bundle && git fetch -q /tmp/pi.bundle main && git merge --ff-only FETCH_HEAD; rm -f /tmp/pi.bundle'
```

Done twice that day (`80949f2` to `3eb68db`, then `1ec0e64`). The Pi's
`git status` then says it is ahead of an `origin/main` it cannot refresh,
which is expected.

**The restart needs no password either.** Only `shutdown -h now` is
password-free for sudo here, but the unit runs as `orbitalreach` with
`Restart=always` (`--install-service` writes it so), so a TERM to its main
process from that user is a restart:

```bash
ssh orbitalreach@192.168.0.246 'kill -TERM "$(systemctl show -p MainPID --value arm-cameras)"'
```

Done 2026-11-05 at 15:33:25: the old service ended at 15:33:26, systemd
logged `Scheduled restart job` at 15:33:31, the script said `running 6 camera(s)` at 15:33:34, and
`front_left: publishing` at 15:33:37. Check `systemctl show -p User -p
Restart arm-cameras` first; on a unit installed some other way this is a
stop, not a restart.

**A dry run says what the Pi will ask each camera for, and over SSH it
needs both setups sourced (2026-11-05).** The installed `cameras.launch.py`,
loaded by hand, gives each camera's caps and calibration file without
opening a camera or touching the service. With nothing sourced it stops at
an import:

```
ModuleNotFoundError: No module named 'ament_index_python'
```

and with only `/opt/ros/jazzy/setup.bash` sourced, at the registry:

```
ament_index_python.packages.PackageNotFoundError: "package 'arm_description' not found, searching: ['/opt/ros/jazzy']"
```

Sourcing `~/arm_ws/install/setup.bash` as well does it. `opts` stands in for
the launch's arguments, with `ros.env`'s size:

```bash
ssh orbitalreach@192.168.0.246 'source /opt/ros/jazzy/setup.bash; source ~/arm_ws/install/setup.bash; cd ~/arm_ws; python3 - install/arm_bringup/share/arm_bringup/launch/cameras.launch.py' <<'PY'
import sys, importlib.util
spec = importlib.util.spec_from_file_location('cl', sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
opts = {'image_width': 1600, 'image_height': 1200, 'framerate': 30.0, 'camera_info_url': '', 'output_encoding': 'rgb8', 'pixel_format': 'YUYV', 'auto_exposure': 3, 'exposure_time_absolute': 157, 'exposure_dynamic_framerate': False}
for c in m.usb_cameras():
    p = m.camera_params(c, opts)
    print(f"{c['id']:12s} {p['gscam_config'].split(' ! ')[1]:45s} calib={p['camera_info_url'].rsplit('/', 1)[-1] or 'none'}")
PY
```

Run as written at 19:50 that day, it printed `wrist` and `overhead` at
`image/jpeg,width=1600,height=1200,framerate=30/1` with
`wrist_1600x1200.yaml` and `overhead_1600x1200.yaml`, and the four corners
at `image/jpeg,width=1920,height=1080,framerate=30/1` with `calib=none`.

**apt lists go stale and the failure names the wrong thing.** Installing `gscam`
failed to fetch `libpciaccess-dev`, an *Ubuntu* package superseded since the lists
were built. `sudo apt-get update` first, always.

**No cameras for a day, and the hub "was on": its cameras were switched off
at the hub (found 2026-10-12).** On every boot from 2026-10-11 21:37 to
2026-10-12 09:57 the Pi came up with no camera, which looks like this:

```
arm-cameras.service: activating; /dev/v4l/by-path: platform-bcm2835-* only; lsusb: 2109:3431, 05e3:0610, 05e3:0626 hubs only
```

and every hub port a camera could be on read

```
/sys/bus/usb/devices/1-1.1:1.0/1-1.1-port1 state=not attached connect_type=unknown over_current=0
```

The operator switched the cameras on at the hub, and at 10:10:57 ports 1 and
2 read `configured`, two `0c45:6366` cameras were on the bus, all four
`usb-0:1.1.1` and `usb-0:1.1.2` video nodes were back, and the service was
`active`. Nothing on the Pi or the station was changed. Three lessons:

- **"The hub is on" answers the wrong question.** The hub enumerates on the
  Pi's own power whether or not its cameras are switched on, so seeing the
  hub, and being told it is on, both stay true with every camera off. Ask
  whether each CAMERA has power.
- **`not attached` is the one-command answer, and it needs no root.** It is
  the port's own connect bit: nothing is electrically there, so no driver,
  service or power sequence can be the cause. It was available on 2026-10-11
  and not read, and the item sat as "not investigated" while new power work
  went on around it.
- **A guess offered alongside a finding was wrong.** The 2026-10-12 diagnosis
  suggested that moving the Pi's brick onto the smart plug had unplugged
  something near the hub. It was marked a guess, and it was wrong: the
  cameras' own switches were off. Keep a cause marked as a guess until the
  person at the hardware confirms it.

## 6. Not yet done

- **Three and five cameras.** Everything measured so far is two. Section 5a's
  isochronous-reservation failure has not been reproduced *or* ruled out above two,
  and `uvcvideo quirks=128` is still at its default.
- **`net.core.rmem_max` is still 212992 here**, the Linux default.
  `docs/camera-pipeline.md` section 5b wants 8–16 MB on **both** hosts. 0.12 MB
  compressed frames fit it far better than 0.92 MB raw ones did, so this has not bitten
  — but it is untuned.
- **Long runs.** Everything has been minutes. The brown-out in section 10 happened
  after roughly twenty, which is the question that actually matters for an exhibit.
- **Recovery** (`camera-pipeline.md` section 5c) — unbind/rebind and power-cycling a
  wedged camera are still untested.

## 7. One camera on the Pi's own monitor, away from the station

> **THE PICTURE HAS NOT YET BEEN SEEN ON A MONITOR.** `scripts/camera_peek.py`
> was written on 2026-10-22. On the OptiPlex, a moving test pattern stood in
> for the camera and a plain file for the screen (1920x1080 at 16 bits a pixel,
> and 2560x1440 at 32 with padded rows): the picture landed where it should, in
> the right colours, at 15 fps, and saving, changing size, a missing camera and
> SIGTERM all behaved. On the Pi, `--check` ran the same day with the station's
> camera service live and **no monitor attached**: results below.

For carrying the Pi, one camera, a monitor and a keyboard to the enclosure, to
see what the lens covers from where it is mounted. No station, no network, no
ROS. It is a field test, not part of the camera system.

### What to bring

| Bring | Why |
|---|---|
| The Pi and its power brick | |
| A monitor, with a **micro-HDMI** cable or adapter | The Pi 4 has micro-HDMI ports only. Use the one next to the power socket. |
| A plain keyboard. **No mouse** | Nothing uses a mouse. Backlit keyboards and mice on the Pi's own ports have helped brown this board out (`camera-pipeline.md` 6a). |
| The camera | |
| The hub and its brick, if there is a wall socket | Each camera declares 500 mA (`camera-pipeline.md` 6a). On the hub that comes off the hub's brick; plugged straight into the Pi, it comes off the Pi's supply, which logs under-voltage at every boot (section 5). Straight in has not been tried on this board; if you must, watch the power word on the status line. |

### Where the script is on the Pi

**`~/camera_peek.py`, a copy OUTSIDE the repo**, put there over SSH on
2026-10-22 (same sha256 as the committed one). Not `~/arm_ws/scripts/`: the
Pi's checkout was 314 commits behind (`3914bf5`, 2026-09-30), and pulling it
for this would also have changed the code `arm-cameras` runs. Delete the copy
once the Pi's checkout has caught up. To check it before leaving, from the
OptiPlex:

```bash
ssh orbitalreach@192.168.0.246 '~/camera_peek.py --check'
```

It draws nothing and stops nothing. It lists the
tools, the screen's size and pixel layout, the cameras and their 4:3 sizes, and
saves one picture per camera to `~/camera_peek/check_*.jpg`. A camera that
`arm-cameras` holds reads **busy**, which is expected: a second reader cannot
stream from it (section 0, "Running it by hand"). With a
camera free, it also measures what the picture costs, in percent of one core.
(On the OptiPlex, an x86: 17-18% for 640x480 drawn at 1920x1040. That says
nothing about the Pi.)

### At the enclosure

1. Plug in the monitor, keyboard and camera (hub switched on, and that
   camera's own switch on: section 5) **before** powering the Pi.
   Plugging a monitor into a running Pi has not been tried here.
2. Log in at the text prompt. There is no desktop; that is on purpose (section 0).
3. Run `~/camera_peek.py`. It asks to stop `arm-cameras` until the next boot,
   since that holds the cameras: say yes, and sudo asks for your password. (On
   a board where you are not in the `video` group it would also ask to let you
   draw on the screen; this Pi's user is in it.)

The picture fills the screen, with two lines of status under it:

```
Camera 1 of 2: USB port 1.1.1 (Arducam_8mp: USB Camera)   640x480   15.0 fps on screen (at most 15 at this size)   power ok
s save picture   n next camera   r next size   q quit
```

| Key | |
|---|---|
| `s` | saves the picture to `~/camera_peek/<date>_<time>_port-<port>_<size>.jpg`, as the camera sent it |
| `r` | the camera's next 4:3 size |
| `n` | the next camera |
| `q` | quit; it lists what it saved |

The power word appears only if the script finds the Pi's under-voltage sensor
(`rpi_volt` in `/sys/class/hwmon`; not yet checked on this Pi). If it says
`POWER LOW`, unplug whatever is on the Pi's own ports that need not be.

`--test-pattern` shows a moving pattern with no camera, to check the monitor.

**Afterwards:** `arm-cameras` stays stopped until the Pi reboots (or
`sudo systemctl start arm-cameras`). Get the pictures back with
`scp 'orbitalreach@192.168.0.246:camera_peek/*.jpg' .` once it is on the
network again.

### Why it is built this way

The script's header has the full argument. In short:

- **No desktop, so no window.** The picture goes straight into the Linux
  framebuffer, `/dev/fb0`. `kmssink`, the usual way, is in
  `gstreamer1.0-plugins-bad`, which neither the OptiPlex nor the Pi has
  (2026-10-22). If a desktop is running, it opens a window instead.
- **Decoding costs power.** The station never decodes JPEGs on the Pi, and the
  Pi has hard-crashed while doing it (`camera-pipeline.md` 6a). This has to
  decode, so it keeps at most 15 frames a second (`--fps`) and drops the rest
  *before* decoding. Bigger pictures get proportionally fewer: 1600x1200
  gets 3, and 2592x1944 and the full 3264x2448 get 1. That budget is a
  choice, not a measurement of what the Pi can take.
- **4:3 sizes only.** This sensor's 16:9 modes are crops with a narrower view
  (`camera-pipeline.md` s7). It starts at 640x480, `camera.launch.xml`'s
  default, which `arm-cameras` runs.

### A trap: logging in at the screen does not open `/dev/fb0`

Measured on the OptiPlex, 2026-10-22, logged in at its desktop. Logging in at a
seat gives you the cameras and the GPU through `systemd-logind`'s ACLs, and that
is how the cameras work for a console login on the Pi (section 5). It does
**not** give you the framebuffer:

```
/dev/fb0: crw-rw---- root video, no ACL;  /dev/dri/card1: user:orbitalreach:rw-
```

Ubuntu 24.04's `70-uaccess.rules` tags `video4linux` and `drm` devices, not
`graphics`. So drawing on `/dev/fb0` takes the `video` group. The Pi's user is
in it (`id`, 2026-10-22), so section 5's fix was done; on a board where it is
not, the script asks for a grant until reboot rather than fail.

### What `--check` found on the Pi (2026-10-22)

Piped in over SSH (`python3 - --check < scripts/camera_peek.py`), with
`arm-cameras` active and no monitor attached:

| | |
|---|---|
| Tools and GStreamer elements | all present. `v4l2jpegdec`, the Pi's hardware JPEG decoder, is there too; `kmssink` and `fbdevsink` are not |
| `/dev/fb0` | **missing**, with both HDMI connectors reading `disconnected`. The kernel has `CONFIG_DRM_FBDEV_EMULATION=y` and `CONFIG_FRAMEBUFFER_CONSOLE=y`, and DRM's framebuffer helper is written to wait for a connected screen before making one (from the kernel source, not seen on this board), so it is EXPECTED to appear with a monitor in. Not yet seen |
| `video` group | yes |
| Power | `rpi_volt` found; read `power ok` |
| Cameras | USB ports 1.1.1 (`/dev/video0`) and 1.1.2 (`/dev/video2`), both `Arducam_8mp: USB Camera`. 4:3 MJPEG: 640x480, 800x600, 1600x1200, 2592x1944, 3264x2448. Not 4:3: 1280x720, 1920x1080. Both read busy (the service had them), so no picture and no cost measurement |

### Still unknown

- Whether `/dev/fb0` appears once a monitor is plugged in, and so whether the
  picture shows at all. The first thing to look at.
- Whether 640x480 shows the same view as 1600x1200 and the full 3264x2448 on
  these cameras. Press `r`, save one of each, and write the answer here.
- The Pi's framebuffer layout, and what the picture costs there: `--check`
  prints both, with a monitor in and a camera free.

## 8. The second camera Pi, `orbitalreach-pi3` (2026-11-19)

> EMPIRICAL where dated. Set up from the demo laptop over the home Wi-Fi,
> not yet in the trailer, and no camera on it yet.

> **RETIRED 2026-12-08**, the user: "theres only one camera pi (the one with the cameras on it. the other wont exist after today cause it has no cameras on it lol)". Nothing below is still
> to do. D-077's `host: pi3` stays in the code, unused.

Bought by the user "in an attempt to reduce lag from cameras": a second USB
2.0 connection for cameras, since the first Pi's one is full with the four
corners at 1024x576 (`camera-pipeline.md` s7, "What fits"). D-077 lets it
run its own cameras: a camera whose `host` in `cameras.yaml` is `pi3` is
started there and nowhere else.

| | |
|---|---|
| Board | Raspberry Pi 4 Model B Rev 1.4, 8 GB |
| OS | Ubuntu **Desktop** 24.04.5 (kernel `6.8.0-1064-raspi` before its first upgrade) |
| Card | SanDisk 32 GB (`SK32G`, made 12/2023), 21 GB free before ROS |
| Name, login | `orbitalreach-pi3`, user **`orbital-reach`**, with a hyphen (the first Pi's is `orbitalreach`) |
| Address | home Wi-Fi only, `192.168.1.206` by DHCP (Wi-Fi MAC `dc:a6:32:cd:ab:d7`). No wired address, reservation or DDS profile yet |
| `ros.env` | `ROS_DOMAIN_ID=16` and `ARM_CAMERA_HOST=pi3` |

### Health check, 2026-11-19

Read over SSH from the laptop, with the desktop running and nothing in USB:

| Check | Result |
|---|---|
| Power | no undervoltage line in the kernel log of any of the 3 boots the journal kept; `in0_lcrit_alarm` 0 throughout the load test; `vcgencmd get_throttled` afterwards `0xe0000`, bit 16 (undervoltage since boot) clear |
| Heat | 62-64 C idle. All four cores loaded (`sha256sum /dev/zero` each, 180 s): 77.9 C at 10 s, 85.2 C at 80 s, then 83-85 C to the end; 74.0 C 30 s after. `get_throttled` `0xe0000`: the soft temperature limit was hit and the clock was capped and throttled since boot, nothing at the time it was read. `scaling_cur_freq` said 1800 MHz throughout, which is what was asked for, not what ran. **No heatsink or fan is known to be on it** |
| Card | 32.6 MB/s written, 43.2 MB/s read (256 MB, `oflag=direct`/`iflag=direct`); 39 small synced writes a second. No `mmc0` or `EXT4-fs` error in any kept boot |
| Firmware | bootloader EEPROM 2026-01-09, `up to date` |
| Wi-Fi | signal 100, 130 Mbit/s, channel 8 |
| Journal | the boot before had ended uncleanly (`system.journal corrupted or uncleanly shut down`): very likely unplugged while running (inferred) |

The first Pi ran 31-42% busy with six cameras plugged in and about four of
them streaming (`camera-pipeline.md` s7, "Six at once"), so
the load test is far above a camera Pi's work; but it idles at 64 C with the
desktop on, and a trailer gets warm. A heatsink case with a fan is the one
change the check asks for.

### Setting it up, and what got in the way

1. **SSH.** Ubuntu Desktop installs no server: port 22 answered
   `Connection refused`. At the Pi's screen: `sudo apt install -y
   openssh-server` and `sudo systemctl enable --now ssh`; then, from the
   laptop, in the user's own terminal so the password went nowhere else,
   `ssh-copy-id orbital-reach@192.168.1.206`.
2. **sudo, for the setup only:** `/etc/sudoers.d/90-setup`,
   `orbital-reach ALL=(ALL) NOPASSWD: ALL`, installed by the user after
   `visudo -cf`. To be removed when the setup is done.
3. **The first upgrade waited 15 minutes and did nothing.** Ubuntu's
   `unattended-upgrade` had started at 23:44 (its own log) and was still
   running at 00:31, installing in minimal steps, and an `apt-get` with
   `DPkg::Lock::Timeout=900` gave up:

   ```
   E: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), is another process using it?
   ```

   `unattended-upgrade`'s own source (`signal_handler`, line 650 there)
   only sets a flag on SIGTERM and stops after the current step, so a
   `sudo kill -TERM` to its PID (read from `/proc/<pid>/cmdline` first)
   ended it 50 s later, `dpkg --audit` clean, and one `apt-get
   full-upgrade` did the rest: 120 packages. Run the upgrade as a
   `systemd-run` unit, so a dropped SSH session cannot stop dpkg halfway.
4. **`vcgencmd` needs the `video` group**, like the cameras:

   ```
   Can't open device file: /dev/vcio
   ```

   `/dev/vcio` is `root:video 0660`. `sudo usermod -aG video orbital-reach`
   (section 5's first trap, the same group), or `sudo vcgencmd`.
5. **The rest of section 0's board setup:** `video` group,
   `systemctl set-default multi-user.target` (no desktop from the next
   boot; `sudo systemctl set-default graphical.target` brings it back),
   `ros.env` as above, and `~/.bashrc` sourcing ROS, the overlay and
   `station_env.sh`, each only if present.
6. **The repo from a git bundle** of the laptop's `main` (`8171970`),
   cloned and its `origin` set to the GT GitHub, as section 5's bundle
   recipe does for the first Pi. The Pi has internet, but no GitHub key.
7. **The reboot** after the upgrade (new kernel `6.8.0-1068-raspi`): ping
   gone 2 s after `systemctl reboot`, SSH back 116 s after it, no desktop,
   `vcgencmd` working without sudo, `throttled=0x0`.
8. **`scripts/bootstrap.sh`**, run as a `systemd-run` unit as
   `orbital-reach`, with `apt-daily.timer` and `apt-daily-upgrade.timer`
   stopped first so `unattended-upgrade` could not take the lock again (a
   stop, not a disable: they were back after the next boot). From
   00:40:46 to 01:04:28: 421 packages for ROS itself, about 400 more in
   later batches, and the build, `Summary: 10 packages finished [3min
   39s]`, `EXIT=0`. `compressed_image_transport` is not installed, as on
   the first Pi (`camera-pipeline.md` s4: gscam publishes the JPEGs
   itself).
9. **The first Pi's sudo rule**, `/etc/sudoers.d/arm-camera-power`, for
   `orbital-reach`: `shutdown -h now` without a password and nothing
   else (`remote-power.md` s14). `/etc/sudoers.d/90-setup` is still there,
   for installing the camera service; remove it with `sudo rm
   /etc/sudoers.d/90-setup` once that is done.

### What it checked out as, 2026-11-20

- `env -i HOME="$HOME" PATH=/usr/bin:/bin scripts/run_cameras.sh --check`,
  as systemd runs it: `ROS_DOMAIN_ID=16 profile=none`, `this board is
  host pi3 in cameras.yaml`, `no usb cameras with host pi3 in
  cameras.yaml; nothing to start`, exit 0. With no DDS profile it warns
  that ROS will use every interface, Wi-Fi included, which on the home
  Wi-Fi is the only one.
- `gscam`, `image_transport`, `camera_info_manager` and the two
  workspace packages found; GStreamer 1.24.2 with `v4l2src`, `jpegparse`
  and `jpegdec`.
- **ROS crosses to the laptop:** `ros2 topic pub -r 5` on the Pi, domain
  16, and a waiting rclpy listener on the laptop: 75 messages at 5.1 a
  second, the first 3.4 s after the listener started, over the home
  Wi-Fi.

### A restart that was an unplug, 2026-11-20 08:10-08:13

The Pi was found up 1 minute at 08:15, with nothing of the setup's
running since the build ended at 01:04. The boot before had no shutdown
in it: its journal stops at 08:10:12 on a routine `sysstat-collect`, and
`last -x` has no `shutdown` line for it. No undervoltage line in that
boot's kernel log, and `throttled=0x0` on the new one. A power cut and a
hard crash look the same from here, so the user was asked: "yeah, i
unpluggged". Not a crash. **Halt it before pulling the plug:** `sudo
shutdown -h now` needs no password here (step 9), then wait for the
green light to stop flashing.

### Not yet done

- **No camera on it.** `cameras.yaml` has no `host: pi3` camera, so the
  `arm-cameras` service is not installed: with nothing to start,
  `run_cameras.sh` exits 0 and its unit's `Restart=always` and
  `RestartSec=5` would start it again every 5 s (read in the unit, not
  run). Plug one in, read its by-path name and its modes, look at a
  picture (section 4), then mark it `host: pi3` and run
  `scripts/run_cameras.sh --install-service`. The first Pi then needs a
  `systemctl restart arm-cameras` to let it go.
- **The trailer's network:** a cable to the Archer, a DHCP reservation,
  and a `fastdds.xml` naming its wired address, as `camera-pipeline.md`
  s9 did for the first Pi; until then its pictures would cross Wi-Fi.
- **The station knows only the first Pi:** the health supervisor, the
  Power Switches and RESTART CAMERAS (`camera_pi_power`) all name
  `192.168.0.246`. No smart plug powers this one.
- **A heatsink and fan**, and whether `unattended-upgrade` should run on
  an exhibit Pi at all: on 2026-11-19 it was still installing 47 minutes
  after it started, holding the dpkg lock.

## 9. Replacing the camera computer (2026-12-07, FORWARD-LOOKING)

> Written on the dev laptop. Both programs below were rehearsed there against
> stand-ins (`src/arm_station/test/test_new_camera_pi_setup.py`, a fake Pi
> behind ssh; `test_camera_pi_prepare.py`, stand-ins for sudo, systemd and
> NetworkManager under a real git and a real stick folder). **Neither has run
> on a Pi or against the camera computer.** The teachers' steps are the
> manual's "Camera Computer Replacement".

The user, 2026-12-07, asked for a way to replace each computer in the
exhibit "with like a script and stuff ... including what to plug in
where". For this board: the exhibit has no internet, and a new card needs
it (Ubuntu's updates, ROS 2, the build). The user: "we can assume the users
can find a way to access internet elsewhere". Spare cards were offered and
left as a suggestion: the group has no time to make them, and teachers are
not to be asked to.

So two programs, and two cases:

| What failed | What the teacher does | Programs |
|---|---|---|
| The board, not its card | the old card into a new Pi 4 at the exhibit | `scripts/new_camera_pi_setup.py` on the station computer |
| The card (or both) | a stick from the station computer; a new card written and prepared somewhere with internet; then the exhibit | `new_camera_pi_setup.py --stick`, then `camera_pi_prepare.sh` on the Pi, then `new_camera_pi_setup.py` |

### Why the address moved onto the card (D-086)

`.246` came from the Archer's reservation for this board's MAC (camera-pipeline.md
s9). A new board, even with the old card, would have come up at a pool
address, and the station, Power Switches, RESTART CAMERAS, `pi_wake.sh`
and the card's own `fastdds.xml` all name `.246`. `new_camera_pi_setup.py`
gives any card a NetworkManager profile, `arm-lan`, holding `192.168.0.246/24`
(manual, no gateway, no DNS, autoconnect priority 100), as `new_arm_setup.py`
does for the arm's `192.168.50.2`. The reservation stays: it keeps the
router from handing `.246` to anything else. **The card there now has no
such profile**: its first `--check` says so as a WARN, and a run without
`--check` adds it (the connection drops for a moment as the address is
made its own).

### `new_camera_pi_setup.py`, on the station computer

Modelled on `new_arm_setup.py` (mycobot-hardware.md s15), and uses its
terminal, ssh and sudo machinery (that file's `Ui` and `ArmLink` take a
step list and a user since 2026-12-07). Six steps: this computer (station
closed, except for `--check`; `ROS_DOMAIN_ID` in its `ros.env`; its key; an
address on the camera computer's network); find it (at `.246`, else a
search of that network for a Raspberry Pi MAC, on the adapter's port only,
never `.73`, the panel's Pi on `eno1`; a Pi that refuses ssh is named as an
unprepared card, from the neighbour table the search fills); log in (its
key, else its password once); set it up; restart it; check it.

What it sets, each only when missing: the station's key; `video`; the
shutdown rule, `/etc/sudoers.d/arm-camera-power`, word for word as
remote-power.md s14 has it (a test holds it to `switches.py`'s
`CAMERA_PI_SHUTDOWN`); `ros.env`'s `ROS_DOMAIN_ID` (the station's) and
`ARM_DDS_PROFILE`, other lines kept, and an `ARM_CAMERA_HOST` other than
`pi` removed (a card from the second Pi becomes the first); `fastdds.xml`
naming `.246`, kept as it is if it already names only that (the old card's
file is the one measured); `multi-user.target`; the `arm-cameras` unit, from
the Pi's own `run_cameras.sh --print-service`, installed from a file
because `sudo -S` already reads the password from stdin; then `arm-lan`;
then the station's `known_hosts` for `.246`, read over a login made with
the station's own key. What it checks: a Pi 4 (a Pi 5's USB paths differ
from `cameras.yaml`'s), `noble`, ROS and the build; the service running;
its power (s5: power has crashed this board three times), from
`vcgencmd get_throttled`'s under-voltage bits, or where that says nothing
(it needs the `video` group, s8 step 4) from the Pi's `rpi_volt` alarm
and the kernel log's under-voltage lines since boot. This board logged
one at every boot in late September (camera-pipeline.md s10), so on it,
with that supply, a WARN is to be expected (ESTIMATED: no record says
whether it still does); each camera `cameras.yaml`
gives host `pi` in its socket, and the hub's own cable in another socket of
the Pi said as such; each one's `camera_info` reaching the station, by a
listener on the station's graph (`station_env.sh`), within 90 s.

Its record is in `~/.local/share/arm_station/new_camera_pi_setup/`.

### `camera_pi_prepare.sh`, on the new Pi

Section 8's hand steps, as one program run from the stick in a terminal on
the Pi's own desktop (Ubuntu Desktop 24.04 for the Pi, as both Pis run;
Desktop has no SSH server, so nothing is done over the network). Its
settings are files `--stick` wrote from the station computer's own
(`settings.env`, `ros.env`, `fastdds.xml`, the sudoers line, the key), so it
repeats none of them. It stops `apt-daily*` and `unattended-upgrades`
first (s8 step 3), keeps sudo alive while it runs, clones the stick's git
bundle (`HEAD` and the branch; 63,296,475 bytes at `99b43de`), runs
`bootstrap.sh`, sets what the station needs, and adds `arm-lan` without
bringing it up (the cable may be that place's internet; run again there
after a restart, with no internet, it says to use the Wi-Fi). It enables the
camera service without starting it: here it would wait for `.246`. The
record goes in the stick's `arm-setup/logs/`.

### Found on the way

- **`run_cameras.sh --install-service` printed `gdm: command not found`
  at every install.** The unit's heredoc is unquoted, so a backticked
  `gdm` in one of its comments ran as a command, and the installed
  comment lost the word. Harmless, and fixed (the word is no longer in
  backticks). Seen by running the new `--print-service`.

### Not known

- Whether Ubuntu Desktop 24.04's first-start screens on a Pi ask what the
  manual says they ask (user name, computer name, password). Not
  recorded for either Pi.
- How long the prepare script takes. ESTIMATED at about an hour, from the
  second Pi: `bootstrap.sh` alone ran 00:40:46 to 01:04:28 there (s8
  step 8), and the upgrade before it, 120 packages, was not timed.
- Whether `apt-get -o DPkg::Lock::Timeout=1800` outlasts an
  `unattended-upgrade` that the `systemctl stop` does not stop.
- Which physical socket of the Pi `1.1` is. The program can only say the
  hub is in a different one; the manual asks for a photo.
- The Archer's DHCP pool: `.246` outside it is assumed (D-086, what would
  overturn it).
