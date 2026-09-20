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
| Current phase | **P2 — Mission interface**, in progress: the Qt-free data layer is done, no mission UI yet (P0 done 2026-09-17, P1 done 2026-09-19) |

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

## P1 — Ops window + student logs · `DONE 2026-09-19`

The user picked this first. **The rviz embed has been pulled back out** — see
D-012. Everything remaining here is provable with no display at all, which matters
because the Pi is normally driven over SSH.

- [x] `health/supervisor.py` — readiness from **controller state**, not process liveness
- [x] `health/codes.py` + `resources/student_logs.yaml`, cross-checked by a test
- [x] Log strip: expand/shrink, help button, transition-only rendering
- [x] Real content in the three Ops panels, **resolved by splitting it three ways**:
  MISSION LOG is the log strip (done, above); ARM VIEW is parked by D-012; MISSION
  is P2's first item. Nothing is left in P1 for this line to mean.
- [x] Expand/shrink via a shared `ExpandablePanel` base class
- [x] `/arm_teleop/blocked` published by `cartesian_teleop`, and reported in the
  strip as `ARM_AT_WALL` (D-013)

**Deferred out of P1:** `EmbeddedRvizView` + `FallbackArmView`. The `ARM VIEW` panel
keeps its placeholder until D-012 is revisited. Nothing else in P1 depends on it.

**Demo when done:** `scripts/run_sim.sh`, then the splash drops exactly when
controllers go active; `pkill -f cartesian_teleop` makes "THE ARM IS NOT RESPONDING"
appear in the strip; the help button explains it.

**Evidence so far — the supervisor half, run on the Pi 2026-09-19:**

```bash
colcon test --packages-select arm_station && colcon test-result --verbose
#   -> 84 tests, 0 errors, 0 failures, 0 skipped   (was 16 after P0)

# The demo above, minus the parts that need a display. run_sim.sh is the
# Gazebo/WSL2 form; this is its Pi equivalent.
ros2 run arm_station station_supervisor &
scripts/run_robot.sh rviz:=false keyboard:=false
#   /station/ready:  false -> true   when the controllers go active
scripts/kill_sim.sh
#   /station/ready:  true  -> false  the splash comes back
```

With the stack up, `/station/diagnostics` carried `CONTROLLERS_READY` (OK),
`ARM_READY` (OK) and `CONTROLS_DISCONNECTED` (STALE — correct, the run set
`keyboard:=false`). Killing `cartesian_teleop` produced `ARM_NOT_RESPONDING`
with `teleop_publishers=0`, **while `/station/ready` stayed true** — the
asymmetry in `assessment.is_ready` is deliberate and tested: a dead arm belongs
in the log strip, not behind a splash that would swallow a child's mission.

**A bug this found, worth not re-introducing.** The first version polled
`list_controllers` with a future carried across ticks, and returned early while
that future was pending. When `controller_manager` dies holding a request,
rclpy leaves the future pending *forever* — it never resolves and never raises.
So the supervisor believed its last good answer indefinitely: the stack was
gone and the station still reported `CONTROLLERS_READY`. The splash would never
have come back. Fixed with a timeout on the in-flight call; pinned by
`test_supervisor.py::test_an_unanswered_call_stops_being_believed`.

**Evidence — the log strip, run on the Pi 2026-09-19:**

```bash
colcon test --packages-select arm_station && colcon test-result --verbose
#   -> 112 tests, 0 errors, 0 failures, 0 skipped

ros2 run arm_station station_supervisor &
scripts/run_robot.sh rviz:=false keyboard:=false
# then the GUI against the real stack, offscreen:
#   stack up        line="CONTROLS UNPLUGGED"        level=STALE  history=3
#   teleop killed   line="THE ARM IS NOT RESPONDING" level=ERROR  history=4
```

That history count is the proof of transition-only rendering: the run took
about forty diagnostics messages at 2 Hz and produced **four** log lines. The
strip showed, in order, ALL SYSTEMS GO, ARM ONLINE, CONTROLS UNPLUGGED (correct
— the run set `keyboard:=false`, so nothing published `/joy`) and then THE ARM
IS NOT RESPONDING. The help button explained the last one in the wording from
`student_logs.yaml`, citing manual page 3.

Help is **inline, not a modal dialog** — a box to dismiss in front of a
seven-year-old mid-mission is worse UX, and a modal would be the one part of
the widget a headless test could not drive.

