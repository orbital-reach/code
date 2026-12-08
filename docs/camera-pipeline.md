# The multi-camera pipeline

> STATUS: MIXED. **Two cameras are now connected and measured (2026-09-28) — see
> section 6a, which is EMPIRICAL and supersedes the arithmetic in section 3 for the
> two-camera case.** Sections 1-5 remain FORWARD-LOOKING INTENT for the five-camera
> case: nothing above two cameras has been tested, and the isochronous-reservation
> failure in section 5a has *not* been reproduced or ruled out at five. Section 7
> is now partly EMPIRICAL (see 6a), and its Innomaker corner-camera subsection
> (2026-11-05) is EMPIRICAL except where it says ESTIMATED. Section 8's current budget is **wrong** and is
> corrected in 6a. Section 4 is EMPIRICAL as of 2026-09-28 — the driver question is
> settled and its old claim about `compressed_image_transport` is corrected there.
> Section 5b is EMPIRICAL and now names its hosts; 5a's `quirks=128` note has a
> correction. Section 9 (the wired link and the DDS profile) is EMPIRICAL: measured
> between the OptiPlex and the camera Pi on 2026-09-28 with a synthetic ~1 MB/s ROS
> topic, no cameras involved. **Sections 10 and 11 are EMPIRICAL and measure the whole
> path** — cameras to hub to Pi to Ethernet to the station's GUI. Section 10 does it
> over the RAW transport (a scaffold); **section 11 does it over the MJPEG
> pass-through this document is built around, and supersedes it.** Section 5c
> (recovery) remains untested, as does anything above two cameras.
>
> **2026-11-16: six at once were tried** (s7, "Six at once", EMPIRICAL): on
> one USB connection about four stream at a time, never six; on two (the
> camera Pi and the arm's Jetson), with the corners at 1024x576, all six ran
> (s7, "What fits"). The "above two cameras" lines here are out of date.
> 5a's `quirks=128` note had it backwards for MJPEG (corrected there, from
> the kernel's source).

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

**Settled 2026-09-28 — `usb_cam`, and the question in this table is answered.**

| Package | apt version | Role |
|---|---|---|
| `ros-jazzy-gscam` | 2.0.2 | **the pass-through driver.** `image_encoding: jpeg` over a `v4l2src ! image/jpeg ! jpegparse` pipeline |
| `ros-jazzy-usb-cam` | 0.8.1 | **has the mode and does not work on these modules.** See below |
| `ros-jazzy-v4l2-camera` | 0.7.3 | **cannot publish JPEG at all.** The raw half only |

**`usb_cam` was chosen first and had to be abandoned — measured 2026-09-29.** It is
the obvious candidate: `pixel_format: raw_mjpeg` is a genuine pass-through mode, its
header declares a `CompressedImage` publisher, and it is on arm64. It simply does not
work with these Arducam modules:

- **`raw_mjpeg`** publishes JPEGs that are *structurally valid* — `SOI APP0 DQT DQT
  SOF0 DHT DHT DHT DHT SOS`, terminated by `EOI` — and that decode to **~95% solid
  green**, with a thin strip of real data at the top. Frames come out at ~115 KB where
  `v4l2-ctl` and GStreamer both produce ~89.5 KB from the same mode.
- **`mjpeg2rgb`** aborts outright: `terminate called after throwing an instance of
  'char*'`.

Four things were ruled out before blaming the driver, and the order is worth copying
because each one is cheap:

| Suspect | Test | Result |
|---|---|---|
| The decoder | Decode one frame with **both** PIL and Qt | Identical green — the bytes really are green |
| The camera | `v4l2-ctl` capture, same 1600x1200 MJPG mode | Real image, 21 064 distinct colours |
| Bus contention | Run a **single** camera | Still green |
| Resolution | 1600x1200, 1280x720, 640x480 | ~95% green at every one |

**GStreamer handles the same camera and mode correctly**, which is what settles it:

```bash
gst-launch-1.0 -e v4l2src device=/dev/video0 num-buffers=12 \
  ! image/jpeg,width=1600,height=1200,framerate=30/1 \
  ! jpegparse ! multifilesink location=/tmp/gst%02d.jpg
#   -> ~89.5 KB frames, 21 221 distinct colours, most common colour 1.7% of pixels
```

No decode and no encode anywhere in that pipeline, so it is still the section 2 shape.
`gstreamer1.0-plugins-good` (which supplies `v4l2src` and `jpegparse`) is already
present on the Pi, so `gscam` adds only the ROS wrapper. Its shipped
`examples/v4ljpeg.launch.xml` is the template, with one change: that example builds
JPEG with `jpegenc` from raw video, and the point here is to take the camera's
**native** `image/jpeg` instead.

**The lesson worth keeping is about how the failure looked.** A driver advertising the
right mode, publishing the right message type at the right rate, with structurally
valid JPEGs, is indistinguishable from a working one until somebody looks at the
pixels. `ros2 topic hz` and `ros2 topic bw` were both perfectly healthy throughout.
**Check a picture, not a rate.**

Both are on **arm64** as well as amd64 (checked 2026-09-28), which is what D-015's
"both hosts are amd64" argument stopped covering once D-016 put the Pi back on the
critical path. `usb_cam` is not light — it pulls `ffmpeg`, `libavcodec`,
`libavformat`, `libswscale`, OpenCV and `cv_bridge`. `gscam` is, since GStreamer is
already installed.

Evidence read out of the shipped binaries rather than from documentation — which is
worth doing before an install, and is how the `raw_mjpeg` mode was found in the first
place:

- `libusb_cam_node.so` carries both `raw_mjpeg` and `mjpeg2rgb` as distinct
  `pixel_format` values, and `usb_cam_node.hpp` declares
  `rclcpp::Publisher<sensor_msgs::msg::CompressedImage>::SharedPtr
  m_compressed_image_publisher` with a `/compressed` topic suffix. **Picking
  `mjpeg2rgb` by mistake would look like it worked** and would decode on the Pi,
  which is the one thing section 2 forbids.
- `libv4l2_camera.so` offers only `rgb8`, `mono8`, `yuv422_yuy2`, `yuv422` as
  `output_encoding`, with no `jpeg`/`MJPG`/`compressed` string anywhere and an input
  table of `YUYV`/`UYVY`/`GREY`. It also has **no frame-rate parameter at all** — its
  whole parameter set is `video_device`, `pixel_format`, `output_encoding`,
  `image_size`, `camera_frame_id`, `camera_info_url` — so `image_size` is the only
  bandwidth lever on that branch. `usb_cam` does have `framerate`.
- The two drivers do **not** share parameter names: `usb_cam` says `frame_id` and
  `image_width`/`image_height` where `v4l2_camera` says `camera_frame_id` and a single
  `image_size` pair.

**Correction, 2026-09-28: `compressed_image_transport` is NOT installed** on either
the station host or the camera Pi. Only `ros-jazzy-image-transport` (5.1.8) core is
present, and no `package.xml` declared the plugin package, so nothing would have
installed it. This file previously claimed the opposite; that reading was taken on
the **WSL2 dev machine** and was never true of the two hosts that matter.

The claim is now moot rather than fixed: `usb_cam` depends on
`ros-jazzy-image-transport-plugins`, so declaring the driver brings the JPEG codec
with it. **The general lesson is the one worth keeping — say which host a reading
came from.** The same omission made the `net.core.rmem_max` figure in section 5b
wrong for both real machines.

**This file is the transport budget, not the camera list.** The list lives in
`arm_description/config/cameras/cameras.yaml`, which is the single source of truth
the station's camera window, the launch files and `test_camera_registry.py` all read.
Two rules in that file overlap with this one and it is authoritative on both: bind
USB cameras by **port path** (`ls -l /dev/v4l/by-path/`), and judge liveness from
`camera_info` age rather than image age — a camera whose images stall but whose info
keeps arriving has a rendering problem, not a dead cable.

**`cameras.launch.py` now exists** (D-009, 2026-09-28). It reads `cameras.yaml` in an
`OpaqueFunction` and starts one driver node per `source: usb` camera, on the contract
topics; `camera.launch.xml` is a thin wrapper around it. The old file could only ever
start **one** camera — its node was `name="wrist_camera" namespace="wrist_camera"`,
both literal, so a second include collided on node names.

Which driver each camera gets is its **`transport`** field in `cameras.yaml`
(`raw` | `compressed`), per camera and orthogonal to `source` — see D-017. Its
`video_device` argument is gone: it defaulted to `/dev/video0`, the binding this file
and the registry both refuse.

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

**`quirks=128` only helps COMPRESSED formats, which is easy to misread as a general
fix.** It is `UVC_QUIRK_FIX_BANDWIDTH`, and all it does is make the driver compute a
realistic reservation for a format whose compressed output is far smaller than its
declared maximum. **YUYV's declared maximum IS its actual size**, so this does nothing
for uncompressed capture. If two YUYV streams will not co-exist, that is a finding
about raw capture rather than a bug to work around — and one more argument for
section 2.

**Corrected 2026-11-16: the reverse.** In `uvc_fixup_video_ctrl`
(`drivers/media/usb/uvc/uvc_video.c`, read at the kernel's `v6.8` tag and on
`master`; the camera Pi runs Ubuntu's `6.8.0-1068-raspi`, whose own patches
were not read), the quirk's block runs only under
`!(format->flags & UVC_FMT_FLAG_COMPRESSED)`, and it recomputes the payload
size from width x height x bits per pixel: **uncompressed formats only**. For
MJPEG, this pipeline's format, `quirks=128` changes nothing. The paragraph
above and the next one are left as written, and neither fix has been tried.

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

**b. DDS drops frames long before the network does.** Per host, and the host matters —
an earlier version of this section gave one number without saying whose it was:

| Host | `net.core.rmem_max` | Read |
|---|---|---|
| WSL2 dev machine | `212992` (208 KB, the Linux default) | 2026-09-22 |
| OptiPlex (station) | `4194304` (4 MB) | 2026-09-28 |
| **Camera Pi** | **`212992`** (the default) | 2026-09-28 |

**Both ends need raising, and the capture Pi is still untouched.** Tuning only the
receiver is the obvious half-fix. It has not bitten yet — a 0.92 MB raw frame moved
over the wire at 9.26 fps through a 208 KB buffer with no visible loss (section 10) —
but that is one camera's worth of headroom, not five.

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

> Note a bug in the command block above: `/dev/video1` is **not** the second camera.
> Each of these Arducams claims two video nodes (capture at `index0`, metadata at
> `index1`), so a two-camera Pi enumerates `video0`+`video1` for the first and
> `video2`+`video3` for the second. The pair to stream is `video0` and `video2`.
> Check `.../index0` in `/dev/v4l/by-path/` rather than counting `/dev/video*`.

## 6a. Results — 2026-09-28 (EMPIRICAL)

Two Arducam 8 MP UVC modules on a self-powered Genesys Logic hub, Pi 4B, Ubuntu
24.04, kernel 6.8.0-1064-raspi. Both enumerate at 480M as predicted. Measured with
MJPEG delivered **undecoded** (`CAP_PROP_CONVERT_RGB=0`), i.e. the pass-through
shape section 2 requires — not the `v4l2_camera` decode path.

All runs: 150-300 frames, exposure pinned manual (see "auto-exposure" below).

| Mode | per camera, both streaming | drops | worst gap |
|---|---|---|---|
| 1600x1200 (4:3) | 27.3 fps, ~50 KB, **~10-12.5 Mbps** | 0 | 41 ms |
| 1920x1080 (16:9 crop) | 30.1 fps, ~46 KB, ~11 Mbps | 0 | 36 ms |
| 1280x720 (16:9 crop) | 27.3 fps, ~22 KB, ~5 Mbps | 0 | 40 ms |
| 800x600 (4:3) | 27.4 fps, ~14 KB, ~3 Mbps | 0 | 40 ms |

**Two cameras cost nothing over one.** Single-camera baseline at 720p was also
27.3 fps; adding the second changed neither frame rate nor drop count. Bus
contention does not appear at two.

**Section 3's 44 Mbps/camera estimate is roughly 4x too pessimistic.** These
modules rate-control to a near-constant frame size: under max gain and max
brightness (amplified sensor noise, deliberately incompressible) 1600x1200 gave
avg 55 KB / **peak 57 KB** — a distribution so tight that per-camera bitrate is
bounded and scene-independent. Budget **~12.5 Mbps per camera at 1600x1200**,
so five ≈ 63 Mbps, not 220. Bandwidth is not the constraint it was feared to be.

**`VIDIOC_STREAMON: No space left on device` (section 5a) did not occur** at two
cameras, with `uvcvideo` quirks left at the default (`/sys/module/uvcvideo/
parameters/quirks` = `4294967295`, i.e. unset). No `quirks=128` needed *so far*.
This is the finding least safe to extrapolate: isochronous reservation scales with
camera count, and two is a weak test of it. Section 5a stands as written for five.

### What actually bit, which was none of section 5's three

**Power.** The Pi hard-crashed twice mid-test (22:35:01, 22:36:45), the second
leaving `hwmon hwmon1: Undervoltage detected!` in the journal — the Pi's own PMIC
on its 5 V input rail, not the hub's. Recovered by unplugging a backlit USB
keyboard from the Pi's own ports. Two contributors, both avoidable:

- **Section 8's current figure is wrong.** These modules declare
  `bMaxPower = 500 mA` each, not the assumed 150-350 mA. Five declare **2.5 A**,
  which a 5 V/3 A brick does *not* cover with margin. Size the hub supply from
  500 mA/camera. (The hub is genuinely self-powered — `bmAttributes 0xe0` — so
  this load lands on its brick, not the Pi.)
- **Do not put other USB loads on the Pi itself.** Keyboard and mouse were on the
  Pi's own ports while the cameras were on the hub. That plus CPU load was enough
  to sag the rail. Check `/sys/class/hwmon/hwmon1/in0_lcrit_alarm` (0 = healthy);
  `vcgencmd` does not work on this Ubuntu image (no `/dev/vcio`).

The crash happened while decoding MJPEG in OpenCV — the exact anti-pattern
section 2 forbids. The no-decode runs above never tripped it, temperature stayed
49-52 °C. This is a second, independent argument for pass-through: it is a
*power* requirement on a Pi, not only a throughput one.

### Confirmed traps

- **Both cameras report `SerialNumber: SN0001`.** `/dev/v4l/by-id/` therefore
  contains **one** entry pair, for whichever enumerated last — the other camera is
  silently absent. Binding by-id yields one camera and an enumeration race.
  Section 5's "bind by port path" rule is confirmed and is not optional:
  ```
  /dev/v4l/by-path/platform-fd500000.pcie-pci-0000:01:00.0-usb-0:1.1.1:1.0-video-index0
  /dev/v4l/by-path/platform-fd500000.pcie-pci-0000:01:00.0-usb-0:1.1.2:1.0-video-index0
  ```
- **The section 6 "useful tell" fired exactly as described.** MJPEG offers 30 fps
  at every resolution; YUYV caps at **10 fps** at 720p/800x600/640x480 and is not
  offered at all above 720p. The bus cannot carry raw output. MJPEG is mandatory.
- **Autofocus (section 7) is present but defaults off** — `Focus, Automatic
  Continuous` reads 0, `Focus, Absolute` 1. The per-boot disable is not needed on
  these units as shipped, but the control exists, so something could turn it on.

### Auto-exposure is a frame-rate trap

`Exposure, Dynamic Framerate` (`0x009a0903`) reads **1** on these modules although
its own default is 0. It lets the sensor halve frame rate to lengthen exposure, so
in a dim room a camera silently runs slow and looks like bus contention. First
720p measurement was **18.3 fps** for this reason alone; pinning exposure took the
same camera to 27.4 fps with no other change. Per boot, per camera:

```
Auto Exposure                0x009a0901 = 1   # manual
Exposure Time, Absolute      0x009a0902 = 157 # 100us units; tune to the enclosure
Exposure, Dynamic Framerate  0x009a0903 = 0   # do not trade fps for exposure
```

The exhibit's enclosure needs enough light that a fixed exposure is viable; this
is a lighting requirement, not only a software setting. Note nothing here hits a
full 30 fps at 4:3 — 27.3 fps appears to be this sensor's real ceiling in those
modes, and 1920x1080 is the only mode that reached 30.1.

### Still unmeasured

Three, five cameras; DDS/`rmem_max` behaviour (section 5b) — untested, no ROS node
was involved in any of the above; Ethernet transport to the station; and the
recovery procedures in section 5c.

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
- **Stay on 4:3 capture modes** on the Arducam. `camera.launch.xml` already documents this trap for
  this exact sensor: the IMX219's native aspect is 4:3 and its 1080p mode is a 16:9
  **crop** with a different field of view. Choosing a 16:9 mode silently stops sim
  and hardware agreeing about what is in frame. **The Innomaker corner cameras
  are the reverse**: their 4:3 modes are the crops (below).
- **Skip HDR variants.** HDR modes typically halve frame rate for dual exposure, which
  is a bad trade on a bus that is already the binding constraint.
- **Ask the vendor the lens FOV.** It is usually absent from listings, it determines
  whether a wall-mounted camera sees the whole work area, and it cannot be fixed in
  software.

### The Innomaker U20CAM-1080p-S1, for the four corners (2026-11-05, EMPIRICAL)

Bought because the Arducam's view, 62.3 degrees across at 1600x1200
(`fiducial-tags.md` s10), was too narrow from a corner; the simulated corner
views assume 85.9 (`hfov="1.5"`). One module, on the camera Pi's hub port 3
(`usb-0:1.1.3`), with `arm-cameras` running and not holding it. Read and
streamed over SSH; nothing on the Pi was changed.

| | |
|---|---|
| USB | `0c45:6366`, the Arducams' ID too (lsusb's name for it, "Webcam Vitade AF", is its database's, not the camera's). Product `Innomaker-U20CAM-1080p-S1`, serial `SN0001` like every Arducam, so bind by port path. Bus-powered (`bmAttributes 0x80`), `MaxPower 500mA`, as the Arducams |
| MJPEG modes, all listed at 30 fps | 1920x1080, 1280x960, 1280x720, 1024x576, 800x600, 640x480, 640x360. **No 1600x1200**: asked for it, `gst-launch-1.0` stops with `streaming stopped, reason not-negotiated (-4)` |
| YUYV | 640x480 and 640x360 at 30 fps, 1280x720 at 10, 1920x1080 at 5 |
| Frame rate measured | 27.37-27.55 fps in every MJPEG mode, `v4l2-ctl --stream-mmap`'s last running reading over 90 frames each, a lit room, auto exposure |
| Focus | **fixed**: no focus control at all |
| `exposure_dynamic_framerate` | reads 1 although its default is 0: the frame-rate trap of s6a, on this module too. Nothing sets it under gscam |
| Frame size, room scene with a person moving | 1920x1080 148.2 KB mean (167.3 max), about 33 Mbps at 27.5 fps; 1280x720 93.2 KB (21 Mbps); 1280x960 95.8 KB; 640x480 34.1 KB |
| USB reservation while streaming | alternate setting 5, `wMaxPacketSize 0x1320` (3 x 800 = 2400 bytes a microframe), at 1920x1080, 1280x720 and 640x480; setting 4 (2 x 800) at 1280x960. Read from `/sys/bus/usb/devices/1-1.1.3:1.1/bAlternateSetting` while a `gst-launch-1.0` streamed |

