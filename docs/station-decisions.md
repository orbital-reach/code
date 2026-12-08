# Operator station — decisions

> STATUS: FORWARD-LOOKING INTENT — these are choices and their reasoning, not
> measurements. Where a decision says it would be overturned by evidence, that
> evidence has not been collected yet.

*Started September 2026.*

**Take the next number by committing its entry here first**, even as a stub,
and only then cite it in code or other docs. This file is the only record of
which numbers are taken; on 2026-10-12 two sessions both used D-030, and the
one that had cited it in about fifteen files before writing an entry had to
renumber to D-031 (`a1d6057`).

Each entry records what was decided, what was rejected, and **what evidence would
overturn it**. That last field is the point of the file: it turns "we decided this
once" into something a later session can legitimately revisit without guessing at the
original reasoning.

---

### D-001 · The station is a native desktop app, not a web UI
*2026-09-17*

PyQt5 desktop windows drawn by Qt. No browser, no web server, no HTML/CSS/JS. The
desktop icon starts a Python process that opens real OS windows, and the whole thing
runs offline.

**Rejected:** a local web UI in a kiosk browser. It would have given the easiest path
to slick animation and the nicest mission-authoring forms, but Chromium plus four
simultaneous video streams is heavy on a Pi 4, and `rviz2` cannot be embedded in a
web page — the 3D arm view would have needed a second visualisation stack
(Foxglove or three.js) maintained in parallel.

**Would be overturned by:** the Pi 4 being replaced by hardware with headroom to
spare, *and* the arm view moving off rviz2 anyway.

---

### D-002 · PyQt5, installed from apt
*2026-09-17*

Qt5 bindings from `python3-pyqt5` (5.15.13 on Ubuntu 24.04).

This **supersedes an earlier choice of PySide6**, which was made before checking
availability. PySide6 is not in the Ubuntu 24.04 archive at all — only `python3-qtpy`
and superqt are. Installing it would have meant pip, and Ubuntu 24.04 marks its
system Python as externally managed (PEP 668), so the Pi would have needed a venv or
`--break-system-packages`, both of which fight the ROS Python layout.

Three things make PyQt5 the better answer independently of that:

- `rviz2` links **Qt5** (`libQt5Core/Gui/Widgets`). Embedding a Qt5 window in a Qt5
  app is the same-toolkit case; PySide6 would have put a Qt6 app around a Qt5 window.
- Qt5 is already in this workspace's dependency tree — `rqt_image_view` is an
  existing `arm_bringup` `exec_depend`.
- Pi install is one apt package.

**Rejected:** PySide6 via pip (LGPL, newer Qt, but the deployment friction above);
PyQt6 (in apt, but Qt6 against rviz2's Qt5); a `qtpy` abstraction layer (real
flexibility, but it leaks exactly where it would matter most — the low-level
`QWindow.fromWinId` / `createWindowContainer` embedding calls).

**Cost accepted:** PyQt5 is GPL v3. Fine for an internal exhibit, but distributing
the app would require releasing source.

**Would be overturned by:** needing to distribute the station under a non-GPL
licence, or the arm view ceasing to be rviz2 *and* a Qt6-only feature being wanted.

---

### D-003 · No `arm_interfaces` package — yet
*2026-09-17*

> **Superseded 2026-10-12 by D-030.** Its own trigger fired: room lighting is a
> structured payload, and `arm_interfaces` now exists. Kept as written, below.

Station messages use existing types: `diagnostic_msgs/DiagnosticArray` for health and
student logs, `std_msgs/String` and `std_msgs/Bool` for mode set and events.

The repo has deliberately avoided custom messages (`arm_teleop_README.md` explains
that `arm_teleop` is `ament_python` and cannot generate them). The two real candidates
here do not need one: `DiagnosticArray` carries subsystem, severity, a stable code and
arbitrary key/value detail natively, and a mode set is a bare enum. Creating the
package would put a `rosidl` dependency in front of every consumer, breaking the
`colcon build --packages-select arm_station` fast loop, and generation is slow on a Pi.

**Made falsifiable by invariant 2** in `station-contracts.md`: never encode structure
inside a `String`. The first time that is tempting, the need is real and obvious
rather than speculative.

**Would be overturned by:** wanting to send a structured payload — the moment
JSON-in-a-String or comma-splitting looks attractive, create the package instead.

---

### D-004 · The arm view embeds the real `rviz2`
*2026-09-17* · **Built 2026-09-29 as D-018**, which changes how the window is
adopted and which config is shown. Read D-018 for what actually ships.

Spawn `rviz2` with the existing `view_arm.rviz`, find its window by PID via
python-xlib, and reparent it into a Qt panel with `QWindow.fromWinId` +
`createWindowContainer`. It sits behind an `ArmViewPanel` interface, with a
`FallbackArmView` placeholder if the window never appears or the Qt platform is not
xcb.

This reuses, for free, everything already configured in that file: the robot model,
the enclosure walls, the scene objects, the control-frame markers and the interactive
joint-edit rings. Rebuilding those in a custom 3D view is weeks of work.

**Rejected:** a custom lightweight 3D view reading the URDF and `/joint_states`
directly. It would look far more at home in a kid-facing UI and would give full
control over performance — it is the likely eventual answer, just not the one to
start with.

**Would be overturned by:** a Pi 4 measurement showing the embedded view under ~10
fps in the Ops panel, or X11 reparenting proving unreliable in practice. This is why
the embed is scheduled in P1 rather than later — it is the riskiest unknown and
should fail early if it is going to.

---

### D-005 · Video transport is deferred behind an abstraction
*2026-09-17*

A `VideoSource` ABC in the GUI with a ROS-topic implementation now. The choice
between ROS compressed images and a direct GStreamer/RTSP stream from the arm-side
computer is **not** made, because nothing has been measured on a Pi 4 yet.

**Rejected for now:** committing to ROS `image_transport` compressed everywhere
(maximum sim/hardware parity, everything inspectable with ROS tools, but software
JPEG decode of 4+ streams may saturate a Pi 4); committing to GStreamer/RTSP (much
better headroom via the Pi's hardware decoder, but sim and hardware would use
different paths and ROS tools could not see the video).

**Would be overturned by:** an actual measurement. Decide this in P4 with numbers,
not before.

---

### D-006 · The Arduino bridge lives in `arm_teleop`
*2026-09-17*

> **Superseded 2026-10-15 by D-040.** Since D-027 the on-screen panel is the
> station's one `/joy` publisher, so a panel publishing `/joy` beside it would
> fight it. The physical panel reaches the arm through the on-screen controls,
> as the gamepad does, and its bridge is a station node. Kept as written, below.

`arm_teleop/arduino_teleop.py`, beside `keyboard_teleop` and `joint_edit_markers`.

It is a `/joy` publisher with the identical contract to its siblings, and it reuses
their contract test harness — fake serial frames in place of fake pygame events.

**Rejected:** a separate `arm_panel` package, which would have spread the `/joy`
index constants across a third package with no test tying them together. They are
already duplicated in three files; a fourth copy with no cross-check is how contracts
drift.

**Would be overturned by:** the panel growing its own substantial logic beyond
translating serial frames into `Joy` messages.

---

### D-007 · Teacher content lives outside the workspace
*2026-09-17*

Missions go in `${ARM_STATION_DATA:-$HOME/.local/share/arm_station}`, one directory
per mission, never under `install/` or `src/`.

`colcon build` wipes `install/`. This repo has already lost RViz display configs to
exactly that, which is why `view_arm.rviz` is read from `src/`. Losing a teacher's
authored missions to a routine rebuild would be a far worse version of the same bug.
One directory per mission also means edit and delete are atomic directory operations,
a corrupt mission cannot take out the whole list, and a mission can be copied to
another trailer on a USB stick.

**Would be overturned by:** nothing foreseeable. This one is a floor, not a preference.

---

### D-008 · The keyboard map stays hardcoded; the `/joy` contract becomes data
*2026-09-17*

`arm_teleop/config/joy_contract.yaml` describes the `/joy` layout as semantic name →
axis/button index. The on-screen control panel's layouts reference those semantic
names. `keyboard_teleop.py` keeps its hardcoded dicts and does **not** load the YAML
at runtime.

`arm_teleop_README.md` argues deliberately for the hardcoded keyboard map, and that
argument stands. What the GUI needs is not a runtime loader but a machine-readable
description of the contract it is targeting. Drift is prevented by a test rather than
by a shared loader: the existing `test_keyboard_contract.py` grows to check the YAML
against the constants in all three Python files, so three duplicates are checked
against one source instead of against each other — strictly better than today.

**Would be overturned by:** wanting user-remappable keys, which would make a runtime
loader genuinely necessary.

---

### D-009 · The multi-camera launch file is Python, not XML
*2026-09-17*

`arm_bringup/launch/cameras.launch.py` reads `cameras.yaml` in an `OpaqueFunction`
and spawns one bridge or `v4l2_camera` node per declared camera.
`camera.launch.xml` stays as a thin wrapper.

`CLAUDE.md` prefers XML launch files, and every hand-written launch file in this repo
is XML. XML launch has **no iteration construct**, so it cannot spawn N nodes from a
config file. This is a deliberate exception and is intended to remain the only one.

**Would be overturned by:** nothing — it is a hard limitation of the format. If the
camera list ever became fixed and small, XML would become viable again.

---

### D-010 · Mode is set by topic, not by service
*2026-09-17*

`/arm_teleop/set_mode` and its siblings are plain latched-friendly topics that call
the same private setters the `/joy` handler already calls.

**Rejected:** a `SetMode` service. It would force the `arm_interfaces` package
(D-003) and is awkward to call from a Qt slot, since a synchronous service call from
the UI thread blocks the event loop and an async one needs its own plumbing. Topics
are idempotent, safe to re-send, and the existing latched state topics already
provide the confirmation channel — the GUI waits to *see* the mode change rather than
trusting a return value.

**Would be overturned by:** needing a hard success/failure answer for a mode change,
e.g. a mode that can legitimately refuse.

---

### D-011 · The station runs on the control Pi, not the dev machine
*2026-09-19*

The GUI, the embedded RViz and the control stack all run on the control Pi — the
machine whose monitors the students actually look at. The WSL2 dev box is where
the station is developed and tested against the simulator, and nothing more.

Written down because it was misread: a separate session concluded the plan was
"GUI on the WSL machine, only control on the Pi". Nothing in the design said
that, but nothing stated the opposite either — `CLAUDE.md` described the GUI
without naming its host, and every mention of WSLg in these docs is about
*testing*. Advice to "run `rviz:=false` on the Pi and use RViz on the dev box"
after the first Pi freeze pushed the same wrong way.

The exhibit has to be self-contained. It lives in a trailer with children at
the controls; it cannot depend on a developer's laptop being present, powered
and on the same network. WSL2 could not host it cleanly anyway — its default NAT
networking blocks the DDS discovery traffic the GUI would need to reach the Pi.

**Rejected:** GUI on a dev laptop with a headless Pi. Lighter on the Pi, and
it is what the WSL-based test setup superficially resembles, but it makes the
exhibit two machines where one must be a laptop someone brings.

**Would be overturned by:** the Pi 4 being unable to carry the GUI, RViz and the
control stack together. Even then the escalation path stays on the trailer: a
Pi 5 or a Jetson, or splitting the GUI onto a **second** Pi on the trailer's
network — never onto the development machine.

---

### D-012 · The RViz embed is deferred; the arm view stays a placeholder
*2026-09-19* · **Lifted 2026-09-29 by D-018** — the embed is built, on the OptiPlex.

`EmbeddedRvizView` is **out of P1**. The `ARM VIEW` panel keeps its placeholder, and
D-004's approach is not abandoned — it is parked until the evidence below is
collected. Nothing else in P1 depends on it, so P1 proceeds without it.

**What prompted it (reported, not measured):** the operator reports `rviz2` on the
Pi 4 struggling to load visually. No frame rate was captured, so this is a report,
not the ~10 fps measurement D-004 names as its overturning evidence.

**What *was* measured here (2026-09-19, this Pi):**

- The Pi runs a full **GNOME Wayland** session — `/run/user/1000/wayland-0`, with
  `gnome-shell` resident. Pi 4 Model B Rev 1.5, 3.7 GiB RAM, **~1.2–1.3 GiB
  available with the desktop merely idle**.
- From an SSH shell, Qt connects over `QT_QPA_PLATFORM=wayland`. X11 does **not**:
  `DISPLAY=:0` hangs until killed and `DISPLAY=:1` dumps core.
- `python-xlib`, which D-004's window-finding step requires, is **not installed**.

**Why this is more than a performance worry.** D-004 plans to find `rviz2`'s window
by PID and reparent it with `QWindow.fromWinId` + `createWindowContainer`. That is an
X11 operation. Under a Wayland session there is no cross-process window reparenting
at all — a client cannot adopt another client's surface. So the embed only works if
**both** the station and `rviz2` run under XWayland (`QT_QPA_PLATFORM=xcb`), which
means the whole GUI gives up native Wayland, or the Pi's session is switched to Xorg.
D-004 already anticipated the shape of this — it falls back to `FallbackArmView` when
the platform is not xcb — but it did not anticipate that non-xcb would be the Pi's
*default*.

**Rejected:** forcing the whole station to `xcb` now to keep the embed. That trades a
working GUI path for an unmeasured one, to buy a panel that is cosmetic until the
mission and health work lands.

**Would be overturned by:** a Pi 4 measurement of `rviz2` under XWayland showing it
usable, *or* the escalation D-011 already sanctions — a Pi 5, a Jetson, or a second
Pi on the trailer's network. Per D-011 the escalation path stays on the trailer; the
arm view never moves to a developer's laptop. If the embed stays unworkable, D-004's
own rejected alternative — a lightweight custom 3D view reading the URDF and
`/joint_states` — becomes the likely answer.


---

### D-013 · A refused move is an `arm` finding, not a subsystem of its own
*2026-09-19*

`/arm_teleop/blocked` reaches a child as `ARM_AT_WALL`, a **WARN** in the existing
`arm` subsystem. It ranks below `ARM_STOPPED` and above `ARM_READY`, so the order
is dead node, then lost feedback, then halt, then wall.

**Why WARN.** The collapsed strip shows `LogModel.worst()`, the most severe current
finding. An OK code only surfaces when everything else is OK too, and then
controllers win the tie. So a child leaning on a wall would never see an OK-level
wall line, and that child is the person it is for.

**Why `arm`.** A wall latched before a halt, or by a teleop node that has since died,
is stale. `_assess_arm`'s existing precedence already says that, so no new ordering
rules were needed. A separate subsystem would also add a fourth line to every boot,
with its own OK wording, and grow the subsystem list in `station-contracts.md` §3.

**Cost accepted.** Transition-only rendering means each wall contact adds two history
lines: ARM AT THE INVISIBLE WALL, then ARM ONLINE once the arm backs off. "ARM ONLINE"
after a wall reads a little oddly. Separately, the supervisor samples at 2 Hz, so a
contact shorter than about half a second may never reach the strip. A contact that
brief stopped nothing a child would notice.

**Rejected:**
- A `workspace` subsystem, for the reasons above.
- Level OK, which never surfaces.
- Making `blocked` true only while the key is held. It would flicker with the
  child's hand, and the 2 Hz supervisor would miss most of it.

**Would be overturned by:** watching children use it and finding the alternating
lines noisy or confusing. The fix then is either a separate subsystem with a quieter
OK line, or a log model that suppresses a same-subsystem return-to-OK line within a
few seconds of the warning.