**A Qt trap this hit, worth not repeating.** `help_visible` first asked
`isVisible()`, which is false whenever *any* ancestor is unshown — it answers
"is this on a visible window", not "did someone open this". Every widget built
before its window is shown reports false, so `apply_findings` quietly stopped
refreshing the help text. `isHidden()` is the property that means what was
intended. `test_expanding_really_shows_it_on_a_shown_window` keeps both
meanings honest.

**Evidence — `/arm_teleop/blocked`, run on the Pi 2026-09-19:**

```bash
colcon test --packages-select arm_teleop arm_station && colcon test-result --verbose
#   -> 325 tests, 0 errors, 0 failures, 1 skipped
#      arm_station 121 (was 112); arm_teleop 204, including flake8 and pep257,
#      and 6 new tests in test_head_mode.py's "/arm_teleop/blocked" section
#      run against the shipped enclosure.yaml

ros2 run arm_station station_supervisor &
scripts/run_robot.sh rviz:=false keyboard:=false
# then /joy from a script at 20 Hz: idle 4 s, axes[2]=-1 for 8 s, zeros for 12 s,
# axes[2]=+1 for 0.6 s, with the GUI offscreen against the real stack:
#   10.72s  /arm_teleop/blocked = True       (6.6 s into the lean: at the floor)
#   10.82s  /station/diagnostics arm = ARM_AT_WALL (WARN)
#           strip: "ARM AT THE INVISIBLE WALL"  level=WARN; help cites page 4
#           12 s with no key held: no republish, still True
#   24.15s  /arm_teleop/blocked = False      (0.02 s into the back-off)
#   24.32s  /station/diagnostics arm = ARM_READY
```

`cartesian_teleop` logged **no** "holding" warning during that run. That is
expected, not a gap: at the floor the EE box clamp holds the target on the wall,
IK solves the clamped target, and nothing is ever rejected. A `blocked` that
only watched for rejections would have stayed false through the most common
case a child produces. The clamp is counted on purpose. `test_leaning_into_the_floor_blocks_until_the_arm_backs_off`
pins it.

**P1 is DONE on the Pi form of its demo.** `run_robot.sh` stood in for
`run_sim.sh`, and the GUI ran offscreen against the real stack, not on a monitor.
The splash itself was seen swapping on a real display in P0. The RViz embed
leaves P1 as a deferral (D-012), not as unfinished work.

**That last gap is now closed (2026-09-20).** The whole chain ran on this Pi
with the GUI on a real monitor over Wayland: control stack, `station_supervisor`,
a `/joy` heartbeat, then `station`. The supervisor logged `Stack READY -
releasing the splash`, `/station/ready` matched publisher-to-subscriber 1:1, and
all three subsystems reported OK with the strip reading ALL SYSTEMS GO. The
four-layer recipe and its teardown are in `docs/station-gui-testing.md` section 3.

**What that cost, and the lesson.** Most of the session went on the splash
appearing to hang. It was not hung — running `station` alone leaves the last
link of the readiness chain with nothing feeding it, and there is no message
saying so. Two things follow. A GUI that waits on a topic should say **which**
topic it is waiting for, which the splash does not yet do and P3 should fix.
And `ros2 topic info --verbose` subscription counts are the cheap way to tell
"nobody published" from "the QoS never matched" — guessing from the screen
cost far more time than checking.

## P2 — Mission interface · `IN PROGRESS`

The Qt-free half is done and tested, and **the MISSION panel is now real** — a child
can pick a mission from the library and fly it to MISSION ACCOMPLISHED. What is left
is the authoring half: nothing in the GUI yet *writes* a mission, so the edit, hide
and delete paths in `MissionStore` are still reachable only from Python.

The data layer was built before any widget on purpose: every filtering and ordering
rule is a one-line test that needs no display, which is the only way this stays
provable over SSH.

- [x] `missions/` model, store, migrations, search (all Qt-free)
- [x] Seed missions copied out on first run
- [x] `ui/pictures.py` — bounded-memory decode, fitted display, import
- [x] Wire a `MissionStore` into `OpsView.mission_panel`
- [x] Mission select screen: list, search, sort dropdown, show-hidden checkbox
- [x] Briefing → steps → complete flow, with every way back
- [ ] Per-mission options menu (edit / hide / delete) — the other half of the
      "options dropdown" line; the panel reads the library but never writes it
- [ ] Mission creation/edit page with image upload
- [ ] Hamburger menu

**Demo when done:** author a mission through the file picker, hide it, search it, run
it to MISSION ACCOMPLISHED, restart the app, it is still there.