**The 4:3 modes are crops; every 16:9 mode is the whole view.** Each mode's
picture was matched against the others (SIFT and a RANSAC similarity fit, on
the per-pixel median of each mode's last 40-60 frames, which washes out a person
moving in front of a still camera):

| Fitted | Inliers | Scale | Lands at |
|---|---|---|---|
| 640x480 into 640x360 | 94 | 0.7503 | x 79.4-559.6 of 640, full height |
| 800x600 into 640x360 | 88 | 0.5989 | x 80.4-559.7 of 640, full height |
| 1280x960 into 1280x720 | 72 | 0.7506 | x 158.5-1119.1 of 1280, full height |
| 1280x720 into 1920x1080 | 366 | 1.4999 | x 0-1919.9, y 0.1-1079.8: edge to edge |
| 1920x1080 into 1920x1080, before and after | 926 | 1.0000 | the camera did not move |

So 4:3 keeps the middle 75% of the width (480 of 640), and 1280x720,
1024x576 and 640x360 all fit edge to edge into each other. The first
1920x1080 capture, taken while the module was being handled, matched the
others too little to fit (4 to 8 inliers); the second set above, with the
camera still, settles it.

**Its field of view in degrees is NOT measured.** Listings disagree: most say
130 degrees, one says 103, and one buyer says the real view is half of what is
advertised. A picture of a room shows strong barrel distortion and dark
corners. A calibration (the `fiducial-tags.md` s10 recipe) gives it, and is
needed anyway for the tags; with a lens this wide, whether OpenCV's usual
five-coefficient model fits it is open.

