# Operator station — roadmap

> STATUS: MIXED, and the split runs down the middle of every phase. **Unticked
> checklist items are FORWARD-LOOKING INTENT. Every "Evidence" block is EMPIRICAL** —
> it records a command that was actually run, with its output, on a named machine and
> date, because this file's own rule (below) is that nothing may be ticked without
> one.
>
> The banner previously read "nothing here is measured", which stopped being true at
> P0 and was simply never updated. Contrast still holds with `docs/gazebo-physics.md`,
> `docs/wrist-camera.md`, `docs/teleop-jog-limits.md`, `docs/kinematics-fix.md`,
> `docs/raspberry-pi.md` and `docs/camera-pipeline.md`, which are measurement
> documents rather than plans carrying evidence.

*Started September 2026.*

**This is the only file that says what is next.** If you are a fresh session picking
this project up, read this first, then `docs/station-contracts.md` before writing any
node.

## The short version

| | |
|---|---|
| What is being built | A space-themed operator station for elementary students to drive the arm through "missions" |
| Where it lives | `src/arm_station` (ament_python), plus small additions to `arm_teleop` and `arm_bringup` |
| Where it runs | **The station host, in the trailer** — an x86 mini-desktop (OptiPlex 5060 SFF) as of D-015; was the Pi 4 until RViz froze it. WSL2 is the development host only — D-011 |
| Toolkit | PyQt5 (Qt5, apt) — see decision D-002 |
| Current phase | **P4** cameras DONE 2026-09-29 — all three halves: real video from the capture Pi reaches the GUI, and four sim cameras publish the contract topics — and **P5** deployment, launcher and the two-machine DDS link done. P0 2026-09-17, P1 2026-09-19, P3 2026-09-20; P2 is demo-complete with only its hamburger menu outstanding. The ARM VIEW is live RViz since 2026-09-29 (D-018); the cameras window gained simulation views on 2026-09-30 (D-019) |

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
**Revisited 2026-09-29 and DONE — D-018.** The embed is in; see "The arm view is
back" below. `FallbackArmView` became the embed's own message page rather than a
second widget.

**The panel is now a DRAWER, though, and that part is done (2026-09-20).**
`ui/arm_view.py` retracts it against whichever edge `arm_view_side` puts it on,
leaving a tab to pull it back out, and gives the freed width to the mission
panel. The arm view is the one panel whose usefulness changes minute to minute -
half the screen while lining a grasp up, none while reading instructions.

It folds **sideways**, which is why it is not the control panel's collapse: the
controls own a row and give their height back vertically, while the arm view
shares a row and has to give its width to its neighbour. The tab deliberately
stays on the edge the panel came from - an operator who retracted it on the left
looks for it on the left - so the drawer hides its body rather than being
removed from the splitter and put back.

**Nothing in the drawer knows what is inside it.** The body is whatever widget
it was handed: D-012's placeholder at first, the RViz embed since D-018, or
D-004's custom `/joint_states` view if that is ever wanted instead. `set_body` swaps it without touching the drawer,
which is the whole reason it is a drawer around a widget rather than a drawer
that draws an arm.

### The arm view is back · `DONE 2026-09-29` (D-018)

The ARM VIEW panel is the real `rviz2`, rendering inside the station on the
OptiPlex. `ui/rviz_view.py` starts it on the first `/station/ready`, finds its
window by a per-station title, and adopts it through `ui/x11.py` (ctypes on
libX11 - no new packages). It shows `station_arm.rviz`: the developer view minus
the joint-edit rings, which drive the arm without `/joy`.

- [x] The station runs on X11 whenever there is an X display (`choose_platform`)
- [x] RViz started `--fullscreen` (no menus, toolbar or docks), `use_sim_time`
  from whether `/clock` has a publisher
- [x] Withdraw, then reparent, then resize with the panel
- [x] RViz dies -> "Restarting it..." -> re-adopted 5 s later
- [x] The station dies, even by SIGKILL -> RViz dies with it (PR_SET_PDEATHSIG)
- [x] `station_arm.rviz` held to invariant 4 by `test_station_rviz.py`
- [x] Walls and scene objects drawn with `rviz:=false` in the sim (they were in
  `sim.launch.xml`'s rviz group, so the station's RViz had none)

**Evidence (2026-09-29, the OptiPlex, GNOME Wayland session, domain 77 localhost):**

```bash
colcon test --packages-select arm_station   # via pytest under env -i
#   -> 567 passed   (test_rviz_view.py: 19, test_station_rviz.py: 4)
# test_station_rviz.py pointed at view_arm.rviz instead: 2 failed - the drive
# and the tool checks catch the developer config, as they must.

scripts/run_sim.sh rviz:=false keyboard:=false
ros2 run arm_station station_supervisor
ros2 run arm_station station                 # QT_QPA_PLATFORM unset
#   the station came up as an X client (WM_CLASS "station"), so choose_platform
#   picked xcb on its own
#   rviz2 -d .../station_arm.rviz --fullscreen -t arm-station-arm-view-12509
#         --ros-args -p use_sim_time:=true    <- /clock seen, so sim time
#   xwininfo: RViz's parent is the station's window, 590x295 in the drawer
#   xwd of the Ops window: myCobot, walls, scene objects in ARM VIEW beside the
#   mission list; strip reads ALL SYSTEMS GO
#   /joy axis 0 for 5 s: joint2 0.43 -> -0.09, joint3 -1.33 -> -0.94, and the
#   next xwd showed the arm in its new pose
#   kill -9 rviz2      -> new rviz2 PID, re-adopted into "Arm Station"
#   kill -9 station    -> rviz2 gone (PDEATHSIG)
#   kill -TERM station -> station and rviz2 both gone
```

**Not measured yet:** the combined load D-015 worries about. This run had
Gazebo, four sim cameras (unwatched), the station and its RViz on one box and
nothing felt slow, but nobody took a frame rate or a CPU figure. RViz reported
31 fps in the first spike, alone. Also untested: the drawer's retract actually
unmapping RViz (it should - a hidden Qt widget unmaps its X window, and RViz's
is a child of it - but nobody clicked it). **Measured 2026-10-15** with
`xwininfo`: retracted, RViz's window is `IsUnviewable`; opened, `IsViewable`
at the panel's size. Adopting it while retracted works too (P2, "The Ops
window opens with only the mission pane out").

**The desktop icon works (2026-09-29, user-reported on the OptiPlex's
monitor): "what I saw looked great".** That is `run_station.sh` from the
session's own environment - the mock stack via `run_robot.sh`, so RViz ran with
`use_sim_time:=false`, the path the real arm will take and the one the evidence
above did not cover. The station had been closed before anything could be
inspected, so this is an operator's report, not a measurement: no PIDs, window
tree or environment were captured.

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

### The arm floats in space; a floor when the walls are off · `ON TRIAL 2026-10-13`

User request, to see how it looks: `station_arm.rviz` has a black background,
no grid (disabled, not deleted), and a starfield the GUI's bridge publishes
once, latched, on `/station/starfield` (`ros/starfield.py`, `d813ebd`). The
developers' `view_arm.rviz` is unchanged. Then, so the arm does not look
as if it floats with the walls ghosted: `enclosure_markers` adds a
translucent floor under the walls' footprint whenever the bounds are off,
and takes it away when they are on. It is in the `enclosure` namespace, so
the developers' view shows it too; it is only a picture, never in
`wall_boxes`, so Gazebo's walls are untouched.

**Evidence (2026-10-13, the OptiPlex, domain 79, mock stack):** seen in a
real `rviz2` on `station_arm.rviz` with the walls switched off over
`/arm_teleop/set_enclosure`, captured with `xwd`: the floor shows, the stars
show faintly through it. **Not yet seen** inside the running station.

## P2 — Mission interface · `IN PROGRESS`

The MISSION panel is real from end to end: a grown-up can author a mission with
pictures, and a child can pick it out of the library and fly it to MISSION
ACCOMPLISHED.

**P2's demo now passes**, and it is a test rather than a script somebody has to
remember to run — `test_p2_demo.py`. Only the hamburger menu is outstanding, and
nothing in the demo needs it.

The data layer was built before any widget on purpose: every filtering and ordering
rule is a one-line test that needs no display, which is the only way this stays
provable over SSH.

- [x] `missions/` model, store, migrations, search (all Qt-free)
- [x] Seed missions copied out on first run
- [x] `ui/pictures.py` — bounded-memory decode, fitted display, import
- [x] Wire a `MissionStore` into `OpsView.mission_panel`
- [x] Mission select screen: list, search, sort dropdown, show-hidden checkbox
- [x] Briefing → steps → complete flow, with every way back
- [x] Per-mission visibility tick boxes, and delete-with-undo behind `Options` (D-014)
- [x] Mission creation/edit page with image upload
- [ ] Hamburger menu — **deferred, not forgotten.** It is one checklist line with
      no contents ever specified, and the thing most likely to go in it is the
      shutdown button, which is still an open question below (stack only or
      `poweroff`? what stops a child pressing it?). Building it now would mean
      inventing a spec and settling that question by accident. P2's demo does not
      need it. **Superseded 2026-10-12:** the operator settled the question, and
      SHUT DOWN went on the mission pane behind a confirmation (D-025), so the
      menu has lost its likeliest content.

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

**Evidence — the write path, run on the Pi 2026-09-20:**

```bash
colcon test --packages-select arm_station && colcon test-result --verbose
#   -> 260 tests, 0 errors, 0 failures, 0 skipped   (was 245)
```

Rendered offscreen: `The Invisible Wall` unticked and correctly showing as hidden,
`Deleted "First Flight".` with a working **UNDO**, and the mission back in the list
afterwards. `MissionStore.restore` is new, and refuses to put a mission back over a
new one that has taken its id.

**A Qt trap that would have written to disk on every keystroke.** Setting a list
item's check state emits `itemChanged` exactly as a click does, so filling the list
in `refresh()` fired the visibility handler once per row — every redraw would have
rewritten every mission to disk, and a search that filtered a hidden mission out
would have silently unhidden it. Fixed with a `_populating` guard, pinned by
`test_redrawing_the_list_writes_nothing`, which compares every mission's `modified`
stamp across a retype, a re-sort and a reload.

**Evidence — the editor, and P2's own demo, run on the Pi 2026-09-20:**

```bash
colcon test --packages-select arm_station && colcon test-result --verbose
#   -> 296 tests, 0 errors, 0 failures, 0 skipped   (was 260)

python3 -m pytest test/test_p2_demo.py -q      # the demo above, executable
#   -> 2 passed
```

`test_p2_demo.py` runs the line this phase is judged by — author through the file
picker, hide it, search it, fly it to MISSION ACCOMPLISHED, restart, still there —
through the real widgets, the real store and the shipped seed missions.

**The file picker is injected, not imported.** `MissionEditor.pick_file` is a plain
callable defaulting to `QFileDialog.getOpenFileName`; tests hand in a function
returning a path. A modal is the one thing a headless test cannot drive, and this is
the only modal in the station — keeping it behind a seam is what lets the whole
authoring path be proved with no display.

**Pictures are shrunk when chosen, not when saved.** `import_picture` puts a bounded
copy in the editor's scratch directory the moment a file is picked, so a twelve-
megapixel phone photo is never held whole and a mission folder stays small enough to
carry on a USB stick. Nothing reaches the mission directory until Save, which is one
atomic swap.

**A trap the demo itself caught, which is the argument for writing it.** The first
run asserted that searching `gripper` returned exactly the authored mission. It
returned two — the shipped `satellite_panel` says "gripper" as well. The search was
right and the assertion was wrong. Worth remembering when writing any test against
the seed missions: they are real content with real words in them, not fixtures.

**A mission's words scroll when there are too many of them.** Nothing caps how
much a teacher may write in a briefing or a step, and a plain `QLabel` would
either clip - losing the end of the instructions with no sign it was ever
there - or push the picture and the NEXT button off the page. `_FlowPage` now
sizes its text to fit up to `BODY_MAX_HEIGHT` and scrolls past that, so a
one-line step still leaves no dead space above the buttons and a long briefing
still leaves the picture and the buttons where a child expects them.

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

### The welcome page: the ORBITAL REACH logo · `DONE 2026-10-15`

User request: a page in the mission pane that shows the Orbital Reach logo,
first thing at startup, with a button to the mission list. The station now
opens on it (`ui/welcome_page.py`): the logo as large as the pane allows,
CHOOSE A MISSION under it, and WELCOME as the pane's title. BACK, bottom left
of the mission list, goes back to it, so a teacher can put the logo up again
between groups. Neither way opens or closes a mission, so the lights, the
music between missions and the teacher call are left alone
(`test_the_welcome_page_and_the_list_change_nothing_else`), and `next_step`,
the method `/joy` button 4 is reserved for, does nothing on it.

**Called "welcome", never "home".** The controls already say "Go home" for
the arm's home pose (GO HOME in the ARM VIEW's ARM POSES), and a HOME
button in the mission pane would read as one that moves the arm.

The logo is `resources/branding/orbital_reach_logo.png`, cut from the user's
1672 x 940 picture to the artwork with a little sky round it. Its black sky is
made transparent and its edges faded, so it sits on the page with no box
round it (`docs/station-gui-testing.md` s4, "Lessons from the welcome page").
A new logo needs only a new PNG; a missing one draws ORBITAL REACH as text.

**Evidence (2026-10-15, the OptiPlex, offscreen):**

```bash
python3 -m pytest -v -p no:cacheprovider       # in src/arm_station
#   -> 1632 passed   (test_mission_panel.py: 39, was 31)
```

Rendered offscreen at 1280 x 800 and 1920 x 1050: the logo with no box
round it, the button under it, SHUT DOWN still top right, and BACK under the
list. Negative control on a copy of the package: with the PNG deleted,
`test_the_welcome_page_shows_the_logo` failed and the other 38 passed.
Built into `install/` (copy mode, as found) and checked from there: the
installed panel opens on the welcome page with the logo loaded. **Not yet
seen** on the station's monitor: the station running at the time of the
build (PID 18889) predates it and shows it from its next start.
**Seen 2026-10-15:** the station was restarted after the build (PID 35598
by the next check) and the user said "so far, looks good".

### The Ops window opens with only the mission pane out · `DONE 2026-10-15`

User request, the same day: when the station opens, every pane but the
mission pane is closed, and CHOOSE A MISSION brings the ARM VIEW out. So
`OpsView` starts with the arm view tucked to its tab and the controls folded
to their title row; the MISSION LOG already starts at its one-line strip,
which is as closed as it goes. CHOOSE A MISSION opens the arm view to an
even split, and never closes one already opened by its tab. The controls
stay folded until someone opens them, or a game controller picks a mode
(`request_mode` unfolds them, as before). Folded, the controls' title row
keeps TURN ARM ON / OFF (`test_the_folded_controls_still_offer_arm_power`).
BACK to the welcome page changes no pane.

**The risk was RViz, not the layout.** The arm view now starts shut, so on
a normal start RViz is adopted into a HIDDEN panel: the stack is ready long
before anyone presses CHOOSE A MISSION. That path had never run.

**Evidence (2026-10-15, the OptiPlex):**

```bash
python3 -m pytest -v -p no:cacheprovider       # in src/arm_station
#   -> 1638 passed   (test_arm_view.py: 6 new)
```

On the real X display (`xcb`), a scratch window holding the station's own
`ArmViewDrawer` and `EmbeddedRvizView` from `src/`, with a real `rviz2` on
private domain 93, read with `xwininfo` and `xwd`:

```
adopted while shut:  parent = the host, 640x480 (an unshown widget's default), IsUnviewable
drawer opened:       resized to the panel, 448x451, IsViewable
shut, opened again:  IsUnviewable, then IsViewable at 448x451
view_arm.rviz drawn, adopted shut vs adopted open (control): 448x451, mean 51.0, 0 black pixels, 597 colours - both
```

The pixels were read with the developers' `view_arm.rviz`, because the
station's is black with no grid and draws pure black with nothing
publishing (s4 of the testing doc). Negative control on a copy: without the
CHOOSE A MISSION connection, the 2 tests for it failed; without the startup
folding, 4 failed. Built into `install/` (copy mode). **Not yet seen** in
the running station on its monitor: the station running at the time
(PID 35598) predates the build.

### No picture, no picture box · `DONE 2026-10-15`

User request: a mission page with no picture showed an empty frame, 260 px
tall, above its words. The briefing, step and MISSION ACCOMPLISHED pages
now hide the picture when there is none - none chosen in Options, or one
that will not load - and the words move up. The same step page serves every
step, so it hides and shows again as a child steps through
(`test_only_the_pages_with_a_picture_show_one`). Offscreen tests only.

### Simulation missions get a tab of their own · `BUILT 2026-11-05`

User request: a tab in the mission list that groups the missions made for
the simulation. The list now opens on two tabs above its search row, **All
missions** (as before, the default) and **Simulation missions**: the
missions that bring their own scene into the SIMULATION views (D-038), the
ones with a `sim_scene` in their `mission.json`. Of the 12 seeds that is 9;
First Flight, The Invisible Wall and Satellite Panel Pickup have none, and
are on All missions only. The rule is `search.in_group`, so it stays a
one-line test like the sort and the search, and search, sort and Hidden all
work inside whichever tab is showing.

- **A teacher cannot add to the tab from Options.** The editor keeps a
  mission's scene but does not offer one (D-038), so a mission edited from
  the tab stays on it, and a new one does not belong there: saving a new
  mission from the Simulation tab turns the list to All missions, with it
  picked out. An empty Simulation tab says "There are no simulation missions
  here.", not "Ask a grown-up to make one".
- **The tab survives leaving a mission** (the list reloads, the tab is
  kept), and changing tab never picks a mission: a selection the new tab
  does not hold becomes none, the search box's rule.
- **The pane is no wider.** The tabs sit above the search row, which sets
  the pane's narrowest width (the welcome page's lesson, P2 above). Measured
  offscreen with the station's theme: the panel's minimum 341 px and the list
  page's 323 px, before and after; the tab bar asks 317 px. Its bold font is
  set on the bar, not on `::tab`: with it on `::tab` alone, the tabs were
  sized for the bar's own font, which is not bold, and drew "imulation
  mission", clipped. On the bar, they drew whole (comment in `space.qss`).

**Evidence (2026-11-05, the OptiPlex, offscreen):**

```bash
python3 -m pytest -q -p no:cacheprovider test/   # in src/arm_station
#   -> 2564 passed   (test_mission_search.py 13, was 9; test_mission_view.py 41,
#      was 31; test_mission_panel.py 44, was 42)
```

Negative controls on a copy of the package, its unbroken copy run first
(98 passed in the three files): `in_group` always true, 10 failed; the list
not passing the tab to `search.select`, 7; the tab change not connected, 7;
saving from the Simulation tab not turning to All missions, 1; the empty
Simulation tab saying `NO_MATCH_TEXT`, 1. Rendered and looked at: the
Simulation tab at 341 px wide and All missions at 520 px, both whole. Built
into `install/` (copy mode, as found) and run
from there: two tabs, 9 missions on the Simulation one. **Not yet seen** on
the station's monitor: the station running at the build (PID 104111, started
21:39:57) predates it and shows the tabs from its next start.

### Custom missions get a tab too · `BUILT 2026-11-12`

User request: "just like we have a simulation missions tab, can we have a
custom missions tab?" The list's tabs are now **All missions**, **Simulation
missions** and **Custom missions**: the last holds every mission a grown-up
made in Options, which is every mission that did not come with the station.

- **What counts as pre-made** is `MissionStore.premade()`: the id and
  `created` stamp of each seed in `missions_seed/`. Both, not the id alone,
  so a teacher's mission in a folder a later seed also names is still
  theirs. `save` keeps `created`, so a pre-made mission a teacher edited
  stays off the tab; `test_every_shipped_seed_has_its_created_stamp` holds
  the seeds to having one (all 13 do).
- **A new mission saved from the Custom tab stays on it**, picked out,
  where one saved from the Simulation tab still turns the list to All
  missions. An empty Custom tab says "No custom missions yet. Ask a
  grown-up to make one.": unlike a simulation mission, a grown-up can.
- **The pane's narrowest width is unchanged** (panel 341 px, list page 323
  px, measured offscreen with the station's theme, before and after), but
  the three tabs ask 482 px. Below that the tab bar scrolls, with Qt's
  small arrows (rendered at 341 px: "tion missions" cut at the left); at
  520 px all three show whole. Shorter labels would fit, if the arrows
  show on the trailer monitor.

**Evidence (2026-11-12, the OptiPlex, offscreen):**

```bash
python3 -m pytest -q -p no:cacheprovider test/   # in src/arm_station
#   -> 2984 passed   (the four mission files 147, was 136)
```

Negative controls on a copy of the package, its siblings symlinked beside
it, the unbroken copy run first (147 passed): the custom rule always true,
5 failed; the rule on the id alone, 1; the view not passing `premade` to
the search, 2; the empty Custom tab saying the simulation tab's words, 1;
the panel's save given a wrong `premade`, 1. **Not built into `install/`**,
so the desktop icon does not show it yet.

## P3 — Control panel + mode control · `DONE 2026-09-20`

- [x] `/arm_teleop/set_*` absolute-set topics on `cartesian_teleop`
- [x] `config/joy_contract.yaml` in `arm_teleop` + contract test extended
- [x] The scheme layer: `control/contract.py`, `control/scheme.py`,
      `resources/schemes/default.yaml` — all Qt-free
- [x] Virtual joystick / slider / button / switch widgets drawn from a scheme
- [x] `/joy` published by the station at 20 Hz, plus the arm's latched state in
- [x] Mode dropdown that relayouts the panel

**Demo when done:** `scripts/run_sim.sh keyboard:=false`, then drive the arm entirely
from the on-screen panel.

**Evidence — run on the Pi 2026-09-20, in `src/arm_teleop`:**

```bash
python3 -m pytest test/ -q
#   -> 277 passed, 1 skipped in 62s   (was 231 before P3; includes flake8+pep257)
#      test_set_topics.py        28
#      test_joy_contract.py      43
#      test_config_installed.py   3
```

That 62s is worth recording next to `docs/raspberry-pi.md` section 9: the same
suite took **5m07s** earlier the same day with the control stack and the GUI
running alongside it. Shut the stack down before testing.

**Why absolute sets rather than more toggles.** A button only knows "the other way".
An on-screen switch knows which way it wants to be, and it is drawn from the latched
state topics — so the moment either end misses an edge, a toggle leaves the switch
sitting permanently opposite the arm. The panel says what it wants; the latched
topic is still the confirmation, and the GUI never assumes a set took effect.

**Every set reaches the same private setter its button does.** That was already true
for mode, heading lock, gravity lock and the enclosure. It was **not** true for halt,
which was an inline toggle inside `_on_joy` — so adding `/arm_teleop/set_halted`
meant extracting `_set_halted` first. `test_halt_button_and_topic_agree` is what
stops that regressing into two owners of one piece of state.

**Idempotence is a requirement, not a nicety**, because a panel is free to re-send
what it believes. Re-sending a value republishes nothing and re-logs nothing —
and, in the halt case, must not keep cancelling a drag that survived the first
halt. `test_an_idempotent_halt_does_not_drop_a_drag` pins that specific side
effect, which the extraction could easily have introduced.

**P3's demo passes, against a live arm.** It cannot be a unit test the way P2's
could - it needs an arm to drive - so it is a script:

```bash
scripts/run_robot.sh rviz:=false keyboard:=false &
python3 scripts/demo_control_panel.py
#   OK  panel learned the arm is in CARTESIAN from the latched topic
#   OK  11 controls drawn for CARTESIAN
#   OK  on-screen stick moved the arm: max joint delta 0.5176 rad
#   OK  releasing stopped it: 0.00000 rad of drift over 1.5 s
#   OK  STOP pressed -> /arm_teleop/halted came back -> the switch lit
#   OK  pressed again -> halt released, switch dark
#   OK  picking HEAD did not relayout yet - the panel waits for the arm
#   OK  arm confirmed HEAD -> panel relayouted to 12 controls
```

`keyboard:=false` is load-bearing in that command: with `keyboard_teleop` also
publishing `/joy` it would prove nothing about the panel.

```bash
colcon test --packages-select arm_station && colcon test-result --verbose
#   -> 371 tests, 0 errors, 0 failures, 0 skipped   (was 296 at the end of P2)
```

**The panel's layout is data, and the data layer came first** — the same order
that worked for missions, and for the same reason: every rule is then a one-line
test that needs no display.

- `control/contract.py` reads `joy_contract.yaml` and answers "which index is
  this semantic, in this mode". Nothing else in `arm_station` knows an index.
- `control/scheme.py` reads a scheme — which controls appear, in which mode,
  driving which semantic — and validates it against the contract.
- `resources/schemes/default.yaml` is the shipped panel: 11 controls in
  CARTESIAN, 12 in HEAD, 8 in JOINT_EDIT, plus STOP, the walls switch and Go
  home drawn in every mode.

**`JoyFrame` is where the one real subtlety lives: axes are levels, buttons are
edges.** A held stick must be re-sent every tick or `cartesian_teleop` drops it
as stale; a press must go high for one cycle and then back down, or it reads as
a hold. So `axes()` can be read repeatedly and `take_buttons()` reports the
presses since the last call and forgets them. Getting that backwards gives an
arm that stops while a child is still pushing, or a toggle that latches on —
both of which read as the arm being broken. `test_joy_frame.py` pins both
directions, including that taking the buttons does not centre a stick.

**What the scheme check buys.** A typo'd semantic is the quietest bug available
here: the control draws perfectly, a child presses it, nothing happens.
`test_control_schemes.py` asserts every name in every shipped scheme exists in
the contract — and catches an axis used in the wrong mode (`head_turn` in
CARTESIAN), a reserved button being claimed, and an always-on control trying to
drive an axis, which cannot work because an axis means different things per mode.

**Three rules the panel enforces, all of them about safety rather than looks.**

*A released stick centres.* A control that held its last value would leave a
child's hand off the screen and the arm still moving. `release()` is called by
every mouse-up, leave, hide and mode change, and the demo measures it: 0.00000
rad of drift over 1.5 s after letting go.

*A switch is lit by the arm, never by the click.* Pressing STOP sends an edge
and nothing else; the button lights when `/arm_teleop/halted` comes back saying
so. Contracts section 4 already said the latched topics are the confirmation
channel. A switch that lit itself optimistically would show "walls on" over an
arm whose guard was off — a lie about a safety feature, which is worse than no
light at all.

*The panel follows the arm's mode, not the dropdown.* Picking a mode publishes
`/arm_teleop/set_mode` and waits. Relayouting on the click would put HEAD
labels over an arm still flying CARTESIAN, with every stick doing something
other than what it says.

**A layout bug only a screenshot could catch.** Sticks and sliders have fixed
sizes; buttons stretch. Putting both in one `QGridLayout` drew the sticks
clipped and let a full-width choice row overlap them — every test passed, and
the panel was unusable. Fixed by laying the axis controls out in their own row
above the button grid, and by giving the scroll area a minimum height so it
scrolls instead of squeezing. **Anything with a fixed-size custom-painted
widget needs a rendered PNG in the loop; `QWidget.grab()` is cheap and the
headless suite cannot see geometry.**

**A near-miss worth recording.** That test file first located the contract with
`parents[3]` instead of `parents[2]`, so its fixture called `pytest.skip` and
**8 of its 21 tests silently stood down** — including the load-bearing one. Same
shape as the tautological seed test from P2: a check that quietly evaluates to
nothing. Replaced the skip with a plain assertion, because the two packages live
in one repo and a missing contract is a failure, not a reason to stand down.

**The packaging bug from P2 nearly shipped again, in the other direction.**
`joy_contract.yaml` was not in `arm_teleop`'s `setup.py` `data_files`, so
`colcon build` installed nothing and `install/arm_teleop/share/arm_teleop/config/`
was empty — while every test passed, because they read the source tree. This one
would have been worse than the seed-mission version: **arm_station reads this file
out of arm_teleop's share directory**, so a package with a green test suite would
have broken a different package at runtime on the Pi. Fixed by globbing `config/`
rather than listing it, and `test_config_installed.py` now asserts every
`config/*.yaml` reaches `share/`.

Worth generalising: **anything one package reads from another package's `share/`
needs a test that asserts on `setup.py`, not on the repo.** Two of these in two
phases is a pattern, not bad luck.

**The contract is now a file, not three files and a README table.**
`arm_teleop/config/joy_contract.yaml` says what every axis and button index means,
and `test_joy_contract.py` (43 tests) asserts it against the constants the nodes
actually use, in both directions. This existed as prose while every `/joy`
publisher was Python in one package; it stops being enough when the station draws
an on-screen panel in a *different* package, because a panel that hardcoded
"button 6 is halt" would be a fourth copy of the contract, drifting silently.

The YAML carries meaning per mode, because axis indices are deliberately reused:
axis 0 is forward/back in CARTESIAN and drives the selected joint in JOINT_EDIT —
"a mode changes what the sticks MEAN, not how many there are". That reuse is
exactly why the remaining P3 item is a mode dropdown that *relayouts* the panel
rather than one fixed panel.

It records indices and meaning, **not** bindings. Which key or widget produces a
semantic is a control *scheme*, one per device, and schemes refer to the semantics
named here. Keyboard bindings stay in `keyboard_teleop.py`, where
`test_keyboard_contract.py` already holds them against these indices by driving
the real node.

Buttons 3-5 are listed as `reserved: true` — spoken for by assisted mode long
before the station existed — so nothing claims them and a panel can grey them out
rather than pretend they are free.

**Unknown values are ignored with a warning, never raised.** These topics are
reachable by anything on the network, and a typo in a shell must not take down the
node holding the arm up.

### Left and right were backwards on every stick · `FIXED 2026-09-30`

Reported on Move (Fly the hand) and Aim (Point the head): up and down were
right, left and right were reversed. It was every stick, not two. `/joy` uses
the gamepad convention, left = +1, and the keyboard follows it (`a` and the
left arrow send +1). The on-screen stick reports right = +1, because that is
what its knob is drawn from, and `ControlPanel._on_axis_pair` passed it on
unchanged. The flip now happens there, so the widget stays in screen terms.
Turn the hand and Tilt and turn flipped with the others; nobody had reported
them yet.

`test_a_stick_sends_on_the_axes_its_scheme_names` had asserted the wrong sign,
which kept the bug in place. `test_every_stick_sends_left_and_up_as_positive`
checks every stick in both modes and fails on the old code. `test_the_convention_is_the_keyboards`
reads `keyboard_teleop.AXIS_KEYS` rather than restating it.

**"Right" means the arm's right**, as if standing behind it and facing the way
it faces. That is the keyboard's meaning too. On screen it depends on the
viewpoint: RViz's default view has +y pointing to the lower right, so the arm's
right points toward the upper left of the screen.

**Evidence (2026-09-30, the OptiPlex, domain 77 localhost, mock stack):** the
real `ControlPanel` published `/joy`, and TF and `/joint_states` were read back.

