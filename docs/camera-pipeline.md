# The multi-camera pipeline

> STATUS: MIXED. **Two cameras are now connected and measured (2026-09-28) — see
> section 6a, which is EMPIRICAL and supersedes the arithmetic in section 3 for the
> two-camera case.** Sections 1-5 remain FORWARD-LOOKING INTENT for the five-camera
> case: nothing above two cameras has been tested, and the isochronous-reservation
> failure in section 5a has *not* been reproduced or ruled out at five. Section 7
> is now partly EMPIRICAL (see 6a). Section 8's current budget is **wrong** and is
> corrected in 6a. Other EMPIRICAL items: the apt package versions in section 4,
> the `net.core.rmem_max` reading in section 5, and the fact that `v4l2_camera` is
> not currently installed on the dev machine. Section 9 (the wired link and the DDS
> profile) is EMPIRICAL: measured between the OptiPlex and the camera Pi on
> 2026-09-28 with a synthetic ~1 MB/s ROS topic, no cameras involved.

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
prints which case applies. Not yet measured: pulling the cable while nodes are
already running with the profile.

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
