# Operator station — roadmap

> STATUS: FORWARD-LOOKING INTENT — nothing here is measured. Contrast with
> `docs/gazebo-physics.md`, `docs/wrist-camera.md`, `docs/teleop-jog-limits.md`,
> `docs/kinematics-fix.md` and `docs/raspberry-pi.md`, which are marked EMPIRICAL
> and record things that were actually run.

*Started September 2026.*

**This is the only file that says what is next.** If you are a fresh session picking
this project up, read this first, then `docs/station-contracts.md` before writing any
node.

## The short version

| | |
|---|---|
| What is being built | A space-themed operator station for elementary students to drive the arm through "missions" |
| Where it lives | `src/arm_station` (ament_python), plus small additions to `arm_teleop` and `arm_bringup` |
| Where it runs | **The control Pi** (Pi 4 now; Pi 5 / Jetson / a second Pi possible). WSL2 is the development host only — D-011 |
| Toolkit | PyQt5 (Qt5, apt) — see decision D-002 |
| Current phase | **P1 — Ops window + student logs** (P0 done 2026-09-17) |

## The rule for this file

A phase moves to `DONE` **only when a named test or a named demo command is cited
next to it.** "It looks finished" is not done. Anything else stays `IN PROGRESS`.
This rule exists because the repo has been bitten before by confident claims that
were not true — see `CLAUDE.md`'s note that comments are claims, not facts.

---

## P0 — Foundations · `DONE 2026-09-17`

The tracking docs, the package skeleton, and an app that starts and shows a splash.

- [x] `docs/station-roadmap.md`, `docs/station-contracts.md`, `docs/station-decisions.md`
- [x] STATUS banners on all docs, so intent is never mistaken for measurement
- [x] `CLAUDE.md` "Operator station" section
- [x] `src/arm_station` package skeleton (ament_python, following `arm_teleop`)
- [x] Theme: `resources/theme/space.qss` + `ui/theme.py`
- [x] `ShellController` — two-window and single-window layouts from the same widgets
- [x] Splash — `test_shell.py`, including that it **returns** when ready goes false
- [x] `ros/bridge.py` — rclpy executor in a thread, re-emitting as Qt signals
- [x] Ops three-panel skeleton with `arm_view_side` honoured (placeholders only)
- [x] Headless test suite

**Evidence (the rule above requires it):**

```bash
colcon test --packages-select arm_station && colcon test-result --verbose
#   -> 16 tests, 0 errors, 0 failures, 0 skipped   (2026-09-17)

QT_QPA_PLATFORM=offscreen ros2 run arm_station station --no-ros
#   -> 2 windows
QT_QPA_PLATFORM=offscreen ros2 run arm_station station --no-ros --layout single_window
#   -> 1 window
```

`test_bridge.py` is the load-bearing one: it publishes a real `/station/ready`
message from a second node and asserts it arrives as a Qt signal on the main
thread. Everything else in the GUI depends on that path working.

Also verified once on a **real WSLg display** (2026-09-17), which is the part the
headless suite cannot prove: both windows opened, the splash rendered, and
publishing a latched `/station/ready` swapped both windows to their panels. Grab
windows with python-xlib and Pillow as `docs`-adjacent scratch scripts do — one
GUI launch per round, since WSLg makes repeated launches slow.

**Implementation notes that differ from the original plan:**
- The splash is a `QStackedWidget` page, not a frameless overlay. Same visible
  behaviour, no overlay-geometry bookkeeping, and it is trivially testable.
- `--no-ros` exists so the interface can be worked on with no ROS stack running.

## P1 — Ops window + student logs · `NOT STARTED`

The user picked this first. The rviz embed is pulled in here on purpose: X11
reparenting is the riskiest unknown in the whole project and should fail early, not
in P3.

