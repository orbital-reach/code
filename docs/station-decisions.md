# Operator station — decisions

> STATUS: FORWARD-LOOKING INTENT — these are choices and their reasoning, not
> measurements. Where a decision says it would be overturned by evidence, that
> evidence has not been collected yet.

*Started September 2026.*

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
*2026-09-17*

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
