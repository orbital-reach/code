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
| Current phase | **P4** cameras DONE 2026-09-29 — all three halves: real video from the capture Pi reaches the GUI, and four sim cameras publish the contract topics — and **P5** deployment, launcher and the two-machine DDS link done. P0 2026-09-17, P1 2026-09-19, P3 2026-09-20; P2 is demo-complete with only its hamburger menu outstanding. The ARM VIEW is live RViz since 2026-09-29 (D-018) |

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
is a child of it - but nobody clicked it).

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
      need it.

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
- [ ] **The camera Pi crashes on SSH login** (`camera-pi-runbook.md` section 5).
  Its test, masking PipeWire and WirePlumber, is written down and **held by the
  user: do not run it until asked.** It needs fixing before the button can be
  trusted, because a restart logs in too.
- [x] **The MISSION LOG says when, and says what is going on** (2026-09-29). Every
  row carries a wall-clock time (`2:05 PM`), the newest row shows under the summary
  while the log is collapsed, and the station logs its own events alongside the
  supervisor's: cameras coming on and going off, the camera computer restarting, and
  a mission's start, each step and its end. The words are in `student_logs.yaml`
  like every other line. `test_log_events.py`, `test_log_strip.py`.
- [ ] `joy_source:=keyboard|arduino|gui|none`
- [ ] `arm_teleop/arduino_teleop.py` with a fake-serial test
- [ ] `/station/mission_event` and `/station/attention` stubs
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