**What follows for the software** (built 2026-11-05): each corner camera runs
at 1920x1080 (1280x720 since 2026-11-16: "Six at once", below) from its own `image_width` and `image_height` in `cameras.yaml`,
which beat the launch's one size (`cameras.launch.py`'s `camera_options`).
Without that, the Pi's `ros.env` gives it 1600x1200, which it does not
have (above). A size misspelled in both names is ignored rather than
refused, and leaves it there (`station-contracts.md`).

**ESTIMATED, not tested: six cameras on one bus.** USB 2.0 gives periodic
transfers at most 80% of a 125 us microframe, about 6000 of its 7500 bytes.
At 2400 bytes each, two of these fit and a third does not, by that
arithmetic alone (it leaves out protocol overhead, and the Arducams'
reservation was never read). If they fail together with `No space left on
device`, s5a's `quirks=128` is the first thing to try. Six cameras have never
streamed at once here. **Superseded 2026-11-16 by "Six at once", below**: they
did not fail with `No space left on device`, and `quirks=128` does not apply to
MJPEG (s5a's correction).

### Six at once, 2026-11-16 (EMPIRICAL)

All six plugged in for the first time: the ELP overhead on hub port 1 at
1920x1080, the wrist Arducam at `ros.env`'s 1600x1200, and the four
Innomakers at 1920x1080. **About four stream at a time, five at best, never
six.** The others start a stream and get no frames, or lose them seconds
later, and a waiting camera starts the moment others stop: the wrist at 02:38
and the overhead at 02:57 (the Pi's clock, 3.5 days slow that day: it had no
internet), each within seconds of four or five others going silent together.
In the journal, one line per camera and try:

```
wrist: no camera_info after 45s - it has never published. Exiting so this camera alone is retried. Check the cable, and journalctl for the driver error.
```

```
front_right: was publishing, silent for 8.0s. Exiting so this camera alone is retried.
```

**Not a cable, and not power, as far as was read.** No disconnect but the
ones made by hand, `in0_lcrit_alarm` 0, the Pi's CPU 31-42% busy. The kernel
was quiet through nearly every dropout. Besides six `rcu_preempt detected
expedited stalls` lines (in pairs and singles, 02:38 to 03:12), its only
complaints were one burst of 57 of these, all for slot 6, between 02:59:47
and 03:01:02 (which camera slot 6 is was not found):

```
xhci_hcd 0000:01:00.0: WARN Event TRB for slot 6 ep 2 with no TDs queued?
```

and two `uvcvideo ...: Failed to resubmit video URB (-1).`, one of them at the
service's restart. Every camera trying to stream held its alternate setting
(`bAlternateSetting` 5, the overhead 6, read from sysfs while the wrist had
not published for nine minutes), so **the Pi granted every reservation and
then did not deliver them all**, where s5a expected `No space left on
device`. sysfs's `ep_8*/wMaxPacketSize` reads `0320` and `0400` without the
transactions-per-microframe bits, so the totals were not read.

**The corners at 1280x720 did not make six fit** (`1ec0e64`, the Pi's service
restarted on it): five came up together, three of them went silent within
about 30 s, and over the next ten minutes every one of the six dropped out at
least once, 9 dropouts or failed starts between 03:18:00 and 03:20:09 alone.
A 720p frame is 93 KB to 1080p's 148 KB (above), but these modules hold the
same alternate setting 5 at both sizes (above), which would explain it
(inferred, not measured; the table below bears it out). Superseded the same
day: the corners went to 1024x576, below.

On the station's side the same day, with the four corners at 1080p and the
wrist streaming (front_right going on and off): each camera is subscribed
twice on the OptiPlex (`station_gui` and `tag_detector_<id>`), and the Pi
sent 216 Mbps. Later, with the corners at 720p, `station_gui`'s DDS socket
was dropping about 40 datagrams a second (s9, 2026-11-16).

**Moving cameras between the Pi's own ports would not help**: all of them sit
behind the one USB 2.0 hub inside the Pi (s5a). Not decided: what to do about
six. The measurement points at splitting them across two USB 2.0 controllers
(a second capture machine, or a board with two); running four or five is the
other way. Decided the same day, below.

### What fits: two connections, the corners at 1024x576 (2026-11-16, EMPIRICAL)

**The reservation belongs to the mode.** The arm's Jetson has a USB 2.0
connection of its own, and its controller, unlike the Pi's, refuses a stream
that does not fit and names the setting it was asked for:

```
usb 1-2.3.3: Not enough bandwidth for altsetting 6
```

while GStreamer's `v4l2src` stops with `Failed to allocate required memory`
(`Buffer pool activation failed`). With the wrist and the overhead streaming
there, each mode of an idle corner camera was tried for a few frames, and
`bAlternateSetting` was read from sysfs while a stream ran. All three models
offer the same settings (`lsusb -v`): 3 is 1 x 800 bytes a microframe, 4 is
2 x 800, 5 is 3 x 800, 6 is 3 x 1024.

| Camera | Mode | Setting |
|---|---|---|
| Innomaker corner | 1920x1080, 1280x720, 800x600, 640x480 | 5 |
| | 1280x960 | 4 |
| | **1024x576** | **3** |
| | 640x360 | 2 |
| ELP overhead | 1920x1080, 1280x720 at 60, 1024x768, 1280x1024, 800x600 at 60 (640x480 at 120 did not start) | 6, every one |
| Arducam wrist | 1600x1200, 1280x720 | 5 |
| | 1920x1080 | 6 |
| | 800x600, 640x480 | 3 |

So **two cameras to a USB 2.0 connection at their usual modes**: the wrist
with the overhead, or with a corner at 1280x720, streamed on the Jetson, and
the third at setting 5 or 6 was refused either way. A corner at 1024x576
beside the wrist and the overhead was accepted, and those two kept their
frame rates (18.2 and 29.8 fps) while it ran. 1024x576 is 16:9, the whole
view (above); on the Jetson it gave 150 frames in 6.3 s including the ssh
login and start-up, 53 KB a frame.

**The layout that runs all six** (`b46c5f4`; the Pi's service restarted on it
at 03:58:21 on the Pi's clock): the four corners on the camera Pi at
1024x576, setting 3 each, 3200 bytes together, and the wrist and the overhead
on the Jetson's hub (its strip's ports 2 and 3), 5472 bytes. All four corners
published within 12 s of the service starting, with no dropout and no kernel
line about USB in the next 2.5 minutes. At the station, over 15 s, every
camera's `camera_info` arrived with no gap over 0.07 s: the corners and the
wrist at 18.2-18.3 a second, the overhead at 29.8.

**The Jetson's two were a trial at first.** No ROS runs there. A scratch
relay on the OptiPlex ran `gst-launch-1.0 v4l2src ... ! image/jpeg ! fdsink`
over ssh with `GST_REGISTRY_UPDATE=no`, split the JPEGs, and published the
cameras' own topics. The registry it found kept its old date, and one test's
empty file in the Jetson's RAM disk (`/dev/shm`) was removed straight after.
The Jetson was 81% idle with both cameras, the ssh sessions costing about a
fifth of one core.

**The station's since `94d0632` (D-071).** `arm_hardware`'s `jetson_cameras`
does what the trial did for every camera `cameras.yaml` marks `host: jetson`,
and `run_station.sh` starts it where the real arm is configured. Started by
hand the way that script starts it, both cameras were streaming 2 s later,
and all six reached the station with no `camera_info` gap over 0.07 s in
15 s. The Pi's service, restarted on the same commit, starts only the four
corners (`running 4 camera(s)` in its journal). The relay's log is
`${TMPDIR:-/tmp}/arm_station_jetson_cameras.log` on the station host.

**Not measured:** why the corners and the wrist give 18 frames a second and
not 30. s6a's auto-exposure trap is the first suspect: front_left, the wrist
and the overhead read `exposure_dynamic_framerate` 1 with auto exposure on
(2026-11-16; the Jetson's `v4l2-ctl` calls it `exposure_auto_priority`; the
other corners were not read), though the overhead gives 30 all the same.
Nothing has been changed. Nor how long the six stay up beyond those minutes,
or how the relay does when the arm is switched off and on again.

**A second camera Pi since 2026-11-19 (D-077).** `orbitalreach-pi3`, a Pi
4B with a USB 2.0 connection of its own: a camera marked `host: pi3` runs
there. Set up, no camera on it yet (`camera-pi-runbook.md` s8). **Retired
2026-12-08**, never given a camera; `host: pi3` stays, unused.

## 8. Hub notes

Powered USB 3.0, with a genuinely external supply.

> **CORRECTED 2026-09-28 (EMPIRICAL, see 6a).** The current figure below is wrong.
> The actual modules declare `bMaxPower = 500 mA` each, not 150–350 mA. Five declare
> **2.5 A**, so a 5 V/3 A brick has almost no margin rather than comfortable margin.
> Size the supply at 500 mA/camera — for five that means a 4 A+ brick, or splitting
> the cameras across two powered hubs. Undervoltage here crashes the Pi outright; it
> did twice on 2026-09-28.

~~A 5 V/3 A brick covers five cameras (~2 A at 150–350 mA each) with margin~~ —
**provided nothing else is plugged in**. A "smart charging port" advertising 2.4 A
shares that same 3 A budget; using it puts the hub over. Leave it empty.

Keep other USB loads off the *Pi's own* ports too, not just the hub's. A backlit
keyboard on the Pi was enough to help sag its 5 V rail (6a).

The hub adds no bandwidth. Everything still funnels through one port on the Pi 4's
VL805, so there is no performance reason to buy a better hub — only a reliability
one.

## 9. The wired link, and keeping DDS on it

*Measured 2026-09-28 on the OptiPlex and the camera Pi, no cameras attached.*

**The dev network.** Both machines are on two networks at once: the home Wi-Fi
(192.168.1.0/24) for internet and SSH, and an unmanaged TP-Link Archer
(192.168.0.0/24, nothing in its WAN port, factory DHCP) for ROS. Three things go
wrong on a machine connected like that. Two of them happen without any error:

- **A default route to a switch with no internet.** The Archer's DHCP hands out
  itself as gateway. On both machines it lost to Wi-Fi only because
  NetworkManager's connectivity check failed on the wired link and added 20000 to
  its metric (20100 vs 600). Before that check has run after a boot, the wired
  route (100) wins and internet traffic goes nowhere. Fixed on both machines with
  `nmcli con mod "Wired connection 1" ipv4.never-default yes ipv4.ignore-auto-dns yes`.
- **The Archer as a DNS server.** Harmless as measured: it answers `REFUSED`, and
  systemd-resolved falls through to the Wi-Fi router. `ignore-auto-dns` above
  removes it anyway.
- **DDS uses both networks.** Fast DDS binds every interface. With the Pi
  publishing ~1 MB/s to the OptiPlex, about a third of the received bytes came in
  over Wi-Fi (5177 KiB cable, 2456 KiB Wi-Fi in one window). Five camera streams
  would do the same to the home Wi-Fi.

**The fix, and the trap inside it.** `~/.config/arm_station/fastdds.xml` on each
machine is a Fast DDS profile whose `interfaceWhiteList` names that machine's
wired address. With it, the same test measured 2966 KiB on the cable and 6-8 KiB
on Wi-Fi, which is background noise. But if the named address is not present
when a node starts (cable out, switch off, started before DHCP answered), Fast
DDS logs `All whitelist interfaces were filtered out` and even two nodes on the
**same machine** stop seeing each other. That would stop the station and the
whole arm stack. Adding `127.0.0.1` to the whitelist, adding an SHM transport, or
adding loopback initial peers did not bring local discovery back (Fast DDS
2.14.6).

So the profile is conditional. `ros.env` names it as `ARM_DDS_PROFILE`, and
`scripts/station_env.sh` turns it into `FASTRTPS_DEFAULT_PROFILES_FILE` only if
every address it lists is on the machine at that moment. Without the cable, ROS
behaves as it did before: it works, but may use Wi-Fi or Tailscale. `run_station.sh --check`
prints which case applies. ~~Not yet measured: pulling the cable while nodes are
already running with the profile.~~ Measured on a stand-in, 2026-11-24, below.

**When the address goes while nodes run (2026-11-24, D-080).** The trailer's
emergency stop cuts the router's power too (the user, 2026-11-24), so the
station's wired link loses its router while the station runs. Not measured on
the OptiPlex. Measured on the dev laptop (Fast DDS 2.14.7, `ros-jazzy-fastrtps`)
in a private network namespace (`unshare -rn`), so no real interface was
touched: a dummy interface as the wired link, a profile rebuilt from this
section's description (UDPv4 with `interfaceWhiteList` naming the dummy's one
address, `useBuiltinTransports` false; the station's own file was not read),
a talker at 10 Hz and listeners on a private domain. Each step lasted 8 s:

| What the link did | A listener already running | A listener started now |
|---|---|---|
| Lost carrier, address kept | as before: 80 messages in the 8 s | - |
| Lost its address | **nothing, from that instant** | **nothing, ever**: not after the address came back either (20 s more) |
| Address back | hearing again within 0.04 s; of what was sent meanwhile only the last 10 came (the publisher's history depth), at once | hears within 0.6 s |

The listener started without the address printed this, the same line as at a
start without the cable:

```
[TRANSPORT_UDPV4 Error] All whitelist interfaces were filtered out -> Function UDPv4Transport
```

The same steps with the profile's UDPv4 plus an `SHM` transport (both in
`userTransports`): the running listener heard as before throughout, 80
messages in each 8 s, and the one started without the address still heard
nothing, ever. With no profile at all, the running listener heard as before
too (the namespace
had no other interface, so what a new one does there says nothing about the
OptiPlex).

So with the profile as described here, **an emergency stop very likely
deafens the station's nodes to each other until the router is back**, if
NetworkManager takes the address away when the link dies (expected; how fast
on the OptiPlex is not measured), and **anything started meanwhile stays deaf
until it is restarted**. D-080 is built around both: the supervisor decides
the cut by itself and keeps saying it, so the GUI shows it once it hears again,
and RESTART EVERYTHING starts no stack until the profile's address is back
(`arm_power.network_ready`). Adding SHM to the OptiPlex's profile would keep
a running station talking through a stop; not tried there, and the camera
Pi's traffic is UDP either way. The scripts are not in the repo; the method is
above.

The whitelisted addresses have to stay fixed, which means DHCP reservations on
the Archer (OptiPlex `54:bf:64:7e:ef:88` -> 192.168.0.220, Pi `d8:3a:dd:40:01:08`
-> 192.168.0.246). If an address changes, the profile silently stops applying and
traffic can go over Wi-Fi again, until `fastdds.xml` is updated.

**Tailscale.** Both machines also run Tailscale (`tailscale0`, 100.x). As
measured it does not interfere: neither accepts subnet routes, uses an exit
node, or advertises routes, so Tailscale's routing table (52, which `ip rule`
checks before `main`) holds only tailnet addresses and 192.168.0.x still goes
out the cable. Tailscale between the two machines chose the cable for its direct
path (`tailscale ping` answered via 192.168.0.246 in 1 ms), and
`ssh orbitalreach@100.77.155.20` is the way into the Pi that doesn't depend on
either local address. The trap to avoid: `tailscale up --accept-routes` on
either machine while any tailnet node advertises 192.168.0.0/24, which is a
common home subnet. Table 52 would then take the Archer's subnet away from the
cable, before the whitelist or anything else gets a say.