**Evidence for what is ticked, run on the Pi 2026-09-20:**

```bash
colcon test --packages-select arm_station && colcon test-result --verbose
#   -> 206 tests, 0 errors, 0 failures, 0 skipped   (was 121 after P1)

# Seeding, exercised against the INSTALLED package, not the source tree:
source install/setup.bash
ARM_STATION_DATA=/tmp/seedtest python3 -c "
from arm_station.missions.store import MissionStore, data_root
store = MissionStore(data_root())
print(store.ensure_seeded()); print(store.ensure_seeded())"
#   -> ['first_flight', 'invisible_wall', 'satellite_panel']
#   -> []          copied once, ever
```

**Evidence — the select screen, run on the Pi 2026-09-20:**

```bash
colcon test --packages-select arm_station && colcon test-result --verbose
#   -> 226 tests, 0 errors, 0 failures, 0 skipped   (was 206)
```

Rendered offscreen against a real seeded store: the three seed missions listed with
difficulty stars, `Hardest first` reordering them 3★/2★/1★, and the show-hidden
checkbox toggling `The Invisible Wall`'s sibling in and out.

**Two decisions this made, both about children rather than Qt.** A selection that a
search filters away leaves **nothing** selected rather than jumping to the surviving
row — otherwise a child who typed and pressed Return would start a mission they never
chose. And the selection is deliberately *kept* when the filtered list still contains
it, so typing a second letter does not lose someone half-way through choosing. Both
are pinned by name in `test_mission_view.py`.

**Evidence — the flow, run on the Pi 2026-09-20:**

```bash
colcon test --packages-select arm_station && colcon test-result --verbose
#   -> 245 tests, 0 errors, 0 failures, 0 skipped   (was 226)
```

Rendered offscreen against the real seeded library: `First Flight`'s briefing, then
`STEP 1 OF 4` with the shipped artwork and its instruction text, then MISSION
ACCOMPLISHED with the gold star. The panel title tracks the mission — `MISSION`,
then `FIRST FLIGHT`, then `WELL DONE`.

**Advancing a step is a method, not a button handler.** `MissionPanel.next_step()`
and `previous_step()` are public and take no arguments, because contracts section 2
reserves `/joy` button 4 for exactly this and assisted mode will drive the same flow
from the joystick. The on-screen buttons are one caller, not the implementation — a
child on the touchscreen and a child on the controller have to end up in the same
place.

That is also why `next_step()` is a no-op on the select and complete pages, pinned by
`test_next_step_does_nothing_while_still_choosing`: button 4 will be held down while
someone browses the list, and leaning on a controller must not drop a child into a
mission they did not choose. For the same reason no page dead-ends — the completion
page has its own way back, or a child who finishes is stuck looking at a picture.

`mission_started` / `step_changed` / `mission_completed` exist so that the P5
`/station/mission_event` stub subscribes to the panel rather than reaching inside it.

**A theme trap.** Qt draws **no indicator at all** for a `QCheckBox` once the widget
has any stylesheet rule, so `Show hidden` rendered as bare text with no box. Nothing
failed and no warning appeared — it is only visible in a screenshot. Any styled
check or radio needs an explicit `::indicator` rule. Worth remembering for P3, which
is largely lit switches and buttons.

**A packaging bug this found, worth not re-introducing.** `setup.py` named
`resources/` in `package_data` but not `missions_seed/`, so `colcon build` installed
no seed missions at all. `MissionStore.ensure_seeded` then found no seed directory
and returned `[]` without complaining — its `if not self.seed_dir.is_dir()` branch is
deliberately quiet — so an **installed** station started every child with an empty
mission list. From the source tree it worked perfectly the whole time.

The suite could not catch it, and one test actively concealed it:
`test_the_real_seeds_are_copied_out_on_first_run` compares what was copied against
`SEED_DIR.iterdir()`, and when that directory is missing **both sides are empty and
the assertion passes**. A test whose two sides can vanish together is holding nothing
up.

Fixed by walking the data directories in `setup.py` instead of globbing them, so a
seed mission with a deeper image folder cannot be dropped silently either.
`test_packaging.py` runs `setup.py` with a stubbed `setuptools.setup` and asserts
every shipped data file is declared, in both directions. Reverting the fix turns 15
of its 20 tests red.

**The general shape, which outlives this bug:** every other test in `arm_station`
runs against the source tree, where data files are present whether or not the install
would carry them. Anything that resolves a path relative to `__file__` needs a test
that asserts on what `setup.py` ships, not on what the repo happens to contain.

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