- [ ] `health/supervisor.py` — readiness from **controller state**, not process liveness
- [ ] `health/codes.py` + `resources/student_logs.yaml`, cross-checked by a test
- [ ] Log strip: expand/shrink, help button, transition-only rendering
- [ ] Real content in the three Ops panels (the layout skeleton landed in P0)
- [ ] `EmbeddedRvizView` + graceful `FallbackArmView`
- [ ] Expand/shrink via a shared `ExpandablePanel` base class
- [ ] `/arm_teleop/blocked` published by `cartesian_teleop`

**Demo when done:** `scripts/run_sim.sh`, then the splash drops exactly when
controllers go active; `pkill -f cartesian_teleop` makes "THE ARM IS NOT RESPONDING"
appear in the strip; the help button explains it.

## P2 — Mission interface · `NOT STARTED`

- [ ] `missions/` model, store, migrations, search (all Qt-free)
- [ ] Seed missions copied out on first run
- [ ] Mission select screen; options + sort dropdowns; search; visibility checkboxes
- [ ] Briefing → steps → complete flow
- [ ] Mission creation/edit page with image upload
- [ ] Hamburger menu

**Demo when done:** author a mission through the file picker, hide it, search it, run
it to MISSION ACCOMPLISHED, restart the app, it is still there.

## P3 — Control panel + mode control · `NOT STARTED`

- [ ] `/arm_teleop/set_*` absolute-set topics on `cartesian_teleop`
- [ ] `config/joy_contract.yaml` in `arm_teleop` + contract test extended
- [ ] Virtual joysticks / buttons / lit switches driven by a scheme YAML
- [ ] Mode dropdown that relayouts the panel

**Demo when done:** `scripts/run_sim.sh keyboard:=false`, then drive the arm entirely
from the on-screen panel.

## P4 — Cameras window · `NOT STARTED`

- [ ] `cameras.yaml`; `cameras.launch.py`; `camera.launch.xml` becomes a wrapper
- [ ] `arducam_wrist_macro.xacro` gains a `name` param so it can be instantiated N times
- [ ] 2–3 static cameras in the sim world
- [ ] `VideoSource` ABC + ROS implementation
- [ ] 4-up grid, laggy thumbnail strip, drag-and-drop swap, STANDBY overlay

**Demo when done:** sim with three cameras; drag one into the main pane, kill its
bridge, STANDBY appears within a second.

## P5 — Deployment + hardware seams · `NOT STARTED`

- [ ] `scripts/station_env.sh` + Fast-DDS unicast peers for the two-machine link
- [ ] `.desktop` launcher + `scripts/run_station.sh`. **A desktop icon does not
  read `~/.bashrc`**, so `run_station.sh` must source `/opt/ros/jazzy/setup.bash`
  and the workspace itself. This exact bug class shipped once already:
  `bootstrap.sh` ran rosdep before sourcing ROS, which the dev box's `.bashrc`
  hid until the first real Pi (fixed 2026-09-19). Test launchers under
  `env -i HOME="$HOME" PATH=/usr/bin:/bin`, not from a normal terminal.
- [ ] `joy_source:=keyboard|arduino|gui|none`
- [ ] `arm_teleop/arduino_teleop.py` with a fake-serial test
- [ ] `/station/mission_event` and `/station/attention` stubs
- [ ] `python3-pyqt5` added to `bootstrap.sh`

**Demo when done:** click the icon on the Pi desktop and the whole stack comes up.

---

## Open questions, not blocking P0/P1

- **Shutdown button behaviour.** Stop the ROS stack only, or `poweroff` the Pi (needs
  a polkit rule)? It is reachable by children, so it likely needs a confirm or a
  teacher gesture.
- **Attention light** on mission complete: Pi GPIO or an Arduino output.
- **Audio**: background music vs spoken mission commands — decides whether audio
  assets ship inside a mission directory.
- **Assisted mode** is where mission steps eventually drive the arm. Buttons 3–5 are
  already reserved for it (`arm_teleop_README.md`). Out of scope here; the mission
  system is the UI half of it.