**Setting the Archer up, and what cost time (2026-09-28).**

- **There is no wizard until you open its page.** Out of the box the Archer runs
  on factory defaults (DHCP on, 192.168.0.1, both Wi-Fi radios broadcasting
  `TP-Link_B3C8`). The setup only appears in a browser at `http://192.168.0.1`.
- **After you create the admin password, it sends you to `tplinkwifi.net`, and that
  fails.** That name only points at the router when you use the router as your
  DNS server, and `ignore-auto-dns` stops that. The lookup goes to public DNS and
  lands on TP-Link's website, which says "you aren't connected to your TP-Link
  network". The password was saved: go back to `http://192.168.0.1`.
- **Smart Connect is irrelevant.** It only merges the two bands' settings. Untick
  "Enable Wireless Radio" for 2.4 GHz and 5 GHz. The wired ports keep working.
  Confirm from a machine with Wi-Fi: `nmcli dev wifi list --rescan yes` should
  show nothing with BSSID `50:91:E3:41:B3:*`. The first rescan after saving still
  showed the 2.4 GHz network.
- **The address reservations can only be checked in the router.** Renewing a
  lease proves nothing: a client asks for its previous address and gets it
  whether or not it is reserved. Read the reservation list and compare the MACs
  character by character.
- **`nmcli con mod` over SSH needs sudo** (`Insufficient privileges`): polkit
  allows a desktop user to change connections locally, not from an SSH session.
  Apply the change with `sudo nmcli dev reapply eth0`, not `con up`: `con up`
  restarts the link, and that drops the SSH session if it is running over that
  cable.