```
Move pushed RIGHT  -> tcp y -0.079 -> -0.126   (the arm's right)
Move pushed UP     -> tcp x +0.187 -> +0.227   (forward, unchanged)
Aim pushed RIGHT   -> joint1 -0.454 -> -0.884  (clockwise from above)
```

### Tilt and turn follow the camera, except under a heading lock · `DONE 2026-09-30`

Asked for once the triad showed the camera frame: in Point the head, Tilt
and turn now rotate about that frame's left and up, which are the triad's
green and blue arrows. So tilt pitches the camera up or down in its own
picture, and turn pans it left or right, however the head is spun.

**Under a heading lock (Keep level, Point down) they keep the old,
heading-derived axes.** The lock owns the elevation. Turning about a rolled
camera's up would tip the head off it and fight the lock every tick, while
turning about the heading frame's up just swings the head round under it.
Tilt already fought a lock before this change and still does.

`test_camera_frame.py`: with no lock, a tilt or a turn rotates the target
about `move_basis`' left or up, and still does after joint6 spins 90 deg.
Under a lock the turn is about `basis`' up.

**Superseded 2026-10-15** ("A lock holds", below): under a lock there is no
tilt, and the turn is about world vertical. The heading frame's up is
horizontal when the head faces down, so under Point down this turn tipped
the head, and the lock slewed it back every tick: measured on the old code,
0.296 rad of turn asked and 3e-8 rad turned.

### The control triad shows each mode's own directions · `DONE 2026-09-30`

The triad is what the station's arm view offers as "which way the controls
go", so it now shows exactly that. Fly the hand gets base_link's axes, which
is the frame CARTESIAN translates in. Point the head gets the camera frame.
One joint and Going home show no triad, because they have no move controls;
in One joint the joint colouring takes over. Before this, the HEAD frame was
drawn in every mode, so in Fly the hand the arrows pointed somewhere the
stick did not go.

`test_camera_frame.py` checks, in CARTESIAN, that a push left moves the
target along the triad's own left arrow, that HEAD's triad is `move_basis`,
and that JOINT_EDIT and HOME publish a lone DELETEALL with the arrows back
after. Drawing the HEAD frame in every mode again fails 2 of those tests.
Seen in `station_arm.rviz` on the OptiPlex (mock stack, domain 77) in all
three modes.

### The arm view drops its debugging axes; the control triad grows · `DONE 2026-09-30`

`BaseAxes` and `EEAxes` are disabled in `station_arm.rviz`, but not deleted,
so `test_the_station_view_shows_everything_else` still pairs it with
`view_arm.rviz` display for display. The developer view keeps both. What
stays is the `control_frame` triad, the arrows saying where the controls go.
It is now 0.30 / 0.25 m long, with 20 mm shafts and fully opaque; it was
0.12 / 0.06 m with 6 mm shafts. The side arrows are nearly as long as forward
now, because since the camera frame the Move stick is left/right and
up/down. `test_station_rviz.py` holds the station side.

**Evidence:** a screenshot of `station_arm.rviz` on the OptiPlex (domain 77,
mock stack, HEAD): no base or tool axes, and the triad clearly visible from
the default view. The first three screenshots showed no change at all, and
the doubled test marker that settled why is described in
`station-gui-testing.md` section 4 ("Your shell and the icon can import
different copies").

### Point the head moves the way the camera sees · `DONE 2026-09-30`

Reported: with the head spun, the wrist camera's picture rolled but the Move
controls did not, so right on the stick stopped being right on the screen.
HEAD's move frame came from the heading alone, and
`control_frame.control_basis` promised that spinning joint6 could never roll
it. Correct for the frame, and wrong for an operator steering by the camera.

Now, with a camera fitted and Stay upright off, **HEAD translation follows
the wrist camera's picture** (`control_frame.camera_basis`): stick right is
image right, stick up is image up, and the slider moves along its line of
sight. The RViz triad shows the same frame. Stay upright still means true
world up. Tilt and turn are unchanged on purpose: with the head locked
facing the ground, turning about the camera's own up would tip it off the
ground and fight the lock. **Superseded the same day**: tilt and turn now
follow the camera too, except under a heading lock. See "Tilt and turn
follow the camera" above.

The camera's rotation from `tcp` comes from the URDF (`fixed_rotation`,
refusing any link a joint moves separately). It is 180 deg with the gripper
fitted and 0 deg without it, so the tip's own x/y would have been exactly
backwards in one configuration. `test_camera_frame.py` runs both, and checks
the node against a separate FK solve out to `wrist_optical_frame`, not
against the node's own rotation. Pointing translation back at the old frame
fails 2 of its tests.

**Evidence (2026-09-30, the OptiPlex, domain 77 localhost, mock stack):** the
real `ControlPanel` in Point the head. Each push is a 0.4 s stick push. The
direction of travel of `tcp` is read against `wrist_optical_frame` from TF,
which `robot_state_publisher` broadcasts independently of the teleop node.
Spin between rounds uses the panel's Spin slider:

```
spin 0, image right (-0.13,-0.99,+0.01)   left/right -1.00/+1.00 image right   up/down +1.00/-1.00 image up
spin 1, image right (-0.47,-0.85,-0.23)   left/right -1.00/+1.00               up/down +1.00/-1.00
spin 2, image right (-0.82,-0.20,-0.53)   left/right -1.00/+1.00               up/down +1.00/-1.00
cross-axis component on every push: 0.00
```

The first attempt at this measurement drove the arm into the -y wall, and
the next push's reading inherited the leftover motion. Pairing each push with
its opposite and letting it settle fixed that. **Not checked:** a real camera's
picture. This trusts that the physical camera is mounted the way the URDF
says, which the sim camera is by construction.

`arm_teleop` 351 passed, 1 skipped (`test_camera_frame.py`: 19).

### Point the head rolls with the gripper, camera or not · `DONE 2026-10-13`

Reported: in Point the head, the green and blue arrows did not turn when the
gripper spun. True wherever the description has no wrist camera, which on
the station is everywhere: `arm_stack.sh` passes `camera_mount:=none` for
every tool, and with no `wrist_optical_frame` HEAD fell back on the
heading-only frame, which never rolls (`control_frame.control_basis`). A
camera is coming, fixed to the end effector, and up on the stick should then
be up in its picture.

Now, with no camera in the description, **a pretend one fixed to the
gripper stands in** (`control_frame.gripper_camera`): it looks along the
heading and is upright at HOME, so at HOME the arrows are where they always
were, and spinning the gripper rolls left and up with it. Everything the
real camera already did follows: Stay upright still means world up, tilt and
turn follow it except under a heading lock. HOME is known at start when
`home_positions` is set, else only at the first joint state, so the pretend
camera is made then (`_make_pretend_camera`); building it from the zero pose
instead left the arrows 13 deg off at HOME, and `test_head_mode.py` caught it.
The triad's label says `gripper` rather than `camera`. When a real camera is
added to the description, its own rotation replaces the pretend one with no
further change.

**Evidence (2026-10-13, the OptiPlex, domain 79 localhost, mock stack,
`flexible_gripper`, `camera_mount:=none`):** HEAD, then 3 s on the Spin axis.
The triad's axes from TF, `base_link` to `control_frame`:

```
joint6 0.100  forward (0.555,-0.080,-0.828)  left (0.142,0.990,0.000)  up (0.819,-0.118,0.561)
joint6 0.659  forward (0.555,-0.080,-0.828)  left (0.555,0.777,0.297)  up (0.619,-0.625,0.476)
```

Left turned 32 deg for a 32 deg spin, forward did not move, and at HOME left
was level. **Not checked:** the real arm, and a push of the Move stick
watched from a camera - there is no camera on it yet.

`arm_teleop` 662 passed, 1 skipped (`test_camera_frame.py`: 46,
`test_enclosure_floor.py`: 5).

**Superseded the same day: "upright at HOME".** Reported next: "blue
direction arrow needs to point perpendicular to the top of the gripper -
right now there is an angular offset". The station's HOME points the head
straight down, where upright has no meaning: the heading frame there falls
back on a held compass direction (`sync_yaw`), world +x from a fresh start,
and the flexible gripper sits on the flange at 45 deg (`mount_yaw`), so blue
was 45 deg off both of its faces. Measured by FK at the station's HOME
(`mycobot_teleop.yaml`): blue 45.0 deg from the tcp's -x and from its -y.

Now **the pretend camera is the tcp frame itself**, read as an optical frame:
it looks along +z, and up in its picture is the tcp's -y. The flexible
gripper's tcp has the housing's axes (+x across the jaws, +y through its
thickness), and its top, the face with the rectangular boss, is -y: up
comes straight out of it. The sign was chosen because blue sat 45 deg from
-y and 135 deg from +y, and "an angular offset" reads as the 45; the boss
face as the top is a judgement, and the opposite face is one sign away in
`control_frame.gripper_camera`. Nothing depends on HOME any more, so
`_make_pretend_camera` is gone. The adaptive gripper and the bare flange
follow the same convention.

**Evidence (2026-10-13, the OptiPlex, domain 79 localhost):**
`robot_state_publisher`, `cartesian_teleop` with the station's
`home_positions` and the flexible gripper, a fixed `/joint_states` at that
HOME, and `rviz2` on `station_arm.rviz`, captured with `xwd`: from the
station's camera blue lies level, pointing out of the boss face.
`test_up_is_square_to_the_flexible_grippers_top` holds it at three spins
against a separate FK solve out to `gripper_base`, with the boss's side read
from its collision box. `test_head_mode.py`'s two translation-direction
tests now check against the move frame rather than the heading frame, which
HEAD's moves no longer use with no camera fitted. `arm_teleop` 665 passed,
1 skipped (`test_camera_frame.py`: 49).

**Superseded 2026-10-20: blue points out of the face AWAY from the boss.**
The operator: the flexible gripper is fitted half a turn from how RViz drew
it, "so the camera can see over the hump" (`docs/gripper-handoff.md`, the
mount). Drawn right, the old rule would have reversed up/down and
left/right on the real arm; the operator chose to keep the stick as it was.
So the tcp is turned half a turn back on the housing (`tcp_yaw` in
`flexible_gripper.yaml`), its axes on `link6` are what they were, and its
-y, up, is the face away from the boss. By FK, before and after: tcp turn
on `link6` +45.0 deg, up at azimuth -45.0 deg; the housing -135.0, was
+45.0. `test_up_is_square_to_the_flexible_grippers_top` now holds the
opposite face, and `test_the_housing_is_drawn_as_fitted_and_the_tcp_turned_back`
the two turns. Not seen in RViz yet, nor flown.

### A lock holds: Stay upright / Point down / Free aim, one three-way switch · `DONE 2026-10-15`

Reported by the user: Point down turned the head to the floor but did not keep
it there, and Stay upright was "completely wrong". Asked for: Stay upright
turns the head level and keeps it level, Point down keeps it facing the
floor, Free aim lets it go, and pressing one switches the other two off. The
arm moves normally otherwise: up and down, and round on its base.

**Why Point down let go: the Aim stick released it.** Read from the station's
own teleop log, 2026-10-15 (`~/.ros/log/python3_68457_*.log`; clock times
converted from its stamps):

```
18:42:29 heading lock: ground-facing. Taking it by turning joint4 -0.59 and joint5 +0.08 rad; hands off until it arrives.
18:42:31 ground-facing heading lock acquired - it will hold while you drive. Swing turns the head, nod releases it.
18:42:35 aiming the head released the heading lock - press 1 or 2 to take it again once the head is where you want it.
```

Touching nod or swing released a lock by design (the 2026-09-30 entry
below), and the nod is the Aim stick's up and down. **Why Stay upright was
wrong:** it was the gravity lock, which only changed which way the Move
controls went. The head did not move, and nothing lit it.

What changed (`cartesian_teleop`):

- **A lock holds until another is pressed.** Under one, nod, swing and tilt
  do nothing, and no point is even sent. Turn, spin and Move stay live.
- **The turn is about world vertical under a lock.** It was about the
  heading frame's up, which is horizontal for a head facing down, so under
  Point down the turn tipped the head and the lock slewed it back every
  tick. Measured on the old code: 0.296 rad of turn asked, 3e-8 rad turned.
  Now it pans a level head, or spins a downward one on the spot.
