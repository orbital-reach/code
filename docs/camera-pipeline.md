# The multi-camera pipeline

> STATUS: FORWARD-LOOKING INTENT, with three exceptions. **No camera hardware has
> been connected to anything yet.** Every bandwidth figure below is arithmetic, not
> measurement. The only EMPIRICAL items are the apt package versions in section 4,
> the `net.core.rmem_max` reading in section 5, and the fact that `v4l2_camera` is
> not currently installed on the dev machine. Section 6 is the plan for turning the
> rest of this into measurement.

*Written 2026-09-22, from the design discussion that produced D-015 and D-016.*

The exhibit wants roughly five cameras watching the enclosure. This file is the
budget, the hardware traps, and the test that settles it.

---

## 1. The topology

```
  5x Arducam UVC ──► powered USB 3.0 hub ──► Pi 4 ──── Ethernet ────► OptiPlex
     (USB 2.0 devices)                     (pass-through only)        (station)
```

The Pi 4 here is the **same board that used to be the station host**, freed up by
D-015. It is not the myCobot's Jetson, and deliberately so — see D-016 for why video
stays off the board that relays joint angles.

## 2. The rule that makes it work

**The Pi forwards the camera's own JPEG frames. It never decodes them.**

Get this wrong and nothing else in this document matters. The numbers in section 3
assume pass-through; a decode-plus-re-encode pipeline puts five streams of JPEG
decode *and* five of JPEG encode on four ARM cores, and it will not keep up.

This is not a hypothetical mistake — **it is what the current code does.**
`camera.launch.xml` runs `v4l2_camera`, which publishes raw `sensor_msgs/Image`, and
`compressed_image_transport` then re-encodes that back to JPEG for the `/compressed`
topic. That is fine for one wrist camera. It does not survive five.

## 3. The budget

Per camera at 30 fps, and for five of them:

| Format | per camera | ×5 | verdict |
|---|---|---|---|
| 720p YUYV (uncompressed) | 442 Mbps | 2.2 Gbps | impossible — exceeds GigE |
| 480p YUYV (uncompressed) | 147 Mbps | 735 Mbps | fits GigE, fails USB 2.0 |
| **720p MJPEG** | **~44 Mbps** | **~220 Mbps** | **the plan** |
| 720p H.264 | ~4 Mbps | ~20 Mbps | not available on these modules |

Two hard ceilings sit in that path:

- **USB.** The chosen Arducam modules are **USB 2.0 devices**, so a USB 3.0 hub's
  SuperSpeed half goes unused and all five share **480 Mbps** (~320–400 practical) on
  the Pi 4's single VL805 high-speed domain. Buy the USB 3.0 hub anyway — it costs
  the same, contains a separate USB 2.0 hub controller, and preserves the option if
  a USB 3.0 module is ever substituted.
- **Ethernet.** The Pi 4's Gigabit port is native and does not share with USB (unlike
  the Pi 3B+). 220 Mbps of MJPEG is comfortable; anything uncompressed is not.

220 Mbps of real data inside a 480 Mbps bus **fits**. The thing that breaks is not
volume — see section 5.

## 4. What publishes it

| Package | apt version | Role |
|---|---|---|
| `ros-jazzy-usb-cam` | 0.8.1 | **evaluate first** — check `pixel_format` for an MJPEG passthrough mode |
| `ros-jazzy-gscam` | 2.0.2 | fallback, GStreamer route |
| `ros-jazzy-v4l2-camera` | 0.7.3 | **what the stack uses today — this is the one that decodes** |

`compressed_image_transport` is already installed, so the `/compressed` half of the
camera contract in `station-contracts.md` section 5 is available without new
dependencies.

**This file is the transport budget, not the camera list.** The list lives in
`arm_description/config/cameras/cameras.yaml`, which is the single source of truth
the station's camera window, the launch files and `test_camera_registry.py` all read.
Two rules in that file overlap with this one and it is authoritative on both: bind
USB cameras by **port path** (`ls -l /dev/v4l/by-path/`), and judge liveness from
`camera_info` age rather than image age — a camera whose images stall but whose info
keeps arriving has a rendering problem, not a dead cable.

Note that `cameras.launch.py` (D-009, roadmap P4) does not exist yet — `camera.launch.xml`
is still the only camera launch file, and it is still the single-wrist-camera,
`v4l2_camera`-decoding shape described above. Five cameras need P4 finished *and* the
pass-through question in section 2 answered; they are separate pieces of work.

ROS runs on the capture Pi. The "no ROS on it" rule in `raspberry-pi.md` section 1
constrains the *myCobot's Jetson*, not this board.

## 5. The three things that bite, none of which are bandwidth

**a. UVC isochronous reservation.** This is the most likely thing to stop you. UVC
reserves bus bandwidth against each camera's *declared maximum* packet size, not the
actual size of its compressed output. Five cameras that fit easily on paper can still
fail to stream together with:

```
VIDIOC_STREAMON: No space left on device
```

The standard fix tells the driver to compute realistic bandwidth for compressed
formats:

```bash
sudo modprobe -r uvcvideo
sudo modprobe uvcvideo quirks=128        # UVC_QUIRK_FIX_BANDWIDTH
```

Make it permanent in `/etc/modprobe.d/uvcvideo.conf` once it is shown to work. If it
is not enough, drop the peripheral cameras to 640x480 or 15 fps before doing anything
more drastic. Note the Pi 4's two USB 3.0 ports are on the **same** VL805 controller,
so "spread them across ports" is not a mitigation here the way it would be on the
OptiPlex.

**b. DDS drops frames long before the network does.** Measured on the dev machine,
2026-09-22:

```
net.core.rmem_max = 212992        # 208 KB, the Linux default
```

A 720p JPEG is roughly 100–200 KB. Five of those streaming through DDS will overflow
that socket buffer and drop samples, on **both** hosts. It presents as stuttering
video that looks like a camera fault, which is how it eats a day. Raise
`net.core.rmem_max` (8–16 MB is typical) and configure the DDS vendor to match.
**220 Mbps through DDS is not the same as 220 Mbps through a socket.**

**c. Recovery.** For a kiosk children power-cycle, a wedged camera has to come back
without an adult opening the enclosure. Order of escalation:

1. Driver unbind/rebind — works on any hub, no special hardware:
   ```bash
   echo '1-1.2' | sudo tee /sys/bus/usb/drivers/usb/unbind
   echo '1-1.2' | sudo tee /sys/bus/usb/drivers/usb/bind
   ```
2. Power-cycle every camera at once through the Pi 4's own root port, which `uhubctl`
   lists as supporting power switching.

A `uhubctl`-capable *hub* would give per-port power cycling, but sourcing one is a
gamble: the project documents that compatible models are scarce, and hardware
revisions have silently dropped the feature under an unchanged model number. Not
worth pre-solving — the two steps above cover the realistic cases.

Bind cameras by **hub port path**, never `/dev/videoN`, per `station-contracts.md`
section 5. Arducams frequently share a serial number, so the port is the only stable
identity.

## 6. The test that settles all of this

Buy **two** cameras, not five. One camera cannot reveal bus contention; two can, and
the difference in cost is trivial next to discovering the problem with five in hand.

```bash
lsusb -t                                          # 480M = USB 2.0, 5000M = USB 3.0
v4l2-ctl --device=/dev/video0 --list-formats-ext  # is MJPEG there, at the target res/fps?

# the real test - both at once
v4l2-ctl -d /dev/video0 --set-fmt-video=width=1280,height=720,pixelformat=MJPG \
         --stream-mmap --stream-count=300 &
v4l2-ctl -d /dev/video1 --set-fmt-video=width=1280,height=720,pixelformat=MJPG \
         --stream-mmap --stream-count=300
```

A useful tell while reading the format list: if MJPEG offers 1280x720@30 but YUYV at
the same resolution caps at 5 or 10 fps, that is the camera telling you the bus
cannot carry its raw output. Believe it.

**Record the results in this file and change the STATUS banner** when you do.

## 7. Module selection notes

The modules under consideration are Arducam 8 MP **IMX219** USB 2.0 UVC, metal case.

- **Autofocus is a liability on a fixed enclosure mount.** It hunts as the arm sweeps
  through frame, so the image pulses soft exactly when a student needs it sharp.
  Prefer fixed-focus modules; if autofocus is what arrives, disable it per boot on
  every camera:
  ```bash
  v4l2-ctl -d /dev/video0 --set-ctrl=focus_automatic_continuous=0
  v4l2-ctl -d /dev/video0 --set-ctrl=focus_absolute=<value>
  ```
  A camera *on the wrist* is the exception — its subject distance genuinely varies.
- **Stay on 4:3 capture modes.** `camera.launch.xml` already documents this trap for
  this exact sensor: the IMX219's native aspect is 4:3 and its 1080p mode is a 16:9
  **crop** with a different field of view. Choosing a 16:9 mode silently stops sim
  and hardware agreeing about what is in frame.
- **Skip HDR variants.** HDR modes typically halve frame rate for dual exposure, which
  is a bad trade on a bus that is already the binding constraint.
- **Ask the vendor the lens FOV.** It is usually absent from listings, it determines
  whether a wall-mounted camera sees the whole work area, and it cannot be fixed in
  software.

## 8. Hub notes

Powered USB 3.0, with a genuinely external supply. A 5 V/3 A brick covers five
cameras (~2 A at 150–350 mA each) with margin — **provided nothing else is plugged
in**. A "smart charging port" advertising 2.4 A shares that same 3 A budget; using it
puts the hub over. Leave it empty.

The hub adds no bandwidth. Everything still funnels through one port on the Pi 4's
VL805, so there is no performance reason to buy a better hub — only a reliability
one.