- **SSH from the OptiPlex to the Pi** uses a key, not a password
  (`ssh-copy-id`, 2026-09-28). The Pi has three addresses (cable, Wi-Fi,
  Tailscale), and `known_hosts` stores each one separately, so a key accepted
  for one still gives "Host key verification failed" on another.

**The OptiPlex's profile asks for 4 MB socket buffers (2026-11-16).** With the
cameras streaming, `station_gui`'s DDS socket dropped about 40 datagrams a
second, and two tag detectors' 1 or less (`/proc/net/udp`'s per-socket drops
over 8 s); `RcvbufErrors`, system-wide, read 62/s and later 159/s. Every DDS
socket had the kernel's default 208 KB (`ss -uampn`: `rb212992`): this
profile set no size, and with `useBuiltinTransports` false there is no shared
memory either, so every ROS message between two processes on the OptiPlex
goes through these UDP sockets as well (about 25,000 datagrams a second in
that day, nearly all of them local). `sendBufferSize` and `receiveBufferSize`
of 4194304, the OptiPlex's `rmem_max` and `wmem_max`, were added to the
`arm_lan` transport; the old file is `fastdds.xml.bak-2026-11-16` beside it.
Checked first with a listen-only node on the station's domain: `rb8388608` on
every DDS socket (the kernel doubles the request), 44-45 nodes discovered, and
the overhead's frames arriving. **Not yet measured: the drops once the
station runs on it.** Only processes started afterwards use it. The camera
Pi's profile and its 208 KB `rmem_max` are unchanged; it dropped nothing
(`RcvbufErrors` and `SndbufErrors` 0).