**Amended 2026-12-04: a hold by the arm's own parts has its own words.** Since
2026-11-30 teleop's guard also keeps the arm out of itself (`arm-end.md` s7),
and its holds went out on the same `blocked`, so the strip told them as ARM AT
THE INVISIBLE WALL. The operator, watching the real arm: "it will say arm is at
the invisiable walls when it is clearly not...". Teleop's log had the self check
holding link4 off the flashlight. A second latched Bool,
`/arm_teleop/blocked_by_self`, says which test refused, and the supervisor
reports `ARM_INTO_ITSELF`, ARM WOULD BUMP INTO ITSELF, at the same rank and
level. A Bool beside `blocked` rather than a reason string, because a
`std_msgs/String` carrying a kind is the structure the contracts forbid; and
rather than an `arm_interfaces` message, because `blocked` keeps its readers
(block code's "move down until the arm stops" among them) unchanged.


---

### D-014 · Delete is immediate and undoable, not confirmed
*2026-09-20*

The MISSION panel deletes a mission the moment it is asked to, shows
`Deleted "<name>".` with an **UNDO** button, and never puts a confirmation
dialog in front of anyone. `MissionStore.delete` is a rename into `trash/`, and
`MissionStore.restore` is its inverse.

**Why not a confirmation box.** The station has no modal dialogs anywhere, for
two reasons already recorded against the log strip's help: a box to dismiss in
front of a seven-year-old mid-session is worse UX than an inline answer, and a
modal is the one part of a widget a headless test cannot drive — which matters
here, because nearly everything about this station has to be provable with no
display. A confirmation is also the weakest possible safeguard: it is clicked
through by habit, and it protects nothing once it has been.

**Why this is safe on a screen children use.** Nothing is destroyed. Contracts
section 6 already put deleted missions in `trash/` for exactly this reason —
"children plus a delete button" is its stated rationale — so the worst outcome
is a mission a grown-up moves back with a file manager, and the common outcome
is one the child puts back themselves with UNDO.

**Where the write actions live.** On the select screen, per the roadmap's own
"options + sort dropdowns; search; visibility checkboxes" line, rather than
behind a teacher-only gate. Visibility is a tick box on each row because it is
fully reversible; delete is behind an `Options` menu because it is the one
action with a consequence worth a second's friction.

**Cost accepted.** The undo is one deep, and it is lost when the panel is
rebuilt — a child who deletes two missions can only put the second back by
hand. A deeper stack is a bigger idea than this panel needs, and the trash
makes it recoverable either way.

**Rejected:**
- A confirmation dialog, for the reasons above.
- Hiding delete behind the P2 hamburger menu. It would leave the select screen
  read-only, and a teacher setting up on a trailer would be hunting through
  menus for the action they use most.
- A timed undo that disappears after a few seconds. On the Pi, a child reading
  at seven years old would lose it before finishing the sentence.

**Would be overturned by:** watching children delete missions they wanted and
not noticing UNDO. The fix then is a teacher gate on the `Options` menu, not a
confirmation box.

**Amended 2026-11-11: every message in the strip has an X, and the plain ones
go by themselves.** The operator: "some times performing an action causes
little notificaiton messages to popup in the gui. like 'the arm stops itself
again when it hits something hard'. these tend to stay up poermanently.. can
we add a duration to them, and an x so we can exit them when we want". The
strip had grown from this decision's one UNDO into the answer line for every
Options action (music, lighting, object sounds, the contact stop, the lander
scores), and none of them ever went. Now a message with no UNDO goes after
8 s (`NOTE_SHOW_MS`), held while the pointer rests on the strip, and every
message closes at its X. **A delete's UNDO still never times out**, for the
reason rejected above; it goes at X, UNDO, or the next message.

---

### D-015 · The station host is an x86 mini-desktop, not the Pi 4
*2026-09-22*

The GUI, the embedded RViz and the control stack move to a Dell OptiPlex 5060 SFF
(i5-8500, 16 GB, 512 GB SSD) bolted into the trailer. The Pi 4 is reassigned to
camera capture — D-016.

**This is D-011's escalation clause firing, not a reversal of it.** D-011 said the
station stays on the trailer and named "a Pi 5 or a Jetson, or a second Pi" as the
escalation path. An x86 SFF is that same answer with a box that entry did not list.
The rule D-011 actually protects — never move the GUI onto the development machine
— is unchanged and still binding.

**What triggered it:** RViz on the 4 GB Pi 4 froze and ran slowly on the first real
attempt (2026-09-22, user-reported). That is precisely the condition D-011 named as
its own overturn.

**Why this box:**

- Nothing in the stack is Pi-specific. A grep over `src/` and `scripts/` finds no
  GPIO use anywhere; the three hardware seams are Ethernet, USB serial and a camera
  source, all of which an x86 desktop does identically.
- `bootstrap.sh` auto-detects from `uname -m` and picks the `dev` profile on x86_64,
  which is the *more* complete one. No new profile is needed.
- amd64 means the robot host and the dev host install identical packages, ending the
  arm64 availability question.
- 16 GB against the Pi's 4 GB is the actual fix for what was hit. `raspberry-pi.md`
  section 2a already called 4 GB tight and 8 GB "the comfortable number".
- An SSD instead of an SD card, which section 2a already calls the classic Pi kiosk
  failure for a machine children power-cycle.

**Two findings from D-012 (2026-09-19), which were written independently and
land on the same side.** They were not available when the reasoning above was
formed, and they strengthen it:

- That Pi measures **~1.2–1.3 GiB available with the GNOME desktop merely idle**,
  out of 3.7 GiB. That is the memory squeeze this entry blames, measured rather
  than assumed.
- The Pi's session is **GNOME Wayland**, and D-012 found that D-004's RViz embed
  cannot work there — `QWindow.fromWinId` reparenting is an X11 operation and
  Wayland has no cross-process window adoption. On the Pi that leaves switching
  the whole session to Xorg or forcing XWayland. **On an x86 desktop the session
  type is simply a choice at install time**, so this move also removes the
  blocker D-012 parked the arm view behind. D-012's deferral should be revisited
  once the station runs on the new host.

**The GPU question is the opposite of what it looks like.** The OptiPlex has no
discrete GPU — but the dev machine's RTX 3050 Ti is *already unused*. Measured in
`gazebo-physics.md` section 5: RViz loads llvmpipe and never maps `libd3d12`. This
session re-confirmed there is no `/dev/dri` under WSLg at all, only `/dev/dxg`. The
UHD 630 reaches OpenGL 4.6 through Mesa `iris` on bare metal, well above ogre2's 3.3
floor. So the swap trades a GPU that *cannot be reached* for one that can, and moves
rendering off the CPU that llvmpipe was eating at 150–160% of a core.

**Rejected:** a Pi 5, or an 8 GB Pi 4. Cheaper and lower-power, and 8 GB would
probably fix the freeze on its own — but neither runs Gazebo usefully (VideoCore VII
still does not reach desktop GL 3.3), and the x86 box removes the arm64 question
entirely. Power draw and physical size were both raised and the user confirmed
neither constrains the trailer.

**The GPU half is now MEASURED, 2026-09-29, and it holds.** On this box:

```
/dev/dri/card1, /dev/dri/renderD128          (WSLg has only /dev/dxg)
OpenGL renderer: Mesa Intel(R) UHD Graphics 630 (CFL GT2)
OpenGL core profile version: 4.6
```

4.6 against ogre2's 3.3 floor, through a device node that actually exists. And it is
not just capability: **Gazebo Sim 8.15.0 runs here and its camera sensor renders** —
`scripts/run_sim.sh rviz:=false keyboard:=false` brought up `gzserver` and published
`/wrist_camera/image_raw` at 10.01 Hz, matching the 10 Hz the sensor is configured
for, with real pixels rather than a black frame. So the swap did trade a GPU that
could not be reached for one that can.

**The rest is still not measured, and this file has been wrong in exactly this way
before.** The remaining performance claims are calculation and general knowledge.
`raspberry-pi.md` section 7 previously expected RViz to do *better* on the Pi than
under WSLg, and the first real attempt falsified it. Treat "the OptiPlex will carry
GUI + RViz + control + five camera streams **at once**" with the same suspicion until
somebody runs it — each piece has now been seen working alone, which is not the same
claim.

**Would be overturned by:** the combined load not fitting. The escalation is then a
low-profile PCIe card in the same chassis — the SFF has the slot — not another host.

---

### D-016 · Cameras hang off a separate board, passing MJPEG through untouched
*2026-09-22*

Five Arducam UVC modules → powered USB 3.0 hub → the freed-up Pi 4 → Ethernet → the
station. The Pi 4 **must not decode or re-encode**; it forwards the camera's own
JPEG frames.

**Why a separate board at all.** The sketch in `raspberry-pi.md` section 1 hung the
Arducams off the myCobot's own Jetson. That couples a hot, bursty video workload to
the board relaying joint angles, whose budget is roughly 25 Hz at ~40 ms. Video is
the workload that does not matter if it stutters; the command path is not. Splitting
them is free here, because the Pi 4 is already owned and is no longer the station
host (D-015).

**Pass-through is the load-bearing constraint, and the current code violates it.**
`camera.launch.xml` runs `v4l2_camera`, which publishes raw `sensor_msgs/Image`;
`compressed_image_transport` then re-encodes it to JPEG for the `/compressed` topic.
Decode plus re-encode, per camera, per frame. Five streams of that will not run on a
4-core ARM board. `ros-jazzy-usb-cam` (0.8.1, in apt) is the candidate to evaluate
for an MJPEG passthrough mode; `ros-jazzy-gscam` (2.0.2) is the fallback.

**ROS on the capture Pi is fine.** The "no ROS on it" rule in `raspberry-pi.md`
section 1 is about the *myCobot's Jetson* — vendor OS, different Ubuntu, risky to
reflash. A Pi 4 on Ubuntu 24.04 runs Jazzy natively, so it can publish
`CompressedImage` on the D-005 / contract topics directly rather than needing an RTP
receiver bridge on the far end.

**Rejected:** PoE IP cameras (H.264 on-chip and one cable for power and data, but
200–500 ms of buffering is hostile to teleop); USB-over-IP extenders (they tunnel
raw USB, so uncompressed stays uncompressed on the wire, and UVC isochronous
transfers tunnel badly); an Intel N100 mini-PC (strictly better than the Pi 4 for
this job, but costs money where the Pi 4 is already paid for).

**Would be overturned by:** both `usb_cam` and `gscam` turning out to lack MJPEG
passthrough. That would push this to a GStreamer RTP pipeline outside ROS and cost
the `/cameras/<id>/` contract shape — a real trade, not a free one.

---

### D-017 · The station decodes JPEG, and the wire format is a per-camera field
*2026-09-28*

Each camera in `cameras.yaml` declares a **`transport`**: `raw` or `compressed`. It
says which topic actually carries that camera's pictures, and one field drives both
ends — `arm_bringup/launch/cameras.launch.py` picks the driver from it, and
`arm_station`'s bridge picks the subscription and the converter from it. The station
decodes the JPEG, in `ui/camera_view.py:frame_from_compressed` via
`QImage.loadFromData`.

**This closes D-005's deferral**, which said in as many words: *"Would be overturned
by: an actual measurement. Decide this in P4 with numbers, not before."* The numbers
are `docs/camera-pipeline.md` sections 6a and 10 — MJPEG at ~12.5 Mbps and 27.3 fps
per camera against raw at ~74 Mbps and 9.26 fps.

**It does not do what D-005 rejected.** That entry rejected *"committing to ROS
`image_transport` compressed everywhere"*. This commits to it **nowhere by default**:
`transport` is per camera and defaults to `raw`, so the Gazebo-bridged wrist camera
stays raw on the same day the enclosure cameras arrive as JPEG. D-005 was right that
"everywhere" was the wrong shape; it was the *scope* that was wrong, not the mechanism.

**Why per camera rather than one setting.** A fleet is mixed in practice, and this one
is explicitly expected to change — the modules in hand are not necessarily the modules
that ship. A camera that only does MJPEG and one that only does YUYV have to be able
to sit in the same registry, and a future networked camera is `source: net` with
`transport: compressed`, which is why the two fields are orthogonal rather than one
enum.

**Why declared rather than sniffed.** Subscribing to both topics and taking whichever
arrives would double every subscription, and — worse — make a black tile
undiagnosable. "The registry says compressed and nothing publishes there" is an
answer. "The station is quietly listening to both" is not.

**Why the decode lands on the station.** D-016 requires the capture Pi to forward the
camera's own JPEG untouched; decoding there is precisely what that rule forbids, and
on that board it is a *power* problem before a throughput one — it browned out three
times under per-frame pixel work (camera-pipeline.md 6a and 10). The OptiPlex has the
headroom the Pi does not. **D-016 itself needs no amendment**: the Pi still does not
decode, and where the decode happens on the far side of the Ethernet is something
D-016 never specified.

**The driver is `gscam`, and getting there cost a false start worth recording.**
`v4l2_camera` 0.7.3 cannot publish JPEG at all, so it is only ever the raw half.
`usb_cam` 0.8.1 looked like the answer — `pixel_format: raw_mjpeg` is a real
pass-through mode and its header declares a `CompressedImage` publisher — but on
these Arducam modules it emits structurally valid JPEGs that decode to **~95% solid
green**, and its decoding mode aborts outright. The camera, the JPEG decoder, bus
contention and resolution were each ruled out first;
`docs/camera-pipeline.md` section 4 has the table. GStreamer reads the same camera
and the same mode correctly, so `gscam` over
`v4l2src ! image/jpeg ! jpegparse` with `image_encoding: jpeg` is the route — still
no decode and no encode, so still D-016's shape.

D-016's overturn condition was *"both `usb_cam` and `gscam` turning out to lack MJPEG
passthrough"*. It **does not fire**: `gscam` has it and works. But the condition was
written about a capability, and the thing that actually went wrong was a driver that
*had* the capability and produced garbage — which no amount of reading the package
list would have caught. **Check a picture, not a rate:** `ros2 topic hz` and
`ros2 topic bw` were healthy the whole time `usb_cam` was emitting green.

**The failure this prevents, which is why it is a decision and not a refactor.** With
a raw subscription against a compressed-only publisher, `camera_info` still arrives —
so `is_live` stays true, `is_stalled` returns true, and **every tile reads WAITING
forever**. WAITING means "coming back on its own". It would have been the worst
available outcome: a permanent lie, about a feed that never returns, in front of
children. `test_a_raw_camera_does_not_listen_on_the_compressed_topic` pins it.

**Rejected:** a global raw/compressed switch (forces cameras that have no reason to
agree into agreeing); auto-detection (see above); decoding on the Pi and publishing
raw over the wire (D-016, and measured to crash the board); `gscam` with a GStreamer
RTP pipeline outside ROS, which would have cost the `/cameras/<id>/` contract shape —
a real trade, and one that is now unnecessary.

**Would be overturned by:** the OptiPlex failing to keep up with five simultaneous
JPEG decodes. The first lever then is not moving the decode back to the Pi but
decoding only what is on screen — the bridge currently decodes every frame of every
camera whether its tile is a full pane or a 112-pixel thumbnail, and `THUMBNAIL_HZ`
throttles *painting*, not decoding. That seam has deliberately not been built, because
nothing has measured a need for it.

**Superseded in part, 2026-11-19.** One thing above is no longer true, and one
never was. Since 2026-11-16 (`11a6d76`) the bridge drops each camera's frames
over `CAMERA_DRAW_HZ` (15) before the decode, so it no longer decodes every frame.
And `THUMBNAIL_HZ` has never throttled anything: it came with `camera_view.py`
on 2026-09-20 as a constant and a docstring line, and no code has ever read it
(`git log -S THUMBNAIL_HZ -- src`). A thumbnail is drawn as often as a full pane.
Found while making six cameras the grid's default.

---

### D-018 · The arm view is the real RViz again, started by the station
*2026-09-29*

D-012 is lifted and D-004's embed is built, on the OptiPlex. The user asked for
RViz specifically, over the custom views, having parked it only because the
first host could not display it. Two parts of D-004 changed on contact:

- **Adoption goes through ctypes on libX11, not `QWindow.fromWinId` +
  `createWindowContainer`.** The Qt route was tried first, and it placed RViz at
  x=0 on one run and x=11 on the next, and never at the container's size.
  Reparenting and resizing by hand into a native `QWidget` put it exactly in the
  panel and kept it there through resizes. No python-xlib either: it is not
  installed, and six Xlib calls do not justify a package.
- **The station starts RViz on its own config, `station_arm.rviz`, with
  `--fullscreen`.** `view_arm.rviz` carries the joint-edit rings, which publish
  `/joint_jog` straight to `cartesian_teleop`, and in the station `/joy` is the
  only way anything drives the arm (invariant 4). `--fullscreen` is the one
  rviz2 switch that hides the menus, toolbar and docks. Inside our window
  nothing about it is fullscreen, since the station sets the size.

**D-012's blocker, measured on this host.** The OptiPlex also runs GNOME
Wayland, and PyQt5 here picks the `wayland` platform on its own, so Ubuntu's Qt
does not fall back to X11 on GNOME. The station therefore asks for `xcb`
whenever there is an X display and nobody chose otherwise (`choose_platform`).
D-012 rejected exactly that, because it traded a working path for an
unmeasured one. It is measured now: the whole station, cameras and control
panel included, ran end to end under xcb with RViz inside it (roadmap P1,
"The arm view is back").

**Why the station owns the process, rather than adopting a launch file's RViz.**
The first spike adopted the launch file's RViz, and that is how it was found
that **a window moved inside ours is destroyed with ours**. The RViz process ran
on with no window, and nothing could find it again. Owning it means one RViz per
station, found by a title with the station's PID in it (`-t`), and gone when the
station goes: `PR_SET_PDEATHSIG` covers even a SIGKILL. The cost is that the
station has to work out `use_sim_time` itself. It asks whether `/clock` has a
publisher, and asks only once the stack is ready, when the sim's clock bridge
is certain to be up.

**Rejected:** the custom software-drawn view and the OpenGL view (D-004's own
alternative), which were offered and declined in favour of RViz's fidelity. Also
rejected: adopting the launch file's RViz (above), and hiding RViz's chrome in
the `.rviz` file (docks can be hidden there, but the menu bar and toolbar
cannot).

**Would be overturned by:**
- The combined load not fitting on the OptiPlex. Nothing has measured Gazebo,
  five camera streams, the GUI and this RViz together. The first lever is
  pausing RViz while its drawer is retracted, not dropping the embed.
- A GNOME/Mutter update breaking withdraw-then-reparent. The fallback is D-004's
  custom view behind the same drawer, and `set_body` exists for exactly that.
- The trailer's session becoming pure Wayland with no XWayland. Then there is
  no X11 at all, and the embed says so rather than failing.

---

### D-019 · Simulation views are their own cameras, behind a switch, from a twin
*2026-09-30*

The user asked for the cameras window to be able to show simulated views of the
arm: one camera in each top corner of the enclosure, one straight above the arm
looking down, and the camera on the arm. They want a switch in the GUI, working
from the desktop icon with nothing typed in a terminal.

**Superseded the same day:** the first version offered the switch only while a
Gazebo sim was already running (the user had picked "only with Gazebo" when
asked). On the desktop icon's stack, the mock arm with no Gazebo, the switch
therefore never appeared. The user's clarification was that the switch itself
should turn the views on. So the station now starts its own Gazebo for them.

- **Six new registry entries, `group: simulation`, each with its own `sim_` id.**
  They are not a second `source` for `overhead` or `wrist`. The OptiPlex shares a
  ROS domain with the camera Pi, so one topic would carry two cameras' frames.
  `sim_wrist` is a second sensor on `wrist_camera_link` rather than `wrist`
  itself, because `wrist` turns into a real USB camera once its bracket is
  printed. Contracts section 5 is unchanged: every view publishes
  `/cameras/<id>/*` like any other camera.
- **The views come from a twin when no simulator is running.** The twin
  (`arm_gazebo/launch/twin.launch.xml`) is a private Gazebo with the enclosure
  and a copy of the arm. `twin_follower.py` copies `/joint_states` into it, so
  it mirrors the mock arm today and the real one later. The station starts it
  when the switch goes to SIMULATION and stops it when the switch comes back.
  If a full sim is running (`/clock` has a publisher), its cameras are used
  and no twin starts.
- **The twin is a mirror, not a simulator.** Its arm has no collisions: at
  zero it stands through the ceiling, and with collisions it jammed there and
  no joint reached its target. It has no ros2_control (that would be a
  second controller_manager on the graph), no gravity, a 10 ms step, and its
  own Gazebo partition. **It bridges no `/clock`**, because a `/clock` is how
  the station and its RViz decide they are on a simulator (D-018).
  `test_twin.py` holds all of that.
- **The switch is offered wherever Gazebo is installed**, meaning wherever
  `arm_gazebo`'s twin launch file exists. It is hidden on a machine without
  Gazebo, where it would lead to six STANDBY tiles. Each side keeps its own
  arrangement, a swap never crosses sides, and the SIMULATION side says
  "Starting the simulation..." until its first view arrives.
- **A group's feeds are subscribed only while it is on screen**, and the twin
  runs only while SIMULATION is shown. Measured on the OptiPlex on
  2026-09-30:
  - The full sim's `gzserver` used 109% of a core with the views unwatched,
    136% with all six watched, and 109% again after.
  - The twin used 26% of a core and 450 MB with nothing watched, and 120%
    with all six watched.
  - The first picture arrives about 4.3 s after the click.
- **Simulation views do not write to the MISSION LOG.** Their feeds start and
  stop with the switch, so logging them would add six lines every time someone
  flipped it.

**Rejected:**
- Offering the switch only with a running sim. That was the first version,
  and it is not what the user wanted (above).
- Switching the whole stack from mock to Gazebo, which would make the switch
  change which arm the controls drive.
- An RViz per view, which would be six more embedded windows, and tiles
  expect frames rather than windows.
- Setting link poses in Gazebo directly. UserCommands moves models, not the
  links inside one.
- Subscribing to everything and only hiding tiles. Gazebo would render six
  views nobody can see.

**The overhead view is above the ceiling, not under it** (0.55 m, raised at the
user's request). Inside, the upright arm filled its picture. It sees through
the ceiling because the enclosure's walls are translucent, so making them
opaque would blind it. `test_sim_cameras.py` fails if either changes alone.

**Stopping the twin is SIGINT to its launch, then SIGKILL to the whole group
6 s later.** With views being watched, gzserver sometimes hangs on exit
(measured: 15 s ignoring SIGINT and SIGTERM). The twin holds nothing that
needs a clean shutdown.

**Would be overturned by:**
- The twin's cost mattering on the trailer's box. Then the first lever is
  fewer views at once or a lower camera rate, not dropping the twin.
- The twin's copy and the real arm disagreeing visibly. The twin follows
  `/joint_states` with no physics, so any difference is in the description
  (end effector, camera mount) or in the driver's reported joints. Check
  those first.
- A real camera landing in one of these places. That camera gets its own
  registry entry in `group: cameras`, and the view stays.

---

### D-020 · The arm driver is a topic-based plugin with its own bridge process, not an in-loop C++ interface
*2026-09-30*

`hardware_plugin` becomes
`joint_state_topic_hardware_interface/JointStateTopicSystem`
(`ros-jazzy-joint-state-topic-hardware-interface`, 1.1.0 in apt), and a Python
node owns the socket to the arm and the rad↔deg conversion. **Not** a
hand-written `hardware_interface::SystemInterface` in C++.

**This was left open on purpose and decided on measurement.** The plan for the
bring-up refused to choose, and named the number that would choose: if the
round trip were tens of milliseconds the topic hop would be noise and the
Python bridge would win on effort; if it were sub-5 ms and comfortably above
100 Hz, an in-loop interface would start to earn its cost.

**The measurement, end to end through the vendor relay** (`docs/mycobot-hardware.md`
section 6): `get_angles()` **17.2 ms p50, 21.5 ms p95, 55.6 Hz sustained, 0
failures in 200**. Serial-only on the Jetson it is 8.8–10.7 ms and 102.6 Hz.

**What decides it is the control period, not the topic hop.** The controllers
run at `update_rate: 100`, a 10 ms period. A 17 ms blocking round trip is
nearly two periods, and the p95 is more than two. An in-loop `SystemInterface`
would have to either overrun the control period on every cycle or go
asynchronous inside itself — at which point it has bought nothing over a
separate bridge process and has cost this workspace its first compiled C++,
which `docs/raspberry-pi.md` section 7 currently records it as not having.

**A constraint that came with the same measurement, and shapes the bridge.**
The vendor relay accepts **one client** (`listen(1)`) and sustains ~55 Hz,
while `cartesian_teleop` publishes at 50 Hz. A bridge that reads state *and*
writes commands at 50 Hz each needs 100 Hz of round trips on that single
connection — nearly double the ceiling. **The state reads must be decimated**
(25–30 Hz state against 50 Hz commands), or both paths run near 25 Hz. This is
invisible in the serial-only numbers, where 102 Hz made 50 + 50 look
comfortable.

**Three traps in the chosen plugin**, none visible until servos move: its
command message is **ragged** (12 names against 7 positions once the gripper's
mimic joints are in), so a naive `zip(name, position)` is silently wrong; it has
**no `on_activate`**, so NaN commands stream for the whole activation window
unless the position *command* interface also carries an `initial_value`; and a
state message of the wrong length throws `std::out_of_range` **inside
`controller_manager`'s read**, taking down the stack rather than the bridge.
Each wants a headless test before any of it drives a servo.

**CORRECTION, 2026-10-01: the second trap is WRONG, and the fix it prescribes
causes a worse fault.** The ragged message and the `out_of_range` traps stand;
the latter is confirmed by the literal
`vector::_M_range_check: __n (which is %zu) >= this->size()` in the plugin's
`.so`. The NaN trap does not.

NaN on the position command interface is not a defect to seed away. It is the
signal `joint_trajectory_controller` relies on.
`set_last_command_interface_value_as_state_on_activation` defaults to **true**,
and the controller's own documentation, read out of its `.so`, says:

> "If they have real numeric values, those will be used instead of state
> interfaces. Therefore it is important set command interfaces to NaN ... or
> state values when the hardware is started."

Seeding the command interface with the URDF's home pose, as this trap
prescribed, hands the controller a real numeric value that is neither NaN nor
the state. Every activation then holds the **model's** home instead of where
the arm stands. That was done in `fae9fc5` and measured on the real arm. The
first bring-up drove the arm 75 degrees to the home pose unasked. A later
startup had 559 commands refused by `mycobot_bridge`'s divergence guard, which
is the only reason nothing moved. It was reverted in `a9364e0`.

The NaN the trap worried about is harmless where it goes. `mycobot_bridge`
drops NaN by name before anything can latch it, and `mock_components` ran on
an unseeded command interface for the whole project. **Do not re-add a
command-interface `initial_value`.** `test_the_position_command_interface_
starts_as_nan` in `arm_teleop/test/test_hardware_plugin_seam.py` now fails if
anyone does.

**The general shape is worth more than this instance.** A trap written into a
decision record gets acted on with the record's authority. This one was an
inference about a parameter whose documentation sat one `strings` command
away. Reading that documentation would have taken the same minute the
inference did, and given the opposite answer.

**Note for D-016.** That decision's reasoning cites the Jetson's budget as
"roughly 25 Hz at ~40 ms". That number was a guess and is now falsified — the
serial link is 102 Hz at ~9 ms. D-016's *conclusion* is unaffected and in fact
strengthened: the relay saturates at 55 Hz and takes one client, so putting
five camera streams on the same board would be worse than D-016 feared, not
better.

**Rejected:** a C++ `SystemInterface` in a new `arm_hardware` package (the name
`arm.ros2_control.xacro:7-9` already reserves) — canonical and in-loop, but
17 ms does not fit in 10 ms and CLAUDE.md prefers Python. Also rejected:
`topic_based_ros2_control`, which is **superseded** and has no apt candidate at
all on this box any more.

**Still unmeasured, and this decision does not depend on it:** the entire
**write** path. Every number above is a getter; nothing has been commanded to
move. `send_angles` may cost more than a read, since the arm has to act on it.
If it does, that tightens the decimation question in paragraph four — it does
not revive the in-loop option, which 17 ms of reads already rules out.

**Amended 2026-09-30, after the arm moved.** Two things this decision did not
know:

- **`set_fresh_mode(1)` is mandatory in the bridge, not optional.** The arm
  defaults to a sequential queue, and that queue was observed **overlapping
  commands**: a rep showed 18.19 deg travelled in 0.51 s, needing >= 36 deg/s
  where the joint does 21, because the previous move was still executing when
  the next was sent. At 50 Hz that overlap is continuous and unbounded. No
  overlap occurred in refresh mode.
- **The "50 Hz problem" paragraph above is sized from the wrong measurement.**
  Its ~55 Hz relay ceiling was measured with the arm STATIONARY. While the arm
  moves, reads collapse to **2.6-11 Hz**. Decimation is therefore not a tuning
  choice - closed-loop state at 50 Hz is not available at all, and
  `closed_loop:=true` would feed the controller positions up to half a second
  stale. Refresh mode improves read responsiveness measurably (6 of 12 clean
  detections against 1 of 12, Fisher p = 0.034) without fixing it.

  **This strengthens the conclusion and invalidates the arithmetic.** An
  asynchronous bridge is now the only option that works; but first teleop
  should run `closed_loop:=false` until the read collapse is understood.

Dead time command-to-motion is **19-78 ms, median 44**, of which 4-8 ms is
`send_angles()` blocking. That part is fine, and it is not what constrains the
design.

**Would be overturned by:**
- The relay being replaced by something much faster. A threaded or asyncio
  relay of our own, or a direct serial path, could plausibly reach the
  serial-only 9 ms — still not under a 10 ms period, so this would have to get
  *much* better than that, not merely better.
- `update_rate` dropping far below 100. At 25 Hz (40 ms) a 17 ms blocking read
  fits, and the in-loop interface becomes arguable again. Lowering the
  controller rate to suit the driver is the wrong way round, though.
- The ragged-message or `on_activate` traps proving unworkable in practice.
  Then the fallback is a C++ interface that is *itself* asynchronous, not a
  blocking one — the measurement rules out blocking either way.

### D-021 · The station starts the arm's relay itself, and which arm is per machine
*2026-10-01*

`ARM_HARDWARE` in `~/.config/arm_station/ros.env` picks the arm, the same way
the ROS domain is picked: `mycobot` drives the real myCobot 280, and `mock`
(or no line) runs mock hardware. With `mycobot`, `run_station.sh` - so the
desktop icon - checks that the arm's computer answers ssh, starts the relay
(`scripts/jetson_relay.py`, piped in, writing nothing on the arm), waits until
it listens, and passes the real-arm plugin to `run_robot.sh`. On close it stops
the stack FIRST and the relay LAST, because the bridge puts the arm's refresh
mode back through the relay on its way out. **If the arm cannot be reached, or
its relay will not start, the station says so in its terminal and runs on
mock**: the exhibit has to work with the arm unplugged or gone home - the
operator's requirement, in their words, "it should". `e8d9ec5`, `539c613`;
`test_station_launcher.py`.

**First run, 2026-10-01, by the operator from the icon:** it started, drove the
arm, and closed cleanly - nothing left running on either machine, and the
relay's log ends with the bridge's `set_fresh_mode(0)`, acknowledged. The arm
felt jittery driven from the panel; that is open, in
`docs/mycobot-teleop-investigation.md`.

**Rejected:**
- *A systemd service on the arm's Jetson.* The always-on answer, and the one
  `docs/mycobot-hardware.md` section 1 forbids: the Jetson is borrowed vendor
  firmware that has to go home unchanged.
- *Starting the relay by hand before clicking the icon.* An exhibit whose icon
  only works after a terminal ritual is not self-contained, which D-011 asks
  the station to be.
- *A `--real-arm` flag on `run_station.sh`.* The icon passes no arguments, so
  the choice would be unreachable from the place the exhibit is started. It
  belongs with the other per-machine facts, in `ros.env`.
- *Refusing to start when the arm is missing.* What `e8d9ec5` did. Overturned
  the same day by the operator.

**Would be overturned by:**
- An arm that ships its own always-on, trustworthy relay. Then this script
  should only check that the relay is listening.
- Two station hosts sharing one arm. The relay takes ONE client, so the second
  host's bridge would fail behind the first; that needs a decision of its own.
- An exhibit where silently running on mock would mislead an audience. Then
  the GUI should show that the arm is offline, not only the terminal.

### D-022 · Speed is three absolute `/joy` buttons, and Fast is the whole measured ceiling
*2026-10-07*

The operator asked for "an option in the gui to control the speed of the
robot, from slow to slightly faster", with fast still safe for the arm. The
station's CONTROLS panel now has a **Speed** row (Slow / Normal / Fast) among
the always-on controls, after STOP, so STOP keeps its place. It sends `/joy`
buttons 15-17 and is lit from the arm's latched `/arm_teleop/speed`, exactly
as the heading-lock row sends buttons 0-2 and is lit from
`/arm_teleop/heading_lock`. `/arm_teleop/set_speed` exists alongside, like the
other `set_*` topics. Every start is Normal.

**What each level is.** All three live in `cartesian_teleop` (`SPEED_SHARES`)
as shares of the per-joint ceiling, which is 0.6 of the URDF's
`joint_velocity`:

| | per-joint ceiling | full stick, tool speed against Normal |
|---|---|---|
| Slow | 6.4 deg/s | 0.33-0.55x |
| Normal | 12.7 deg/s, unchanged since 2026-10-01 | 1 |
| Fast | 17.2 deg/s | 1.1-1.5x |

The tool speeds are from replaying full-stick holds through the node from the
ready and mid-workspace poses with the shipped enclosure, not from the arm.
**Fast is safe because it is measured:** on 2026-10-07 all six joints were
timed at speed 20, 28.8-31.2 deg/s with gravity costing joints 2-4 nothing
measurable, so `joint_velocity` went from 0.37 to 0.50 rad/s and Fast keeps
the existing 40% margin under the slowest joint. The bridge's 21 deg/s slew
limit sits above Fast, so it never trims a teleop stream.

**Rejected:**
- *A Fast that scales only the stick.* It does nothing: replayed through the
  node, a full stick at Normal already had a joint at its ceiling in 10 of 12
  moves from the two driving poses, and 1.5x the stick changed the tool's
  speed in only the other two. The ceiling had to rise, which is why the
  joints were timed first.
- *A speed setting outside `/joy` only* (a station-to-teleop topic and
  nothing else). Invariant 4 is about what drives the arm, and a speed level
  does not drive it, so a topic alone would have been allowed. But a future
  Arduino panel or gamepad could then not change speed without a node of its
  own, and the keyboard could not either. As three buttons, any `/joy` device
  gets it for free (the keyboard has `7` `8` `9`).
- *"Faster" and "slower" buttons.* A relative press is wrong the moment
  either end misses an edge, and `/joy` is best-effort. The lock row was
  built absolute for the same reason.
- *A slider.* A continuous speed would need its own axis, held every tick or
  it reads as released, and gives a child nothing to say ("go slow") that the
  teacher can repeat. Three words do.
- *A Slow below half of Normal.* Below about 2 deg/s the servos stick-slip
  (`docs/mycobot-hardware.md` section 12); at half, a full stick still drives
  the main joint at 5-6 deg/s.
- *Raising the servo speed above 20 for Fast.* Possible (joint1 does 37 deg/s
  at 25), but each speed is a new set of measurements on six joints, and the
  headroom at speed 20 already covers "slightly faster".

**Would be overturned by:**
- The operator finding Slow jerky on the real arm. It is the level most
  exposed to the servos' stick-slip, and it has only been replayed, not
  watched. The fix would be a higher Slow share, not a different design.
- A pose that loads joint 2 far more than the ready pose did, if the arm is
  timed there below 0.50 rad/s. `joint_velocity` must then come down, and
  `SPEED_SHARES[normal]` up, to keep Normal where the operator chose it.
- A reason for speed to persist across restarts, such as the youngest groups
  always starting slow. Then a `default_speed` parameter, set per machine.

**Amended 2026-10-28: a fourth level, Fastest.** The operator, after the
vendor-gamepad comparison (`docs/vendor-gamepad-test.md`): "can we add
another speed mode for our current setup that makes the arm go a little
faster?" Fastest is 1.2x Fast: 0.36 rad/s, **20.6 deg/s** per joint, on
`/joy` button 19 (appended after park, so no index moved; keyboard `-`),
last in the station's Speed row and one D-pad step past Fast. 1.2 is the
most the ladder gives without raising anything else: the bridge's 21 deg/s
slew limit still sits above it, so it still never trims a teleop stream, and
it is 72% of the slowest joint's timed 28.8 deg/s. The control panel's
speed slider keeps its three bands and cannot reach it. **Not yet driven on
the arm**, and its tool speed has not been replayed as the table's were.

### D-023 · The camera Pi is restarted by a Matter smart plug, not the ESP32
*2026-10-11*

The operator moved the camera Pi's power brick onto a Matter smart plug
(Linkind, made by Leedarson) and asked for RESTART CAMERAS to use it instead
of the ESP32, which is now detached. The station switches the plug itself
with the `chip-tool` snap over `arm-wireless`, with no cloud, account or app.
A restart shuts the Pi down over SSH, waits until it has been silent for
30 s, then cycles the plug once. **Power is never cut while the Pi answers
ping.** Measured on 2026-10-11: two full restarts, 92 s by hand and 94.6 s
through `camera_pi_power`, both with a clean halt and a clean boot.
`docs/remote-power.md` section 15; `test_camera_pi_power.py`.

The plug does both halves the ESP32 plan needed. It wakes a halted Pi, like
the GPIO3 relay, and it can also recover a hung one, which was the J2 line's
job and was never built. And it needs no soldering or wiring.

**Rejected:**
- *Tuya / Smart Life plugs* (the XS-SSA01, Eightree's 15 A). Setting them
  up goes through Tuya's cloud, and the Archer has no WAN.
- *A Shelly Plug US Gen4, or an Athom plug sold with ESPHome.* Better on
  paper: setup from a browser, plain HTTP, and a power reading that would
  turn the 30 s margin into a measurement. Not what was bought, and Athom is
  not on Amazon.
- *Keeping the ESP32 path in the code beside the plug.* It is not attached,
  so it could not be tested, and an untested path in a power sequence is a
  liability. It is in git history (`09b0c03` and before), and its firmware
  is unchanged.
- *Cutting power to a Pi that answers but will not shut down.* That risks
  its SD card; the button reports `FAILED_SHUTDOWN` instead.
- *Putting the cameras' hub on the plug*, which was the first idea. The
  operator chose the Pi. The cameras are still not power-cycled by a
  restart.

**Would be overturned by:**
- **SD card damage after a plug restart.** Then the margin is too short, or
  needs measuring: a plug with power metering, or the Pi's serial console.
- **The ESP32 coming back.** Then decide whether it replaces the plug or
  backs it up; this code has no place for two wakers.
- **`arm-wireless` going away**, for example in the school's VLAN plan. The
  plug only knows that network, and has to be paired again to join another.
- **A `chip-tool` update that changes its log.** The node then reads nothing,
  says `FAILED_NO_WAKER`, and shuts nothing down. That fails safe, but it
  fails.

### D-024 · The station turns the real arm on and off, parking it first
*2026-10-12*

The myCobot's one power cord is on a second Matter plug (node 2, which stays
OFF after an outage). TURN ARM ON / TURN ARM OFF in the control panel ask a new
node, `arm_power`, which owns the plug, the arm computer's shutdown and which
arm stack the station runs. `docs/mycobot-hardware.md` section 13 has the
measurements; `power/arm_sequence.py` has the order.

**Off:** the station presses PARK (HOME, then one slow straight line into the
resting pose); `arm_power` waits until the REAL arm's `/joint_states` are within
3 degrees of it, swaps the station to the mock stack (bridge, then relay),
shuts the Jetson down, waits for ping to stop and 30 s more (ESTIMATED), and
cuts the plug. **On:** plug on, ping, then the arm's serial port (unusable for
~80-90 s after power-on), a 5 s settle (ESTIMATED), then a whole new real-arm
stack via `scripts/arm_stack.sh`; when the controllers are active and the arm
is found parked, the station presses HOME. While the arm is off, the station
runs on the simulated arm, as it already did with the arm unplugged (D-021).

**Changed 2026-10-12 (D-028):** an arm already at the park pose is not parked
again. PARK goes HOME first even from there, so pressing it lifted the arm
while OFF, seeing it parked, went on to stop the stack and cut the power.

**Changed 2026-10-20 (D-043): Off no longer parks.** It switches the arm off
where it is, after a warning in the confirmation; the rest of the order above
is unchanged. A silent computer on a live plug is still refused, now as
`FAILED_SILENT`.

The operator chose, on 2026-10-12: the rehearsed parking move; the simulated
arm while the real one is off; the arm left as it is when the icon opens
(**Superseded 2026-10-12 by D-026**: the icon switches it on, and leaves it at
rest);
a visible button with a confirmation, like RESTART CAMERAS.

**Rejected:**
- *Reconnecting the running stack to a freshly powered arm.* mycobot_bridge
  has no reconnect, and its divergence guard is armed only until its first
  accepted command, so a controller holding its last target would drive the
  new arm to it: the 75-degree move nobody asked for on 2026-10-01. A new
  stack is the path the icon already proves every time it opens.
- *Parking with the guarded planner.* The resting pose is outside the body
  guard (link5 5.4 cm under the floor bound, the tool 7 mm below the base
  plane), so no guarded move can end there. PARK turns the guard off for one
  straight line only, and only from HOME.
- *Finding a new parked pose inside the guard first.* Possible later; the pose
  in use survived two power cuts unmoved, which nothing else has.
- *`arm_power` publishing `/joy` itself.* `/joy` is the GUI's and the panels'.
  The node says PARKING and waits; the station presses.
- *Cutting the plug of a silent computer on a live plug.* Halted, hung or
  booting, nobody knows where the arm is: ON waits, OFF refuses. A person
  resolves it.
- *Stopping the stack by process name.* By the PIDs `arm_stack.sh` recorded,
  each checked against its command line first, so a stale file can never get
  a bystander signalled (CLAUDE.md).

**Run on the arm, 2026-10-12:** two full off/on cycles from the icon, the
operator pressing. Off took 66 s from the press, on about 2 minutes plus
the HOME move. The first ON's link died 2 s after connecting: the port check
passed before NVIDIA's `getty` had left the port, and its exit hung the port up
under the relay. Fixed in `06da8fe` (wait for `nvgetty` too); the second cycle
ran clean. `mycobot-hardware.md` section 13, "Run on the arm".

**Would be overturned by:**
- **The arm moving at a power cut from the parked pose,** or SD trouble on the
  Jetson after a plug cut. Then the pose, or the 30 s margin, needs work.
- **A physical control panel.** It publishes the same request; whether it
  needs its own confirmation is a decision for then.
- **A Jetson that does not auto-login to its desktop.** Then its serial port
  never becomes usable (Elephant's autostart unlocks it) and ON ends in
  FAILED_BOOT. Changing that would be a change on the arm's computer, which
  needs its own conversation (mycobot-hardware.md section 1).

### D-025 · SHUT DOWN turns the arm and the cameras off, then closes the station
*2026-10-12*

The operator asked for one button that "turns everything off cleanly and
exits out of the GUI". SHUT DOWN, red, in the mission pane's top-right
corner (moved there from the CONTROLS header the same day, at the operator's
request; the window's top-right while the arm view is on the left), asks
first, then shows a page in both windows while the real arm turns off (through
`arm_power`, parking first, exactly as TURN ARM OFF), then the camera Pi (through
`camera_pi_power`: halt, wait, plug OFF, never while it answers ping), then
closes the GUI, and `run_station.sh`'s cleanup stops the stack as closing the
window always has. Opening the icon again switches the camera Pi back on
(`camera_pi_power` started with `wake_on_start`); the arm waits for TURN ARM ON,
as D-024 already left it (**Superseded the same day by D-026**: the icon
switches the arm on too). `power/shutdown.py` has the order; it switches
nothing itself.

**Changed 2026-10-20 (D-043):** the arm is no longer parked first. SHUT
DOWN's confirmation warns that it switches off where it is, and may fall.

The operator chose, on 2026-10-12: the real arm and the camera computer go
off, the station host stays on; the icon turns the cameras back on, with no
button; a Yes/No confirmation like TURN ARM OFF and RESTART CAMERAS.

**Rejected:**
- *Powering off the station host as well.* Offered and not chosen. It would
  end everything else on the OptiPlex, a Claude session included, and the
  next session would need someone at its power button.
- *The arm and the cameras at the same time.* Both plugs go through one
  `chip-tool` and its state files, and whether two runs can share them has
  not been tried. One at a time costs the camera half: about 45 s
  (ESTIMATED from the restart's measured halt, 8 s, plus its 30 s margin and
  two plug calls).
- *Going on to the cameras after the arm failed.* The station stays open and
  says what failed, with BACK TO THE STATION and CLOSE ANYWAY. Someone
  sorting out the arm should not also find the cameras dark.
- *Counting a device off when its state reads OFF.* `camera_pi_power`'s
  monitor says OFF for a Pi that only stopped answering ping, plug still on.
  Off counts only after the node reported working on this request.
- *`wake` cycling a silent Pi on a live plug.* After an outage the plug comes
  back on by itself and the Pi may be mid-boot; cutting it is RESTART
  CAMERAS' decision, with a person watching. `wake` touches only an OFF plug,
  which is how SHUT DOWN leaves it.
- *Hold-to-press, or SHUT DOWN in P2's hamburger menu.* Offered and not
  chosen; the menu does not exist yet. The confirmation is the guard the
  other power buttons already have.

**Run on the arm and the camera Pi, 2026-10-12, the operator pressing**
(times from the two nodes' logs): the arm asked off at 09:52:04, parked by
09:52:22, its plug cut at 09:53:10 (66 s, as for TURN ARM OFF); the camera Pi
asked 4 ms after the arm's OFF, its plug cut at 09:53:55 (45 s); the station
closed. Opening the icon that morning had switched the Pi on: plug read OFF,
switched on, the Pi answering 41 s later. **The cameras did not come back**,
and that is not this decision's doing: the hub sees nothing on any of its
ports (`remote-power.md` section 15, "Still open").

Before that, tested headless
(`test_station_shutdown.py`, `test_camera_pi_power.py`), and end to end the
real `station_app` against fake power nodes on a private domain, twice: PARK
was pressed on `/joy` 10 and 30 ms after PARKING (the panel sends every 50 ms),
the cameras were asked in the same millisecond as the arm's OFF, and the GUI
exited 0.

**Would be overturned by:**
- **Children pressing it.** Then a hold-to-press, or the menu.
- **Two `chip-tool` runs measured to share their state safely.** Then the
  arm and the cameras can go off together. (Since D-026 a lock serialises
  every run instead, so they could go off together without that measurement;
  not changed, because nobody has asked for a faster SHUT DOWN.)
- **A camera Pi found halted on a live plug when the station opens.** `wake`
  leaves it, and the cameras stay dark until RESTART CAMERAS. If that turns
  out to be common, `wake` needs a way to tell halted from booting.

### D-026 · The icon switches the arm and the camera Pi on as it is clicked
*2026-10-12*

The operator asked for the icon to "try to turn the arm on" and to turn the
cameras on without waiting for the GUI. So `run_station.sh` now starts
`camera_pi_power` and `arm_power` first, right after its cleanup trap and
before the arm's relay and the stack, with `wake_on_start` and
`power_on_start`. Each switches its device on only if its plug reads OFF,
which is how SHUT DOWN and TURN ARM OFF leave them: the camera Pi then boots
(about 41 s to ping), and the arm runs TURN ARM ON's power-up (about two
minutes: boot, serial port, a new real-arm stack). A live plug is left alone,
so an arm or Pi that is already on is the launcher's as before.

**The arm stays at rest.** The operator chose, on 2026-10-12, that an arm the
icon switched on stays in its resting position until someone presses Go
home; the panel says so (`ARM_AT_REST_TEXT`) until the arm reports a HOME
move from any input. TURN ARM ON still ends with the station pressing HOME,
because its confirmation says it will: the panel presses HOME on
CONNECTING to ON_PARKED only when it asked for ON itself.

**One `chip-tool` at a time.** Both nodes now reach their plugs in the same
second, and two `chip-tool` runs at once have never been tried against its
shared state files. `power/plug.py` takes a lock file around every run, and
`scripts/pi_wake.sh` takes the same one with `flock -o`; `chip-tool` never
inherits it (the snap is denied inherited files). Measured: a read through
`flock -o` still returns the plug's `Data =` line.

**Rejected:**
- *Waking from the GUI, or after the stack.* The arm is the long pole, and
  waiting for the stack's 20 s before the plug goes on is what the operator
  asked to stop.
- *Sending the arm home by itself after the icon switched it on.* Offered and
  not chosen: nothing moves without a person pressing something.
- *Cycling a live plug whose computer is silent.* It may be booting (the
  arm's plug stays OFF after an outage, but the camera Pi's comes back ON).
  That is TURN ARM ON's and RESTART CAMERAS', with a person watching.
- *Measuring concurrent `chip-tool` first.* A wrong guess could corrupt the
  fabric's state files (the plugs would need pairing again); a lock costs a
  waiting call one plug call, about 2.3 s.

**No race with the launcher's own connection.** `start_arm` tries ssh with a
5 s ConnectTimeout at once, and an arm switched on at the same moment answers
ping 40-46 s later (`mycobot-hardware.md` s13), so `start_arm` has fallen
back to mock long before the arm could be reached half booted.

**Not yet run from the icon on the arm.** Tests and negative controls only:
`test_arm_power.py` (wake), `test_arm_power_button.py` (HOME only when asked;
the at-rest line), `test_camera_pi_power.py` (the lock: no overlap, never
inherited), `test_station_launcher.py` (order, parameters, the lock in
`pi_wake.sh`).

**Would be overturned by:**
- **An arm that moves when it is powered on at rest.** Power-on twitch under
  load has never been measured; the arm is parked when this happens.
- **Someone at the icon expecting to fly within a minute.** The arm is about
  two minutes; the station runs on the simulated arm until then.
- **A plug that reads OFF while its device runs on other power.** Then
  switching it on does nothing harmful, but the wait ends in FAILED_BOOT or a
  Pi that was up anyway.

### D-027 · A gamepad drives the on-screen panel, never `/joy` itself
*2026-10-12*

A Logitech F310 is plugged into the station host. The operator's layout
(2026-10-12) is in `resources/gamepads/f310.yaml` and in operator terms in
`docs/gamepad.md` section 4: in Point the head the left stick aims, the right
swings, LT turns the sticks into Move and Forward and back, RT into Tilt and
turn; in One joint the left stick moves the joint and the D-pad picks it.

**The panel stays the one `/joy` publisher.** The joy package's
`game_controller_node` owns the device (invariant 5) and publishes on
`/station/gamepad/joy`. The station turns each message into the calls a
finger makes - a widget's `set_value`, a button's press, the dropdown's mode
request, the joint buttons' request - so the on-screen controls move with the
real ones, the panel's pane follows the mode the gamepad asks for, and the
on-screen STOP keeps working. `control/gamepad.py` decides; `ui/gamepad_input.py`
applies only what changed, so an idle gamepad never pins a control a finger
is holding.

**Relative steps are worked out from what the arm reports.** D-pad up and
down ask for the speed next to the one `/arm_teleop/speed` reports, and
D-pad left and right in One joint for the joint next to `/arm_teleop/selected_joint`.
The `/joy` presses stay absolute, as D-022 requires: two quick presses before
the arm answers ask for the same level twice instead of overshooting.

**START switches modes, not MODE.** Measured: MODE sends no event at all,
and swaps the left stick with the D-pad inside the gamepad, the stick then
reading only full on or off (`docs/gamepad.md` section 2). The operator had
said to use START if MODE could not do it without affecting those.

**A held input waits to be let go after the arm changes under it.** After a
mode or joint change, a stick or bumper already held counts for nothing
until it has been released, which is the gamepad's version of
`_on_joint_picked` releasing the on-screen sticks.

**Silence lets go.** At rest the reader re-sends every 69 ms on average
(14.4 Hz, longest gap 101 ms, measured 2026-10-12), so after 0.5 s with no
message everything the gamepad holds is released. Without it a stick held as
the cable came out would stay held on screen, and the panel would keep
sending it. Measured the same day: unplugged, the reader sends nothing at
all, and plugged back in it reopens the gamepad by itself.

**The Logitech button switches it on and off** (the operator, 2026-10-12),
in every mode, with a MISSION LOG line each way. It starts off. Going quiet
while on switches it off and logs GAME CONTROLLER DISCONNECTED, and a
gamepad plugged back in stays off until the button is pressed again: the
operator left the replug behavior to the assistant, and a gamepad that came
back live could come back with a stick knocked over.

**Rejected:**
- *A gamepad node publishing `/joy` directly.* Two publishers interleave: the
  arm would see each stick flick between the gamepad's value and the panel's
  centred zero on every message. It is why `arm_stack.sh` turns the keyboard
  off at the station.
- *`joy_source:=gamepad`, the panel silenced.* The on-screen STOP would then
  do nothing while the gamepad was in use.
- *A `/joy` mux merging several sources.* Possible later, for the Arduino
  panel; for one gamepad beside one panel it is a new node that the panel
  already is.
- *Mapping Fly the hand.* The operator is not sure that mode is staying, so
  in CARTESIAN the gamepad does nothing at all, STOP included.

**Measured, 2026-10-12:** where every control arrives through the reader,
pressed in turn by the operator, which is SDL's order and the layout's; and
the unplug and replug above (`docs/gamepad.md` section 3).

**Not yet run** with the station on the arm or the simulator. Tests only
(`test_gamepad.py`), plus the installed bridge receiving the real reader (95
messages, 6 axes and 21 buttons, on an isolated domain) and a headless
station run beside it.

**Would be overturned by:**
- **The on-screen controls moving by themselves upsetting the children.** Then
  drive the frame directly, behind the widgets, and keep the panel as the one
  publisher.
- **A second physical input (the Arduino panel) arriving.** Two devices
  driving one panel's widgets would want an explicit merge rule; that is the
  point to build the mux.
- **Jitter on the real arm that the keyboard does not show** - the open item
  from D-021's first run, which the gamepad inherits because it shares the
  panel's Qt send timer.

### D-028 · The arm on the screen while the real one stays on, parked
*2026-10-12*

The operator asked for a GUI button to fly the arm on the screen "even when
the arm is on", without the two minutes of TURN ARM OFF and ON. **FLY ON THE
SCREEN**, beside TURN ARM OFF in the CONTROLS header, asks `arm_power` on a
new volatile topic, `/station/arm/screen_request` (true). It parks the real
arm, swaps the station to the mock stack with the arm still powered, and
reports **ON_SCREEN**: "The real arm is on, resting. You are flying the arm
on the screen." **USE THE REAL ARM** (false) connects a fresh real-arm stack
the way TURN ARM ON does, and the arm comes back ON_PARKED, at rest. The
panel presses nothing on the way back: nobody asked it to go home (D-026's
rule), so the at-rest line asks for Go home. Nothing flown on the screen
ever reaches the real arm.

**The operator chose to park first** (2026-10-12): the resting pose is the one
that has survived power cuts. Rejected: leaving the arm holding wherever it
was, which is quicker but leaves it there for as long as the screen arm is
flown.

**TURN ARM OFF and SHUT DOWN from the screen arm connect first**, because only
the real stack's `/joint_states` can say the arm is parked; they then find it
parked and go straight to STOPPING.

**`arm_power` remembers that it put the station on the screen arm.** Its idle
check used to say ON for a real stack and OFF for anything else, so it would
have relabelled ON_SCREEN as OFF within 5 s, and the station would have
offered to turn on an arm that was on. `monitored_state` reports ON_SCREEN only
while that memory holds, the stack is mock, and the arm still answers ping.

**Found while building it: PARK lifted an arm that was already parked.** PARK
always goes HOME first, even from the park pose. TURN ARM OFF said PARKING,
which makes the station press PARK, and in the same instant saw the arm
parked and went on to STOPPING: the arm started lifting toward HOME while its
stack was stopped, and the power was then cut with it part way up. The usual
way to get there is the icon waking the arm, which leaves it parked (D-026),
followed by TURN ARM OFF or SHUT DOWN before anyone presses Go home. Never
seen on the arm; read from the code. Fixed in `arm_sequence._park`: an arm
already at the park pose is not parked again, so nothing says PARKING and
nothing is pressed. `test_off_from_an_arm_already_parked_says_no_parking`
fails against the old step (checked).

**The log** now says **REAL ARM GOING TO REST** at PARKING, which is no longer
always on the way off, and **REAL ARM SWITCHING OFF** at STOPPING; and
**FLYING THE ARM ON THE SCREEN**, and **COULD NOT SWITCH TO THE SCREEN** for
FAILED_SCREEN, rather than "arm power did not work".

**Tested with fakes:** `test_arm_power.py` (the sequences, the idle check, the
parked-arm fix), `test_arm_power_button.py` (the button, its confirmations,
no HOME on the way back, the log).

**Ran on the arm once, one way, 2026-10-12** (the operator pressing; from
`arm_power`'s log). The arm had been woken by the icon and was still resting,
so FLY ON THE SCREEN went CHECKING, TO_SCREEN, ON_SCREEN with no PARKING:
the already-parked path, with nothing pressed. **0.63 s from the request to
ON_SCREEN**, against the 30 s ESTIMATE. That 0.63 s is how long `arm_stack.sh
mock` takes to return, and it returns once the mock stack is *started*, in the
background, not once it is up. So ON_SCREEN is said while the screen arm is
still starting. USE THE REAL ARM, and OFF from the screen, have not run on the
arm.

**Every swap starts a new stack, and a new stack is in Fly the hand**
(`default_mode`). The gamepad does nothing there (D-027), so after a swap the
mode has to be picked again before it flies. This was the first thing the
operator hit (`docs/gamepad.md` section 6). **Superseded 2026-10-15 by
D-041:** a new stack starts in Point the head, so a swap keeps the mode the
gamepad flies.

**Would be overturned by:**
- **A real arm that drifts or sags while held parked for a long time.** It
  has only been measured surviving a power cut there, not hours powered.
- **The swap back taking long enough to annoy.** Then a mock stack beside the
  live real one, with the station choosing which to listen to, would make
  switching instant, at the cost of two stacks running at once.
- **Children pressing it.** It is a grown-up's button, like TURN ARM OFF, and
  sits with it.

**Moved and renamed 2026-10-20** (the operator: "it makes more sense for it to
be there"). It is now **SWITCH TO SIMULATION** / **SWITCH TO REAL ARM**, in the
ARM VIEW's title row beside TOOL and the rest pose, because that view shows
the arm it changes. "Switch to" names where the button goes, so it cannot be
read as where the station already is. SIMULATION is the cameras window's word
for the same arm. It still asks through the control panel (`switch_screen`),
and that is how the panel knows to press no HOME on the way back. Two things
changed with the move. It no longer sits with TURN ARM OFF, and it still asks
for no PIN. And it is out of sight while the ARM VIEW is tucked away, as it is
at opening (the welcome page), where the CONTROLS' folded title row kept it
on screen.

**Changed 2026-10-22 (D-045), by the operator:** SWITCH TO SIMULATION no
longer parks the real arm; it leaves it switched on where it is, after the
PIN and a warning box. The choice to park first, above, is overturned, and
PARKING is gone from `arm_sequence`. SWITCH TO REAL ARM still asks no PIN.

**Changed 2026-11-02, by the operator:** "there should still be the button
to switch to real arm, but it should have some sort of inidcation that it
cant be chosen because the real arm is not up yet". SWITCH is shown whenever
arm_power has reported, and can be pressed only while the real arm is on
(`POWERED`), as before. Otherwise it is greyed, and an amber line under the
ARM VIEW's title row says why (`views.SCREEN_WAIT`; a failure says what the
CONTROLS' line says). Until then it was hidden, and the CONTROLS' line that
says why is folded away as the station opens. While something is under way
it keeps offering the arm it offered. That evening the opening said nothing
for 47.3 s: `UNKNOWN`, while arm_power read the arm's plug, had no words at
all, and now says "Checking whether the real arm is on...". Tested and
rendered offscreen; not yet seen from the icon.

### D-029 · The lidar's views are cameras that a node draws
*2026-10-12*

The user wants the lidar on screen in two ways: what it sees right now (one
flat slice, drawn from above), and later the point cloud built up as the arm
sweeps it, which they "really want to be one of the camera views" and do not
want cluttering the ARM VIEW. Both are **cameras in `cameras.yaml`**, drawn
by a node on the station host and published on the camera contract
(`/cameras/<id>/image_raw` and `camera_info`). The station gains no code: a
new registry `source`, **`render`**, says the picture is drawn from other
topics rather than seen through a lens, and nothing treats it differently.

- **The slice view is built**: `arm_lidar`'s `slice_view`, camera `lidar`.
  Forward is up, as the arrow on the lidar's lid. With the lidar off it
  publishes nothing and the tile reads STANDBY; it draws only while watched.
- **It draws on the station host, not the camera Pi.** A scan is ~3 KB, a
  picture is 0.9 MB, and the Pi is the box short of power.
- ~~**The point-cloud view is to be the same kind of thing**: a node that
  keeps the cloud and draws it in 3D from a virtual camera into a picture.~~
  **Superseded the same day.** The user chose the cloud in the ARM VIEW's
  RViz for now, beside the arm, and later perhaps a cameras-window tab given
  over to an RViz showing the cloud. `arm_lidar`'s `cloud_builder` builds
  it and `station_arm.rviz` shows it (docs/lidar.md section 10). The rest
  of this decision, the slice view as a tile, stands.

Measured 2026-10-12, the lidar on the camera Pi and the view on the OptiPlex:
9.82 fps across the two machines, 8.0% of one OptiPlex core while watched.
The first version drew each dot with its own `cv2.circle` and took 24.4%.

**Rejected:**
- RViz inside a tile, again: D-019 rejected it for the simulation views
  because tiles take frames, not windows, and nothing about the lidar changes
  that.
- The point cloud in the ARM VIEW's RViz: the user's ask was to keep it out.
- `source: net` for these: a net camera is a lens somewhere on the network,
  and the next reader of cameras.yaml would look for one.

**What would overturn it:** a picture that cannot keep up. A 3D cloud drawn
in Python may cost far more than the slice; if it does, a second RViz
rendering offscreen to an image, or drawing on the GPU, are the next options.

---

### D-030 · Room lighting: an `arm_interfaces` scene, a `lights` node, blinking on the ESP32
*2026-10-12*

Teachers are to set each mission's lighting: up to six 24 V RGB strips (four
walls, floor, ceiling), each with a colour, a brightness and blinking
(interval, fade). The hardware is an ESP32 sending DMX to a 12-channel
decoder, all in `docs/led-strips/`; this decision is the station side.

- **It overturns D-003.** A room's lighting is, per strip, a colour, a
  brightness and blink settings: the structured payload D-003 named as its
  own trigger. `arm_interfaces` now exists, with `Blink`, `StripLight` and
  `LightScene`. Measured on the OptiPlex: it builds in 7 s. Every machine
  builds every package (`bootstrap.sh`), so the camera Pi pays one rosidl
  generation too; not measured there.
- **The GUI publishes, a node owns the ESP32** (invariant 5). The GUI puts
  the scene it wants on `/station/lights/scene`; `arm_station`'s `lights`
  node sends it over HTTP. **The scene is latched**, unlike the power
  requests: it is state ("the room should look like this"), sending it twice
  changes nothing, and a restarted node must pick it up again.
- **The node sends only what changed**, and everything again after the ESP32
  restarts (its uptime drops) or after two missed checks in a row. One missed
  check is ignored: on 2026-10-12 a single check went unanswered while a
  test script was polling the same ESP32.
- **Blinking runs on the ESP32**, on every DMX frame from one clock, not as
  on/off commands from the station. Commands over Wi-Fi arrive unevenly
  (pings of 5-115 ms, 2026-10-12), so blinks would stutter and strips drift.
- **No blink faster than 0.5 s a cycle**, two flashes a second. Faster
  flashing can trigger seizures in people with photosensitive epilepsy, and
  this lights a whole room for children. Enforced by the firmware's setting,
  by its DMX code, and by the node; the editor is to be a fourth guard.
- **The firmware is linear; the curve the eye sees is in
  `~/.config/arm_station/lights.toml`**, so it is tuned inside the enclosure,
  where the light will look different from the bench (the user), with no
  reflash and no mission touched. On the bench DMX 1 was visible.
- **Strips are named per machine** in `lights.toml`: an id (what a mission
  stores), a label (what a teacher sees), and a decoder output. A mission
  that names a strip this machine lacks still loads.
- **Screen colours are converted**, sRGB to linear, so orange stays orange:
  `#FF8000` goes out as (255, 56, 0), read back from the ESP32 on 2026-10-12.
- **The user's choices** (2026-10-12): dim white when the station starts and
  when a mission is closed; lighting per mission step is a "maybe", so the
  format must leave room for it; a "Test lights" button rather than a
  forced live preview; blink interval and fade now, with room for more.
- **Lighting between missions** (2026-10-30). The user asked for the room's
  lighting between missions to be chosen in Options, as the music is
  (D-033). Options opens the editor's lighting section in a window, behind
  the PIN, with TEST LIGHTS; CANCEL puts the room back. The choice is kept
  per machine in `~/.config/arm_station/idle_lighting.json`, in a mission's
  lighting form, because it names strips by their `lights.toml` ids. Until
  one is chosen it is the usual dim white, so this changes the first of the
  2026-10-12 choices above: dim white is now the default between missions,
  not the rule. **A mission with no lighting of its own still shows the
  usual dim white**, not the lighting between missions, by the music's rule
  (a mission with no song is silent); `mission_opened` in
  `lights/director.py` is the place to change if the other is wanted.

Run on the bench, 2026-10-12: the node, on a private ROS domain, took two
scenes from `ros2 topic pub` and the ESP32 read back exactly what the node
had computed (`docs/led-strips/README.md`, "From the station").

**Rejected:**
- Standard types, a few topics per strip (`ColorRGBA`, `Bool`, `Float32`):
  a room's lighting changes as one thing, and six strips' worth of separate
  topics would arrive piecemeal.
- JSON in a `String`: invariant 2.
- Blinking driven from the station: above.
- Addressable strips (WS2812B): one dead LED blacks out the rest of the
  strip, and per-LED control was not wanted.

**What would overturn it:** scene changes too slow to feel immediate. A full
scene from cold is up to four HTTP calls per strip, about 24 for six strips
(ESTIMATED; not timed), which would point at one firmware endpoint that
takes a whole scene. Or an ESP32 that cannot hold its Wi-Fi in the trailer,
which would point at a wired link.

### D-031 · The tool on the flange is a choice in the station, remembered
*2026-10-12*

The operator wants a dropdown in the ARM VIEW to say what is on the arm:
the flexible gripper, the lidar, or nothing. The station must then expect
it, draw it, guard it and park with it, and with the lidar show the point
cloud and offer a step-and-scan way of driving. The choice is remembered
between restarts and can be made at any time. Gripper and lidar together is
not offered.

- **One word, saved where the launchers read it.** `power/tool.py` writes
  `~/.config/arm_station/tool`; `scripts/station_env.sh` reads it before
  ros.env, so it wins over ros.env's `ARM_END_EFFECTOR` at the icon, and
  `arm_stack.sh`'s `tool_args` turns it into description args.
- **The lidar is not an end effector.** Every launch file reads "end_effector
  is not none" as "a gripper to drive", so the lidar setup is
  `end_effector none` plus a new `lidar_mount rplidar_c1`: a box of the C1's
  listed size on the flange, with `lidar_link` in its scan plane. The body
  guard sees it with no teleop change. A lidar beside a gripper is refused.
- **PARK has its own pose for it.** By FK the lidar ends 37.4 mm into the
  table on the bare pose and 2.8 mm on the gripper's; `park_positions_lidar`
  (joint4 25 deg) keeps it >= 23.6 mm above all along the line. NOT RUN ON
  THE ARM. **Superseded 2026-10-13:** the operator set the arm's own resting
  pose as the lidar's, read from `/joint_states`; >= 16.1 mm by FK.
- **arm_power owns the switch,** as it owns every stack swap: a request on
  `/station/arm/tool_request` saves the choice, takes that tool's PARK pose
  (refusing a tool with none) and restarts the stack in whatever mode it is
  in. **It never says CONNECTING**: the panel presses HOME on CONNECTING ->
  ON_PARKED after its operator once asked for ON, a flag nothing clears, so
  a tool change saying CONNECTING would move an arm nobody asked to move.
- **With the lidar, the stack runs the lidar too**: its slice view, cloud
  builder and `lidar_remote`, which pipes the driver to the camera Pi over
  SSH and stops it when the stack stops. Nothing is installed on the Pi.
- **Step & scan**, a box beside the dropdown, on by default and remembered:
  held motion goes out in steps, 0.4 s moving and 1.0 s held (both
  ESTIMATED), and the cloud keeps only still scans. Off: normal driving, and
  every scan with a fresh pose is kept. The operator chose this because the
  arm's motion is not yet smooth enough to trust scans taken moving.

The commits that built this (debb099, 4161636, 756449e, 7941091) say D-030
in their messages; D-030 is the room's lighting, and this is D-031.

**Rejected:**
- Detecting the tool. The gripper could be asked if it answers, but nothing
  can tell a lidar on the flange from one on the desk; the dropdown is the
  operator's word.
- `lidar` as an end effector value: six launch files would have needed a
  "which tools are grippers" test instead of `!= none`.
- Parking before a switch. A stack restart does not move the arm, and the
  operator asked for switching at any time.

**What would overturn it:** a lidar mount that is not temporary. Its real
bracket replaces the box's numbers in `rplidar_c1.yaml`, and its PARK pose
needs a watched run on the arm.

### D-032 · A PIN guards grown-ups' actions
*2026-10-12*

The operator: "make certain gui actions password protected ... a simple 4
letter pass ... you can edit the pass later". Asked before TURN ARM OFF,
SHUT DOWN, the TOOL dropdown and the mission Options menu's New, Edit and
Delete; "maybe more to come", and each is one line to add
(`ui/pin_dialog.py`).

- **Four letters or digits, case-insensitive**, a salted PBKDF2 hash in
  `~/.config/arm_station/pin`, mode 600. A lock that shuts out the teacher
  over the caps key is worse than one a little easier to guess. It keeps
  children out, not attackers: deleting the file resets it.
- **No PIN yet: the first protected action asks for one to be chosen.**
  Whoever sets the station up is the grown-up it is for.
- **Changed from the Options menu**, after the current PIN.
- **Each action asks, every time.** No unlocked window a child could follow
  a teacher into.
- **A dialog**, unlike the rest of the mission view, which avoids modals in
  front of children: these are grown-ups' actions, like TURN ARM OFF's
  existing confirmation, which still follows the PIN.

**Rejected:** TURN ARM ON behind the PIN (it only moves the arm home, and a
station that cannot be started is worse); a PIN in ros.env, readable as
text.

**2026-10-22 (D-045):** SWITCH TO SIMULATION asks for it too. SWITCH TO
REAL ARM does not, for TURN ARM ON's reason.

**2026-11-24:** the CONTROLS mode list asks for it too, whenever a pick
would change the arm's mode (the user: "can we make mode selection
password protected?"). The arm's own mode, Startup switches and the way
back from it do not ask, and a refused PIN puts the list back and asks
the arm nothing. Not behind it, still: the mode presses that reach the
panel's `request_mode` (the physical panel's two mode buttons and the
F310's Start, between Manual and Single joint mode, in `panel.yaml` and
`f310.yaml`; block code's Manual mode; PATH going into and out of
Assisted mode), and teleop's own `/joy` button for Single joint mode.
A PIN typed on the screen for a press on a physical button was not
offered; it is the user's to ask for. `test_control_panel.py` pins the
list's side (`test_picking_another_mode_asks_for_the_pin_first` and the
six after it).

### D-033 · Sound: a `sound` node owns the speakers; music per mission, LISTEN per page
*2026-10-13*

The operator wants background music for each mission, chosen from a file
like the pictures; a speaker button on each mission page that reads its words
aloud; and a song for when no mission is open, picked in Options from a set
folder. Through headphones in the station host's jack, or its own speaker.
The operator's question was whether a library was needed: nothing that is
not already on the OptiPlex. `docs/sound.md` has the rest.

- **The GUI publishes, a `sound` node plays** (invariant 5). The invariant
  reads "no sound device", and the operator asked why the GUI is kept off the
  thing it is for; the answer given was the lights': the window says what
  should be heard, a node it starts beside it owns the speakers, and the
  ~1400 headless tests stay silent and device-free. The children see no
  difference.
- **Music is GStreamer's playbin, in the node**, to PipeWire's default
  output, so headphones in the jack take over with nothing here choosing.
  MP3, M4A, OGG, Opus, FLAC and WAV each decoded on the OptiPlex; a song is
  copied whole (no re-encoding), checked by its first bytes, up to 50 MB.
  Looped without a gap by handing playbin the song again as it finishes.
- **The song is latched and is a plain path**, the lights' reasoning: it is
  state. One value, no structure, so `std_msgs/String`, not a new message.
  The node plays only files inside `$ARM_STATION_DATA`. The words to read
  and STOP are requests, never latched.
- **The voice is Piper, with espeak-ng behind it.** The operator asked for
  the less robotic voice the same day. Piper (piper-tts 1.8.0, in a venv
  from `scripts/install_voice.sh`) runs offline, kept loaded in a helper
  process, and is played a sentence at a time as it is made: 0.14 s to the
  first sentence on the default voice (measured). speech-dispatcher's
  espeak-ng, already installed for the desktop's screen reader, reads
  wherever Piper is not installed, and takes over if Piper's helper dies.
- **Voices are chosen by licence first:** public-domain recordings, trained
  from scratch. Default `en_US-ljspeech-high`, the operator's pick by ear
  from samples of the three; `ljspeech-medium` and `kristin-medium`
  installed beside it; one word in
  `~/.config/arm_station/voice` switches. Not `lessac`, Piper's best-known
  voice: its dataset is licensed only to whoever registers for it, and many
  other voices are fine-tuned from it.
- **LISTEN is drawn from the node's state alone**, `NO_VOICE` / `READY` /
  `SPEAKING`: hidden without a voice, STOP while reading. Any page change
  stops a reading, even one the node has not yet said it started.
- **The music sits under the voice, always.** It plays at 0.5 of the song
  as recorded, and 0.1 while the voice reads: Piper's speech (median
  -19.3 dBFS, peaks at full scale) is quieter than mastered music (-16.2
  and -15.4, measured). First built at full level ducking to 0.25.
- **Levels are gains inside the station's pipelines, never the streams'
  volumes, and the music and the voice are separate streams by name.**
  The operator heard the voice dim with the music on every page after
  the first: WirePlumber puts the volume last set under a stream's name
  on each new stream of that name, and the two shared one, so each new
  page's voice started at the music's duck. This, not only loudness, was
  behind the first report; it was first put down to loudness alone from
  a probe that read one page. `docs/sound.md` sections 5 and 7.
- **A mission's song**: `music/<name>` in its folder, mission schema 3 (2
  migrates to silence). A mission with no song is silent, not the
  between-missions song: the operator's words were "for when no mission is
  selected".