- **Stay upright is the ground-parallel lock, and it levels the moves**:
  up is world up even with the gripper spun. Point down keeps the camera's
  picture, which looking at the floor slides the gripper across it like a
  claw machine (the user's choice). The station's old Stay upright switch
  is gone; the keyboard's `g` keeps the gravity lock.
- **At the edge of reach a locked arm stops instead of tipping the head**,
  more than `LOCK_HOLD_TOL` (1 deg, a judgement) on any IK rung. Two things
  tipped it, both measured on the way: the relaxed rungs, and `_solve`'s
  joint-limit clamp, which bends even the exact rung's answer. With `joint4`
  on its stop, Stay upright driven down crept 0.03 deg a tick to 15.7 deg
  before the exact rung was held to it as well.
- **Let go at the edge, the arm stops sending.** The idle trim back onto the
  lock cannot get there, and it re-sent a point every tick (200 in 200 idle
  ticks); now it stops after one tick that gets no closer.
- **Leaving Point the head lights Free aim** (the user's choice): HOME, PARK
  and One joint move the head on purpose. A lock asked for in another mode
  is refused, not remembered.
- **Stay upright is taken from HOME now; it was refused there.** Found by
  this session's own checks, not reported: with the flexible gripper in the
  station's enclosure, levelling the head on the wrist alone swung a finger
  into a wall, through the ceiling from the screen arm's start pose (the
  walk stopped at -3.5 deg and let go) and through the +x wall from the real
  arm's HOME after 4 deg. So the button would still have looked broken.
  Taking a lock now checks the walk's whole path first, and when the
  wrist's is blocked the whole arm takes it, the tool tip settling nearby
  (`_plan_lock`, `arm_teleop_README.md`). Nothing moves if no path is clear.
  From the real HOME this is a big move: tip 12 cm back and 12 cm up, base
  27 deg, joint2 2.5 rad, by FK. **Not run on the real arm.**

On the station: the "Keep the head" row reads **Stay upright / Point down /
Free aim** (`joy_contract.yaml` labels) and is the whole switch. The gamepad's
**X is Free aim** in Point the head (it was held for this rework); A and Y are
Point down and Stay upright as before. Without X, nothing on the gamepad could
let go of a lock, now that aiming does not.

**Evidence (2026-10-15, the OptiPlex):**

- `arm_teleop` 759 passed, 1 skipped; `arm_station` 1693 passed (domain 94,
  localhost). New: `test_head_mode.py` (aiming does nothing under either
  lock, x3 controls; the turn under Point down; Stay upright up with the
  gripper spun; the edge of reach in three directions per lock; leaving
  HEAD three ways; a lock outside HEAD; the station's own arm taking each
  lock from both homes and switching, never outside the box on the way; a
  lock with no clear way moving nothing), `test_set_topics.py`,
  `test_camera_frame.py`, `test_control_panel.py`, `test_gamepad.py`.
- **Negative control on a copy** (`station-gui-testing.md` s4): HEAD's
  `cartesian_teleop.py` in an rsync copy failed 34 cases, all of them new or
  changed tests and nothing else (two only because the method they stub is
  new); the unbroken copy passed 201 of 201. On the old code a locked head
  at the edge of reach tipped 5.9, 13.0 and 57.6 deg, and three more cases
  never came to rest.
- **The station's own panel against a mock stack** (`robot.launch.xml`,
  flexible gripper, domain 93 localhost, offscreen `ControlPanel` and
  `StationBridge`, lock from `/arm_teleop/heading_lock`, elevation from TF
  `base_link` -> `tcp`; the worst reading during each push, not only after;
  the third run - see `station-gui-testing.md` s4, "Lessons from the head
  locks", for what the first two got wrong):

```
start pose, -55.88 deg       row Stay upright / Point down / Free aim, Free aim lit; no Stay upright switch
press Stay upright           ground-parallel, lit, +0.00 deg (whole arm: joint2 +1.23 rad)
  down 2 s, spin 3 s         -50.1 mm, 0.00 mm sideways; gripper spun 32.4 deg; 0.00 deg off level
  up 2 s, down 2 s (spun)    +51.6 mm, -52.1 mm, 0.00 mm sideways, 0.00 deg off level
  nod +1, tilt +1, 2 s each  lock kept, 0.00 deg off level
press Point down             ground-facing, lit, -90.00 deg
  nod, swing, tilt +-1 2 s   lock kept and lit every time, 0.00 deg off
  back, left, picture-up     10.3, 6.5, 46.0 mm, 0.00 deg off
  turn +1 2 s                21.6 deg about vertical, 0.00 deg off
press Free aim               none, lit; nod +1 2 s: -90.00 -> -68.80 deg
Point down, then Go home     HOME: lock none; back in HEAD, Free aim lit
```

**Not yet:** on the real arm, or clicked from the icon. `install/` has it
(copy build); a station already running keeps the old code until restarted.

### Point the head gets its lock buttons, and a startup crash is fixed · `DONE 2026-09-30`

Reported: Point the head had no buttons to aim the head at the ground. The
"Keep the hand" row (Keep level / Point down / Free aim) was there, but in Fly
the hand. `cartesian_teleop` applies a heading lock only in HEAD, and in
CARTESIAN it logs `heading locks only apply in HEAD mode` and waits, so the
buttons did nothing a child could see. The row is now "Keep the head", in HEAD
only.

**The row could never have lit.** The arm reported its lock nowhere, and the
lock also releases itself: touching the nod or swing drops it, and so does a
pose that cannot reach it. (**Superseded 2026-10-15**, "A lock holds", above:
nod and swing no longer release it; leaving HEAD does.) `cartesian_teleop` now latches
`/arm_teleop/heading_lock`, republished on every change including those two,
and the row lights only from that. The panel also forgot a lit choice on
relayout, which never showed because nothing had ever lit one. It remembers it
now.

**Found while checking it: a mode switch before the first `/joint_states`
killed `cartesian_teleop`.** The station's own mode request did it on the mock
stack:

```
TypeError: 'NoneType' object is not iterable
```

The traceback runs `_on_set_mode` -> `_set_mode` -> `_reseed_target` ->
`_fk(self.q_cmd)` with `q_cmd` still `None`. The node dies, and the arm with
it. The station opens that window: it draws its panel on the latched
`/arm_teleop/mode`, which exists before any joint state. Probing every request
against an unseeded node found three crashers with the one cause: `set_mode
HEAD` (or CARTESIAN), `/joy` button 11 (Look mode, the `m` key), and a heading
lock straight after either. `_reseed_target` is now a no-op until the first
joint state, which seeds the target itself, as the startup code already
assumed. A lock asked for in that window is refused, not remembered, because a
remembered lock would light Point down over a head that is not pointing down.
`test_set_topics.py` sends every set topic and all 15 buttons to an unseeded
node; with the guard removed, 4 of them fail.

**Evidence (2026-09-30, the OptiPlex, domain 77 localhost, mock stack):** the
real `ControlPanel` and `StationBridge` were run offscreen against it.

```
mode dropdown -> HEAD                   arm: "mode: CARTESIAN -> HEAD"
"Keep the head" row                     Keep level / Point down / Free aim, Free aim lit
press Point down                        arm: "heading lock: ground-facing. Taking it by
                                        turning joint4 -0.59 and joint5 +0.08 rad"
                                        /arm_teleop/heading_lock = ground-facing; Point down lit
nudge Aim                               arm: "aiming the head released the heading lock"
                                        /arm_teleop/heading_lock = none; Free aim lit
```

`arm_station` 742 passed; `arm_teleop` 332 passed, 1 skipped, with flake8 and
pep257 clean.

### Pick a joint, and see which one · `DONE 2026-09-30`

In JOINT_EDIT the panel had only "Joint before" and "Next joint". A child had
to press through every joint to reach one, and nothing on screen said which
joint was selected. Both are fixed, and the arm is now colored to match.

- [x] **One button per joint** (`joint_picker`, a new scheme kind), numbered
  base first and filled with that joint's color. It replaces the two stepping
  buttons in `default.yaml`; the keyboard's `[` and `]` still step through.
- [x] **Lit by the arm.** A press asks on `/arm_teleop/select_joint`, the request
  topic `joint_edit_markers` already used, and the button lights only when
  `/arm_teleop/selected_joint` comes back. That is the same rule as every switch
  here. The selection can also come from the keyboard or from RViz, and the lit
  button follows it either way.
- [x] **The arm is colored to match**: `arm_teleop/joint_highlight.py`. In
  JOINT_EDIT each link is tinted with the color of the chain joint that moves
  it, so the whole gripper is joint6's color. The selected joint's links are in
  full color and the rest dimmed. A translucent sphere and a ring about its axis
  mark the selected joint. Outside JOINT_EDIT it draws nothing at all.
- [x] **One palette**, `arm_teleop/config/joint_colors.yaml`, read by both sides
  and assigned by position in the chain, so a 5- or 7-DOF arm needs no edit. No
  red, because red is STOP.

**Why not /joy.** `/joy` has only "previous" and "next". Faking a direct choice
by pressing "next" N times would race the arm's own answer. Selecting a joint
drives nothing, so a request topic like the `set_*` ones fits, and invariant 4
is unaffected.

**Why the ring and not only the sphere.** On the myCobot 280, joint1 and joint2
share one origin exactly (`joint_edit_markers`' docstring has the measurement).
A sphere alone looks the same for both. The ring shows which way the joint
turns, and that is what differs. `test_joint1_and_joint2_are_told_apart_by_their_rings`
compares the two in `base_link`. In each marker's own frame they are the same
circle, and the first version of that test got this wrong.

**How the tint works.** RViz's RobotModel cannot be recolored at runtime, so
each tinted link is a second copy of its own visual mesh, frame-locked to the
link, with embedded materials off. It is drawn 1.5% larger (`GROW`), because two
identical meshes in one place z-fight.

**Evidence (2026-09-30, the OptiPlex, domain 77 localhost, mock stack):**

```bash
python3 -m pytest test/ -q        # in src/arm_station, snap vars unset
#   -> 715 passed   (test_joint_picker.py: 28)
python3 -m pytest test/ -q        # in src/arm_teleop
#   -> 304 passed, 1 skipped   (test_joint_highlight.py: 22; flake8, pep257 clean)

ros2 launch arm_bringup robot.launch.xml rviz:=false keyboard:=false
rviz2 -d src/arm_description/rviz/station_arm.rviz
# /arm_teleop/select_joint joint2 -> mode JOINT_EDIT, selected_joint joint2
#   xwd of RViz: every link in its joint's color, link2 bright yellow, the
#   others dimmed, a yellow ring in the vertical plane at the shoulder
# joint1 -> an orange ring, horizontal, around the column
# CARTESIAN (before any selection) -> the plain grey arm, nothing extra
```

Breaking the code on purpose turned the new tests red, as it should. A picker
that lit itself on the click failed 1 test. Shifting the station's palette by
one joint failed 4. Walking fixed joints into the list failed 3.

**Tuned by eye, once.** At `DIM_MIX = 0.45` the green and cyan links looked
nearly as bright as a selected blue one in RViz, so the selected part did not
stand out. It is now 0.70.

**Not yet seen:** the buttons in the real station window, beside its embedded
RViz. The panel was rendered offscreen, and the RViz half was shot in a
standalone `rviz2` on the station's config. `arm_station` was rebuilt at 10:00 so
the icon has it; that package installs as a copy, not a symlink
(`station-gui-testing.md` section 4).

### The panel laid out like a controller (2026-10-20)

The operator: the buttons looked "like all the buttons were just dumped in
the panel". Rendered at the station's 1280 x 800 window, that was true: the
sticks were packed at the left with the right half empty, the button rows
stretched to 400 px bars, "Keep the head" and "Speed" pushed their rows to
different starting points, STOP looked like any other button and sat behind
Done in One joint, and the Speed row was below the fold, needing a scroll.

Now (`ui/control_panel.py`'s docstring): each stick shares a box with the
slider after it in the scheme, spread evenly on the left; the buttons are a
350 px column on the right, at most two to a row, captions above their rows,
the always-on ones at its top under a bigger red STOP; the mode's own buttons
go under a line. Too narrow for both, the column goes under the sticks.
Nothing in the scheme or on `/joy` changed.

**Evidence (offscreen, the OptiPlex, 2026-10-20):**

```bash
cd src/arm_station && python3 -m pytest test/ -q   # snap variables unset, s4
#   -> 1726 passed   (12 new in test_control_panel.py's "how it is laid out")
```

The new tests, run against a copy of the old code (`git archive HEAD`), fail
11 of 12, though 4 of those only because the old panel has no `side_by_side`.
The 7 real catches: STOP moving between modes and being no bigger than Go
home, a scroll at 350 px tall in every mode, the ungrouped sticks, and
captions at different heights. The twelfth, the lit choice being no wider
than the others, passes on the old full-width rows; it failed on a copy with
the choice buttons' narrower padding removed (121 px against 110). At 1260 px
Point the head's sticks need 853 px, and fit beside the column with 23 px
spare.

**Not yet seen:** on the station's monitor. Rendered offscreen only.

## P4 — Cameras window · `DONE` 2026-09-29

**All three halves done: station, hardware, simulator.** They are listed separately
below rather than left implicit, because a checklist that mixes "done" with
"unverifiable from this machine" is how a phase gets called finished when it is not.

Each half cites its own evidence below. The shortest demo of the whole thing:
`ros2 launch arm_gazebo sim.launch.xml rviz:=false` gives four live sim cameras on
the contract topics, and `arm-cameras.service` on the capture Pi gives two real ones
over Ethernet — the same six tiles either way, and the station cannot tell which
produced them.

**Every camera now follows contracts section 5 completely**, topic and frame. The
wrist camera was the last exception and was brought in on 2026-09-29 — see the
simulator half.

**The original framing here was wrong and is worth saying so.** This said the
remaining work was "WSL2 work" because Gazebo does not run on the Pi — which quietly
assumed the only way to get more than one camera was to simulate them. Two real
cameras on the capture Pi settled the same questions on 2026-09-28, with no Gazebo
involved. The simulator half is still genuinely WSL2 work, but it was never the thing
blocking P4.

Station side, all provable headless and done:

- [x] `arm_description/config/cameras/cameras.yaml` — the camera registry
- [x] `cameras/registry.py` — `Camera` records, contract topic names, and
      `Liveness` judged from `camera_info` age
- [x] Camera feeds and `camera_info` subscribed in `ros/bridge.py`, converted to
      `QImage` at the boundary
- [x] 4-up grid, thumbnail strip, swap / promote, STANDBY and WAITING overlays
- [x] Real mouse drag-and-drop between the grid and the strip
- [x] Enlarge one camera to fill the window, and restore

Hardware side, done 2026-09-28 — **this is the half that was missing, and it turned
out not to need the simulator at all**:

- [x] `cameras.launch.py` (D-009); `camera.launch.xml` becomes a wrapper
- [x] Two real cameras on the capture Pi, publishing the contract topics
- [x] The whole path: cameras → hub → Pi → Ethernet → station GUI
- [x] `transport` per camera, and the station decodes JPEG (D-017)

Simulator side, **done**:

- [x] `arducam_wrist_macro.xacro` gains a `prefix` param so it can be instantiated N times
- [x] 2–3 static cameras in the sim world
- [x] `/wrist_camera/*` migrates to `/cameras/wrist/*`

**Wrist migration done 2026-09-29.** The Gazebo sensor, the bridge defaults, the
chooser's arg defaults and the RViz panel all name `/cameras/wrist/*`; nothing in any
launch file or RViz config still names `/wrist_camera/*`, which
`test_no_launch_file_still_names_the_old_wrist_topics` pins. All four sim cameras
measured together on the OptiPlex:

```
/cameras/wrist/image_raw        6.65 Hz   320x240 rgb8   180 distinct byte values
/cameras/side_right/image_raw   9.99 Hz   320x240 rgb8   168 distinct byte values
/cameras/front/image_raw       10.74 Hz   320x240 rgb8   190 distinct byte values
/cameras/wide/image_raw        10.13 Hz   400x300 rgb8   222 distinct byte values
```

The wrist's lower and more variable rate is four cameras rendering on the CPU at once
— `gpu_render` is off by default, and `always_on` is 0 precisely so unwatched cameras
cost nothing. Worth remembering before reading anything into a sim frame rate.

**The frames were reconciled too, 2026-09-29.** The wrist camera stamped
`camera_optical_frame` where `<id>_optical_frame` requires `wrist_optical_frame`, so
`registry.Camera.frame_id` disagreed with what actually arrived. Nothing consumed
`frame_id`, which is exactly why it could sit there unnoticed.

Fixing it was a choice between two naming schemes, not a rename. The wrist macro's
`prefix` parameter (added days earlier so the mount could be instantiated more than
once) built `${prefix}camera_link`, which at `prefix="wrist_"` gives
`wrist_camera_optical_frame` — close to the contract but not it.

**The contract won, and `prefix` became `id`.** Both macros now name everything
`${id}_camera_link` / `${id}_optical_frame`, so there is one naming rule for every
camera in the robot. The reasoning: contracts section 5 is a frozen seam and
`registry.py` already derived frames that way, five of six cameras already followed
it, and `wrist_camera_optical_frame` beside `front_optical_frame` would break anything
computing a frame from an id. A convention added for reuse can bend; a contract other
code is written against should not.

Reached `arm.gazebo.xacro`, `arducam_wrist_macro.xacro`, `camera.launch.xml`,
`arducam_wrist.yaml`, `docs/wrist-camera.md` and 12 assertions in
`test_camera_mount.py`. `test_the_wrist_camera_stamps_the_contract_frame` pins it,
including that the old name is *gone* rather than merely joined.

**Static cameras done 2026-09-29.** `arducam_static_macro.xacro` places one camera
per `source: sim` entry in `cameras.yaml` other than the wrist — today `side_right`,
`front` and `wide` — and `sim.launch.xml` bridges each out of Gazebo. Measured on the
OptiPlex with `ros2 launch arm_gazebo sim.launch.xml rviz:=false`:

```
/cameras/side_right/image_raw   9.99 Hz   320x240 rgb8   168 distinct byte values
/cameras/front/image_raw       10.74 Hz   320x240 rgb8   190 distinct byte values
/cameras/wide/image_raw        10.13 Hz   400x300 rgb8   222 distinct byte values
```

All six topics exact, each `camera_info` stamping `<id>_optical_frame`. The distinct
byte counts are there because "publishing" and "showing a picture" are different
claims and a blank feed satisfies the first — these are real renders, not grey frames.

Guarded by `arm_gazebo/test/test_sim_cameras.py` (14 tests), which holds `cameras.yaml`,
`arm.urdf.xacro` and `sim.launch.xml` against each other in both directions. A camera
missing from any one of the three shows as a tile stuck on STANDBY, and the three
failures are indistinguishable from the GUI.

**`sim_cameras` defaults to `none` in the description and `enclosure` in the sim
launch** — the same split `camera_mount` uses, because MoveIt builds the description
with no xacro mappings and should not plan around camera links that exist only in
simulation.

This was marked "not verifiable from either real host" on the reasoning that Gazebo
does not run on the Pi. True of the Pi, and it stopped being true of the station when
D-015 moved it to x86 — the claim simply was not revisited. **Measured 2026-09-29:**
Gazebo Sim 8.15.0 runs on the OptiPlex, `/dev/dri/card1` exists, Mesa reports OpenGL
4.6 on the UHD 630, and `scripts/run_sim.sh rviz:=false keyboard:=false` published
`/wrist_camera/image_raw` at 10.01 Hz with real pixels. So this work needs no WSL2
machine and can be done wherever the rest is.

**Evidence — the first end-to-end run, 2026-09-28:**

```bash
# on the camera Pi
ros2 launch arm_bringup camera.launch.xml source:=usb    # two nodes, one command
# on the OptiPlex
ros2 topic hz /cameras/overhead/image_raw
#   -> 9.26 fps, 0.92 MB/frame, ~74 Mbps per camera (640x480 rgb8)
```

Both cameras rendered live in the camera window with the other four showing STANDBY,
captured offscreen with `QWidget.grab()`. **Killing one driver node dropped that tile
to STANDBY within `STALE_AFTER_S` while the other kept running** — which is P4's demo
(`test_a_feed_that_dies_falls_back_to_standby`) executing against real hardware over a
real network instead of a stepped clock.

```bash
colcon test --packages-select arm_bringup && colcon test-result
#   -> 39 tests, 0 errors, 0 failures   (the package had no tests before, only lint)
#      test_camera_launch.py  26
colcon test --packages-select arm_station
#   -> 544 tests, 0 errors, 0 failures   (was 425 at the end of P4's station half)
```

`test_camera_launch.py` is **the first test in this repo to assert on any launch
file's camera content**, and it holds `cameras.launch.py`'s own YAML parser against
`arm_station`'s registry in both directions — the `test_joy_contract.py` shape. The
launch file parses `cameras.yaml` itself rather than importing the registry, because
that import would make `arm_bringup` depend on `arm_station` and so on
`python3-pyqt5`: Qt on the capture Pi to read a YAML file.

**The station needed no change to accept cameras from another machine.** Nothing
outside the registry's own validation reads a camera's `source`, so it was already
right for a producer on a different host. Worth knowing before anyone plans that work.

**Two traps this cost, both the same shape as earlier phases.**

`camera.launch.xml` could only ever start **one** camera — its node was
`name="wrist_camera" namespace="wrist_camera"`, both literal, so a second include
collided on node names. That is what D-009 exists for, and
`test_no_two_nodes_share_a_name` now pins it.

And the new test file briefly passed against a **stale** compile of the launch file:
`importlib.util.spec_from_file_location` + `exec_module` consults `__pycache__`, and
rewriting the source inside one mtime tick got the old bytecode back. It now compiles
from source text every time. Same family as P2's tautological seed test and P3's
`parents[3]` skip — **a check that quietly evaluates to nothing, or to the wrong
thing, is holding nothing up.**

**MJPEG end to end is now measured too (2026-09-29), and raw was a scaffold.**
`gscam` over `v4l2src ! image/jpeg ! jpegparse` carries each camera's own JPEG
untouched; the station decodes it (D-017). Against the raw run above: **~16 Mbps per
camera at 1600x1200 and ~17 fps, against ~74 Mbps at 640x480 and 9.26 fps** — 4.6x
less bandwidth for 1.8x the frame rate at 6.25x the pixels, at 20-21% of one Pi core
per camera. Five cameras project to ~80 Mbps. `docs/camera-pipeline.md` section 11.

`usb_cam` was tried first and abandoned: it advertised the right mode, published the
right type at a healthy rate, and emitted structurally valid JPEGs that decoded to
~95% solid green. **Check a picture, not a rate** — section 4 of
`docs/camera-pi-runbook.md` has the elimination order that found it.

**The launch file itself is verified on the capture Pi (2026-09-29)**, which is what
closes this half rather than a scratch script:

```bash
ros2 launch arm_bringup camera.launch.xml source:=usb
#   -> 2 gscam nodes, 0 v4l2 nodes, /dev/video0 and /dev/video2
#      all four contract topics exact, no camera/ sub-namespace leaking
#      18.3 fps; both tiles live in the GUI, the other four STANDBY
#      killing one node -> that tile STANDBY, the other keeps running
```

That last line is P4's demo — `test_a_feed_that_dies_falls_back_to_standby` — running
against real hardware over a real network. It also proved the one thing
`test_camera_launch.py` cannot: that the remappings survive a launch `Node` action.
gscam publishes under a `camera/` sub-namespace of its own, and **only a full-name
remap moves the compressed topic**; remapping the base moves `camera_info` and leaves
the pictures where they were.

**Demo when done:** sim with three cameras; drag one into the main pane, kill its
bridge, STANDBY appears within a second. **The second half of that demo already
passes** — `test_camera_view.py::test_a_feed_that_dies_falls_back_to_standby`
steps a clock past `STALE_AFTER_S` and asserts the overlay. What is missing is a
sim with three cameras to point it at.

**Evidence, run on the Pi 2026-09-20:**

```bash
colcon test --packages-select arm_station && colcon test-result --verbose
#   -> 425 tests, 0 errors, 0 failures, 0 skipped   (was 371 at the end of P3)
#      test_camera_registry.py  26
#      test_camera_view.py      24
#      test_bridge.py            4 more, real ROS round trips for frames and info
```

Rendered offscreen against the shipped registry: `overhead` and `side_left` showing
frames, `wrist` showing **STANDBY** — which is correct, and is the migration being
visible rather than hidden. `camera.launch.xml` still publishes `/wrist_camera/*`,
not the contract's `/cameras/wrist/*`, and the overlay is exactly what should
happen to a camera that is declared but not publishing.

**Liveness is judged from `camera_info`, never from images**, per contracts section
5: same publisher, same rate, ~200 bytes, no JPEG decode. That matters here more
than anywhere else, because this window may be watching four feeds at once on a
board that is already short of headroom.

It also buys a distinction worth having. A feed whose pictures stall while its info
keeps arriving is a **rendering** problem, not a dead camera, so it says WAITING and
**keeps its last frame**. A feed whose info has stopped says STANDBY and **drops**
it — a frozen picture of the arm somewhere it no longer is reads as the arm having
stopped there, which is worse than showing nothing.

**The registry declares six cameras against four grid slots, on purpose.** With
three, every camera fitted in the grid, the thumbnail strip was empty, and
dragging one INTO the grid could not be reached at all - the feature existed and
was untestable by hand. Two cameras always living in the strip is what makes the
interaction available. Sizing the registry so a feature is reachable is part of
building the feature.

**Since 2026-11-19 the grid opens six-up** ("Six cameras at once when the
station opens", below). CAMERAS keeps three in its strip and SIMULATION two,
but LIDAR's six views all fit, so on that side a tap-up is out of reach until
CAMERAS AT ONCE is set to 4 or 2. Dragging one big tile onto another still
swaps them.

(All six are declared but none publish yet, so they show STANDBY until P4's
simulator half lands. That is the overlay doing its job.)

**Drag-and-drop is now real, and it is still one caller of `swap()`.** Until
2026-09-20 only tap-to-promote existed; the `swap()`/`promote()` machinery was
written and tested but nothing dragged. `CameraTile` is now both a drag source
and a drop target, and `dropEvent` does exactly one thing: emit
`dropped_on(dragged, target)`, which the panel turns into a `swap`. Every rule
about what rearranging *means* stays in the tested method.

**A drag must not eat a tap.** The press is only remembered, not acted on; a
drag starts once the pointer has travelled `QApplication.startDragDistance()`,
and a release before that is a click. Without that threshold every slightly
unsteady tap — which is most taps, by a child, on a touchscreen — would begin a
drag and the tap would never arrive. `test_a_press_and_release_without_moving_is_a_click`
pins it.

**The drag carries a private mime type**, `application/x-arm-station-camera`,
not `text/plain`. A file dragged from a browser onto the camera window must not
rearrange it, and `test_a_drop_of_something_else_is_ignored` asserts that.

**Enlarging is a view state, not a rearrangement.** `set_enlarged` does not
touch `_order`, so restoring puts every camera back exactly where it was rather
than where a swap would have left it — and the other cameras go to the strip
rather than disappearing, so nothing a child was watching vanishes. Swapping
still works while enlarged.

**Dragging calls `swap()`, which is also a plain method.** Qt drag-and-drop is the
one interaction a headless test cannot drive, so the rearranging lives behind
`swap()` and `promote()` and the drop handler is one caller — the same rule
`next_step()` and the control widgets already follow. Without it the fiddliest part
of this window would be the least tested; with it, tapping a thumbnail (the
touchscreen gesture) and dragging one are the same code path.

**A liveness timer, not only an event.** A feed that stops sending generates nothing
to react to, so `station_app` re-judges on a timer at `CAMERA_CHECK_HZ`, faster than
`STALE_AFTER_S`. Anything whose failure mode is *absence* needs a clock, not a
callback — the same shape as the supervisor's pending-future bug in P1.

**A fourth cross-package read, and the error message earned its keep.** The registry
lives in `arm_description`'s share directory. The first run failed with
`cameras.yaml is missing. arm_description must be built and installed.` — which said
exactly what to do, because P3's packaging bugs had already taught this repo to
write that message. A `colcon build --packages-select arm_description` fixed it;
that package installs `config/` wholesale in CMake, so no new install rule was
needed.

### Every camera in the main area the same size · `FIXED 2026-10-20`

Reported by the operator: "sometimes one view will be bigger or smaller than
the other views in the main area, especially if they are real camera views".
Each tile asked its layout for the size its last picture was drawn at, so a
tile that had once been big (enlarged, or shown two at once) stayed big and
squeezed the others. A camera on STANDBY asked for less, and cameras of
different shapes asked for different widths, which is why the real cameras
showed it most. The picture label now ignores its picture's size
(`QSizePolicy.Ignored`), and the thumbnail strip is a fixed 150 px tall, so
tapping a thumbnail up no longer moves the grid. How it was found, and what
went wrong on the way, is in `station-gui-testing.md` s4.

**Evidence (2026-10-20, the OptiPlex, offscreen, in the station's theme, at
1600x1000, test pictures in the real cameras' shapes, one camera off):**

```
enlarge a camera, then restore     rows 621 and 140 px  ->  every tile within 1 px
switch from four to six            columns 618/485/447  ->  every tile within 1 px
tap a thumbnail up                 first tile 386 -> 468 px tall  ->  no change
```

Six new tests in `test_camera_view.py`; four fail on a copy of the old file.
All 1732 `arm_station` tests pass, and `install/` was rebuilt from the
commit's code the same day.

- [ ] Look at it on the trailer's monitor with the real cameras: enlarge one
      and restore it, and switch between 2, 4 and 6; the tiles should stay even
- [ ] In the strip, a camera on STANDBY is still wider than the others (200 px
      against 160) because its caption is longer, as before the fix. One width
      for every thumbnail was offered, not asked for yet

### Four real corner cameras · `CONFIGURED 2026-11-05`, one seen publishing

The operator's plan is six cameras: four corners, the overhead and the arm
camera. The Arducam's 62 degrees across was too narrow from a corner, so the
corners are Innomaker U20CAM-1080p-S1 modules, one of which was measured on
the camera Pi (`camera-pipeline.md` s7). In `cameras.yaml`, chosen by the
operator: `front_left`, `front_right`, `back_left` and `back_right` on hub
ports 3 to 6, the arm camera moved from port 6 to port 2, and the corners
replace `side_left` (the Arducam on port 2) and the three Gazebo stand-ins
`side_right`, `front` and `wide`, whose sensors and bridges went from the
URDF and `sim.launch.xml`. Every camera on the CAMERAS side is now real.

Each corner runs at 1920x1080 from its own `image_width` and `image_height`
in `cameras.yaml`, which beat the launch's one size (`cameras.launch.py`'s
`camera_options`; the registry checks them). The module has no 1600x1200,
which the Pi's `ros.env` gives every camera, and its 4:3 modes cut the sides
off.

**Evidence (2026-11-05, the OptiPlex, from `src/`):** the full suites,
`arm_station` 2508 passed, `arm_gazebo` 290 (`test_sim_cameras.py` holds the
URDF and the bridges to the registry), `arm_vision` 115 and its copyright
check skipped as before, `arm_bringup` 77. `ament_flake8` and `ament_pep257`
find no more in the edited files than at HEAD. A copy of `cameras.launch.py` whose `camera_params` skips the camera's own
size failed 2 of the new tests (its unbroken copy passed all 46).

- [x] `80949f2` pushed; the Pi pulled it and `arm-cameras` was restarted at
      15:33 the same day (`camera-pi-runbook.md` s5). Its journal: `running
      6 camera(s)`, `front_left: publishing`, the other five each waiting
      for its port. On the OptiPlex, `/cameras/front_left/image_raw/compressed`
      gave 80 frames, 17.3 fps over the last 70, 153.6 KB mean; the last one
      decoded to 1920x1080, 66489 distinct colours, the most common 1.1%
      (the Arducams' end-to-end rate is about 17 at 1600x1200, s3 there)
- [ ] Plug the corners in and check the port table, ASSUMED except port 6
      (`camera-pi-runbook.md` s0, "The hub's ports")
- [ ] Six cameras streaming at once has never been tried; by arithmetic the
      Innomaker's USB reservation lets two fit, not three (`camera-pipeline.md`
      s7, ESTIMATED)
- [ ] Calibrate each corner at 1920x1080, which also gives its field of view
      in degrees; the SIMULATION corner views assume 85.9
- [ ] `exposure_dynamic_framerate` reads 1 on this module and nothing sets
      it, so a dim enclosure may halve the frame rate (`camera-pipeline.md` 6a).
      Through ROS, `front_left` gave 17.3 fps at about 15:34 that day, where
      `v4l2-ctl` had read 27.37-27.55 in every MJPEG mode at about 14:00;
      why was not looked into

### Simulation views · `IN PROGRESS` 2026-09-30 (D-019)

A CAMERAS / SIMULATION switch in the cameras window. The SIMULATION side is six
Gazebo cameras: the four top corners of the enclosure, one straight above the
arm looking down, and one on the arm with the wrist camera's lens. The switch
works from the desktop icon. On the mock arm, or later the real one, flipping
it starts a private twin Gazebo that mirrors `/joint_states`, and flipping back
stops it. With a full sim running, the sim's own cameras are used instead.

- [x] Six `group: simulation` entries in `cameras.yaml`, each with its own
  `sim_` id, placed in `arm.urdf.xacro` and bridged in `sim.launch.xml`
- [x] Each corner and the overhead view aimed at the arm, checked by where the
  line of sight lands rather than by its angles
- [x] The twin: `twin.launch.xml`, `twin_description.py`, `twin_follower.py`,
  and `arm_world_twin.sdf` built by CMake. No collisions, no ros2_control, no
  `/clock`
- [x] The station starts the twin on the flip, stops it by process group on
  the flip back, and restarts it if it dies while shown (`cameras/twin.py`)
- [x] The switch: offered wherever Gazebo is installed, one arrangement per
  side, no swaps across it, "Starting the simulation..." until the first view
- [x] Subscribe on show and drop on hide, against a real rclpy graph
- [ ] Clicked by a person on the OptiPlex's monitor. The evidence below
  clicked the real button from a harness, offscreen
- [ ] Watched following the arm while it moves. The spike tracked a commanded
  pose exactly; nobody has jogged the mock arm and watched the views follow
- [x] **The wrist view turns with the gripper** (2026-10-15, asked by the
  user). The flexible gripper is fitted turned 45 deg on the flange, and the
  twin's camera bracket did not follow: the gripper sat 45.0 deg off the
  camera, measured from the twin's own `build_urdf`. `arm.urdf.xacro` now
  hands the end effector's `mount_yaw` to the bracket's camera joint
  (`tool_yaw`); measured again: 0.0 deg, and the adaptive gripper unchanged
  at 0.0. The flexible gripper's grasp point lands at about (160, 207) of
  320x240, centred in the lower third as the adaptive one's (161, 188) is.
  `test_camera_mount.py`; arm_teleop 722 passed, arm_gazebo 104. Not yet
  seen in the running station: a twin started before the change has the old
  description.
  **2026-10-20:** the bracket also turned the twin's gripper half a turn
  more than the station's, which turned out to be the real one's turn (the
  gripper is fitted +225 deg, not +45). The flexible gripper now goes on
  the bracket by its `mount_yaw` less the bracket's, and the camera turns
  by that, so the twin's gripper and wrist view are as they were, and the
  station's gripper matches them (`test_the_bracket_does_not_turn_the_flexible_gripper`).
- [x] **The window follows the arm flown** (2026-10-31, asked by the
  operator; D-039's amendment). It opens on SIMULATION once the stack first
  says ready, turns to CAMERAS whenever the real arm is connected (SWITCH
  TO REAL ARM, TURN ARM ON) and to SIMULATION whenever SWITCH TO
  SIMULATION lands. Once each, so its own switch still turns it back.
  Turning the arm off turns nothing. Until now the day's first SWITCH TO
  REAL ARM turned nothing: the station opens ON_SCREEN with no switch seen,
  and only a switch seen armed the turn back (`cameras/scene.py`,
  `ScreenArmViews`). Its ready is connected before `bridge.start()` now, as
  a slot connected after a latched ready never hears it (measured with a
  thread and a plain Qt loop). `test_sim_scene.py`: 34 passed; the old class
  fails 10 of the 11 new behaviour tests (the 11th, a tool change, is
  unchanged); arm_station 2325 passed. Seen from
  the icon on the real arm that night: `/station/ready` at 22:17:26 and the
  twin's launch in the same second; SWITCH TO REAL ARM reached ON at
  22:20:09 and the twin's log ends at 22:20:10 with its SIGINT.
  SWITCH TO SIMULATION was not pressed on that run: tests only. The twin
  now runs from the station's opening, which D-019 measured at a quarter of
  a core idle and over a core with six views watched.
- [x] **SIMULATION is greyed while the real arm is flown** (2026-11-10,
  asked by the operator; D-039's amendment). Greyed in place, with a tip
  saying to press SWITCH TO SIMULATION. Nothing turns the window to it
  then, neither a click nor a mission with a scene opening, and locking it
  while it shows puts the cameras back. `ScreenArmViews` sets the lock from
  the same arm power reports as its turns, before them, so SWITCH TO
  SIMULATION lifts it and then shows the views; TURN ARM OFF lifts it and
  leaves the window on CAMERAS. `test_camera_view.py` (4 new) and
  `test_sim_scene.py` (5 new); 138 passed in the two files, and arm_station
  2705 passed with a peer's uncommitted radar work in the tree. Three
  mutations on a scratch copy, before the wiring test was added, its
  unbroken run first (the 20 tests `-k` picked, passed): no lock
  from the arm (5 fail), `set_group` ignoring the lock (2 fail), the lock
  set after the turn (2 fail). Not yet seen on the station's screen.

**Evidence (2026-09-30, the OptiPlex, domain 77 localhost):**

```bash
pytest src/arm_station/test src/arm_gazebo/test src/arm_bringup/test   # under env -u, see s4
#   -> 868 passed. New or grown: test_camera_view.py 59 -> 74,
#      test_camera_registry.py 34 -> 41, test_bridge.py 14 -> 16,
#      test_sim_cameras.py 18 -> 30, test_twin.py 13 (arm_gazebo),
#      test_twin_process.py 18 (arm_station)
# Negative controls, run against the SOURCE tree (station-gui-testing.md s4):
#   the bridge subscribing every group from the start -> the subscribe test fails
#   sim_front_left's yaw with its sign flipped         -> the aim test fails

scripts/run_sim.sh rviz:=false keyboard:=false      # a full sim, under env -i
#   one frame from each /cameras/sim_*/image_raw: all six 320x240 rgb8, each
#   stamped <id>_optical_frame, each corner showing the whole arm
#   gzserver CPU over 10 s: 109.2% with the views unwatched, 136.4% with all
#   six subscribed (1088 frames, full 10 Hz), 109.2% once they were dropped

ros2 launch arm_gazebo twin.launch.xml partition:=twin_e2e   # the twin alone
#   fed a fake /joint_states pose: all six views showed it; the only topics it
#   added to the graph were /cameras/sim_*. No /clock
#   twin gzserver: 26.2% of a core and 450 MB unwatched, 120.2% six watched
#   SIGINT to its process group, NOTHING watched -> every process gone in 1 s
#   ...but the same with six views watched is what the switch does, and there
#   gzserver hangs on exit some of the time. The user's own flips logged it,
#   and 5 measured stops with SIGINT to the launch alone (the fix):
#     0.5 s, 0.5 s, 0.5 s, 6.2 s (SIGKILLed at STOP_WAIT_S), and one before
#     the fix that ignored SIGINT and SIGTERM for 15 s
#   ros_gz_bridge exits with -11 on every one of those stops; it is already
#   on its way out, and nothing is lost

scripts/run_robot.sh rviz:=false keyboard:=false    # the desktop icon's mock stack
ros2 run arm_station station_supervisor
python3 click_sim.py     # station_app.main(), offscreen, clicking SIMULATION
#   12.0s switch visible=True; clicked; group=simulation
#   16.3s first picture, 4.3s after the click
#   32.0s pictures in 6 of 6; "Starting the simulation..." hidden
#   flipped back: no gzserver or twin_follower left running
```

**The overhead view was mostly arm, so it now looks down through the ceiling.**
At 0.42 m, inside, the arm's upright home pose nearly reached it and filled
the picture, and 0.44 m, the highest inside, looked the same. The user asked
for it raised. Views rendered at 0.42, 0.44, 0.55 and 0.65 m in the twin
chose 0.55 m: the whole box, the arm at a useful size, seen through the
translucent ceiling. That depends on the walls staying see-through
(`visual_rgba` alpha 0.25), and `test_sim_cameras.py` holds the two
together.

### Mission scenes in the simulation · `IN PROGRESS` 2026-10-15 (D-038)

A mission can bring its own scene into the SIMULATION views, there only
while that mission is open. The first is **Block Tower Training**: three
cubes on grey pedestals, to be stacked on a gold pad. Pick one up by closing
the gripper on it; let go and it drops; a tower of three on the pad lights a
green ring. With no mission open, or with a mission made in Options, the
views show the twin's default world. The user asked for it, and for FLY ON
THE SCREEN to turn the cameras window to SIMULATION, on 2026-10-15.

- [x] `sim_scene` in `mission.json`, schema 5; the editor keeps it, a new
  mission has none; the three old seeds at version 5 with none
- [x] `/station/sim_scene`, latched, from the GUI while a mission is open
  (`cameras/scene.py`, `SceneDirector`)
- [x] `arm_gazebo`'s `twin_scene`, started with every twin: builds the named
  scene from `config/sim_scenes/<name>.yaml` through Gazebo's create and
  remove services, and plays it by the rules in `sim_scenes.py`. **Rules,
  not physics:** the twin has no collisions or gravity to give
- [x] The twin's jaws stop on a held block (`/twin/gripper_hold`, read by
  `twin_follower`)
- [x] The twin carries the tool on the real arm (`TWIN_TOOL_ARGS`, the same
  table as `arm_stack.sh`). Before this it always had the adaptive gripper,
  whose joint runs over a different range, so the twin's jaws moved by the
  wrong amount next to the flexible gripper
- [x] The `block_stacking` scene, placed by IK with the gripper pointing
  down, and the `block_tower` seed mission with its pictures
- [x] Opening a mission with a scene turns the cameras window to
  SIMULATION; so does FLY ON THE SCREEN on reaching ON_SCREEN; USE THE REAL
  ARM turns it back to CAMERAS. Once each, on changes seen live
  **Superseded 2026-10-31** for the switches: the window follows the arm
  flown, and opens on SIMULATION (Simulation views, above)
- [x] Flown by a person, from the icon, on the screen arm (2026-10-15, the
  user): the tower was built (`twin_scene: goal - blue_block on red_block
  on green_block` in the twin's log). Not on the real arm.
- [x] The station restarted from the icon, so the running station picks this
  up (it was running the old code the whole time)
- [x] **Grabbing anywhere between the open jaws** (2026-10-15). The user
  could not grip reliably with the flexible gripper, which opens to 141 mm
  while the rule wanted the grasp point within 8 mm of the block. Now a
  block whose centre was between the jaws when they started closing, along
  the line they close on (tcp x, both grippers, pinned on the URDF), is
  picked up and pushed onto that line; jaws open less than twice the block
  change nothing. A close on nothing is logged in the twin's log as
  `closed on nothing; nearest ... at x, y, z mm`, so the next miss is a
  measurement. The cause of the user's misses is still an inference from
  the geometry: no miss had been recorded.
- [x] **No green boxes on the walls** (2026-10-15, the user asked). They were
  the simulated cameras' own bodies, 25 mm green boards, each seen by the
  others; from the overhead view they fall outside the floor. The static
  camera macro has no visual now. The wrist camera's board, on the twin's
  bracket only, is still drawn. **Superseded the same evening:** the twin
  draws neither the bracket nor its board now (`twin_description.HIDDEN_LINKS`).
- [x] **Three space missions, decorated** (2026-10-15, asked by the user;
  D-038's addendum). Build the Rocket (`rocket_launch`: a launch site, stages
  drawn on 30 mm blocks, a launch tower), Astronaut Rescue
  (`astronaut_rescue`: the arm on a spaceship, Earth and the Moon, stars, an
  astronaut floating off the hull to bring to the airlock) and Mars Sample
  Return (`mars_sample`: the arm on a six-wheeled rover, a crater, rocks,
  hills, a rock with blue crystals for the sample box). New scene format:
  `parts`, `visible`, `decor`, `ground`, `sky`, and a goal `ring: top`.
  Seeds with pictures from the twin's views and room lighting.
  - [x] Each flown to its goal in a private twin (domain 91, its own
    partition) by a script publishing IK joint states: `goal - capsule on
    fuel_tank on engine`, `goal - astronaut`, `goal - sample_rock`; the
    frames looked at, and the launch tower moved after it hid the pad from
    the front-right camera.
  - [x] arm_gazebo 132 passed (the reach checks run on every scene);
    arm_station 1714.
  - [ ] Flown by a person, from the icon.
  - [ ] In `install/`: arm_gazebo yes (symlinks, rebuilt); arm_station's
    seeds need a build (copy install), and a seed appears in a data folder
    once, at the next station start.
- [x] **Five more space missions** (2026-10-30; the user picked them from a
  list and asked for one that attaches a telescope). Moon Base Builder
  (`moon_base`: the arm on a lunar lander, stack bottom room, middle room
  and glass dome on the building site), Space Station Resupply
  (`station_resupply`: three crates from a docked cargo ship's open bay into
  the station's cargo hatch), Comet Catcher (`comet_catcher`: two floating
  chunks of comet ice into the probe's freezer, the comet and its tail
  beyond the walls), Space Telescope (`space_telescope`: a 60 mm telescope
  from a cradle into the ring on top of a satellite) and Planet Order
  (`planet_order`: Mercury, Venus, Earth and Mars back on their own orbit
  spots, in order out from the Sun). Scenes written by a one-off generator,
  as on 2026-10-15; the YAML is the source now.
  - [x] **A goal of places**, for Planet Order: `goal: {places: [{platform,
    block}, ...]}` is met when every named block stands on its own
    platform, so a wrong planet in a place does not count. One done light
    round each place, `goal_beacon_1` on, all on together.
    `tower()` lists the blocks in place, so block code's `tower` and the
    twin's log (`goal - mercury, venus, earth, mars in place`) say so too.
    Block code cannot remove a block or platform the goal names.
  - [x] Each flown to its goal in a private twin (domain 91, partition
    `claude_probe_91`) by a script publishing IK joint states, on the
    code committed: `goal - glass_dome on middle_room on base_room`,
    `goal - science_crate on water_crate on food_crate`,
    `goal - ice_chunk_2 on ice_chunk_1`, `goal - telescope`,
    `goal - mercury, venus, earth, mars in place`. Frames from all six
    views looked at. Two changes came of them: the comet, at first only a
    dark edge at the top of one view, was moved to where the front-right
    camera shows it with its tail, and the
    cargo ship 20 mm nearer the arm, after the script could not lift the
    last crate from its far shelf over a two-crate stack (it reached the
    hatch, not that shelf at that height).
  - [x] **Fixed: going straight from one scene to another lost the new
    scene's sky and ground.** Space Station Resupply came up with the last
    scene's ground and no stars three times, after Moon Base Builder twice
    and Planet Order once, and on leaving it Gazebo said the sky had never
    been made:
    `Entity named [scene_sky] of type [2] not found, so not removed.`
    It is the trap in `block-coding.md` s9.5 ("Gazebo refuses a new model
    under a name it is still removing"), on a whole scene: every space
    scene has a `sky` and a `ground`. `_put_up` now gives a fresh name to
    anything named as a model it has just taken down. After: the same
    switch, once, black with stars. It is a race: before the fix, a
    switch to it from Comet Catcher, and one through the default scene,
    came up right, and the 2026-10-15 flights never met it.
  - [x] arm_gazebo 268 passed (the reach checks and a scripted flight run
    on every scene; new tests for places, with a negative control: a rule
    accepting any planet on any spot fails them). arm_station 2299 passed,
    1 failed: `test_p2_demo`'s search for "moon" now also finds Moon Base
    Builder; it searches "moon collect" now, and passed with its
    neighbours (150 passed).
  - [x] In `install/`: arm_gazebo rebuilt (symlinks; the new YAML files
    needed it); arm_station built 2026-10-30 20:11 (copy).
  - [ ] Flown by a person, from the icon. The seeds appear at the next
    station start; the running twin needs a restart for the scene-switch
    fix (`twin_scene` imports `sim_scenes` once).
- [x] **Every step of the simulated missions has its picture** (2026-12-05;
  the user: "right now, the simulated missions you created are missing a
  lot of the pictures that go with the mission steps. would it be possible
  for you to do the missions and take pictures corresponding to each step
  so i dont have to by hand"). Nine of the ten missions with a scene had
  a picture on step 1 only, and Sound Hunt none at all, not on its
  briefing or completion either. In scope, by the user's choice: those
  ten. The three real-arm missions are as they were.
  - [x] `scripts/mission_pictures.py` flies each mission in a private twin
    (its own ROS domain, `LOCALHOST`, its own Gazebo partition, the
    adaptive gripper), publishing joint states from its own IK, and keeps a
    frame from all six views at each moment a step shows: the scene, over
    a block, lifted, over the goal, let go, home, and for Sound Hunt near
    each machine. `plan` flies the same
    flights offline through `sim_scenes.SceneWorld`; `compose` makes the
    cards (the view at 480x360 on a starfield over a gold caption, as the
    old step-1 pictures were; for some, a close-up round the jaws; on
    Sound Hunt's scan step, the station's green scan box) and points each
    step's `images` at its card. Which view and caption each step gets is
    a table in the script, chosen by looking at every view of every shot.
  - [x] Flown on domain 77, 2026-12-05: all ten flights to their end, 59
    shots. At every shot the twin's own `SceneState` (held, tower, goal)
    was the offline flight's, and at the last shot each mission's goal was
    met, but Sound Hunt's, whose scans the twin does not see. A shot waits
    for the pictures to stop changing (`station-gui-testing.md` s4,
    "Lessons from the missions' step pictures"): 2.05 to 9.69 s after the
    last command.
  - [x] 62 pictures: one on each of the ten missions' 60 steps, and Sound
    Hunt's briefing and completion. The nine `images/steps/scene.png` are
    gone, each replaced by its mission's new step 1.
  - [x] arm_station from the worktree, 2026-12-05: 3961 passed, 54
    failed, 24 errors. The same 30 failures and 24 errors come on `main`
    (`c93007a`) run the same way: `websockets` and GStreamer's `Gst` are
    not on this laptop, and 4 in `test_panel.py` say
    `assert {'head_nod': 1.0} == {'linear_z': 1.0}` (not looked into). The
    other 24 are `test_station_launcher.py`'s, which wants an `install/`
    beside `src/`, and the worktree has none; on `main` they pass.
  - [ ] The other nine missions' briefing and completion pictures are as
    they were: eight missions' were taken with the flexible gripper and
    still show it (Block Tower's are drawings). Not retaken.
  - [ ] A station already seeded keeps its own copies (`seeded.txt`) and
    shows none of this until they are replaced.
  - [ ] The manual's nine mission guides (`~/arm_manual/docs/teach/`) show
    their own copy of the old step 1, captioned "The scene, as step 1
    shows it".
- [ ] Space decor for the scene (secondary, by the user's word); more scenes
- [ ] A full simulator (`run_sim.sh`) shows its own world, not the scene: the
  twin, and so `twin_scene`, is not started there. Open
- [ ] The mission pane knowing the tower is built (today only the green ring
  says so; steps are still NEXT by hand)
- [ ] **A scene taken down in a twin 3 s old stayed in its views**
  (2026-11-10, the operator's report; cause not found). On the real arm,
  Mars Sample Return was opened by mistake, which turned the window to
  SIMULATION and started the twin; backed out at once, the views kept the
  Mars scene. The station did its part: the sound log's `a mission opened
  or closed` lines are at 17:49:06.16 and 17:49:09.69, and the twin's log
  (`/tmp/arm_station_twin.log`) has its launch at 17:49:06.5, `twin_scene:
  Mars sample return (mars_sample): 2 platforms, 1 blocks` at 17:49:09.207
  and `twin_scene: the default scene` at 17:49:09.698. Its gzserver was
  still creating its own ROS services at 17:49:10.13-10.19, and then logged
  `Could not find visual for entity: 0` four times (`SceneManager.cc:615`,
  gz-sim 8.15's `VisualById`); no other twin in that log printed it. No
  `not found, so not removed` was logged. The twin ran on until its SIGINT
  at 17:52:30. A GUESS, not reproduced: Gazebo's renderer, still starting,
  drew models the world had already removed. `twin_scene`'s `_remove`
  ignores a failed answer, but no failure was logged either way. The path
  the operator took is closed by the lock above (no twin runs beside the
  real arm), but on the arm on the screen the same can happen to a scene
  opened and closed within seconds of the twin starting: after CAMERAS was
  chosen on the screen arm, or a tool change. Next: reproduce it in a
  private twin with the station closed (open a scene within ~3 s of the
  twin's launch, close it 0.5 s later, look at a view).

**Evidence (2026-10-15, the OptiPlex, private domains 87 and 88, localhost):**

```bash
pytest src/arm_gazebo/test                    # under env -u, see s4
#   -> 104 passed (test_sim_scenes.py 30, new)
pytest src/arm_station/test                   # ROS_DOMAIN_ID=97, LOCALHOST: s4, /joy
#   -> 1672 passed (test_sim_scene.py 27, new)
# Negative control on the reach check, the same IK the test uses:
#   pad, 3 high, carry 0.115 m -> True; 5 high, 0.175 m -> False;
#   a far corner (0.25, 0.25, 0.05) -> False

ros2 launch arm_gazebo twin.launch.xml end_effector:=flexible_gripper   # + e2e_fly.py
#   scripted /joint_states from IK on the station's arm (flexible gripper, no
#   bracket), as teleop would make them: scene built 0.4 s after twin_scene
#   started; each cube "picked up", "let go"; then
#   "goal - blue_block on green_block on red_block"; '' -> "the default scene".
#   Frames from all six views: cubes on pedestals; red in the jaws; the
#   tower inside the beacon; the default world after ''
#   create 100 ms (the first), set_pose 0.3 ms, set_pose_vector 0.2 ms;
#   a block at rest drifts 0 over 1 s (no gravity, measured)

station_app.main(), offscreen, from install/, + a helper playing arm_power
#    4.1 s opened Block Tower Training -> window SIMULATION, sim_scene
#          'block_stacking', twin_scene "flexible_gripper picks blocks up",
#          "4 platforms, 3 blocks"
#   16.1 s pictures in 6 of 6 sim tiles
#   18.1 s mission closed -> sim_scene '' and the window left alone; the
#          operator's CAMERAS press stays
#   23.0 s ON_SCREEN -> window SIMULATION (seen at 25.1 s)
#   34.0 s ON_PARKED after CONNECTING -> window CAMERAS (seen at 36.1 s)
```

**Why the cubes stand on pedestals.** Teleop stops the gripper's grasp
point 50 mm above the floor, so a cube on the floor could never be picked
up. On 35 mm pedestals a cube spans 35-65 mm, and "down until the arm stops"
puts the grasp point in its middle. With the gripper pointing down the
myCobot reaches 0.14 m only within 0.22 m of its base, and 0.17 m within
0.18 m (IK sweep with the flexible gripper, 2026-10-15), so the tower is three high on a pad 0.20 m
out. A cube that falls to the floor goes back to its pedestal after 2 s.

**The twin keeps its wrist bracket, which moves the gripper.** By FK the
bracket moves the tcp 8 mm on the flexible gripper and 21 mm on the adaptive
one, and turns it, but the `sim_wrist` view exists only on it. So
`twin_scene` works out the grasp point from the twin's own URDF and
`/joint_states` (its FK matches KDL's to 4e-16), never from `/tf`, and a
block sits in the jaws the cameras show. The flown arm's grasp point and
the twin's then differ by those 8 mm, which the grab tolerance (8 mm) and
the cube's height cover.

### Lidar views · `IN PROGRESS` 2026-10-12 (D-029, D-031, D-054)

The RPLIDAR C1's pictures as camera tiles (`docs/lidar.md`).

- [x] Driver: `arm_hardware`'s `rplidar_c1`, `/lidar/scan`, checked on the
  real lidar (10.13 Hz; the arrow on its lid is forward)
- [x] Slice view: `arm_lidar`'s `slice_view`, camera `lidar`, `source: render`;
  its frame shown in the real cameras panel, rendered offscreen
- [ ] Started automatically: the driver by the camera Pi, the view by the
  station stack. Neither is yet; the Pi also has to pull and build first
- [x] The lidar on the arm, as a stopgap: `lidar_mount` publishes
  link6 -> lidar_link from `arm_lidar/config/mounts.yaml` (taped on for
  testing, 2026-10-12)
- [x] Point cloud in the ARM VIEW (the user's choice, superseding a camera
  tile): `cloud_builder` keeps scans taken while the arm holds still;
  `station_arm.rviz` shows the cloud, the live slice and the lidar's body.
  Run end to end against the real lidar with the arm model at HOME
- [x] The mount's yaw: -90 deg, checked 2026-10-12 by a hand on a known side
  and by the slice landing on the arm's own column
- [x] The lidar as a tool in the description (D-031): `lidar_mount rplidar_c1`,
  a box with `lidar_link`, guarded, with `park_positions_lidar` (FK only;
  NOT RUN ON THE ARM). Its numbers become the real bracket's when there is one
- [x] TOOL dropdown in the ARM VIEW (D-031): remembered, switched by arm_power
  at any time; with the lidar the stack runs it, its driver on the Pi included
- [x] Step & scan (D-031): stepped driving and still-only scans, or neither.
  **Superseded 2026-10-31 by D-054's Semi-auto**, below
- [x] A PIN before grown-ups' actions (D-032)
- [ ] Run on the arm: a tool switch, and PARK with the lidar, watched
- [x] ~~Later, maybe: a cameras-window tab given over to an RViz with the
  cloud~~ Done otherwise, by D-054's LIDAR side, below
- [x] Three ways to scan (D-054, 2026-10-31): Manual, Semi-auto, Automatic,
  in a LIDAR menu beside TOOL with Clear scan (the ARM VIEW's CLEAR SCAN
  button, moved: the title row did not fit); still scans only in all three
- [x] Automatic: teleop's SCAN, `/joy` 22, SCAN THE ROOM / STOP SCAN n%:
  stand up (joints 2-4 at +30, -60, +30), joint 5 -120 to +120 deg by 4,
  1 s still at each. Guarded and tested; **NOT RUN ON THE ARM**
- [x] A simulated lidar: the twin's `gpu_lidar` on `/lidar/sim/scan`, which
  the screen arm's stack reads; the twin runs while the lidar is fitted and
  the screen arm flown
- [x] The cameras window's LIDAR side: `cloud_views` draws the cloud from
  the SIMULATION views' places, dark until scanned, with its own CLEAR SCAN;
  the slice tile moved there
- [ ] Seen from the icon on the station: Automatic on the screen arm
- [ ] SCAN on the real arm, watched: needs the user's approval, as text
  (CLAUDE.md), and the cord checked for the 240 deg turn of joint 5
- [x] SCAN turns joint 6 clear of the camera plate (2026-12-04,
  `lidar.md` s22): every press had been refused by the self check, in
  teleop's log alone. It tries joint 6 by 5 deg each way, nearest first,
  and turns it back after. **NOT RUN ON THE ARM**, and the cord now turns
  with joint 6 too (about 65 deg from the lidar HOME)
- [x] The MISSION LOG says when the real lidar stops sending scans (its
  cord came out mid-scan the same day) and why a SCAN did not start or
  stopped partway: `/lidar/state`, `/arm_teleop/scan_result`
- [ ] Those four MISSION LOG lines in the teachers' manual
  (`~/arm_manual`, not on the OptiPlex)
- [x] The beams in the ARM VIEW (user request, 2026-11-02): `cloud_builder`'s
  `/lidar/beams`, a see-through fan and 36 rays from `lidar_link` to the
  returns, so students see what the lidar does; display LidarBeams.
  Previewed in a scratch RViz (`docs/lidar.md` s13)
- [ ] The beams seen from the icon, on the screen arm and the real arm, and
  their colours judged on the trailer's monitor

## P5 — Deployment + hardware seams · `IN PROGRESS`

- [x] `scripts/station_env.sh`, the domain half: every machine's `ROS_DOMAIN_ID`
  lives in `~/.config/arm_station/ros.env`, read by the launcher and `~/.bashrc`
  alike. Before it, the icon's station ran on domain 0 while terminals were on 16
  (2026-09-28). `test_station_launcher.py::test_the_icon_gets_this_machines_domain`.
- [x] Fast-DDS unicast peers for the two-machine link — **done 2026-09-28**, in the
  same `ros.env`/`station_env.sh`, and the link is measured: `camera-pipeline.md`
  section 9. Without the profile about a third of the Pi's bytes arrived over Wi-Fi,
  because Fast DDS binds every interface and both machines are dual-homed.

  **It is applied conditionally, and that is the load-bearing part.** A whitelist
  naming an address the machine does not currently have does not fall back — Fast DDS
  logs `All whitelist interfaces were filtered out` and even two nodes on the *same*
  machine stop seeing each other, which would take the whole station down over an
  unplugged cable. So `station_env.sh` sets `FASTRTPS_DEFAULT_PROFILES_FILE` only when
  every `<address>` in the profile is present.

  The camera Pi is on the same `ROS_DOMAIN_ID` (16) as the station — note this is the
  *opposite* of `bootstrap.sh`'s advice to give each machine a different one, which is
  about isolation rather than about two hosts that must share a graph.
- [x] `.desktop` launcher + `scripts/run_station.sh` — **and it is tested under
  `env -i`**, which is the only way this can be proved. See below.
- [x] **RESTART CAMERAS** on the cameras window, carried out by the
  `camera_pi_power` node that `run_station.sh` starts (2026-09-29).
  `test_camera_pi_power.py`. The read-only half is verified on the hardware; **a full
  restart from the button has not been run yet**, because it needs a sudoers line on
  the Pi first. `remote-power.md` section 14 has the line and the reasons. The first
  real press (21:47) ended in `FAILED_SHUTDOWN` for exactly that reason, with the
  Pi left running.
- [ ] **The user installs the sudoers line on the camera Pi, then a full restart
  from the button**, recorded in `remote-power.md` section 14.
- [ ] **Keep a failed restart's message on screen until the next press** (offered,
  not decided). Today it is gone after 30 s, which read as "the button does
  nothing".
- [x] **RESTART CAMERAS power-cycles a Matter smart plug instead of the ESP32**
  (2026-10-11, D-023, `remote-power.md` section 15). The sudoers line above turned
  out to be installed, and a full restart has run through `camera_pi_power`, from
  the installed code in the icon's `env -i` environment: `UP` 94.6 s after the
  request.
- [x] **One press of RESTART CAMERAS from the icon** - the operator pressed it after
  the change, and it worked (2026-10-11).
- [x] **TURN ARM ON / TURN ARM OFF, built** (2026-10-12, D-024): the arm on Matter plug
  node 2; PARK in teleop (`/joy` 18); `scripts/arm_stack.sh`; `arm_power`; the button
  in the control panel. Fakes and headless only.
- [x] **Turn the arm on and off on the real arm** (2026-10-12): two full cycles from
  the icon under the operator's pasted approval. The first ON's link died 2 s after
  connecting (NVIDIA's `getty` hung the port up), fixed in `06da8fe`; the second ran
  clean. `ARM_PLUG_NODE=2` is in `ros.env`. `mycobot-hardware.md` s13.
- [ ] **Make TURN ARM ON/OFF's state watch the link**: `arm_power`'s monitor says ON
  from "real stack and ping", so a link that dies after connecting still shows ON.
- [x] **TURN ARM OFF switches the arm off where it is** (2026-10-20, D-043, asked by
  the operator): no PARKING. Its confirmation, after the PIN, is a warning box: it
  may fall if it is not resting, and GO TO REST POSE rests it first. SHUT DOWN's
  says the same. A silent computer on a live plug is refused as `FAILED_SILENT`.
  From the screen arm OFF no longer connects the real stack first. Fakes and
  offscreen only.
  - [ ] Not run on the arm. How an upright arm falls, and whether the servos let
    go already at the halt, are not measured (`mycobot-hardware.md` s13).
  - [ ] The physical panel's key-off (D-040) runs SHUT DOWN with no box to warn
    in: decide what it does with an arm that is not resting.
- [x] **SWITCH TO SIMULATION leaves the real arm where it is** (2026-10-22,
  D-045, asked by the operator): no PARKING, no HOME. It asks for the PIN, then
  warns in a box like TURN ARM OFF's: the arm stays switched on where it is,
  may fall if its power goes while it is not resting, and GO TO REST POSE
  rests it first. SWITCH TO REAL ARM asks no PIN and comes back ON (or
  ON_PARKED if resting), pressing nothing. PARKING, its log line and the
  panel's PARK press on it are gone: nothing sent it any more. Tests and
  fakes only; the new tests fail against the old code (checked in a copy).
  - [ ] Not run on the arm: to the screen from an arm standing up, then back.
    Whether it holds, unwatched, as long as the screen arm is flown is not
    measured.
  - [ ] The physical panel's T4 real-arm switch (D-040) has no box to warn in.
- [x] **SET HOME and GO HOME, in one ARM POSES menu** (2026-10-20, D-044, asked by
  the operator): the ARM VIEW's SET REST POSE and GO TO REST POSE buttons became
  one menu with GO HOME, GO TO REST POSE, SET HOME and SET REST POSE. SET HOME is
  per tool, like the rest pose, kept in the same `rest_poses.yaml`, and refused
  outside the walls or where PARK's way down from it would dip too low. The
  warnings that said "GO TO REST POSE" now say where it is. Tests and offscreen
  only.
  - [ ] Not run on the arm: SET HOME, then GO HOME, PARK and TURN ARM ON from it.
  - [x] **GO HOME is its own button in the ARM VIEW** (2026-10-22, asked by the
    operator): out of the CONTROLS and out of ARM POSES, into the title row
    before ARM POSES. Shown on either arm once teleop says its mode. The same
    HOME press; the gamepad's Back is unchanged. Costs the title row 93 px (676
    with the gripper, 895 with the lidar). Tests and offscreen renders only.
  - [x] **GO HOME back in ARM POSES** (2026-10-29, asked by the operator: "it
    does not make sense for it to get its own button when the rest pose doesnt
    either"): first in the menu again, its own button gone. Still offered on
    either arm once teleop says its mode, so on the screen arm the menu holds
    GO HOME alone. Tests only; not rendered, not built into install.
- [x] **SHUT DOWN, built** (2026-10-12, D-025): one red button in the mission
  pane's top-right corner (first in the CONTROLS header; moved at the operator's
  request) that, after a Yes/No, turns the real arm off (parking first, until D-043), then the camera
  Pi (halted, plug OFF), then closes the station; opening the icon switches the
  camera Pi back on (`wake_on_start`). Headless, and end to end against fake
  power nodes only. Evidence below.
  - [x] **Never greyed out: wait or force** (2026-10-29, D-051, asked by the
    operator): pressed while something is busy, a box says what and offers
    WAIT, THEN SHUT DOWN or FORCE SHUT DOWN, then the PIN. WAIT holds each busy
    device until its node finishes; FORCE interrupts the nodes, tries a halt
    for up to a minute, and cuts the plugs. The page offers FORCE while it
    waits. Tests and offscreen renders; not built into install.
  - [ ] Not run on the hardware: SHUT DOWN pressed while the icon is still
    switching the arm on, both ways.
- [x] **The icon switches the arm and the camera Pi on as it is clicked**
  (2026-10-12, D-026): both power nodes start before the relay and the stack;
  each touches only a plug that reads OFF; the arm then stays at rest until
  Go home; one `chip-tool` at a time, by a lock. Tests only.
- [ ] **Click the icon with the arm and the camera Pi off**, and see the cameras
  come up and the arm come on at rest about two minutes later.
- [x] **SHUT DOWN on the real arm and camera Pi** (2026-10-12, the operator
  pressing): arm parked and off 66 s after the request, the camera Pi off 45 s
  after that, the station closed. Opening the icon switched the Pi on by itself
  (answering 41 s after its plug). D-025 has the times. The cameras themselves
  did not appear: the next item.
- [x] **No USB camera on the camera Pi on 2026-10-11**, on each boot checked; the hub
  enumerates with nothing on it (`remote-power.md` section 15, "Still open").
  **Re-checked 2026-10-12: every port a camera could be on reads `not attached`**,
  so it is physical (cables, the hub's port switches, or its own brick), not
  the station, the service or the plug sequence. **Solved the same morning:
  the cameras were switched off at the hub** (`camera-pi-runbook.md` s5).
- [ ] **The camera Pi crashes when VS Code Remote-SSH connects** (`camera-pi-runbook.md`
  section 5); plain SSH, including the button's, does not. The fixes (a plain
  terminal, then a new supply) are written down and **held by the user: do not act
  on them until asked.**
- [x] **The MISSION LOG says when, and says what is going on** (2026-09-29). Every
  row carries a wall-clock time (`2:05 PM`), the newest row shows under the summary
  while the log is collapsed, and the station logs its own events alongside the
  supervisor's: cameras coming on and going off, the camera computer restarting, and
  a mission's start, each step and its end. The words are in `student_logs.yaml`
  like every other line. `test_log_events.py`, `test_log_strip.py`.
- ~~`joy_source:=keyboard|arduino|gui|none`~~
- ~~`arm_teleop/arduino_teleop.py` with a fake-serial test~~ **Both superseded
  2026-10-15 by D-040:** the physical panel does not publish `/joy`. Its items
  are in "Physical control panel" below.
- [x] **A Logitech F310 gamepad drives the CONTROLS panel** (D-027, 2026-10-12).
  The joy package's `game_controller_node`, started by `run_station.sh`,
  publishes it on `/station/gamepad/joy`. The station moves its own on-screen
  controls from that, so the panel stays the one `/joy` publisher. Point the
  head and One joint are mapped to the operator's layout; Fly the hand gets
  nothing on purpose. `docs/gamepad.md`, `test_gamepad.py`.
  - [x] **The press test through the reader** (`gamepad.md` s3), 2026-10-12:
    every control arrives where the layout says. Squeezed triggers read -1.
  - [x] **The Logitech button switches the gamepad on and off**, with a
    MISSION LOG line each way. It starts off, and goes off by itself when
    unplugged (GAME CONTROLLER DISCONNECTED).
  - [ ] Run with the station: simulator first, then the arm, with the user
    confirming the arm is free.
  - [x] Pulled out and plugged back in (2026-10-12, the reader alone): it
    sends nothing while out and reopens the gamepad by itself. Not yet done
    with the station running.
  - [ ] Which way D-pad left spins the gripper, as seen from the station: the
    operator asked for counter-clockwise on the left.
  - [x] X: held for the operator's Stay upright rework. **Done 2026-10-15**
    ("A lock holds"): X is Free aim in Point the head. The stick clicks are
    unassigned.
  - [x] The arm starts in Fly the hand, where the gamepad does nothing, so
    Point the head has to be picked on screen first. **Hit on the first live
    try, 2026-10-12** (`gamepad.md` s6), and again after every stack swap,
    since each new stack starts in Fly the hand. Offered: the Logitech button
    asks for Point the head when it switches the controller on there, or a
    log line. **Overtaken 2026-10-15 by D-041:** every stack starts in Point
    the head, and Fly the hand is retired.
- [x] **Point the head by default; Fly the hand retired for now** (D-041,
  2026-10-15, asked by the user). Both launch files start `cartesian_teleop`
  in HEAD with `fly_the_hand` false, which refuses CARTESIAN by every route.
  The scheme's new `hidden_modes` takes it out of the mode list, and HEAD's
  "Fly mode" button is commented out; its layout stays in `default.yaml`,
  so it comes back with one line and one launch arg. `ros2 launch --show-args`
  reads `HEAD` and `false`. Tests: arm_teleop 730 (`test_set_topics.py`:
  the gate), arm_station 1691. arm_teleop rebuilt into `install/` (copy);
  the launch files are symlinked. Not yet run on the arm.
- [x] **Fly the screen arm while the real arm is on** (D-028, built 2026-10-12;
  the SCREEN-ARM-HANDOFF of that day). FLY ON THE SCREEN / USE THE REAL ARM in
  the CONTROLS header, beside TURN ARM OFF. The real arm parks first (the
  operator's choice), stays powered, and comes back ON_PARKED with nothing
  pressed. `arm_power` remembers screen mode, so its idle check no longer reads
  it as OFF. Found on the way: **PARK lifted an already-parked arm during TURN
  ARM OFF** (D-028, fixed). Fakes only: `test_arm_power.py`,
  `test_arm_power_button.py`.
  - [x] To the screen, from a parked arm, on the arm (2026-10-12, the
    operator): no PARKING, ON_SCREEN in 0.63 s. That is `arm_stack.sh mock`
    returning, with the mock stack still starting in the background.
  - [ ] On the arm: to the screen from an arm that is not parked (no PARKING
    since D-045: it is left where it is); USE THE REAL ARM; OFF from the screen. The operator
    presses, or an assistant does with the user's pasted approval
    (CLAUDE.md). Time the swap back.
  - [ ] ON_SCREEN is said before the screen arm is up. Measure how long the
    mock stack takes, and decide whether to wait for it.
  - [ ] TURN ARM OFF from a parked arm (after the icon's wake) on the arm:
    STOPPING with no PARKING, and no movement.
- [x] **The station opens on the arm on the screen** (D-039, 2026-10-15,
  asked by the user). The icon still switches the arm on, but no longer
  connects it: `run_station.sh` starts the mock stack where `arm_power`
  runs, and `wake` ends ON_SCREEN once the arm's port is usable and the
  screen stack is up. USE THE REAL ARM is the way to the real arm, and
  presses nothing. The cameras window no longer turns to SIMULATION on an
  ON_SCREEN nobody switched to. Fakes and the launcher's own text only:
  `test_arm_power.py` (wake), `test_station_launcher.py` (the launch-time
  choice, with stand-in functions), `test_sim_scene.py`.
  - [ ] From the icon on the arm: a cold arm (plug OFF) reaches ON_SCREEN,
    and a live one does at once; then USE THE REAL ARM connects it with
    nothing moving, and Go home flies it. Needs the user's pasted approval
    (CLAUDE.md).
  - [x] **An arm that answers after the opening is noticed** (2026-10-31,
    the operator: "i accidently started my system with the arm unplugged ...
    the gui never figured that out and always assumed the arm was off so a
    shutdown command never shutdown the wifi plug"). The arm's computer was
    silent at 09:42:17, so `wake` left it alone; it booted at 09:43:31 (its
    `/proc/uptime`, read at 09:50:38), and the idle check said OFF until the
    station closed at 09:57, because only a node that had put the station on
    the screen arm says ON_SCREEN. SHUT DOWN skips what is OFF: the arm and
    its plug were still on afterwards. Now the idle check runs
    `arm_sequence.came_up` when the arm answers beside the mock stack while
    it says OFF: the plug read (never switched; one reading OFF or unreadable
    leaves it OFF), the port waited for as `wake` waits, then ON_SCREEN. Once
    each time the arm comes up. The same puts the screen arm back after one
    missed ping, which also left it OFF all day. `test_arm_power.py`: 9 new;
    HEAD's `_monitor` fails the 3 that are this bug; arm_station 2334 passed.
    Fakes only: not yet run with the arm plugged in late.
  - [x] **SWITCH stays in sight, greyed with why; ARM POSES works on the
    screen arm** (2026-11-02, the operator: "when the arm is still
    connecting ... some controls also seem to be missing... like set rest
    pose", and SWITCH TO REAL ARM should be there with "some sort of
    inidcation that it cant be chosen"). D-028, D-035 and D-044's
    2026-11-02 notes have what changed. SWITCH is greyed with an amber line
    under the ARM VIEW's title row unless the real arm is on; the screen arm
    gets the real arm's home and rest poses read only, so its GO HOME and GO
    TO REST POSE work and its SETs are greyed under "Real arm only: ...";
    UNKNOWN, 47.3 s of silence at that evening's opening, now says
    "Checking whether the real arm is on...". Offscreen tests and a render
    with the station's stylesheet; a negative control (the read-only guard
    taken out of a copy) failed both read-only tests. Built into install
    19:58:57; the station running then was started before it.
  - [ ] From the icon after a restart: SWITCH greyed with its line while the
    arm is checked or switched on, then live; on the screen arm GO TO REST
    POSE moving the arm on the screen into the rest pose, and the SETs greyed.
  - [ ] **The opening still says nothing while the arm is checked** (found
    2026-11-02, offscreen, after `56f003e`): as the station opens the ARM
    VIEW is tucked and the CONTROLS folded, so neither its line nor theirs
    is in sight in UNKNOWN or STARTING; the reason shows once CHOOSE A
    MISSION brings the ARM VIEW out (`station-gui-testing.md` s4,
    2026-11-02). Where it should go is not decided.
- [ ] `/station/mission_event` stub
- [x] `/station/attention`: true while MISSION ACCOMPLISHED shows (D-034,
  2026-10-13). Nothing subscribes yet; see "Teacher call and Lunar Lander"
- [x] **The station drives the real myCobot** (D-021, 2026-10-01).
  `ARM_HARDWARE=mycobot` in `ros.env`; the icon starts the arm's relay, the
  real-arm stack, and the station, and closes them in the right order. With
  the arm unplugged it warns and runs on mock.
  `test_station_launcher.py::test_an_unplugged_arm_runs_the_station_on_mock`
  and eight more beside it; demo: the operator's first run from the icon,
  2026-10-01, closed cleanly with the arm's refresh mode put back.
- [ ] **Jitter driving the real arm from the station's panel** - reported by
  the operator on that first run, but not from the keyboard. The suspect: the
  panel's `/joy` comes from a Qt timer on the GUI's main thread, and
  `cartesian_teleop` treats input older than 0.2 s as released. Unmeasured.
  The measurement is `scripts/station_joy_timing.py`, run while someone drives
  from the panel (`docs/mycobot-teleop-investigation.md`, HANDOFF).
- [x] **Operator-adjustable arm speed** (2026-10-07, D-022). A **Speed** row,
  Slow / Normal / Fast, among the CONTROLS panel's always-on buttons; `/joy`
  buttons 15-17 (keyboard `7` `8` `9`), lit from `/arm_teleop/speed`. Normal
  is unchanged; Slow halves it; Fast is 17.2 deg/s per joint, 1.35x Normal's
  ceiling and 1.1-1.5x its tool speed at full stick. Fast was made safe by
  measuring first: all six joints timed at speed 20 from the ready pose,
  28.8-31.2 deg/s (`docs/mycobot-hardware.md` section 0), so
  `joint_velocity` is now the measured 0.50. `test_set_topics.py` (speed
  section), `test_control_panel.py` (speed row), `test_bridge.py`.
  **Not yet seen on the arm**: no one has driven it at Slow or Fast. Slow is
  the level to watch, for stick-slip.
  The plan as it stood when the operator deferred it on 2026-10-01, from the
  measurements that day (`docs/mycobot-teleop-investigation.md`, entry
  "joint1's real speed"):
  - **Three numbers move together**, or teleop either outruns the arm or
    clamps itself. They are the URDF's `joint_velocity` (0.37 rad/s, in
    `mycobot_280_macro.xacro`), the bridge's `MEASURED_SPEED` and
    `MEASURED_DEGPS` (speed 20 and a 21 deg/s slew ceiling, in
    `mycobot_bridge.py`), and `cartesian_teleop`'s `linear_scale` and
    `angular_scale` (0.037 m/s and 0.185 rad/s). Their comments explain the
    coupling.
  - **There is headroom without touching the servo speed.** Joint1 really does
    about 30 deg/s at speed 20, while teleop tops out near 12.7 deg/s - 0.6 of
    `joint_velocity`. Raising `joint_velocity` toward the real 0.53 rad/s would
    allow up to about 18 deg/s with the same 0.6 headroom, at the same servo
    speed.
  - **Faster than that needs a higher servo speed.** Joint1 does about 37 deg/s
    at speed 25 and 43-47 at speed 30 (`scripts/mycobot_speed.py`).
  - **Measure joints 2 and 3 before any increase.** (Done for all six,
    2026-10-07.) They lift the arm against
    gravity, and one shared limit has to suit the slowest joint. The base was
    confirmed bolted down on 2026-10-01, which is the precondition
    `docs/mycobot-hardware.md` section 0 sets for moving joint 2.
    `mycobot_speed.py` allows only joints 1 and 6 today, so it needs extending
    for 2 and 3, with care over which direction lifts.
  - **Slower is always safe.** Scaling teleop's inputs down needs no
    measurement.
  - **Where the knob lives is open.** (Decided in D-022: `/joy` buttons.) The `/joy`-only rule in
    `station-contracts.md` governs what DRIVES the arm; read it before deciding
    whether a speed setting is an input on `/joy` or a station setting.
- [x] `python3-pyqt5` reaches a fresh machine — **already true, by the better
  mechanism.** See below.

**Demo when done:** click the icon on the Pi desktop and the whole stack comes up.

**Evidence — the launcher, run on the Pi 2026-09-20:**

```bash
env -i HOME="$HOME" PATH=/usr/bin:/bin bash scripts/run_station.sh --check
#   ok: ROS jazzy and the workspace both sourced
#       ros2        : /opt/ros/jazzy/bin/ros2
#       arm_station : /home/orbitalreach/arm_ws/install/arm_station
#       display     : none        (a warning, not a failure - see below)

python3 -m pytest test/test_station_launcher.py -q      # in src/arm_station
#   -> 16 passed
```

**`--check` exists so the launcher can be tested at all.** It does everything the
real run does — sources ROS, sources the overlay, confirms `ros2` and
`arm_station` are reachable — and then starts nothing. Without it the only way to
test the environment setup would be to bring the whole exhibit up.

**`env -i` is the point, not a detail.** Run from a developer's terminal this
script will always appear to work, because the shell has already sourced
everything for it. That is exactly how the bug class shipped here before:
`bootstrap.sh` ran rosdep before sourcing ROS, and the dev box's `~/.bashrc` hid
it until the first real Pi. A launcher test that inherits the tester's
environment is testing the tester's environment.

**A missing display is a warning, not an error.** Over SSH there is none, and
`--check` has to stay usable there. The script also refuses to *guess* — forcing
`WAYLAND_DISPLAY=wayland-0` would break a machine running X11, and
`docs/station-gui-testing.md` section 2 already documents the right incantation.

**Teardown is `kill_sim.sh`, and it has to survive the window closing.** This
paragraph used to say the trap reaped the supervisor and the GUI itself. It did
not. Its `kill -9 $!` hit the `ros2 run` wrapper, so the supervisor outlived
every session, and the GUI was never in its list at all. Closing the terminal
window could also kill the cleanup partway through, and on the station host
that left a whole stack running (2026-09-28). Now `kill_sim.sh` reaps the
station's processes by name, and `cleanup` traps HUP and holds signals off
until the reaping is done. `docs/station-gui-testing.md` section 4 has the
mechanism.

**Evidence — teardown, on the station host 2026-09-28.** The real
`run_station.sh` was run under a pty, headless, and closed the way GNOME
Terminal closes it. Before the fix, 50 ms between the two SIGHUPs left
`ros2 launch`, `robot_state_publisher`, `ros2_control_node` and
`cartesian_teleop` running. After it, nothing survived:

- the window closed 0, 10 or 50 ms apart after a Ctrl+C;
- the window closed 50 or 150 ms apart without one;
- the GUI crashing;
- `kill_sim.sh` run by hand.

Later the same day the GUI stopped ignoring Ctrl+C, and a Ctrl+C alone now ends
the whole session: nothing was left 15 s later, with the window still open and
the launcher exiting 0. `test_station_signals.py` covers the GUI's half; its
bridge test fails on the old code with "still running 10 s after SIGTERM".

```bash
python3 -m pytest test/test_station_launcher.py -q      # in src/arm_station
#   -> 31 passed    (not from VS Code's terminal - station-gui-testing.md sec 4)
python3 -m pytest test/test_station_signals.py -q      # needs ROS sourced
#   -> 5 passed
```

**Evidence - SHUT DOWN (D-025), on the station host 2026-10-12.** No arm, no
plug and no camera Pi was touched: every run below is headless, or against fake
power nodes on a private domain.

```bash
python3 -m pytest test/ -q                      # in src/arm_station, snap env stripped
#   -> 948 passed   (876 before; +51 test_station_shutdown.py, +20 shut_down/wake
#      in test_camera_pi_power.py, +1 launcher)
```

End to end, the real `station_app.main()` from `src/` on `ROS_DOMAIN_ID=97`,
`LOCALHOST`, against a fake `arm_power` and `camera_pi_power` speaking the real
topics and QoS, with only the confirmation answered by the script (the fakes'
clock; a second run was the same within 30 ms):

```
5.07  arm_power -> CHECKING
5.57  arm_power -> PARKING
5.58  /joy: PARK pressed by the station
6.58  arm_power -> STOPPING
7.58  arm_power -> OFF
7.58  camera shutdown request
7.58  camera_pi_power -> STOPPING
9.09  camera_pi_power -> OFF
      station: main() returned 0
```

and with `--no-ros` the confirmation's plan was empty and `main()` returned 0
at once. Negative controls, each a mutation in a copy of the package: counting
OFF without the node taking the request up, asking the cameras with the arm,
going on after a failure, readiness lifting the page, `shut_down` cutting before
the halt, `wake` cycling a live plug, the page shown before the run is known to
have started (a node can go busy while the Yes/No box is up), and a failed SHUT
DOWN leaving TURN ARM ON offered - 8 of 8 caught. A ninth (the shell
de-duplicating reports before the run hears them) changed nothing observable;
the docstring that claimed it would was wrong, and was corrected.

**`--install-launcher` places the icon twice**, and the second one is the one
that matters. The menu entry in `~/.local/share/applications/` is what a search
finds; the copy on `~/Desktop` is what is simply *there* when the trailer is
opened and nobody wants to go hunting.

**The icon shipped broken once, and the lesson is about which renderer.** The
first version put its rationale in a comment ABOVE the `<svg>` tag. GNOME drew
a blank page icon and said only "Couldn't recognize the image file format" -
while the XML was well formed, librsvg was installed, `svg` was in
gdk-pixbuf's format list, and **QtSvg rendered it perfectly**.

The cause: gdk-pixbuf picks a loader by SNIFFING the first bytes of a file, and
a 650-byte comment pushed `<svg` out of that window. The fix was moving the
comment inside the tag.

The general rule, which is the part worth keeping: **check desktop assets with
the renderer the desktop uses.** Verifying the SVG with Qt is exactly what hid
this - Qt has its own parser and does not care where the tag sits.
`test_gdk_pixbuf_can_actually_draw_the_icon` now asserts with gdk-pixbuf, and
`test_the_svg_tag_is_near_the_top_of_the_file` asserts the root cause directly,
because a blank page icon points nowhere near it.

**The icon is drawn, not borrowed from a theme** — `scripts/arm-station.svg`,
a cartoony robot arm reaching for the same gold star the mission-complete
picture uses. It reads as *this* machine at a glance, which matters on a screen
a child is looking at. Thick rounded strokes and high contrast on purpose:
nothing thin enough to disappear at the 24px menu size.

`Icon=` is an absolute path rather than a theme name. A custom icon that is not
in the icon theme cache silently falls back to a generic one, and the cache is
not guaranteed to have been refreshed the first time the launcher is clicked.

**GNOME will not run a desktop launcher it does not trust.** It shows
"Untrusted application launcher" and does nothing when clicked, with no error
anywhere — and being executable is not enough. The file needs the
`metadata::trusted` flag, which only `gio` can set. That step is easy to miss
and looks exactly like a broken script rather than a permissions rule, so the
installer does it and says which of the two happened. A machine with no
`~/Desktop` (a headless Pi) gets the menu entry and no complaint.

**`Terminal=true` in the `.desktop` is deliberate.** An exhibit that fails in
front of children needs to say why to whoever is standing there; an icon that
flickers and does nothing is worse than a window with an error in it.

**`python3-pyqt5` needed no change, and that is the finding.** It is already an
`<exec_depend>` in `arm_station/package.xml`, and step 4's rosdep line installs
every such key on a fresh machine — confirmed with `rosdep keys --from-paths src
--ignore-src`, which lists `python3-pyqt5` among its 18 keys, and with
`rosdep resolve` for the station's ROS deps (`controller_manager_msgs` →
`ros-jazzy-controller-manager-msgs`, and so on). Adding it to bootstrap's
explicit apt line would have been a second copy of a dependency, which
`bootstrap.sh` already argues against for `python3-pygame`. A note now sits
beside that argument so the next reader does not "fix" this.

(Those ROS keys are absent from `rosdep keys` output on this machine only
because rosdep omits keys it can already satisfy locally.)

### POWER SWITCHES: the plugs without the station · `BUILT 2026-10-31` (D-055)

A second icon, **Power Switches**, beside the station's on the desktop and in
the menu: one window showing each smart plug (REAL ARM, CAMERAS, ROOM LIGHTS),
whether it is on, whether its computer answers, and TURN ON / TURN OFF for
each, with TURN EVERYTHING OFF under them. For when the station has been
force-quit or will not respond, which leaves every plug on. Each off goes the
SHUT DOWN way: the computer shut down over SSH first, its plug cut only once
it is quiet. `scripts/run_power_switches.sh`, `power/switches.py` (the rules),
`power/switches_app.py` (the window); `remote-power.md` s15 has how to use it.

**Evidence, on the station host 2026-10-31.** No plug was switched and nothing
moved:

```bash
python3 -m pytest test/ -q        # in src/arm_station, snap env stripped
#   -> 2404 passed, 1 skipped before the build (the launcher check, which runs
#      the installed copy); test_power_switches.py alone is 53 at the
#      commit (this said 52, counted before the last test was added)
env -i HOME="$HOME" PATH=/usr/bin:/bin scripts/run_power_switches.sh --check
#   -> real arm: Matter plug node 2, computer 192.168.50.2; cameras: node 1,
#      computer 192.168.0.246; room lights: node 3
```

The installed window, run offscreen under `env -i` for 25 s with nothing
pressed, read the three real plugs (all OFF, answered 19:55:15, :18 and :20)
and pinged both computers (silent, as their plugs were off). Negative
controls, six of them a rule broken in a copy of the package: the arm's silent
computer cut, a refused or unfinished shutdown cut anyway, TURN EVERYTHING OFF
going on past a failure, the arm switched off without asking, the display
reading with every try, and CUT POWER NOW switching an unreadable plug; and the
plug colour not re-polished, patched in memory. 7 of 7 caught, each by the
test written for it.

**Not yet tried:** any switch through the window, on any plug; its icon
clicked from the desktop; and how it shows a station that is still running,
which was tested only against a fake `ps`.

**The icon was marked trusted only on a second try.** `--install-launcher`,
run from VS Code's terminal, could not: the snap breaks `gio`
(`station-gui-testing.md` s4, Lessons from POWER SWITCHES). It was marked by
hand with `gio set` under `env -i`, and read back as trusted.

---

## Mission lighting · `IN PROGRESS` 2026-10-12 (D-030)

Teachers set each mission's room lighting: per strip a colour, a brightness
and blinking. Hardware and firmware: `docs/led-strips/`. Design: D-030.

- [x] Firmware: linear brightness, blink per strip (interval, fade, never
  under 0.5 s), dim white at power-up. Seen working on the bench strips,
  `docs/led-strips/README.md`
- [x] `arm_interfaces` (`Blink`, `StripLight`, `LightScene`) and the `lights`
  node, with `~/.config/arm_station/lights.toml` (evidence below)
- [x] `run_station.sh` starts `lights` where `lights.toml` exists, and
  `kill_sim.sh` reaps it (`test_station_launcher.py`); `--check` reports it
- [x] Mission schema 2: a `lighting` section, `null` unless a teacher gives a
  mission its own; version 1 missions migrate to `null`, the station's dim
  white; seeds at 2; room left for lighting per step later
  (`test_lights_station.py`)
- [x] Mission editor, "Room lighting": "Give this mission its own lighting",
  "Same for all strips", per strip colour (nine swatches plus "Custom..."),
  brightness %, blink (interval 0.5-10 s, smooth fade), TEST LIGHTS. Driven
  headless in `test_lights_station.py`; rendered and looked at 2026-10-12
- [ ] A drawing of the room in the editor. Deferred: `lights.toml` does not
  say where each strip is, only its name
- [x] Station start and mission closed: dim white. Mission opened: its
  lighting (evidence below). Since 2026-10-30 start and closed show the
  lighting between missions, which is dim white until one is chosen
- [ ] Check the swatches against the real strips (they were chosen on a screen)
- [x] A third Linkind Matter plug, **node 3**, for the 24 V supply and the
  ESP32's brick (a surge strip on the plug): paired 2026-10-13, stays off
  after a power cut. On at the icon if off (D-026); off at SHUT DOWN, last
  (D-025). Live on the plug, through the lights node: off/on, the ESP32
  answering within 8 s of the plug reporting on (an upper bound). `test_lights.py`, `test_station_shutdown.py`
- [ ] Inside the enclosure: tune `lights.toml`'s curve; check the station's
  cameras for banding
- [ ] A second decoder at address 013: strips 5-8. In the firmware since
  2026-10-30 (`3ade45c`): flashed over Wi-Fi, all eight strips read back over
  HTTP. The OptiPlex's `lights.toml` lists strips 1-6 as `strip_1` to
  `strip_6` (labels "Strip 1" to "Strip 6", to be renamed for the walls they
  light). Not yet seen lit on decoder 2, and not yet driven by the lights
  node with six strips
- [x] Lighting between missions, in Options beside the music (2026-10-30,
  D-030): the editor's lighting section in a window, behind the PIN, with
  TEST LIGHTS, and CANCEL puts the room back. Kept in
  `~/.config/arm_station/idle_lighting.json`. A mission with no lighting of
  its own still shows the usual dim white. `test_lights_station.py`
  (three of its tests checked against broken copies); rendered headless with
  six strips. Not yet used from the icon

**Evidence — the lights node, 2026-10-12, on the OptiPlex:**

```
# scratch script: the installed `lights` on ROS domain 87, localhost only;
# two scenes from `ros2 topic pub`, then the ESP32 read back over HTTP
#   state: ONLINE
#   scene 1 -> Strip 3 ON brightness 84 (0,255,0); Strip 4 ON brightness 255
#              (255,56,0), blink ON, interval 2.0 s   <- as the node computed
#   scene 2 -> both ON brightness 35, white, blink OFF
# test_lights.py: 42 passed; arm_station suite: 1184 passed
```

**Evidence — the station's side, end to end, 2026-10-12, OptiPlex:** the real
`MissionPanel`, `LightingDirector` and `StationBridge`, wired as `station_app`
wires them but offscreen, on ROS domain 87 with the installed `lights` node;
the ESP32 read back after each stage:

```
#   station started -> Strip 3, 4: ON 35 white, blink OFF
#   mission opened  -> Strip 3: ON 56 (79,0,255)  (screen purple 150,0,255 at 50%)
#                      Strip 4: ON 255 (0,255,255), blink ON
#   BACK pressed    -> Strip 3, 4: ON 35 white, blink OFF
# test_lights_station.py: 24 passed; negative controls (no close signal,
# 0.1 s blink allowed, lighting always saved) each failed exactly its test
# arm_station suite: 1209 passed
```

## Teacher call and Lunar Lander · `IN PROGRESS` 2026-10-13 (D-034)

A finished mission calls the teacher, and can offer a game for the wait.
Design: D-034. The game: `docs/lander.md`.

- [x] `/station/attention`, latched: true from MISSION ACCOMPLISHED until it
  is left, false at start (`test_lander_station.py`)
- [ ] The teacher's light itself: a node that owns it and listens to
  `/station/attention`. Not chosen yet (open question below)
- [x] Mission schema 4, `lander_game`: version 3 migrates to false, seeds at
  4, the editor's tick box "Offer Lunar Lander on the finished page"
- [x] PLAY LUNAR LANDER on the finished page where ticked; opens the game's
  window, brings it forward if open, closes it when the page is left
  (`test_lander_launcher.py`, including a real start, SIGUSR1 and SIGTERM)
- [x] The game: start page with the high scores, a name box ("Space Cadet N"
  if blank, counted), START; five worlds, stars, three landers; keyboard,
  mouse and on-screen buttons; score saved at GAME OVER or on closing with
  points (`test_lander_game.py`, `test_lander_scores.py`,
  `test_lander_window.py`); drawn offscreen and looked at
- [x] Options: "Clear the Lunar Lander high scores", behind the PIN
- [ ] Played by a person, on the station's screen, from the icon: does the
  window open in front of the station, and does a second press bring it
  back? GNOME's focus rules decide both, untested
- [ ] A touch screen: two fingers at once (lean and rocket) is coded for, and
  not tried; PyQt5 cannot fake a touch in a test
- [ ] Is the Moon easy enough for the youngest? Watch a few children play
- [ ] The F310 in the game: needs the station to stop flying the arm from
  it while the game is open (D-034, rejected for now)

**Evidence (2026-10-13, the OptiPlex, offscreen):**

```
# test autopilot, two laps of the five worlds, seeds 0-5, nearest pad:
#   10 of 10 landed every time, no crash; least fuel left at a landing 26%
#   (lean limit 12 deg: crashes leaning into Europa's gusts, half a tank left)
# frame cost, the real GameView drawn into a QImage, 300 frames while flying:
#   1120x700  median 2.79 ms, p95 3.25 ms   (16.7 ms at 60 Hz)
#   1920x1080 median 4.13 ms, p95 4.81 ms;  physics 0.08 ms a frame
# real child process: python3 -P -m arm_station.lander, offscreen;
#   SIGUSR1 after 4 s -> still running; SIGTERM -> exit 0
# arm_station suite: 1568 passed
```

## Physical control panel · `IN PROGRESS` 2026-10-23 (D-040)

A custom panel the students fly the arm from: a key switch, five toggles,
three joysticks, buttons, an encoder, two 3-position switches, three slide
pots, three displays and five lights. Someone else is wiring it. **Since
2026-10-23 it is known to be a teammate's Raspberry Pi 1 on the cable
network, reading five shift registers and an ADC, with every input
measured once** (`control-panel.md` s9). The plan, each control mapped, the
draft interface for its builder and the open questions:
`docs/control-panel.md`. Design: D-040.

**The panel on a Pi 3 B+, measured again, 2026-12-01 (`control-panel.md`
s14):** the teammate's Pi 1 B+ is now a Pi 3 B+ with the same card, and
the panel was rewired again since s12.
- [x] Every control found again with the checker, the user working each
  one; the map in `panel.yaml` and `test_panel.py`
- [x] The sliders, wired top to bottom and offset, scaled between ends
  `panel.yaml` gives each (`wiring.pots`)
- [x] The knob's direction, which was a guess: clockwise counts up
- [x] `panel-direct` up on the OptiPlex's `eno1`
- [x] Switch 1 on GPIO 3 wakes the halted Pi
- [ ] The fault that blanks every input after IR5's own when the board
  flexes (s14): reseat IR4 and IR5, reflow IR4 pin 9 to IR5 pin 10
- [ ] The sliders' 0.28 V offset from the ADC's ground
- [ ] The station's start of the sender reads the ADC on bus 1 (s12)
- [ ] The new map flown through the station, from the icon

**The three 7-segment displays, 2026-12-04 (`control-panel.md` s24):**
the teammate's MAX7219s, wired to s10's plan.
- [x] A display check (`scripts/panel_display_check.sh`), run on the
  panel: every chip lights; MAX 1 is the speed, MAX 2 the mission, MAX 3
  the time, in `panel.yaml`
- [x] The station draws them: the time, the mission's clock
  (`/station/mission_clock`, the GUI's), the gripper's speed from TF, as
  DISPLAYS lines from `panel_driver`; the sender drives the chips with
  `--displays 3` (`test_panel_displays.py`, a real driver against a fake
  panel)
- [ ] Built on the OptiPlex (`arm_interfaces`, `arm_station`), and the
  keeper restarted
- [ ] The new sender and unit on the panel's Pi, and the three seen
  through a mission
- [ ] The longest display write on the Pi (its STATUS line), and the
  knob's missed steps with the displays on
- [ ] The mission display's dots, and one segment each of the speed
  display's 4 and 7, dark in the check (the user: a note for now)

**The faceplate's printed names, 2026-12-05 (`control-panel.md` s25):**
the user's picture of the panel's top names every part.
- [x] The manual's Control Panel page and Mission Manual use the printed
  names, with the picture numbered (manual repo, `0cfa4d4`)
- [ ] Which of the screen's names follow the panel: the user, from s25's
  table
- [ ] Light E, printed HELP: on for every freeze, or for Help's own
- [ ] Which job BIG MOVE and SMALL MOVE do (the user: "ignore this for
  now but make a note")
- [ ] The knobs' small words, and which wired stick is under which
  printed one, read off the panel

**No longer waiting** (2026-10-15): the head lock holds since 87c2bc1 ("A
lock holds" above). What that means for a switch that re-sends it is in
`control-panel.md` s3, the head switch's row.

**The startup switches and lights, 2026-11-18 (D-072, `control-panel.md`
s11):** the user's newest layout, six switches, lights A-J, eight lit
buttons, which overtakes the key and T1-T5 below. Built and tested on the
demo laptop; nothing wired or run on the OptiPlex or the panel's Pi.
- [x] Decision entry, stub committed first (D-072, `4fb33ba`)
- [x] Lights A-J, the help light and the lit buttons' and knobs' lights
  worked out by the station (`panel/startup.py`); no blink at three
  flashes a second or more
- [x] Who is in charge of switches 3-5, the panel or the screen, kept
  across restarts; the freeze working with switch 6 off (`always:`)
- [x] Startup switches in CONTROLS' mode list, the switches and lights
  on screen (`ef3d25f`, `fa0c925`)
- [x] Switch 3 CAMERA FEED OFF (every tile since 2026-12-01, D-072's
  amendment), switch 4 the room dark, switch 5 the real
  arm or the screen arm, switches 1 and 2 SHUT DOWN
- [x] `/station/panel/lights` and the LIGHTS line to the Pi; the Pi's
  sender blinking them, reading switch 1, waking the OptiPlex and halting
  (`8143ee4`)
- [x] `panel_keeper`: the screens, the station and the power-off, with
  the session (`e2dfdf7`)
- [x] The user's answers (2026-11-18): switch 1 or 2 off with the real arm
  standing puts up a box (back on and rest it, or SHUT DOWN ANYWAY);
  switch 2 off a full SHUT DOWN; the page has switches 3-5 only; the
  monitors by `ddcutil` (`scripts/monitors.sh`); the panel's Pi on the
  OptiPlex's own port, the router by a USB adapter
- [ ] The OptiPlex's cables and connections (s11, "The panel's cable"):
  `panel-direct` on `eno1`, the adapter on the Archer with `.220` moved to
  it; the cameras, the plugs and the DDS profile checked after.
  **2026-11-30: the adapter's half done**, with `192.168.50.220` (the arm)
  moved too, which the list had missed; `panel-direct` waits for the Pi's
  cable
- [ ] Wake-on-LAN on the OptiPlex: BIOS, `ethtool eno1` armed, tried after
  a shutdown and after a power cut
- [ ] The monitors: `ddcutil detect`, `getvcp D6`, then `monitors.sh`, on
  the real ones
- [ ] `panel_keeper` installed with the session; power-off permission
  checked (`CanPowerOff`)
- [ ] The Pi's unit installed (the teammate's OK); `sudo -n` for `pi`
- [ ] Switch 1 on GPIO 3 after the ADC has moved; every switch re-checked
- [ ] A light checker, and `wiring: outputs:` corrected from it
- [ ] Each switch and light tried on the panel, s11's order
- [ ] The displays (built 2026-12-04, s24, not yet on the Pi); the volume
  and flashlight sliders; the knobs as "master"; MISSION LOG lines for
  the switches

**SCREEN MODE, 2026-11-21 (D-079, `control-panel.md` s13):** switch 6
drives the screen with the arm frozen, and plays Exploration Descent.
Built on the `screen-mode` branch and merged into `main` 2026-11-22
(`6e7d171`), so live at the station's next start; never run with the panel.
- [x] Decision entry, stub committed first (D-079, `f9042fd`)
- [x] The engine: `on_while: heard`, `screen_while`, the `screen:`
  section; THE SCREEN IS IN CHARGE as the panel's off (`set_ignored`)
- [x] The pointer and ring over the station's windows, with the rules for
  children, tested on the station's own pages offscreen
- [x] The freeze on `/arm_teleop/set_halted`, Help kept; J, the knobs'
  and the buttons' lights; MISSION LOG lines
- [x] Exploration Descent from the panel, through the game's stdin
- [x] The station from the branch, offscreen, against a probe: frozen on
  switch 6 on, let go on off
- [ ] `panel.yaml`'s `wiring:` corrected to s12's map, before the panel is
  plugged in: until then SCREEN MODE follows the SCREENS switch
  (`control-panel.md` s13, "Not done")
- [ ] On the panel, with children: the times and speeds, the ring's size,
  the banner's place
- [ ] Under X11 with RViz in the ARM VIEW, and across the two monitors

A panel without a panel:
- [ ] `arm_interfaces` `PanelState` and the outputs message (the arm half
  went without them: `sensor_msgs/Joy`, D-047; still wanted for the station
  half)
- [x] `panel_driver` over TCP, reading the Pi's raw lines rather than
  section 6's STATE lines (D-047, 2026-10-23); tested against a local
  server and run against the real panel
- [ ] The SHOW lines: the station telling the panel its lights and displays.
  **The lights done 2026-11-18 as LIGHTS lines (D-072)**; the displays
  built 2026-12-04 as DISPLAYS lines (`control-panel.md` s24), not yet on
  the panel's Pi
- [ ] A desk window of switches, sliders and sticks that stands in for the
  panel, so it can be tried before the hardware exists
- [x] `resources/gamepads/panel.yaml` (D-047): the wiring and the GUI's
  layout, switch 5 as the panel's on/off
- [ ] Absolute switches in the gamepad engine: mode, head, speed bands;
  re-asserted when the station reports otherwise. Today they act only when
  moved
- [ ] Who wins, in Options behind the PIN (proposed, to confirm): PANEL
  FIRST (default), SCREEN FIRST (the screen's settings beat the panel's
  switches), IGNORE THE PANEL (Help and the door still work); kept across
  restarts; a confirmation listing
  what changes when the panel's switches take over again
- [ ] A physical stick moved at the same time as an on-screen one wins (the
  gamepad's too); the on-screen controls stay live

The station features it needs (each useful on its own):
- [ ] Help: freeze, a latch the station reports, and the teacher light; a
  second press, by anyone, unfreezes and puts the lights out; works even
  when the panel is ignored
- [x] The lights enable (T3), since D-072 switch 4: in the GUI's lighting
  director, not the `lights` node
- [x] The camera feed enable (T2), since D-072 switch 3, on the camera tiles
- [ ] Camera feed liveness on a topic (for L2)
- [ ] A SHUT DOWN request a node can send (for T1 off)
- [ ] The mission's start and stop on a typed topic (display 2): from the
  press of START MISSION to MISSION ACCOMPLISHED or back to the list
- [ ] The gripper's speed in mm/s, worked out from TF (display 3)
- [ ] The output volume, through the `sound` node. Since 2026-11-11 that is the on-screen Volume slider, which Pot 1 moves (`control-panel.md` s3)
- [x] The door freezing the real arm, under its own name, not "enclosure";
  works even when the panel is ignored; DOOR SENSOR OFF behind the PIN for
  a broken sensor. Built 2026-11-30 (D-061, amended), in teleop, so the
  panel cannot affect it; not yet tried on the arm
- [ ] Assisted on the mode switch: the arm holds still and the log says why

Boot and power:
- [ ] The `panel` node as a user service, started at boot
- [ ] T1 on starts the station; T1 off runs SHUT DOWN
- [ ] Key off: SHUT DOWN if the station is running, then the host shuts down
  and the panel goes dark. Only a turn to off counts (a host started by
  its own button with the key off is left alone). The key wired as a
  signal to the panel's board, agreed with the builder. Proposed
  2026-10-24 (`control-panel.md` s10, D-049): the panel's Pi halts with the key
  off and the key on GPIO 3 wakes it (the ADC moves to GPIO 20 and 21),
  Wake-on-LAN starts the host, a master switch cuts the 12 V
- [ ] The monitors

The real panel:
- [x] Every input measured once at the Pi, raw: which chip pin each control
  lands on (2026-10-23, `control-panel.md` s9; `scripts/panel_input_check.py`)
- [x] Flown in the GUI on the screen arm through `panel_driver` (the user,
  2026-10-23: 38,397 lines in 12.8 minutes, none lost)
- [ ] The knob (encoder): counted on the Pi since D-047 (124 steps, 7
  missed, in its first session); which way is clockwise and how many steps
  make a click are guesses, to set from the user turning it. No push switch
- [ ] The panel's sender started at boot on its Pi, a service there (needs
  the teammate's OK); today it runs only while an SSH session holds it
- [x] Forward and Backward on their own two new buttons (IR1.E, IR1.F),
  squares 1 and 2 Switch joint and Go to rest (the user, 2026-10-24;
  measured with the checker the same day, every other control unmoved)
- [ ] Not wired yet (the user, 2026-10-23): the indicator lights, the
  7-segment displays, the key switch. The wiring plan for the lights and
  displays (2026-10-24, nothing built): `control-panel.md` s10, D-049.
  The user is wiring them:
  - [ ] Three light boards (a 74HC595 and a ULN2803 each), OR1's enable
    moved from GND to GPIO 18 with a 10 kOhm pull-up; each light tried
    from 3.3 V before its 595 goes in
  - [ ] One light's current measured on 12 V, to size the supply
  - [ ] Three MAX7219 display boards and the 74AHCT125; each display
    mapped and proved common cathode on the bench first
  - [ ] A check that lights each output and display in turn, the user
    naming them: the input checker's twin, piped over SSH like it
  - [ ] The ground check: the sliders' bottom readings with every light
    on, then off
  - [x] The halt-and-wake check (s10, "The key switch"): done
    2026-12-01 on the Pi 3 B+, with switch 1 on GPIO 3 and the ADC already
    on GPIO 20 and 21 (s14)
  - [ ] Wake-on-LAN set in the OptiPlex's BIOS, and tried after a
    shutdown and after a power cut
- [ ] Re-run the checker after every rewiring: inputs move by accident
- [ ] Every control measured through the driver, one at a time
  (as `gamepad.md` s2-3); latency; unplugged and plugged back in

**Evidence (2026-10-23, the OptiPlex and the panel's Pi):** a recorder piped
over SSH logged every input change while the user worked each control in
turn, about 2 s apart. 31 of the 32 inputs the teammate named changed, each
for its own control; the 32nd, the knob's push, does not exist. Their names
are right except A1-A4 (swapped in pairs), the joystick directions (J1 and
J2 every direction reversed, J3 up and down only) and the sliders (numbered
the other way round). The 3-way knobs read one input at each end and none in the
middle. The sliders span 0.38-3.30 V. The teammate's gpiozero reading
managed 17-23 reads a second; RPi.GPIO with no sleeps 1261, and the same
bits.

## Printed tags · `IN PROGRESS` 2026-10-20 (D-042)

AprilTags printed and stuck on objects: a camera that sees one knows which
it is and, calibrated, where. For scan-to-learn (a card about the object a
student's camera finds) and, later, assisted mode (the overhead camera
locates a part; a child holds forward or back). `docs/fiducial-tags.md`.

- [x] `arm_vision`: `tag_detector` on `/cameras/<id>/tags`, the catalog
  `tags.yaml`, and `make_tag_sheet`'s size test sheet
- [x] The size test on the real overhead camera (`fiducial-tags.md` s9,
  2026-10-29)
- [x] Calibrate the overhead camera, at 1600x1200; its file found by
  `cameras.launch.py` per camera and size (s10, 2026-10-29)
- [x] **The camera tiles (D-052)**: yellow and green outlines, a tap on a
  green one opens its card above the grid; the station starts a detector
  per real camera (s11, 2026-10-29). Offscreen-tested; not yet seen on the
  station's screen with a real tag
- [ ] The arm camera: calibrate it, and its mount on the flange in the
  description (s9's measurements)
- [x] The card in its own window, and OBJECTS AND TAGS for teachers: new
  objects, their tags printed and measured (s11, 2026-10-29).
  Offscreen-tested; not yet used on the station
- [ ] A scan step in missions
- [ ] Assisted mode: an anchor tag, an object-poses topic fed by Gazebo
  first, `/joy` buttons 3-5

**Evidence (2026-10-20, the OptiPlex):** `arm_vision`'s tests, from `src/`
with the import asserted: `48 passed, 1 skipped` (the skip is
`test_copyright`, as in every package here). Among them, the PDF rendered by
`pdftoppm` at 300 dpi gives back all six tags within 1 px of their sizes and
a 100 mm bar. Negative controls on a copy, after the unbroken copy passed:
one cell of margin, rows drawn bottom up, corners reordered, no iterative
pose, and `ambiguity` always 0 were each caught by their own tests. On domain
87, localhost only, a synthetic `sim_overhead` camera at 10 Hz: the installed
node placed a face-on tag at (-0.1003, 0.0000, 0.5014) m for (-0.10, 0, 0.5)
and a 40-degree one at 40.2 degrees, and published its outlined picture when
`ros2 topic echo` subscribed (`fiducial-tags.md` s5). Not run on a real
camera.

## Assisted mode · `IN PROGRESS` 2026-10-29 (D-053)

The arm plans the path to pick a thing up and put it somewhere; a child
holds a button to go along it. In the simulation first. `docs/assisted-mode.md`.

- [x] `/objects` (`arm_interfaces/SceneObjects`), fed by the twin's truth
  (`sim_objects.py`); checked live on a private twin
- [x] Drawn in the ARM VIEW (`object_markers.py`); offscreen-tested, not
  yet seen in the station's RViz
- [x] Stage 1: teleop's ASSIST mode, on `/joy` buttons 3, 4, 20, 21:
  legs planned and checked, the stick along them, confirm, pause, previous
  and next, the gripper on the confirm; flown end to end on the mock stack
  and a private twin (s6). Nothing in the GUI sends a plan yet
- [x] Stage 2: PATH, the waypoint list beside the cameras, and ASSIST in
  the controls and the F310 (s7). Not yet used from the icon
- [x] Stage 3: right-click a thing in a camera view (the sim's things via
  `sim_view_objects.py`, real tags), numbered badges in every view and the
  ARM VIEW (s8). Not yet used from the icon
- [x] Stage 4: missions that bring their waypoints (schema 6, the mission
  editor's waypoint rows, PATH filled as a mission opens); Block Tower
  Training's six flown to the end by script on a private twin, which took
  a searched travel height and the grip's shortfall in the planner (s9).
  Not yet used from the icon, and the station's own copy of Block Tower
  Training is older than its waypoints: add them in the editor
- [ ] The gamepad's way in and out of ASSIST (the operator's choice of
  buttons); the physical panel's ASSIST layout
- [x] A tag localiser feeding `/objects` on the real arm (`tag_objects`,
  started with the station, only while the real arm is on), and where a
  tag is on its 3D model in OBJECTS AND TAGS: its face, which way its top
  points, its offset (s10). Tested on drawn pictures and a private domain;
  not yet on a real camera picture
- [x] The test cube under the real arm camera (the operator, 2026-10-29):
  placed by `tag_objects`, +/-1 mm by its own estimate, and drawn in the
  ARM VIEW; the arm would not go to it, 0.295 m out, past where it can
  point straight down (s11)
- [x] 2026-10-30, after the operator's first flights (s11): every step a GO
  TO, Follow a path in the mode list, EXIT PATH, GO TO ➜ beside the next
  step, a GO TO that tilts towards what pointing straight down cannot
  reach, and a thing grabbed by hand carried. Offscreen-tested; not yet
  used from the icon or on the real arm
- [ ] The real arm's tagged things in the SIMULATION views, copied into the
  twin (the operator asked, 2026-10-30): not built
- [ ] The arm camera's pictures stamped about 1 h 49 min behind the
  OptiPlex's clock (s11): not looked into
- [ ] Jitter near a tagged thing on the real arm with Along the path held
  (the operator, 2026-10-30; s14): 43 re-plans in 88 s in teleop's log,
  reproduced offscreen; four fixes proposed, waiting for the operator's
  go-ahead
- [ ] One Forward and back and Point the head's Move in Follow a path (the
  operator, 2026-11-11; s17): along the path far away, along the head once
  there, Move to line the jaws up at any time. Offscreen-tested; not built
  into the install, not flown
- [ ] The overhead camera's anchor tag; then the real arm, with the
  operator's go-ahead. 2026-11-12: anchors planned for all five fixed
  cameras (the four corners and a fisheye overhead, none on hand yet), and
  twelve candidate tags, four each at 50, 75 and 100 mm, are in `tags.yaml`
  and as PDFs for the operator to print (`fiducial-tags.md` s12). No node
  reads an anchor yet. **Paused** the same day at the operator's word;
  built instead, D-070: each fixed camera has a rough place from where it
  hangs, its things on `/objects/vicinity` only, and the fisheye's
  calibration model (s13). Drawn pictures only; nothing reads
  `/objects/vicinity` yet. 2026-11-18: the sound node does (D-073), and
  the corner-camera section below has what follows

## Block coding · `BUILT 2026-10-28` (D-050)

The robotics team asked for block coding to drive the arm and the
enclosure. Built: TurboWarp Desktop (an offline Scratch, its own window)
with our extension of arm blocks talks over localhost to `block_bridge`,
which feeds the GUI as a gamepad-like `/station/code/joy`, so `/joy` stays
the only way in. BLOCK CODE in the ARM VIEW's title row switches it on,
on the screen arm only. Installed, run end to end on the mock stack
offscreen, and flown by the user in TurboWarp. Since the same evening the
stage shows the arm in 3D and TurboWarp opens on a starter project with
the blocks in it, **seen so far only in a TurboWarp with no window.** How to
use it, and what was measured: `docs/block-coding.md` s9.

- [x] s6 test: one TurboWarp block reaches a Python listener on 127.0.0.1
  (2026-10-28, HTTP and WebSocket, TurboWarp Desktop 1.17.0; the stop sign
  reaches it too; `block-coding.md` s6.1, s6.2)
- [x] Decision entry for the bridge (a localhost server), stub committed first (D-050)
- [x] `block_bridge`, the extension, and a BLOCK CODE button (s9), in `install/`
- [x] The user loads `arm_blocks.js` in TurboWarp and flies the screen arm with it (2026-10-28)
- [x] The arm on TurboWarp's stage, and a starter project with the blocks in it (s9.1, s9.6)
- [x] The stage's arm in 3D: RViz's models through three.js (s9.2, s9.3 third round)
- [x] Mission blocks: move above a thing, down until it stops, point the gripper, speed, holding?, tower built (hat too), put the blocks back, say out loud; the starter builds Block Tower Training's tower (s9.1, s9.3 fourth round)
- [ ] The user sees both from the icon: restart, BLOCK CODE, green flag
- [x] The simulation's world: background, sky and ground colours, light (day to dark, any colour), flashlight, add/move/recolour/remove things, start the scene over (s9.1, s9.3 fifth round; mission ideas s9.4a)
- [x] Install it: `arm_interfaces`, `arm_gazebo`, `arm_station` with the station closed (2026-10-29)
- [x] Things to add per mission: moon rocks, satellites, astronauts, Mars rocks, rocket stages, craters (`arm_gazebo/config/things.yaml`, s9.1)
- [x] Landscapes for the backgrounds (the Moon, Mars, Earth, space, a spaceship bay), walls off outdoors, a floor grid; docking modules, ports, spaceship, lander, rover (s9.1, s9.3 seventh round)
- [ ] `arm_station` built with them: waits for the session editing `power/` to commit
- [ ] The room's real lights from block code (s7 step 5): not designed; sound is done ("say ... out loud")
- [ ] The real arm: the user's decision (s8)

## The flashlight · `IN PROGRESS` 2026-11-02 (D-056)

A flashlight for the arm, dimmed by an ESP32 through a 2N3904: a Flashlight
slider under the sticks in CONTROLS, in every mode, that holds its level;
FLASHLIGHT CONNECTED and NO CONTACT WITH THE FLASHLIGHT in the MISSION LOG;
and the screen arm's spotlight following the same slider. Off until the
station host has `~/.config/arm_station/flashlight.toml`. How to use it, the
wiring, and what was measured: `docs/flashlight.md`.

**Evidence, on the station host 2026-11-02**, with no real light driven by
the station (`flashlight.md` s8 has the rest):

```bash
# snap env stripped, each from its package in src/
python3 -m pytest -q test/   # arm_hardware -> 229 passed, 1 skipped
python3 -m pytest -v test/   # arm_station, offscreen -> 2433 passed
python3 -m pytest -q test/   # arm_gazebo -> 277 passed
```

The installed `flashlight_driver`, started as `run_station.sh` starts it,
against a fake board on a private domain: ONLINE, a level of 0.5 reached the
board as `LIGHT 55` within 0.05 s, and SIGTERM, to the session or to the node
alone, left its last line `LIGHT 0`. That run found the light left on when
the relay was killed with the driver; the relay now goes dark however it
ends.

- [x] The wiring lit the real flashlight from a test sketch (the user, 2026-11-02)
- [x] Decision entry, stub committed first (D-056)
- [x] Firmware, relay, driver, the slider, the log lines, the twin's spotlight; tested
- [x] `firmware/flashlight` flashed onto the board, and answering the repo's relay on the OptiPlex (2026-11-02, `flashlight.md` s3)
- [x] `flashlight.toml` on the station host, `board = "jetson"` (2026-11-02)
- [x] The driver through the Jetson: `RELAY READY` and ONLINE on the station's first start (2026-11-02 18:49:03)
- [x] The real light follows the slider only while the real arm is flown; the screen arm's spotlight always does (the user, 2026-11-02; D-056 amended)
- [ ] The station without its lag since `dff893d` (the twin's lost x bits, `flashlight.md` s9): the user to say
- [ ] The real light seen following the slider
- [ ] The twin's spotlight seen dimming in a running Gazebo (`flashlight.md` s6)
- [ ] One of the physical panel's sliders driving it (which one: open)
- [ ] Its mount in the GUI, with the camera mount (the user: "more details to come")

## The magnet on the flashlight's board · `IN PROGRESS` 2026-11-05 (D-037, D-058)

The electromagnet end effector (D-037), switched by the flashlight's ESP32
on D25 and D26, through one relay and one driver: `flashlight_driver` owns
the board, and the real arm's `magnet_driver` hands it the magnet's
commands. Switched by the gripper's own controls, as since D-037. Live only
with Magnet the TOOL, on the real arm, and `flashlight.toml` on the
station host. `docs/electromagnet.md` s10.

- [x] The magnet switched from the ESP32 on the bench: ON, then OFF at the test's 3-minute limit (the user: "magnet was on, and then it just turned off", 2026-11-05)
- [x] Decision entry, stub committed first (D-058)
- [x] Firmware, relay, both drivers, the launch; tested (`arm_hardware` 243 passed, 1 skipped)
- [x] The combined firmware flashed, and run on the real board through the installed drivers (2026-11-05, `electromagnet.md` s10)
- [ ] The voltage at the magnet's leads, a part dropped at OFF, how warm it gets
- [x] The board on a powered hub on the Jetson, the hub on the arm's plug, and run through it by ssh as the station does (2026-11-05, `electromagnet.md` s10)
- [ ] From the icon: Magnet as the TOOL on the real arm, switched by Open / close
- [x] CONTROLS: the gripper's slider is OPEN and CLOSE, held, their words following the tool (D-059, 2026-11-05; offscreen and unit tests)
- [x] CLOSE double-clicked reverses the magnet for 2 s; with the lidar, CLOSE records and OPEN pauses its cloud (D-059; unit tests)
- [x] The magnet OFF whenever the station starts (D-058 amended, 2026-11-05)
- [x] The reverse's firmware flashed (2026-11-06, with the door's, D-061)
- [ ] A double-click seen on the real magnet

## The panel's speakers · `BUILT 2026-11-05` (D-060), never run on the Pi

The station's music and voice on USB speakers at the control panel's Pi as
well as on the station host: a copy of the host's output, sent to the Pi.
Mute the host to hear only the panel. Off until the station host's
`panel.toml` has a `[speaker]` table. How to switch it on, the bring-up
steps for the Pi, and what is measured: `docs/sound.md` s8. Design: D-060.

**Evidence, on the station host 2026-11-05**, the Pi not reachable
(`No route to host`), so everything but the Pi:

```bash
# snap env stripped, ROS isolated on domain 113, from src/arm_station
python3 -m pytest -q test/   # 2548 passed; test_panel_speaker.py is 28 of them
```

The host's output muted, its copy still carried the station's music (RMS
3623). A 65 s rehearsal through the real capture: 59.9 s of sound sent in
60.0 s, the queue at 90-100 ms, no corrections or gaps. The installed
`panel_speaker` connected, and left no GStreamer behind on SIGTERM.

- [x] Decision entry, stub committed first (D-060, `d09b4f4`)
- [x] Both halves, `run_station.sh`, the reaper's list, tests (`fb7105f`); built into install 2026-11-05
- [x] Muting the host leaves the panel's copy playing (measured)
- [x] The speakers' plugs: USB power and a 3.5 mm plug (the user, 2026-11-06: Amazon Basics Stereo 2.0). Plugged into the OptiPlex for now; whether they move to the panel's Pi is not decided
- [ ] Their power: a powered USB hub, or their own plug (about 1 A, against the Pi 1 B+'s 600 mA)
- [ ] `sound.md` s8 bring-up, steps 1-5: a tone from the Pi, then the host's sound on it
- [ ] Step 6: `ssh_user` and `[speaker]` in the OptiPlex's `panel.toml`, heard from the icon
- [ ] The Pi 1 playing and reading the panel at once (`panel_sender.py`'s scans a second, with and without)
- [ ] The two clocks measured, and no clicks heard
- [ ] Whether the host's volume reaches the panel's speakers. It no longer decides the panel's Pot 1, which moves the station's own Volume slider (2026-11-11)

## The enclosure door · `BUILT 2026-11-06` (D-061); holds the real arm since 2026-11-30, not yet tried on the arm

The user's magnetic switch on the enclosure's door, on D33 of the
flashlight's ESP32: `flashlight_driver` says `OPEN`, `CLOSED` or `UNKNOWN`
on `/station/door/state`, and the MISSION LOG says THE DOOR IS OPEN or THE
DOOR IS SHUT at each change. Like the flashlight it needs `flashlight.toml`,
and with `board = "jetson"` it reads only while the arm is on.
`docs/flashlight.md` s10.

**Since 2026-11-30 (D-061, amended)** the real arm's `cartesian_teleop` holds the arm, and `gripper_teleop` the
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
`docs/flashlight.md` s10, "What the door does".

**Evidence, on the station host 2026-11-06**, the board on the OptiPlex's
USB (`flashlight.md` s10 has the rest):

```bash
# snap env stripped, each from its package in src/
python3 -m pytest -q test/   # arm_hardware -> 266 passed, 1 skipped
python3 -m pytest -v test/   # arm_station, offscreen -> 2578 passed
```

- [x] The switch wired to D33 and GND (the user, 2026-11-06)
- [x] Decision entry, stub committed first (D-061, `d2675f3`)
- [x] Firmware, relay, driver, the log lines; tested, with negative controls in a copy
- [x] Flashed, and the door read from the real board through the repo's relay and the installed driver (2026-11-06)
- [ ] Seen in the MISSION LOG from the icon
- [ ] The cut wire reads OPEN (D33's wire pulled with the door shut)
- [x] Whether UNKNOWN freezes the real arm as an open door does: yes (the user, 2026-11-30)
- [x] The real arm frozen while the door is not shut, the screen arm not (`control-panel.md` s3): built 2026-11-30, tested on live nodes
- [x] DOOR SENSOR OFF behind the PIN: built 2026-11-30, offscreen-tested
- [ ] The real arm seen held with the door open, and going on once shut and driven
- [ ] THE ARM WAITS FOR THE DOOR seen in the MISSION LOG from the icon
- [ ] L4 on the panel

## Sounds on tagged objects · `BUILT 2026-11-06` (D-062), not yet heard

A teammate's idea, the user's rules: an object with a printed tag may carry
a sound, faint once a camera has seen the tag, the nearest louder and
clearer as the arm comes near, in full when it is scanned, then quiet until
scanned again; Options can mute them all. Simulation first: a scene thing
may carry a tag, the twin's views report it as a tag they see, and the
Simulation mission Sound Hunt hides three seed objects with sounds. How it
works, how to try it, the levels: `docs/sound.md` s9. Design: D-062.

**Evidence, on the station host 2026-11-06**, the operator's station open,
so nothing built into `install/`: the new `SceneState` from a scratch
overlay (`sound.md` s9, Lessons).

```bash
# snap env stripped, ROS isolated on domain 113, from each package in src/
python3 -m pytest -q test/   # arm_station -> 2640 passed, 1 failed
python3 -m pytest -q test/   # arm_gazebo  -> 306 passed, 2 skipped
```

The one failure is `test_station_launcher.py`'s unknown end effector, on
the D-063 session's uncommitted tool change, which touches none of these
files; the two skips are the goal tests, for Sound Hunt, which has none.
`test_object_sounds.py` and `test_object_sounds_station.py` are 44 of the
2640. Negative controls in scratch copies, each package's unbroken copy
run first: a closed card still heard, every heard object as loud as the
nearest, beacons that do not loop, the music not ducked under a card, a
seed over a teacher's number, a card that never says it closed, a tag read
half out of the picture, two things on one tag: each failed its test.

- [x] Decision entry, stub committed first (D-062, `462c5d3`)
- [x] The rules, the player and the node; the editor's sound, the card's open and closed, Options' mute; the twin's tags; Sound Hunt and its seeds; tests
- [x] Levels measured through the player's own filter and gain, on each seed sound (`sound.md` s9)
- [ ] Built into install, with the station closed: `arm_interfaces arm_gazebo arm_station`
- [ ] Sound Hunt flown from the icon and heard; the levels tuned by ear
- [ ] Whether only the arm's camera should hear, in the twin (the user to say)
- [ ] A teacher's object with a sound, its printed tag held up to a real camera
- [x] Sound from where the object is: left and right, for the stereo pair (D-064, below)
- [x] The radar of seen objects, and the sound-direction strip (D-064, below)

## The adaptive gripper · `BUILT 2026-11-06` (D-063), before it arrived

Elephant's myCobot Adaptive Gripper as a fifth tool: TOOL > Adaptive
gripper, on the screen arm, the twin and the real arm, with the gripper's
usual OPEN and CLOSE. Modelled since 2026-09-15; fitted on link6 the way the
flexible gripper is, its PARK pose, the bridge's type 1 and block code's
"the gripper" added 2026-11-06. Nothing has run on the arm, and it is not
yet in `install/`. The arrival steps, and what to check the first time:
`docs/adaptive-gripper.md`.

**Evidence, on the station host 2026-11-06**, the operator's station
running, so nothing was built:

```bash
# snap env stripped, each from its package in src/
python3 -m pytest test/   # arm_teleop -> 896 passed, 1 skipped
python3 -m pytest test/   # arm_station, offscreen -> 2641 passed
python3 -m pytest test/   # arm_hardware -> 271 passed, 1 skipped
```

`arm_bringup` 77 passed. `arm_gazebo` 301 passed, 2 skipped and 5
failed, each `'SceneState' object has no attribute 'tags'`: D-062's
new field, waiting for `arm_interfaces` to be built (that session's
note); none of the five touches a gripper. Negative controls against a copy of HEAD's description in a
scratch prefix (`station-gui-testing.md` s4, 2026-11-06): the new fitting
and PARK tests failed there (3 of 22), and the bracket test's adaptive case.

- [x] Decision entry, stub committed first (D-063, `5a93421`)
- [x] The model fitted as the flexible gripper is (+225 deg, ESTIMATED from the meshes), its tcp turned like it, the twin's bracket taken off it
- [x] PARK: the flexible gripper's pose, 17.8 mm above the table by FK; the other fitting's joint 6 worked out (`adaptive-gripper.md` s3)
- [x] The bridge: pymycobot type 1, servo 7, its five followers, no acceleration written
- [x] TOOL > Adaptive gripper, both grippers named, the box as wide as its item (offscreen: the lidar row's floor 873 px, from 891)
- [x] Block code: "use the gripper" means either; the stage draws its fingers
- [x] `mycobot_gripper_check.py --gripper adaptive`
- [ ] Built into install (`colcon build --packages-select arm_station arm_hardware`, the station closed)
- [ ] Seen in Gazebo on the twin since the fitting changed
- [ ] The gripper here: which way round it fits, its weight
- [ ] Its first motion, the gripper check under a pasted approval: type 1 answered, 0 closed, the stroke's time
- [ ] From the icon: TOOL > Gripper (was Adaptive gripper) on the real arm, OPEN and CLOSE held
- [ ] Whether its servo wants the acceleration raised, as the flexible gripper's did

## The radar and the sound finder · `BUILT 2026-11-06` (D-064), not yet on the screen

The user's aside to D-062: every tagged object a camera has seen as a blip
on a radar, named once scanned and "Unknown" before; and a sound finder,
the sounds' directions round the arm with the one faced in the middle,
taller as the arm comes near. Two pictures `object_radar` draws from what
the sound node hears and publishes as cameras, live only while `/objects`
arrives. And each object's sound panned left or right by the same bearing,
for the user's stereo pair on the OptiPlex. How to read them, and what is
measured: `docs/sound.md` s10. Design: D-064.

**Evidence, on the station host 2026-11-06**, the operator's station open,
so nothing built; the new messages from the scratch overlay (`sound.md`
s9, Lessons).

```bash
# snap env stripped, ROS isolated on domain 113, from src/arm_station
python3 -m pytest -q test/   # arm_station -> 2666 passed
```

`test_radar.py`, `test_object_sounds.py` and `test_object_sounds_station.py`
are 69 of them. Negative controls in scratch copies, the unbroken copy of
`test_radar.py` first: the pan mirrored, no pan correction, scans not
remembered, the radar mirrored, the finder mirrored, live without
`/objects`, drawn for nobody, the simulation side refusing a drawing, and
the radar logged as a camera: each failed its test. The pan through the
player's own chain, the rover near: -28.5 / -47.6 dBFS at -0.8, -31.5 /
-31.5 centred, -28.5 both together each time. Both pictures rendered and
looked at as PNGs. Until `arm_interfaces` is built, `arm_gazebo`'s tests
that read `SceneState.tags` fail against the old install (the D-063
session counted 5); against the overlay they pass.

**Evidence after the build, 2026-11-06, the station closed.** The user's
`colcon build --packages-select arm_interfaces arm_gazebo arm_station`
(`log/build_2026-11-06_22-21-25`, all three rc 0, the installed
`arm_station` the same as `src/`). The new `cameras.yaml` was loaded by the
installed registry (22 entries) before it was put in place, and refused by
`registry.py` as it was before D-064. Then `arm_station` again for
`heard_cameras` (`log/build_2026-11-06_22-32-14`). Against the real install, isolated on
domain 113: `arm_gazebo` 307 passed, 2 skipped (the `SceneState.tags`
tests pass now); `arm_station` 2668 passed; the other readers of
`cameras.yaml` (`arm_bringup`'s camera tests, `arm_lidar`'s
`test_cloud_views.py`, `arm_vision`'s tag tests) 132 passed.
Negative controls in scratch copies, each unbroken copy first:
`heard_cameras` without its filter failed
`test_only_lenses_are_heard_never_a_drawing`, and HEAD's `test_twin.py`
against the new `cameras.yaml` failed 2 (`sound.md` s10, Lessons).

- [x] Decision entry (D-064; its stub went out in `bba246e`, the D-063 session's commit)
- [x] `/station/sound/heard`, the pan, `object_radar`, the cameras-side pair, the registry's rule, the MISSION LOG left out
- [x] Built, with the station closed: `colcon build --packages-select arm_interfaces arm_gazebo arm_station` (the user's, 2026-11-06 22:21)
- [x] Then `sim_radar` and `sim_sound_finder` into `cameras.yaml`, the SIMULATION side's pair (`sound.md` s10); the twin's tests take only `source: sim` as Gazebo's views, and the sound node hears only lenses
- [ ] Seen on the station's screen in Sound Hunt, and the pan heard on the speakers
- [ ] Whether students read a turning radar rightly

## The arm's shake · `BUILT 2026-11-07` (D-065), not yet on the screen

A teammate's Phidgets 1104 vibration sensor on D34 of the flashlight's
ESP32, and a camera tile, ARM SHAKE, that draws it: the last 10 s as a
seismograph, a meter and one word (STEADY, SHAKING, BIG SHAKE). The board
sums its readings into 10 ms windows; `flashlight_driver` keeps them
streaming and publishes `/station/vibration`; `shake_view` draws the
camera `shake`. Wiring, protocol and the bench trial: `docs/flashlight.md`
s11. Design: D-065.

**To see it**: the board back on the Jetson's hub with the sensor wired,
the arm switched on (the board runs from its hub), the station opened, and
the ARM SHAKE tile, last in the CAMERAS strip, dragged onto a grid tile.

**Evidence, on the station host 2026-11-07**, the station closed.

```bash
# snap env stripped, from src/ (arm_station offscreen)
python3 -m pytest -q test/   # arm_hardware -> 307 passed, 1 skipped
python3 -m pytest -q test/   # arm_station  -> 2687 passed
```

`test_flashlight_driver.py` and `test_flashlight_relay.py` are 82 of the
first, `test_shake.py` 19 of the second. Ten negative controls in a scratch
copy of both packages, the unbroken copies first: each caught
(`flashlight.md` s11). The picture drawn from the bench's tap recording and
looked at as PNGs. Built: `arm_interfaces`
(`log/build_2026-11-07_01-25-14`), then `arm_hardware arm_station`
(`log/build_2026-11-07_01-41-23`), the installed files the same as `src/`.
Not run: the installed driver against the real board; not seen in the
station.

- [x] Decision entry (D-065; stub `2343b6a`)
- [x] The firmware's `VIB` (`a25dcff`), flashed and read on the bench
- [x] The relay passes `VIB`; the driver keeps it streaming and publishes `/station/vibration` (`arm_interfaces/Vibration`)
- [x] `shake_view` and the `shake` camera in `cameras.yaml`; started by `run_station.sh`, in the reaper's list
- [x] Built into install, with the station closed: `arm_interfaces arm_hardware arm_station`
- [ ] Seen in the station, the board on the Jetson
- [x] The sensor on the arm (2026-11-10): at NORMAL the arm's own motion does not show above its resting swing, at FAST only joint 1's, a little; firm taps do (`flashlight.md` s11, "On the arm"). Where it is fixed was not recorded
- [x] `VIBREC`, a 10 kHz recording of up to 2 s, to look for the hum (2026-11-10): in the firmware, flashed, through the relay, `scripts/vib_record.py`; run on the bench with no sensor (`flashlight.md` s11, "Recording the hum")
- [ ] A recording on the arm: still, then joint 1 at FAST
- [ ] Plan A, a bump line in the MISSION LOG (`flashlight.md` s11, "Three ways on")
- [x] Plan C, a BNO055: built 2026-11-10, the next section (D-067)

## The arm's motion, a BNO055 · `BUILT 2026-11-10` (D-067), read on the bench, not on the arm

The user's Adafruit BNO055 breakout on the flashlight's ESP32 (VIN from
3V3, SDA D21, SCL D22), because the piezo did not show the arm's motion.
The firmware's `IMU <ms>` streams the chip's own acceleration with gravity
taken out and its turn rates, 100 a second; `flashlight_driver` keeps it
streaming and publishes `/station/imu` (`arm_interfaces/ImuSamples`); the
ARM SHAKE tile draws it in place of the piezo while it arrives.
`scripts/imu_check.py` checks the chip with the station closed. Wiring,
flashing, protocol and what it costs the board: `docs/flashlight.md` s12.
Design: D-067.

**Evidence, on the station host 2026-11-10**, the station closed, no chip.

```bash
# snap env stripped, from src/ (arm_station offscreen), after the last edit
python3 -m pytest -q test/   # arm_hardware -> 355 passed, 1 skipped
python3 -m pytest -q test/   # arm_station  -> 2732 passed
```

`test_flashlight_relay.py` and `test_flashlight_driver.py` are 111 of the
first, 20 new; `test_shake.py` 33 of the second, 14 new. Eleven negative
controls in a scratch copy, the unbroken copies first: each caught. The
firmware built with no warnings. `imu_check.py` run against the fake board
(a chip, none, older firmware). Built: `arm_interfaces`
(`log/build_2026-11-10_23-08-23`); then `arm_hardware arm_station
arm_teleop` and `arm_gazebo` (`log/build_2026-11-11_00-03-02`), the
installed copies the same as `src/`.

- [x] Decision entry (D-067; stub `06b2457`)
- [x] Firmware `IMU`, compiled; the relay and the driver; `ImuSamples`; the ARM SHAKE picture; `scripts/imu_check.py`
- [x] Flashed 2026-11-10 on the OptiPlex's USB; it answers `IMU` (`IMU NONE`, no chip read), and its light, `VIB` and `STATE` still answer (`flashlight.md` s12)
- [x] Wired and read on the bench, 2026-11-10: at rest the meter's highest was 0.62 m/s^2, so STEADY is 0.8 (was 0.5, ESTIMATED); a first run, held as steadily, read 17 m/s^2: very likely the chip's fusion still settling after its set-up (`flashlight.md` s12, "First readings")
- [x] Built into install, with the station closed, 2026-11-11 00:03: `arm_hardware arm_station arm_teleop`, and `arm_gazebo` (`log/build_2026-11-11_00-03-02`); this also installed D-066
- [ ] Seen in the station, on the arm; BIG SHAKE and the trace's scale set from it
- [x] A calibration the board keeps and writes into the chip at each start; `scripts/imu_calibrate.py` (2026-11-10, flashed; `flashlight.md` s12, "Calibration")
- [ ] A profile saved on the bench, and the chip read straight after a power-on with it
- [x] Collision detection prepared, not run: `scripts/imu_motion_record.py` and `imu_motion_analyze.py`, and the day's steps (`flashlight.md` s12, "Collision detection")
- [ ] The sensor on the arm: a labelled run recorded and analysed; then the detector, or the finding that contact does not stand out

## A song for the finished page · `BUILT 2026-11-11` (D-033, amended), not yet heard

Each mission may have a second song, chosen in the editor under its
background music ("Music for the finished page"). From MISSION
ACCOMPLISHED it takes over, on a loop, until the mission closes; without
one the mission's own song carries on. Mission schema 7 (`complete.music`).
`docs/sound.md` s1, and s4 step 4 for the listening check.

**Evidence, on the station host 2026-11-11**, silent (no sound device):

```bash
# snap env stripped, ROS isolated on domain 141, from src/arm_station,
# with two other sessions' uncommitted arm_station edits in the tree
python3 -m pytest -q test/   # 2781 passed
```

`test_sound.py` and `test_sound_station.py` held 148 of them. Four
breaks, each in a scratch copy of the package (the unbroken copy first,
148 passed), each caught: the finish song not read from `mission.json`
(8 failed), the old prune that keeps only the mission's song (4), two
staged songs of one file name given one path (1), and the station not
connecting MISSION ACCOMPLISHED to the sound (1).

- [x] Model, store, editor row, director, station wiring, seeds at 7, tests
- [ ] Built into `install/` (the icon runs that)
- [ ] Heard on the station: a finish song taking over at MISSION ACCOMPLISHED, and the between-missions song back after

## The Volume slider · `BUILT 2026-11-11` (D-033, amended), not yet heard

A Volume slider in CONTROLS, beside the flashlight's, turns down
everything the station plays (music, voice, objects' sounds) and nothing
else; 100% is the station as before, and it is remembered across
restarts. `docs/sound.md` s11 has where it lives, the listening check and
the evidence: 2834 passed, `test_volume.py` 45 of them, and seven breaks
in a scratch copy each caught.

- [x] `sound/volume.py`, the node's gain on every level, the slider, the station's wiring, tests
- [ ] Built into `install/` (the icon runs that)
- [ ] Heard on the station, and on the panel's speakers once they run (`sound.md` s11, "By ear")
- [ ] The panel's Pot 1 moving it (`control-panel.md` s3)

## The operator's names and controls pass · `BUILT 2026-11-11`, not yet seen on the station

The operator's list of 2026-11-11, all on the station's own screens:

- **Mode list:** Manual mode (HEAD, was Point the head), Assisted mode
  (ASSIST, was Follow a path), Single joint mode (JOINT_EDIT, was One
  joint): `control_panel.py`'s `MODE_LABELS`. Most comments and docs from
  before this date use the old names.
- **No Done in Single joint mode.** The mode list leaves it, as it leaves
  every mode in it (`/arm_teleop/set_mode` goes from JOINT_EDIT to any
  mode). The gamepad's and keyboard's joint_edit button still toggle it.
- **Sticks and the lock row:** Local move (was Move, in Manual and Assisted
  mode) and Global move (was Aim); Head mode (was Keep the head) with
  Horizontal, Downward and Free (were Stay upright, Point down and Free
  aim). Those three words are `arm_teleop/config/joy_contract.yaml`'s
  labels, which the station reads from the INSTALLED share, so `arm_teleop`
  has to be built as well. The retired Fly the hand (D-041) keeps its Move.
- **"Fly the arm"** became "control" or "move" in the GUI's own lines, the
  log catalogue (`ARM_ON_SCREEN`'s title is CONTROLLING THE ARM ON SCREEN,
  29 of the 32 characters), block code's two "flies the arm" lines, and the
  twelve mission seeds (31 phrases; "Our space probe is flying" stays).
  Seeds reach only a station that never had them (`store.ensure_seeded`):
  this station's own copies, in `~/.local/share/arm_station/missions`,
  still say "Fly", and were left alone because every one already differs
  from its seed. Kept: teleop's log lines and `keyboard_teleop`'s printed
  help (old lock names), block code's "point down / stay level / turn
  freely", the Lunar Lander's flying.
- **PATH** opens from a tab down the cameras window's right edge, "◀ PATH"
  while shut and "▶ PATH" while open (`views.py`'s `PathTab`). The PATH
  button in the cameras' title row is gone.
- **RESET** on a radar tile is a framed button (`radarReset` in the theme).
- **MISSION LOG:** no ? button. A click on the line at the top, on the
  newest line, or on any history line shows what THAT message means; the
  history line explained is lit, and a second click hides it. The title
  row says "Click a message to see what it means". The box now shows all
  its lines with the history open; it had one of two, before as well.
- **Options:** a box on each line that switches something on or off, empty
  or ticked as it is; a small window and "..." on each line that opens a
  window; nothing on Delete and Clear the scores, which act at once.

Evidence: `arm_station` 2850 passed (domain 93, localhost only), and
`arm_teleop`'s contract, keyboard-contract and lint tests 67. Negative
controls on a scratch copy, each caught: a history click explaining the
top line (5 failed), `==` for `is` in telling two lines apart (1, once its
test was fixed: `station-gui-testing.md` s4), RESET in its old style (1),
a plain QLabel for the help box (1). The Options pixel test failed on the
first, blurry tick box (same lessons). Rendered offscreen and looked at:
the cameras window with PATH shut and open, CONTROLS in all three modes,
the log with a line explained, the Options menu.

- [x] Code and tests
- [x] Built into `install/`: `arm_station` and `arm_teleop`, 22:43 (copy
  mode, as found; afterwards `diff -rq` of `src/arm_station/arm_station`
  against the installed package printed nothing, and the installed
  `joy_contract.yaml` matched). The same build installed the Volume slider
  (`22d126e`) and the message strip's X (`ae4a1f9`), committed and unbuilt
  until then. A station already open runs the old code until it is closed
  and opened again.
- [ ] Seen on the station's screen: the tab, RESET, the Options marks, a click on a log line
- [ ] This station's own mission copies reworded, if the operator wants it

**Second round, 2026-11-12**, the operator again:

- **Options:** "the buttons in the options menu with checkboxes next to
  them look very similar to the options that open new windows". Both were
  outlined squares at 16 px. The tick box is now a sliding switch, grey
  with its knob left while off and green with it right while on, and a
  line that opens a window wears a blue window with an arrow coming out of
  it, both drawn 24 px across (`icons.MenuIconStyle` on the Options menu).
- **PATH follows the mode:** "closed by default unless assisted mode is
  on, then it opens by default, and closes again when at a different mode
  (obviously it can be opend and closed manually)". Every change of the
  arm's mode puts PATH back to that mode's default, open in Assisted mode
  and shut in any other (`CamerasView.mode_shown`); its tab opens or shuts
  it by hand in between, and its list is kept. Picking Assisted mode from
  the list still opens it at once. Opening a mission with waypoints fills
  PATH and no longer opens it by itself: a list going from no steps to
  some asks for Assisted mode while the arm is driven by hand
  (`waypoints_panel.mode_wanted`), and that mode change opens it.

Evidence: `arm_station` 2967 passed (domain 93, localhost only). Negative
controls on a scratch copy with the sibling packages linked beside it, the
unbroken copy first (106 passed): no 24 px style, the switch drawn blue,
and a PATH that only opens, each 1 failed. Rendered offscreen and looked
at: the Options menu, with one line lit and one greyed.

- [x] Code and tests
- [ ] Built into `install/`: not yet, as the station is open, and a build of `arm_station` now also installs D-068
- [ ] Seen on the station's screen

## What block code may say · `BUILT 2026-11-11` (D-068), not yet on the station

The say block offers only the station's phrases; a grown-up can let it say
typed words, through a filter, from Options with the PIN, until the
station closes. `docs/block-coding.md` s9.7 has how it looks, the lists
and the evidence: none of the station's 543 own sentences refused, 145 of
74,744 dictionary words, and the menu and the hidden block seen working in
a headless TurboWarp against a stand-in bridge.

- [x] `blocks/words.py`, `say_words.toml`, the bridge's gate, the extension's menu and hidden block, the Options switch, tests
- [ ] Built into `install/` (the icon runs that)
- [ ] Seen on the station: the Options line, the menu in TurboWarp, "say my own words" appearing, a phrase heard
- [ ] The lists mended from what the node's log refuses in use

## Labels in the ARM VIEW keep their words together · `FIXED 2026-11-11`, half built

The user: "there are random words floating around in teh 3d view". Every
text label in the ARM VIEW (a thing's name, PATH's waypoint numbers,
teleop's label over its arrows, Single joint mode's joint names) now sets
its space width, `scale.x`. Without it RViz drew each space as wide as a
letter A 1 m tall, and a label showed as one word far from its thing:
`tag 501` as `tag`, `HEAD   gripper` as `gripper` (`station-gui-testing.md`
s4, "A text marker's spaces", and its lessons). `a70e71b`.

Evidence: the four affected test files, 61 passed, from `src/` on domain
97; each new test failed against a copy of its module without the
`scale.x` lines. On the operator's ARM VIEW, a 3 s probe: at `scale.x` 0
one word, far off; at 0.25, 0.4 and 0.6 of the letter height, whole lines.

- [x] Code and tests
- [x] `arm_teleop` built into `install/` (`log/build_2026-11-11_23-05-21`,
  copy mode, as found): teleop's label and the joint names, from the next
  start of the arm's stack
- [ ] `arm_station` built into `install/`: the things' names and the
  waypoint numbers. Held while D-068 was unfinished in the tree; `6312a5d`
  has committed it, so one build installs both. A station already open
  runs the old code until it is closed and opened again
- [ ] Seen on the station: `tag 501` whole over its box, the arrows' label whole
- [ ] The arrows' label says `HEAD   gripper`: teleop's own mode names, not
  the names pass's Manual mode. Renamed, removed or kept, as the operator
  wants (asked 2026-11-11, not yet answered)
- [ ] 0.4 of the letter height was chosen on a 642x281 px ARM VIEW, where
  the letters are a few pixels tall; not yet looked at full size

## Station Lite, for school laptops · `IN PROGRESS` 2026-11-12 (D-069), step 1 done 2026-11-21

The station's own GUI and arm logic in one Windows process, all simulated,
for laptops with 8 GB of RAM. The design, the measurements behind it and
the lessons are in `docs/station-lite.md`; the code is in `lite/`, and
`python3 lite/run_lite.py` starts it.

- [x] 1. The stand-ins, on the OptiPlex: `rclpy` and the messages, a numpy
      PyKDL, the screen arm. Done when the station's GUI flies the arm
      with no ROS on the path. Done 2026-11-21, on this Linux machine
- [x] 2. The drawn ARM VIEW and scenes. Done when Block Tower Training can
      be finished. Done 2026-11-22, through the GUI in assisted mode
- [x] 3. The laptop layout, and hardware-only controls hidden. Done
      2026-11-22: one window, fitted to the screen's width
- [ ] 4. Windows: sound, paths, packaging, a run in a small virtual machine
- [ ] 5. The IT package, and a school laptop when one can be had

**Evidence so far** (2026-11-12, OptiPlex, one core, offscreen): a 3D
picture drawn with QPainter and no graphics card, 6,080 triangles in
10.5 ms a frame and 12,160 in 21.3 ms (`lite/tools/draw_bench.py`,
`docs/station-lite.md` s6). Nothing has run on Windows.

**Step 1's evidence** (2026-11-21, `docs/station-lite.md` s6 and s7):
`lite/tests/test_lite_runs.py` starts Lite whole, offscreen, from a shell
with no ROS; the splash lifts in under 0.75 s, the on-screen stick moves
the arm, and while it flies /proc shows no socket and no child process,
and nothing is written outside Lite's own folder. Teleop's parameters are
robot.launch.xml's for the screen arm, evaluated by launch's own parser
and read by the real rcl (`test_launch_params.py`). 94 passed in
`lite/tests`, 197 passed and 2 skipped in `lite/tests_against_real`.
Flying freely, a teleop tick costs about 5 ms of its 20 in Lite; held
against a wall, 94-125 ms (16.6-22.6 ms on ROS), and the window still
keeps time. Open, the user's: which PyKDL Lite ships (s7).

**Step 2's evidence** (2026-11-22, `docs/station-lite.md` s6 and s7): the
SIMULATION views and the ARM VIEW drawn with QPainter, handed to the
station's GUI in Gazebo's and RViz's places with its code unchanged; the
scene played by `sim_scenes.py`'s rules, with arm_gazebo's `sim_objects.py`
and `sim_view_objects.py` running unchanged. `lite/tests/test_tower_runs.py`
finishes Block Tower Training through the GUI in assisted mode: 1 passed in
99.9 s. Lite used three quarters of one core over a 100 s run. Open: the
window's timers run late with a mission open; a mission's first leg is
planned before its things are on /objects (also expected on the station,
not looked at there).

**Step 3's evidence** (2026-11-22, `docs/station-lite.md` s4 and s6):
`lite/station_lite/laptop.py` fits the station's own `single_window` to
one screen with its code unchanged: as many camera views at once as the
width takes (4 on a 1366 laptop: the window's least width 1,268 px
against the station's 1,574), only the twin's views, and no control that
needs the trailer. Lite's screen arm also now follows a trajectory as the
real mock arm does, held against it by `test_mock_arm.py`. And, the
user's word, Lite is flown from the keyboard: the CONTROLS panel takes no
room, F1 shows the keys, and Block Tower Training was finished by keys
alone (`test_tower_runs.py`).

**Step 4 so far** (2026-11-22 and 23, `docs/station-lite.md` s6 and s7):
what would have stopped Lite starting on Windows is mended in the station
(`signal.SIGHUP`, `ctypes.CDLL(None)`); the station's own sound node plays
through pygame, with the seed missions' pages spoken ahead by Piper; and
`lite/packaging/station_lite.spec` builds Lite into one folder, carrying
its own Python and no ROS, OpenCV or Gazebo, that flies the arm: 228 MB
here, as a Linux package (`test_package.py`). Open: the voice as OGG; which of
OBJECTS AND TAGS Lite shows; the run on Windows, which needs a Windows
machine or virtual machine.

## One window on each monitor · `BUILT 2026-11-16`, opened from the icon

The user plugged in a second monitor, as the finished station will have,
and asked for the cameras on one and the ARM VIEW and missions on the
other. With two monitors (or more), the station now opens the cameras
window maximized on the leftmost and the operations window maximized on
the next, as GNOME's Displays settings arrange them. With one monitor
nothing changes: both windows at 1280x800, where the desktop puts them.
`layout = "single_window"` in `station.toml` is untouched. Monitors are
read once, at the start: one plugged in later moves nothing.

Evidence: `test_shell.py` 15 passed, 8 of them new, and a scratch copy
failed them without the left-to-right sort (4), without the maximize (2)
and with the maximize asked before the window is on screen (1). On the
OptiPlex's two monitors, two probe windows through the same code each
came up maximized on its own monitor (`station-gui-testing.md` s4,
"Lessons from two monitors", which has why the maximize waits).

- [x] `ui/shell.py`'s `screens_for` and `show_maximized_on`, and tests
- [x] Built into `install/` (`log/build_2026-11-16_15-12-53`, copy mode,
  as found; `diff -rq` against `src/` then empty). The same build installed
  the Custom missions tab (`94df8af`) and "Exploration Descent"
  (`aa0f89e`), committed and not built until then. A station already open
  runs the old code until it is closed and opened again
- [x] Opened from the icon on the two monitors (2026-11-16 15:16): each
  window maximized on its own (`xwininfo`); the user, "seemed to work
  right". Something "cutoff on the new monitor" the user then fixed,
  with nothing changed on the computer; what it was is not known
  (`station-gui-testing.md` s4, "Lessons from two monitors")
- [ ] The ARM VIEW's RViz filling the maximized window: that start was
  looked at on WELCOME only
- [ ] The small tiles under the cameras grid cut their names ("left
  corner - STA" for "Back-left corner - STANDBY"), seen 2026-11-16 in the
  maximized 1854 px window. Whether they did at 1280x800 was not checked
- [ ] Which monitor the cameras go on, if the trailer's desk wants the
  other way round: today it is swapped in GNOME's Displays settings, not
  by the station

## Six cameras on two USB connections · `BUILT 2026-11-16` (D-071), run on the arm, not yet from the icon

The six real cameras did not all fit on the camera Pi: each mode of each
camera reserves a fixed share of a USB 2.0 connection (`camera-pipeline.md`
s7, "What fits"). Now the four corners run on the Pi at 1024x576
(`b46c5f4`), and the overhead and the wrist on the arm's Jetson's hub,
relayed to the station by `arm_hardware`'s `jetson_cameras` (`94d0632`).

- [x] The corners at 1024x576 on the Pi: all four published within 12 s of
  the service's restart, none dropped in the 2.5 minutes after (its
  journal); `test_camera_registry.py` holds the size
- [x] The relay, started by hand the way `run_station.sh` starts it: both
  cameras streaming 2 s later, all six at the station with no `camera_info`
  gap over 0.07 s in 15 s (a listen-only probe); `test_jetson_cameras.py`,
  `test_camera_launch.py`, `test_station_launcher.py`
- [x] The Pi's service starts only the corners since `94d0632`
  (`running 4 camera(s)` in its journal)
- [ ] Started by the station itself: needs the station restarted, which it
  was not through any of this
- [ ] The corners and the wrist at 18 frames a second, not 30: three
  cameras read have `exposure_dynamic_framerate` 1 (s6a's trap); nothing
  changed, the operator to say first
- [ ] Not yet seen: the relay with the arm switched off and on again

## Muting the music · `BUILT 2026-11-18` (D-033, amended), not yet heard

"Mute the background music" in Options, the line above the objects' mute
and a switch like it, behind the PIN: every song quiet, in a mission and
between them, while the voice and the objects' sounds play on. Remembered
across restarts; the song keeps going underneath, so unticking picks it
up where it has got to. `docs/sound.md` s12 has where it lives, the
listening check and the evidence.

- [x] The tick, its file, the node's mute, the station's wiring, tests (`e426948`)
- [ ] Built into `install/` (the icon runs that)
- [ ] Heard on the station, and on the panel's speakers once they run (`sound.md` s12, "By ear")

## The corner cameras: songs from their side, places learned, go and look · `IN PROGRESS` 2026-11-18 (D-073, D-074)

The operator, 2026-11-18 (`docs/corner-camera-direction-handoff.md`, in
their order): a song started from the side a corner camera saw its thing
on; each fixed camera's place learned from tags the arm camera sees with
it; then assisted mode sending the arm to look at a thing only a fixed
camera has seen, so the arm camera can place it. Real arm only: on the
screen arm every thing is on `/objects` already.

- [x] The ceiling at 0.787 m and the corners within 0.18 m (`b88b14f`), and
  arm_vision's tests set to them (`9445c21`)
- [x] Songs panned by a rough place, which never makes them louder (D-073):
  offscreen-tested
- [x] D-073 in `install/`: `arm_station` is symlink-installed (an egg-link),
  so the icon runs `src/`'s code from its next start
- [ ] D-073 heard on the real arm
- [x] A fixed camera's place learned from the arm camera (D-074): tested
  offscreen on synthetic sightings, and in `install/` the same way
  (`arm_vision` is an egg-link too)
- [ ] D-074 on the real cameras: `fiducial-tags.md` s14, "To check it on
  the real arm"
- [x] Assisted mode goes to look for a thing only a fixed camera has seen,
  with LOOK AROUND or FLY IT YOURSELF when it is not there (D-075):
  offscreen-tested, and in `install/` (`arm_teleop` and `arm_station` are
  egg-links), from the station's next start
- [ ] D-075 flown on the real arm: `assisted-mode.md` s18, "To try it on
  the real arm"

## HOME goes up and over · `BUILT 2026-11-18` (D-076), not yet run on the arm

The user, 2026-11-18: HOME should risk hitting nothing standing in the
enclosure, whose heights nobody knows, "as long as it doesnt break". HOME
now lifts the tool straight up first, crosses no lower than both ends and
comes straight down into HOME; from the rest pose it still goes back along
PARK's line. D-076 has the measurements, and the cost: HOME takes about
twice as long.

- [x] `home_route.py`, teleop's HOME, and their tests
- [x] In `install/`: `arm_teleop` is an egg-link, so the station runs it
  from its next start
- [ ] Watched on the screen arm
- [ ] Run on the real arm, watched: HOME from low down, from the tool held
  out level, and TURN ARM ON from rest

## Six cameras at once when the station opens · `BUILT 2026-11-19`, not yet seen on the station

The operator, 2026-11-19: the cameras window should open showing six, with
the six cameras as the big pictures. CAMERAS AT ONCE now starts at 6 (it was
4; 2 and 4 are still offered). The order is untouched: `cameras.yaml` lists
wrist, overhead and the four corners first, so those six fill the grid and
radar, sound finder and shake start in the strip. SIMULATION's first six are
its six cameras too, and LIDAR has six views in all.

Measured offscreen with the real `cameras.yaml`, at the cameras window's
client size on the station's left monitor, 1854x1011 (`station-gui-testing.md`
s4, "Lessons from two monitors"): the six tiles 590x386 px, and the strip
holding the three drawings. At 1920x1080, 612 px by 420-421. LIDAR has six
views, so at six slots it has no strip: its tiles are 590x448-449, and a tap
can bring nothing up there until CAMERAS AT ONCE is 4 or 2 (dragging one big
tile onto another still swaps). SIMULATION keeps two in its strip,
`sim_radar` and `sim_sound_finder`.

`THUMBNAIL_HZ` is defined in `camera_view.py` and applied nowhere, and never
has been (D-017's 2026-11-19 note): the one limit is the bridge's
`CAMERA_DRAW_HZ` (15), the same for every camera, big tile or thumbnail. So
moving two more into the grid changes the size they are drawn at, not how
often (read in the code, not measured on the station).

- [x] `DEFAULT_GRID_SLOTS = 6`, and tests (the strip tests ask for four slots)
- [x] Live for the icon: `arm_station` is an egg-link to `src/`
- [ ] Seen on the station's cameras monitor

## A second camera Pi, `orbitalreach-pi3` · `RETIRED` 2026-12-08 (D-077), set up 2026-11-19, never given a camera

The user bought a second Raspberry Pi 4B "in an attempt to reduce lag from
cameras": a second USB 2.0 connection, since the first Pi's is full with
the four corners at 1024x576. D-077: a camera whose `host` in
`cameras.yaml` is `pi3` is started on that board and nowhere else, the
board naming itself with `ARM_CAMERA_HOST=pi3` in its `ros.env`. Set up
from the demo laptop over the home Wi-Fi; everything about the board is
in `camera-pi-runbook.md` s8.

**Picking this up on another machine:**

- The commits are on the demo laptop only until the user pushes:
  `34fcfac`, `8171970`, `372928e`, `b2b6fde`, and these lines. Pull first.
- The board: `orbitalreach-pi3`, user **`orbital-reach`** (with a
  hyphen), `192.168.1.206` on the home Wi-Fi by DHCP. Only the demo
  laptop's key is in its `authorized_keys`: from a new machine the user
  runs `ssh-copy-id orbital-reach@<address>` in their own terminal.
- Its checkout is at `372928e`; it has internet but no GitHub key, so
  give it commits as a bundle (`camera-pi-runbook.md` s5).
- `/etc/sudoers.d/90-setup` still gives it passwordless sudo, kept for
  installing the camera service; remove it after that.

- [x] D-077's code: `cameras.launch.py` and `camera_watchdog.py` keep only
  this board's cameras, the registry takes `pi3` (`8171970`);
  `arm_bringup`'s tests 89 passed and `test_camera_registry.py` 66, and on
  a scratch copy the old filters failed 2 and 1 of the new tests
- [x] Health check (`camera-pi-runbook.md` s8): no undervoltage; the soft
  temperature limit hit under four cores' load, 85.2 C,
  `throttled=0xe0000`
- [x] Ubuntu upgraded, ROS 2 Jazzy and the workspace built by
  `bootstrap.sh` (`Summary: 10 packages finished`, `EXIT=0`), no desktop,
  `video` group, `ros.env` with domain 16
- [x] `run_cameras.sh --check` under `env -i`: `this board is host pi3`,
  nothing to start; a topic from the Pi received on the laptop on domain
  16, 75 messages at 5.1 a second
- [ ] A camera plugged in: its by-path name read, its modes, a picture
  looked at (`camera-pi-runbook.md` s4)
- [ ] Which cameras move: the user's to say. Suggested: the corners two
  and two, at 1024x576 as now
- [ ] Those cameras marked `host: pi3` with this board's `port_path`,
  `scripts/run_cameras.sh --install-service` here, and
  `sudo systemctl restart arm-cameras` on the first Pi
- [ ] In the trailer: a cable to the Archer, a DHCP reservation, a
  `fastdds.xml` naming its wired address (`camera-pipeline.md` s9)
- [ ] The station's health supervisor, Power Switches and RESTART CAMERAS
  know only the first Pi; no smart plug powers this one
- [ ] A heatsink and fan
- [ ] Whether the lag the user sees is less: the lag measured on
  2026-11-16 was on the station (`camera-pipeline.md` s9), which a second
  Pi does not change

## The LIDAR side's slice alone, a cloud that forgets, a cloud that leaves with its tool · `BUILT 2026-11-21` (D-078), not yet seen from the icon

The corner and overhead LIDAR views are off, and kept in code. SCAN
OPTIONS can make the cloud remember only its last 10, 50 or 200 sweeps.
And changing TOOL away from the lidar no longer leaves its last cloud in
the ARM VIEW. `docs/lidar.md` s20 has the evidence.

- [x] The views off, the ticks, the forgetting, the empty cloud on stop, and tests (2026-11-21)
- [ ] Seen from the icon: the LIDAR side, the ticks, and a TOOL change away from the lidar
- [ ] Whether 10, 50 and 200 are useful counts on the arm

## THE POWER WAS CUT and RESTART EVERYTHING · `BUILT 2026-11-24` (D-080), never through a real cut

The trailer's emergency stop cuts everything but the OptiPlex and the
control panel, the router included, and after it nothing told the operator,
and the arm and the lights stayed off. Now the supervisor says when two or
more devices go silent together, both windows show THE POWER WAS CUT, and
RESTART EVERYTHING, after a yes, brings back what the cut left off: the arm
on the screen arm, the lights' plug, and the camera Pi if its plug is off.
D-080 has the rules; `camera-pipeline.md` s9 has why the station's own
network may go deaf until the router is back.

- [x] The rule, the notice, `back_on`, the two request topics, and tests:
  13 breaks of the code on a copy, each caught, the unbroken copy passing
  first (2026-11-24)
- [ ] Built into `install/` on the OptiPlex. `arm_station` is an egg-link
  there, so the code is live at the next start once merged; `colcon build`
  is still needed for the new theme rules and catalog lines only if the
  install is a copy (check `install/arm_station/lib/python3*/site-packages/`)
- [ ] Pressed the emergency stop with the station open on the screen arm,
  with someone at the stop: how long until the notice shows, whether it
  shows before the stop is released, and RESTART EVERYTHING from there
- [ ] The same while flying the real arm, resting
- [ ] Shared memory in the OptiPlex's Fast DDS profile, so the station keeps
  talking through a stop (s9): tried there, with the camera Pi's traffic
  checked to stay on the cable
- [ ] The teachers' manual's "What the MISSION LOG says" rows for THE POWER
  WAS CUT and THE POWER IS BACK

## The real arm's printed end, from the operator's CAD · `BUILT 2026-11-28`, nothing looked at on the arm

The operator's SolidWorks assembly of what is printed on the flange (a
plate carrying the Arducam, the flashlight and a cable strain relief; LEGO
pins every tool goes on by; the lidar's and the magnet's printed stacks),
read without SolidWorks by `scripts/arm_end_from_solidworks.py` and drawn,
boxed and placed in the description: `wrist_camera:=arducam_flange` is the
whole plate now, a gripper sits 4.78 mm out on the pins' collar, the camera
moved to the CAD's place, and the magnet's face is 111.4 mm out on its
post. `docs/arm-end.md` has every number and how the files were read.

**Evidence, on the WSL2 dev machine 2026-11-28**, branch `arm-end-cad`,
each package built into the worktree's own `install/` (this machine's
`~/arm_ws/install` dates from 2026-10-28), private domain, snap env
stripped, from each package's `src/`:

```
arm_teleop    1055 passed, 1 skipped, 4 xfailed
arm_gazebo    307 passed, 2 skipped
arm_lidar     143 passed, 1 skipped
arm_hardware  407 passed, 6 skipped
arm_bringup   89 passed
arm_station   3394 passed, 30 failed, 24 errors   (the same files on main: the same 30 and 24,
                                                     no `websockets` module and no Gst typelib here)
lite          143 passed, 6 skipped, 2 failed     (both test_supervisor.py, failing on main too: D-080's power_cut)
```

The 4 xfails are strict: the plate's PARK clearance, below. Negative
controls on `test_arm_end_meshes.py` (in memory, the unbroken run first):
the lidar's standoff +2 mm, the pin seat +1 mm, the post 80 mm long and the
strain relief's box dropped each failed their test.

**And the twin, the same day**, branch `twin-plate`: the twin wears the
plate and `sim_wrist` rides its camera (`docs/arm-end.md` s6), the C1's
connector boxed. `arm_teleop` 1055 passed, 1 skipped, 4 xfailed;
`arm_gazebo` 309 passed, 2 skipped; `arm_lidar`, `arm_hardware` and
`arm_bringup` as above; `arm_station` 3399 passed, its failures and errors
only in the files above; Lite as above. A private twin rendered on the dev
machine: the plate in the corner view, the gripper in `sim_wrist`'s top
half at HOME. Negative controls on `test_twin.py` (in memory): hiding the
plate, not hiding the bracket, and the old bracket twin each failed.

- [x] Meshes, frames, collision boxes and masses from the CAD, in `arm_description`
- [x] Station Lite's URDFs and reduced meshes re-made
- [x] PARK with the plate on: by the boxes every pose puts the strain
      relief 59-62 mm under z 0, not known to touch; taken as it is, the
      operator 2026-11-28 ("i can reset manually easily if need be";
      `docs/arm-end.md` s4)
- [x] The camera's lens top: the CAD's 27.54 mm, the operator's choice 2026-11-28
- [ ] The claws' mounting, when their CAD exists: the 4.78 mm seat is ESTIMATED
- [x] The twin wears the plate, and sim_wrist rides its camera (2026-11-28, `docs/arm-end.md` s6)
- [x] The C1's cable connector boxed

## The real enclosure's floor, 70 mm up, for the real arm · `BUILT 2026-11-30`, not yet run on the arm

The operator: "the actual floor of the enclosure is about at the bottom of
joint 1 ... so the collision detection not working with the floor like it
should". The floor was z 0 in base_link, the bottom of the base block; the
real one is where joint 1's turning part begins, ESTIMATED 0.070 m from the
meshes (base top 0.073, link1's box bottom 0.0696). The operator's magnet
rest pose, set on the real arm on 2026-11-20, has its lowest moving part
0.079 up by FK, which fits.

- `arm_description/config/enclosure_real_floor.yaml`: the floor 0.070 and
  the ceiling 0.857 (0.787 over the floor), loaded after `enclosure.yaml`
  by `robot.launch.xml` for the REAL ARM ONLY (teleop and the drawn walls).
  The screen arm, Gazebo and the twin keep `enclosure.yaml`'s floor at 0
  until the mission scenes are raised with it: the operator, "get the real
  arm working first", the simulation later. That work is on branch
  `floor-height` (`0c1b3b2`, not merged), which found that pointing
  straight down the tcp reaches only 0.155 m at 20 cm out and 0.18 m at
  15 cm (base_link), so Block Tower Training, Moon Base, Build the Rocket,
  Station Resupply and Comet Catcher, and assisted mode's 60 mm hover over
  pedestal blocks, do not fit over the raised floor as they stand.
  **Overtaken the same night:** neither the branch `floor-height` nor any
  commit `0c1b3b2` exists in this repository (`git cat-file -t`: not a
  valid object; not among `git fsck --unreachable`'s commits either). The
  reach numbers held (0.155 at 0.20 m, measured again). The simulation's
  floor was done from the start in the next entry, and this file folded
  into `enclosure.yaml`.
- `cartesian_teleop`: link1 is left out of the floor test (FLOOR_EXEMPT):
  it stands at the floor for good and only turns, and counted it would read
  10.4 mm under the body bounds in every pose. `floor_z`: PARK keeps its
  10 mm over it, and refuses a rest pose more than 40 mm under it
  (PARK_BELOW_FLOOR; the bare rest pose ON its table had box corners 33.9
  mm under it). Every rest pose in `mycobot_teleop.yaml` is 89-104 mm under
  the real floor, so on the real arm PARK does nothing for a tool until
  SET REST POSE saves one; the magnet's saved pose stands (9 mm over).

**Evidence, on the station host 2026-11-30**, branch `real-arm-floor`,
`arm_description` built into a scratch overlay, private domain, snap env
stripped, from each package's `src/`:

```
arm_teleop    1094 passed, 1 skipped, 4 xfailed
arm_gazebo    312 passed, 2 skipped
arm_bringup   89 passed
```

`test_floor_height.py` (17): a copy without the link1 exemption failed 5,
and a copy without the rest-pose check failed 5, the unbroken copy first.
The launch file's `let`s, evaluated with the launch API and no launch:
the real arm's plugin gives `enclosure_real_floor.yaml`, mock gives
`enclosure.yaml`. Not run on the arm, and the 0.070 is not measured.

**Not installed here, found the same evening.** On `orbitalreach-latitude`,
a laptop with no real arm, which got `3ea907f` by `git pull` at 18:02:21
(the session that wrote it ran on another machine), `~/arm_ws/install`
(last built 2026-11-18) did not have the new file, while the symlinked
`robot.launch.xml` named it. launch_ros leaves a missing params file out
with a warning (`Parameter file path is not a file`,
`launch_ros/actions/node.py`), so a real-arm launch from that install
would have run teleop on the old floor. `arm_description` was built
(`--symlink-install`, the mode the last build used) at 18:08, with nothing
running; launch_ros's own expansion of the installed launch file then gave
the real arm's teleop `enclosure.yaml`, `enclosure_real_floor.yaml`,
`mycobot_teleop.yaml` (which sets no bounds), each a file. The machine the
real arm is flown from was not looked at from here; since D-081 (below)
the icon builds at its start when `src/` has changed.

## The floor raised for everything: the screen arm, the twin, the missions, block code · `BUILT 2026-11-30`, Station Lite NOT done

The operator, after the real arm's floor (the entry above): "raise the floor
height for the other stuff (sim, missions, etc)". Branch `sim-floor`.

- **One floor for every arm.** `enclosure.yaml` holds it: interior z 0.070
  to 0.857, the bounds derived as before. `enclosure_real_floor.yaml` and
  `robot.launch.xml`'s `real_floor_config` are gone. So the screen arm's
  teleop, the drawn walls, the radar (x and y only), block code's picture
  and `tag_objects`' fixed cameras (their ceiling, 0.857 in base_link)
  have it, as the real arm's teleop had.
- **Gazebo** (the WSL physics sim and the station's twin, one xacro): a
  `floor` model, a slab from the ground plane up to 0.070 with a hole the
  base stands in (`floor_hole`, 92 x 99 mm: the base's collision box and
  1 mm each side; link1's box, turning, stays inside it). A model of its
  own, so the twin's outdoor backgrounds, which take the `enclosure` model
  away, keep it. The physics sim's `scene_objects` stand on it. Needs
  `arm_gazebo` built: the worlds are made at build time.
- **The scenes** (`sim_scenes.py`): `enclosure_floor()` reads interior_min
  z; a Scene stands on it (platforms' feet, decor, ground, sky, the grid,
  a background's scenery, the goal lights), a block let go over nothing
  lands on it, and block code's "add ... at height" counts from it. A scene
  file's heights were always from the floor and are unchanged.
- **The five tower missions did not fit.** Pointing straight down the arm
  reaches 0.155 m at 0.20 m out and 0.175 at 0.17 m (flexible gripper, to
  the 5 mm; 0.170 with the real arm camera's plate), and the last block of
  a three-high tower on the old 35 mm pad, raised 70 mm, needs 0.185. Block
  Tower Training, Moon Base Builder, Build the Rocket and Space Station
  Resupply: stands 0.17 m out (10, 40 and 70 deg left), the goal pad 10 mm
  tall, 0.17 m out at 50 deg right, clear of HOME (the real arm's HOME,
  which the screen arm shares, points the gripper down 46 mm over the
  floor at (0.20, -0.07)); the last block now needs 0.160. Comet Catcher:
  the freezer 45 mm tall (65 before), the ice 0.155-0.17 m out. Moon Base's
  lander turned 10 deg, so its feet miss the pallets; the rocket's gantry
  moved to the pad's right (on its far side from the arm it hid the
  rocket from the front right camera); the station's crates and cargo bay
  30 mm nearer, and its tube aimed at the new hatch. Each file's header
  says why.
- **Block code**: z counts up from the floor (`block-coding.md` s9.8), as
  base_link's z did over the old floor, so a program's numbers keep their
  meaning. The picture always carries the floor, and the stage draws its
  floor there with the walls hidden too.
- **Assisted mode** is unchanged: it searches the heights it can reach, and
  a MOVE TO goes tilted where straight down is out of reach. Block Tower
  Training's own six MOVE TOs fly on the new layout, with the student
  grabbing and letting go by hand (`test_assist.py`, the last test); in a
  probe of that layout all six arrived tilted. Found while probing: the
  first PUT DOWN, onto the 10 mm pad, was refused at every pad place tried
  (0.13 to 0.17 m out): "the arm cannot get low enough to put it down on
  pad", "cannot come straight down over pad", or, 0.17 m out, "cannot point
  straight down above pad". Inferred, not measured: the flexible gripper's
  jaws reach below the block they hold, and the guard keeps them 10 mm off
  the floor. The mission's plan has no PUT DOWN; a plan of PICK UP and PUT
  DOWN for that tower would not work.
- **Station Lite: NOT DONE**, at the user's word ("dont do lite yet"). It
  reads the raised teleop bounds, walls and scenes from the shared files,
  but draws its floor at 0 and counts block code's z from base_link's 0:
  `station-lite.md` s7, "Not done".

**Evidence, on `orbitalreach-latitude` 2026-11-30** (a laptop with no real
arm), branch `sim-floor`,
`arm_description` and `arm_gazebo` built into a scratch overlay, private
domains, snap env stripped, from each package's `src/`:

```
arm_teleop    1101 passed, 1 skipped, 4 xfailed
arm_station   3461 passed, 1 skipped, 19 failed: test_station_launcher.py,
              each "install is missing", the worktree having no install/
arm_gazebo    319 passed, 2 skipped
arm_vision    161 passed, 1 skipped
arm_lidar     143 passed, 1 skipped
arm_bringup   89 passed
arm_hardware  407 passed, 6 skipped
```

The last three ran before the final test edits, which none of them read.
Negative controls on a scratch copy of `arm_gazebo` and `arm_description`,
26 of the floor and hole tests, the unbroken copy first (26 passed): a
block let go landing at base_link's 0 failed 18; platforms left at 0, 4;
decor left at 0, 1; no floor model in the world, 2; a hole 88 mm wide, 1.
The towers' reach test failed the five tower scenes before they moved, and
passes since. Offscreen pictures of the twin's cameras (Lite's software
renderer called from a scratch script, nothing in `lite/` changed) of the
five, at the start and built by the rules, with the arm at HOME: things
on the floor, HOME's gripper clear of each tower, the decor where the
headers say. **Not run:** a Gazebo twin or the physics sim with the new
worlds, the station's GUI, TurboWarp, and the real arm.

## SET HOME anywhere, over the real floor · `BUILT 2026-11-30`, not yet run on the arm

The operator: "when i raised the floor height for the real arm, all of a
sudden it stopped allowing me to set home positions. i want to be able to
set a home position anywhere". With the magnet's rest pose, PARK's straight
line from the shipped HOME, or from any home turned from it about joint 1,
dips 3.0 mm lower than the rest pose itself, and SET HOME refused them all
(`PATH_TOO_LOW`). By the meshes the check was mostly right (51 of 71
refused lines take the arm under the floor), so PARK now plans its way down
when the line would dip, up and over and straight down into the rest pose,
never further out than the rest pose; and neither SET checks the line.
D-044 has the measurements and the change.

- [x] `cartesian_teleop`: PARK's planned way down (`_advance_park_plan`),
  the straight line kept where it does not dip; SET HOME and SET REST POSE
  without `PATH_TOO_LOW`; HOME from rest back up PARK's line only when PARK
  comes down it
- [x] `arm_station`: the two `PATH_TOO_LOW` texts gone; the confirm boxes no
  longer promise "straight down"
- [x] Tests, and four breaks on a copy each caught (D-044); the arm_teleop
  suite: 1102 passed, 1 skipped, 4 xfailed
- [x] `scripts/park_way_survey.py`: the measurement, by the meshes, re-runnable
  (`--home j1 .. j6` for one home); `station-gui-testing.md` s4, "Lessons
  from SET HOME anywhere"
- [ ] On the real arm: SET HOME somewhere new with the magnet, then GO TO
  REST POSE, watching the way down (with the magnet, 27.8 s from the
  shipped HOME, where the line took 14.5 s)

## The icon builds what a merge added, and a failed start stays on screen · `BUILT 2026-11-30` (D-081), not yet clicked

The user: "often, we would add a new feature and build, and then the icon
would stop working". `install/` is half live: an edit to an existing file
is in the icon at the merge, a new file, node or package only once its
package is built in `~/arm_ws`, and sessions build in their own worktrees
and overlays. And the icon's terminal closed as the script failed, taking
the reason with it. `station-gui-testing.md` s4, "Why a new feature
stopped the icon", has the cases and the evidence.

- `scripts/install_sync.py`, run by `run_station.sh` before it sources
  `install/`: a whole-workspace `colcon build --symlink-install` when `src/`
  has changed since its last build, or a package is missing from
  `install/`; nothing otherwise. `--check` reports it.
- `hold_window()`: a failed start keeps its window until Enter.

**Evidence, on `orbitalreach-latitude` 2026-11-30** (a laptop with no real
arm), snap env stripped, private domain:

```
test_install_sync.py + test_station_launcher.py   116 passed   (860ce76)
arm_station, whole suite                          3500 passed, 1 skipped   (860ce76, before comment-only edits)
arm_station, whole suite, merged with main        1 failed, 3503 passed, 1 skipped   (f25a9c6)
```

The one failure on the merge was
`test_station_signals.py::test_the_signals_still_quit_it_with_the_bridge_up[SIGTERM]`,
`station_gui never appeared on the graph`, which runs no launcher; its
re-run was stopped before it finished, so whether it is flaky is not
known. On a scratch copy the 25 tests the change touches passed unbroken,
and each of 15 breaks failed at least one. Then, on `~/arm_ws` after the
merge, as the icon runs it (`env -i`, ROS sourced):

```
building the workspace first: no build has been recorded by the station.
Summary: 10 packages finished [49.5s]
built in 50 s.
```

and `run_station.sh --check` then printed `install : up to date with src/`,
with every Python package still an egg-link.

- [ ] Start the station from the icon on this laptop, and see it start
      with no build (nothing in `src/` has changed since)
- [ ] The same on the station host, after the user's push and its
      `git pull`: its first start builds, up to about a minute
- [ ] See a failed start hold its window in GNOME Terminal itself (tested
      on a pty only)
- [ ] Settle `test_station_signals.py`'s SIGTERM failure: flaky, or not
- [ ] The Power Switches icon, `panel_keeper`, `run_robot.sh` and
      `run_sim.sh` source `install/` without this; decide whether they
      should

## The arm kept out of itself: a self check in teleop's guard · `BUILT 2026-11-30`, not yet run on the arm, Station Lite NOT done

The operator: "arm is running into camera mouhnt??? is collision boundaries
updated for it on real arm?" The plate's boxes were in the real arm's
description, but the guard held each box inside the walls only. Branch
`self-collision`. `docs/arm-end.md` s7 has the evidence and the lessons.

- [x] `cartesian_teleop`: `LinkHull.check_self`, every pair of boxes on two
  parts that are not neighbours, by the separating-axis test, held by the
  walls' rule (no deeper than where a move began), each test against its
  own start, in every mode and planner the walls are; SET HOME's
  `INTO_ITSELF` and the station's words for it
- [x] The arm's own links tested as two boxes around each mesh
  (`arm_teleop/config/self_collision_boxes.yaml`,
  `scripts/self_collision_boxes.py`): their collision boxes are not where
  the meshes are (link2's holds none of its mesh)
- [x] Tests (`test_self_collision.py`, 24) and 9 breaks on a copy each caught
- [ ] **The operator says where the real arm hit** (which part of the arm,
  which part of the plate, how the wrist was bent), to check against the
  boxes: the meshes point to link3 and the plate with joint 5 near 90
- [ ] Run on the real arm: fold the wrist towards the plate in Single joint
  mode and see it stop short; turn the camera through its range and see it
  not stop
- [ ] Know the cost: HOME's planning took a median 0.48 s of CPU, against
  0.05, from 30 random clear starts, and Point down was found from 14 of
  them, against 24. From the operator's saved HOMEs both locks are found
- [ ] The description's own collision boxes for the arm's links, which the
  walls guard and Gazebo use: link2's is not where link2 is
- [ ] **Station Lite**: builds this teleop; not changed, not tested with
  the self check (the operator: "dont do lite right now")
- [x] **Its holds told apart from the walls'** (2026-12-04): its first
  holds on the real arm on file, link4 off the flashlight as the head
  turned, showed as ARM AT THE INVISIBLE WALL, and the operator said the
  arm was "clearly not" there. `/arm_teleop/blocked_by_self` and
  `ARM_INTO_ITSELF`, ARM WOULD BUMP INTO ITSELF (D-013, amended;
  `arm-end.md` s7)
- [ ] The teachers' manual's "What the MISSION LOG says" page: add ARM
  WOULD BUMP INTO ITSELF, if it lists each line (`~/arm_manual` is not on
  the OptiPlex, so not checked)
- [x] **link4 and the flashlight close to their shapes** (2026-12-04, the
  operator: "just build teh colliding one first"): link4's joint-5 housing
  as a star of 4 turned boxes, the flashlight a URDF cylinder tested as
  one. The joint-5 sweep that held link4 at the flashlight at 32-43 of 61
  steps holds it at none, the meshes no closer than 5.97 mm in any pose
  drawn; the guard
  check 576-635 us against 490-571 (`arm-end.md` s7)
- [ ] The plate's other neighbours: link3 up to 5.1 mm into the plate's box
  where the meshes are 1.2-11.9 mm apart, link4's boxes 0.4-1.2 mm in where
  they are 6.0-12.5 (`arm-end.md` s7)
- [x] **SCAN no longer refused by it** (2026-12-04): SCAN kept joint 6
  where it was, and with the plate on few joint 6 angles clear all its
  stops; every press was refused, unseen. SCAN now turns joint 6 clear
  (`lidar.md` s22)

## A plug that says OFF with its power on is put right · `BUILT 2026-11-30` (D-082), not yet run through the station on a plug

The user, with the camera plug visibly on and SHUT DOWN and Power Switches
both refusing it as "plugged in somewhere else": "is there like something
we co to like force plugs off/on at the beginning or end of somethjing to
ensure they are in the state we thinkthey are?" After a power cut the
plug had switched its power on, as its start-up setting asks, and answered
OFF all afternoon; one ON by hand put it right at 22:18:41
(`remote-power.md` s15, "The camera plug said OFF with its power on").

- `power/sequence.py`: `read_plug`. A plug that reads OFF under a computer
  that answers, where the computer started within `CAME_UP_WITHIN_S` (120
  s, ESTIMATED) after the plug did, is sent ON and read again. The two
  uptimes: `MatterPlug.up_s()` (General Diagnostics `up-time`, endpoint 0)
  and `power/uptime.py` (`/proc/uptime` over SSH).
- Used by the camera Pi's `restart`, `shut_down` and `force_off`, the arm's
  `turn_off`, `force_off` and `came_up`, and Power Switches' `turn_off` and
  `force_off` for the arm and the camera Pi. Each real link (`PiLink`,
  `ArmLink`, `switches.Link`) gained `plug_up_s()` and `computer_up_s()`.
- Not built: anything at the station's opening (the camera Pi's `wake`
  reads no plug for a Pi that answers), and the reverse case, a plug that
  says ON with its power off, which nobody has seen.

**Evidence, on the station host 2026-11-30**, branch `plug-resync`, domain
97, snap env stripped, from the worktree's `src/arm_station`:

```
arm_station   3531 passed, 1 skipped, 24 failed
```

The 24 are all `test_station_launcher.py`, `plug-resync/install is
missing` (a worktree has no `install/`, and the branch changes no launcher
file); that file from `~/arm_ws/src/arm_station`: 108 passed. The three
power test files hold 276 tests against `main`'s 241: 20 new for the
camera Pi, 7 for the arm, 8 for Power Switches. Two broken copies, the
unbroken copy first (11 failures, tests that read the workspace around
the package, which a copy lacks): with the
uptime check always yes, 29 more failed; with the ON taken out, 8 more.
On the real plug only the ON by hand has run; the station's path will
first run at the next power cut.

## The manual's printed parts as tagged objects, and the manual in OPTIONS · `BUILT 2026-12-01`, no tag printed or scanned yet

The user: "can you go ahead and generate fiducial tags for each part and
fill in the related stuff in the gui? i just be able to edit and delete
these like normal after you do this, but i do think these things ought to
ship with the gui", and "can we add a button in the gui that opens the
manual". Branch `manual-parts-tags`.

- [x] 18 seed objects, tags 496 down to 479, one per part on the manual's
  Parts page (`~/arm_manual/docs/reproduce/parts/`) but four: the fishing
  line clip and the payload clip, under the smallest tag (20 mm) across,
  and the double wall peg and the female wall mount, which sit behind what
  hangs on them. Names, kinds, facts and pictures from the team's
  `3D_Model_Catalog.docx` (2026-11-16); the Curiosity rover is not in it,
  and has no picture. Copied out once each by `ObjectStore.ensure_seeded`,
  so a teacher edits or deletes them as their own, and a deleted one stays
  deleted (`fiducial-tags.md` s11)
- [x] Each has its `tag.pdf`, byte for byte what SAVE TAG AS writes for it
  (`test_objects.py`; a renamed, resized or renumbered object makes a
  different PDF, so the check can fail)
- [x] Tag sizes ESTIMATED from the catalog's sizes, to fit a face: 20 mm
  on the small things and every asteroid (lumpy), 30 on Cygnus, 40 on
  Soyuz, the wall platform and the rover, 60 on the enlarged HTV and the
  Moon floor. A teacher changes one in OBJECTS AND TAGS and prints again
- [x] OPTIONS, "Open the teachers' manual...", behind the PIN (a browser is
  a way off the station): `xdg-open` on `~/arm_manual/site/index.html`,
  the page the manual's own Manual icon opens, else the website, and the
  message strip says it needs internet (`arm_station/manual.py`,
  `test_manual.py`)
- [x] Each part's PDF read back by the real detector as its number at its
  size (`test_each_part_seeds_tag_pdf_is_its_own_number_at_its_own_size`):
  passed on the dev laptop once `poppler-utils` was installed, 2026-12-01
- [ ] Print the tags, stick them on, and scan each on the station
- [ ] The manual line clicked on the station host: run only offscreen, with
  `xdg-open` faked. Whether the browser comes up over a full-screen
  station is not known
- [ ] A station whose teachers already used one of 479-496 skips that seed
  for good, as for Sound Hunt's; no station's objects folder was looked at

## The TOOL dropdown without the real arm · `BUILT 2026-12-01` (D-083), not yet run from the icon

The user, on a laptop with no real arm: "i want to be able to change the
end effector in sim too ya know. dont need real arm for that". The
dropdown is shown once a tool is said, and only `arm_power` said one,
which starts only where the real arm and its plug are configured.

- `power/screen_tool.py`, entry point `screen_tool`: says the screen arm's
  tool on `/station/arm/tool` and `/station/arm/fitted_tool`, and answers
  `/station/arm/tool_request` by saving it and running `arm_stack.sh mock`
  with it, only while `arm_stack.sh status` says mock. Never a word on
  `/station/arm/power`.
- `run_station.sh`: started as an `elif` on `arm_power`'s start, where
  `ARM_CONFIGURED` is mock and the station runs its own stack; its log is
  `$TMPDIR/arm_station_screen_tool.log`. `lib_sim_procs.sh`: in the
  teardown's list.
- `ui/views.py`: `TOOL_CONFIRM_SCREEN`, without "Only do this with that tool
  fitted", where `ARM_STATION_REAL_ARM` is false (`station_app.py`).

**Evidence, on `orbitalreach-latitude` (the laptop) 2026-12-01**, branch
`sim-tool`, domain 212 with `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`, snap
env stripped, from the worktree's `src/arm_station`: `test_screen_tool.py`
17 passed, one of them the node itself on that domain against a stand-in
`arm_stack.sh` (the tool said latched, a request answered with `mock lidar`,
the choice saved in a scratch config, no publisher on
`/station/arm/power`). Nine broken copies, the unbroken copy first (17
passed), each caught by its own test: no `WITH_STACK` check, `else` for
the `elif`, the tool passed when none was set, no stack-mode check, a
power publisher, no publish before the swap, no save, the old confirmation
always, and the teardown without it. The whole suite: 3675 passed, 1
skipped, 24 failed, all `test_station_launcher.py`'s `sim-tool/install is
missing` (a worktree has no `install/`); with `install` linked to
`~/arm_ws/install` for that run alone, `test_station_launcher.py` and
`test_screen_tool.py` 126 passed.

- [ ] Opened from the icon on a machine with no real arm, and a tool
  picked: the dropdown, the arm on the screen and the twin all follow
- [ ] Block code's "use the" on such a machine (still refused, D-057)

## Switches flipped at any moment · `BUILT 2026-12-01` (D-084), not yet run on the panel

The user: "we cant assumeth switch wont be flipped multiple times at in
opportune moments. we have to account for all". Every window is in
`control-panel.md` s15: a turn to off of switch 1 or 2 counts once held
2 s; a station a switch closed opens again if both are on by then; a
switch off while the station starts counts; switch 1 on and off while the
OptiPlex boots powers it off again (the Pi's `asked=1`); switches 3-5 act
once settled 0.5 s, so the views and the room's lights never flash.

- [x] Restart `panel_keeper`, then copy the sender to the Pi, in that order:
  done 2026-12-01, 23:11 and 23:17 (s15, "Live on the panel")
- [x] Halt the Pi with switch 1 on: it stayed dark, so `panel-halt-wake`
  went onto the Pi, and with it the Pi reboots instead (s15)
- [ ] Flip the switches at the panel through each window of s15's table
- [ ] The master switch: guard it, hide it, or a read-only card on the Pi

## A TOOL change that left the arm on the screen frozen · `BUILT 2026-12-02`, not yet seen from the icon

The user: "earlier i tried to switch end effectors (the arm not
connected, so just for sim) and the station froze out". At 00:32 the
stack's controller manager lost its reply to the load of
`joint_state_broadcaster`; the spawner gave up with it loaded and never
active, and the supervisor held the splash for 23 minutes. The stack's
spawners now run through `arm_bringup`'s `spawner_retry.py`, which runs a
failed spawner again unless its controller is active
(`station-gui-testing.md` s4, "A tool change left the arm on the screen
frozen").

- [x] Measured against the real controller manager on a private domain
- [ ] A TOOL change from the icon, the stack coming up as before
- [ ] Why the reply is lost (3 of 593 controller manager logs, each
  within 6 s of its start): not looked into
- [ ] A stack that never becomes ready holds the splash with no word of why

## Switch 1 has the screens and the loading screen, switch 2 the GUI · `BUILT 2026-12-02` (D-085), not yet run on the panel

The user: switch 1 "also automatically turns on monitors and shows
loading screen ... then switch 2 just "turns on" the gui ... when switch 2
is turned off, it just goes back to loading screen and switch 1 turns
everything including monitors off". `control-panel.md` s16 has each move,
before and now. Switch 2 off still runs SHUT DOWN (arm, camera Pi, lights
off): kept, as the user did not say.

- [ ] `ddcutil detect`, then `ddcutil getvcp D6` on each monitor: display 2
  refused D6 01 at the boot of 2026-12-02 (s16)
- [ ] Live: a build, then `panel_keeper` restarted (s16, "When it is live")
- [ ] At the panel: switch 1 on (the loading screen), 2 on and off (back
  to it), 1 off (the screens off, the OptiPlex off)
- [ ] The user: should switch 2 off leave the hardware on until switch 1,
  and should the loading screen say anything else while switch 2 is off?

## A TOOL pick taken during the start-up check · `BUILT 2026-12-02`, not yet seen from the icon

The user: "also it wont swtich end effectors for the stim arm while it is
checkng that the real arm is on". The pick sat queued behind the check's
plug read, 8 minutes with a plug that does not answer. Now the arm on the
screen gets it at once, and the dropdown greys from
`/station/arm/tool_open` instead of the power state
(`station-gui-testing.md` s4, "A TOOL pick held behind the start-up
check").

- [ ] Seen from the icon: a TOOL pick in the first minutes after opening
- [ ] Why no plug has answered since 2026-12-01 (19 checks, all
  `FAILED_NO_PLUG`): not looked into

## The loading screen over every window, a click sends it behind · `BUILT 2026-12-02`, not yet seen from the switches

The user: the loading screen "would be behind apps". It was in the
desktop's bottom layer, for switch 2's terminal; it now comes up over
every window, and one click sends every monitor's behind, to reach the
terminal (a Wayland window here, which nothing else can raise) or VS
Code. `control-panel.md` s17; the stacking measured on the OptiPlex's
desktop with a small test window.

- [ ] Seen from switch 2, over VS Code, and a click sending it behind
- [ ] The user: a single click, or a double-click, for children at the exhibit?

## Switch 6 flipped: SCREEN MODE is OFF · `BUILT 2026-12-02` (D-079, amended), not yet run on the panel

The user: "can we swtich swtich 6 from on to off funcitonarilty wise?".
`flipped: [switch_6]` in `panel.yaml`'s wiring:
switch 6 off is SCREEN MODE, on flies the arm (`control-panel.md` s13,
"Switch 6 flipped"). `test_panel.py`: 145 passed; 73 failed on a copy
without the line.

- [ ] Live: the station's next start builds it
- [ ] At the panel: switch 6 off, the ring on the screen and the arm
  frozen; on, the sticks fly the arm; light J on only while it is off

## Reads no hand could make: dropped and logged · `BUILT 2026-12-02`, never run against the panel

The user: "do we need to write a catch in the software in case the panel
board drops briefly? should we write a log for that or something?" A
dropped link was already caught; a drop on the panel's own board was
not: turned over, it read every input pressed (`control-panel.md` s14),
which the station would have taken as every button pressed and every
switch on. `panel_driver` now drops a read no hand could make (every
input pressed, a stick two opposite ways, a knob at both ends) and logs
each run of them, with when it began and how long it lasted.
`control-panel.md` s19.

- [ ] Live: the icon's next start builds it; then restart the computer, for the keeper
- [ ] Turn the panel over, or flex it, with it running, and find the line in the log

## Digger and Gripper: the two grippers' names · `BUILT 2026-12-04`

The user: "can we switch name of flexible gripper to digger and adaptive
gripper to gripper". The TOOL dropdown, the ARM POSES boxes and block code
say Digger for the flexible gripper and Gripper for the adaptive one;
block code's "use the gripper" is the adaptive one alone, and "use the
digger" is new. The tool words underneath are unchanged (D-063, amended;
`adaptive-gripper.md` s8).

- [ ] Live: the icon's next start builds it
- [ ] Seen on the station's screen: TOOL lists Digger and Gripper

## Open questions, not blocking P0/P1

- ~~**Shutdown button behaviour.**~~ **Decided 2026-10-12, D-025:** SHUT DOWN
  turns the real arm and the camera Pi off and closes the station; the station
  host stays on. Guarded by a Yes/No confirmation, like the other power buttons.
- **Attention light** on mission complete: Pi GPIO or an Arduino output.
  The station's half is done (D-034): `/station/attention` says when. Which
  light, and the node that owns it, are still open. One of the room's LED
  strips, through the `lights` node, is a third option already on hand.
  **2026-10-15:** the physical panel's Help button is to switch on "an
  overhead light to alert the teachers" (D-040), very likely the same light.
  Whether it is wired to the panel is a question for its builder
  (`docs/control-panel.md` s6).
- ~~**Audio**: background music vs spoken mission commands — decides whether audio
  assets ship inside a mission directory.~~ **Decided 2026-10-13, D-033:** both.
  A mission's song ships in its directory (`music/`); LISTEN reads each page
  aloud; Options picks a song for between missions. Built and tested silently;
  the listening test (headphones and speaker) is `docs/sound.md` section 4.
- **Assisted mode** is where mission steps eventually drive the arm. Buttons 3–5 are
  already reserved for it (`arm_teleop_README.md`). Out of scope here; the mission
  system is the UI half of it.
- **How long SWITCH TO REAL ARM takes to connect: not measured.** Asked in
  the manual's Daily Startup checklist, and taken out of the manual on
  2026-12-08 (the user: "maybe dont worry about it. make a note, but not
  in manual"). The press runs `arm_sequence.to_real`: CONNECTING, then ON
  or ON_PARKED, or FAILED_CONNECT after `CONNECT_TIMEOUT_S` (90 s). Each
  state is an `arm power: <state>` line, timestamped, in
  `${TMPDIR:-/tmp}/arm_station_arm_power.log` on the station host, so the
  next real-arm session can read the time from CONNECTING to ON there.