### The GUI lagging under six feeds: draw-rate caps (2026-11-16)

The operator, with the station flying the screen arm, the twin up and both
windows maximized on the two monitors:

```
the gui seems to have some lag
```

Measured on the running station (6-core OptiPlex, load average 5.9 rising
to 13.0 within the minute looked at, the box ~75% busy):

- the `station` process held ~101% of one core (top, 3 s delta). Inside it,
  per-thread `/proc` samples over 3 s: the bridge's spin thread ~75% of a
  core, the Qt main thread ~12%. The spin thread decodes every camera JPEG
  (D-016 puts the decode on the station). That the busy spin thread starves
  the Qt loop through the GIL is inferred, not measured.
- the six tag detectors read 15-40% of a core each, ~1.2 cores together, at
  their 10 pictures a second.
- the screen arm's twin (gzserver and its four nodes, the camera bridge
  with them) about 0.7 of a core. No relaunch loop: one gzserver, started
  once (the 2026-11-02 lag's cause, `flashlight.md` s9, was checked first).
- after the arm was switched off mid-look, `ps` still said 104% for the
  `station` process - but `ps`'s %CPU is the LIFETIME average, and nearly
  all of that life had the six feeds. What the corner feeds alone cost was
  not measured; the station was closed before an instantaneous sample.

Three caps went in the same day (nothing yet measured with them on):

- `arm_station`'s `ros/bridge.py`: CAMERA_DRAW_HZ 15 - frames over it, per
  camera, are dropped before the JPEG decode.
- `arm_hardware`'s `jetson_cameras`: `max_publish_hz` 15 (0 publishes every
  frame) - frames over it are dropped before DDS, and its report now says
  `<id> N fps read, M published`. The gst caps still ask the camera for its
  full rate; which modes offer less was not checked (the arm was off).
- `scripts/run_station.sh`: the station's tag detectors get
  `max_rate_hz` 4 (the node's own default stays 10; the throttle sits
  before their decode).

The frame sizes were left alone on purpose: the Arducam's 16:9 modes are
crops (s6a), the ELP's 1280x720 is a 60 fps mode (s7), and a calibration is
per size, so shrinking a feed risked more than it saved.

**Still to see: the station's CPU, and the felt lag, with the caps in.**
The arm was off by the end of the session, so the relay's cap has not seen
a frame either. *Seen 2026-11-20, below.*

### The station with the caps in, 2026-11-20 (EMPIRICAL)

The operator, of the six feeds: "maybe a little choppy, and maybe some
delay". Read at 16:14-16:20 from the running station (up 4 minutes, all six
cameras and six tag detectors live), with scratch subscribers that changed
nothing:

- **The box was about 57% busy** (`vmstat`: 40 and 44% idle), load average
  5.7-6.0 on 6 cores. The `station` process held 87% of one core over 10 s
  (`/proc` deltas): one thread 61%, the Qt main thread 11%. The six tag
  detectors 60% together, `cartesian_teleop` 22%, `block_bridge` 17%.