- **The between-missions song**: `$ARM_STATION_DATA/music/`, chosen by file
  name in `~/.config/arm_station/idle_music`. Options lists the folder, adds
  to it from a file, and asks for the PIN (D-032).
- **GStreamer in a ROS process needs `libgcc_s` made global first.** Found
  building this: GStreamer's libunwind otherwise takes over C++ exception
  handling and Fast DDS's first participant aborts the process.
  `docs/sound.md` section 5.

**Rejected:**
- Sound from the GUI (QtMultimedia; not even installed): invariant 5, and
  the test suite would touch the sound card.
- A message type for the song: one path is not structure (invariant 2).
- `gst-play-1.0` as a child process: no way to turn it down under the voice
  without a second channel to it. In-process playbin needed one trap fixed
  (above); a child process would have avoided it, and remains the fallback.
- An online voice: the trailer's network is not to be relied on, and
  children's mission text would leave the building.
- Piper as a fresh process per page: loading a voice takes ~2 s (measured),
  every time.
- Piper inside the node: its onnxruntime and numpy from pip beside ROS's
  Python packages; the venv and a pipe keep them apart.
- The between-missions song carrying on through a mission without one: not
  what was asked; one line in `sound/director.py` if wanted.

**What would overturn it:** a voice children cannot follow (the listening
test in `docs/sound.md` section 4 is the first chance to find out), which
points at another Piper voice or speed; or a station host whose sound must go somewhere the
default output is not, which points at choosing a PipeWire sink by name.

**Amended 2026-11-11: a song for the finished page.** The operator: "for
each mission, can we add an option to do, in addition to the song that
plays when the mission is on, an option to add a song for when the student
reaches the congratulations you finished screen". Asked whether it should
loop until the mission closes, play once then go quiet, or play once then
give way to the mission's song, the operator chose the loop.

- **`complete.music` in `mission.json`, mission schema 7**, beside the
  finished page's picture; a version 6 mission migrates to none. Under
  `music/` with the mission's own song, and pruned with it on save.
- **The same latched topic and the same looping player.** The GUI
  publishes the finish song's path from MISSION ACCOMPLISHED, as it
  publishes the mission's song when it opens; the sound node and its
  contract are unchanged.
- **No finish song: the mission's song carries on.** The director sends it
  again, which the node ignores, so it does not start over. Not silence:
  a mission made before this would otherwise go quiet at its end.
- **In the editor, a second row under the background music**, with the same
  three buttons.

Rejected: playing it once (a short fanfare would suit it better) - the
operator's choice; it would need the node to be told a second thing about
the song, so a message rather than a path (invariant 2).

**Amended 2026-11-11, later: one Volume slider over all of it.** The user:
"can we add a slider in the controls gui that controls volume of the gui?"

- **In CONTROLS, beside the flashlight's slider**, held where it is left
  like that one, and never on `/joy`. 100% is the station as it sounded
  before; at 0 it reads OFF.
- **A gain on the station's own levels, never the machine's output.**
  `/station/sound/volume` (`std_msgs/Float32`, latched) multiplies every
  gain the node already keeps inside its pipelines: the music's (ducked or
  not), the voice's, each object's sound and the static. The desktop's
  volume is untouched, and stays the ceiling.
- **The gain is the position cubed**, the desktop's own curve (`sound.md`
  s11 has the reading it was checked against).
- **Kept** in `~/.config/arm_station/volume` once the slider has been
  still for half a second, and read by the node too as it starts, so a
  song never begins at 100% while the latched level is on its way.

Rejected: `wpctl set-volume @DEFAULT_AUDIO_SINK@` from the node, which
`control-panel.md` s3 had planned for the panel's Pot 1. It would move the
desktop's own volume, and every other program's sound with it; and whether
the panel's speakers follow it is not known, where the copy they play is
measured to be taken before the mute (`sound.md` s8). The pipeline gain
reaches them by construction (not listened to). Overturned if the station
must be louder than the desktop's setting allows.

**Amended 2026-11-18: a mute for the music alone.** The user: "like we have a toggle in the gui that lets us mute just object sounds, can we also have a toggle that mutes just background music?"

- **In Options, beside the objects' mute (D-062) and like it**: a tick,
  off until ticked, behind the PIN, kept in
  `~/.config/arm_station/music_mute`.
- **It mutes every song**: a mission's, its finished page's and the one
  between missions, "background music" read as all the music the station
  plays. The voice and the objects' sounds are left as they are, for the
  user's "just".
- **`/station/sound/music_muted` (`std_msgs/Bool`, latched)**, sent at the
  GUI's start and on each change. The node also reads the kept tick as it
  starts, as it reads the volume, so a song is not heard before the
  latched tick arrives.
- **The song plays on at no level**, so unticking brings it back where it
  has got to.

Rejected: the GUI's director publishing `''` while muted. No new topic,
but every untick would start the song over, and the director would have
to know the mute as well as the mission. Overturned if a song decoded at
no level is found to cost the station host something it needs.

**Amended 2026-12-04: the computer's own volume at full as the station
starts.** The user: "computer vulume and panel volume control are
separeate. can you make computer volume default to max that way panel
control gets full range".

- **The sound node puts the default output at full, unmuted, once as it
  starts**, with `wpctl` (`desktop_volume`, 1.0; below 0 leaves it alone).
  The Volume slider is unchanged: a gain inside the station's own
  pipelines, cubed.
- **Why:** the computer's volume read 0.13 that day, which puts the station
  at 100% 53 dB under the output's full (worked out, `sound.md` s11), and
  the lower part of the slider, and the panel's Pot 1 with it, gave the
  user nothing they could hear.
- **This takes back half of the 2026-11-11 amendment's rejection**: the
  node now moves the desktop's volume, once, and every other program's
  sound with it. It still never follows the slider with `wpctl`.

Rejected: leaving the computer's volume to whoever last set it, as before;
a station started after someone turned it down plays quieter than its
slider says, which is the report this answers. Overturned if a station
host needs its desktop volume for something else, or a speaker with no
knob of its own is too loud at full.

### D-034 · A finished mission calls the teacher; Lunar Lander while the students wait
*2026-10-13*

The operator wants the teacher alerted when a group finishes a mission -
how is not decided yet, "probably some sort of physical light" - and, as an
option per mission, a button on the finished page that opens a Lunar Lander
game in its own window for the students to play while they wait. Closing the
window stops it. The game opens on its high scores, with a START button and
a name box; no name makes the player "Space Cadet N", counted. "A newer
version" of the game was asked for. `docs/lander.md` has the rest.

- **The alert is `/station/attention`, latched, true from MISSION
  ACCOMPLISHED until it is left.** The topic had sat in the contracts as an
  unbuilt stub since P0. Nothing listens yet: the light is a node to come,
  and invariant 5 keeps the GUI off it. Latched because it is state, and a
  light node started after the GUI must find it.
- **The game is its own process**, `python3 -P -m arm_station.lander`,
  started by the GUI with PR_SET_PDEATHSIG, as RViz is. In the GUI's event
  loop, its 60 Hz redraw would sit between the station's `/joy` timer and
  the arm, which counts input older than 0.2 s as let go. A crashed game
  takes only its own window with it.
- **One window at a time.** A second press brings it forward (SIGUSR1),
  ignored for its first 3 s and until the game has a handler, because
  SIGUSR1's default action ends a process. **Leaving the finished page
  closes the game** (SIGTERM; the game saves a game in progress first), so
  a forgotten game never covers the next group's mission. That part was the
  assistant's choice, not the operator's; one line in `station_app` if unwanted.
- **PyQt5 and QPainter only**: nothing to install, and it runs offscreen for
  tests (invariant 3). A frame takes 2.8 ms to draw at 1120x700 and 4.1 ms
  at 1920x1080 on the OptiPlex (median, offscreen, 2026-10-13), against
  16.7 ms at 60 Hz.
- **Made easier than the 1979 game, for children**: the lander rights itself
  when let go, so it cannot tumble; three landers, with the tank refilled
  each try; stars to collect for points and fuel; a new world after each
  landing (the Moon, Mars, Europa, Titan, Io), each with its own gravity and
  wind, then round again, heavier. Pads x1, x2 and x5, the x5 narrowest.
  Landing limits are generous: 45 down, 30 sideways, 20 degrees of lean.
  The lean limit was 12 until a test autopilot leaning into Europa's gusts
  crashed with half a tank; at 20 it lands two laps of every world on six
  grounds with a quarter of the tank left at least (`test_lander_game.py`).
- **The tick is mission schema 4**, `lander_game`, false for every version 3
  mission and for a new one: a mission offers a game only when a grown-up
  chose that it should.
- **Scores live at `$ARM_STATION_DATA/lander/scores.json`** (invariant 1),
  rewritten whole through a rename. The best 100 are kept and 10 shown.
  Options can clear them behind the PIN (D-032), keeping the old file as
  `scores.cleared.json`, because children type names.
- **A score is recorded at GAME OVER, or when the window is closed with
  points on it**, so a teacher closing the game does not cost a child their
  score.

**Rejected:**
- The game inside the station's window or process: the `/joy` timer above.
- pygame or a browser game: a new dependency (the OptiPlex has apt's
  `python3-pygame`, but no `package.xml` or `bootstrap.sh` installs it),
  and invariant 3 for pygame.
- The F310 gamepad in the game: it reaches the station as ROS
  `/station/gamepad/joy`, and the station turns it into arm moves while it
  is switched on. Playing would fly the arm. Keyboard, mouse and the
  on-screen buttons only, for now.
- Sound in the game: invariant 5 would put it through the `sound` node, and
  it was not asked for.
- One shared tank for the whole game, as in the original: a child's first
  crash would end it.

**What would overturn it:** children who cannot land on the Moon (loosen the
limits or slow the gravity in `game.py`, whose test autopilot will say if a
change makes a world impossible); a station screen where the game window
opens behind the station's (GNOME's focus rules, untested); or a teacher's
light that needs more than true and false, which points at an
`arm_interfaces` message rather than meaning inside a Bool.

### D-035 · SET REST POSE and GO TO REST POSE in the ARM VIEW
*2026-10-13*

The operator, after having the lidar's rest pose set by hand from where the
arm stood (884fbec): "add a 'set rest pose' button in rviz pane that applies
to the current end effector selected? and also a go to rest pose button",
and "the set rest pose sets the arm to rest at its current pose. note that it
is possible for the arm to droop a little from this pose, but that is to the
operators discretion".

- **Teleop owns it**, as it owns PARK. `/arm_teleop/set_park` (Empty, a
  request) makes `cartesian_teleop` take its own measured pose as
  `park_positions_<tool>`: in force at once, published latched on
  `/arm_teleop/park`, answered on `/arm_teleop/park_result`. Teleop has the
  measured pose, the model with the tool on it, and HOME; the station needs
  none of them.
- **Saved per machine, per tool**, in `~/.config/arm_station/rest_poses.yaml`,
  a parameter file in `mycobot_teleop.yaml`'s shape that wins over it. Never
  under `install/` or `src/`: a rebuild would erase it, and a checkout is
  shared between machines. `arm_stack.sh` names the file for the real arm's
  stack only, so a pose set on the screen arm can never become the real
  one's; elsewhere `set_park` answers `NO_STORE`.
- **arm_power reads the same file**, at start, on a tool change, and again
  on every `SET`. It cuts the arm's power only once it has seen the arm at
  its park pose; judging by the old pose after a SET, TURN ARM OFF would
  park at the new one and wait for ever.
- **Droop is the operator's call; the way there is checked.** PARK runs its
  line from HOME without the body guard, so SET refuses a pose outside the
  joint limits, or one whose line from HOME takes any part of the arm or
  tool lower than both 10 mm off the table and the rest pose itself. All
  three shipped poses pass, measured by the same code (the gripper's line
  dips 5 mm under its rest and stays 12.5 mm up); a searched pose that rests
  51 mm up but swings 37 mm too low on the way is refused. One micron of
  slack: the operator's lidar pose was first refused because the line's
  last point lay 1e-17 m below the pose itself, by rounding.
- **GO TO REST POSE is PARK**, `/joy` button 18 through the panel (invariant
  4), as TURN ARM OFF presses it. Shown only while the real arm is connected
  and teleop has a pose; SET only while connected, behind the PIN (D-032)
  and a yes that names the tool.
- **`park_store` defaults to the word `none`**, the repo's word for
  nothing (`end_effector none`, `lidar_mount none`). **Corrected the same
  day:** this said `ros2 launch` would not start the node with an empty
  string through `type="str"`. Not so: an empty default reaches the node
  as `''`. What failed was the probe's own `park_store:=` on the command
  line, refused as `malformed launch argument` (station-gui-testing.md s4,
  2026-10-13). `<param>` does take no `if`.

**Rejected:**
- The station writing the file from `/joint_states` itself: it would have to
  repeat teleop's model and HOME to check the way there, and two writers of
  one pose is how they drift.
- No check at all, as droop is the operator's call: the descent runs
  without the guard, and a rest pose the arm reached by another route could
  have a line from HOME through the table.
- A parameter callback for the live update: a topic is how every other
  teleop setting changes (contracts s4), and it carries the answer back.

**What would overturn it:** a rest pose the arm cannot hold, if droop turns
out to matter more than the operator expects, which points at measuring
the pose after a power cut, as 2026-10-11 did for the bare one.

**Changed 2026-11-02, by the operator:** the station's screen arm reads the
store too, read only. Asked whether a pose set on the screen arm should
become the real arm's, the operator chose that GO HOME and GO TO REST POSE
there go where the real arm's would, and that only the real arm sets one.
`arm_stack.sh mock` passes `real_arm_poses:=true` (`mycobot_teleop.yaml`'s
home and rest poses) and `park_store`, but only with `ARM_END_EFFECTOR` set,
which is the station: a development machine keeps the mock's defaults.
`robot.launch.xml` sets teleop's `park_store_read_only` on every arm but the
real one, and both SETs answer `NO_STORE` there. So a pose set on the screen
arm still never becomes the real one's, now by that parameter rather than
by the screen arm having no file. Two consequences. GO HOME on the screen
arm, block coding's "go home" too, goes to the real arm's ready pose (or a
SET HOME) instead of the mock's start pose (`initial_positions.yaml`). And
SHUT DOWN's warning, like TURN ARM OFF's, says SWITCH TO REAL ARM first on
the screen arm, since GO TO REST POSE there rests the arm on the screen.

**Changed 2026-11-11, by the operator: the tool rests first.** "when the arm
goes to its rest pose, can we make the claw grippers (flexible and adaptive)
close first? the magnet obviously should go off, and lidar should stop
sending data". PARK now begins by asking on `/arm_teleop/tool_rest`
(`std_msgs/Empty`, volatile), and each tool's own node puts its tool to
rest: `gripper_teleop` closes the jaws fully, `magnet_teleop` switches the
magnet off, `lidar_teleop` pauses the cloud. With jaws fitted (a
`gripper_joint` in the description) the arm holds still until
`gripper_teleop` answers on `/arm_teleop/tool_rested`, 0.2 s after its
command reaches closed (the flexible gripper's jaws trail their command by
0.13-0.2 s, `gripper-handoff.md`; the adaptive's are not measured), or
until 3 s have gone by, when it goes on with a warning. A full close's
command takes 1.1-1.6 s, computed from each claw's URDF speed at
`gripper_teleop`'s speed_share. Without jaws the arm sets off on the same
tick. A halt stops that 3 s clock and cancels the close, as it cancels any;
teleop asks again every 0.5 s while it waits, so the jaws close once the
halt is let go. Asked whether "stop sending data" meant pausing the cloud
or stopping the lidar itself, the operator chose the pause: the cloud keeps
what it has and adds nothing, so the scans from the rest pose, looking at
the table, are not kept; the lidar spins on, and the live slice and beams
still show. The magnet goes off before the arm moves, not at the rest pose,
so a part it holds drops where the operator left it rather than under the
arm. Tested in `test_park_tool_rest.py`, one test wiring a real
`gripper_teleop` to teleop over the two topics, and in the three tool
nodes' own test files; eight mutations on a scratch copy were each caught.
Not yet run on the real arm, nor seen from the icon.

Rejected for it: the tool nodes acting on `/arm_teleop/mode` turning
`PARK`, which needs no new topic but replays to a restarted node, and is
not a moment; teleop sending `/arm_teleop/gripper_command`'s words, where
`close` is the magnet's ON, so teleop would have to know each tool's rest;
and a fixed wait in teleop, where `gripper_teleop` knows when its own
command has arrived and the two claws' strokes differ.

**Changed 2026-11-30: SET refuses no pose for PARK's line.** PARK plans
its way down when the straight line from HOME would dip lower than the rest
pose, so a rest pose that line dips into is set (D-044, the same date).
What SET still checks: the joint limits, and a pose no more than 40 mm of
box under the floor (`PARK_BELOW_FLOOR`).

### D-036 · The arm says when it hits something: a red notice, and a halt when hard
*2026-11-10: **reopened by D-066**, which switches it back on with a rest
check beside it. What follows is D-036 as it stood.*
*2026-10-13. Built, rehearsed, run on the arm - and **switched OFF** the same
evening by the operator: "lets keep collision detection off for now (or
this kind anyway. i still like what we had before, with the invisible walls
and such)". Joint 2 cannot be read while the arm moves (hardware doc
section 14), so a push it carries goes unseen. Off means `mycobot_bridge`'s
`contact_port` and the relay's `--bus-port` default to 0; the code, tests
and recordings stay. 9001 for both switches it back on. The enclosure guard
is untouched.*

The operator: a collision is a big red notice in the log and the arm keeps
going, because picking things up is meant to touch them; a collision large
enough stops the arm until STOP is pressed again. "Large enough" is 3x the
notice's current limit, for now. The evidence, the recordings and the
numbers are in `docs/mycobot-hardware.md` section 14.

**Decided:**
- **The arm's own servos are the sensor.** Before every command the board
  polls each servo; the readings reach the Jetson's serial port, and
  `scripts/jetson_relay.py` passes them on at port 9001. `mycobot_bridge`
  reads them on a thread of its own (`contact_watch`), runs
  `contact_detector`, and publishes `/arm/contact`, latched: `OFF` until
  the stream is up, `NONE`, `CONTACT`, `HARD`.
- **CONTACT** is a joint's current or gap over a limit just above the
  highest reading of an 8-minute normal drive, three readings in a row.
  The station shows `ARM_TOUCHING` in red; nothing stops.
- **HARD** is 3x CONTACT's current or 2x its gap. `cartesian_teleop`
  commands the measured pose the message carries, so the servos stop
  pushing into what was hit, and latches the halt; the station shows
  `ARM_HIT_HARD`. STOP again goes on from there. Not during PARK, whose
  last stretch lays the arm on the table on purpose.
- **A hold more than 10 deg from the command is not sent**; the halt still
  is. A rehearsal against a recording sent one 86 deg away before this.

**Rejected:**
- Position error alone, the operator's first idea: on this arm it is the
  same signal as load, and later than current - 0.9 s against 0.55 s after
  the desk hit. It stays in as the gap test.
- Load as an early warning: it is the motor's drive, -0.96 to -0.99
  correlated with the gap.
