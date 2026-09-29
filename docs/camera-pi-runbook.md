# The camera Pi: running it, and proving it works

> STATUS: EMPIRICAL for sections 0–5 — all run on this board on 2026-09-29, from
> the OptiPlex over SSH. **Section 1's task is now DONE**: the launch file itself
> brings both cameras up on the contract topics and the station draws them.
> Section 6 is what remains unmeasured.

*Written 2026-09-29, as a handover.*

This is the operational half. `docs/camera-pipeline.md` is the measurement and the
budget; `docs/station-contracts.md` section 5 is the topic contract; D-016 and D-017
in `docs/station-decisions.md` are the reasoning. **This file is what to type.**

---

## 0. Cold start: nothing on the Pi runs by itself

**Symptom: the station GUI opens and every tile reads STANDBY, no camera feed, nothing wrong anywhere.** That is this section. It happened on 2026-09-29 after a full power-on of the whole setup.

**The station's desktop icon starts the GUI on the OptiPlex. It does not start anything on the Pi.** There is no systemd unit, no autostart, no `.desktop` entry on the camera board — section 1 is a thing a person types, over SSH, every time the Pi boots. A station with no publisher is *correctly* showing STANDBY: that is the overlay doing its job, not a fault.

Power-on order, and what each step actually needs:

| Order | Why |
|---|---|
| Router / switch | The Pi and the OptiPlex get their `192.168.0.x` leases from it. First, always. |
| OptiPlex | Nothing on it depends on the Pi. |
| Pi | Needs the switch up to get an address. |
| USB hub (cameras) | **May be last.** See below. |
| `ros2 launch` on the Pi | Must be **after** the hub, and is the step people forget. |
| Station GUI | Any time. It tolerates publishers appearing and vanishing. |

**Powering the hub after the Pi has booted is fine.** `/dev/v4l/by-path/` entries are created on plug, not at boot, and they are the same strings either way — verified 2026-09-29 with the Pi up 3 minutes before the hub was switched on. What is *not* fine is launching before the hub, because then `gscam` opens a device that does not exist yet.

Before blaming the network, check in this order — each is one command and rules out a different layer:

```bash
ping -c2 192.168.0.246                       # on the OptiPlex: is the Pi reachable at all?
ssh orbitalreach@192.168.0.246 'ls /dev/v4l/by-path/'   # did the cameras enumerate?
ssh orbitalreach@192.168.0.246 'pgrep -afc gscam'       # is ANYTHING publishing? 0 means section 1 was never run
ros2 topic list | grep cameras               # on the OptiPlex: does it cross the link?
```

An empty `ros2 topic list` (just `/parameter_events` and `/rosout`) together with `pgrep -afc gscam` returning 0 is the ordinary case: nobody started the cameras. A `pgrep` count of 2 with an empty topic list is the *interesting* case, and means the link or the DDS profile — `docs/camera-pipeline.md` section 9.

## 1. Bringing the cameras up

```bash
ros2 launch arm_bringup camera.launch.xml source:=usb
```

That starts **one `gscam_node` per `source: usb` camera in `cameras.yaml`** — today
`overhead` and `side_left` — on the contract topics.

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
mouse were each implicated. The cameras themselves are on the self-powered hub and
are not the load that matters.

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

**apt lists go stale and the failure names the wrong thing.** Installing `gscam`
failed to fetch `libpciaccess-dev`, an *Ubuntu* package superseded since the lists
were built. `sudo apt-get update` first, always.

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