- **The feeds:** the corners 18.2-18.3 fps at 1024x576, 72-74 KB a frame;
  the overhead 11.4 at 1920x1080, 235 KB; the wrist 9.1 at 1600x1200, 200
  KB (both under the Jetson relay's cap).
- **What the busy thread's work costs**, copied into a scratch subscriber
  one group at a time (12 s each): the six camera topics received and
  dropped, 7% of a core; with the bridge's 15 Hz cap and
  `QImage.loadFromData`, 32.5% (56 decodes a second); `/joint_states` at
  100 a second, 6.4%; the six `camera_info` topics, 6.7%; the ARM SHAKE
  tile's raw `/cameras/shake/image_raw` (480x360 `rgb8`, 10 a second),
  1.9%. About 47% of the 61%: busy, not saturated.
- **Decoding at tile size saves little.** `QImageReader.setScaledSize` on
  30 saved frames of each camera: front_left 2.5 ms full, 1.7 at half size,
  1.4 at a quarter; overhead 8.4, 5.8, 4.8; wrist 7.0, 4.6, 3.7. 30-45% of
  the decode, about 8-10% of a core at these rates. The user had been told
  it would very likely save more than a second camera Pi would cost: an
  estimate, and the measurement says not worth doing for the lag.
- **The cap drew the corners at every other frame.** Both caps (this
  bridge's `CAMERA_DRAW_HZ` and `jetson_cameras`' `max_publish_hz`) let a
  frame through when a whole period had passed since the last one let
  through, and an 18.2 fps feed's next frame comes 55 ms later, inside the
  67 ms period. 15 s of the corners' real arrival times replayed through
  both rules: 9.1-9.2 a second with the old one, 14.9-15.1 with a schedule
  (`next_due` in `ros/bridge.py`, and `PublishGate`). The relay's own
  report had said it all along: `wrist 18.2 fps read, 9.1 published,
  overhead 29.8 fps read, 11.4 published`. Fixed to the schedule in both;
  at 15 drawn a second, the decode costs more than the 32.5% above
  (ESTIMATED, not measured with the fix).
- **The delay cannot be read from the stamps.** The camera Pi's clock was
  633,018 s (7.3 days) behind the OptiPlex's (`date` over ssh), and the
  corners' stamps were not its wall clock either: two pairs of corners on
  the same Pi read 21 s apart. The Jetson's two are stamped on the
  OptiPlex as they arrive. A delay needs a picture of a clock.

So a second camera Pi does not touch the station's load, which has
headroom: two corners moved and all four at 1280x720, drawn at 15 a
second, would add about 8% of a core of the bridge's decode, and some more
to the tag detectors (ESTIMATED from the per-frame times above: 2.5 ms
scaled by the pixels, 1.56 times).

**With the schedule (`41d33bd`), built and the station reopened, 16:40:**
the relay's report read `wrist 18.2 fps read, 15.0 published, overhead
29.8 fps read, 15.0 published`; the `station` process 115% of one core
over 10 s (87% before), its spin thread 76% (61%), the Qt thread 14% (11%);
the box 60% busy (`vmstat`, 40% idle). The operator: "lot of choppiness is
gone. still slight delay, but not terrible". The delay is still unmeasured.

### The corners at under 1 fps: the kernel's fragment memory full (2026-11-30, EMPIRICAL)

The operator, after a build of everything since 2026-11-20 and a reboot
of the OptiPlex (14:52): the changes "may have introduced some lag ... to
the cameras specifically". Not the changes. Measured from 15:01 on the
running station, with `mycobot_bridge` running:

- **At the station, the four corners arrived at 0.7-0.9 fps**, in bursts
  (gap median 55 ms, longest 1.1-3.2 s), with a read-only subscriber over
  12 s. The Jetson's two, which do not cross the cable as UDP (they reach
  the OptiPlex over ssh), read 15.0 and 9.2.
- **On the camera Pi, the same corner read 18.25 fps** (`ros2 topic hz`
  there, 15 s). The Pi idle, 36 C, no undervoltage this boot, `eth0` TX
  dropped 0. The OptiPlex's `eno1`: 1000 Mb/s full duplex, RX dropped 1,
  no `ethtool -S` drop or miss counter above 0.
- **The station itself was as on 2026-11-20**: its spin thread 77% of a
  core (76 then), the Qt thread 10%, the box ~52% busy. The same two
  subscribers per camera (`station_gui`, the tag detector).
- **The kernel was throwing the pictures away.** Each 74 KB frame crosses
  the cable as IP fragments (~50 to a frame), reassembled on the OptiPlex.
  Over 5 s, `nstat`: `IpReasmReqds 37951`, `IpReasmOKs 935`,
  `IpReasmFails 13201` (a second 5 s: 593 OK, 20791 failed). And
  `/proc/net/sockstat`, read five times 0.5 s apart, rose from
  `FRAG: inuse 65 memory 3792712` to `inuse 69 memory 4196072` and stayed, against `net.ipv4.ipfrag_high_thresh = 4194304`. Over that
  limit the kernel drops every new fragment, and a half-built datagram
  holds its memory until `ipfrag_time` (30 s) expires it: a pool that
  fills stays full.

With `sudo sysctl -w net.ipv4.ipfrag_high_thresh=33554432
net.ipv4.ipfrag_low_thresh=25165824 net.ipv4.ipfrag_time=3`, run by the
user, the next measurement: `IpReasmOKs 1424`,
`IpReasmFails 35` over 5 s, `FRAG: inuse 26 memory 1833040`, and the
corners at 16.7, 17.3, 17.4 and 18.0 fps, longest gap 112-218 ms.

Not known: why it tipped over on this boot and not on 2026-11-20's (same
frame sizes and subscribers; very likely the same kernel, 7.0.0-43,
installed 2026-11-12 and run by that evening's later boot, where the
measured boot's own was not read); and what still leaves
datagrams unfinished (`IpReasmTimeout 35` in the 5 s after the fix; the
cards' drop counters were read only before it). A lead, not followed: a
laptop with this repo (`orbitalreach-latitude`) installed kernel 7.0.0-44
by `unattended-upgrade` at 12:21 that day (its `/var/log/apt/history.log`); whether
the OptiPlex did too, and booted it at 14:52, was not read (`uname -r`
there). `sysctl -w` lasts until a reboot: the setting
belongs in `/etc/sysctl.d/` on the OptiPlex (a `sudo` step, the user's;
done that evening, below).
A Fast DDS `maxMessageSize` under the MTU would take the kernel out of it
altogether; not tried.

To check it: `nstat -n; sleep 5; nstat IpReasmFails IpReasmOKs` and
`grep FRAG /proc/net/sockstat`. A `memory` at the `ipfrag_high_thresh`
value is this.

**Kept across reboots, 2026-11-30 evening.** The user made the fix
permanent on the OptiPlex with a command given by a session on the laptop
above, which writes the three values to `/etc/sysctl.d/60-arm-cameras.conf`
(their report: that session could not reach the OptiPlex to read the file
back). `scripts/bootstrap.sh`
writes the same file on every dev-profile machine, and
`scripts/run_station.sh --check` prints the value as `ip fragments`,
saying so when it is under 33554432. Not yet seen: the corners' rate
after a reboot of the OptiPlex with the file in place.

## 10. The first end-to-end run — 2026-09-28 (EMPIRICAL)

*Two Arducam 8MP modules on the powered hub on the camera Pi, published as ROS
topics, drawn by the operator station on the OptiPlex over the wired link of
section 9. This is the first time any camera picture has crossed the whole path.*

Driver was **`v4l2_camera`, YUYV → `rgb8`, 640x480** — deliberately the raw path, not
the pass-through one section 2 requires. Raw lands on the encoding the station could
already draw, so the wire was proved with no new station code. It is a scaffold, and
the numbers below are the argument for replacing it.

| Measured at the station | Value |
|---|---|
| Frame rate | **9.26 fps** — YUYV's 10 fps ceiling at this resolution (section 6a) |
| Message size | **0.92 MB** (640 × 480 × 3, uncompressed) |
| Bandwidth | **~9.18 MB/s ≈ 74 Mbps per camera** |
| `camera_info` rate | 9.2 Hz, tracking the images |
| Two cameras vs one | no change to either camera's rate — as on the USB side |

**Against section 6a's MJPEG figures, raw costs 6x the bandwidth for a third of the
frame rate at a sixth of the resolution:**

| | raw `rgb8` 640x480 | MJPEG 1600x1200 |
|---|---|---|
| per camera | ~74 Mbps | ~12.5 Mbps |
| frame rate | 9.26 fps | 27.3 fps |
| five cameras | ~370 Mbps | ~63 Mbps |

### What the station did with it

Both cameras rendered live in the camera window; the four undeclared cameras showed
**STANDBY**, which is the overlay being right rather than the feed being wrong.
Killing one driver node dropped that tile to STANDBY within `STALE_AFTER_S` while the
other kept running — **P4's demo, against real hardware over a real network**, rather
than against a stepped clock.

Worth noting the station needed **no change at all** to accept cameras arriving over
the network: nothing outside the registry's own validation reads a camera's `source`,
so it was already correct for a producer on another machine.

### The Pi crashed, and it was power — the third occurrence

After roughly twenty minutes of two cameras converting YUYV → `rgb8`, the Pi hard-
crashed. The last line of the previous boot:

```
Sep 28 23:30:37 orbitalreach kernel: hwmon hwmon1: Undervoltage detected!
```

That is section 6a's failure a third time, and this time under **`v4l2_camera`'s
colour conversion** rather than OpenCV's MJPEG decode — so the cause is sustained
per-frame pixel work on the Pi, not any one library.

Two things sharpen 6a's account:

- **The Pi logs an undervoltage at every boot**, before anything is running. The
  supply is marginal at idle, and streaming only finishes the job. Check with
  `journalctl -b -k | grep -i undervoltage`, not `vcgencmd`, which does not work on
  this image.
- **A backlit Razer mouse was on the Pi's own USB ports** (`1-1.4`) throughout —
  6a's recorded cause was a backlit keyboard in the same place. The cameras are
  correctly isolated on the self-powered hub and are not the load that matters here.
  Idle temperature was also **58.9 °C**, above 6a's 49–52 °C.

A short two-camera run afterwards added **no** new undervoltage event, which fits: it
is sustained load on a marginal rail, not a spike.

**This makes pass-through a stability requirement, not a bandwidth optimisation.**
Section 2 argued it on throughput and 6a added power; this is the third independent
line of evidence, and the first one measured on the full path.

### Still unmeasured

MJPEG end to end (the driver is chosen and the code is written — D-017 — but
`ros-jazzy-usb-cam` was not yet installed on the Pi); three and five cameras;
`rmem_max` raised on either host; and section 5c's recovery procedures.

## 11. MJPEG pass-through, end to end — 2026-09-29 (EMPIRICAL)

*Both cameras through `gscam` on the capture Pi, drawn by the station on the OptiPlex
over the wired link. This is section 2's rule actually running, and it supersedes
section 10's raw scaffold.*

```
gscam_config: v4l2src device=/dev/video0 do-timestamp=true
              ! image/jpeg,width=1600,height=1200,framerate=30/1 ! jpegparse
image_encoding: jpeg
```

| Measured at the station | MJPEG (gscam) | raw (v4l2_camera, section 10) |
|---|---|---|
| Resolution | **1600x1200** | 640x480 |
| Frame rate | **~17 fps** | 9.26 fps |
| Message size | **0.12 MB** | 0.92 MB |
| Bandwidth per camera | **~16 Mbps** | ~74 Mbps |
| Pi CPU per camera | **20–21 %** of one core | not measured |
| Message type | `CompressedImage` | `Image` |

**4.6x less bandwidth, 1.8x the frame rate, 6.25x the pixels.** Five cameras project to
roughly 80 Mbps, comfortably inside both the 480 Mbps USB 2.0 domain and GigE — against
~370 Mbps for the raw shape, which section 3 already called out.

The station renders it with no new bandwidth on its side and no change to liveness:
`camera_info` still carries that, exactly as contracts section 5 intended, so changing
the image transport touched none of the health path.

### gscam publishes under its own sub-namespace, and only one remap works

gscam publishes `<ns>/camera/image_raw/compressed` and `<ns>/camera/camera_info` — a
`camera/` level the contract does not have. Remapping fixes it, but **the compressed
topic has to be remapped by its FULL name**:

```
-r camera/image_raw/compressed:=image_raw/compressed     # works
-r camera/camera_info:=camera_info                       # works
-r camera/image_raw:=image_raw                           # does NOT move the compressed topic
```

Remapping the base moves `camera_info` and leaves
`/cameras/overhead/camera/image_raw/compressed` exactly where it was, because
`image_transport`'s plugin builds its own topic name from the resolved base and the
remap never reaches it. Measured, not assumed.

**In `image_encoding: jpeg` gscam publishes no raw image topic at all**, which is worth
having: with `usb_cam` there was a second, raw topic that anything could subscribe to
and silently move a decode back onto the Pi. Measured on that driver: subscribing to
its `image_raw` took the node from ~20 % to ~27 % CPU and would have put **576 Mbps**
(3.84 MB/frame of `yuv422`) on the wire. A topic that only exists when someone asks for
it is still a topic someone can ask for.

### A 22-minute soak, and no brown-out

Both cameras at 1600x1200 through the committed launch file, logging health every
30 s, 2026-09-29 01:03-01:25:

| | |
|---|---|
| CPU | **~40.7 %** of one core for BOTH cameras, flat |
| Temperature | 52.6-57.0 C |
| Memory available | flat, ~1790 MB |
| **Undervoltage events** | **none** beyond the one this board logs at every boot |

The run ended because the Pi was **cleanly powered off** (`Reached target
poweroff.target`), not because anything failed.

**That is past the mark where the raw path died.** Section 10's brown-out came after
roughly twenty minutes of `v4l2_camera`'s YUYV->rgb8 conversion. This is the same
board, the same two cameras, six times the pixels, and no undervoltage at all.

**It is not a controlled comparison and should not be quoted as one** — different
sessions, hours apart, ambient temperature not held, and the backlit mouse implicated
in section 10 may or may not have still been plugged in. What it is: the best
evidence available that pass-through removes the load that was browning the board
out, and a reason to run the same soak for hours rather than minutes before trusting
it. The 30 s health log is `/tmp/soak.csv`, which `/tmp` clears on reboot - write it
somewhere that survives if a longer run matters.

### Still unmeasured

Three and five cameras; `rmem_max` raised on either host — the Pi is still at the
208 KB default and 0.12 MB frames now fit it far better than 0.92 MB ones did; section
5c's recovery procedures; and **hours** rather than the 22 minutes above.