- Reading the arm with `get_angles` while driving: about half of such reads
  freeze the link for ~550 ms (`mycobot_bridge`'s `SETTLE_S`).
- Detecting in the relay on the Jetson: acting there means the relay
  commanding the arm, which it never does, and none of it is testable
  without the arm.
- A fixed current limit on joint 2 that means anything: gravity alone draws
  up to 43. Its limit (45) only catches what the drive never did.
- Teleop reading `/arm/contact` latched: a restarted teleop would act on an
  old HARD and command its hold pose. It reads it volatile.
- Halting without commanding the hold: the last command, inside what was
  hit, would stay in force and the servos would push on it all through the
  halt.

**Known limits:** joints 4 and 5 cannot be read (their replies arrive
corrupt on the Jetson's copy of the bus) and joint 6 reports no current.
**Joint 2 goes unreadable too, and silently**: 99.8% of its replies intact
in the morning's drive, 1.6% in the live test that evening, which did not
fire (section 14 of the hardware doc; why is a hypothesis, its servo's
clock drifting as it warms).
A soft object, and the table hits through the gripper's loose mount, never
reached CONTACT. The limits come from one drive. Whether PARK's landing on
the table would trip it is not known; it is ignored in PARK.

**What would overturn it:** false alarms in ordinary driving, which point
at raising CONTACT's limits or an expected current per pose from the arm
model; a firm contact that never reaches CONTACT; HARD stopping
pick-and-place, which points at raising it.

### D-037 · An electromagnet end effector: on/off from the gripper's own controls, through the Jetson's USB
*2026-10-13. Claimed here first, before the station side is built. The
control path is built and tested against a fake board, against the real
ESP32 on the OptiPlex's USB, and - the same evening, undo row 21 made - on
the arm's Jetson, with LEDs standing in for the magnet. 2026-10-14: the
station side is built into `install/` and was launched on the mock arm; not
yet run from the icon on the real arm, and no magnet connected yet.
`docs/electromagnet.md` is the working record.*

The user's group is building an end effector that is an electromagnet
(Adafruit 3872: 5 V, 0.22 A, 2.5 kg holding force), switched by an L298N
module from an ESP32. On/off only for now; variable strength or reversing
to release are later ideas.

**Decided:**
- **The gripper's controls drive it.** `/joy` button 14 (Open / close)
  toggles; axis 9 pushed to close is ON, to open is OFF, once per push. No
  new `/joy` index and no change to any input. `magnet_teleop` runs in
  place of `gripper_teleop` when the magnet is fitted.
- **The ESP32 plugs into the Jetson's USB, in the arm's base.** The user:
  a USB cable from the OptiPlex does not reach. `magnet_driver` sends
  `arm_hardware/magnet_relay.py` over ssh and talks to it through ssh's
  stdin and stdout: nothing copied onto the Jetson, nothing written there,
  no port listening on the network, and the arm's own relay untouched.
  One change to the Jetson is needed, undo row 21 (`er` into `dialout`).
  **Superseded in part by D-058 (2026-11-05):** the magnet is on the
  flashlight's ESP32, and `magnet_driver` reaches it through
  `flashlight_driver`; that board is meant for the Jetson's USB, through a
  powered hub (the user).
- **`/magnet/state` is what the ESP32 said**, latched, never what was
  asked; nothing until it has answered, so unknown is not off.
- **Only SHUT DOWN and TURN ARM OFF switch it off** (the operator's choice
  of four offered). Not a halt, not a lost link: a command sent while the
  link is down is dropped, never saved for later.
- **The firmware takes words, not characters** (`ON`, `OFF`, `STATE`),
  because the Jetson runs ModemManager, which may probe a new serial port
  with `AT` commands.
- **Magnet is a TOOL like the lidar**: `end_effector:=none` plus
  `magnet_mount:=adafruit_3872`, so nothing that reads "end_effector is not
  none" as "a gripper" starts. The description is a box of the magnet's
  size with the `tcp` at its face; PARK borrows the lidar's pose, whose box
  contains the magnet's (33.6 mm above the table at rest, by FK).
- **OFF goes in `turn_off`, after PARK and before the stack stops**, the one
  sequence both TURN ARM OFF and SHUT DOWN run, from `arm_power` (the power
  node, not the GUI). The power cut that follows is the backstop.
- **A halt ignores magnet presses**, as it does the gripper's, and never
  switches the magnet off. Chosen by the session from the gripper's
  precedent, not asked; the operator can overturn it.

**Rejected:**
- The ESP32 on the OptiPlex's USB: does not reach. `magnet_driver` keeps a
  `local` backend for it anyway.
- Wi-Fi like the LED strips: slower, can drop out, and a gripper that
  drops out is worse than lights that do.
- Carrying magnet commands inside `scripts/jetson_relay.py`: it takes one
  client, on one thread, timed around the arm's serial traffic.

**Known consequence:** a TOOL change away from Magnet while it is ON
leaves it ON with no driver; only the arm's power then switches it off.
"Tool changed" was offered as an auto-off and not chosen.

**What would overturn it:** the Jetson's USB port proving unreliable; the
group wanting variable strength, which the L298N can do on its ENA pin; a
bracket longer than the lidar, which needs its own PARK pose.

### D-038 · A mission can bring its own simulation scene: block stacking first
*2026-10-15. Built the same day, tested headless and end to end against a
private twin and an offscreen station; not yet flown by a person.
`docs/station-roadmap.md`, "Mission scenes in the simulation", has the
evidence.*

The user asked for pre-made missions with a simulation equivalent: a
training mission that stacks coloured blocks in the SIMULATION views, its
scene loaded only while that mission is open, and the default scene back
when no mission is. Missions made in Options keep the default scene, and the
cameras and the real arm stay usable throughout. Space decor is secondary.
Also asked the same day: FLY ON THE SCREEN switches the cameras window to
SIMULATION when pressed, while the CAMERAS button still switches back at will.
The user then asked for no questions, so every choice below was the
session's own, and each can be overturned.

**Decided:**
- **A scene is a file in `arm_gazebo/config/sim_scenes/`**, named by its
  stem: platforms, blocks, and a goal. A mission names one in `sim_scene`
  (schema 5); `null` is the default world. The editor keeps it but does not
  offer it: scenes are code, checked against what the arm can reach.
- **The GUI names the open mission's scene on `/station/sim_scene`**,
  latched, `''` when none is open. A plain name, so no `arm_interfaces`
  message (invariant 2).
- **The twin builds and plays it**: `twin_scene`, started with every twin,
  adds models through Gazebo's create and remove services and moves blocks
  with `set_pose_vector`. Not a world per scene: no twin restart on a
  mission change, and one world file still.
- **Picking up and stacking are rules, not physics.** The twin's arm has no
  collisions and its world no gravity (D-019's reasons), so `sim_scenes.py`
  decides: picked up when the jaws close past a block's width with the grasp
  point inside it (closing, not closed); carried rigidly; let go, it falls
  upright under 9.81 m/s^2 onto what is under its centre, or tips off an
  edge; on the floor, back to its start after 2 s. The twin's jaws are held
  at the block's width while it is carried. A tower of the goal's count on
  its platform lights a green ring.
- **The grasp point comes from the twin's own URDF and `/joint_states`**,
  not `/tf`, so a block sits in the jaws the cameras show. The twin keeps
  its wrist bracket for the `sim_wrist` view, and that moves its gripper
  8 mm from the real arm's.
- **The twin carries the tool on the real arm** (`TWIN_TOOL_ARGS`, the same
  table as `arm_stack.sh`), and restarts when it changes while shown.
  Before, it always had the adaptive gripper: its jaws moved by the wrong
  amount beside the flexible gripper, and blocks are picked up by jaws.
- **The cameras window turns by itself, once per change**: to SIMULATION
  when a mission with a scene opens, and when arm_power reaches ON_SCREEN;
  to CAMERAS when USE THE REAL ARM has connected again. Never on a first
  (latched) report, never on closing a mission, and not on TURN ARM OFF.
- **Cubes stand on 35 mm pedestals**: teleop stops the grasp point 50 mm up,
  so "down until it stops" grips a cube there, and one on the floor never.

**Rejected:**
- Gazebo physics for grasping (a detachable joint, contact grips): the twin
  is a mirror with no collisions, and the full sim's gripper does not hold
  things either (`gazebo-physics.md` s2).
- One prebuilt world per scene, swapped by restarting the twin: 4-20 s of
  "Starting the simulation..." on every mission change.
- The grasp point from `/tf`: 8-21 mm off the twin's visible jaws.
- Scenes as teacher content in `$ARM_STATION_DATA`: a scene that the arm
  cannot reach looks fine and cannot be finished; the test is the guard.
- Switching to the arm on the screen when a scene mission opens: that parks
  the real arm, which is a grown-up's decision (D-028).

**Known consequences:** the arm passes through blocks and pedestals; a full
simulator (`run_sim.sh`) does not show the scene, because no twin runs
there; the tool on the twin is whatever arm_power last said, so a lidar or
magnet picks nothing up (its scene is still drawn; the magnet does since
D-057); the mission's steps are
still advanced by NEXT, and only the green ring knows the tower is built.

**What would overturn it:** children who cannot get a cube (tolerances too
tight, or the 8 mm bracket offset showing); a scene that needs pushing or
knocking over, which rules cannot fake well; the user wanting teachers to
pick a scene in Options, which needs only a dropdown, since the field is
already in the file.

**Added 2026-10-15: decoration, and three space missions.** The user asked
for Build the Rocket, Astronaut Rescue and Mars Sample Return, decorated: an
astronaut floating in space to bring back to the spaceship the arm is on, a
rover the arm is on, Mars scenery. Decided, by the session, with the rules
untouched:
- **Decoration is drawn, never touched.** A platform or block may carry
  `parts` (boxes, cylinders, spheres in its own frame, moving with it) and
  `visible: false`; a scene may have `decor` (still models), `ground` (a
  sheet over the grey floor) and `sky` (glowing walls 4 m out, with seeded
  stars; Gazebo cannot change a world's background once it runs). The rules
  read only each thing's own box, so a 30 mm block drawn as an astronaut is
  picked up and stacked exactly like a cube, and every reach test still
  applies.
- **Decor round the arm's base stays under 50 mm** where the gripper works,
  the height teleop stops it at: the ship's hull is 30 mm, the rover's deck
  47 mm. Taller decor (the rover's mast, the launch tower) stands where
  the missions do not send the gripper; the arm can still pass through it.
- **A goal may put its done-light round its top edge** (`ring: top`), for a
  goal whose foot is hidden by decor (the airlock in the hull, the sample
  box on the deck).
- **The twin no longer draws the wrist camera's bracket and board**, which
  the real arm has not got: they stay for the sim_wrist view to sit on.
- The three missions are seeds with their scenes, pictures made from the
  twin's own views, and room lighting to match. All three were flown to
  their goal in a private twin by a script; none by a person yet.

Rejected: a world file per mission (a twin restart per mission, as above);
meshes for the astronaut and the rover (no CAD exists, and primitives keep
the scene a readable text file); zero gravity for the astronaut, which would
leave a figure let go over the hatch floating above it, never on it.

### D-039 · The station opens on the arm on the screen; the real arm waits for USE THE REAL ARM
*2026-10-15. Built the same day, tested headless against fakes; not yet
run from the icon on the arm.*

The user: "when the gui boots up the arm, it should not automatically
switch to physically controlling the arm. if i want to control the real
arm, i will press the button myself." Until now the icon connected the real
arm whenever it could: `run_station.sh` started its relay and the real-arm
stack for an arm that answered, and `wake` (D-026) connected an arm it had
just switched on.

**Decided:**
- **Where `arm_power` runs (`ARM_HARDWARE=mycobot` and `ARM_PLUG_NODE`),
  the launcher starts the mock stack, always.** It no longer starts the
  arm's relay. The arm on the screen carries the station's tool, as
  `arm_stack.sh mock` gives it.
- **`wake` ends at ON_SCREEN, never at a real-arm stack.** An OFF plug is
  switched on as before; it boots and its serial port is waited for, so
  that USE THE REAL ARM, which shows at ON_SCREEN, does not start a relay on
  a port nvgetty still holds (D-024's cycle-1 bug). An arm that already
  answers is checked for its port and put ON_SCREEN at once. A silent
  computer on a live plug is still left alone. `wake` waits for the
  launcher's screen stack before saying ON_SCREEN, because `arm_power`
  starts first and its idle check reads "no stack" as OFF.
- **USE THE REAL ARM is the only way to the real arm from the icon**, and
  it presses nothing: the arm connects where it rests (D-028), and Go home
  is the operator's. TURN ARM ON is unchanged: it is a person asking for the
  real arm, and its confirmation says the arm then goes home.
- **The cameras window turns to SIMULATION only after TO_SCREEN.** ON_SCREEN
  at the station's opening is nobody's switch, and nor is a tool change on
  the screen (D-038's rule, narrowed).
- **No plug, no change.** Without `arm_power` there is no USE THE REAL ARM,
  so a machine with the real arm and no plug still connects it at launch.

**Known consequences:** an arm switched on by the icon is never seen by the
real stack until someone presses USE THE REAL ARM, so the station cannot
say whether it is parked; ON_SCREEN's "resting" means "not being driven".
TURN ARM OFF from there connects first, as it does from the screen arm
(D-028).

**What would overturn it:** the user wanting the real arm at launch on some
machine, which needs only a ros.env switch; an exhibit day where the first
operator does not know to press USE THE REAL ARM.

**Narrowed 2026-10-15 by D-040:** the physical control panel's real-arm
toggle, found on at start-up, connects the real arm. The user: the
switch set to the physical robot "counts as the user wanted to control
physical arm immediately".

**Renamed 2026-10-20** (D-028's note): USE THE REAL ARM is now SWITCH TO REAL
ARM, in the ARM VIEW's title row.

**Amended 2026-10-31 (the operator):** "whenever the station loads, it
automatically begins with the sim view ... whenever it switches to real
view, it also switches to cameras in the views window, and whenever it
switches to sim view, it switches to sim views". The cameras window now
follows the arm flown: SIMULATION once the stack first says ready, CAMERAS
whenever the real arm is connected (SWITCH TO REAL ARM or TURN ARM ON),
SIMULATION whenever SWITCH TO SIMULATION lands, once each on the change,
so the window's own switch still turns it back. This replaces "turns to
SIMULATION only after TO_SCREEN" above: under it the day's first SWITCH TO
REAL ARM turned nothing, since the opening ON_SCREEN was nobody's switch.
Turning the real arm off still turns nothing: SHUT DOWN does it, and the
twin would start as the station closes. `cameras/scene.py`; roadmap,
Simulation views. **Would be overturned by:** the twin's load at the
opening (D-019: over a core with six views watched) slowing the station,
then open on CAMERAS again and keep only the turns on the switches.

**Amended 2026-10-31 (a bug the operator found):** "A silent computer on
a live plug is still left alone" left it alone for good. Started with the
arm unplugged and plugged in once the station was open, the node said OFF
until the station closed, so SWITCH TO REAL ARM never showed and SHUT DOWN,
which skips what is off, left the arm and its plug on. `wake` still leaves
it alone, but the idle check now finishes the job when the arm answers
beside the screen arm's stack: `came_up` reads the plug without switching
it, waits for the port, and says ON_SCREEN, once each time the arm comes
up. Roadmap, P5. **Would be overturned by:** an arm that answers on our
plug but must not be shut down by SHUT DOWN (none is known).

**Amended 2026-11-10 (the operator):** "the simulation view should not be
togglable when the real arm is being controlled". A Mars mission clicked by
mistake on the real arm had turned the cameras window to SIMULATION (D-038's
turn on a mission with a scene), which started the twin. Now SIMULATION is
greyed in place, with a tip naming SWITCH TO SIMULATION, from the real arm
connected (ON, ON_PARKED) until ON_SCREEN or OFF; nothing turns the window
to it meanwhile, a click or a mission, and a lock that comes while it shows
puts the cameras back. This narrows D-038's turn: a mission's scene is still
named, latched, so SWITCH TO SIMULATION with it open shows it. `ScreenArmViews`
sets the lock before its turns, so the turn to SIMULATION is never refused.
Greyed rather than hidden, so the operator can see the side is still there
and why it cannot be had. Roadmap, Simulation views. **Would be overturned
by:** a reason to watch the simulation views while the real arm is flown.

### D-040 · A physical control panel: a dumb panel, its own driver node, and the gamepad's route to the arm
*2026-10-15. Planned, nothing built. The plan and the open questions:
`docs/control-panel.md`.*

The students will fly the arm from a custom control panel: a key switch,
five toggles, three joysticks, about ten buttons and an encoder, two
3-position switches, three slide pots, three 7-segment displays and five
lights. Someone else is wiring it, and whether it is a Pi or an Arduino, on
USB or on the switch, is not known yet.

**Decided:**
- **The panel is dumb.** Its microcontroller reports raw state (ADC counts,
  switch positions, the encoder as a running count) and takes light and
  display commands. Every meaning lives on the station host, in YAML, so a
  layout change is not a reflash by someone else, and everything can be
  tested before the hardware exists. The interface is text lines, the same
  over USB serial and over TCP. The panel never runs ROS.
- **One node owns the device, `panel_driver`** (invariant 5), the way
  `magnet_driver` owns the magnet's ESP32 (D-037).
- **The panel drives the arm through the on-screen panel, as the gamepad
  does** (D-027): to the GUI it is a second gamepad layout. D-027 named the
  panel as the point to build a `/joy` mux. Not yet: one input device is ON
  at a time, so one device still feeds the on-screen panel. A mux is due
  when two must be ON together.
- **Switches are absolute, and the switch wins.** The mode, the head lock,
  the speed pot's three bands, real arm or screen arm, and panel input on
  or off are each re-asserted whenever the station reports something else,
  which also covers every new arm stack starting in Fly the hand.
- **Unless the panel is ignored.** IGNORE CONTROL PANEL, in Options behind
  the PIN (D-032), stops everything the panel's inputs ask for and gives the
  on-screen controls back; the panel's lights and displays go on showing
  the real state. Lifting it re-asserts the switches only after a
  confirmation that lists what will change. It survives a restart, kept
  under `~/.config/arm_station/`. Asked for by the user on 2026-10-15, for a
  stuck switch, a broken panel, or a teacher taking over.
- **The screen stays live, and a physical controller wins a tie** (the
  user, later the same day): the on-screen controls are not greyed out
  while the panel is on; a panel or gamepad stick moved at the same time
  as an on-screen one wins; and a GUI toggle gives the screen precedence
  over the panel's switches. Proposed, to confirm: one setting behind the
  PIN, PANEL FIRST (default) / SCREEN FIRST / IGNORE THE PANEL
  (`control-panel.md` s4).
- **Help and the door freeze always work**, the panel ignored or not (the
  user, the same day). A broken door sensor has its own off switch behind
  the PIN. T5 off stops the mode, head and speed switches as well as the
  sticks and buttons.
- **The station half runs in its own `panel` node, started at boot**, not
  in the GUI: the panel's lights must work before the GUI exists, switch 1
  starts the GUI, and switch 1 off must outlive it.
- **The user's choices, 2026-10-15:** the lights toggle is an enable (on,
  the lights do what the mission or the default white says; off, dark); the
  head switch holds what it says (a teleop change another session made
  the same day, 87c2bc1); an open door freezes the real arm and lights the door light;
  switch 1 off is SHUT DOWN (D-025). Later the same day: T4 found on at
  start-up connects the real arm, since the switch is a person asking
  (this narrows D-039); and Help's second press unfreezes the arm and
  can be made by anyone.
- **D-006's "the Arduino is a `/joy` publisher" is superseded.** The
  panel's bridge does not publish `/joy`, and it does not live in
  `arm_teleop`.

**Rejected:**
- *The panel publishing `/joy` itself* (D-006 as written). The on-screen
  panel publishes every tick, and two publishers interleave (D-027).
- *A smart panel* that turns presses into requests itself. Every change
  would be firmware someone else has to flash, and nothing could be tried
  before the panel exists.
- *ROS on a panel Pi.* The domain, the DDS profile and an `arm_interfaces`
  build on one more machine (`camera-pipeline.md` s9), for a few dozen
  inputs that fit in a text line.
- *The station half inside the GUI*, for the boot-order reason above.

**Known consequences:** the key switch is the one thing that turns the
station host off (the user, later on 2026-10-15: "the first toggle switch
... launches gui, so it should be responsible for gui shutdown ... the
keyswitch is responsible for shutting the computer down and powering off
the panel"). SHUT DOWN and T1 still leave it on, as D-025 chose. Key off
with the station running runs SHUT DOWN first, so the arm parks before
anything loses power (**overtaken 2026-10-20 by D-043**: SHUT DOWN no
longer parks it, and what a key-off does with an arm not resting is
open). Only a turn of the key to off counts: a host
started by its own power button while the key is off is left alone,
which is the maintenance route (the user, same day). Panel control of the
arm needs the GUI running, which switch 1 guarantees, and inherits the GUI
timer's unmeasured jitter, as the gamepad does.

**What would overturn it:** the panel arriving as a device that speaks
something else, such as a USB HID gamepad (then the driver reads that, and
the rest stands); two input devices needing to be ON at once (build the
mux); latency through the GUI that a student can feel, once measured.

### D-041 · Point the head is the mode the arm starts in; Fly the hand is retired for now
*2026-10-15. Built the same day, tested headless; not yet run on the arm.*

The user: "can you make the point the head the default control mode. also,
remove fly the hand for now (but keep it documented in case we still want
to keep it)".

**Decided:**
- **The arm starts in Point the head (HEAD).** `robot.launch.xml` and
  `sim_teleop.launch.xml` default `default_mode` to HEAD, so every new arm
  stack does, including each one arm_power starts (D-024, D-028, D-039).
  HOME, PARK and One joint come back to it, because they return to the mode
  the arm started in. That ends "every new arm stack starts in Fly the
  hand, where the gamepad does nothing" (`gamepad.md` s6, D-040).
- **Fly the hand (CARTESIAN) is refused by the arm, not only hidden.**
  `cartesian_teleop` takes `fly_the_hand` (true unless a launch says
  otherwise, so its tests and any other caller are unchanged); both launch
  files pass false. Off, a request for CARTESIAN by any route, the `m`
  toggle on `/joy` or `/arm_teleop/set_mode`, is ignored with a warning.
  So no input, the coming physical panel included, can reach it.
- **The on-screen panel no longer offers it.** The scheme's new
  `hidden_modes` takes CARTESIAN out of the mode dropdown, and HEAD's "Fly
  mode" button is gone. **Its layout stays in `default.yaml`**, whole and
  still checked against the contract, so it is documented and comes back by
  deleting one line there and passing `fly_the_hand:=true`.
- **Nothing of the mode is deleted.** Its code, its `/joy` axes in the
  contract and its tests stay.

**Known consequences:** the developer's keyboard teleop still prints `m` as
the CARTESIAN/HEAD toggle; under these launches `m` in HEAD does nothing
but warn. A stack started from an older launch file would still start in
CARTESIAN, and the panel would draw its controls, since the layout is kept.

**What would overturn it:** the user wanting Fly the hand back, which is the
two switches above; a mission that needs world-fixed axes, which is the
case Fly the hand was for.

### D-042 · Printed tags name and locate the enclosure's objects
*2026-10-20. The detector and the size test sheet built and tested on
synthetic pictures and a private ROS domain; not yet run on a real camera.*

The user: "im thinking of maybe printing out some sort of scannable code
that i can place on objects in the enclosure to identify them", for a card
about each object when a student's camera finds it, and "secondarily use
qr codes to locate objects" for an assisted mode where "all the young
student needs to do is hold forward/back on the control joystick". Then:
"start implementing".

**Decided:**
- **AprilTags of the 36h11 family, not QR codes**, one family for both
  uses. A QR code carries data the station does not need (it has the
  table); a tag is 8 cells across against a QR code's 21, so it reads
  smaller and through more blur, and its four corners give a pose.
- **Found with OpenCV's `cv2.aruco`, already on the station host, in a
  Python node**, not `apriltag_ros` (C++, a new apt package).
- **A new package, `arm_vision`**: `tag_detector`, one per camera,
  publishing `arm_interfaces/TagDetections` on `/cameras/<id>/tags` for
  every picture it looks at, empty when none are in view. It knows nothing
  of missions or of what a tag is on.
- **`arm_vision/config/tags.yaml` is the only place a tag's size is
  written.** The sheet printer draws from it and the detector reads it, so
  a pose is never built on a size the paper does not have.
- **A pose only with a real calibration and a listed size.** With zeros in
  camera_info's K the node numbers and outlines tags but does not locate
  them, and says so once. The real cameras are not calibrated yet.
- **`ambiguity` in every pose**, because two poses fit a small square seen
  nearly face on: the better pose's error over the other's, above 0.3 a
  tilt not to lean on (`docs/fiducial-tags.md` s4).
- **A size test before any object is tagged**: the sheet's six tags, 15 to
  60 mm, read by the real overhead camera, says what size the objects need.

**Not decided yet**: where the scan card sits (the plan is the mission
pane), the object catalog's shape, and everything about assisted mode
beyond "the overhead camera locates, `/joy` buttons 3-5 drive it".
`docs/fiducial-tags.md` s6.

**What would overturn it:** OpenCV missing tags on the real camera that
the AprilTag library finds (the size test, then a side-by-side), or a
detection rate the station host cannot afford (6.9 ms a 1600x1200 picture,
synthetic); a need to read codes with phones, which only QR serves.

### D-043 · TURN ARM OFF switches the arm off where it is, with a warning
*2026-10-20*

The operator asked to turn off the parking that TURN ARM OFF did by itself,
and to be warned instead: "that gives me the ability to turn it off even when
it is upright". So `arm_sequence.turn_off` no longer says PARKING or waits for
the park pose. It lets go of the tool (only while the real stack runs, which
owns it), swaps the station to the mock stack, shuts the Jetson down, waits
for ping to stop and 30 s more, and cuts the plug, wherever the arm is. SHUT
DOWN asks `arm_power` the same way, so it does the same.

**The warning.** TURN ARM OFF's confirmation, after the PIN (D-032), is a
warning box now, not a question: the arm switches off where it is and does
not move to its resting position first; with its power off it goes limp, so
if it is not resting it may fall and damage itself; to rest it first, press
No, then GO TO REST POSE. From the screen arm it says SWITCH TO REAL ARM
first, because GO TO REST POSE is shown only while the real arm is
connected. SHUT DOWN's confirmation says the same whenever the arm is in its
run. While the arm switches off, its line says to keep hands clear.

**What still refuses, unchanged.** No cut while the Jetson answers ping, and
no cut of a live plug whose computer is silent (halted, hung or booting).
That second refusal was `FAILED_NOT_PARKED`; it is `FAILED_SILENT` now,
because the old name, and its words on the screen ("it did not reach its
resting position"), named a check that no longer exists.

**From the screen arm** OFF no longer connects the real stack first. That
was only so the real stack could see the arm parked; with no real stack
commanding the arm, it shuts down at once. `turn_off` lost its `from_screen`
argument.

**Not changed:** SWITCH TO SIMULATION (FLY ON THE SCREEN until the same day)
still parks the real arm first (D-028): the operator asked about turning it
off. The panel still presses PARK on PARKING, for that. **Changed
2026-10-22 by D-045:** the switch no longer parks either, and PARKING and
the panel's press on it are gone.

**Not done, and why:**
- *A third answer in the box, "rest it, then switch off".* That is the old
  behaviour one click away, which the operator asked to be rid of; GO TO
  REST POSE then TURN ARM OFF does it in two presses, a person deciding each.
- *Warning only when the arm is not at the park pose.* Only `arm_power`
  can tell, from the real stack's `/joint_states`; on the screen arm nothing
  can, and the GUI would need a new topic or a copy of the 3 degree check.
  One warning every time is always true. Worth revisiting if it gets
  clicked through out of habit.

**Not measured:** how the arm falls from anywhere but the resting pose, and
whether that harms it; the one data point is 130 degrees at the shoulder on
2026-10-01. Nor whether the servos keep holding between the Jetson's halt and
the cut (`mycobot-hardware.md` s13, "Not measured yet"): an upright arm may
sag during the 30 s wait, not only at the cut, which is why the line while it
switches off says "may go limp as it does". Nothing of this has run on the
arm.

**Open:** the physical panel's key-off (D-040) runs SHUT DOWN with no box to
warn in. What it does with an arm that is not resting is undecided.

**Would be overturned by:** an arm damaged by a fall, or one falling near a
child. Then OFF should refuse or park an arm that is not resting again,
perhaps keeping this as a grown-up's override.

### D-044 · SET HOME and GO HOME, with the rest pose, in one ARM POSES menu
*2026-10-20*

The operator: "just like how there is a go to rest pose and set rest pose
option in the 3d arm view, can we do the same with home (set home and go to
home?). with all these buttons, might need a more compact way to represnet
them (drop down????)"

- **One menu, ARM POSES**, where SET REST POSE and GO TO REST POSE were: GO
  HOME and GO TO REST POSE, a line, then SET HOME and SET REST POSE. The ARM
  VIEW's title row was full at 1007 px with the two rest buttons (rendered
  offscreen, lidar fitted, real arm on); two more would not fit. Shown while
  the real arm is connected, as the rest buttons were; GO TO REST POSE is
  greyed, not hidden, while teleop has no rest pose. A `QPushButton` with a
  `QMenu`, as the mission pane's Options is: a `QComboBox` is for picking a
  value, and these are actions.
- **GO HOME is HOME**, `/joy` button 10 through the panel, the same press as
  the controls' Go home and the gamepad's Back (invariant 4).
- **SET HOME is SET REST POSE's twin.** `/arm_teleop/set_home` (Empty, a
  request); `cartesian_teleop` takes its measured pose, checks it, saves it
  and answers on `/arm_teleop/home_result`. Behind the PIN and a yes that
  names the tool. Teleop owns it for D-035's reason: it has the model, the
  walls and the rest pose; the station has none of them.
- **Per tool, in the same file.** `home_positions_<tool>` (`home_positions`
  with nothing fitted) in `~/.config/arm_station/rest_poses.yaml`, beside the
  rest poses, through the same `park_store`, so only the real arm's stack
  can set one. A tool with no home of its own has the arm's, unlike PARK.
  Per tool because the checks below are only true of the tool they were made
  with: a home checked with the gripper says nothing about the lidar's way
  down.
- **What is checked:** the joint limits; every link inside the walls,
  because HOME is guarded (`_advance_home_plan`) and could never reach a home
  outside them from inside; and PARK's straight line from the new home into
  the rest pose in force, which runs without the guard, by SET REST POSE's
  own test (`_park_line_breach`). The shipped home passes with every shipped
  rest pose. A saved home that fails any of them at start is ignored with a
  warning, as a saved rest pose is.
- **The two SETs check each other** (until 2026-11-30, below). SET HOME checks the line into the rest
  pose in force, and SET REST POSE the line from the home in force. So moving
  both far can need an order: whichever is refused, set the other first.

**Rejected:**
- *One home for every tool.* Teleop can only check the tool fitted; a home
  set with the gripper could put the lidar's way down into the table, and
  nothing would know until PARK ran it.
- *Checking the way from the rest pose to the new home*, TURN ARM ON's move.
  The planner finds detours, so a straight-line check would refuse homes it
  can reach, and planning in the request would stall teleop's ticks. HOME
  stops and says so if it finds no way, as it always has. Tested for one new
  home (`test_set_home.py`), not searched.
- *SWITCH TO SIMULATION in the menu too.* The operator put it in the ARM
  VIEW as its own button the same day; it changes which arm is flown, not a
  pose.

**Not run on the arm.** Tests, and the header and menu rendered offscreen.

**Would be overturned by:** a fourth or fifth pose (a per-mission start
pose, say), which would want named poses rather than two fixed ones; or
operators who never find GO TO REST POSE inside a menu before TURN ARM OFF,
whose warning now says where it is.

**Changed 2026-10-22, by the operator:** "go home should also be a button
in the 3d arm view area, not in the control pane". GO HOME is now its own
button in the ARM VIEW's title row, before ARM POSES, and is no longer in
the menu or in the CONTROLS (`default.yaml`'s `always`). It still presses
HOME, `/joy` button 10 through the panel, and the gamepad's Back still does
too, with no on-screen button behind it (`ControlPanel.press`). Unlike the
menu, it is shown on either arm, once teleop has said its mode, as the
CONTROLS' Go home was. It costs the title row 93 px: 676 px with the
gripper, 895 with the lidar (`station-gui-testing.md` s4, "Lessons from
D-045 and GO HOME").

**Changed back 2026-10-29, by the operator:** "go home should be with go to
rest pose under that drop down. it does not make sense for it to get its own
button when the rest pose doesnt either". GO HOME is the first item of ARM
POSES again, before GO TO REST POSE, and its title-row button is gone. Still
not in the CONTROLS. It keeps what the button had: offered on either arm once
teleop has said its mode, the same HOME press. So ARM POSES is now shown
whenever GO HOME is offered or the real arm is connected; on the screen arm it
holds GO HOME alone, because the rest pose and the SETs are the real arm's.

**Changed 2026-11-02, by the operator:** "some controls also seem to be
missing... like set rest pose... which doesnt make snese if the sim view is
the one automatically loaded". On the screen arm ARM POSES holds all four:
GO HOME and GO TO REST POSE live, as the screen arm has the real arm's poses
now (D-035, the same day), and SET HOME and SET REST POSE greyed under a
line saying why: "Real arm only: SWITCH TO REAL ARM first", "TURN ARM ON
first" with the arm off, "it is not ready yet" while it is checked, switched
on or connected. The SETs also check for a connected arm themselves, since
`trigger()` fires a greyed item (Qt 5.15). Tested and rendered offscreen;
not yet seen from the icon.

**Changed 2026-11-30, by the operator: a home anywhere inside the walls.**
"when i raised the floor height for the real arm, all of a sudden it stopped
allowing me to set home positions. i want to be able to set a home position
anywhere". The real arm's floor went up 70 mm that day
(`enclosure_real_floor.yaml`), and the line check above went up with it:
PARK's straight line may go no lower than the lower of 10 mm over the floor
and the rest pose's own lowest corner, and a rest pose lies near the floor.
The operator's magnet rest pose (2026-11-20) has its lowest box corner at
0.079 m, and the line into it from the shipped HOME takes the magnet's box
to 0.076 m mid-way. Turning joint 1 moves nothing up or down, so every home
turned from the shipped one was refused by the same 3.0 mm. With the floor
at z 0 the line was held to 0.010 m, and cleared it by 66 mm.

The check was mostly right. Measured 2026-11-30 with the arm's visual meshes
(`scripts/park_way_survey.py`, which checks itself against link1's 0.0674 m
and KDL's tool point, and gives these numbers again),
the magnet rest pose and the real floor (0.070 m, ESTIMATED), over 300
random homes inside the walls: 71 were refused, and on 51 of those 71 lines
the arm's own shape goes under the floor (the median of the 71, 17 mm
under it). So SET HOME could not simply stop checking:

- **PARK plans its way down when the straight line would dip**
  (`cartesian_teleop._tick_park`, `_advance_park_plan`). From HOME,
  D-076's planner aimed at the rest pose: the tool up, across no lower than
  the tops of both columns, and straight down the rest pose's own column
  into it, every pose held no further outside the walls than the rest pose
  itself. A line that does not dip is still taken, the move as rehearsed.
  From 30 of the refused homes: a way over from all 30, planned in 0.0-2.7
  s, and by the meshes none lower than the rest pose itself, 14.6 mm over
  the floor. Stepped at SLOW as PARK steps it, from the shipped HOME and 14
  random homes, no tick went further out than the rest pose. The cost is
  time: from the shipped HOME, 1392 ticks (27.8 s) where the line took 725
  (14.5 s).
- **Neither SET checks the line any more.** SET HOME's and SET REST POSE's
  `PATH_TOO_LOW` are gone, with the station's words for them. "The two SETs
  check each other", above, no longer holds. A saved home the line dips
  from is used at start, where it was ignored with a warning, so a home
  saved before the floor went up is used again.
- **HOME from rest goes back up PARK's line only when PARK comes down it.**
  TURN ARM ON's way out (D-076) took the line whenever the arm started on
  it; from a rest pose the line dips into, that fell to the RRT round the
  walls. Now it is the planner's way up and over.

**Rejected:** loosening the check (by the meshes it was right 51 times of
71); checking the line against the meshes instead of the boxes, under
which at most 20 more of the 71 would keep the straight line, but which
would need the meshes in
teleop and would rest the line's safety on the floor's 0.070, which is
ESTIMATED, where the rest pose is a place the arm has been.

**Evidence:** `test_set_home.py`, `test_set_park.py`, and
`test_floor_height.py` with the magnet over the real floor; four breaks on a
copy (PARK always straight, HOME always back up the line, and each SET's
old refusal put back) were caught by 3, 1, 7 and 2 tests, the unbroken copy
first (135 passed); the arm_teleop suite: 1102 passed, 1 skipped, 4 xfailed. **Not run on the arm, nor
seen from the icon.**

**Would be overturned by:** the planned way down found too slow on the real
arm, or hitting something the low straight line would have missed (it goes
up and over).

### D-045 · SWITCH TO SIMULATION leaves the real arm where it is, with a warning and the PIN
*2026-10-22*

The operator: "when i press "switch to simulation" i dont want the arm to
either auto home or auto move to rest pose. as with turning the arm off, i
rather want a warning displayed instead, and maybe also a password (maybe
also make turning the arm off password protected if it isnt already)"

- **`arm_sequence.to_screen` no longer parks.** It says CHECKING, TO_SCREEN,
  ON_SCREEN wherever the arm is: the real stack stops, the station swaps to
  the mock stack, and the real arm stays switched on. SWITCH TO REAL ARM
  connects a fresh stack from wherever the arm is, ON_PARKED if it is
  resting and ON if not, and the panel presses nothing either way (D-028's
  rule, unchanged).
- **The warning.** After the PIN, SWITCH TO SIMULATION's confirmation is a
  warning box, as TURN ARM OFF's is (D-043): the real arm stays switched on
  where it is and does NOT move to its resting position first; if its power
  goes while it is not resting (TURN ARM OFF, SHUT DOWN or a power cut) it
  goes limp and may fall; to rest it first, press No, then GO TO REST POSE
  in ARM POSES. The line under the controls on the screen arm, and its log
  entry, say the arm was "left where it was", no longer "resting".
- **The PIN, one way only.** SWITCH TO SIMULATION asks for it. SWITCH TO
  REAL ARM does not, for TURN ARM ON's reason in D-032: since D-039 it is
  how every day reaches the real arm. TURN ARM OFF already asked for the PIN
  (D-032), so nothing changed there.
- **PARKING is gone.** Nothing said it any more: OFF stopped parking with
  D-043, and the screen arm was its last user. The state, its log line
  (REAL ARM GOING TO REST, `ARM_PARKING`), `_park`, `PARK_TIMEOUT_S` and
  the panel's PARK press on PARKING went with it. A press that moves the
  arm, waiting on a state nothing sends, would be a trap for whoever adds
  one back. GO TO REST POSE still presses PARK: a person's press.
- **Found on the way:** the log's REAL ARM SWITCHING OFF still said the arm
  "is in its resting position", untrue since D-043. It now says it is
  switching off where it is.

**Rejected:**
- *The PIN on SWITCH TO REAL ARM too.* Above. It is one line in
  `OpsView.request_screen` if wanted.
- *Warning only when the arm is not resting.* D-043's reason: only
  `arm_power` can tell, from the real stack's `/joint_states`.

**Not changed:** the tool. `to_screen` never touched it and still does not,
so a gripper or magnet holding something keeps holding it, in the air now
rather than at rest. What a magnet that is ON does while its stack is
stopped is not measured.

**Not measured:**
- **Whether an arm left standing keeps holding, unwatched, for as long as
  the screen arm is flown.** Nothing reads its joints while the station is
  on the screen arm. The bridge's shutdown sends no release (it puts refresh
  mode back and nothing else; read from the code, `mycobot_bridge.shutdown`),
  and `docs/` has no record of the arm going limp when only its stack
  stopped (searched 2026-10-22). Nobody has watched for it either, nor for
  servo heat while an outstretched arm is held for a long time.
- Nothing of this has run on the arm. Tests and fakes only.

**Would be overturned by:** an arm found sagged or fallen after a spell on
the screen arm, or an arm left standing within children's reach. Then the
switch should park again, or refuse an arm that is not resting, perhaps
keeping this as a grown-up's override.

### D-046 · The log says which device is not answering the network
*2026-10-23*

The request: when things are not working, teachers and students should be
able to tell why, including whether the arm's network is down or a device is
off or unresponsive.

- **Three devices are pinged:** the arm (only where `ARM_CONFIGURED` is
  mycobot, at `MYCOBOT_HOST`), the camera computer (`192.168.0.246`, the same
  default `camera_pi_power` uses), and the LED controller (the `host` in
  `lights.toml`). A device with no address on this machine is not pinged, so
  a mock station never says NO CONTACT.
- **One line per device,** under its own subsystem (`arm_network`,
  `camera_network`, `lights_network`): ARM CONNECTED or NO CONTACT WITH THE
  ARM, and so on. The log strip shows a line only when a device changes, as
  it does for everything else. The words are in `student_logs.yaml`.
- **A silent device is a WARN, never an ERROR,** and its words name all three
  causes (off, unplugged, cut off from the network). A ping cannot say which
  one it is, and the camera computer is switched off between sessions on
  purpose.
- **Readiness does not change.** `is_ready` still follows the controllers
  alone (D-013's rule, unchanged). A silent device never pulls the splash back.
- **Pings only, never a TCP connection.** The arm's relay takes one client
  (`mycobot-hardware.md`, "What the vendor's relay does": `listen(1)`); a probe that connected would lock the station
  out of the serial port. ICMP never reaches the relay.
- **The pinging is a thread,** every 5 s with a 1 s timeout per device, so a
  silent device cannot hold up the supervisor's tick.
- **Where it lives:** `health/reachability.py` pings; `health/assessment.py`
  decides what a reading means (the pure rule, as with every other line). The
  supervisor owns `/station/diagnostics`, so the devices go through it, not
  through a second publisher whose lines the GUI would overwrite.

**Rejected:** a second diagnostics publisher (the GUI treats each message as
the whole current state, so the two would fight); TCP probes (above); a log
file on disk for teachers to read later (not asked for; the strip is what a
child sees, and a file can be added to the same lines later).

**Known gap:** a device switched off on purpose (the camera computer between
sessions, or the arm after TURN ARM OFF) also shows NO CONTACT, next to its own
OFF line. It is true, but it is noise. Would be fixed by holding the device
line while `camera_pi_power` or `arm_power` reports OFF.

**Evidence:** on 2026-10-23, from the machine that built it, a live ping of
all three addresses read silent for each, and the station's own assessment
then showed ARM NOT RESPONDING with NO CONTACT on all three. The `arm_station`
suite passed in full: 1791 passed. Not yet run on the trailer's network; the
line's words have not been read off the station's screen.

**Would be overturned by:** teachers reading a NO CONTACT line while the device
is in fact on and working, which would mean a ping is the wrong test for that
device, or a device that answers ping and still does not work, which would mean
the check should ask the device's own service.

### D-047 · The control panel's Pi sends raw readings; the station maps them and feeds the GUI as a gamepad
*2026-10-23. Built, and flown by the user in the GUI on the screen arm; never
on the real arm. How to run it: `docs/control-panel.md` s9, "How the station
reads it".*

D-040 planned the panel before anyone knew what it would be. It turned out
to be a teammate's Raspberry Pi 1 on the cable network, reading five shift
registers and an ADC (`control-panel.md` s9). The user asked for it to fly
the screen arm in the GUI, and said two things that shaped this: the panel
gets rewired, and inputs move by accident when it does; and the knob should
be made to work now.

**Decided:**
- **The Pi sends raw readings and nothing else**: all 40 inputs in chain
  order and the three sliders in mV, a line every 20 ms over TCP (port
  9200, one client, a new one replacing the old). `scripts/panel_sender.py`,
  piped in over SSH, so nothing of ours is installed on the teammate's Pi.
  This is dumber than section 6's STATE line, which named toggles, sticks
  and buttons: **which pin is which control lives in one place, on the
  station**, `resources/gamepads/panel.yaml`'s `wiring:`, so a rewiring is
  one edit after `scripts/panel_input_check.py` says where things went.
- **The Pi debounces (20 ms) and counts the knob**, because it reads the
  chips 267-288 times a second and the station sees only 50 lines. A
  bounce caught in one line would be a second press, and the knob's
  signals change faster than lines arrive. Which bits the knob is on is
  still the station's to say: `panel_driver` sends `ENCODER a= b=` on
  every connection.
- **The arm half is `sensor_msgs/Joy` on `/station/panel/joy`**, because
  that is what the gamepad engine reads: the GUI treats the panel as a
  second layout, as D-040 said, and `panel.yaml` is that layout. A 3-way
  knob is three buttons and the speed slider's band one button per band,
  one held at a time, so moving them is a press; each knob click holds a
  button for 0.15 s. D-040's planned `PanelState` is left for the station
  half (switches 1-4, lights, displays), which this does not do.
- **Switch 5 is the panel's on/off as a position**, not a press: the engine
  learned `on_while`. It also learned to take a layout with no triggers,
  and to let the stick pushed furthest win where several feed one axis
  (all three sticks drive the joint in One joint). The F310 is unchanged.
- **The first layout follows the plan's sections 1 and 3**, with eight
  buttons for its ten jobs: Go to rest has none, and A3/A4 pick the joint
  in One joint. The user is changing the buttons (s9).

**Rejected:**
- *Section 6's STATE line*, computed on the panel: the map would live in
  the teammate's code as well as ours, and a rewiring would need both.
- *`PanelState` for the arm half now*: the engine reads Joy, so a message
  carrying the same two lists would add a package build and nothing else.
- *The teammate's way of reading* (gpiozero, sleeps between clock edges):
  17-23 reads a second, at which the knob cannot be read. RPi.GPIO with no
  sleeps read the same bits 1261 times a second.
- *ROS on the Pi*: armv6, and D-040 had already rejected it.

**Known gaps:** nothing starts the sender at boot; switch positions are not
put back when the panel comes on or the arm restarts (D-040's "the switch
wins"); Help is the big button's plain STOP, and switch 5 off stops it too;
the game controller and the panel can both be on (D-040's one-at-a-time
assumption, no mux); the Pi's address is by DHCP and its password the
factory one; the knob's direction and steps per click are guesses. Latency
from a press to the arm is not measured.

**Evidence (2026-10-23):** the input map, measured with the user (s9). The
`arm_station` suite from `src/`, private domain: 1890 passed, with
`test_panel.py` holding the wiring to s9's table pin for pin. On copies, two
switches' pins swapped, the last stick read winning, a knob click holding
the wrong way and one step counting as a click were each caught. With the
real panel and the driver on a private domain: 330 messages in 8 s (the
first at 1.46 s), the longest gap 26 ms. In the user's GUI session on the
screen arm: 38,397 lines in 12.8 minutes, none lost, and "at first glance,
it seems to be working so far". The knob, in its first session: 124 steps
net one way, 7 missed.

**Would be overturned by:** a panel that cannot be a Pi on the network
(then the driver reads what it is, and the rest stands); latency a student
can feel, once measured; the knob missing clicks a student notices (then
its signals go straight to two GPIO pins).

### D-048 · The station starts the control panel's program over SSH, until the panel boots itself
*2026-10-24. Claimed while being built; the full entry follows with the
code.*

### D-049 · The panel's lights on 595s and ULN2803s, its displays on MAX7219s, and its Pi halted by the key
*2026-10-24. Proposed, nothing built or measured: the user is wiring it.
The wiring, pin by pin: `docs/control-panel.md` s10.*

The user asked how to wire the panel's lights, its three 4-digit 7-segment
displays and its key switch, so that the arrangement can grow. The lights
are 19 known and up to 23, all sold as 12 V; the displays have no colon.
The teammate's board runs every chip on the Pi's 3.3 V, with one 74HC595
(OR1) on GPIO 17, 27 and 22 and its enable tied to ground (their diagram,
`control-panel.md` s9).

**Decided (the user's choices):**
- 74HC595s and ULN2803s for the lights, MAX7219s for the displays, a 12 V
  supply with a 5 V buck.
- The key: turned on, it wakes the panel, which starts the OptiPlex over
  Ethernet, and the GUI follows. The first turn to off shuts everything
  down, the OptiPlex included. A key left off does not hold the OptiPlex
  off (D-040's maintenance route).

**Proposed, to confirm as it is built:**
- **The output chain mirrors the input chain:** 595s chained at 3.3 V,
  each feeding a ULN2803 that sinks its lights' minus sides, their plus
  sides on +12 V. Three pairs make 24 outputs; each pair more is eight.
- **Every light on an output of its own**, so what it shows is the
  station's choice and changes without rewiring.
- **The 595s' enable on GPIO 18 with a 10 kOhm pull-up**, not on ground,
  so nothing lights before the program has latched a known pattern.
- **One MAX7219 per display**, chained, on the SPI pins (GPIO 10, 11, 8)
  through a 74AHCT125 at 5 V.
- **The Pi halts while the key is off, and the key on GPIO 3 wakes it.**
  The ADC moves to GPIO 20 and 21, a software I2C bus.
- **Two supplies, 12 V and 5 V;** the logic's 3.3 V stays the Pi's own. A
  master switch cuts the 12 V, used once the panel is dark.
- **Wake-on-LAN starts the OptiPlex**, which shuts itself down when the
  key's line says off.
- **One ground point**, the light and display current on their own wires.

**Rejected:**
- *Lights straight off the 595s* (the teammate's early tests): 70 mA for
  the whole chip (datasheet).
- *A 74HC595 as the displays' level shifter*: at 5 V an HC chip needs
  3.5 V for a high, as the MAX7219 does; at 3.3 V it puts out 3.3 V; and as
  a shift register, every edge the MAX7219 needs would be a full write.
- *The MAX7219s straight on the Pi's 3.3 V*: outside their specification
  (3.5 V for a high, datasheet); the failure is wrong digits that come and
  go.
- *A spare ULN2803 as an inverting shifter, pull-ups to 5 V*: kept as a
  stopgap. Its low may sit near the MAX7219's 0.8 V limit (ESTIMATED, not
  measured).
- *Two MAX7219s for the 12 digits*: one per display puts each on its own
  board, with its own brightness.
- *The user's 3.3 V buck, switched by the key onto the wake pin*: a halted
  Pi wakes on GPIO 3 pulled to ground, and the pin already sits at 3.3 V;
  GPIO 3 was the ADC's I2C clock; and a second 3.3 V source on the Pi's
  pins can feed a Pi that is off.
- *The Pi always on, the key on a spare input* (this entry's first draft,
  the same day): every cut of the 12 V, unplugged or at night, would hit a
  running Pi and its SD card. A read-only card would cure that, and would
  also wipe the teammate's edits at every reboot.
- *A pulse circuit to keep the ADC on GPIO 3*: more parts than moving two
  wires.
- *The key cutting the Pi's power*: nothing would be left to shut the
  OptiPlex down (`control-panel.md` s6, question 1).
- *The Pi shutting the OptiPlex down over SSH*: the OptiPlex already reads
  the key 50 times a second and knows when SHUT DOWN has finished, with no
  login from the Pi.
- *A relay on the OptiPlex's power button*: kept as the fallback if
  Wake-on-LAN fails.

**Known gaps:** nothing is built. No program drives the lights or the
displays, and none starts at the Pi's boot, which needs the teammate's OK
(D-048). The teammate's LED tests do not drive GPIO 18. Every light has
two terminals of its own and there are no LED strips (the user, in
`control-panel-pcb.md`); whether the big button, Forward and Backward are
lit is open. The Pi's
3.3 V while halted, waking on GPIO 3, the halted Pi's draw and the Pi 1's
boot time are not measured; Wake-on-LAN on this OptiPlex is untried.

**Would be overturned by:** the Pi's 3.3 V dropping while halted, or GPIO 3
not waking it (then the Pi stays on, and its card needs protecting); the
Pi 1's boot making the key's start too slow; Wake-on-LAN failing after a
power cut (then the relay); the sliders moving with the lights in the
ground check (then the grounds are redone, not the plan).

### D-050 · Block coding: TurboWarp's blocks reach a localhost bridge, which feeds the GUI as a gamepad
*2026-10-28. Built and installed; run end to end on the mock stack
offscreen, with a Python client standing in for TurboWarp; then flown by
the user in TurboWarp, the extension loaded by hand. Amended the same
evening: the arm in 3D on the stage and a starter project, run in a real
TurboWarp with no window, not yet seen by a person. Never on the
real arm, which it refuses. `docs/block-coding.md` s9.*

The robotics team asked for block coding to drive the arm, for students
and perhaps for the team itself (the user: plan for both). The user's
rules: nothing that needs the internet; not necessarily our own window;
one more input that ends on `/joy`; the screen arm only to start.

**Decided:**
- **TurboWarp Desktop is the editor**, an offline Scratch 3, with our
  extension (`resources/blocks/arm_blocks.js`) loaded unsandboxed. Its
  `fetch` and WebSocket reach `127.0.0.1` and its stop sign reaches the
  extension, measured before anything was built (`block-coding.md` s6).
- **`block_bridge` is a localhost WebSocket server** (`localhost:8000`,
  TurboWarp's Origin `tw-editor://.` only; 9300 until the amendment). The station's "no server" rule
  was about the GUI, which this leaves alone. WebSocket rather than HTTP,
  so a closed or crashed TurboWarp is noticed (a clean close at once, a
  hung one by the 1 s ping).
- **A program is a third gamepad layout**, `/station/code/joy` through
  `resources/gamepads/code.yaml`, as D-027 and D-047 did: the CONTROLS stay
  the one `/joy` publisher, and STOP, the walls, the speed row and the
  locks apply with no new code.
- **Blocks wait, and say why they fail.** A command block returns when
  the arm has finished; a move is measured from TF, not timed. One that
  cannot finish ends with a sentence and stops the program.
- **Moves are along the room's axes** (base_link), not Point the head's
  Move axes, which follow the gripper. The runner reads teleop's
  `control_frame` from TF and holds the mix of axes that goes that way.
- **BLOCK CODE in the ARM VIEW is the only way in**, latched on
  `/station/code/enabled`, and it switches on only on the screen arm, and
  off when the station leaves it. It never switches the station to the
  simulation itself: SWITCH TO SIMULATION keeps its PIN (D-045).
- **Amended 2026-10-28 (the user: the stage "seems kinda purposeless",
  and a project that needs no loading by hand): the stage shows the arm,
  and TurboWarp opens on a starter project.** The bridge sends the arm's
  TF chain, jaws, tool and walls; the extension draws them on the stage
  from the ARM VIEW's viewpoint. The bridge also serves the blocks at
  `http://localhost:8000/arm_blocks.js`, which TurboWarp loads unprompted
  and unsandboxed (`block-coding.md` s9.6), and the starter project,
  written over at each start in `~/.cache`, names that address. Saved
  projects keep the address, not a copy of the blocks.
- **Amended again 2026-10-28 (the user: "just a 2d arm"): the stage draws
  RViz's own models in 3D**, with three.js 0.147.0 kept in the package
  (MIT) and served by the bridge with the models, placed by TF from the
  robot description, so it follows the TOOL like RViz. The stick picture
  stays as the fallback. Chosen over a sim camera's picture (the twin
  runs only while the cameras window shows SIMULATION and costs over a
  core) and over moving TurboWarp's window into a station pane (not
  ruled out; the user's to ask for).
- **Amended again 2026-10-28 (the user: "flesh out the things you can do
  ... with some of our simulated missions in gazebo"): blocks for the
  missions' simulation scenes**, plus moves to a point, down until it
  stops, pointing the gripper, the speed row, and the station's voice.
  The twin's `twin_scene` now says how its scene stands
  (`arm_interfaces/SceneState` on `/station/sim_scene/state`) and takes a
  reset; the bridge turns "move above the red block" into a point from it.
  Pointing and speed press the CONTROLS' own buttons, so the panel shows
  what a program did, and the speed a program sets is the station's.
  *Rejected:* the bridge working out the scene itself from the scene file
  (the blocks move by the twin's rules, and only the twin knows where);
  a speed as a stick level (measured to do almost nothing,
  `block-coding.md` s9.5); light blocks (they would fight the mission's
  lighting, D-030).
- **Amended again 2026-10-29 (the user: lighting, background, a flashlight,
  spawning things, altering the missions' scenes): the simulation's world
  from block code.** `twin_scene` takes `arm_interfaces/SimEdit`; edits
  change the playing scene, so "put the blocks back" keeps them and "start
  the scene over" reads the file. The twin's world is lit for it: almost
  no ambient light and a fill light, because Gazebo cannot change its
  ambient light while running (measured, `block-coding.md` s9.3 fifth
  round). Backgrounds are the missions' own skies and grounds; a scene
  file may start at `light: night`. *Rejected:* the room's real LED strips
  (D-030 owns them); a scene's ambient changed by restarting the twin
  (seconds of blank cameras for a light switch).

**Rejected:**
- *Blockly in the GUI*: we would build the editor TurboWarp already is,
  inside a browser engine in the Qt app.
- *Scratch Desktop*: no Linux build and no custom extensions. *Snap!*:
  needs a browser open; kept as the fallback.
- *The bridge publishing `/joy`*: a second publisher fights the panel
  (D-027).
- *Moves along the Move axes as teleop has them*: "up" was not up
  (`block-coding.md` s9.5).
- *HTTP only*: cannot tell that TurboWarp went away mid-move.
- *The blocks saved inside the project* (a `data:` URL, as Files makes):
  a prompt on every open, and each saved project keeps its own old blocks.
- *The ARM VIEW's own picture on the stage* (RViz frames, or the screen
  arm's camera): a picture stream for a drawing the extension makes from
  a few points.

**Known gaps:** the picture and the starter project seen only in a
TurboWarp with no window; no lights,
sound or enclosure blocks; one program at a time; the real arm is refused
and its distances are not measured; the title row's room for the button
was measured offscreen only.

**Evidence (2026-10-28):** `block-coding.md` s6.1 and s6.2 (TurboWarp
1.17.0 on the OptiPlex) and s9.3: on the mock stack, moves of 1-10 cm
ended within 0.6 mm of the target along the room axis, off-axis at most
0.5 mm; the stop sign ended a move with "Stopped.", and after a
disconnect the tool went 0.9 mm further; every refusal answered with its
sentence. `arm_station` suite: 2000 passed.

**Would be overturned by:** TurboWarp refusing the extension unsandboxed,
or a future TurboWarp blocking localhost (then Snap!, or a step editor in
the GUI); a TurboWarp without the `localhost:8000` rule (then the starter
project asks once per open, still no file to find); the real arm's lag making measured moves useless (then timed or
joint moves); the team wanting a Python view (then a second front end on
the same bridge).

**Amended 2026-10-29 (the operator):** BLOCK CODE, pressed while the real
arm is connected, switches to the simulation itself, through SWITCH TO
SIMULATION's own PIN and warning (D-045 unchanged), and comes on once
arm_power says ON_SCREEN; coming on, it turns the cameras window to
SIMULATION. It used to say "Press SWITCH TO SIMULATION first". Moves and
places count the floor grid's 5 cm squares, not cm; the blocks come in
five coloured groups (Arm, Gripper, Things, World, Mission), each its own
extension from the one file with an address of its own. `block-coding.md`
s9, tenth round. **Would be overturned by:** a teacher wanting BLOCK CODE
never to move the station off the real arm (then the old refusal).

**Amended 2026-10-30 (the operator):** while BLOCK CODE is on, the twin
starts its scenes with the numbered grid on and the walls not drawn;
teleop's invisible walls stay on, as "move down until the arm stops" needs
the floor's. `block-coding.md` s9, twelfth round. **Would be overturned
by:** missions whose walls are part of the task (then a scene-file key to
keep them).

### D-051 · SHUT DOWN is never greyed out: wait for what is busy, or force it off
*2026-10-29*

The operator: "pressing shutdown when it is blocking should open a dialog
that explains what is going on and gives the option to either way for the
processes to finish, or force shutdown, which maybe requires the password if
pressed".

**What greyed it out:** `StationShutdown.can_start` refused while any power
node (arm, camera Pi, lights) was in a busy state or had not reported yet,
because `arm_power` and `camera_pi_power` ignore a request that arrives
while they run one. The icon switches the arm and the camera Pi on as it
opens (D-026), so SHUT DOWN was grey for about the first two minutes of
every session; when something hung, until that node's own timeouts ran
out; and for good if a node died before its first report, leaving its
state UNKNOWN.

- **Never greyed.** Pressed with nothing busy, it is as before: the PIN,
  the Yes/No, the run. Pressed with something busy, a box first says what
  each busy one is doing, in plain words (`shell.BUSY_WORDS`), and offers
  three buttons: WAIT, THEN SHUT DOWN, FORCE SHUT DOWN and Cancel (the
  default). Then the PIN either way, which SHUT DOWN has asked for since
  D-032, then its own confirmation.
- **WAIT holds, it does not refuse.** A plain run asks each device in turn
  as before; a device whose node is busy when its turn comes is HOLDING,
  shown as "Waiting for it to finish first" plus the node's own words, and
  is asked the moment its node reports anything not busy. One that finishes
  OFF is skipped. A hold waits as long as a switching device may
  (`LIMIT_S`), the node's own worst case. A plain run's first failure still
  stops it.
- **FORCE asks each node for a forced off**, on new volatile topics
  `/station/arm/force_off` and `/station/camera_pi/force_off`
  (`std_msgs/Empty`). The node interrupts what it is running at its next
  wait (`Stopped`, as when it quits) and runs `force_off`: the plug is read;
  a computer that answers is still asked to halt (the ssh has 30 s), with
  30 s to go quiet and the usual 30 s settle, after the magnet lets go:
  90 s at most. Then the plug is cut
  whether it halted or not. A silent computer on a live plug, booting or
  hung, is cut at once: the case plain off refuses as `FAILED_SILENT`
  (D-024's rule, overridden here on purpose, behind the PIN and a warning).
  Never cut: a plug that cannot be read, or one that is off while the
  computer answers. The arm's stack is left alone: the station closes after
  and that stops it. The lights have no forced off: their node takes a
  request whenever it comes.
- **A forced run goes on past a failure**, so as much as can be is off, and
  each device has a limit above its node's worst case (`FORCE_LIMIT_S`:
  600, 480 and 360 s, held by `test_station_shutdown.py`), including the
  one blocking call a node may have to finish before it notices the
  interrupt: a stack swap (180 s) or a plug switch's three `chip-tool`
  tries. It closes the station only if everything went off; otherwise its
  page says what did not, with BACK TO THE STATION and CLOSE ANYWAY.
- **The page offers it too.** While a plain run waits or switches, and
  after its failure, the shutdown page shows FORCE SHUT DOWN (the PIN and
  the force warning again), which forces what is not yet off. While a
  forced run runs, CLOSE ANYWAY, so nothing can trap the operator on the
  page.

**Rejected:**
- *Forcing without the PIN.* The operator suggested it "maybe" needs it,
  and SHUT DOWN already asks for it on every press; a force is the harsher
  of the two.
- *Cutting every plug at once, with no halt.* A computer cut while it
  writes can corrupt its card, and the halt costs 90 s at most.
- *Killing the blocking call the node is in.* Killing `arm_stack.sh`
  mid-swap or `chip-tool` mid-command could leave a plug or the stack half
  done; waiting for it costs at most about three minutes (the swap's 180 s
  timeout), inside the limit.

**Not run on the hardware.** Tests (the run, the page, both `force_off`
sequences against the fake arm and Pi, and both nodes' real request loops
interrupted mid-boot without ROS) and an offscreen render of the box and
the page. Negative controls on a copy: each of an interrupt taken as
quitting, a forced run stopping at a failure, no hold, and no halt before
the cut failed the tests aimed at it.

**Would be overturned by:** a forced off that damages a card in practice
(then a longer halt wait, or no force for the camera Pi); or operators
reaching for FORCE when WAIT would have done (then FORCE only on the page,
after a wait has run a while).

### D-052 · Printed tags on the camera tiles: outlined, and a green one is a button that opens its card
*2026-10-29*

The operator, after the overhead camera's size test and calibration: "can we
incorporate into gui now?", on their plan (`fiducial-tags.md` s9): the
camera tiles outline each tag they see, yellow while too far or moving,
green when it can be scanned, each green box its own button labelled with
its name, and a scan opens that object's card.

- **The station starts the detectors.** `run_station.sh` starts one
  `tag_detector` per `usb` or `net` camera in the `cameras` group of
  `cameras.yaml`, and `kill_sim.sh` reaps them by name. Not the simulation
  views: nothing in the sims carries a tag yet.
- **The tiles draw what `/cameras/<id>/tags` says**, on the scaled picture
  after the flip, and stop drawing 1 s after the detector's last word.
- **Green is seen 3 times in roughly one spot** (`cameras/tags.py`,
  `ScanJudge`; the operator, the same evening, replacing "70 px across and
  still for half a second"): a camera swept past does not light one, and
  a decoded number is right at any size. Roughly one spot is a speed,
  sighting to sighting, so a slow drift stays green. The tile writes the
  distance beside the name, from a calibrated camera.
- **A tag stays on screen 1 s after it was last seen**, dashed, where it
  was, and stays green and tappable (an afterimage, the operator's idea).
  Added the same day: held in the hand close to the overhead camera, the
  cube's tag was found in only 29-86% of pictures, and the first rule,
  which forgot a tag after about 0.3 s, kept dropping it.
- **A scan is a tap on a green box**, `CamerasPanel.scan()` the plain method
  behind it. The card is **a window of its own over the cameras**
  (`ui/object_card.py`; the operator's choice, the same evening: at first it
  was a strip above the camera grid): the name, what kind of thing it is, a
  picture, the facts, which camera found it and how far, and LISTEN.
- **Teachers make the objects in the station**: OBJECTS AND TAGS, in the
  mission list's OPTIONS, behind the PIN (`ui/objects_editor.py`), stored
  like missions under `$ARM_STATION_DATA/objects/` (`objects/store.py`).
  It picks the tag number (1-499; trashed numbers are not reused, as their
  paper may still be about, until none are left: then the oldest deleted
  one is offered, with a warning to bin its old prints). SAVE TAG AS...
  writes its PDF, from arm_vision's own sheet, where the teacher chooses:
  the station host has no printer (the operator).
- **An optional 3D model** per object, STL or OBJ from a CAD program, with
  its units, its size and the face the tag is on, kept for assisted mode
  (the operator: "so that the software knows the dimensions of the object
  that it has scanned"). Not STEP: no geometry kernel here.
- **A tag's real size comes from the measured 100 mm bar** on its page (the
  operator's choice): the teacher types it, and `size_mm` is the drawn size
  times that over 100. 80 to 120 mm is believed; anything else asks for a
  reprint at actual size. `tag_detector` reads the objects' sizes and picks
  up a new one within a report period, without a restart.

**Rejected:** a card in the mission pane for now (s6's idea), because the
mission pane is shut on the welcome page and a tap has to answer where the
child is looking; trusting the printer's scale, or typing the black
square's width (the bar is longer, so a millimetre's error is a smaller
share of it); scanning any tag in view (a camera waved
round the room would "discover" everything, s6); the detector inside the
GUI (it is a node with its own topic, so missions and assisted mode can use
the same findings).

**Would be overturned by:** green coming too late or too early on the arm
camera (then `READY_SIGHTINGS` or `STILL_FRACTION`); the station host short of CPU
with three detectors (one is 29% of a core; then a lower `max_rate_hz`, or
detectors only for the cameras on screen); cards wanted in the mission pane
once missions use scans.

### D-053 · Assisted mode: one object-pose topic, fed by the sim's truth first and the tags later
*2026-10-29*

The operator: "we should prob do assisted in sim first to test and then
move to arm". `docs/assisted-mode.md`.

- **One topic, `/objects`** (`arm_interfaces/SceneObjects`, base_link, the
  whole list each time): every object the arm may pick up, or put
  something on, with its box, shape or mesh, whether held, when seen and
  how far off it may be. Filled by the twin's truth on the screen arm
  (`arm_gazebo/scripts/sim_objects.py`, from `SceneState`) and, later, by
  the cameras' tags on the real arm. **The planner reads only this**, so it
  is written and tried with no camera error, and the move to the real arm
  changes the feeder, not the planner.
- **Its own node**, not more of `twin_scene.py`: the two change apart.
- **Drawn in the ARM VIEW** by the station's bridge, as the stars are
  (`ros/object_markers.py`): each message replaces the drawing, 2 s of
  silence clears it.
- **The motion is teleop's** (stage 1, 2026-10-29): a new ASSIST mode in
  `cartesian_teleop`, so the arm still has one commander and every step
  goes through its guard. The station sends the plan; `/joy` 3 and 4,
  reserved for this, go in and confirm; 20 and 21 are new, for previous and
  next. The operator's design, and what was filled in: `assisted-mode.md`
  s3.

**Rejected:** reading `SceneState` in the planner (it is the twin's, and the
real arm has no twin to say it); one topic per object (a list says what is
gone by leaving it out).

**Would be overturned by:** a feeder that cannot know a whole list at once
(then per-object updates with an expiry); objects that are not boxes in any
useful sense (then a grasp point in the message, not only a box).

**Amended 2026-10-30, after the operator's first flights**
(`assisted-mode.md` s11): the station offers only GO TO; picking up and
putting down are the child's, by hand ("maybe just traveling close enough
to switch to manual control to pick them up is fine"), after the jaws
pushed the twin's blocks on every PICK UP. A GO TO the arm cannot point
straight down over is gone to tilted, from nearer the base. ASSIST is
Follow a path in the mode list, and PATH's EXIT PATH ends it. Teleop keeps
PICK UP and PUT DOWN, unoffered. **Would be overturned by:** a grasp that
holds up in the twin and on the real arm (then offer PICK UP again).

### D-054 · Lidar scanning: Manual, Semi-auto and Automatic; a simulated lidar in the twin; a LIDAR side in the cameras window
*2026-10-31*

The user: "in order for the lidar to get good readings, it seems that you
need to move slightly, and then stop ... is there some way we could have a
manual, semi-automatic, and automatic control mode for this scanning
routine (that only applies to lidar)"; "maybe the arm moves itself
relatively upright and then swivels joint 5 around so that the lidar scans
the whole room"; a simulated lidar "that can generate a simulated point
cloud from the simulated environment"; and views "like the corner and
overhead views, but are dark until filled with the point cloud ... (and a
reset button maybe)". `docs/lidar.md` s12.

- **Three scanning modes, one rule for what is kept.** Manual (the operator
  stops), Semi-auto (D-031's Step & scan: the station cuts a held push into
  0.4 s moves and 1.0 s holds) and Automatic (the arm scans the room by
  itself), three ticks in a LIDAR menu beside TOOL, shown only with the
  lidar, remembered in `~/.config/arm_station/lidar_scan_mode`. The ARM
  VIEW's CLEAR SCAN button moved into the same menu, as Clear scan: a
  dropdown, SCAN THE ROOM and CLEAR SCAN side by side made the title row
  need 775 px where it needed 605 before (measured offscreen, SWITCH TO
  SIMULATION not showing; `lidar.md` s12). In all three
  `cloud_builder`
  keeps only scans taken still. **Superseded:** D-031's unticked box, under
  which every scan with a fresh pose was kept; `/station/lidar/step_mode` is
  retired, and an old on or off is read once as Semi-auto or Manual.
- **Automatic is teleop's, a mode called SCAN**, entered by `/joy` button
  22 (`lidar_scan`) from SCAN THE ROOM, as HOME and PARK are: one commander,
  every step through its guard. HOME's planner takes the arm to joints 2-4
  at +30, -60, +30 deg, where joint 5's axis is vertical and the lidar's
  slice stands on edge (the operator's idea, checked by FK), then joint 5
  goes -120 to +120 deg by 4, settling and holding 1 s at each stop, and
  back to 0. Every stop is checked against the body guard before anything
  moves. Joint 1 stays put. Joint 6 stayed put too until 2026-12-04;
  **amended 2026-12-04**: where the self check holds a stop (the camera
  plate on the flange), SCAN turns joint 6 to the nearest angle, by 5 deg,
  where every stop clears, and back after the sweep, and every press is
  answered on `/arm_teleop/scan_result` (`lidar.md` s22). Straight up was
  rejected: the lidar's body goes 9 mm through `body_bounds`' ceiling.
- **The simulated lidar is a Gazebo `gpu_lidar` on `lidar_link`**, in any
  Gazebo description with the lidar mount, so the twin carries it. It
  publishes `/lidar/sim/scan`, never `/lidar/scan`: the twin shares the
  station's graph with the real lidar. The screen arm's stack reads it
  (`lidar_views` driver `sim`, chosen in `robot.launch.xml` from
  `real_arm`); the real arm's reads the real one. Before this the screen
  arm ran the real lidar and placed its scans at the screen arm's pose.
  **The twin then runs whenever the lidar is fitted and the screen arm
  flown**, whichever side the cameras window shows.
- **A LIDAR side in the cameras window**, a third registry group, `lidar`:
  `arm_lidar`'s `cloud_views` draws `/lidar/cloud` from each SIMULATION
  view's place and lens, read from the same description, dark with "Nothing
  scanned yet" until scans arrive, plus the live slice in green and the
  lidar as a yellow dot. The slice view's tile moved there from CAMERAS.
  Offered while `/lidar/cloud` has a publisher; its own CLEAR SCAN asks on
  `/station/lidar/clear`, as the ARM VIEW's does.

**Rejected:** a separate node publishing `/joy` for the sweep (a second
`/joy` writer, invariant 4); turning joint 1 instead of joint 5 (the same
sweep, swinging the whole arm); a Python ray-caster against the scene's
boxes instead of Gazebo (the scenes' meshes, and the arm itself, would be
missing from what the twin's views show); RViz in a tile for the views
(D-019, D-029: tiles take frames).

**Would be overturned by:** scans taken moving being trusted (then Manual
may keep them again, `still_only` false); the real lidar mount (its
geometry decides the scan pose, and the sweep needs a watched run on the
arm, which it has not had); the twin's load with the lidar (a quarter core
idle, D-019) slowing the screen arm.

### D-055 · A POWER SWITCHES icon: the plugs read and switched from a window of their own, without the station
*2026-10-31. Built and installed, with its icon on the station host's desktop.
The installed window read all three real plugs; nothing has been switched
through it yet.*

The user: "can we add a home screen icon or something that launches
separately from the gui that we can launch to see the status of the wifi
smart plug's on state and turn them off (and on i guess) remotely -- in the
case that we force quit the gui and want an easy way to turn off the plugs
without hunting them down and clicking their buttons manually".

- **Its own icon, process and window, and no ROS graph.**
  `scripts/run_power_switches.sh` runs the `power_switches` entry point
  (`power/switches_app.py`); what it does is `power/switches.py`, with no Qt
  and no ROS. It has to work with the station force-quit, because that is
  the case it is for: `run_station.sh`'s cleanup stops the power nodes with
  everything else, and the arm, the camera Pi and the lights stay on.
- **So it switches the plugs itself.** That is not an exception to
  invariant 5: the station's GUI still touches no hardware. This is a
  separate program whose only job is the plugs, as `camera_pi_power`'s is.
  It goes through the same `MatterPlug` and the same chip-tool lock, so it
  never runs chip-tool beside a station that is still up.
- **SHUT DOWN's rules, unchanged, because they protect the machines.** A
  computer that answers is shut down over SSH first, and its plug cut only
  once it has gone quiet and stayed quiet for the 30 s settle. A refused or
  unfinished shutdown cuts nothing. An unreadable plug is not switched, nor
  one that reads OFF while its computer answers. The arm's computer silent
  on a live plug is left (D-024's FAILED_SILENT); the camera Pi's is cut
  (D-023, as `shut_down` does). The arm is switched off where it stands,
  with the station's own warning (D-043).
- **Three ways to switch off.** TURN OFF, per plug, asks first for the arm
  and the cameras, not for the lights. CUT POWER NOW is D-051's forced off,
  offered only after a refusal: one more request to shut down, then the
  plug. TURN EVERYTHING OFF is the arm, then the cameras, then the lights,
  stopping at the first that fails, as SHUT DOWN does (D-025), so the
  lights stay on while someone sorts it out.
- **TURN ON is the plug on, nothing more.** The computers start by
  themselves, and the station's next opening finds them on (the arm goes
  ON_SCREEN, D-039).
- **The plugs are read when the window opens, after each switch, and on
  READ THE PLUGS AGAIN, never on a timer.** Every read holds the shared
  lock for 2.3 s. The display reads once (`MatterPlug.is_on(tries=1)`), so
  a busy plug costs it one run; every off reads with all four tries, as
  the sequences do. The computers are pinged every 3 s, which touches no
  plug.
- **It says when the station is still running**, found by process name
  (`station`, `arm_power`, `camera_pi_power`, `lights`), and still switches
  when asked.
- **`Terminal=false`, unlike the station's icon.** Closing a terminal hangs
  up what runs in it, and this may be halfway through shutting a computer
  down. A failure to start is shown in a box; the log is appended to
  `$TMPDIR/arm_station_power_switches.log`, never emptied by the next
  click. One window at a time (a lock file).

**Rejected:** a window that sends requests to the power nodes (they are
gone after a force-quit, the case this is for); a way into the station's
own GUI (the station is what has stopped answering); cutting every plug at
once, as pressing the plugs' own buttons does (a computer cut while it
writes can damage its card: `remote-power.md` s15, the interrupted dpkg);
reading the plugs every few seconds (it would hold the lock the station's
sequences need, and the plugs have refused reads as "busy" for over half a
minute, 2026-10-13).

**Would be overturned by:** a part of the station that outlives a
force-quit and owns the plugs (then this window would ask it instead).

### D-056 · A flashlight on the arm: its own ESP32 and driver, a brightness slider in CONTROLS, and the twin's spotlight following it
*2026-11-02. Built and tested against a fake board, and the installed driver
run end to end against it; the wiring lit the real flashlight from a test
sketch. Not yet: the firmware on the board, the real light from the station,
the twin's spotlight dimming in a running Gazebo. `docs/flashlight.md` is the
working record.*

The user: "i think there is gonna be a slider on the control panel that
controls flashlight brightness -- keep that in mind. for now, can you add a
slider in the gui that controls the flashlight brightness, as well as the
usual log that says whether the flashlight is connected/online or not".
The flashlight is a cheap one, its LED dimmed through a 2N3904 by an ESP32
(the magnet's board, D-037), for a mount that "will be a part of the camera
mount. more details to come".

**Decided:**
- **Its own firmware, relay and driver, not the magnet's.** The user: "dont
  count on this board being used for the magnet later -- my group member
  might be using another baord for magnet later. we will deal with that
  later." `firmware/flashlight/`, `arm_hardware`'s `flashlight_relay.py`
  and `flashlight_driver`, the same shape as the magnet's and reusing its
  link and ssh command.
- **Where the board is, a setting per machine.** The user: "i think plugged
  into jetson, but i could be wrong." `~/.config/arm_station/flashlight.toml`
  says `board = "local"` or `"jetson"`; without it nothing starts.
- **Not tied to the TOOL.** Its mount is not in the GUI yet; it runs
  whatever is on the flange.
- **A slider in the CONTROLS panel**, under the sticks in every mode (the
  user's pick of three places). **It holds its level and is not on /joy**:
  the sticks centre because a stick left pushed moves the arm, and a light
  moves nothing. So it publishes `/station/flashlight/level` itself,
  latched. Invariant 4 (the /joy rule) is about driving the arm; this is
  not that.
- **The physical panel's slider will move the on-screen one**, through
  `ControlPanel.flashlight.set_level`, the panel feeding the GUI as it does
  for everything else (D-047). Which slider is not decided.
- **The log**: FLASHLIGHT CONNECTED and NO CONTACT WITH THE FLASHLIGHT, once
  per change, from the driver's ONLINE / OFFLINE, which is only ever what
  the ESP32 answered or failed to.
- **The level is kept and sent again** after a lost link or a restart, where
  the magnet drops a command: a light coming back where its slider is
  surprises nobody. Chosen by the session.
- **The light goes out when the station closes**, by the relay going dark
  however it ends. Chosen by the session.
- **The screen arm's spotlight follows the slider too** (the user: yes).
  Block code's on/off shares it, whichever came last winning; a new mission
  gives it back to the slider.

**Rejected:**
- A `/joy` axis: every input there is read as a level the source re-sends,
  and the panel releases its axes on every relayout, fold and hide, which
  would put the light out each time.
- One firmware for the magnet and the flashlight on this board: the user
  expects the magnet to move to another board.

**Known consequence:** two CP210x boards on one machine need `device` named
by path (their by-id names are the same), and Magnet as the TOOL with this
board in `flashlight.toml` would have two relays on one port.

**Amended 2026-11-02, the same day (the user):** "the real flashlight should
only be controlled when controlling the real arm (but the sim flashlight
should be controlled in both scenarios - real and sim)". The slider's own
level still goes to the twin's spotlight always; the GUI publishes a second,
`/station/flashlight/real_level`, which is the slider's while arm_power says
`ON` or `ON_PARKED` and 0 otherwise, and the driver follows only that. The
slider says "on the screen only" while the screen arm is flown. Decided in
the GUI, not the driver, because the GUI already knows which arm is flown
(the ARM POSES menu reads the same report) and the driver need not.

**Would be overturned by:** the physical panel wanting the flashlight on a
button rather than a slider; the camera mount (or the magnet's new board)
taking the flashlight's ESP32 for something else; Gazebo's `light_config`
not finding a light inside a model, which would mean dimming the twin's
spotlight by putting it up again.

### D-057 · Block code changes the tool on the arm on the screen, never the real arm's
*2026-11-02. Built and tested in pieces (unit tests; the twin's magnet in a
private Gazebo; the blocks in a headless TurboWarp); not yet run end to end
on the station. `docs/block-coding.md` s9.1 and s9.4.*

The user asked why block code could not change the gripper, and on hearing
why the TOOL dropdown was not for programs, asked for a tool the screen arm
alone would carry. Chosen by the session, each overturnable:

- **Two tools, not one.** The TOOL dropdown is the operator's word for what
  is bolted to the real arm (D-031), behind the PIN (D-032), and one saved
  setting feeds both arms. A program changing it would leave the station
  believing in a magnet on an arm holding a gripper. So arm_power keeps a
  **screen tool**: started with the mock stack only (`ARM_END_EFFECTOR` in
  that one swap's environment), never saved, never the real stack's.
  `/station/arm/tool` says the tool flown, so the twin, the lidar controls
  and the stage follow it; the new `/station/arm/fitted_tool` says the real
  arm's, and the dropdown shows that, with a tooltip naming both while
  they differ. No PIN: nothing a program does reaches the real arm.
- **It lasts as long as BLOCK CODE.** arm_power honours
  `/station/arm/screen_tool_request` only on the screen arm with
  `/station/code/enabled` true, and puts the fitted tool back when BLOCK
  CODE goes off (or at its next idle check, if busy then). Any other
  request - power, SWITCH, a TOOL change, SHUT DOWN's force - and the
  station leaving the screen arm drop it first. Not at each program's end:
  every change restarts the arm's controls.
- **The gripper, the magnet or nothing.** Not the lidar: its scan modes,
  slice view and cloud are a grown-up's setup, not a program's.
- **BLOCK CODE stays on through the change.** arm_power says CHANGING_TOOL,
  which switched block code off as "leaving the screen" before; a change
  begun on the screen arm ends there (`change_tool(screen=True)`), so
  `ui/block_code.py` waits it out, letting nothing drive meanwhile. A failed
  change switches it off.
- **The twin's magnet picks blocks up** (`sim_scenes.py`, D-038's rules):
  on, it takes the nearest block whose top its face is over, up to 20 mm
  above or in the block's upper half, face turned down within 60 degrees,
  and lifts it against the face; off, the block falls. `twin_scene` reads
  `/magnet/state`, the stand-in driver's echo on the screen arm. Nothing
  heard counts as off.
- **The magnet's blocks are the gripper's controls.** "turn the magnet on"
  pushes the gripper axis to close, as `magnet_teleop` reads it (D-037),
  and waits for `/magnet/state`; "[open/close] the gripper" does the same
  with the magnet fitted. "move down until the arm stops" with the magnet
  on also stops as it catches something.
- **Where no arm_power runs**, nothing can restart the stack with a tool.
  Without the real arm configured (the demo laptop, a development machine)
  "use the" says at once that the station cannot change the tool; with the
  arm configured but no plug, it waits 10 s for arm_power and says the
  station did not change it.

**Rejected:** the TOOL dropdown from block code (the reasons above); a
reset at each program's end (a restart per run); the lidar (above).

**Known consequences:** the twin restarts when the tool changes (D-038),
4-20 s, and builds the mission's scene from its file again, so what a
program added before "use the" is gone; the block says so. The magnet takes
any block, rock or astronaut alike. The real arm's own magnet is untouched
by any of this: on the screen arm its driver is the stand-in.

**What would overturn it:** the operator wanting programs on the real arm
(D-050 s8), which would need the PIN back on a tool change; the twin
changing its arm's model without a restart, which would keep a program's
scene.

### D-058 · The magnet shares the flashlight's ESP32: one board, one owner
*2026-11-05. Built, and run on the real board on the OptiPlex's USB through
the installed drivers; not yet from the icon on the real arm.
`docs/electromagnet.md` s10 is the working record.*

The user's group wired the magnet (the same Adafruit 3872, L298N and buck)
for an STM32; the user asked to drive it from the flashlight's ESP32
instead, on D25 (IN1) and D26 (IN2), to keep the STM32 free ("not that big
a deal if we do use both"). The wiring was proven on 2026-11-05: the magnet
firmware, flashed for the test, switched the real magnet on, and off again
at the test's 3-minute limit (the user: "magnet was on, and then it just
turned off").

**Decided:**
- **One board, one owner.** `firmware/flashlight` answers `MAGNET ON` and
  `MAGNET OFF` beside `LIGHT`, and `flashlight_driver`, started beside the
  station where `flashlight.toml` exists, is the only thing on its port.
  The words name the device, not the magnet firmware's bare `ON`, because
  the line is shared.
- **The real arm's `magnet_driver` hands the magnet's commands over**
  (backend `board`): `/magnet/command` to `/magnet/board/command`, and the
  board's answers from `/magnet/board/state` to `/magnet/state`. It runs
  only in the real arm's stack with Magnet the TOOL, and the screen arm
  keeps the stand-in, so nothing on the screen arm reaches the real
  magnet: D-056's rule for the light, here by where the node runs.
- **D-037's rules stand**: the state is what the board said; a command
  while the link is down is dropped, never kept or sent again; the relay's
  end puts the light out and leaves the magnet as it is; only SHUT DOWN
  and TURN ARM OFF switch it off.
- **The gripper's controls switch it**, as since D-037. Offered a MAGNET
  button in CONTROLS, the user: "for now, just tie magnet button to claw
  open/close (which will essentially be a switch on the board)".

**Rejected:**
- The STM32 beside the ESP32: a second board needing firmware in these
  words, and a second port on the Jetson.
- Two relays on one port: they read each other's answers (`flashlight.md`
  s7).
- `flashlight_driver` answering `/magnet/command` itself: on the screen arm
  the stand-in answers that topic, and the real magnet would follow the
  arm on the screen.
- A MAGNET button in CONTROLS, for now (above).

**Known consequences:** the magnet needs `flashlight.toml`; without it
`magnet_driver` drops every command and says so only in its log. With the
board unreachable the MISSION LOG says NO CONTACT WITH THE FLASHLIGHT,
which is the magnet's board too, and nothing of the magnet. D-037's TOOL
change away from Magnet while ON still leaves it ON. `firmware/magnet`,
`magnet_relay.py` and backends `jetson` and `local` are kept for a magnet
with a board of its own.

**What would overturn it:** the magnet getting its own board again (backend
`jetson`, one launch default); the Jetson's USB or its hub proving
unreliable; the group wanting the reverse pulse, which D26 already reaches
(firmware only), or a variable strength, which needs ENA wired to a pin.

**Amended 2026-11-05 (the user: "when station boots up, magnet should
always start in off state").** The first time `flashlight_driver` reaches
the board after it starts, which is when the station starts, it sends
MAGNET OFF. Only the first: a link lost and found again mid-mission leaves
the magnet as it is, so a held part is not dropped by a network blip.
`test_flashlight_driver.py` holds both.

### D-059 · The gripper's control as two buttons, whatever the tool
*2026-11-05. Built, tested (unit tests, the CONTROLS panel offscreen) and in
`install/`. Not yet seen from the icon. The magnet's reverse needs the board
flashed again, with the ESP32 on the OptiPlex's USB: not done yet, and until
it is, the board ignores the reverse. `docs/electromagnet.md` s10,
`docs/lidar.md` (Record and pause).*

The user: "in the gui, can we make the "gripper activate" control two
buttons rather than a slider? for all grippers? buttons must be held to
open/close gripper. but simply needs to be pressed once to activate magnet
and once to deactivate magnet (double clicking close for the magnet one
should send a repelling pulse for.. 2 seconds?). also, maybe for lidar,
presing one starts accepting input from lidar and the other disables
input?"

**Decided:**
- **OPEN and CLOSE, each held.** A scheme kind of its own, `hold`: a button
  that holds an axis at its value while pressed (+1 OPEN, -1 CLOSE, the
  gripper axis), and lets go on release, a fold, a relayout or a hidden
  panel, as a stick does. It replaces the gripper's slider in all four
  modes, where the slider was, one above the other in a box of their own.
- **Nothing downstream changed for the gripper, or for the magnet's on and
  off.** The buttons hold axis 9 as the physical panel's Open and Close
  already did: `gripper_teleop` reads it as a rate, `magnet_teleop` as one
  push per side (`axis_push.py`). So a press of CLOSE is ON and a press of
  OPEN is OFF, from the screen, the panel, a gamepad or block code alike.
- **The words follow the tool flown** (`/station/arm/tool`): Open and
  Close; Magnet off and Magnet on; Pause scan and Record scan, as the user
  picked from a preview. CLOSE is lit from `/magnet/state` or
  `/lidar/cloud/recording`.
- **CLOSE double-clicked reverses the magnet for 2 s**, then it is off: two
  pushes to close within 0.4 s (the usual desktop double-click time,
  ESTIMATED to suit a child), with no push to open between. The user chose
  2 s after being told that a reversed magnet holds plain steel just as ON
  does and pushes away only a magnet; a short release kick was offered.
  `magnet_teleop` asks on `/magnet/reverse` (seconds), so every input has
  it; the firmware's `MAGNET REVERSE <ms>`, at most 5000, is ended by the
  board's own clock, so a lost link cannot leave it reversed. The stand-in
  shows it as on for 2 s; the magnet's own board (backends jetson, local)
  cannot reverse and drops it.
- **With the lidar, CLOSE records its 3D cloud and OPEN pauses it.** A new
  `lidar_teleop` reads the same controls (and SCAN THE ROOM, which
  records: a room scan into a paused cloud would keep nothing) and asks on
  `/lidar/cloud/record`; `cloud_builder` keeps nothing while paused, keeps
  what it has, and goes on showing the live slice and the beams. It starts
  recording, as it always did. **Superseded the same evening:** it starts
  paused, at the user's request, after "a wierd point cloud" on first
  fitting the lidar (`lidar.md` s12, "Paused at the start").

**Rejected:**
- The pair in the button column: it pushed the column 11-24 px past the
  panel's 299 px at the station's 1260 x 350 (offscreen, 2026-11-05), and a
  scroll bar came on.
- The double-click told apart in the GUI: only the screen's buttons would
  have had it.
- Waiting to see whether a second click comes before switching ON: every ON
  0.4 s late.
- The short release kick instead of 2 s (offered, above).

**Known consequences:** a double-click is ON for up to 0.4 s, then reversed
for 2 s, then off; on plain steel the part is held throughout. Point the
head's controls now need 896 px of width before they scroll sideways, from
892 (offscreen, in 4 px steps), and fit beside the buttons at the station's
width by 7 px. Until the board is flashed with the reverse, a double-click
leaves the magnet ON. Block code cannot set a reverse off: it pushes only
while the magnet is not yet what it asks for (`blocks/runner.py`, read
2026-11-05).

**What would overturn it:** the operator finding 0.4 s too short or too
long for a child's double press (`double_click_s`), or 2 s wrong
(`reverse_s`); a tool whose control is neither a rate nor a switch; a
panel width at which the pair does not fit.

### D-060 · The station's sound on the panel Pi's speakers too
*2026-11-05. Built and rehearsed on the OptiPlex; not yet run on the panel's Pi.*

The user: USB speakers on the control panel's Pi, playing the GUI's music
and voice. Sound from both the Pi and the OptiPlex, with the OptiPlex
muted when it should not be heard. Their speakers draw about 1 A (5 W at
most). `docs/sound.md` s8 has how to switch it on and what is measured.

- **A copy of the station host's output, not a second player.**
  `panel_speaker` records the default output's monitor
  (`@DEFAULT_MONITOR@`) with `gst-launch-1.0` and sends it raw (48 kHz,
  16-bit, stereo: 192 kB/s) over TCP 9201 to the Pi. The `sound` node is
  unchanged (D-033): it still decides what plays, and the Pi plays the same
  mix at the same levels. The monitor is taken before the mute (measured),
  so the user's "mute the OptiPlex" needs no code.
- **Nothing decodes or is installed on the Pi.** `scripts/panel_player.py`,
  Python 3.9's standard library only, piped in over SSH as
  `panel_sender.py` is, by the same starter where `panel.toml` has
  `ssh_user` (D-048), plays through `aplay`. Songs and Piper stay on the
  OptiPlex; the Pi 1 copies bytes to its sound card.
- **The two clocks are the Pi's to reconcile:** about 120 ms waits there,
  and outside 60-180 ms one sample in each 20 ms is left out or doubled.
- **Off unless `panel.toml` has `[speaker]`.** `run_station.sh` starts
  `panel_speaker` only then, and it records only while the Pi is
  connected.

Rejected:

- **PulseAudio's own network sound** (a tunnel output on the OptiPlex, its
  TCP module on the Pi). It reconciles the clocks itself, but it changes
  the teammate's Pi's sound setup, and the station's sound would go to the
  tunnel, with a fallback needed whenever the Pi is off. Not tried. If
  `panel_player.py`'s corrections are heard, it is the next thing to try.
- **A player on the Pi fed the songs and the words** (a second `sound`
  node there). The Pi 1 would decode songs and make the voice that the
  OptiPlex already makes, and two players would have to keep in step. Not
  tried.
- **The speakers on the OptiPlex, by a long USB cable.** The simplest, and
  still the fallback if the panel stands near enough; the user asked for
  the Pi.

**What would overturn it:** the Pi 1 unable to play and read the panel at
once (`panel_sender.py`'s scans a second falling, or underruns in
`panel_player.py`'s status line); the corrections heard as clicks; the
delay between the two speakers (ESTIMATED a quarter second or more)
bothering anyone in the trailer; the speakers' current upsetting the Pi
(a powered hub first).

### D-061 · The enclosure door's switch on the flashlight's ESP32
*2026-11-06. Built; the door read from the real board through the installed driver, not yet seen in the GUI. **Amended 2026-11-30: the door holds the real arm** (below); tested on live nodes and offscreen, not yet tried on the arm.*

The user's magnetic door switch, wired to D33 of the flashlight's ESP32
(D-056, D-058) and GND, read by that board and shown in the MISSION LOG.
`docs/flashlight.md` s10 has the wiring, the protocol and the evidence.

- **This board, not the panel.** The user asked whether the flashlight's
  ESP32 could read it. That board is on the Jetson's hub, on the arm's
  plug, so it runs exactly while the real arm is on, which is the only
  time the planned freeze (`control-panel.md` s3) has anything to stop.
  Its firmware is ours, and D33 is free, quiet at boot, with a pull-up.
- **A cut wire reads open.** With a switch closed while its magnet is
  beside it, a shut door is LOW; an open door and a broken wire are HIGH.
- **Said at each change, and asked every second.** The board says each
  change unasked, once a reading has held 50 ms, and `flashlight_driver`
  asks `DOOR` every second too: one change's line never arrived on
  2026-11-06, unexplained. A `DOOR` command rather than STATE, so the
  magnet's state is not republished every second.
- **Three words, not a Bool.** `/station/door/state` is `OPEN`, `CLOSED`
  or `UNKNOWN`, latched: UNKNOWN on a lost link or 3 s without the door's
  line, so an old CLOSED never outlives the link that said it.
- **Shown** (2026-11-06). THE DOOR IS OPEN (WARN) and THE DOOR IS SHUT
  (OK) in the MISSION LOG, once per change; UNKNOWN logs nothing, since the
  flashlight's own line says the board is not answering.
- **And acted on since 2026-11-30** (the user: "can we make it so that
  when the door is open the arm is frozen now?"): the real arm's `cartesian_teleop` holds the arm, and `gripper_teleop` the
  jaws, while `/station/door/state` is anything but `CLOSED`: `OPEN`,
  `UNKNOWN` (the board silent, or still starting after TURN ARM ON) and
  nothing heard yet alike (the user chose UNKNOWN to hold too, 2026-11-30).
  HOME, PARK and a SCAN under way are cancelled as it holds, and refused
  while it holds, so shutting the door never sets the arm off by itself: it
  waits to be driven. The screen arm is never held. Only the real arm's
  launch passes `door_freeze`, and `arm_stack.sh` only where
  `flashlight.toml` exists (no board, nothing could say the door is shut).
  Teleop says it on `/arm_teleop/door_frozen`, and the MISSION LOG shows THE
  ARM WAITS FOR THE DOOR, then THE ARM CAN MOVE AGAIN. **DOOR SENSOR OFF**,
  in the mission list's Options behind the PIN ("Don't stop the arm when the
  door is open"), is for a broken sensor: kept in
  `~/.config/arm_station/door_sensor` and sent latched on
  `/arm_teleop/set_door_stop`, as the contact stop's switch is.
- **In teleop, not the GUI or the bridge.** Teleop is what moves the arm
  and already holds it for STOP and a hard hit; a hold there stops every
  input alike (`/joy`, ARM VIEW ring drags, assisted mode) and the gripper
  through one latched topic, as halt does. Its own flag, not the halt:
  STOP is the operator's toggle, and shutting the door should not need a
  STOP press, nor a STOP press let the arm go with the door open.

Rejected:

- **The control panel's Pi** (`control-panel.md` s3 and question 5 had a
  `door` field in its STATE line). It would read the door with the arm
  off, for L4, but it is a teammate's board and nothing of ours runs on
  it at boot. Not tried.
- **Asking with STATE** instead of a new `DOOR` command: every answer
  would republish the magnet's state and the light's, once a second.

**Answered 2026-11-30:** UNKNOWN holds the real arm as an open door does
(the user). So the flashlight's board must answer for the real arm to
fly, and DOOR SENSOR OFF is the way round it. L4 on the panel is still
not built.

**What would overturn it:** unasked lines lost often enough to matter at
a second's asking; the board's link through the Jetson dropping in use;
or the door wanted with the arm off (L4 then), which is the panel's.

### D-062 · Sounds on tagged objects: faint once seen, louder near the arm, full on the card
*2026-11-06. Built and tested silently: levels measured into a fakesink, nobody has heard it, not run end to end in the twin, untried on the real arm. `docs/sound.md` s9.*

A teammate's idea, the user's rules: a teacher's object may carry a sound.
Once a camera has seen its tag it plays faint and muffled, under static;
the one nearest the arm grows louder and clearer as the arm comes close;
scanning it plays the sound in full while the card is open, and after the
card closes it stays quiet until it is scanned again. An Options switch,
off by default, mutes every object's sound. Simulation first.

- **Silent until seen, by any camera.** The user: "sound only starts once
  a qr code has been seen - otherwise, the program has no idea where the
  sound starts from". Any camera's `/cameras/<id>/tags` counts, so in the
  twin the corner and top-down views hear a scene's three things at once;
  `object_cameras` narrows it to the arm's camera if that is wanted.
- **One "sort of loud" at a time.** The user: "they cant all be sort of
  loud at the same time - the rest are just faint". Only the one nearest
  the tool (`tcp` to its centre) grows, from 0.30 m to 0.06 m; louder means
  more gain, a filter opening from 800 Hz to clear, and the static fading.
  Every level is ESTIMATED and a node parameter, for tuning by ear.
- **In full once on the card, then quiet until scanned again.** The user's
  "after clicking an object and exiting, sound goes off for that object
  until object is clicked again". A second scan replays it; everything else
  is quiet while a card is open; the music ducks under it.
- **The sound node plays it**, beside the music and the voice (invariant
  5): it hears the tags, `/objects` and tf itself. The GUI says only what
  it alone knows: which card is open, the mute, a mission changing (three
  one-value topics, contracts s3).
- **The simulation's views publish tags**: a scene thing may carry `tag:`,
  `SceneState.tags` passes it on, and `sim_view_objects` publishes
  `/cameras/<sim id>/tags` as `tag_detector` does for a real camera. So the
  station's scan, card and sound work on the screen arm unchanged.
- **Seed objects** (497-499, `objects_seed/`), copied out once like seed
  missions, never over a teacher's number, hidden in a new Simulation
  mission, Sound Hunt, so it can be tried from the icon. Their sounds are
  synthesized by `scripts/make_seed_object_sounds.py`.

Rejected:

- **The GUI working out the loudness.** It has the tags and the card, but
  not where the arm's tool is, and a node beside the speakers keeps the
  levels, the duck and the music in one place.
- **Printed tag textures on the twin's things, read by `tag_detector`.** The
  same pipeline as the real arm's, but Sound Hunt's things, 40-60 mm
  across, are 13-30 px in the twin's 320 px views, and a tag printed on one
  would be smaller still, under the 40 px the real detector needs; and one
  detector costs 29% of a core per real camera (fiducial-tags.md s11).
- **A steeper muffle** (4 poles at 500 Hz): measured, it silenced the seed
  satellite's beeps at the faint gain (-72.4 dBFS; sound.md s9).

**Open:** the levels, by ear; whether the arm's camera alone should hear
in the twin; directional sound, once the speakers are known; the radar and
the sound-direction strip the user described, which can read the same
loudness.

**What would overturn it:** the faint ones blurring together after all
(then fewer at once, nearest first); the real arm's tag sightings too
patchy to hold a sound steady (seen is kept once seen, so only the
distance could jump); or the sound node's CPU with many objects.

### D-063 · The adaptive gripper, a fifth tool in the TOOL dropdown
*2026-11-06. Built and tested before the gripper arrived (unit tests, forward
kinematics, the GUI offscreen); nothing has run on the arm or touched the
gripper. `docs/adaptive-gripper.md` has the arrival steps and the evidence.*

The user: "we just bought elephant robotics Adaptive Gripper (light) for
myCobot 280/myPalletizer/myBuddy. can you go ahead and get everything ready
so when it arrives i can just plug it in and use it? like model on sim arm,
own option for control in end effectors, etc." The description has modelled
this gripper since 2026-09-15, from Elephant's own ROS description, but
nothing past the description offered it. Chosen by the session, each
overturnable:

- **A tool of its own, `adaptive_gripper`**, the description's word, beside
  `flexible_gripper` in `power/tool.py`, `station_env.sh`, `arm_stack.sh`'s
  `tool_args` and the twin's table. The TOOL dropdown names both, as Elephant
  does: Flexible gripper, Adaptive gripper.
- **The dropdown as wide as the tool it shows** (`ToolBox`, `views.py`), its
  list as wide as its longest name. Sized to the longest, as every QComboBox
  is whatever its size policy, the names cost the ARM VIEW's title row 59 px
  with every tool, and with the lidar in Automatic its floor would have been
  950 px against an even split's 948 (offscreen, 1920x1080). Now 873, from
  891.
- **Fitted the way the flexible gripper is, from the meshes:** `mount_yaw`
  +225 deg on link6, ESTIMATED until it is fitted. The two grippers'
  mounting faces are one part, the same seven LEGO holes 0.00 mm apart in
  the same housing, so the flange takes this one the two ways it takes the
  flexible one, and +225 is the way the operator chose. Its tcp is turned
  half a turn on the housing, as the flexible's, so both tcps sit at 45 deg
  on link6 and HEAD's stick moves the arm the same way with either. The
  twin's camera bracket's turn is taken off it, as off the flexible one.
  It was at 0 deg, Elephant's own URDF's orientation, which those holes do
  not line up at.
- **The flexible gripper's PARK pose.** The shared housing is what comes
  lowest: 17.8 mm above the table at rest by FK, the lowest point of the
  line from HOME, as for the flexible gripper. Fitted at +45 instead, joint
  6 must be 155 deg, not -25: the housing would rest ON the table (0.0 mm).
  The test fails first.
- **The bridge drives it as pymycobot's type 1**, its "Adaptive gripper",
  on servo 7, the flexible gripper's id (Elephant's own example moves this
  gripper with `set_encoder(7, ...)`). Each gripper's follower joints and
  acceleration live in `GRIPPERS` beside its type. No acceleration is
  written to this one: the flexible gripper's 100 was measured on its servo.
- **Block code's "the gripper" is either**: the one the screen arm has,
  else the real arm's, else the flexible one, so a program with the
  adaptive gripper fitted never swaps it for the other. The stage draws its
  fingers.
- **The gripper check** takes `--gripper adaptive`, for its first, watched
  motion with the station closed.

**Rejected:**
- "Gripper" for the flexible one and a short word for the new: two grippers
  under one name.
- Detecting which gripper is fitted, as D-031 rejected detecting any tool:
  both are servo 7, and whether either answers the other's type has not
  been tried. The dropdown is the operator's word.
- `QComboBox.AdjustToContents` for the width: measured the same as the
  default.
- Raising its servo's acceleration as the flexible gripper's is: not
  watched on this servo.
- A PARK pose of its own: the flexible one's clears it by the same margin,
  and a new one would be one more pose nobody has seen the arm rest in.

**Known consequences:** with a gripper fitted the ARM VIEW drags 51-59 px
less narrow than before (floor 656 or 664 px, from 605). Fitted turned the
other way, three numbers change together (`adaptive-gripper.md` s3). The
gripper's stroke time and weight are ESTIMATED from the YAML until it is
here.

**What would overturn it:** the part that arrives having another mounting
face or fingers; type 1 not answered by this arm's firmware; its jaws
lagging until the acceleration is raised; the operator fitting it the other
way, or wanting other names.

**Amended 2026-12-04: the Digger and the Gripper.** The user: "can we
switch name of flexible gripper to digger and adaptive gripper to
gripper". The TOOL dropdown says Digger and Gripper, the ARM POSES boxes
"the digger" and "the gripper", and block code has a word for each:
"use the gripper" is the adaptive gripper alone, whatever either arm
has, and "use the digger" the flexible one. This overturns "Block code's
"the gripper" is either" above; the bullet it rejected, two grippers
under one name, stays rejected. The tool words in files, topics and
launch arguments (`flexible_gripper`, `adaptive_gripper`) are unchanged,
so no saved tool or pose has to move. `adaptive-gripper.md` s8.

### D-064 · A radar of seen objects and a sound finder, drawn views on both sides of the cameras window
*2026-11-06. Built and tested offscreen, the pictures looked at as PNGs; not yet on the station's screen. Installed 2026-11-06, and the SIMULATION side's pair added after that build. The stub went out in `bba246e`, the D-063 session's commit (`sound.md` s10, Lessons). `docs/sound.md` s10.*

The user's aside to D-062: every object a camera has seen becomes a blip on
a radar-like view, at its last-seen place, labelled with its name once
scanned and "Unknown" before; and a view of the sounds' directions, the
loudest straight ahead in its middle, scrolling as the arm turns, each
spike growing as the arm comes near. Both drawn as camera views from what
the sound node hears, so they show what the speakers play. And, the user's
speakers being a stereo pair (Amazon Basics Stereo 2.0, on the OptiPlex's
jack), each object's sound panned left or right by the same bearing.

- **Cameras, not a window.** `object_radar` draws both and publishes them
  on the camera contract, as arm_lidar's views are: tiles beside the
  cameras the students are flying by. Each twice, `radar` and
  `sound_finder` among the CAMERAS, `sim_radar` and `sim_sound_finder` among
  the SIMULATION views, so it is beside whichever arm is flown.
- **A drawing may stand in the simulation group.** The registry refused
  anything there but a lens, for a reason that still holds: it must not
  stay live with no simulator. These are live only while `/objects`
  arrives, which on the screen arm only the twin sends.
- **Drawn from the sound node's own numbers**: `/station/sound/heard`
  (`arm_interfaces/HeardObjects`) carries every seen object's place,
  scanned or not, and its volume, clarity and pan, with the arm's facing
  and tool point as the pans used them. The pictures cannot disagree with
  what is heard.
- **The arm's facing is up, and ahead is the middle**: the tool point's
  bearing from the base, kept while the tool is over the base's axis.
- **Panned by that bearing**, -0.8 x sin(bearing): the arm's left is the
  left speaker, ahead and behind both. Mixed to mono first, and the level
  raised by the panner's own measured law so the power holds at any pan.
  A card's sound plays from both.

Rejected:

- **A side of its own on the cameras window** (an OBJECTS side): the radar
  is wanted while flying, beside the views flown by.
- **The radar working out its own "seen" and loudness** from the same
  topics as the sound node: two copies of the rules, free to disagree.
- **North up** (the enclosure fixed): the user's finder "scrolls to follow
  the sound" as the arm turns, and the radar turns the same way so the two
  read alike.

**Open:** how both look on the trailer's screen; whether the arm's camera
alone should find things in the twin (D-062); front and behind, which two
speakers side by side cannot give.

**What would overturn it:** students reading the turning radar wrongly
(then north up, with the arm's facing drawn as an arrow); the tiles' cost
with four of them watched; or speakers placed round the enclosure, when a
pan fixed to the room would fit better than one fixed to the arm.

### D-065 · A vibration sensor on the arm, drawn as an ARM SHAKE view in the cameras window
*2026-11-07. Built and tested against a fake board, and installed; the picture looked at as PNGs drawn from the real sensor's bench recording. Not yet seen in the station, not yet on the arm. `docs/flashlight.md` s11.*

A teammate's Phidgets 1104 vibration sensor, "so we can generate a cool
view that shows the vibration as it moves (cause you know theres jitter on
our arm lol)". It is wired to D34 of the flashlight's ESP32 and read there
(the bench trial, `flashlight.md` s11); then the user: "go ahead and do the
gui integrtion. if its not strong enough of sensor, we can always undo".

- **The flashlight's board, not a new one.** It already rides with the arm
  (on the Jetson's hub, D-056), its firmware is ours, and D34 is free and
  input-only. The firmware sums 0.5 ms readings into 10 ms windows (lowest,
  highest, mean), so its serial link carries about a quarter of its
  115200 baud, not every reading (arithmetic).
- **Streamed whenever the board answers.** `flashlight_driver` sends
  `VIB 20000` on each new link, every 10 s, and after a restart; the board
  stops by itself 20 s after the last. No subscriber check: the stream is
  small, and `shake_view` always listens, to judge the tile's liveness.
- **`arm_interfaces/Vibration`, not a String or a Float32.** Three lists of
  windows per message (invariant 2). Imported softly in the driver, so an
  `arm_interfaces` built before it leaves the light, the magnet and the
  door working.
- **A camera, as D-064's radar is.** `shake_view` draws a seismograph of the
  last 10 s, a meter and one word, and publishes it as the camera `shake`,
  `source: render`, among the CAMERAS: last in their order, so in the strip
  below the grid, where dragging it onto a grid tile swaps the two; nothing
  new in the GUI. Not on the
  SIMULATION side: the twin has no sensor.
- **The meter is the swing over 0.3 s, not each window's own spread.** The
  arm's commands go at 25 Hz (`mycobot_bridge`'s default write rate), so a
  jitter at that pace takes 40 ms a wobble, and a 10 ms window holds a
  quarter of one. The first draft used the window's spread, and drawn from
  the bench recording its slow humps stayed green; the swing shows
  anything faster than about three wobbles a second whole.
- **STEADY below 150 mV**, above every 0.3 s swing of the sensor left alone
  on the bench (at most 130 mV in 209 spans, 63 s). **BIG SHAKE from
  600 mV, and the trace's half height 600 mV: ESTIMATED**, until the
  sensor is on the arm.

Rejected:

- **A window or widget of its own in the GUI.** The cameras window already
  shows drawn pictures beside the cameras, and students fly by that
  window.
- **Every reading over the link**: 2,000 lines a second of `VIB 1590` is
  18,000 bytes a second, about 1.6 times what 115200 baud carries
  (arithmetic), on a link shared with the light, the magnet and the door.
- **Words or colours from the window's spread**: the slow-wobble problem
  above.

**Open:** where on the arm it goes; whether the arm's jitter shows above
the bench's resting swing at all; BIG_MV and the trace's scale from the
arm; whether the sensor's resting level holds as the arm tilts (a piezo
answers to change, but the 1104's guide says a ratio of 0.5 "roughly
corresponds to 0g").

**What would overturn it:** the arm's jitter not showing above the resting
swing (the user: "we can always undo"); the stream disturbing the
magnet's or the door's answers on the shared link; or students reading a
seismograph wrongly.

### D-066 · Collision detection back on: each joint's angle against where it was sent, moving and at rest
*2026-11-10. Built and tested against the 2026-10-13 recordings and the
suites; built into `install/` 2026-11-11 00:03 with D-067's build, at
the user's word (`log/build_2026-11-11_00-03-02`); not yet run on the arm. The
user: "lets reimplement the collision detection thing based on encoder
angle". Reopens D-036, which already compared each joint's angle with its
goal (and its current) from the servo bus, and was switched off because
joint 2's replies stop arriving intact once the arm is warm: a push it
carried went unseen, and nothing said so. `docs/mycobot-hardware.md`
section 14, "Back on, with a rest check".*

**Decided:**
- **D-036 goes back on as it was.** `mycobot_bridge`'s `contact_port` and
  `scripts/jetson_relay.py`'s `--bus-port` default to 9001 again. Its
  levels, the station's red `ARM_TOUCHING` and `ARM_HIT_HARD`, and
  teleop's hold and stop on HARD are unchanged.
- **A second watcher, the rest check.** From 0.6 s after the last command
  (`SETTLE_S`) the bridge reads all six joints with `get_angles` at 15 Hz,
  as it always has. A joint more than 3 deg from where it was sent, two
  reads in a row, is CONTACT; more than 6 deg is HARD (both ESTIMATED, to
  be set from the arm). It sees joint 2, which the board still answered at
  rest while warm (2026-10-13: the bridge's `get_angles` had 0 bad reads
  through the live test, and register reads 600 of 600), and joints 4 and
  5, which the bus never gives. It sees nothing while the arm moves. Its `why` is `rest`.
- **What goes out on `/arm/contact` is the higher of the two.** A new
  command lets a rest CONTACT go, since the bus watches a moving arm. A
  rest HARD stays until the arm reads close to where it was sent again,
  because the first command after it is teleop's own hold.
- **A rest HARD's hold is all six joints as read, and teleop commands it
  however far its goal had run on.** Teleop's 10 deg guard is against
  wrong bus readings; a goal driven 20 deg into a wall is exactly what the
  rest check is for.
- **Never blind without saying so:** the bridge's log warns when a watched
  joint has given no reading while another gave 25, and says when it is
  back, after 10 in a row. Counted in readings, not time: the board polls
  only when a command goes out.
- **A reading no servo gives is left out**: a position over 4095, a
  current over 1000, or a gap over 90 deg.

**Rejected:**
- Reading `get_angles` while the arm moves: it freezes the link (D-036).
- Counting a joint unreadable by time: in both probe recordings, whose
  holds send nothing, it said joints 2, 3 and 6 lost (11 notes in each).
- A rest HARD let go by the next command: that command is teleop's hold,
  so the red notice would have lasted one tick.

**Known limits:** the rest check sees a push only once the arm stops. An
operator holding a key into something keeps the goal moving, and there is
no rest read until they let go. For joint 2, warm, that is the only check.
The rest limits are ESTIMATED; a heavy load may sag past 3 deg (not
measured). The unreadable warning is in the bridge's log, not the
station's.

**What would overturn it:** false rest CONTACTs in ordinary driving, which
point at per-joint limits from the bridge's "rest check: furthest" log
lines; a firm push at rest that never reaches CONTACT; or joint 2 found
readable on the bus when warm (the cold/warm test, still open), which
would leave the rest check a backstop.

**Amended 2026-11-11: an Options switch for the stop.** Built and tested
against the suites; not built into `install/`, not run on the arm. The
user: "can we add an option to toggle off the automatic activation of
the emergency stop just in case it becomes finicky later down the road?
collision detection should still work, butit should not automatically
activate the stop when ticked. obviously password protect this toggle".

- **"Don't stop the arm when it hits hard", in the mission list's
  Options**, unticked, and behind the PIN both ways, as the objects'
  mute is. The tick is kept in `~/.config/arm_station/contact_stop`
  (`off`; no file, or anything else in it, is on).
- **Ticked, a HARD is a notice.** `cartesian_teleop` neither commands
  the hold nor latches the halt; it logs the hit. Detection is
  unchanged: the bridge publishes every level, and the station shows a
  HARD in red as `ARM_PUSHING_HARD`, "ARM IS PUSHING HARD ON
  SOMETHING", whose words do not say the arm stopped.
- **Sent latched on `/arm_teleop/set_contact_stop`, and heard latched**,
  unlike teleop's other `set_*` topics: every SWITCH TO REAL ARM starts
  a teleop after the station sent it. Teleop answers on
  `/arm_teleop/contact_stop`, latched, which the supervisor reads. With
  no station the stop is on.
- **A HARD already in force when the stop goes back on is not acted
  on**; the next one is. Its hold is where the arm was when it was hit,
  which it may since have been driven away from.

Rejected: commanding the hold without the halt. A false HARD would
still move the goal to wherever the arm read, which is the finicky
case the switch is for.

**Amended 2026-11-11: joint 1 watches its current only, not its gap**
(`d0cda96`). Not built into `install/`, not run on the arm. The operator:
"sometimes the system will say "collision detected" when no collision is
actually happening, the arm is just in motion". The morning session's log
held 39 CONTACTs, every one joint 1 over its gap limit (2.02-3.08 deg,
current 0-3). D-036 set joint 1's gap limits, 2.0 and 4.0 deg, with joint 1
at P 40 and D 64; it has been on the factory P 15 and D 20 since 2026-10-28,
and this decision brought the limits back unchanged. That the softer servo
is the cause is inferred: no bus recording on factory gains exists.

- **Joint 1's CONTACT is its current over 5, HARD over 15**, three
  readings in a row as before. Replayed, the 2026-10-13 recordings give
  the same changes: the desk hit is CONTACT and HARD on joint 1's current
  at the same times.
- **What it gives up:** a joint 1 stall that does not draw more than 5.

Rejected: a higher gap limit for joint 1, or one scaled by speed: nothing
recorded on factory gains to set either from. What would overturn it: a
firm push on joint 1 that its current does not show, which would call for
a gap rule set from such a recording. `docs/mycobot-hardware.md` s14,
"Joint 1's gap test off".

**Amended 2026-11-11: the rest check measures from where each joint
usually rests.** The user, after the stuck-HARD fix: "even when i run the
arm into something and release controls, it still doesnt register
collision". Joints 2, 3 and 4 rest about 1-2 deg below where they were
sent under the arm's weight, so a press from below had to cancel that sag
before the old 3 deg counted: 3 of 9 presses on a book were seen.

- **Each joint's gap is taken from its usual rest offset** (the medians
  of 97 untouched rests, `REST_SAG_DEG`); CONTACT over 2.0 deg, HARD
  over 6.0 as before. Replayed: 9 of 9 presses; of the 97 rests, only
  one that ran on into the head pressed by hand, and fired there.

Rejected: a one-sided rule on joint 2 (above its command is a push): the
offsets give the same for these poses and cover the other joints.
Limit: measured only with the arm leaning forward. What would overturn
it: false rest CONTACTs in another pose, which point at a gravity model.
`docs/mycobot-hardware.md` s14, "Measured from where it usually rests".

### D-067 · A BNO055 motion sensor on the flashlight's ESP32, drawn in the ARM SHAKE view
*2026-11-10. Built and tested against the fake board; the firmware compiles. Flashed 2026-11-10 and read on the bench; built into `install/` 2026-11-11. Not yet seen in the station or on the arm. `docs/flashlight.md` s12.*

D-065's piezo did not show the arm's motion, only firm taps
(`flashlight.md` s11, "On the arm"). The user, with an Adafruit BNO055
breakout: "is that doable?", then "could you prepare the relevant scripts?
like, esp32 flash and gui updates".

- **The flashlight's board again, on its I2C pins.** D21 (SDA) and D22
  (SCL) were free; the breakout's VIN from the ESP32's 3V3, so its I2C
  lines cannot rest above what the ESP32's pins take (its schematic not
  read). `IMU <ms>` streams it as `VIB <ms>` streams the piezo, and the
  driver keeps it running the same way.
- **The chip's IMU mode, no magnetometer.** The electromagnet and the
  servos beside it would pull a compass about (not measured). Heading is
  then from where it started.
- **The chip's own acceleration with gravity taken out**, not the raw
  acceleration high-passed in the station. A joint turning tilts the
  sensor, and a tilt moves gravity between its axes: at FAST's 14.3 deg/s
  (teleop's settings), 0.3 s of turning moves up to 0.7 m/s^2
  (arithmetic), which would read as a shake.
- **`arm_interfaces/ImuSamples`, not `sensor_msgs/Imu`.** Batched, as
  `Vibration` is: twenty messages a second, not a hundred, and its
  acceleration says plainly that gravity is out. A standard `Imu` topic
  can be added when something needs one.
- **The ARM SHAKE tile draws it when its samples arrive, the piezo
  otherwise.** One tile, where the operator already looks; a caption
  says which sensor. The picture's words and meter come from the
  strongest acceleration over 0.3 s. STEADY below 0.8 m/s^2, above the
  chip held in a hand on the bench (0.62 at most in 10 s); BIG SHAKE from 3 is
  ESTIMATED.
- **A check script before the station**: `scripts/imu_check.py` says
  whether the chip answered, at what rate, and what it reads still.

Rejected:

- **NDOF, the chip's mode with its compass**: the magnet, above.
- **The Adafruit library on the board**: a download at build time for a
  handful of register reads and writes, and its `begin()` resets the chip
  and waits for it to boot again (its own comment: "can take 850 ms"),
  with everything else on the board waiting too. Its
  registers and scales were taken from it instead.
- **A new tile for it**: two shake views for the operator to choose
  between.

**Open:** STEADY, BIG SHAKE and the trace's scale, from the chip still and
then on the arm; whether the ESP32 copes with the chip's clock stretching at
100 kHz; the real read time and what it costs `VIB`; where on the arm it
goes, and its axes against the arm's; whether the piezo is still wanted.

**What would overturn it:** the arm's motion not showing above the still
chip's level either; the board's link or loop not keeping up with both
sensors (the board says its late samples and its longest read); or the
chip unreliable on this bus.

**Amended 2026-11-10: the chip's calibration is kept on the board.** The
user asked whether there was a calibration routine, and then: "lets do what
you thin is best". The chip forgets its calibration at every power-on;
Bosch's datasheet (3.10.4) says a profile written back at the start gives
correct orientation at once.

- **The board keeps the profile, in its own flash**, and writes it into
  the chip at every set-up, in CONFIG mode. Only the board knows when it
  set the chip up: a station-side copy would have to be sent by the driver
  at a moment the driver cannot see, since a new link does not say whether
  the board restarted.
- **`scripts/imu_calibrate.py` saves one, with the station closed**: it
  waits for the gyroscope and accelerometer both at 3, the datasheet's
  condition for reading a profile, and reads it back. The driver never
  saves or clears one.
- **Calibration before collision detection.** The user offered either;
  a collision check from the head's motion needs the sensor fixed on the
  arm with its axes known, and a chip that starts calibrated.

Rejected: a calibration screen in the GUI (it is done once, on the bench,
by whoever fits the sensor, not by students); saving whatever the chip has
on a timer (the datasheet reads a profile only once fully calibrated).

**Amended 2026-11-11: collision detection from the sensor, measure first.**
The user: "prepare for when i tell you the sensor is ready". Nothing
detects yet. `scripts/imu_motion_record.py` only listens while the operator
flies the real arm and labels phases; `imu_motion_analyze.py` compares the
head's measured turn speed with the speed the commanded joints give through
the URDF chain (only the link matters, not the mount's angle), and its
shake, and says whether pushes and bumps separate from ordinary flying. A
detector, and its place beside D-066's watchers, waits for those numbers.
Rejected: a detector with guessed thresholds now, on a sensor not yet on
the arm (`flashlight.md` s12, "Collision detection").

### D-068 · Block code says only the station's phrases, unless a grown-up lets it say typed words
*2026-11-11. Built and tested offscreen, and in a headless TurboWarp against a stand-in bridge. Not yet built into `install/` or seen on the station. `docs/block-coding.md` s9.7.*

The user: "the message feature in the block code is great, but im worried
about students typing something obscene...". The say block's words are
read out by the station's voice, to the whole room. Offered a filter and
a teacher's off switch, ready-made phrases only, or both, the user chose
"Both. Phrases by default, with filtered free typing unlocked by the PIN."

- **The say block offers the station's phrases** (24, in
  `resources/blocks/say_words.toml`), from a menu. Anything else is
  refused, and the program stops with a sentence saying so.
- **Typed words only after a grown-up allows them**: "Let block code say
  typed words" in the mission list's Options, behind the PIN (D-032).
  TurboWarp then shows a second block, "say my own words", and hides it
  again when unticked. Unticking needs no PIN: it only makes the station
  safer.
- **Not kept.** Every station start is phrases only, as the GUI sends
  false on `/station/code/typing` as it starts, so typing unlocked for one
  lesson is not left unlocked for the next class. This is how this
  session read "by default"; the user did not say. Keeping it, as the
  arm's stop on a hard hit is kept (D-066, amended), is a small change.
- **Typed words are checked as the voice would say them**, not as typed,
  since the misspellings that get past a list of spellings ("phuck",
  "sh1t", "f u c k") sound the same out loud. Refused if they hold a word
  on the file's lists; the refusal never repeats the words, and the node's
  log keeps them, for mending the lists.
- **`block_bridge` is the gate**, not the extension. The blocks run inside
  TurboWarp, where any text can be put into any block, and the bridge is
  the only way to the voice. With no GUI it hears no switch, so phrases
  only.

Rejected: a filter alone (no list catches everything, and a missed word is
heard by the whole room) and phrases alone, the two options not chosen;
filtering in the extension (a student's project can hold any text). Not
built: a MISSION LOG line for each refusal, offered with the filter-only
option; the node's log keeps each refusal instead.

**Would change if** the filter refuses everyday words in use (the node's
log names each refusal), or a teacher wants their own phrases without a
build: then the phrases move to `~/.config/arm_station/`, edited from
Options.

### D-069 · Station Lite: the station's own code on school laptops, all simulated, with ROS swapped out
*2026-11-12. Designed; step 1 built 2026-11-21, the station's GUI flying the screen arm with no ROS (`docs/station-lite.md` s7).*

The user was asked about scaling the station so more children can use it:
one arm and one computer serve one group at a time. Asked for: "a
lightweight version of what we already have that is all simulated that can
run on windows", "purely local, not a website", that a school's IT
department can approve, on a computer with 8 GB of RAM.

- **The same program, not a second one.** Lite runs the station's GUI, its
  teleop and its scene rules as they are, in one Windows process, on
  stand-ins for what only the trailer's Linux machine has. A student who
  has used Lite knows the station, and a fix here reaches both.
- **The stand-ins**, each chosen so that nothing depends on a laptop
  nobody has seen: plain-Python modules named as ROS's are (`rclpy`, the
  messages), delivering inside the process; a numpy `PyKDL`; a screen arm
  in place of `ros2_control`; one 3D view drawn with QPainter in place of
  RViz and Gazebo's pictures, so no graphics card or driver is needed;
  pygame's mixer for GStreamer; voice lines made ahead for Piper.
- **All simulated.** The real arm, cameras, lidar, lights, tags and the
  control panel are hidden in Lite, not greyed.
- **It lives in `lite/`**, outside the ROS packages and never installed on
  the station. The station's code changes only where a control must be
  hidden or a path is Linux's alone.
- **Requires 8 GB of RAM** (the user, 2026-11-12), and is still to be as
  light as it can be.

Rejected: a web page (the user: purely local); ROS 2's own Windows
install (large, needs administrator rights, and talks on the network); a
fresh small program (a second code base to keep in step, and different
controls from the station's); keeping PyKDL and OpenGL (each may well work
on Windows, but neither could be shown to without a laptop to try).

**Would change if** the painter-drawn view is too slow or too plain on a
real school laptop (then a view on the graphics card, behind the same
interface); the stand-in for ROS needs so much of rclpy that it becomes a
second ROS (then the GUI and teleop are split from ROS by hand instead);
or the school's IT will only take a web page after all.

### D-070 · A fixed camera has a rough place from where it hangs, and its things stay off /objects
*2026-11-12. Built, on drawn pictures only. `docs/fiducial-tags.md` s13.*

The corner cameras and the overhead one hang on loose mounts nobody has
measured, and may slide. The operator asked that each say roughly where
it is from where it was put, a ceiling corner or the middle of the
ceiling, "with a wide uncertainty".

- **A nominal place per camera** in `arm_vision/config/camera_places.yaml`:
  a corner of the ceiling or its middle, taken from `enclosure.yaml`, an
  aim, and how far off each may be. Not in the robot's description, which
  holds only what is measured.
- **Its things go on `/objects/vicinity`, never on `/objects`.** The
  planner acts on `/objects` as it comes, and a place half a metre out is
  not one to drive to. `/objects` stays the arm camera's.
- **Rough, then exact**: the arm camera's measurement wins; a fixed camera
  replaces it only when it shows the thing moved, judged from its own two
  sightings.
- **A fisheye's calibration (`equidistant`) is used** by `tag_detector`.
- **Anchor tags, which would have given each camera its exact place, are
  paused** at the operator's word ("may or may not be soething i ge tto
  later"); the work is set aside outside the repo (s12).

**Would change if** the radar or the sound wants the rough places (then
it reads `/objects/vicinity`); a camera's rough place proves to misplace
things on the wrong side of the arm (then its entry is wrong, or it needs
anchors after all); or the planner is to head for a rough place (then it
reads the error, and `/objects` takes rough things too).

### D-071 · The overhead and wrist cameras on the arm's Jetson, relayed to the station
*2026-11-16. Built and run on the arm (`94d0632`), not yet started by the station itself. `docs/camera-pipeline.md` s7, "What fits".*

Six cameras did not fit on the camera Pi. Each mode of each camera reserves
a fixed share of a USB 2.0 connection whatever it sends, enough for about
two cameras to a connection, and the Pi 4 has one for all its ports. The
operator had the arm's Jetson hub to hand, and another Pi but no hub.

- **The four corners stay on the Pi, at 1024x576** (`b46c5f4`): the one
  whole-view mode that reserves a third as much (alternate setting 3).
- **The overhead and the wrist go on the Jetson's hub**, marked
  `host: jetson` in `cameras.yaml` with the Jetson's port paths. The
  overhead reserves the most in every mode it has, so it could not stay.
- **The station relays them; nothing is installed on the Jetson.**
  `arm_hardware`'s `jetson_cameras` runs `gst-launch-1.0` there over ssh
  (`GST_REGISTRY_UPDATE=no`, so it writes nothing) and publishes their
  contract topics, stamped on arrival, as the Pi publishes the others.
  `run_station.sh` starts it where the real arm is configured, and the
  station's teardown reaps it. Built to retry quietly while the arm is
  off; not yet seen so.
- **The Pi skips a camera on the Jetson**: `cameras.launch.py` and
  `camera_watchdog.py` take only `host: pi`, the default.

Rejected: a second Pi for two corners (another capture computer to set up
and keep, where the Jetson's hub was already there); the corners' 1280x960
(setting 4, but a crop of the middle 75%); a lower mode for the overhead
(none reserves less); `quirks=128` (uncompressed formats only,
`camera-pipeline.md` s5a).

**Would change if** a second USB connection appears on the Pi's side (a
second capture computer with its own hub, or a board with two), so the
overhead can come off the arm; the Jetson proves too busy to stream while
it drives the servos (81% idle with both cameras and the arm's relay
running, whether the arm moved then not noted); or a camera is needed at a
mode that reserves more.

### D-072 · Startup switches 1-6 and lights A-J: the station decides what each shows, the panel's Pi wakes the host, and CONTROLS has them on screen
*2026-11-18. Built and tested on the demo laptop; nothing wired, and
nothing run on the OptiPlex or the panel's Pi. `docs/control-panel.md`
s11 has the layout, the light rules, how it fits together and what to do
when the panel is ready.*

The user laid out the panel's startup switches and lights: six toggles
(power, screens and GUI, camera feed, lights, real arm, panel input),
lights A-E across the top and F-J beside switches 2-6, eight lit buttons
and the knobs' lights; and asked for everything ready in software, with
the switches on screen to try before the panel has them. It overtakes
the key and T1-T5 of D-040 and D-049, keeping their wiring: switch 1 is
the key's wake pin.

**Decided:**
- **The station decides every light** (`panel/startup.py`), from what its
  nodes already report; the panel's Pi only blinks what it is told, on
  `/station/panel/lights` and a `LIGHTS` line, one character per 595
  output. Which output is which light lives in `panel.yaml`, as the inputs
  do (D-047).
- **Who is in charge of switches 3-5**: the panel's while it is connected
  with its switch 6 on, unless the screen has been put in charge (PIN),
  kept across restarts; the screen's otherwise, so with no panel the
  station is as it was. The screen's switches follow the panel's while it
  is in charge, so a handover changes nothing by itself. Switches 1 and 2
  are power, act whatever switch 6 says, and only a turn to off counts.
- **Each switch is a call the station already has**: CAMERA FEED OFF on
  the real tiles, the lighting sent dark, SWITCH and TURN ARM ON, SHUT
  DOWN. Switch 5 is acted on once per move, so a failed TURN ARM ON is
  not retried every 30 s by itself.
- **The screen's switches ask what the screen's buttons ask; the panel's
  ask nothing**, as T4 at start-up (the user, 2026-10-15).
- **Switch 1 or 2 turned off with the real arm standing puts up a box,
  not SHUT DOWN** (the user, 2026-11-18): turn the switch back on and GO
  TO REST POSE first, or SHUT DOWN ANYWAY behind the PIN. Not modal; the
  switch back on takes it away; the arm coming to rest with the switch
  still off goes on to SHUT DOWN. Resting is arm_power's own test (3 deg),
  remembered while the screen arm is flown; not known counts as standing.
  Switch 2 off is a full SHUT DOWN (the user). The first pass held both
  switches off behind a `power_switches` setting instead (`a2ac93c`):
  gone, as the box answers the same danger.
- **The freeze works with switch 6 off**, a new `always:` list in the
  gamepad engine, as "any freeze button anywhere" (the user).
- **No light flashes three times a second or more**: the fast blink is
  0.4 s a cycle, for the reason `Blink.msg` gives the room's strips.
- **Startup switches is an item in CONTROLS' mode list, not officially a
  mode**: it asks the arm nothing (the user: "not really a separate
  control mode, but formatted like one"), and its switches do what the
  panel's do. It has switches 3-5 and lights A-E, G-I only: 1, 2 and 6,
  and F and J, are the panel's alone (the user, 2026-11-18).
- **The panel's Pi on the OptiPlex's own port, the OptiPlex on the router
  by a USB Ethernet adapter** (the user: one cable out of the control
  station). Wake-on-LAN has to arrive on the built-in port, and this is
  the demo laptop's direct cable already, with nothing changed on the Pi.
  `eno1` gets `192.168.0.221/32` and one route, to the Pi's fallback
  `192.168.0.73`, since the adapter is on the Archer's 192.168.0.x too.
- **The monitors off by DDC/CI** (`scripts/monitors.sh`, VCP D6 04 and
  01, every monitor `ddcutil` finds; the user's choice), DPMS where no
  script is given.
- **The host's half is `panel_keeper`**, `panel_driver` started with the
  desktop session under its own name: screens and the station on switch
  2, power off on switch 1, both after the station has closed, and never
  the station started again by itself. (**Overtaken 2026-12-02 by
  D-085**: the screens, and a loading screen standing while no station
  runs, are switch 1's; switch 2 is the station alone.) The Pi wakes the OptiPlex by
  Wake-on-LAN down their cable, and halts once its link has closed and
  two pings have gone unanswered.

**Rejected:**
- *The Pi on the router*, this entry's first pass: a second cable out of
  the control station, which the user does not want.
- *The Pi on a USB adapter, the router on `eno1`*: a USB adapter can
  rarely wake a PC that is off (general experience, not tried here).
- *A USB link to the Pi itself* (the user asked): a Pi 1 B+'s USB sockets
  sit behind its hub chip, so it can only be the host end.
- *A subnet of its own for the panel's cable*: it would change the Pi's
  fallback address, and the demo laptop's setup with it; one host route
  on `eno1` does the same and changes nothing on the Pi.
- *VCP D6 05, a hard power-off*: some monitors then come back only by
  their own button, and switch 2 must be able to turn them on.
- *The Pi shutting the OptiPlex down over SSH*: D-049's reason stands; it
  reads switch 1 in the panel's lines already.
- *Re-asserting the switches continuously* (D-040's "the switch wins"):
  a TURN ARM ON that failed would be tried again and again, and a switch
  would fight the ARM VIEW's own buttons. Light I shows when they disagree.
- *The panel's knobs (mode, head lock, speed) as "master" now*: the head
  lock's traps (control-panel.md s3, s5) make it a step of its own.
- *The GUI computing the lights before it runs*: something on the host
  has to light A and F before the GUI exists, so the driver has its own
  boot lights.
- *`panel_driver` itself at login*: the station's close sweeps it away by
  name, and with it what powers the computer off.

**Known gaps:** the help light shows E until the user says otherwise;
the displays, the volume and flashlight sliders, a light checker, and
MISSION LOG lines for the switches are not built; the five toggles are
switches 2-6 by the user's word, not yet re-measured; the OptiPlex's
cabling, Wake-on-LAN, `ddcutil` on its monitors, power-off permission and
the autostart are untried; the Pi's unit is not installed; the box's
rest test sees the real arm only while it is flown.

**Evidence:** `control-panel.md` s11, "Evidence": the `arm_station` suite
3128 passed (23 failures for want of `websockets` on this laptop, the
same on HEAD); 17 negative controls each caught; `panel_driver`,
`panel_keeper` and the real `station_app` run end to end on private
domains, the keeper with fake `systemctl` and `xset`, whose first run
found and fixed a zombie that would have stopped the power-off for ever.

**Would be overturned by:** a light the user finds wrong on the panel
(then its rule in `startup.py`); Wake-on-LAN failing on this OptiPlex
(then D-049's relay on its power button); the session not allowed to
power off (then a polkit rule, or a system service); a monitor that
ignores DDC/CI (then a plug, by `panel.toml` alone); the host route on
`eno1` misbehaving beside the adapter (then a subnet of the panel's own).

**Amended 2026-12-01: switch 3 blanks every view.** The user: "can we
make teh switch that turns the camera views off turn those other views
off as well (sim, etc)". CAMERA FEED OFF now goes on every tile in the
cameras window: the real cameras, the SIMULATION and LIDAR sides, and
the drawings (Radar, Sound finder, Arm shake). Until then it was the
real cameras' tiles only. The cameras and the twin run on, as before;
only the window stops showing them. Light G still asks for a real
camera's picture, since a simulation picture alone is not the camera
feed arriving. The ARM VIEW is not a camera tile and is not touched.
Tested offscreen (`test_startup_switches.py`); not yet seen on the
station.

### D-073 · A corner camera's rough place pans an object's song, and never makes it louder
*2026-11-18. Built and tested offscreen; not yet heard on the real arm. `docs/sound.md` s9, `docs/corner-camera-direction-handoff.md` part 1.*

The operator, 2026-11-18: when a corner camera sees an object's tag, its
song should start from roughly the right direction. The sound node took
places only from `/objects`, which a fixed camera never feeds (D-070), so
such a song played from the middle until the arm camera found it. This is
D-070's "Would change if the radar or the sound wants the rough places".

- **The sound node reads `/objects/vicinity` too.** A tag the last
  `/objects` did not carry takes its place from the vicinity, marked
  rough; one on `/objects` keeps its exact place whatever the vicinity
  says. Whichever last placed a thing, its place is kept until a mission
  opens or closes, as before.
- **A rough place pans, and gives no distance.** On the floor the
  camera's place alone may put it 0.36 to 0.67 m out (`fiducial-tags.md`
  s13), which says roughly which side, not how near. The thing stays
  faint, is never the nearest, and the static does not thin for it. Once
  the arm camera places it, it is on `/objects` and distance counts again.
- **The radar and the sound finder draw it at its rough place**, through
  `/station/sound/heard` as it is: they draw what is heard (D-064).
- On the screen arm nothing publishes `/objects/vicinity` (`sim_objects`
  puts every thing on `/objects`), so nothing changes there.

**Rejected:** the vicinity first, though it holds the best-known place:
a corner camera that wrongly judges a thing moved (D-070's rule) would
send an exact place up to half a metre off. The cost: a thing a corner
camera watched carried off sounds from where the arm camera last saw it
until `/objects` drops it (`keep_s`, 300 s). A rough place counting for
loudness: an arm brought to the wrong spot would hear "nearly there". A
`rough` field in `HeardObject`, so the radar draws a rough blip apart:
an interface change nobody asked for.

**Evidence:** `test_object_sounds.py`, two new tests: the rule (a rough
place keeps its pan, loses its distance, and an exact one further off is
then the nearest), and through the node (the middle, rough on the left,
exact, rough on the right, reset). Three negative controls on a copy,
each caught: the distance kept for a rough place (2 failed), the
vicinity over `/objects` (1), a tag left rough after `/objects` placed it
(1). From `src/` on a private domain: arm_station 3197 passed, 1
skipped; arm_vision 152 passed, 1 skipped (part 3's unfinished
`camera_place.py` in the tree, its own lint fixed).

**Would be overturned by:** songs heard from the wrong side (then the
camera's place is wrong: D-070's entry, or D-074's learned place); a
thing carried off sounding from where it was for too long (then the
vicinity first when a fixed camera says it moved); rough blips on the
radar misleading the students (then the field above, and a ring drawn).

### D-074 · A fixed camera learns its own place from tags the arm camera sees with it
*2026-11-18. Built and tested offscreen, on synthetic sightings only. `docs/fiducial-tags.md` s14, `docs/corner-camera-direction-handoff.md` part 3.*

The operator, 2026-11-18: when the arm camera and a corner camera see the
same tag together, the arm camera's exact place for it says where the
corner camera is and how it is aimed; after a few such sightings it should
be good to a few cm. No anchor tags (paused, D-070).

- **A shared, still tag is a spot**: its centre in the fixed camera's
  frame, and in base_link from the arm camera, seen within 0.5 s of each
  other, the arm camera's last two sightings within 10 mm. Only while
  the real arm is flown.
- **The place is a fit of the camera's pose to its spots**, positions
  only, from the nominal place and pulled towards it (its errors read as
  two standard deviations). Each spot is weighted by its error, along its
  line of sight and across it.
- **Spots within 30 mm are one**, a spot far off the fit is turned away,
  and three such in a row at places of their own say the camera moved: it
  learns again from them.
- **How far off a thing seen through it may be is carried to that thing**
  from the fit's covariance, never under 2 cm.
- Its things stay on `/objects/vicinity` only (D-070). Nothing is
  written: each start learns afresh.

**Rejected:** the place from one shared sighting's whole tag pose (the
arm camera's tag pose times the inverse of the corner camera's): it needs
the tag's orientation, the worst thing a camera 0.9 m off measures. A
learned place kept across restarts: a mount bumped overnight would start
wrong and say it was right, and a few shared sightings learn it again.
`reach_error` for a learned place: near its spots it says far more
than the error (6.9 cm against the carried 2 cm, in a test where the
place is 0.3 mm off).
Anchor tags: paused at the operator's word (D-070).

**Evidence:** on synthetic sightings, against the fit's own noise model
(`fiducial-tags.md` s14): front_left 22.6 cm off at the median with no
spots, 1.3 with 3 spread spots, 0.8 with 6, its claim covering 281 to 299
of 300 trials from 3 spots on. `test_camera_place.py` 7 new,
`test_tag_objects.py` 2 new; seven negative controls on a copy, each
caught; arm_vision 161 passed, 1 skipped.

**Would be overturned by:** on the real arm, a learned camera placing
tags further off than it says (then `ACROSS_SHARE`, the arm's 5 mm, or a
lens calibration error that every spot shares); learning too slowly in a
session (then keep it across restarts, with the moved rule as the guard);
a bumped camera not caught, or a still one taken to have moved (then
`GATE_SIGMAS` or `MOVED_AFTER`).

### D-075 · Assisted mode goes to look for a thing only a fixed camera has seen
*2026-11-18. Built and tested offscreen; not flown. `docs/assisted-mode.md` s18, `docs/corner-camera-direction-handoff.md` part 4.*

The operator, 2026-11-18: a step to a thing only a corner camera has seen
sends the arm to look for it with the arm camera first; if it is not
there, an alert offers to fly by hand or to look around, again as often
as asked. A rough place only aims the camera, never a grab. This changes
D-070's "/objects stays the arm camera's" for the planner on purpose.

- **Teleop reads `/objects/vicinity`, to look, never to go.** A step whose
  thing is only there gets LOOK legs: to above a spot, pointing down, from
  as high as the arm can (tilted past reach, as a GO TO), while the stick
  is held. The first spot is the rough place. The arm waits 1.5 s at each
  for the arm camera to place the thing; once it is on `/objects`, the
  step's own leg is planned from there.
- **Not found: teleop's phase `not_found`**, and PATH shows LOOK AROUND
  and FLY IT YOURSELF. LOOK AROUND is a new `/joy` button, 23
  (`assist_look`): the next ring of spots, 0.10 m further out each round,
  then the alert again, until no ring is left inside the walls. FLY IT
  YOURSELF is the assisted toggle.
- A step to a thing only roughly placed is not unreachable, and a spot
  the arm cannot look from is passed over.

**Rejected:** looking around unasked (the operator chose to be asked); a
topic of PATH's own for LOOK AROUND (contracts s1: `/joy` only); the
rough place as a step's end (half a metre out, D-070, or a few cm once
learned, D-074, on synthetic sightings: either way no place to grab); spots that follow the
rough place while looking.

**Evidence:** `test_assist.py` 8 new and `test_waypoints_panel.py` 1 new;
eleven negative controls on copies, each caught. Measured on the live
teleop (`assisted-mode.md` s18): a look with the tcp 0.12 m up, over a
rough place 0.234 m out, where a GO TO hovers at 0.09 m; ring 1 looked from above or,
past reach, tilted 15-30 degrees from up to 3 cm nearer the base. From
`src/` on a private domain: arm_teleop 962 passed, 1 skipped, and its two linters failed only on a peer's uncommitted `home_route.py`; arm_station
3198 passed, 1 skipped.

**Would be overturned by:** on the real arm, a thing near its rough place
not found from the first spot (then the height, `LOOK_CLEAR`, or the
wait, `ASSIST_LOOK_WAIT_S`); a ring missing things between its spots
(then `LOOK_RING_M`); students lost between the two buttons (then one,
or the wording); a learned place (D-074) good enough to go to (then the
rough place a step's end after all, and its error read).

### D-076 · HOME goes up, across no lower than both ends, and down into HOME
*2026-11-18. Built, and tested offscreen against the real arm's URDF; in `install/` from the station's next start (`arm_teleop` is an egg-link). Not yet run on the real arm, on the screen arm or in Gazebo.*

The user: "when homing i want to minimize the risk of hitting objects and
decor that might be in the enclosure", and, not knowing how tall they get:
"i dont care what you have to do to home as long as it doesnt break".

Nothing tells teleop where the things in the enclosure stand or how tall
they are, and HOME's old way, `plan_joint_path` round the walls, took the
straight joint-space line whenever the walls allowed it, often dragging the
tool across the floor while it was still down among them. Measured on the
URDF (the adaptive gripper, 200 random starts inside the walls with the
tool 3-8 cm up and 15-30 cm out): the tool moved more than 10 cm across
while under 8 cm in 66 of them, and 17 went more than 1 cm lower than their
start first. HOME's own pose has the tool 11.3 cm up and 22 cm out in
front, the arm's lowest part away from the base at 10.0 cm: anything
taller standing there is hit by HOME itself, whatever the way.

- **Chosen: up, across, down** (`arm_teleop/home_route.py`). The tool
  straight up from where it is, holding its orientation while the arm can
  and tilting it at most 5 deg a 5 mm step where it cannot; a joint-space
  plan between the top of that lift and the top of HOME's own column,
  keeping every link and tool corner more than 7 cm from the base axis no
  lower than the lower of the two (less 5 mm); then the column, straight
  down into HOME. The column takes the tool from 11.3 to 36.8 cm up, and
  that lowest part from 10.0 to 22.9 cm. The same 200 starts: 6 moved more
  than 10 cm across while under 8 cm, 3 went more than 1 cm below their
  start, none failed.
- **Straight, as before, from on PARK's line** (within 0.1 rad of it):
  TURN ARM ON wakes the arm at rest and the station presses HOME (D-024),
  and from this rest pose the old way is PARK's line back up, the straight
  line. The rest pose lies outside the guard, beside the table: no place
  for a new motion. And from close by: a straight line that stays no lower than both
  ends and moves the tool no more than 3 cm across.
- **The old way when the crossing cannot be planned** in 1000 RRT
  iterations: 2 of the 200, so HOME never fails where it used to succeed.
- **Rejected:** a configured "nothing is taller than X" (nobody knows X);
  the tags or a lidar scan as obstacles (they hold only what was tagged or
  scanned, and go stale when things move); a higher HOME pose (it moves
  PARK's unguarded line, which starts at HOME).

**The cost is time.** On those 200 starts the median joint travel went
from 2.54 to 5.30 rad, about twice as long at any speed; a small turn of
joint 1 at Slow went from under 600 ticks (12 s) to 1916 (38 s,
`test_set_topics.py`). Planning: a median 0.12 s of CPU; the worst went
from 3.3 to 7.0 s, a start that falls back to the old way after its
crossing gives up, with the planner on half of each tick.

**Not protected:** anything taller than where the arm crosses (no higher
than the start when the tool cannot rise); anything over the tool (it goes
straight up into it); anything on HOME's spot; and the old way's starts.
The contact stop (D-066) is still the last line.

**Evidence:** `test_home_route.py`, 34 tests, against the real arm's HOME
and rest pose from `arm_hardware`'s config, with starts found by search;
14 negative controls on a copy, each caught; the arm_teleop suite: 998 passed, 1 skipped.

**Would be overturned by:** on the real arm, the climb and descent found
too slow, or the lift's tilt swinging what the jaws hold; a thing hit on
the way; the slow fallback met often (then `CROSS_MAX_ITERS`).

**Changed 2026-11-30:** "Straight, as before, from on PARK's line" holds
only when PARK comes down that line, the line not dipping lower than the
rest pose. When it would, PARK comes down by this planner instead, aimed at
the rest pose, and HOME from the rest pose goes up and over like anywhere
else (D-044, the same date).

### D-077 · A second camera Pi, `pi3`: each camera Pi starts only the cameras whose `host` is its own
*2026-11-19. Built and tested offscreen (`8171970`); the board is set up and health-checked (`camera-pi-runbook.md` s8). No camera on it yet, and not yet in the trailer.* **The board retired 2026-12-08** with no camera on it (the user); `host: pi3` stays, unused, for another.

The user, with a second Raspberry Pi 4B (`orbitalreach-pi3`) on hand: "in
an attempt to reduce lag from cameras, i have acquired another rasp pi 4b
... help me configure the pi to maybe move a camera or two onto". A Pi 4
has one USB 2.0 connection for every camera on it, and the first Pi's is
full with the four corners at 1024x576 (`camera-pipeline.md` s7, "What
fits").

- **Chosen: a third `host`, `pi3`, after the board's own name**, and each
  camera Pi names its host in its own `ros.env`, `ARM_CAMERA_HOST`. Unset
  is `pi`, so the first Pi needs no change. `cameras.launch.py`'s
  `usb_cameras()` and `camera_watchdog.py`'s `usb_camera_ids()` keep only
  the cameras with this board's host (`test_camera_service.py` holds the
  two lists together for each host), and `run_cameras.sh` says in the
  journal which host it is. The station's registry takes `pi3` and, unlike
  `jetson`, asks it for no size of its own: its service takes ros.env's
  size, as the first Pi's does.
- **Not the hostname.** `ros.env` is where every other per-machine
  setting lives, and `station_env.sh` already exports it to the service;
  reading `hostname` in the launch would let a rename or a reflash move
  cameras with no line in any file.
- **Not `pi2`.** The board's own name, in its prompt and on the home
  router's DNS, says 3.

Not decided: which cameras move. Not built: the station's health
supervisor, the Power Switches and RESTART CAMERAS name only the first Pi
(`192.168.0.246`), and no smart plug powers the second.

Whether it lessens the lag the user sees is not measured. The lag measured
on 2026-11-16 was on the station (`camera-pipeline.md` s9, "The GUI
lagging under six feeds"), and moving cameras to a second Pi gives the
station no fewer pictures to decode; it gives cameras room on USB, which
is where s7's "Six at once" points for its dropouts.

### D-078 · The LIDAR side keeps only the slice; the cloud can remember only its last sweeps, and leaves with its tool
*2026-11-21. Built and tested offscreen, in unit tests and with the node run as a process; not yet seen from the icon.*

The user: "can we get rid of those specific views from the gui (but keep in
code in case we want to read later). i still want to keep that view that
shows the lidar slice"; "an option that when on causes the lidar to
"forget" scans as it records them, so you only see the most recent X
sweeps"; and "when switching to another end effector after using the
lidar, the most recent lidar scan stays onteh 3d sim view and cant be
cleared". `docs/lidar.md` s20.

- **The corner and overhead LIDAR views are off, and kept in code.**
  Their five entries stay in `cameras.yaml`, commented out, and
  `lidar_views.launch.xml` starts `cloud_views` only with
  `cloud_views:=true`, which the station never passes. The LIDAR side
  holds the slice view alone. Its CLEAR SCAN shows only while a tile
  there draws the cloud, so it is hidden too (2026-11-22, the user:
  "sure"); Clear scan stays in the ARM VIEW's SCAN OPTIONS. **Superseded:**
  the five cloud views of D-054's "A LIDAR side in the cameras window";
  the side itself and the slice stay. Rejected: deleting them (the user
  wants them for later); leaving the node running with no tiles (it
  sends `camera_info` for five views twice a second); moving the slice
  back to CAMERAS and dropping the LIDAR side (the user asked to keep the
  view, not to move it).
- **The cloud can remember only its last n sweeps**: 10, 50 or 200, or
  every sweep as before. They are four ticks in SCAN OPTIONS, remembered
  in `~/.config/arm_station/lidar_keep_sweeps` and sent latched on
  `/station/lidar/keep_sweeps` (`std_msgs/Int32`, 0 = every sweep). A
  sweep is one kept scan, and a point stays while any of the last n
  sweeps sees its voxel again. The counts are ESTIMATED. Rejected:
  forgetting by time (the user asked in sweeps, and a pause would then
  forget); counting stops rather than sweeps (the cloud builder does not
  know a stop, and the user's word was sweeps; worth revisiting if the
  counts mean little on the arm); a free number (the menu offers
  choices, and a count in the file that is not offered reads as every
  sweep).
- **A stopping `cloud_builder` empties the ARM VIEW.** On SIGINT or
  SIGTERM it sends an empty cloud and slice, deletes its beams, and waits
  up to 1.5 s for them to be acknowledged. Rejected: the station sending
  an empty cloud itself (a second writer on `/lidar/cloud`, whose
  publisher would count as the cloud running, offering Clear scan and
  the LIDAR side); `arm_power` sending one after the swap (the same
  second writer, from a node that does not own the topic).

**Would be overturned by:** the user wanting the views back (uncomment
the entries and pass the argument, s20); the counts meaning little in
use; stacks being stopped by SIGKILL as a rule.

### D-079 · Panel switch 6 is SCREEN MODE: the arm freezes and the panel drives the screen
*2026-11-21. Built and tested offscreen, merged into `main` on 2026-11-22
(`6e7d171`), and run once offscreen against a probe; never with the panel,
never by a child. Live at the station's next start, while `panel.yaml`'s
wiring is still October's. `docs/control-panel.md` s13 has how it behaves,
the evidence, and what that wiring does to it.*

The user: things on screen are "selectable in teh gui only via mouse";
"i still want joystick controlled mouse... maybe one of the joysticks is a
mouse and another jumps between highlightable boxes"; "we cant add any
more buttons... lets change the functionality of the bottom toggle
switch, which initially froze panel input. lets make it instead toggle
screen mode (and when screen mode is on, maybe the arm is frozen?)"; the
jump "actually intuivite to use for kids"; and the panel able to "cnotrol
lunar lander as well". Asked what replaces the panel's off, the user chose
THE SCREEN IS IN CHARGE.

**Decided:**
- **Switch 6 is SCREEN MODE.** On, the arm is frozen and the panel's
  sticks and two buttons drive the screen: the far right stick a pointer,
  the far left a jump from button to button, the middle a scroll; Open
  gripper presses, Close gripper goes back. Off, the panel flies the arm
  again. All of it is `panel.yaml`'s `screen:` section.
- **The freeze is teleop's absolute `/arm_teleop/set_halted`**, published
  by the GUI for the first time. SCREEN MODE off lets go only of a freeze
  it made; Help pressed during it keeps the arm frozen; a teleop that
  comes back unfrozen meanwhile is frozen again; a panel gone quiet leaves
  it frozen.
- **The panel's off is THE SCREEN IS IN CHARGE** (the user's choice):
  behind the PIN and kept across restarts, it now ignores the panel's
  sticks, buttons and SCREEN MODE as well as its switches 3-5, the freeze
  never. Unchecked, the panel counts whenever it is heard.
- **One pointer, two ways to move it, and the ring always on what OPEN
  will press.** A press lands where the child is looking, whichever stick
  moved it.
- **Inside the station's own windows**: the pointer is drawn by the
  station and its presses are Qt events sent to the station's widgets.
- **Rules for children**, each from a test on the station's own pages:
  one push one button, a slow repeat (never three a second), "right" the
  next in the same row, a sloppy diagonal read as meant, the ring landing
  on a page's main button or a list's first row and never on BACK, a bump
  when there is nowhere to go (s13).
- **Exploration Descent gets the panel through its stdin** while it is
  open in SCREEN MODE: one line a panel message, never waited on. No
  topic, as D-034 wanted.

**Rejected:**
- **A real system mouse** (a uinput device): it would reach RViz, the game
  and TurboWarp, but it is a device for a node of its own (invariant 5), a
  udev rule and sudo on the OptiPlex, cannot be tested offscreen, and lets
  a child wander onto the desktop. The user had no preference. It can
  come later behind the same `ScreenState`.
- **Jumping only, no pointer**: the user asked for a mouse.
- **A held button changing what a stick does**: the user's other idea.
  Three sticks give each job its own, with no chord to learn.
- **The freeze through `/joy`'s STOP**: it toggles, so a missed edge lets
  the arm go, and Help's own press, toggling too, would undo SCREEN
  MODE's freeze.
- **The ring starting on the biggest button**: the cameras window's PATH
  tab is as tall as the window. **On the one nearest the pointer**: BACK,
  after CHOOSE A MISSION, and a second press went straight back.
- **Switch 6 as both the panel's off and SCREEN MODE**: one switch, one
  job.

**What would overturn it:** children who lose the ring or cannot reach
what they need (a bigger ring, more of the page as buttons, or the system
mouse); a need to drive RViz's view or TurboWarp from the panel (the
system mouse); a teacher who needs the panel off without the PIN.

**Amended 2026-12-02: switch 6 OFF is SCREEN MODE**, and on flies the arm.
The user: "can we swtich swtich 6 from on to off funcitonarilty wise?". Done in the wiring, `flipped: [switch_6]` in
`panel.yaml`, so nothing after `panel_driver`'s message changed. A broken
wire to the switch now freezes the arm rather than letting the panel fly
it (`docs/control-panel.md` s13, "Switch 6 flipped").

**Amended 2026-12-04: Help in SCREEN MODE toggles, and its light shows
it.** The user: "can we make help button on panel work regardless of if
swtich 6 is flipped. and can you make it stay red when the estop is on".
"Help pressed during it keeps the arm frozen", above, is now one press of
a toggle: a second undoes it, and a Help there lets go of a freeze from
before SCREEN MODE, as SCREEN MODE ends. The arm stays frozen while
SCREEN MODE is on either way. The big button's light stays on while
Help's freeze is on, SCREEN MODE's own freeze left out, so each press
shows in SCREEN MODE too; E shows every freeze (`docs/control-panel.md`
s23).

### D-080 · A power cut is seen and said: the emergency stop's silence, and RESTART EVERYTHING
*2026-11-24. Built and tested offscreen on the dev laptop, on the
`power-cut` branch. Not built into `install/` on the OptiPlex, and never
run through a real power cut. The network measurement it rests on is
`docs/camera-pipeline.md` s9, "When the address goes while nodes run".*

The user: "we have an estop that currently cuts power to the whole system
(aside from the optiplex and planned control panel). when the system shuts
down, it is not automatically rebooted because the gui does not realize it
has been shut down. is there some way to have the gui detect when the
system has shut down like that (like all the plugs are not responding at
once or something) and send a prompt to the operator letting them know
everything is off and recommend they reboot the system?" Then: the router
"is behind the estop right now", which may change, but "assume it wont for
now"; the LED controller's ESP32 "is on plug that connects to lights plug";
and after the restart, "on screen arm first".

Why nothing came back: after a cut the camera Pi's plug comes back on by
itself (start-up-on-off 1), the arm's and the lights' stay off (0, both
chosen), and only the station's opening switches a plug on (D-026). The
supervisor's pings (D-046) saw each device go silent, as three WARN lines,
and the arm's said it "will reconnect by itself".

- **The supervisor decides a cut** (`health/power_cut.py`): two or more of
  the devices it pings go silent within 15 s of each other (`WINDOW_S`),
  each for 10 s (`CONFIRM_S`, at least two pings), and none while its power
  node says the station is switching it off (the arm's CHECKING or
  STOPPING; the camera Pi's CHECKING, STOPPING, WAKING or BOOTING; the
  lights' POWERING_OFF, OFF or FAILED_OFF). A device never seen answering
  is never part of one. It lasts until every device in it answers. Both
  times are ESTIMATED from Reachability's round, not measured on a cut.
- **A `power` line, first in `/station/diagnostics`**: POWER_CUT, an
  ERROR, saying what went and what is still off; then POWER_BACK, so the
  next cut is a change the MISSION LOG logs too. The log strip's one line
  is the cut.
- **THE POWER WAS CUT across the top of both windows**, above the splash
  and the SHUT DOWN page as well as the views: what went, to release the
  emergency stop when it is safe and press RESTART EVERYTHING, and what is
  still off. NOT NOW hides it for that cut; the next one shows.
- **RESTART EVERYTHING asks only what is still off, after a yes and no
  PIN** (TURN ARM ON asks none): the arm on `/station/arm/restart_request`,
  which runs the new `back_on`, the screen arm's stack first and then the
  plug, ending ON_SCREEN and never saying CONNECTING, so the GUI presses
  no HOME; the camera Pi on the new `/station/camera_pi/wake`, the opening's
  `wake`, usually nothing because its plug is back by itself; the lights'
  plug on. Never by itself: the arm's plug was set to stay off so that
  "nothing about the arm comes back until a person asks"
  (`mycobot-hardware.md` s13).
- **Built for the station's own network going with the router.** On a
  stand-in, nodes on a whitelist profile heard nothing while its address
  was gone, heard again within 0.04 s once it was back, and one started
  meanwhile never heard at all. So the supervisor decides by itself and
  keeps saying it until the cut is over, and the GUI shows it whenever it
  hears again; `back_on` reads the plug first, which nothing answers while
  the router is down, and starts no stack until every address the Fast DDS
  profile names is on the machine (`arm_power.network_ready`, up to
  `NETWORK_TIMEOUT_S`, 180 s, ESTIMATED).
- The catalog's NO CONTACT lines for the arm and the lights say they stay
  off after a power cut until a grown-up switches them back on.

**Rejected:**
- *A cut judged by the plugs not answering* (the user's own example):
  each read takes 2.3 s, all under one lock, and a plug already misses
  reads when it is only busy (`remote-power.md` s15). The pings were
  running anyway, every 5 s.
- *All devices silent, rather than two*: one not on the stop's side would
  stop it ever being said.
- *Switching back on by itself when the power returns*: the arm's plug
  stays off after an outage on purpose, and stacks started before the
  router is back never hear the station.
- *The notice inside the operations view*: the splash comes up while the
  arm's stack swaps, and hid it (a test holds this; it failed on a copy
  built that way).
- *A modal box*: it holds both windows until answered, and the first
  thing to do is at the emergency stop, not the screen.

**Known limits:** never run through a real cut, so the time from the cut
to the notice is not measured. While the router is down the notice may not
show at all (expected from the stand-in; not seen on the OptiPlex), and
shows once it is back. A station opened with the stop pressed in says
nothing here. The router failing alone, or two devices unplugged by hand
together, look the same and get the same words.

**What would overturn it:** a real cut that does not raise it, or a false
one in ordinary running (two devices silent together for 10 s); the
OptiPlex's nodes found to keep talking through a stop (the notice would
then show at once, and the network wait would be moot); or the router
moved to the station's side of the stop, which needs no change here.

### D-081 · The icon builds the workspace when `src/` has changed, and a failed start keeps its window
*2026-11-30. In `main` (`860ce76`, merged as `f25a9c6`) on
`orbitalreach-latitude`, and run there once as the icon runs it: 50 s, all
10 packages. Not yet started from the icon itself, and not on the OptiPlex,
which gets it by `git pull`. The evidence is `station-gui-testing.md` s4,
"Why a new feature stopped the icon".*

The user: "often, we would add a new feature and build, and then the icon
would stop working. can you figure out why and then fix?"

Why: `install/` is half live. Every Python package is an egg-link to
`src/` and every CMake package's launch, config, URDF and mesh file a
symlink, so an edit to an existing file is in the icon at the merge, and a
new file, node, package or dependency only once its package is built in
`~/arm_ws`. A feature usually brings both. "And build" was true too: the
session that added `enclosure_real_floor.yaml` built `arm_description`,
into a scratch overlay on its branch (the roadmap's evidence for the real
enclosure's floor), not into the `install/` an icon runs, and a missing
params file is only a WARNING to launch. The cases are listed in
`scripts/install_sync.py`. And the terminal window that should have shown
why closed with the script: GNOME Terminal's `exit-action` is `close` on
`orbitalreach-latitude` (the station host's was not read).

- **`run_station.sh` runs `scripts/install_sync.py` after sourcing ROS and
  before sourcing `install/`.** It fingerprints every file under `src/`
  (path, executable bit, contents; `__pycache__`, `.pytest_cache` and
  `.egg-info` skipped), and when that differs from the fingerprint its last
  build saved, or a package in `src/` has no folder in `install/`, it runs
  `colcon build --symlink-install` for the whole workspace, under a lock in
  `build/`. The fingerprint is taken before the build and saved only after
  one that succeeded, in `build/station_install.stamp`. A failed build is
  said, and the station starts on what was built before.
- **`run_station.sh --check` says which**: `install : up to date with src/`
  or `build due (...)`. It never builds.
- **A failed start keeps its window** until Enter (`hold_window()`): from
  `die`, or from `cleanup()` when the GUI never ran or closed with an error
  inside its first minute. Never under `--check`, never without a terminal,
  and never for 129, 130 or 143 (the window closed, Ctrl-C, `kill_sim.sh`).

**Rejected:**
- *A build after each merge, from a git hook*: hooks are not in the repo
  unless `core.hooksPath` is set, they run in the committing session's
  environment (VS Code's snap one kills Python here, exit 127,
  `station-gui-testing.md` s4), and every commit of every session would
  pay for a build. The icon's start is the one moment `install/` has to be
  right, and it runs in the icon's own environment.
- *Building only the packages that changed*: picking packages is how
  2026-10-24 failed (`arm_station` before the new `arm_interfaces`), and a
  whole build with nothing to do took 6.7 s.
- *Building at every start*: those 6.7 s on every click, for nothing; the
  fingerprint takes 0.06 s.
- *Looking only for what is missing* (entry points, `share/` files): it
  misses a new dependency in `package.xml` or `setup.py` and a changed
  message in `arm_interfaces`. The fingerprint builds more often than it
  must, which costs seconds, rather than less often, which cost the icon.
- *Refusing to start after a failed build*: what was built before is what
  ran before; the error is on the screen and the next start tries again.
- *Holding the window on any failed exit*: whether the station exits 0 on a
  normal close was not measured (run headless here, it starts its twin), so
  only a start is held.

**Known limits:** the first click after an update waits for the build: 51 s
from nothing and 50 s on `~/arm_ws` when `arm_interfaces` was rebuilt, 6.7
s with nothing to build. A build by hand saves no fingerprint, so the next
start builds again. The build is always `--symlink-install`, so a machine
whose packages were built as copies (the demo laptop's `arm_station` may
be) becomes symlinked at its first start. It installs whatever is in
`src/` then, a peer's uncommitted files included; since 2026-11-22
sessions work in worktrees, and an egg-link makes such edits live anyway.
A peer's own `colcon build` takes no lock. Only `src/` is fingerprinted;
`colcon list` found no package outside it (2026-11-30). The Power Switches
icon, `panel_keeper`, `run_robot.sh` and `run_sim.sh` still need a build by
hand. The held window was tested on a pty, not in GNOME Terminal.

**What would overturn it:** the wait on the first click after an update
proving too long for the exhibit (then build at merge time, in a clean
environment); a failed build leaving `install/` worse than before it, so
that a station which would have started does not; or the workspace going
back to copy installs, where every edit needs a build (this would still be
right, and would build after every change).


### D-082 · A plug that says OFF under a computer that came up on it is sent ON first
*2026-11-30. On branch `plug-resync`; tested against fakes only, never yet
run through the station or Power Switches on a plug. The evidence is
`remote-power.md` s15, "The camera plug said OFF with its power on".*

The user, with the camera plug visibly on and every read of it OFF: "is
there like something we co to like force plugs off/on at the beginning or
end of somethjing to ensure they are in the state we thinkthey are? cause
at least on of the plugs is actually on htough they all seem to read as
off..."

Why: after a power cut (inferred: the OptiPlex, the camera Pi and the plug
all started about 14:52), the camera plug switched its power on, as its
`start-up-on-off` of 1 asks, and answered `Data = false` to every read for
the rest of the day. SHUT DOWN (asked at 17:14, 17:25 and 22:04), its forced
off (17:15, 17:26) and Power Switches' TURN OFF (22:06) all took that for a
Pi plugged in somewhere else, refused, and left it running. One `chip-tool onoff on 1 1` at
22:18:41 put the answer right (read back `Data = true`), and the Pi went on
answering.

- **`sequence.read_plug`** reads the plug as before. When it says OFF and
  the computer behind it answers ping, it reads two uptimes: the plug's
  own (General Diagnostics `up-time`, endpoint 0) and the computer's
  (`/proc/uptime` over SSH). If the computer started within
  `CAME_UP_WITHIN_S` (120 s) after the plug did, with `UPTIME_SKEW_S` (30
  s) allowed the other way for the seconds between the two reads, it came
  up on that plug: the plug is sent ON and read again. Anything else is
  refused as before, either uptime unread included.
- **Where:** the camera Pi's RESTART CAMERAS, SHUT DOWN and forced off; the
  arm's TURN ARM OFF, forced off, and `came_up` (an arm that answers after
  the opening); Power Switches' TURN OFF and CUT POWER NOW, for the arm and
  the camera Pi. The arm's switch-on paths (`wake`, TURN ARM ON, RESTART
  EVERYTHING) already switch on a plug that reads OFF. The lights have no
  computer to disprove an OFF, and are read as before.
- **Only on that path.** The usual reads, a plug ON or a computer silent,
  read no uptime and send nothing new (tested for every sequence).

**Rejected:**
- *Forcing a plug OFF at the start or the end, to know its state*: a plug
  that is really on would cut a running computer with no halt, which can
  corrupt its card (D-023).
- *ON whenever a plug reads OFF under a computer that answers*, with no
  uptimes. It was offered to the user first, with the claim that a plug
  still reading OFF after the ON would show the computer was powered from
  somewhere else. Wrong: a plug that is really off switches on when told,
  and then reads ON as well. A Pi moved to another socket would then be
  halted by SHUT DOWN onto power nothing here can cut, and stay down until
  someone went to it.
- *Putting it right as the station opens*: the camera Pi's `wake` reads no
  plug for a Pi that answers, which saves a chip-tool run every morning.
  The first thing that needs the plug puts it right instead, for an
  uptime read, an ssh, an ON and a read more (about 8 s, ESTIMATED from
  2.3 s per chip-tool run).
- *Identify (the plug blinks) or its button*: both need a person at the
  plug.

**Known limits:** a computer powered from somewhere else that started with
its plug passes the check: the trailer's power back on, with the Pi moved
to the same strip. Then the ON goes to a plug that powers nothing, SHUT
DOWN halts the Pi, and the next opening's `wake` switches the plug on and
ends FAILED_BOOT. Both margins are ESTIMATED; the Pi's start was about 13 s
after its plug's, read once and roughly, and the Jetson's has not been
read. The reverse, a plug that says ON with its power off, has not been
seen and is not handled; the arm's and the lights' plugs (`start-up-on-off`
0) would be the ones to show it after a cut. All of this rests on one
plug's one evening.

**What would overturn it:** the plugs' uptime reads failing in use (then
nothing is put right, and the refusal stands as before); a plug that says
OFF again after a confirmed ON, with its computer still answering; or the
reverse lie seen.

### D-083 · The TOOL dropdown on a station without the real arm
*2026-12-01. On branch `sim-tool`; tested by unit tests, a node test on a
private domain against a stand-in `arm_stack.sh`, and broken copies. Not yet
run from the icon, nor seen on a screen.*

The user, with the station open on `orbitalreach-latitude`, which has no
real arm: "i started gui and i dont see any options to change end effector.
this is on laptop not connected to system -- could that be why?" Then, to
the answer that the tool could be set in `ros.env` before a start: "not
good. no like choose at startup. i want to be able to change the end
effector in sim too ya know. dont need real arm for that".

Why it was missing: nobody chose it. D-031 made `arm_power` the dropdown's
answerer, because it already did every stack swap; `run_station.sh` starts
`arm_power` (D-024) only where ros.env names the real arm and its plug; and
the dropdown is hidden until a tool is said. D-057 recorded the result for block code
("Where no arm_power runs, nothing can restart the stack with a tool")
without giving a reason for it.

- **A node of its own, `screen_tool`, not `arm_power` without a plug.**
  Every state `arm_power` has is a report on `/station/arm/power`, and the
  GUI reads any report there as `arm_power` being present: the arm's power
  button is shown from the first one, and reads TURN ARM ON once one says
  OFF (`control_panel.py`, `_draw_arm_power`).
  `screen_tool` says only the tool, on `/station/arm/tool` and
  `/station/arm/fitted_tool` alike (the arm on the screen is the only arm),
  and answers `/station/arm/tool_request` by saving the choice, as
  `arm_power` does, and running `arm_stack.sh mock` with it.
- **Started where ros.env configures no real arm** (`ARM_CONFIGURED` mock)
  **and the station runs its own stack**: an `elif` on `arm_power`'s
  start in `run_station.sh`. Not where the real arm is configured with no
  plug: that station connects the real arm at launch (D-039), and a mock
  swap would take it down.
- **It swaps only a stack `arm_stack.sh status` calls mock**, read before
  each swap. Anything else (a real stack, or none under `--no-stack`)
  changes nothing.
- **The choice is saved** in `~/.config/arm_station/tool`, as D-031's is,
  so the next start opens with it. On a machine with no real arm that file
  describes only the screen arm.
- **The PIN stays** (D-032 names the dropdown); nothing here argued for an
  exception. **The confirmation's words differ:** without the real arm it
  does not say "Only do this with that tool fitted"
  (`TOOL_CONFIRM_SCREEN`, chosen from run_station.sh's
  `ARM_STATION_REAL_ARM`).
- **Not greyed while it restarts.** The GUI greys the dropdown from
  `arm_power`'s BUSY states, and `screen_tool` reports none. A request that
  arrives during a swap is kept, and the last one is done after it.
- **With no tool said** (no saved choice, no `ARM_END_EFFECTOR`), the stack
  carries `robot.launch.xml`'s own default, and `screen_tool` says that,
  `adaptive_gripper`; `test_screen_tool.py` reads the launch file and holds
  the two together. The first change starts the screen arm the way the
  station host's screen arm starts (`arm_stack.sh`'s `select_arm`, mock):
  with the real arm's HOME and PARK, its rest poses read-only, the flange
  camera's frames, and no wrist bracket.

**Not built:** block code's "use the" on these machines, which still says
at once that the station cannot change the tool (D-057); and the dropdown
greyed during a swap.

**Rejected:** setting the tool in ros.env before a start (what the user
turned down); `arm_power` started everywhere (the GUI would show TURN ARM
ON on every laptop).

**What would overturn it:** the GUI telling an `arm_power` with no real arm
apart from one with it, which would let one node serve both; or a machine
whose screen arm must not keep its tool between starts.

### D-084 · The startup switches end where they are left, however a child flips them
*2026-12-01. On branch `switch-flips`; tested offscreen only, never yet
run on the panel, its Pi or the OptiPlex. The windows, before and after,
are `control-panel.md` s15. Written as D-083, which the laptop had
claimed at 22:02 (`c3fd7e0`, the TOOL dropdown without the real arm);
renumbered at the merge, so the commits up to `f497c3f` that say
"D-083" or "D-083 to come" mean this entry.*

The user, told that switch 1 turned back on part way through a shutdown
was harmless at worst: "i dont think we can garantee that a kid wont flick
switches a bunch when they shouldnt, so we cant assumeth switch wont be
flipped multiple times at in opportune moments. we have to account for
all".

- **A turn to off of switch 1 or 2 counts once it has held 2 s**
  (`keeper.OFF_HOLD_S`), in `panel_keeper` and the GUI alike.
- **A station a switch closed opens again** if both switches are on once
  it has closed. The GUI leaves `/run/user/<uid>/arm_station_closed_by_switch`
  as it closes after a SHUT DOWN a switch asked for, or one under way when
  a switch went off; the keeper reads it at the close.
- **A station the keeper starts is told so** (`ARM_STATION_FROM_SWITCHES=1`)
  and counts switch 1 or 2 first seen off as turned off.
- **A turn to off the OptiPlex could not see counts.** The Pi's lines say
  `asked=1` while switch 1 has been on with no computer connected and
  none has seen it on since; the keeper counts switch 1 found off with it
  as turned off, and the Pi waits up to 300 s for that computer rather
  than halting.
- **Switches 1 and 2 both on start the station**, whichever came last.
- **Switches 3, 4 and 5 act once they have stayed put 0.5 s**
  (`startup.SWITCH_SETTLE_S`), from the panel or the screen, so the views
  and the room's lights change at most twice a second.

**Rejected:**
- *Calling SHUT DOWN back when the switch comes on again*: it switches the
  arm, the cameras and the lights off one at a time through their plugs,
  and part way some are off. A close and a fresh start is the path every
  cold start already takes.
- *The keeper starting the station on any close with both switches on*: a
  station closed on the screen would reopen, against D-072's "never the
  station started again by itself", and one that fails at its start
  would be started again and again.
- *The keeper working out "closed by a switch" from having seen one go
  off*: with the real arm standing, a switch off puts up a box and starts
  nothing; turned back on, the box goes, and a later close on the screen
  would then reopen. Only the GUI knows whether SHUT DOWN began.
- *Powering off whenever the keeper first sees switch 1 off*: it ends the
  maintenance route, an OptiPlex started by its own button with switch 1
  off (the user, 2026-10-15).
- *No settle for switches 3 and 4*: flicked, every camera view and the
  room's lights flash as fast as a hand goes, past the three a second
  `MOST_FLASHES_PER_S` keeps the panel's own lights under.

**What would overturn it:** children (or the user) finding 2 s too slow
for a deliberate switch-off, or 0.5 s too slow for the feed, lights or arm
switch: both numbers are ESTIMATED, not tried by anyone at the panel. And
the halt with switch 1 on, since measured: a halted Pi 3 B+ did not wake
with GPIO 3 already low, and `scripts/panel-halt-wake`, on the Pi since
2026-12-01, makes that halt a reboot (`control-panel.md` s15).

### D-085 · Switch 1 has the screens and a standing loading screen; switch 2 only the GUI
*2026-12-02. On branch `switch1-screens`; tested offscreen only, never
yet run on the panel, its Pi, the monitors or the OptiPlex. Each move,
before and after, is `control-panel.md` s16. Overtakes D-072's "screens
and the station on switch 2".*

The user: "can we make it so that when the key swithc 1 is turned, after
it boots stuff, it also automatically turns on monitors and shows loading
screen? then switch 2 just "turns on" the gui. that way, when switch 2 is
turned off, it just goes back to loading screen and switch 1 turns
everything including monitors off..."

- **Switch 1 on: the screens on, then the loading screen** on every
  monitor, put up by `panel_keeper` itself (`ui/early_splash.py`, the
  program `run_station.sh --splash` already starts). It stands while
  switch 1 is on and no station runs.
- **Switch 2 on: the station**, which takes that loading screen over (its
  PID on the command line, `ARM_STATION_SPLASH_PID`) and ends it once its
  windows are up. The screens are asked on again at each start.
- **Switch 2 off: SHUT DOWN as before, then the loading screen again**,
  the screens left on.
- **Switch 1 off: SHUT DOWN, then the loading screen ends, the screens
  off, and the OptiPlex powers off** once `monitors.sh off` has finished
  (20 s at most), since the power-off would stop it part way.
- **With no `switch_1` in the wiring at all, the screens are switch 2's**,
  as before.

**Rejected:**
- *Switch 2 off leaving the arm, the camera Pi and the lights on until
  switch 1*: the user's "just goes back to loading screen" could mean it,
  but once the station has closed nothing runs that can switch them off,
  or show the standing arm's box (D-072). Kept as SHUT DOWN until the user
  says otherwise.
- *The loading screen left up under the station all session*, never
  ended: whether Mutter keeps it below the station's windows nobody has
  seen (`control-panel.md` s14), and if not, it would cover the station.
- *`run_station.sh` starting a second loading screen beside the keeper's*,
  as `--splash` did: two programs drawing the same screen, one of them
  never ended by the station.

**What would overturn it:** the user wanting switch 2 off to leave the
hardware on, or the loading screen to say something else while switch 2
is off; `monitors.sh` not reaching both monitors (display 2 refused D6 01
at the boot of 2026-12-02, 08:42); or GNOME blanking the screens under a
standing loading screen.

### D-086 · The camera computer holds 192.168.0.246 itself, not by the router's reservation
*2026-12-07. On branch `part-replacement`; tested against a fake camera
computer only, never yet run on a Pi. `camera-pi-runbook.md` s9.*

The user asked for a way to replace each computer in the exhibit, "with
like a script and stuff". The camera computer had its address only from
the Archer's reservation for its board's network card (`d8:3a:dd:40:01:08`,
`camera-pipeline.md` s9). The station, Power Switches, RESTART CAMERAS,
`pi_wake.sh` and its own `fastdds.xml` all name `192.168.0.246`, so a new
board, even with the old card in it, would have come up somewhere else
and been found by none of them.

- **A NetworkManager profile on the camera computer, `arm-lan`,** holds
  `192.168.0.246/24` (manual, no gateway, no DNS, priority 100), as
  `new_arm_setup.py` gives the arm `192.168.50.2` (`laptop-direct`).
  `scripts/new_camera_pi_setup.py` makes it on whatever card is in the
  board, and a card prepared by `scripts/camera_pi_prepare.sh` has it
  from the start.
- **The reservation stays** on the old card's MAC. It keeps the router
  from handing `.246` to anything else, and moving it needs the router's
  admin password, which a teacher should not need.

**Rejected:**
- *Moving the router's reservation to each new board*: a login to the
  router's page at every replacement, and a password on the teacher's
  side of the manual.
- *A search for the camera computer by the station at every start*:
  every place that names `.246` would change, for a board that changes
  once in years.

**What would overturn it:** the Archer's DHCP pool reaching `.246` with
no reservation holding it (a new router at factory settings: TP-Link's
pool is usually `.100` to `.199`, not read on this one); or a second
camera computer that needs the same treatment and a numbering of its
own.

### D-087 · The station computer is replaced from a locked kit that teachers download
*2026-12-08. Built on branch `part-replacement`; tested against a pretend
station computer and a real kit made and opened on the dev laptop, never
yet run on the station computer. `station-computer-replacement.md`.*

The user, offered a backup USB stick for the station computer's state,
2026-12-08: "instead of backup usb stick, could we make a zip or something
like an image or something that can be downlaoded by teachers so we dont
have to be there to help them re set up?", and chose the teachers' manual,
not the team's notes, for the path that starts from a new disk.

- **One file, `station-kit-<date>.gpg`,** made on the working station
  computer by `scripts/new_station_setup.py --kit`: a tar of the code (a
  git bundle), `~/.config/arm_station`, `~/.local/share/arm_station`
  (missions, tagged objects, music), chip-tool's pairing files and
  certificates, `~/.ssh`'s keys and `known_hosts`, `~/.config/monitors.xml`,
  and the restore script, locked with `gpg --symmetric` (AES-256) and a
  passphrase.
- **Kept off the public manual.** It holds the plugs' fabric key
  (`remote-power.md` s15: "Whoever has them controls the plug") and the SSH
  key the arm, the camera computer and the panel's Pi trust. The team keeps
  it on a private shared drive; the manual says to ask the team for it
  and its passphrase. **Superseded 2026-12-08:** kept in the private
  passwords repository, as a release file (amended below).
- **Restored in two stages,** as the camera computer is (D-086): the kit's
  restore script where there is internet (Ubuntu's updates, ROS 2,
  chip-tool, the voices, the offline manual), then `new_station_setup.py`
  at the exhibit (the network ports, the panel Pi's Wake-on-LAN address,
  and checks). An old disk in a new computer needs only the second.

**Rejected:**
- *A USB stick with the same contents* (the first offer): the user's point
  was that teachers fetch it themselves, without the team there.
- *A whole-disk image*: tens of GB, out of date at the first mission a
  teacher edits, and made only by taking the station down to a live USB.
- *The kit unlocked, or anywhere public*: whoever has it can switch the
  plugs and log in to the arm.

**What would overturn it:** nowhere to keep the file that teachers can
reach and the public cannot; or the station's own files (music, pictures)
growing past what is reasonable to download.

**Amended 2026-12-08: the kit is kept in the private passwords
repository, as a release file.** The user, the day the passwords went
into the private `orbital-reach/passwords` repository (`password-list.md`):
"if the kit if a set of files or whatever, maybe we put it in the private
passwords repo???". It is one file, so it goes under that repository's
Releases, not into a commit. GitHub's docs, read that day: "Each file
included in a release must be under 2 GiB"; a file added in the browser
"can be no larger than 25 MiB"; "GitHub blocks files larger than 100
MiB" pushed. A commit would also keep every old kit in the history, where
a release is deleted. The kit's size on the station is not known (none
has been made); on the dev laptop that day, the bundle `--kit` makes
(`HEAD` and `main`) measured 63 MB, and `~/.local/share/arm_station`
8.7 MB. **The cost:** the kit and its passphrase now sit behind one lock,
GitHub's access to that repository, so whoever is given it has both. The
passphrase still guards every copy that leaves GitHub (the stick, a
Downloads folder). Who is given the repository, and how: the manual's
GitHub Access page (manual `efd8330`). The overturn clause's "nowhere to
keep the file" is answered for as long as the organization has an owner.
