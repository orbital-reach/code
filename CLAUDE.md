# Robot Arm Control — Project Overview

## Goal
ROS 2-based, modular robot-arm control system:
- Arm: scratch-built or prebuilt; ~5–7 DOF; joint servos/actuators + position feedback (architecture TBD)
- Target compute: likely Raspberry Pi
- Control stack should be hardware-agnostic/modular → easy later motor-driver/controller integration
- Dev/test first in simulation, then physical arm
- Input: modular teleop layer → keyboard now; joysticks/buttons/steering wheels/touch UI later

## Current Dev Setup
- Windows + WSL2
- Ubuntu 24.04
- ROS 2 Jazzy
- Workspace: `~/arm_ws`
- GitHub repo already set up

## Teleop — First Priority
Build/test the controller interface **before Gazebo**.

### Input abstraction
Keyboard should emulate future physical controls:
- `W/A/S/D` → joystick-like axes
- buttons → discrete actions (e.g. rotate L/R)
- future inputs: joysticks, buttons, steering wheels, touchscreen controls, etc.

**Requirement:** input device/interface must be swappable without changing downstream arm-control logic.

### Desired manual control
End-effector (EE) control in Cartesian space:
- Position: X/Y/Z = fwd/back, L/R, up/down
- Orientation: roll/pitch/yaw
- Actual available DOF may depend on final arm geometry.

Potential future simplification:
- Fewer simultaneous control axes / fewer physical controls
- Preset orientation modes, e.g.:
  - `GROUND_PARALLEL`: EE stays parallel to ground; yaw still allowed
  - `GROUND_PERP`: EE stays perpendicular to ground; yaw/spin still allowed

## Future: Assisted Control
Possible second control mode:

**Manual**
- Direct EE Cartesian control

**Assisted**
- Arm follows predefined/task-specific trajectories
- Joystick may control path progression/direction (speed vs. direction TBD)
- Buttons advance/trigger task steps
- Example task:
  1. Move to part
  2. Grasp
  3. Move to destination
  4. Release

Goal: reduce operator control complexity while retaining manual mode.

## Architecture Direction
Keep these concerns modular:
`Input → Teleop/Command Mapping → EE/Task Command → Motion/Control → Robot Interface`

Simulation should use the same command/control interfaces as the eventual physical robot.

Likely ROS 2 components/packages will be separated by responsibility; exact package split + supplementary packages (e.g. MoveIt Servo) TBD.

## Constraints / Preferences
- Python preferred over C++ where practical
- XML launch files
- Architecture should tolerate changing:
  - arm hardware/DOF
  - input devices
  - control mappings
  - manual vs. assisted behavior
  - simulation vs. physical robot

  ## Other
  - Let me know if there way you need me interact with gui test stuff...
  - Sometimes comments lie. Beware.

## When something breaks, SEARCH BEFORE DIAGNOSING

This repo writes its failures down. Before working out why a command failed,
**grep for the error string you actually saw**:

```bash
grep -rn "<distinctive words from the error>" docs/ CLAUDE.md
```

The traps live in `docs/station-gui-testing.md` section 4, `docs/camera-pi-runbook.md`
section 5, `docs/camera-pipeline.md` section 9 (cameras arriving slow at the station while their Pi sends at full rate: `IpReasmFails`, the kernel's fragment memory), `docs/remote-power.md` sections 11 and 13 (ESP32 and its tooling) and 15 (the Matter plug and `chip-tool`), `docs/sound.md` section 5 (GStreamer beside ROS, WirePlumber's remembered volumes), the "Evidence"/"trap" paragraphs throughout `docs/station-roadmap.md`, `docs/fiducial-tags.md` section 7 (printed tags: OpenCV's detector and pose solver, and drawn test pictures), `docs/demo-laptop.md` section 7 (the demo laptop's direct cable to the panel Pi), "Layout traps" in `docs/control-panel-pcb.md` (KiCad, its Python, and Freerouting, for the panel's PCB), `docs/block-coding.md` section 9.5 (TurboWarp, `block_bridge`, and any new feed into the gamepad engine), `docs/flashlight.md` section 9 (an ESP32 relay's teardown, and a fake board on a pty), `docs/station-lite.md` section 9 (Station Lite, for school laptops: PyKDL's own habits, and the numpy stand-in for it), `docs/control-panel.md` section 12 (the panel's input chain: what each wiring fault looked like from the Pi) section 13 (SCREEN MODE: the events the station makes for its own widgets, which Qt treats otherwise than a mouse's) and section 14 (the panel on its Pi 3 B+: every input after IR5's own read pressed when the board flexed; continuity mode on a powered board; `Network is unreachable` from the Pi's Wake-on-LAN, with no route and with no link; a box that is not modal, out of SCREEN MODE's sight) and section 15 (switches flipped at any moment: a panel Pi halted with switch 1 on stays dark; ping on the direct cable gives up when the Pi does) and section 18 (a logout leaves the old `panel_keeper` running beside the new one: `connected` and `not reachable` in turn every 2 s; and a station the logout closed is not started again) and section 20 (a loading screen left up for good once nothing read its output: a print raised before its quit; one `Segmentation fault` in `show_maximized_on`, not found again), and, for the myCobot arm, the Lessons at the end of `docs/mycobot-teleop-investigation.md`.

**This is written here because it has already failed.** On 2026-09-29 a session
re-derived three traps that were sitting in these files, in one sitting:

| Trap | Where it already was | Times re-hit |
|---|---|---|
| `pkill -f` kills its own shell | `station-gui-testing.md` s4 | 3 |
| VS Code's snap env breaks Python, and RViz | `station-gui-testing.md` s4, and memory | 3, and once more 2026-10-26: Freerouting 1.9.0, a Java window, exit 127. Found by grepping `__libc_pthread_init`, fixed with `env -i` at once (`control-panel-pcb.md`, Layout traps). And 2026-10-29: `cameracalibrator`, started with only `env -u GTK_PATH -u GDK_PIXBUF_MODULE_FILE`, died on `GLib-GIO-ERROR ... does not contain a key named 'antialiasing'` (`GSETTINGS_SCHEMA_DIR`, another snap variable); `env -i` ran it (`fiducial-tags.md` s10). Two `env -u`s are not `env -i`. And 2026-10-31: `--install-launcher` could not mark the Power Switches icon trusted, `gio: Setting attribute metadata::trusted not supported`, from the snap's `GIO_MODULE_DIR` alone; `gio set` under `env -i` did it (`station-gui-testing.md` s4). And 2026-11-22 (the gripper lights session): a fresh worktree's `test_station_launcher.py`, run alone without the `env -u`, left a row of dots and no summary, and was taken for a hang until a `-v` re-run printed `exit 127`; the whole suite, from calls without the `env -u` the same night, had passed that test (`station-gui-testing.md` s4, the gripper's busy lights). Read the exit status first. And 2026-11-22 (SCREEN MODE): `test_station_launcher.py` from the VS Code shell into a log, exit 127, the log 31 dots and no summary line; the first try, through `\| tail -2`, showed the dots and hid the 127. `grep -n 127 docs/station-gui-testing.md` found it, and the `env -u` list ran 92 (`station-gui-testing.md` s4, 2026-11-22) |
| Process names truncate at 15 chars | `camera-pi-runbook.md` s5; `station-gui-testing.md` s4, "Lessons from SET HOME" | 3: 2026-10-20, `ps -C python3` said nothing ran while the operator's station was live on the real arm; no ROS node is named `python3`, each is named after its entry-point script. The test run was isolated anyway, which is the only reason the tests' `/joy` stayed off the arm. `ps -C cartesian_teleop,arm_power,mycobot_bridge,rviz2,ros2` finds them. And 2026-12-01, a name that is not the script's at all: `run_station.sh` begins `#!/usr/bin/env bash`, so env execs bash last and the process is named `bash`. `panel_keeper` looked for it by the name `run_station.sh` and never found it, and restarted under a running station it started a second one beside it (`control-panel.md` s14, "A keeper restarted under a running station"). Its tests had modelled the name, never read it |
| A `-f` process pattern matches its own shell | `station-gui-testing.md` s4 | 13: 2026-10-08 (below), and 2026-10-13, a probe script's `pgrep -f 'name[x]'` matched the Bash call that had WRITTEN the script, whose heredoc held the name, and TERMed it. `pgrep -P $!` (the launch's own children) did the job. And 2026-10-20, read-only: `ps -eo pid,args \| grep "[g]etty.*ttyTHS1"`, sent over SSH in a `bash -c` that also said `nvgetty` and `ttyTHS1`, matched that `bash -c` and printed a getty that was gone. Caught on reading the line; `ps -C getty` (by process name) answered. And 2026-10-24, read-only: `ps -eo pid,etime,args \| grep -i [p]anel`, in a `bash -c` sent to the panel Pi that also said `panel_fallback`, printed that `bash -c` as a panel process. Caught on reading the line. And 2026-11-02, read-only: `ps -eo pid,args \| grep -c "[g]zserver"`, in a call that had just `cat`ed a `gzserver_*.log`, printed 1, and `ps -C gzserver` straight after found none (`flashlight.md` s9) |
| `a && cmd &` backgrounds the whole list: `$!` is a wrapper subshell, not `cmd` | `station-gui-testing.md` s4 | 3: 2026-10-13, a lander check read its log from the wrong folder and blamed the game; 2026-10-15, a private twin's `$!` was the wrapper, found with `ps --ppid $!` before anything was signalled; 2026-10-29, `cd <kit> && ... setsid python3 ... &` left the shell in `src/arm_station`, and a headless TurboWarp's profile landed in the repo, seen in `git status` and removed (`block-coding.md` s9.5). Put the `&` on one statement, after a `;` |
| An edit aborted and the chained `git commit` ran anyway | this file, below | 2, and chained once more on 2026-10-13 (`7145aa5`) by a session with this table in its context. That edit did not abort, and `git show --stat` confirmed the commit afterwards, so only luck made it right. And once more on 2026-11-22 (the D-078 session), in a branch's own worktree: `bf92178` was committed in the same call as the edit script before it, on the line after the heredoc, so the commit did not wait on the script's exit at all. The call before had written the rest of that commit to the same file, so a fired assert would have shipped the very sentence the script was correcting. It did not fire (`git show bf92178` holds the new sentence): luck again. A branch of your own changes nothing here (`station-gui-testing.md` s4, D-078) |
| An expectation written where a finding belongs | `raspberry-pi.md` s7 — which is an **essay** on it | 9: 2026-10-15, a code comment saying an IK iteration cap gave "the same goals at a fraction of the time", "measured", written before the measurement, which then showed no change worth the name (the same press profiled: 118 ms before, 115 after); reverted before the commit. Twice on 2026-10-20, both caught on re-reading before the commit: a roadmap entry said `arm_station` "was rebuilt so the icon has it" before the build had run; and a code comment's "fits by about 20 px (measured offscreen)" was true until the same session widened the column it measured against, leaving 3 px. And once more on 2026-10-20, SHIPPED: `d63fef0` set the camera tile's policy to Expanding under a comment saying it "keeps it growing to fill its cell"; a copy without the line measured the same in every case and passed all 80 camera tests, and the next commit removed both (`station-gui-testing.md` s4, cameras window). A line added "to be safe" is a claim: take it out on a copy and measure. A measurement describes the code it was taken on: re-measure after changing it. Twice more on 2026-10-20 (the D-043 session), both caught on re-reading before the commit: the line shown while the arm switches off said it "goes limp when its power goes", though `mycobot-hardware.md` s13 lists whether the servos hold between the halt and the cut as not measured (it now says "may go limp as it does"); and a docstring gave the silent-computer refusal a reason D-024 never gave (a cut harming a booting Jetson's card). A reason is a claim too: quote the decision's own. Four more on 2026-10-23 (the control panel session), all caught before a commit: a code comment and a test docstring blamed SIGINT for `panel_driver`'s shutdown traceback, and the negative control showed SIGTERM failing and SIGINT passing; the knob's bit positions, worked out in my head as 26 and 27, are 25 and 26; a roadmap draft said all 32 inputs the teammate named had arrived, one of which does not exist; and a doc draft gave 511 reads a second "with a log line per change", measured with nothing changing. And one said to the user: that the new buttons were "not on 39 and 40", when they were, in the numbering the user wires by (`control-panel.md` s9, Lessons). Six more on 2026-10-29 (the D-051 session): four caught on re-reading before the commit, one by a test, one said to the user. On re-reading: D-051's draft said SHUT DOWN stayed grey "up to 15 minutes for the arm", which is the GUI's give-up limit and not how long a node stays busy; it said a forced halt "costs at most a minute" (the ssh's 30 s makes it 90 s), and the force warning said the same; that warning also said a cut card is at more risk "while it is starting up", which nobody measured; and the draft cited `mycobot-hardware.md` for a claim not checked in it. All went. By a test: `FORCE_LIMIT_S` was first chosen at 360 s and 120 s for the camera Pi and the lights, and the worst-case test written after gave 409 and 315 (`station-gui-testing.md` s4, 2026-10-29). And one said to the user: a commit hash, `ffe...`, given for a commit whose hash had never been read; it was `ba83b0a`, corrected the next turn. Read the hash from `git log` before quoting it. Four more on 2026-10-31 (the D-055 session). Three caught on re-reading before the commit: D-055's draft said every switch reads the plug with all four tries, though TURN ON reads nothing; the roadmap said `--install-launcher` from a GNOME terminal would mark the icon trusted, which nobody tried; and it called seven negative controls "each a rule broken in a copy" when one was patched in memory. One SHIPPED in `23a46c4`: the roadmap's "test_power_switches.py alone is 52", counted before a 53rd test was added, in the commit whose message said 53. Found while writing the session's lessons (`station-gui-testing.md` s4). And 2026-10-30 (the block-code look session): a commit message said a stub harness had run "four sequences"; its output showed three. Read back after the commit, amended before any push (`cc04a03`). Count from the output, not from memory. And 2026-10-30 (the five-missions session): one said to the user, six caught on re-reading before the commit, and one more the next day. Said: Space Station Resupply's grey frames had been "taken before the background had finished drawing"; a wait raised from 6 s to 14 s changed nothing, and the cause was a name Gazebo still held (`station-gui-testing.md` s4, 2026-10-30). Caught: two scene headers gave the goal as "0.17 m out", which is `block_stacking`'s x coordinate, where the distance is 0.20 m; the lander "tops out at 36 mm", with its antennas higher; a Planet Order header line that said nothing checkable ("none on its own side of the row"); and a roadmap draft that said the scene switch failed "twice of two" (three, and a fourth came up right), that it "had worked with the default scene in between" (one run), and that the comet was "out of every view" (it showed at the edge of one). And on 2026-10-31, writing that session's lessons: "in both flights", where there were three and only two logs had been searched. A coordinate is not a distance: work out the number you print. Nine more on 2026-10-31 (the D-054 session), all caught before a commit: a teleop comment gave the lidar scan's pose 81 mm off the walls "with joint 1 anywhere", measured with joint 1 at 0 only; its coverage radius, "16 cm", had no number under it until FK gave the 77 mm offset; two comments said the simulated lidar renders only while something subscribes, the cameras' measured rule and unmeasured for it; in `lidar.md` s12, one filter call's 3.2 ms was written as the picture's share (12.7 of 27 ms), "3-5 times cheaper" was 1.5-5, and a 7 ms picture cost stayed after the code it described was rewritten (0.3-0.4 ms); D-054's draft said the title row "had 605" px, which was its need, and was "already more than the drawer has", against a measured 606; and "TAB stops it", in two docs, had no test until one was written. Re-read every number against the output it came from, and re-measure after changing the code And twice on 2026-10-30 (the assisted-mode session), in one commit message, both amended before the next commit (`99e6c55`): it said `test_assist.py` held 39 tests, 7 new, a number from my head; pytest collected 38, 8 new. And its "852 passed" was the run with two lint failures still in it; fixed and run again, 854. A pass count describes the run it came from: run again after the last edit, then write the number. And 2026-11-02 (the lidar-mount session), caught on re-reading before the commit: `lidar.md` s14's draft said "a copy" with the arrow at 225 deg had failed the new test, when the URDF had been patched in memory, the 2026-10-31 slip word for word. And twice on 2026-11-02 (the flashlight session). Caught before the commit: a closed terminal's SIGHUP was said to reach the flashlight's relay and driver both, in two docstrings and a doc, one dated "end to end"; no terminal had been closed. Said to the user: the twin's failed relaunches cost "about a quarter of one core", taken from a launch log's 1.4 s; each launch's Gazebo server logged on for 2.5-15.7 s after its launch had failed (`flashlight.md` s9). A launch's log is not its processes. Five more on 2026-11-02 (the greyed-SWITCH session), all caught on re-reading before the commit: `mycobot-hardware.md`'s draft said the spawner printed "activated" "the same millisecond" as the controller was deactivated (1.7 ms later), and that nothing on the station drives a joint past the URDF's limit, which nobody had checked (it now says what teleop's margin does, and that the rest was not looked into); the "goes live before what it needs is built" row's draft said the launch file was live "20 minutes" (19.6) and that the operator "restarted the station twice" (reopened it once, changed the tool, and switched to the screen arm); and a code comment gave the arm's plug read at the opening as "3 to 179 s, about 47 s most often", from D-055's 49 reads, whose plugs were not known, where the one read of the arm's plug measured was 47 s. And 2026-11-02 (the beams session), one said to the user and one SHIPPED in `5738c19`, both found writing that session's lessons: the beams "disappear within about half a second" and "vanish 0.6 s after the last send" (`lidar.md` s13), both the setting `beam_lifetime_s`, written before the one check, which looked at 1.5 s. A parameter says what was asked for, not what happened. Twice on 2026-11-05 (the corner-camera session), both caught on re-reading before the commit: the runbook's new hub-port table marked ports 1, 2, 3 and 7 "read", when their USB paths had been read and which number the operator calls each had not (only port 6's is the operator's own); and the Innomaker's mode comparison was said to use medians "of 60-90 frames", where the script took the last 60 of 90, and the second run the last 40 of 60. A path read is not a port named. Two more the same session, in the runbook's note on the Pi's failed `arm_bringup` build, both caught on re-reading before the commit: it said the service had then been restarted, which was still the operator's to do; and an edit to that sentence typed a hash, `80950f2`, that no commit has (`git cat-file -t` on every hash in the diff is the check). And one SHIPPED in `80949f2`, found writing that session's lessons: comments in `cameras.yaml`, `cameras.launch.py` and a test said gscam fails `not-negotiated` at 1600x1200, where what ran was `gst-launch-1.0` with gscam's caps, and two docs added that the tile then reads STANDBY, which nobody saw (`camera-pipeline.md` s7's table had it right). Name the program that ran. And 2026-11-05 (the D-059 session), caught the same minute: a layout comment's "at 4, 896" px was written before the probe that then measured 896. And 2026-11-05 (the paused-cloud session): one said to the user, and three caught on re-reading the diff before the commit (`f64893f`). Said: that `run_robot.sh` exempts the station's own twin "by its partition", given as the reason a private twin could stop TURN ARM ON/OFF; under the station that check names no Gazebo at all (`lidar.md` s12, lessons). Caught: a test docstring said a recording cloud "kept" the twin's swing, which is unmeasured; "`/joint_states` began at 21:42:03.25", the broadcaster's activation, with no message read; and a cloud "gone before anyone looked at it", when the user had. Read the line that chooses, not the comment beside it. And twice on 2026-11-06 (the D-063 session), both caught on re-reading before the commit: `adaptive-gripper.md`'s draft said pymycobot's type 1 is the adaptive gripper "in every 280 class", where two of its files had been read; and a lessons draft gave Qt 5's `recomputeSizeHint` as the source of a size formula that was remembered, not re-read (the test bears the formula out, not the attribution). Name what was read. And 2026-11-10 (the Forward-and-back session), caught on re-reading the draft against the printed list before the commit: `assisted-mode.md` s16 said 11 of 15 re-plan gaps were 2 s or less, where the list held 12. Count from the output. And twice on 2026-11-10 (the SIMULATION-lock session), both caught on re-reading before the commit: the roadmap's draft gave the sound log's two lines as the mission "opening" and "closing", where each says `a mission opened or closed`; and "137 passed in the two files", from the run before a 138th test was added (`station-gui-testing.md` s4, 2026-11-10). Quote the line. And six on 2026-11-10 (the VIBREC and D-066 session), all caught on re-reading before the commits: the bench evidence's draft had the station "open on the screen arm", where `ps` and `flashlight.toml` had been read and which arm it flew had not; the roadmap's draft said the arm's motion "does not show", where at FAST joint 1's did, a little; a detector comment gave "the highest current any recording holds" as 131, two lines under its own example of 31877; D-066's draft cited "600 of 600" for joint 2 read at rest, which were register reads, not the `get_angles` the rest check uses; and the time-counted notes, "at 4.0 and 8.0 s in both probe runs" and "every pause", were 11 in each, the first three at 4.0 s (`mycobot-hardware.md` s14, D-066 lessons). A count of one call is not a count of another: name the call. And five on 2026-11-11 (the joint-1 gap session): four caught on re-reading before the commit, one said to a peer. Caught: a code comment's "41 false CONTACTs" while "driven normally" (39: the pattern also matched the two `HARD CONTACT -` lines; how the arm was driven nobody had said); a test docstring giving the softer servo as why joint 1 lags, which is inferred, as the doc beside it said; and a doc's "stays under 1.67 deg" over a table whose maximum is 1.67. Said: three files staged in the shared index were called the files of the peer being written to, which had staged nothing; they were a third session's (`mycobot-hardware.md` s14, "Joint 1's gap test off"). An inferred cause is a claim: write "inferred". And four on 2026-11-11 (the Volume slider session): three caught on re-reading before the commit, one said to the user. Caught: a code comment's 637 and 777 px for the sliders' row, sums with the wrong spacing (measured, 635 and 775); its left zone's 862 px, measured in the stacked layout the change replaced (876 as built); and a CLAUDE.md lessons draft saying `git diff --stat` was empty "each time", when one of three was not. Said: that building under the running station "can mix old and new code", given as fact and never measured (`station-gui-testing.md` s4, "Lessons from the Volume slider"). Measure the layout that ships. And 2026-11-11 (the message-strip session), committed and amended before any push (`ae4a1f9`): its message said "the 4 timing tests failed" under a negative control run before the delete's UNDO lost its timeout; on the committed code, 3 (`station-gui-testing.md` s4, 2026-11-11). A measurement describes the code it was taken on: re-measure after changing it. And 2026-11-11 (the ARM VIEW labels session), SHIPPED in `a70e71b` and true by luck: "rviz 14.1.23's source" for two files, one of them read on the `jazzy` branch; read at the tag afterwards, it says the same (`station-gui-testing.md` s4, "Lessons from the ARM VIEW's scattered labels"). A branch is not a version. And 2026-11-19 (the six-cameras session): one said to the user and one caught before the commit, by reading the bridge: every camera feed "decoded at full rate" whatever its tile's size, from `THUMBNAIL_HZ` being applied nowhere, where the bridge drops each camera's frames over `CAMERA_DRAW_HZ` (15) before the decode (`station-gui-testing.md` s4, "Lessons from six cameras at once"). An unused throttle is not the absence of one: follow the frame. And 2026-11-21 (the auto-move warning): one said to the user, one caught on re-reading the diff before the commit. Said: the new warning "goes away when the arm finishes or is stopped", where a halt keeps teleop in HOME, as the session's own new `test_halt_holds_home_where_it_is` asserts; corrected the next turn. Caught: a comment still saying the warning is "Said under the title" after it had moved beside STOP (`station-gui-testing.md` s4, 2026-11-21). Read your own test before describing what it pins. And twice in the D-078 session (2026-11-21 and 22), both caught on re-reading before the commit: `lidar.md` s20's draft said the stop test's unbroken copy and its broken one had each printed which file they loaded, where the node's `LOADED` line went into output the test shows only in a failing assert, and the unbroken run said `2 passed` and nothing else; and RViz's 16,142 coloured pixels were drafted as "the cloud, the green live slice and the red beams", where, with the lidar held still, the cloud lies under the slice at the same places, and the count cannot say it was drawn (`station-gui-testing.md` s4, D-078). A passing test shows nobody what it printed. And 2026-11-22 (the gripper lights session), SHIPPED in `1579efa` and said to the user: `gripper_teleop.py`'s docstring gave the jaws' lag as "0.13-0.27 s", a range joined from two measurements of different things in `gripper-handoff.md` (no motion for 0.13-0.2 s after a command; ~0.27 s behind the station's stream); found writing that session's lessons (`station-gui-testing.md` s4, the gripper's busy lights). A range across two measurements describes neither. And twice on 2026-11-22 (SCREEN MODE): one SHIPPED in `901aa4b` and one said to the user. Shipped: `control-panel.md` s13 dated its build, evidence and lessons 2026-11-21, the day the session began; every run in it was on 2026-11-22. Said: that with `panel.yaml`'s October wiring the rewired panel's sticks would drive the pointer, from switch 6's row alone; the pointer's rows are the knobs and the REAL ARM switch (`control-panel.md` s13, Lessons). Date a finding by the clock that took it, and read every row a claim rests on. And 2026-11-30 (D-081), SHIPPED in `860ce76` and said to the user: `enclosure_real_floor.yaml` "uninstalled from 16:54 to 18:08", 16:54 being `3ea907f`'s commit time; `git reflog show main --date=iso` had it reach this laptop's checkout by `git pull` at 18:02:21, committed on another machine, so the gap was 6 minutes, on a laptop with no real arm. Found writing D-081 (`station-gui-testing.md` s4, "Why a new feature stopped the icon"). A commit's date is when it was made, not when it arrived And 2026-11-30 (the real-floor session), SHIPPED in `3ea907f`'s message and its roadmap entry: the simulation's floor work "is on branch `floor-height` (`0c1b3b2`)"; no such branch exists, and no commit `0c1b3b2` either, reachable, dangling or unreachable (`git cat-file -t` and `git fsck --unreachable`), and the work was redone from the start the same night (`station-roadmap.md`, the floor raised for everything). `git cat-file -t` every hash before it is quoted. And 2026-11-30 (SET HOME anywhere): three caught on re-reading before the commit, one said to the user. Caught: a test docstring's "60 mm to spare" (0.076 less 0.010 is 66); D-044's draft gave the 17 mm median to the 51 lines under the floor, where it is the 71 refused lines'; and the roadmap's "about 28 s" for PARK, measured with the magnet only. Said: that the station's logs were lost with this laptop's reboot, where the real arm is flown from another machine, as the same session had said earlier (`station-gui-testing.md` s4, "Lessons from SET HOME anywhere"). Name the machine a report came from. And 2026-11-30 (the plug-resync session), said to the user and corrected the next turn, before any code: that a plug still reading OFF after an ON would show its computer powered from somewhere else. A plug that is really off switches on when told and reads ON too, so the re-read tells nothing apart; the plug's own uptime did (`remote-power.md` s15, the camera plug said OFF). Work out what each case would read before offering a read as the check. And five on 2026-12-01 (the panel on its Pi 3 B+): three said to the user, two caught on re-reading the draft against the logs before the commit. Said: that the panel, upside down, had "the big red Help/Freeze button" pressed, a name from s12's map for an input the day's press test then gave to the Tilt and turn stick; that Volume had "stopped responding", its wire "most likely" loose, from a reading of 2.78 V, where it sat at its bottom, which on these sliders reads high; and "about 12" garbled reads "in about 650,000", counted by eye from a 90 s stretch of a printed list, where the whole log holds 69 in 30 minutes. Caught: the first ADC read failing "in every run" (4 of 6 recordings), and the Archer "not cabled to the OptiPlex that day", from one look at 13:57 (`control-panel.md` s14, Lessons). Ask where a control is before naming a fault from where it reads. And twice more the same night (the panel's switches 1 and 2), both said to the user: the station opening "17 seconds after SCREENS went on", timed by a loop started after the keeper's log line had been read (corrected the next message); and the box the sticks could not reach told as the PIN box, where the user's "the one generated because the arm is still booting" named the standing arm's box, which they then said again (`control-panel.md` s14, Lessons). Time from the event, and name the thing from the user's words |
| Verifying with the wrong tool | this file, "assert the end state" | 3: 2026-10-31, a width probe of the ARM VIEW's title row read 122 px for the gripper and the lidar alike, before and after a change: the drawer was retracted, and its hidden header measured as the title alone (`station-gui-testing.md` s4, D-054). A probe that cannot tell apart cases that must differ is measuring something else. And 2026-11-02, the same probe a new way: it set every state the change touched and left ARM POSES hidden, which the operator's screen arm shows; its own printout of the visible widgets said so, unread (`station-gui-testing.md` s4, SCAN OPTIONS). Read a probe's printout against the operator's screen. And 2026-11-05: two end-to-end runs of the magnet on its shared board read the board's `MAGNET ON` 0.053 s and 0.102 s after the command and passed; a board says that with the magnet's wire out, and the first presses from the station did nothing, a loose wire (`electromagnet.md` s9). Ask the person at the bench to watch, and say when. And 2026-11-10 (the Forward-and-back session): a negative control set a `<=` radius to 0 to bring back the old rule, and measured the 8.2 mm the fix gave; an arm exactly at its stop is 0.0 m out. -1 brought the old rule back, 0.0 mm (`station-gui-testing.md` s4, 2026-11-10). An "off" must be a value the measure cannot reach. And 2026-12-01 (the switch flips session): a settle set to 0 still waits for two equal readings, and a flick test that changed position on every line passed it; the control became the settle bypassed, and the test holds each position a flick's length (`control-panel.md` s15, Lessons). And 2026-11-11 (the Volume slider session): `ament_pep257 $f 2>/dev/null | grep -c ': D'` read 0 for every file, `bridge.py` and its 65 findings included: ament_pep257 prints them on stderr. Not cited; the recipe with `2>&1` was already in `station-gui-testing.md` s4, unread (s4, "Lessons from the Volume slider"). And twice on 2026-11-11 (the names pass), in two of its own new tests: one that two MISSION LOG lines with the same words are told apart noted both on `time.time()`, so they were never equal, and a copy comparing with `==` passed all 29; on one clock reading it failed 1. And one that the help box gets all its lines used words that fit on one (`heightForWidth` 24 against a line spacing of 23), and failed on the fixed code at its own precondition; with longer words it passes, and fails on a copy without the fix (`station-gui-testing.md` s4, the names pass). Give a test inputs that need the case, and assert that they do |
| `env -i` drops `XAUTHORITY`, and X11 refuses the GUI | `station-gui-testing.md` s4 | 1 |
| `arm_station` installs as a copy: tests from `src/` pass while anything run from `~/arm_ws`, and the icon, import the old code | `station-gui-testing.md` s4 | 3 more: 2026-10-07; 2026-10-12 (a render script run from a scratch folder); and 2026-10-12 again, by the lighting session, **with this row already here**. Python puts the SCRIPT's folder first on `sys.path`, not the cwd, so `cd src/arm_station` does not help a script kept elsewhere. What works: `sys.path.insert(0, '<ws>/src/arm_station')` plus an `assert '/src/arm_station/' in arm_station.__file__` before anything else. 2 more on 2026-10-13, with `arm_teleop`: a scratch stack ran its old installed copy; and `cartesian_teleop.py` run from `src/` imported the installed `control_frame` (the script's folder is the package itself) and died with a `TypeError`. And the reverse the same day: rebuilding with `--symlink-install` quietly made `arm_teleop` and `arm_station` symlinks; rebuild in the mode you found. 1 more, 2026-10-30 (the five-missions session): the `arm_station` suite, run from `~/arm_ws` after five seeds were added, failed `test_every_seeds_scene_is_one_arm_gazebo_has`, which listed only the old seeds (its `SEEDS` comes from `model.__file__`, the installed copy). From `src/arm_station`: 2299 passed, and the one failure left was a real one (`station-gui-testing.md` s4, 2026-10-30). 1 more, 2026-11-05: `test_magnet_teleop.py`'s `from arm_hardware import magnet_driver`, run from `src/arm_teleop`, read the installed `arm_hardware`: `AttributeError: module 'arm_hardware.magnet_driver' has no attribute 'REVERSE_TOPIC'`, until it was built (`station-gui-testing.md` s4, 2026-11-05). 1 more, 2026-11-07: `arm_hardware`'s `lidar_link.py` edited after its build, and the symlink-installed `lidar_remote` imported the installed copy: `AttributeError: 'JetsonLink' object has no attribute 'ready'` (`lidar.md` s18, Lessons). **Overtaken, found 2026-11-22:** the whole-workspace builds of 2026-11-09 and 2026-11-18 ran with `symlink_install=True` (`log/build_*/logger_all.log`), and every Python package here but `arm_interfaces` is an egg-link to `src/`, `arm_station` included: the icon runs `src/` at its next start, and a merge into `main` is a deploy (`control-panel.md` s13, Lessons). Look in `install/<pkg>/lib/python3*/site-packages/` before trusting either half of this row. 2026-12-01, on the OptiPlex: `arm_station` is a copy (plain files there), from the build of 21:54:56 (`symlink_install=False` for it and five other packages in its `logger_all.log`), and `panel_keeper` runs that copy until its next start (`control-panel.md` s14, "Switch 2's loading screen"). 1 more, 2026-12-02: a garbage-collector stress script kept in the scratchpad imported that copy, and the branch's new test failed on it, `TypeError: SplashWindow.__init__() got an unexpected keyword argument 'standby'`, where `main`'s run the same way passed on the install, testing nothing of `main`; redone with the `sys.path.insert` and the assert above (`control-panel.md` s20) |
| An installed file's mtime is its source file's, not the build's | `station-gui-testing.md` s4, "I can't see the new feature" (2026-10-13) | 1: 2026-11-11 (the names pass): the installed `joy_contract.yaml` at 11:14 and `default.yaml` at 11:15, with a memory saying `9a63ed2` was "NOT installed", were read as "not built since 11:15"; `log/build_2026-11-11_11-47-54` had built both packages 18 minutes after that commit. Nothing was built on the misreading: a `diff -rq` of each package against its install, run first, showed only the contract differing. What is installed: `diff -rq`. When: the `log/build_*` folder names |
| A negative control done in the tree (`git stash` of one file reverts all of its edits) | `station-gui-testing.md` s4, "break a copy" | 1, 2026-10-12, put back at once; and the copy recipe itself gave false catches until its unbroken copy was run. 2026-10-13: a copy without its sibling packages failed at collection (an error, not a catch), and a same-size mutation passed on a stale `.pyc`. 2026-10-20 (the D-044 session): `arm_teleop` copied without `arm_hardware`, caught by running the unbroken copy first. 2026-10-29: `arm_gazebo` copied alone to a scratch folder, `FileNotFoundError` at collection; redone with the sibling packages symlinked beside it, unbroken copy first. 2026-11-02: `arm_teleop` copied alone once more, `FileNotFoundError` at collection, caught by the unbroken copy run first again (`station-gui-testing.md` s4, 2026-11-02). 2026-11-10 (D-066): `arm_hardware` and `arm_teleop` copied side by side with no `src/`, where `test_contact_detector.py` reads `src/arm_teleop/test/test_jetson_relay_framing.py` by its workspace path; `FileNotFoundError` at collection, caught by the unbroken copy run first, and redone as `src/` plus a `scripts` symlink (`mycobot-hardware.md` s14, D-066 lessons). 2026-11-12 (the names pass, second round): `arm_station` copied alone, and the unbroken copy failed 8 (`arm_teleop`'s contract not found, `arm_gazebo`'s scenes empty), while each break added 1; redone with every sibling symlinked beside it, 106 passed unbroken and each break failed 1 (`station-gui-testing.md` s4) |
| A URDF cannot be passed with `-p` on the command line | `station-gui-testing.md` s4 | 1: 2026-10-13, `robot_state_publisher`, which says it as `at ./src/rcl/arguments.c:352`; a params file did it |
| A symlink-installed file goes live before what it needs is built: a launch file naming a new node, a xacro including a new file | `station-gui-testing.md` s4 | 1 more: 2026-10-13, the magnet's xacro include broke every expansion of the description for about a minute, until `colcon build --packages-select arm_description`. Write the new file and build first. Once more 2026-10-29: `arducam_flange_macro.xacro`, included before it was installed, for about a minute; built at once (`--symlink-install`, the mode found). And the other way round, 2026-10-31: a new camera group in `cameras.yaml` (symlinked) was read by the copy-installed `arm_station`, which refuses the whole file (`RegistryError: lidar: unknown group 'lidar' - one of cameras, simulation`), for the 15 minutes until it was built (`station-gui-testing.md` s4, D-054). Build the reader first. Once more 2026-11-02, with no error to see: `robot.launch.xml` (symlinked) and `scripts/arm_stack.sh` (run from the tree) gave the screen arm's teleop the real arm's `park_store` and `park_store_read_only: true`, and the copy-installed `cartesian_teleop`, built 19.6 minutes later, ignored the flag. In between the operator reopened the station and changed the tool, and switched to the screen arm, so three screen-arm teleops ran with the real arm's store writable; the old GUI offered no SET there, and the file's mtime showed nothing written. Found by reading the running teleop's params files (`/proc/<pid>/cmdline`). Once more 2026-11-05, harmless: `robot.launch.xml` (symlinked) gave the real arm's `magnet_driver` the new backend `board` at 17:15, and the copy-installed driver learned the word in the build at 17:21:52; the station was closed (started 18:06). The same session's next launch change, `lidar_teleop`, was built before the launch file named it. Once more 2026-11-30, silent: on `orbitalreach-latitude`, from a `git pull` at 18:02:21 to a peer's build at 18:08:28, `robot.launch.xml` named `enclosure_real_floor.yaml` for the real arm, not installed, and a missing params file is only `Parameter file path is not a file`, a WARNING. Its session had built it, into a scratch overlay. **Since 2026-11-30 the icon builds the whole workspace at its start when `src/` has changed** (D-081, `scripts/install_sync.py`); anything else that sources `install/` still needs a build by hand (`station-gui-testing.md` s4, "Why a new feature stopped the icon") |
| A backgrounded `ros2 launch` ignores SIGINT, and SIGTERM ends it without stopping its node | `mycobot-teleop-investigation.md` lesson 33, `lidar.md` s6 | 4: 2026-10-29, a private twin's launch and `gzserver` outlived the SIGINT sent to every PID in its session and were TERMed by PID, checked gone with `ps -p`; 2026-10-12, the lidar's node was orphaned holding its port, found and stopped by its PID; 2026-10-13, a scratch launch's test node, the same way; 2026-10-28, a prototype twin's `gzserver` and nodes, and two trials after it read their camera frames from that old Gazebo (`block-coding.md` s9.5). Stop everything in the launch's session (`ps -eo pid=,sid=`), by PID |
| The shell's Fast DDS profile stops localhost processes discovering each other | `station-gui-testing.md` s4 | 1: 2026-10-13, a private-domain rehearsal: nothing crossed, and the launch's own spawner could not reach `/controller_manager`. `env -u FASTRTPS_DEFAULT_PROFILES_FILE` with `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST` |
| A private test stack on the station host is reaped by the operator's station, and can stop it starting | `block-coding.md` s9.5, "A private rig shares the station's process names" | 1: 2026-10-29, a test stack on domain 93 lost its teleop, controllers and launch at 18:59:47 with no line in its log, as the operator's station was being started; `run_robot.sh` and `kill_sim.sh` find stacks by process NAME (`lib_sim_procs.sh`), whatever the domain. And `run_robot.sh` refuses to start while another stack's publishers run. Ask the user before running one there, and stop it before they start or close the station |
| `git commit --only <path>` carries a peer's edits to that path: it commits the working copy, not your hunks | this file, "Two sessions can share one checkout" | 3: 2026-10-15, `87c2bc1` (head locks) shipped the missions session's 21-line roadmap entry, written into the file between the hunk check and the commit. List hunks in the same call as the commit. And 2026-10-31, `7bdb0b3` (D-054's stub): `git diff --stat` read 9 lines, and the commit, in the next call, carried 20: the arm_power session's D-039 amendment, written in between. Left in, with the peer's agreement; its own commit says so. Seen in the same minute: the shared index held `docs/station-decisions.md` as the empty blob (`e69de29`), which a commit would have shipped as the whole log deleted. Neither session had staged it; the next row is very likely why. `git reset -q -- <path>` put it back. Read `git diff --cached --stat` before every commit And 2026-11-06, `bba246e` (D-063), a new way past the hunk check: the D-062 session appended its D-064 stub to `station-decisions.md` a minute before the commit, right after this session's D-063 entry at the end of the file, so its ten lines joined the last hunk and the count read 3, as expected. Left in, at the peer's request. A hunk count cannot see lines that join your own hunk: compare the added lines with what you wrote (`git diff HEAD -- <file> \| grep -c '^+'`), or stage from HEAD plus yours |
| A `Path.write_text` (or a shell `>`) on a file while someone commits it can ship the file EMPTY | `station-gui-testing.md` s4, "Lessons from the cameras window following the arm" | 1: 2026-10-31, the empty blob above: an edit script ending in `write_text`, started 130 ms before a peer's `git commit --only` of that file. Reproduced in a scratch repo, one rewrite during one commit, 600 trials: 26 commits of an EMPTY file, 6 of the index alone empty, 108 git crashes (`Bus error`); by temp file and `os.replace`, none of the three |
| Writing a file by rename (the recipe under "Two sessions can share one checkout") drops its mode: a script becomes 644, and its launch says it is not there | `flashlight.md` s9 | 1: 2026-11-02, `7039ad9` shipped `twin_scene.py` and `sim_scenes.py` as `mode change 100755 => 100644`, unseen until the user said the GUI had begun to lag. The station retried the twin every 5 s, each try starting a Gazebo before failing on `executable 'twin_scene.py' not found on the libexec directory`; load average 74, 81 controller overrun lines where earlier sessions had 0-2. `arm_gazebo`'s `test_every_installed_program_is_executable` holds it now |
| `git apply --cached --unidiff-zero` with a peer's hunks left out puts a pure insertion low, by the lines those hunks added above it, and `--check` passes | `station-gui-testing.md` s4, "Lessons from the finish song" | 1: 2026-11-11, staging `f534d47` beside arm-ws-28's hunks: `station_app.py`'s new line 1 low, `station-contracts.md`'s new paragraph 5 low. Caught after the apply, by the working copy holding 5 hunks against the index where the peer's 3 were expected, and restaged by splicing into HEAD's lines. Reproduced in a scratch repo, where `-U3` hunks put the same insertion right. Split `git diff -U3`, and apply into a copy of the index first (`GIT_INDEX_FILE`) |
| A PyKDL solver outlives the chain it was built on: no error, wrong answers | `station-gui-testing.md` s4, "A PyKDL solver built on a temporary chain" | 1: 2026-10-15, a pytest fixture's IK called reachable points unreachable. Keep the chain referenced as long as the solver. 1 more: 2026-11-12, Station Lite's test comparing its numpy PyKDL with the real one kept each tool's real solver and let its chain go when the loop moved on, and the real one then put a right answer 0.31 off its goal. Known from this row on reading the failure; the chain now travels with its solver (`station-lite.md` s9) |
| A `QTimer.singleShot` made before the QApplication never fires | `sound.md` s5 | 1: 2026-10-15, an offscreen station harness ran 40 s doing nothing it was told. Schedule from inside the app |
| The myCobot limp with power on is a dead servo bus, whatever its computer says | `mycobot-hardware.md` s13, "A dead motor line looks like a slow boot" | 1: 2026-10-20, `FAILED_BOOT`, a stuck `nvgetty` and `return datas: []` took a getty stopped by hand and two power cycles before the operator found one gripper wire out of its socket. Ask whether the arm is stiff before touching its computer |
| A layout test measured after one `processEvents()` reads the OLD layout | `station-gui-testing.md` s4 | 1: 2026-10-20, "nothing needs scrolling" passed on a panel that needed it; the scroll bar came on the second pass. Settle first, and run the test on something known wrong |
| rclpy's own SIGTERM handler shuts the context down before a node's loop stops, and the next `publish()` raises `publisher's context is invalid` | `mycobot-teleop-investigation.md` (`c667965`) | 1: 2026-10-23, `panel_driver`, a new node written with rclpy's default handlers: every station close ended its log in that traceback and exit 1. Grepping the error found the write-up at once; fixed the same way (`9115497`). A node with a loop of its own needs `SignalHandlerOptions.NO` and a stop flag from the start. 1 more, 2026-10-29: `tag_detector`, which uses `rclpy.spin`, under SIGINT on the real overhead camera; found by the traceback in a CPU probe's log and fixed the same way. Plain `rclpy.spin` is no protection: any callback that publishes is mid-publish when the signal lands. 1 more, 2026-11-21 (D-078), and with no traceback: `cloud_builder`, stopped by a TOOL change, exited 0 having sent nothing, and RViz kept drawing its last cloud with no node left to clear it (the user's report). Fixed the same way, and it now sends an empty cloud as it stops. A node that draws in the ARM VIEW must take its drawing away (`station-gui-testing.md` s4, D-078). 1 more, 2026-12-05, in a script rather than a node: `scripts/mission_pictures.py`, interrupted with SIGINT, raised in its cleanup's publish, and the private twin the cleanup was to stop ran on, seven processes, stopped by PID (`station-gui-testing.md` s4, the missions' step pictures) |
| The `ros2` CLI on a fresh private domain sees nothing (`Could not determine the type for the passed topic`) | `station-gui-testing.md` s4 | 1: 2026-10-23, `ros2 topic echo` and `hz` on domain 87 while `panel_driver` published 50 a second. Worked around with a waiting rclpy listener, the doc's own answer, without having searched for it |
| A search cut off with `\| head` said a log did not exist | `station-gui-testing.md` s4, "Lessons from assisted mode's controls" | 3: 2026-10-30, the operator's report of the real arm jittering near a tagged cube. A search of `~/.ros/log` piped through `\| head` printed ten test logs (pytest leaves one per node), and the real run was past the cut, with 43 re-plans in it. The operator was told no log had survived, and given a cause argued from the code. Found the next day, checking that claim for a lessons write-up. A search's silence is a finding only if the search was whole: count first, then leave out the tests (`camera_frame is empty` marks the station's own teleop). And 2026-11-06 (D-064's SIMULATION pair): a grep of each test file for readers of the simulation group, cut with `\| head -12`, stopped above the one test in `test_camera_registry.py` that listed the group, and the suite found it after the entries went in (`sound.md` s10, Lessons). And 2026-11-11 (the joint-1 gap session), caught on re-reading before the commit: the rest check's furthest over a session, drafted as "1.49 deg until the 11:09 HOME, then 2.10" from a grep cut with `\| head -60` and one later `sed` window; listed whole, it peaked at 2.54 deg at 11:06:07 (`mycobot-hardware.md` s14). A maximum read off part of a list is that part's. And 2026-12-01 (the panel's switch 1), caught on re-reading before the commit: the Pi's link "flapped twice", from its `dhcpcd ... eth0` lines cut at 20 with `sed`; whole, the link dropped four times and the fallback address was in use 32 s later than the cut list said (`control-panel.md` s14, "Switch 1 end to end"). And 2026-11-30 (SET HOME anywhere), from the other end: `ament_flake8 <file> \| tail -3` showed only the `Checked files` list it prints last, and the `No problems found` under it was the next command's, `ament_pep257`'s; its two import-order findings (I100, I101) were above the cut, and its exit status, 1, unread. The package's `test_flake8` caught them (`station-gui-testing.md` s4, "Lessons from SET HOME anywhere"). A linter's findings come first: read its exit status |
| A mutation patched into a module the tests load by file path lands in a second copy, and the test passes | `station-gui-testing.md` s4, "Lessons from five more space missions" | 1: 2026-10-30, `test_sim_scenes.py` (`_load`, `spec_from_file_location`): the probe's `import sim_scenes` was a module that `test_sim_scenes.ss is sim_scenes` called `False`, and the mutation read `NOT CAUGHT`. Patched into `test_sim_scenes.ss`, it was caught. Print that the patched object is the test's own before reading the result |
| Gazebo refuses a model under a name it is still removing, and says so only when the scene that lost it is taken down (`not found, so not removed`) | `block-coding.md` s9.5 | 1 more: 2026-10-30, a mission's scene put up straight after another lost its sky and ground (every space scene has a `scene_sky` and a `scene_ground`): three of four direct switches into Space Station Resupply. First blamed on render time, which a longer wait disproved. Fixed in `e935482` (`_put_up` renames anything it has just taken down). In the raw log the name sits inside colour codes, so grep the line's tail |
| `set -u` before sourcing ROS stops the script (`AMENT_TRACE_SETUP_FILES: unbound variable`) | `station-gui-testing.md` s4, "Lessons from mission lighting" | 2: 2026-11-02, the lidar hand test's wrapper (`lidar.md` s14, Lessons). Nothing had started; fixed from the message without the grep that would have found it. The same day the greyed-SWITCH session's test runner, the same way (`station-gui-testing.md` s4, 2026-11-02). Source ROS first, then `set -u` |
| `ament_pep257` wants D213, the summary on the line after the opening `"""`, and flake8's D205 pushes the other way | `station-gui-testing.md` s4, "The linters disagree with each other" | 2: 2026-11-02, two new `arm_teleop` test docstrings: D205 fixed into D213, in the order that section describes, without the grep. And 2026-11-10, two edited `arm_teleop` test docstrings (`test_assist.py`, `test_set_home.py`), found in this table at once. And 2026-11-21 (the auto-move warning), a new `test_park.py` docstring written in `arm_station`'s style, which has no lint tests; `arm_teleop`'s `test_pep257.py` failed it before the commit (`station-gui-testing.md` s4, 2026-11-21). A multi-line docstring opens with `"""` alone |
| A missing button blamed on the latched-slot race | `station-gui-testing.md` s4, "Lessons from the cameras window following the arm", which measured it against the TOOL dropdown itself | 1: 2026-11-02, the TOOL dropdown missing on the operator's station. Told to the operator as "very likely", from `station_app.py`'s own comment on the rule, after grepping the tests and the roadmap; a reproduction was written, and the measurement turned up only while writing the lessons. `grep -rn "bridge.start()" docs/` finds it. Grep the code's own names in `docs/` before reasoning from them, as well as the symptom (`station-gui-testing.md` s4, 2026-11-02) |
| Mutter's frame window has the client's title: an X search by title finds the frame | `station-gui-testing.md` s4 | 1: 2026-11-02, the beams session's preview capture (`lidar.md` s13, Lessons), from the `xwd` recipe read only as far as its decoder; the paragraph sat just below. Match `("rviz2" "rviz2")` |
| The first open after flashing an ESP32 delivers a burst of old answers, and a test that takes the first matching line reads one | `electromagnet.md` s5 and s9, `flashlight.md` s9 | 1: 2026-11-05, a magnet hold script's ON "answered" `MAGNET OFF 35` out of 82,852 bytes of backlog, with s5 read that afternoon; redone with a drain until quiet and the answer matched to the command (`electromagnet.md` s9) |
| The `arm_station` suite runs on the shell's ROS domain, and its `/joy` test holds HALT with axis 0 at 0.5 | `station-gui-testing.md` s4, "Re-checked 2026-10-12" and its list | 4 runs on the station's graph, the 4th on 2026-11-11 while the real arm was being flown: LOCALHOST set and the profile unset, the domain left at 16. Teleop's log shows no HALTED in the suite's 130 s, so the test never reached it; why not is unmeasured (`station-gui-testing.md` s4, 2026-11-11). And a 5th on 2026-11-20, with the station open on the screen arm: a lint run, `ls test \| grep -E 'flake8\|pep257' \| xargs pytest`, found no lint files in `arm_station`, so `xargs` ran pytest bare and the whole suite ran, 16:26-16:28, on domain 16 from the shell's own `ros.env`; teleop logged `mode: HEAD -> JOINT_EDIT` at 16:26:15. The other calls that day had set domain 97 and this one had not. An empty list into `xargs` runs the command bare: `xargs -r`. Set a private `ROS_DOMAIN_ID` too, or `ps -C cartesian_teleop,arm_power,mycobot_bridge,rviz2,ros2` first |
| A text marker without `scale.x`: RViz draws each space as wide as a letter A 1 m tall, and a label shows as one word far from its thing | `station-gui-testing.md` s4, "A text marker's spaces" | 2: noted 2026-10-13 and left, "Not investigated further"; and 2026-11-11, the user's "random words floating around in the 3d view" (`tag 501` drawn as `tag`, `HEAD   gripper` as `gripper`), fixed in `a70e71b`. Any new `TEXT_VIEW_FACING` marker sets `scale.x` (0.4 of `scale.z` here). A quirk written down and left is still a bug: read the library's source at the installed version |
| A gate on grep's exit status never fires in the assistant's shell: there `grep` is ugrep, and under `-q` its `-v` exits 1 whenever any line matches | `station-gui-testing.md` s4, "`grep` is ugrep" and "Lessons from the gripper's busy lights" | 1: 2026-11-22, a merge guard, `git diff --name-only 8d1c03a $M \| grep -qv '<allowed paths>' && echo STOP \|\| { merge main into the branch; fast-forward main; }`, let one call merge a peer's `dea08c9` and fast-forward `main` over it (`7ad9104`) with no test run on the pair; tested straight after, it passed. Use `command grep` for an exit-status gate, try a gate once on a case that must trip it, and never merge and fast-forward in one call: test the merged commit, then fast-forward only while `main` is still the commit merged in |

The `pkill` one is the instructive failure. That session **did** grep for it,
found it, wrote "already documented, I will reference rather than repeat" — and
never read it. Two rules follow:

- **The bracket trick is not enough on its own.** `pkill -f 'name[x]'` stops the pattern matching its own text, but not OTHER text on the same command line. On 2026-10-01 `pkill -f 'mycobot_bridg[e]'` sat in the same call as `git add .../mycobot_bridge.py`, matched the shell through the filename, and killed it before the commit ran. Kill by PID, or never share a line with anything containing the target name. On 2026-10-08 it happened with `pgrep`: `pgrep -f 'fake_boar[d].py'` sat in the same call as the `python3 .../fake_board.py` that had started the fake, matched that call's own shell, and the `kill -USR1` meant for the fake killed the shell mid-test. **Signal the PID you captured at launch (`$!`), never a pattern you search for.**
- **Grep by SYMPTOM, not by topic.** `symbol lookup error` and
  `__libc_pthread_init` were both already in `docs/`. Searching for "snap" or
  "gdk" required already knowing the answer; searching for the text on screen
  did not.
- **If a doc is worth citing as "already covers this", it is worth reading.**
  Confirming a trap exists is not learning what it says.

**When you WRITE one of these up, paste the error on ONE line**, however long, and
in a fenced block. `grep` is line-based, so an error string wrapped to fit the
margin cannot be found by the person searching for the text on their screen — which
is the only search that works when you do not already know the cause. This rule
caught itself: the first version of the `pgrep` warning in
`docs/camera-pi-runbook.md` was wrapped, and a symptom-grep missed it.

## An assertion is only a gate if something stops when it fires

**Do not chain an edit and its commit in one shell line.** This has now
shipped two commits whose messages describe changes that were never applied:

- `792d9f0` described a doc section it did not contain
- `dad2301` claimed a caveat was added to `src/arm_teleop/test/conftest.py`
  when the file was untouched

Both times the edit script asserted correctly, threw, printed a traceback —
and `git commit` ran regardless. The failure is subtle because the shell
*looks* guarded:

```bash
python3 - <<'PYEOF' ... PYEOF && git add -A docs/ && git commit -F - <<'MSG' ... MSG
```

A heredoc-fed `python3` that exits non-zero does **not** reliably stop a later
`git commit` in the same compound line, especially with other commands between
them, and `git add -A` happily stages the files the edit *did* manage to touch.
The result is the worst kind of wrong: a clean tree, a passing test run, and a
commit message that is fiction. Nothing downstream can detect it, because the
message is the only record of intent.

So:

- **Run the edit. Print a token that means it verified. Read the token. Then
  commit, in a separate call.** `print('EDIT VERIFIED')` after the asserts, and
  a `grep -c` on the new text, cost one line and make the gate real.
- **Stage explicitly, never `git add -A`, when an edit script fed the change.**
  `-A` cannot tell a complete edit from a half-finished one.
- **When a commit message makes a claim about a file, that claim is testable.**
  If the message says a file now says something, `grep` for it before
  committing — the same discipline as "assert the end state, not the edit" in
  the section below, applied to the commit rather than the file.

## When you rename something, the comments are the trap

**This repo explains itself at length, and that prose quotes code.** So a rename
touches two kinds of text that look identical to a search and behave completely
differently: the thing that runs, and the paragraph describing it.

That is not a style complaint — it nearly shipped a broken robot on 2026-09-29.
`arm.gazebo.xacro` explains the fixed-joint lumping problem by quoting the very
element it is about:

```
A lumped camera_link means the <gazebo reference="camera_link"> below names a link that no longer exists, and the sensor is silently never created: no error, no topic, no picture.
```

The real `<gazebo reference="camera_link">` is **50 lines below that sentence**. A
replace-the-first-occurrence pass edits the comment and leaves the code untouched —
and the failure it produces is the exact one the comment is warning about: no error,
no topic, no picture. An assertion caught it before the file was written.

Three rules, cheapest first:

- **Count before you replace, and count after.** If a name appears 6 times and your
  edit changed 4, find out which 2 and why. A rename that silently does less than you
  asked is the whole failure mode.
- **Replace every occurrence, or make the target unique.** `replace(old, new)` beats
  `replace(old, new, 1)` unless you have a specific reason — and when the occurrences
  genuinely differ, do the PROSE ones first, because prose usually comes before the
  code it describes.
- **Assert the end state, not the edit.** `assert 'reference="camera_' not in text`
  after the fact catches what a per-edit assertion cannot.

**When a count assertion fires, suspect the count before the file.** On
2026-10-07 four edit scripts stopped before writing anything, and every time
the file was fine and the expected number was wrong: a name counted inside a
longer one (`_set_speed(` is also in `_on_set_speed(`), a total that forgot
the uses, a kept paragraph sliced in the wrong order, and an end-state check
run after the first of two edits to the same file. Each time `git diff --stat`
came back empty, proving nothing had been written. So count whole tokens,
assert each file's end state once, after all its edits, and check the diff
before re-running. The gate worked four times; the fix is to the expectation,
never to the gate. Twice more on 2026-10-08, the same way: `a.degps` was
"forbidden" after an edit whose new code used it once, and `rough_line(polls)`
was counted once though its own `def` line contains it. Both stopped before
writing. Once more on 2026-10-11: `press` was "forbidden" in a rewritten test
file that kept a button test named `..._cannot_be_pressed`. It stopped before
writing; the check became one on the call, not the word. Twice more on
2026-10-12: `self.home_plan_ticks = 0` is set in a constructor AND in a
planner, and a quoted paragraph was wrapped differently from the file's. Both
stopped before writing; `git diff --stat` came back empty both times. Once
more the same day, a new way: the count came from `grep -n`, which counts
LINES, and `CAMERA_RESTART_FAILED = 'CAMERA_RESTART_FAILED'` is one line with
the name on it twice. Six expected, seven there; it stopped before writing.
Count with `re.findall`, never with a line count. Three more the same day,
all stopped before writing: a forbidden word (`shutdown`) that also sits
inside a name being kept (`FAILED_SHUTDOWN`); a call counted though its own
`def` line contains it - the `rough_line` trap above, re-hit word for word;
and a count of `panel.shutdown_button` used as the count of the longer
`station.panel.shutdown_button`. Forbid exact names, not words.
Twice more on 2026-10-12 (the gamepad session), and these two did NOT stop
before writing, because the scripts wrote first and asserted after:
`GAMEPAD_ON = 'GAMEPAD_ON'` counted once (the `CAMERA_RESTART_FAILED` trap
above, re-hit), and `game_controller_node` counted once in `run_station.sh`
though the comment over the command names it too. `git diff` showed both files
right, but a wrong edit would have been written just the same. **Put every
assert before the `write_text`**: an end-state check on the string you are
about to write gates the write; the same check run afterwards only reports it.
Once more on 2026-10-12 (the lighting session), and it stopped before
writing: `'_path(' not in text`, to prove a helper was gone, fired on the
kept `lights_path(`. Forbid exact names, not words, said a paragraph above.
Twice more on 2026-10-12 (the tool session), both stopped before writing,
and the first was blamed on the wrong trap. `CHANGING_TOOL =
'CHANGING_TOOL'` really is the `CAMERA_RESTART_FAILED` trap again, but the
count was 0, not 5: `re.findall(r'\\bCHANGING_TOOL\\b', t)` sat inside a
quoted `<<'PYEOF'` heredoc, which passes backslashes through unchanged, so
the doubled one matched a real backslash. Inside a quoted heredoc, write
Python exactly as in a `.py` file: `r'\b'`. A bare `assert n == 5` cannot
tell a wrong expectation from a broken counter: **write `assert n == 5, n`**,
and the traceback shows which.
Three more on 2026-10-13 (the lander session), all stopped before writing,
with `git diff --stat` empty each time. `'lander_game': mission.lander_game`
is one line with the name on it twice: the `CAMERA_RESTART_FAILED` trap
again (9 expected, 10 there). Then a plain miscount, 6 for 5. The third is
new: `re.findall(r'\blander\.', t)`, meant to count the uses of a local
`lander`, also counted the import `arm_station.lander.launcher`, because
`\b` sits between a dot and a letter. **A word boundary is not a name
boundary.** For a name that may also appear inside a dotted path, anchor with
`(?<![\w.])lander\.`.
Twice more on 2026-10-13 (the starfield session), both stopped before
writing: `gripper_camera` expected 3 where a docstring mention and its
`def` made 2, a use counted that the edit never added; and
`camera_is_pretend` expected 4 after an edit that deleted one of its uses
along with the method holding it. When an edit removes code, recount what
went with it.
Once more on 2026-10-13 (the contact session), stopped before writing: a
phrase asserted as one string after the edit had wrapped it across two
comment lines. Assert on text as the file will hold it.
Five more on 2026-10-13 (the gripper session), all stopped before writing:
`answered 251` expected once where a docstring and an assert made 2;
`GRIPPER_QUIET_S` expected 5 where a comment made 6; blank lines written
from memory into a pattern, twice; and a pattern fed through an UNQUOTED
`<<PYEOF`, where bash turned `\\n` into a real newline - the mirror of the
quoted-heredoc trap above. One more could not fire at all:
`assert len(re.findall(r'\\bGRIPPER_SEND_HZ\\b', t)) == 0` in a quoted
heredoc matched nothing whatever the file held, and only a plain `grep`
afterwards proved the name gone. **An absence check with a broken pattern
always passes**: prove "none left" with a plain `grep` as well.
Four more on 2026-10-15 (the scene session), all stopped before writing,
`git diff --stat` empty each time, and every one the expectation's fault:
`self._hold` counted 6 for 4; `sim_scene` counted 10 for 15, from lines
holding it twice; `<emissive>...</emissive>`, one line with the word twice,
counted once; and `'glow' not in t`, meant for a deleted variable, fired on
the word "glowing" in a comment - forbid exact names, not words, again.
Twice more on 2026-10-15 (the head-lock session), both stopped before
writing: `lock_trim_stuck` counted 5 for its 4 uses, a plain miscount;
and an absence check for a removed method fired on its name in a comment
the replacement had not covered. That one was the gate doing its job: the
replacement was short, and the check said where.
Once more on 2026-10-20 (the control panel session), as a printed check,
not a gate: `settle(qapp)` expected 5 after a replace-all, and read 6, its
own `def` line. The `rough_line` trap word for word, and the edit was right.
Twice more on 2026-10-20 (the D-043 session), both stopped before anything
was written or committed: a test section's 15 tests expected as 14, a plain
miscount; and `FAILED_SILENT` expected 3 in the check that gated a commit
message, read 5 - `FAILED_SILENT = 'FAILED_SILENT'`, the
`CAMERA_RESTART_FAILED` trap again.
Once more on 2026-10-20 (the SWITCH session), as a gate on staging: a
check that CLAUDE.md held 13 changed lines read 12. The edit had
lengthened an added line rather than added one. It stopped before
staging, and the staged insertions total, still 184, showed nothing
had gone in.
Three more on 2026-10-28 (the vendor-gamepad session). Two stopped before
writing: `', 50)' not in` a run-B copy fired on the two `send_angles(..., 50)`
pose buttons the edit meant to keep (forbid the call you changed, not the
number), and `SPEED_FASTEST` counted 6 for 4, a comment's "FASTEST" taken for
the token. The third wrote: `t.rstrip('\\n') + '\\n' + add` in a quoted
heredoc put a line holding a literal `\n` into `vendor-gamepad-test.md`.
The quoted-heredoc trap above, in a string rather than a pattern, and no
assert stood in its way; `cat -A` on the join caught it before the commit.
Once more on 2026-10-29 (the D-051 session), a new way, and it stopped
before writing: an edit script replaced test sections by range, from a
start marker to the next test's name, and the third range ran over the
fourth's start marker, so the fourth found nothing (`ValueError: substring
not found`). `git diff --stat` came back empty. **Cuts by range can swallow
each other**: give each range its own end, or fold the swallowed edit into
the one that swallows it, and assert every old name gone after all cuts.
Once more on 2026-10-29 (the block-groups session), stopped before
writing, `git diff --stat` empty: `"'forward', 'back'" not in t`, to prove
the tool caption's old words gone, fired on the move block's directions
menu, which keeps them. Forbid exact names, not words, a fourth time; the
check became `'part(tool[0]' not in t`, the call the edit removed.
Once more on 2026-10-31 (the cameras-window session), in a test and not an
edit: a source-order check took `text.index('bridge.start()')`, and it found
the comment written above the code to explain that very order, and the test
failed on correct code. Anchor to the statement, `re.finditer(r'^\s*bridge\.start\(\)$', t,
re.M)`, and assert there is one.
Once more on 2026-10-31 (the block-code look session), across files: one
script edited `docs/block-coding.md` and CLAUDE.md, wrote the first, then
its assertion on the second fired (the row it named had grown since, under
another session). The first file's own checks had passed, so the half-run
left a whole edit, by luck. **With two files, assert both before writing
either.**
Once more on 2026-10-31 (the Power Switches session), stopped before
writing, `git diff --stat` empty: `'REFRESH' not in t`, to prove a
docstring's old button name gone, fired on the kept constant
`REFRESH_TEXT` (`assert ..., t.count('REFRESH')` printed 2). Forbid exact
names, not words, a fifth time; the check became `'on\nREFRESH,' not in t`,
the phrase the edit replaced.
Twice more on 2026-10-30 (the tag placer session), both stopped before
writing: `'QTest' not in t`, to prove a test no longer used QTest, fired on
the comment the same edit added to say why ("Sent, not QTest's"); and the
next try's `'QTest.mouse' not in t` fired on that comment's
`QTest.mouseMove`. Forbid exact names, not words, a sixth and a seventh
time; the checks became the import, `'from PyQt5.QtTest' not in t`, and
the call, `(?<![\w.])QTest\.\w+\(`. And the quoted-heredoc trap in a
string once more the same session, WRITTEN: `t.rstrip('\\n') + '\\n' + s13`
put a line holding a literal `\n` into `docs/assisted-mode.md`; `grep -F
'\n'` on the file found it before the commit.
Once more on 2026-10-31 (the D-054 session), across files, and half of it
wrote: one script rewrote `arm_lidar`'s `cloud_builder.py`, then its test
file, writing the first before checking the second, and the second's
`'step_mode' not in t` fired on the new docstring's own words ("D-031's
step_mode topic is gone"). The code was rewritten and its tests were not:
8 of them failed until the second half was redone with the check on the
calls (`node.step_mode`, `node.on_step_mode(`). Forbid exact names, not
words, a sixth time; and assert every file before writing any, the
block-code look session's rule above, a second.
Three more on 2026-11-02 (the flashlight session), all stopped before
writing: `arm_hardware/mycobot_(state_)?bridge` expected once in
`lib_sim_procs.sh`, which has it in two publisher patterns; `_beam_wanted`
expected 7 and there 5, with two more counts in the same check off too;
and a docstring diagram retyped into the script from memory, which did not
match the file. Copy a quoted block from the file, never retype it.
Three more the same day (the greyed-SWITCH session), all stopped
before writing, `git diff --stat` showing only files written earlier:
`real_arm_poses` expected 4 in `robot.launch.xml`, where the edit adds 3
(the arg, its use, a comment), a plain miscount; and
`(?<![\w.])_flying_real\b`, the dotted-path anchor above, expected 7 in
`views.py` and counted 0: every use is `self._flying_real`, and the dot
it excludes is the attribute's own. Counted as `self._flying_real`, 5, so
the 7 was wrong as well. **The dotted-path anchor cannot count an
attribute.** And an anchor typed from memory, "is read by" where this
file's row says "was read by": both files were checked before either
was written, and neither was.
Three more the same day (the D-057 session), all stopped before writing
(an unchanged mtime for the first, `git diff --stat` empty for the other
two): `self._has_magnet` expected 5 and
`self._drop_screen_tool()` expected 5, each 4, plain miscounts; and
`screen_tool_request` expected twice in `arm_power.py`, counted 4, because
the handler `_on_screen_tool_request` holds it twice more. A name inside a
longer name once more: the check became the quoted topic,
`'/station/arm/screen_tool_request'`, once.
Twice on 2026-11-05 (the D-058 session), both stopped before writing:
`reportMagnet()` expected 6 in the firmware and there 5, a plain miscount;
and `(?<![\w.])on_board_state\b` counting 1 of its 2, the `def` and
`self.on_board_state`: the dotted-path anchor on an attribute, the
greyed-SWITCH session's trap above, word for word.
Six more on 2026-11-05 (the D-059 session), all stopped before writing:
`self.axis_armed = True` counted twice, its own line and the deeper-indented
copy in the re-arm branch, which holds the same string; `REVERSE_TOPIC`
counted inside `BOARD_REVERSE_TOPIC` (that check's `self.fake_reverse_timer`
6 for 5 and `end_fake_reverse` 5 for 4 were plain miscounts), and
`self.recording` inside `self.recording_pub` - a name inside a longer name
twice more; `self.level = 0` with the line after it, in `__init__` and
`reboot` alike; `self._holds` 6 for 5, a plain miscount; and a stub's last
line typed with a wrap the file did not have.
Once more on 2026-11-05 (the paused-cloud session), on scratch copies:
`node.get_logger = lambda: logger` expected once and there twice
(`bare_node` holds it too), after the script had written the first of its
two copies. The unpatched second copy's run passed and read for a moment
as a finding (`station-gui-testing.md` s4, 2026-11-05). With two files,
assert both before writing either, a third time.
Twice more on 2026-11-05 (the D-060 session), both stopped before writing:
`panel_player.py` expected twice in new `run_station.sh` text whose comment
names it twice besides the command, a plain miscount; and `"'the panel
program" not in t`, to prove a starter's old messages gone, fired on the
new default argument `what='the panel program'`. Forbid exact names, not
words, once more; the check became the old f-strings themselves.
Once more on 2026-11-06 (the D-063 session), stopped before writing (the
printed file unchanged): `GRIPPER_TYPE` expected 10 in the gripper check's
step list and its wrapper's `def` line, and there 9, a plain miscount.
Twice on 2026-11-06 (the D-062 session), both stopped before writing,
`git diff --stat` empty each time: `TAG_FIELD` expected 3 in `twin_scene.py`
where its definition and its one use make 2, and `SOUND_STEM` 4 for 3 in
the store: plain miscounts.
Four more on 2026-11-07 (the D-065 session), all stopped before writing,
`git diff --stat` empty each time: `self._vib_until` 9 for 6 in the fake
board and `self.vib_windows` 9 for 8 in the driver, plain miscounts;
`VIB_ASK_MS` 3 for 4, the new docstring naming it twice; and
`/station/vibration` 4 for 3 in the contracts.
Once more on 2026-11-10 (the D-066 session), and half of it wrote: one
script fixed a comment in `contact_detector.py` and wrote it, then counted
`self.set_contact(` in `mycobot_bridge.py`, 6 expected and there 5, a
plain miscount, and stopped. The bridge was untouched and the comment fix
whole, by luck. With two files, assert both before writing either, a
fourth time.
Once more on 2026-11-10 (the enclosure session), stopped before writing
(the margins unchanged in the `grep` after it): a pair left over from a
draft, its old and new the same, `    # reaches no wall and not the
ceiling`, typed as a line of its own where the file has it at the end of
a longer one. A wrap the file did not have, once more.
Once more on 2026-11-11 (the tool-rest session), stopped before writing,
`git diff --stat` showing only the file written earlier:
`self._cancel_rest()` expected 6 in `gripper_teleop.py` and there 5, a
plain miscount.
Twice more on 2026-11-11 (the one Forward and back session), in one
gate, stopped before writing (`git diff --stat` empty): `'closer' not in
t`, to prove the old keyword gone from `test_assist.py`, fired on a kept
test name (`..._gone_closer_on_...`) and a comment; forbid exact names,
not words, once more, and the check became `'closer=' not in t`. And a
`def test_` count expected 43, pytest's collected number (one test is
parametrized), where the file has 42 `def` lines.
Once more on 2026-11-11 (the joint-1 gap session), stopped before
anything ran: a check typed as `'### Joint 1\\'s gap test off'` in a
quoted `<<'PYEOF'`, where Python reads `\\` as one backslash and the
quote after it as the string's end: `SyntaxError`, and `git diff
--stat` empty. Write Python in a quoted heredoc exactly as in a `.py`
file, the tool session's rule above.
Three more on 2026-11-11 (the Volume slider session), all stopped
before writing (checked by an empty `git diff --stat`, or for the second
by `grep -c sliders_row` reading 0): `self._master` counted
17 for 7, inside `self._master_level` and `self._master_moved` (a name
inside a longer name once more; `re.findall(r'self\._master(?!\w)', t)`
gave 7); `self.sliders_row` 5 for 6, and `/station/sound/volume` 3 for 2
in the contracts, plain miscounts (`sound.md` s11, Lessons).
Once more on 2026-11-11 (the message-strip session), as a gate on
a commit: 12 added lines expected in two files, counted with
`^+[^+]`, which skips a blank added line (11 and 10), and 5 hunks
in `mission_view.py`, which `-U0` split into 9. It printed `NOT
COMMITTED`, and the diffs, read whole, held only that session's
lines. Expect what the counter's own rule counts.
Once more on 2026-11-11 (the names pass), stopped before writing
(`git diff --stat` on the seeds empty): a check that the one "fly"
left in the mission seeds was "Our space probe is flying right beside
a comet!" compared the whole match, and the pattern's `[^."]*` ran on
past the `!` into the next sentence. The expectation, not the files;
the check became a `startswith`. And the script that wrote these
lessons, stopped before writing either file (`git diff --stat`
empty): "the names pass" expected 3 times in CLAUDE.md and there 4,
its wrong-tool sentence naming it twice. A plain miscount.
Once more on 2026-11-16 (the two-monitors session), stopped before
writing (`git diff --stat` showing only the tests appended earlier):
`_settle(qapp, shell)` expected 2 in `test_shell.py` and there 3, its
own `def` line. The `rough_line` trap word for word.
Twice on 2026-11-18 (the music mute session), both stopped before
writing (`git diff --stat` without the files each time):
`self._music_muted` expected 6 in `sound/node.py` and there 5, and
the mute file's path expected 3 times in `sound.md`'s new text and
there 2. Plain miscounts.
Three on 2026-11-21 (the D-078 session), all stopped before writing,
`git diff --stat` empty each time: `'six STANDBY tiles' not in t`, to
prove a LIDAR docstring's old words gone from `camera_view.py`, fired
on the SIMULATION side's own two (forbid exact names, not words, once
more; the check became the lines replaced); an anchor comment retyped
from memory, "says how far." where the file has "says how far it is."
(copy a quoted block from the file, never retype it, once more); and
`self.keep_sweeps_actions` 4 for 5, a plain miscount. And the script
that wrote these lessons, three times, nothing written (it ran dry
unless told to write, and `git status` was clean after the last):
`bf92178` expected once in a row that names it twice; `D-078` 4 for 7,
once three new pointers named it too; and a fix to the script itself,
counting its own new pointers 5 for 6. Plain miscounts, all three.
Once more on 2026-11-22 (the gripper lights session), stopped before
writing: a hunk sorter asserted that each hunk held a word of its own or
the peer's, and a one-line `gripper_teleop.py` hunk held neither (the rule
was needed only in the two shared files). The `git apply` on the line
after the script ran anyway and stopped only at `can't open patch`: a
patch left from an earlier try would have gone in. A gate stops its
script, not the next line (`station-gui-testing.md` s4, busy lights).
And that session's lessons script, stopped before anything ran: a check
typed as `'that night\\'s ...'` in a quoted `<<'PYEOF'`, a `SyntaxError`,
the joint-1 gap session's trap above word for word. And its next try,
stopped before writing any of its three files (`git diff --stat` empty):
"(the gripper lights session)" expected 4 times and there 3, a plain
miscount.
Four on 2026-11-22 (SCREEN MODE), all stopped before writing (`git
diff --stat` empty, or for the last the conflict markers still in the
file): `SWITCH_6` forbidden in `test_panel.py`, where a sender test
keeps it as a plain pin, not as "the panel on" (a name with two
meanings; the edit named that pin directly); `PANEL` forbidden in
`startup.py`, and fired on the edit's own new docstring, "it was
PANEL" (forbid exact names, not words, once more); a sentence of
`control-panel.md` retyped, "the screen's otherwise" for "the
screen's count otherwise" (copy a quoted block from the file, once
more); and, resolving `student_logs.yaml`'s merge, a bare `assert` on
"switched on. Its sticks", which is there twice (the game
controller's entry has it too) and printed only `AssertionError`:
write `assert n == 1, n`. And a printed check: `grep -c E501` on
`ament_flake8`'s output read 5 after a fix meant to bring it to 3,
its statistics line counted with the findings, and the fix made to a
line other than the one named (582, a test's `def`).
Twice on 2026-11-30 (the plug-resync session), both stopped before
writing (`git diff --stat` showing only files written earlier):
`read_plug(io)` expected 3 in `sequence.py` and there 4, and `_read(device,
io)` 2 for 3 in `switches.py`, each its own `def` line. The `rough_line`
trap word for word, twice, and the second a bare `assert` that printed
nothing: `assert n == 3, n`.
Twice on 2026-12-01 (the panel's switches), both stopped before writing
(`git diff --stat` empty): `screen_levels` expected 9 in `gamepad.py` and
there 14, `raw_screen_levels` holding it four times (a name inside a
longer name once more); and `send_wake(` 3 for 2 in `panel_sender.py`,
its `def` line and its one call: a plain miscount.
Three on 2026-12-01 (switch 2's loading screen), all stopped before
writing (`git diff --stat` empty each time): a check that `end_splash`
was defined before anything calls `die` compared it with `die`'s own
definition, which holds `hold_window 1` (the check's aim was wrong);
`end_splash` 5 for 4 in `run_station.sh`, and `run_station.sh
--splash` 4 for 3 in `control-panel.md`: plain miscounts.
Four on 2026-12-02 (the keeper's session watch, `control-panel.md`
s18, and the STANDBY screen, s20), all stopped before writing:
`panel_keeper.ParentWatch()` counted with the dotted-path anchor,
which cannot see a name after a dot (the greyed-SWITCH session's trap
once more); a count of a newline and `def ` in a moved block, 3 for
its 4 functions, where the slice began at the first `def` with no
newline before it; and `follow(windows, starting)` expected once and
there twice, its own `def` line, the `rough_line` trap word for word,
behind a bare `assert`.
And renumbering the STANDBY screen's section to s20, once another
session's s19 had reached `main`: `s20` expected nowhere in CLAUDE.md,
which holds `lidar.md` s20.
Once more on 2026-12-04 (Help in either position of switch 6), stopped
before writing (`git diff --stat` showing only the two files written
earlier): `help_on(` expected 4 in `panel/startup.py` and there 3, its
`def` and two calls; the docstring that names it has no bracket. A plain
miscount, behind an `assert n == 4, n` that printed the 3. And
`rig.help(` 11 for 10, renaming a method in the session's own new tests,
stopped the same way: a plain miscount.
Three on 2026-12-04 (the 7-segment displays), all stopped before
writing (`git diff --stat` empty, or for the second `grep -c` of the
name 0): `display_chips` 6 for 5
in `wiring.py`, `displays_out` 15 for 12 in `panel/node.py`, and
`shown_displays` 7 for 5 in `panel_sender.py`. Plain miscounts.

### A `--flag` inside an XML comment breaks the file, and xacro will not tell you

**This repo writes long prose comments inside `.xacro` files**, and the natural
thing to write in one is a command name with its flags. **XML forbids `--`
inside a comment.** Mentioning `--ramp` or `--speeds` in a `<!-- ... -->` block
makes the file malformed:

```
xml.parsers.expat.ExpatError: not well-formed (invalid token): line 99, column 36
```

**The trap is that `xacro` accepts it and exits 0.** On 2026-09-30 a comment
citing two script flags was added to `mycobot_280_macro.xacro`, verified with
`xacro ... && echo ok`, and passed — while `xml.dom.minidom`, which
`arm_teleop`'s tests use to read the description, threw immediately. The result
was **253 test errors from a change that was only a comment**, and a
verification step that had confirmed nothing.

So: write flag names in xacro comments without the dashes ("its ramp mode"),
and **verify a description change with a strict parser, not with xacro**:

```bash
python3 -c "import xml.dom.minidom as m; m.parse('src/arm_description/urdf/mycobot_280/mycobot_280_macro.xacro'); print('OK')"
```

Better, assert the end state the way the rename rules above say to — scan every
`<!-- ... -->` in the file for `--` rather than trusting one parser's opinion.

Then grep the whole tree for the old name before committing. In this repo a rename
reaches `.xacro`, `.xml`, `.rviz`, `.yaml`, `.py` tests and `docs/*.md`, and the
config and docs are where it will be missed.

## A number you calculated is not a number you measured

**This repo has an essay about this already** — `docs/raspberry-pi.md` section
7, on why an unmeasured expectation must never be written down as a finding.
It has been re-hit since - twice on 2026-09-30 during the first myCobot
bring-up, and twice after:

| Written as fact | Measured | What the guess cost |
|---|---|---|
| "The plant is roughly 25 Hz with a ~40 ms round trip" (`raspberry-pi.md` s8) | 102.6 Hz, 8.8–10.7 ms | the conclusion drawn from it inverted; D-016 cites it too |
| "ping is ~1 ms, so end-to-end should be 10–12 ms and 80–90 Hz" | 17.2 ms, 55.6 Hz | hid a hard 50 Hz ceiling on the teleop path |
| "joint4's orientation-holding share of the motion does not scale with the step" (an explanation, `mycobot-teleop-investigation.md`, 2026-10-07) | a staircase from the IK solver's stopping tolerance: the same 2.2 mrad jump at every speed | nothing: an audit for "document your findings" measured it within the hour, and the mechanism it named would not even have produced the effect |
| "every boot that evening: `throttled=0x0` and no `Undervoltage detected!`" (2026-10-11, first draft of `remote-power.md` s15) | the 21:37 boot had `throttled=0x50000` and one undervoltage, measured by the same session an hour before; only the three boots from the plug were clean, and "four boots" without cameras was three | nothing: a re-read before the commit caught both. A summary word (every, all, each) is a claim about a sample: check it against the list of what was looked at |
| "every hub port reads `not attached`" (2026-10-12, draft of `remote-power.md` s15) | port 4 of the hub's first chip reads `suspended`: it is the link to the second chip, not a socket | nothing: running the check command just written into the doc showed it. Run a command before printing it as the proof |
| "the hub chip dropped on the boot with the cameras on too, and nothing was lost" (same draft) | that boot's kernel log was never read, and the Pi was off by then | nothing: caught on re-read before the commit, and written as unknown |
| "the tool points roughly upward" (2026-10-08, told to the operator as a reason to stop: joints 2-4 summed to ~0 in my head) | forward kinematics: the flange was 1° from level - on the myCobot the flange sits at a right angle past joint5, so a zero sum is LEVEL | an approved test session stalled on a false safety concern; the operator, looking at the arm, caught it. Describe the arm's pose from FK (`build_chain` + `ChainFkSolverPos_recursive`, as `test_mycobot_kinematics.py` does), never from joint angles added in your head |
| "the ESP32 boots in about 4 s after the plug switches on" (2026-10-13, told to the operator, and drafted into `docs/led-strips/README.md`) | it first ANSWERED 8 s after the plug reported on, both times, reporting an uptime of 4 s at that moment; checks are 5 s apart, so 8 s is an upper bound and the boot time itself is unknown | nothing: caught on re-reading the log against the draft before the commit. An uptime is not a latency: say which clock a number came from |
| "the gripper starts moving within 0.04 s of a command; it does not lag" (2026-10-13, `docs/gripper-handoff.md`, a commit message, and a rehearsal model built on it) | reading the JAWS while they moved: no motion for 0.13-0.2 s after every command, mid-stroke too. 0.04 s was when `is_gripper_moving()` first said 1 | every replayed "jaws stopped" number understated by ~0.2 s, and the operator was told the lag was solved; their "theres still a delay" sent a session to measure it. A status flag is not the motion: measure the thing the person sees |
| "at HOME the arrows are exactly where they were before" (2026-10-13, told to the user with `99e4e4d`) | measured, but on the mock stack, whose HOME is not the station's (`station-gui-testing.md` s4, 2026-10-13); at the station's HOME, which points the head straight down, blue was 45.0° off the gripper's faces | the user saw the offset and asked again: one more round, and a rule replaced. A check in a configuration the user does not run is not a finding about theirs |
| "`test_camera_frame.py`: 29" (2026-10-13, drafted into the roadmap's evidence) | 46: its tests run once per end effector | nothing: `grep -c` on the run's log before the commit |
| "a peer's `colcon build` ran at ~11:55" (2026-10-13: a time relayed by another session, copied into this session's memory as fact) | `log/build_2026-10-13_11-28-06`, the install's entry scripts stamped 11:28:10, and the clock read 11:38 when it was checked | nothing, but only because the log was read: the station had been started at 11:32, so at "11:55" it would have looked like old code, and the operator, who could not see the new feature, would have been sent to rebuild for nothing. Why they could not see it was that it is off until a mission ticks it (`docs/lander.md` s6). A time someone tells you is a claim too: read the log |
| "nothing turned the voice down" (2026-10-13, the sound session: written into `docs/sound.md` s7 and commit 0df7b09's message, from a probe that read ONE page) | the voice's stream at 0.099999 from the second page on, read with `pw-dump` from the operator's running station | a fix for the wrong cause shipped, and the operator found the bug again on the next screen. A probe of one case is a claim about one case: `docs/station-gui-testing.md` s4, "One case is not the case" |
| "load will rise before a position gap builds" (2026-10-13, told to the operator as the reason to build collision detection on load) | at rest, load was 0 on the joints holding the arm up; driving, it moves with the gap (-0.96 to -0.99): the same signal. Current led, 0.55 s against the gap's 0.9 s (`mycobot-hardware.md` s14) | nothing: bytes already in a test fixture falsified it within the hour. Then "45 and 47 temperature spikes", an outlier filter's count that also held voltage dips (16 and 46), caught on re-reading before the commit |
| "Measured, both locks now come out under 0.9 rad on either joint and arrive in 1-2 s" (`arm_teleop_README.md`, 2026-09-30: the bare arm, walls at +/-10 m, which every lock test also used) | on the station's own arm (flexible gripper, shipped enclosure), 2026-10-15: Stay upright from HOME was refused on both the screen arm and the real arm - the wrist walk met the ceiling or the +x wall partway, stopped and let go | the operator's Stay upright never worked from HOME, and the session that fixed the lock found it only by probing the station's configuration after its fix passed every test. A check in a configuration the user does not run is not a finding about theirs, again |
| "the motor board gave no reply to any of the station's 27 requests" (2026-10-20, told to the operator: the relay's 19 empty replies plus the bridge's 8 reads) | the relay's log held 19, and they ARE the bridge's 8 reads and pymycobot's retries of them: the bridge reads through the relay, which logged only during the bridge's 10 s | nothing: the write-up says 19, from re-reading the log before the commit. Two counts of one stream, added. Know which log is downstream of which before summing them |
| "after showing six, the columns were 455, 594 and 201 px", in a paragraph saying 1600x1000 (2026-10-20, first draft of the cameras-window lesson, `station-gui-testing.md` s4) | the sixth step of a scratch script, after five others had left the window at 1300x800; the test, fresh at 1600x1000, measured 618, 485 and 447. The same draft's "the grid's rows went from 386 to 468 px" was one tile's height | nothing: re-reading the draft against the script's output before the commit caught both. A script whose steps build on each other measures its history: quote the run that matches the sentence |
| "the plug read takes 3 to 48 seconds" (2026-10-31, told to the operator, from the tail of a printed list of starts) | 49 reads: about 47 s in 34, 3-5 s in 12, 23-24 s in 2, and 179 s once, above the part of the list that had been read. "About 2 minutes" for a cold start held: 111-164 s | a wrong range said to the operator, corrected in the next message; the recount for the write-up caught it. A range read off part of a list is a claim about that part: compute it from all of them |
| "the simulated lidar's noise: 10 mm, a third of the listed +-30 mm" (2026-10-31, D-054, `rplidar_c1.yaml`, ESTIMATED) | the real C1 held still, 2026-11-02, from the hand test's recording: each beam's scan-to-scan scatter 1.04 mm (median, 42 beams under 1 m) | two days of a simulated cloud the operator called "so thick and granular": 19 s of still scans kept 1,513 voxels where real-sized scatter keeps 429 (`lidar.md` s16). A listed accuracy is not a noise figure |
| "SCAN OPTIONS fits with 150 px over at 1920x1080" (2026-11-02, a code comment, `lidar.md` s16 and `502d6af`'s message) | measured with ARM POSES hidden, which the screen arm shows since `56f003e` that evening: with it, the ARM VIEW's floor is 891 px, 57 px under an even split, from 120 | the operator: "the window for the 3d arm view cannot be manually shrunk". For a splitter child, "fits" is the wrong question: ask how far it still shrinks (`station-gui-testing.md` s4) |
| "D-036 goes back on as it was" ... "Its levels ... are unchanged" (D-066, 2026-11-10: joint 1's gap limits, 2.0 and 4.0 deg, set on 2026-10-13 with joint 1 at P 40 and D 64) | on the factory P 15 and D 20 it has run since 2026-10-28, joint 1 read 2.02-3.08 deg from its goal while moving, at current 0-3: 39 CONTACTs in the morning of 2026-11-11 | the operator saw "collision detected" with the arm only moving, on D-066's first morning on the arm, and two HARD stops that the log cannot say were real. A limit taken from a servo's motion belongs to its gains: when they change, record a drive and replay it (`mycobot-hardware.md` s14, "Joint 1's gap test off") |

**The second one is the lesson, because the arithmetic was right.** Ping really
is ~1 ms. The model was incomplete — the relay's own single-threaded
`recv` → serial → `sendall` cycle was not in it. A sound calculation over an
incomplete model reads exactly like a correct answer until somebody measures.
And measuring paid: 55.6 Hz against `cartesian_teleop`'s 50 Hz, on a relay that
accepts one client, is a design constraint that does not exist at the guessed
80–90 Hz.

Three rules, and the third is the one that was actually broken here:

- **Mark it or measure it.** If a number is going into prose, it carries either
  a unit and a date, or the word ESTIMATED. The `joint_velocity` comment in
  `mycobot_280_macro.xacro` is the model: it says outright that it is a guess,
  says what would replace it, and says what depends on it.
- **A guess that feeds a decision is due for measurement before the decision,
  not after.** Both numbers above had been used to justify something by the
  time they were checked.
- **Never claim what a program does to a machine without asking the machine.**
  `scripts/jetson_relay.py` was documented, committed and described to the user
  as writing nothing to the robot. It was appending to `~/server.log` the whole
  time, through a `RotatingFileHandler` three levels down inside the vendor's
  `get_logger`. Reading the code missed it; `ls -l /proc/<pid>/fd` found it in
  one command. The cheap checks are that, plus `stat -c '%s %i %y'` on the
  suspect file **before** the first run as well as after — the first attempt
  here took the baseline after traffic had already flowed, which made it
  worthless.

`docs/mycobot-hardware.md` section 7 has the full write-up.

## The teachers' manual is a second repo

The teachers' manual (<https://orbital-reach.github.io/manual/>) is not in
this repo. It is `github.com/orbital-reach/manual`, public, cloned at
`~/arm_manual` beside `~/arm_ws`; cloning this repo does not bring it. On a
machine without it, `docs/manual-repo.md` says how to get it, how the user
pushes to it (a github.com key, which reaches this repo too since 2026-12-08),
and what in each repo names the other. Commit there; never push, as here.

## Deployment: two target hosts
As of 2026-09-17 this workspace runs in two places, and which launch file you
want depends on which:

| Host | Backend | Entry point |
|---|---|---|
| WSL2 dev machine | Gazebo physics | `scripts/run_sim.sh` → `arm_gazebo/launch/sim_teleop.launch.xml` |
| Station host (x86) | mock, later the real arm | `scripts/run_robot.sh` → `arm_bringup/launch/robot.launch.xml`. **A replacement**: `scripts/new_station_setup.py`, and its `--kit`, the locked restore kit (`docs/station-computer-replacement.md`, D-087; never yet run on it) |
| Raspberry Pi 4B | *camera capture*; the RPLIDAR C1 from 2026-10-12 until 2026-11-06, when it moved to the arm's Jetson (`docs/lidar.md` s18; `ARM_LIDAR_ON=pi` in `ros.env` puts it back) | `docs/camera-pi-runbook.md` — what to type; `docs/camera-pipeline.md` — why; `docs/lidar.md` — the lidar. **A replacement**: `scripts/new_camera_pi_setup.py` (`camera-pi-runbook.md` s9, D-086; never yet run on a Pi) |
| Raspberry Pi 4B, the second camera Pi (`orbitalreach-pi3`) | **Retired 2026-12-08**, never given a camera (the user: "theres only one camera pi (the one with the cameras on it. the other wont exist after today cause it has no cameras on it lol)"). D-077's `host: pi3` stays in the code, unused | `docs/camera-pi-runbook.md` s8, history |
| ESP32 (`led-strips.local` since 2026-10-12, was `remote-power.local`) | **the LED strip controller**: sends DMX through a MAX485 to a 12-channel decoder driving 24 V RGB strips. Was the camera Pi's waker until 2026-10-11, replaced by the plug below. ESPHome, USB-powered | `firmware/led_strips/`, `docs/led-strips/`; web page and HTTP at `led-strips.local`. The waker firmware is unchanged in `firmware/remote_power/` (`docs/remote-power.md` s11, s14). **A replacement** (this board or the flashlight's): `scripts/new_board_setup.py` (never yet run with a board) |
| Matter smart plug (node 1, on `arm-wireless`) | *powers the camera Pi's brick*; restarts it after a clean halt | `chip-tool` snap on the station host, never under sudo, and only through a pipe (into a file it prints nothing and exits 0); `scripts/pi_wake.sh` and RESTART CAMERAS via `camera_pi_power`; with the station closed, all three plugs from the Power Switches icon (`scripts/run_power_switches.sh`, D-055); `docs/remote-power.md` s15, D-023. **A replacement plug**: `scripts/new_plug_setup.py` (s16; never yet run with a plug) |
| myCobot 280 JN (`192.168.50.2` since 2026-10-07, was `192.168.0.184`; `docs/mycobot-hardware.md` s2) | *the arm itself* — vendor appliance image; holds the internal serial link to the servo bus | nothing is installed on it. `scripts/jetson_relay.py` is piped in over SSH and writes no file; it replaces the vendor relay's reply parser, which lost half the arm's replies (`docs/mycobot-hardware.md` s4). `scripts/mycobot_probe.py`, `scripts/mycobot_raw_serial.py` and `scripts/mycobot_relay_log.py` (it only reads a saved log) do not move it. What does: teleop, through `arm_hardware`'s `mycobot_bridge`, and the `scripts/mycobot_*` test scripts (`move`, `speed`, `stream_timing`, `smoothness`, `jog`, `joint_check`, `shortfall`, `bus_probe` - whose `--tune` also writes servo registers, and `--goto` swings several joints - and `bench`, which runs on the arm's own desktop from a FAT32 stick, s11), and `scripts/teleop_stream_probe.py`, which drives `/joy` unless given `--listen`. `joint_check`, `shortfall` and `speed` have been rehearsed with no arm against `scripts/fake_mycobot_relay.py`; the others have not been tried against it. `docs/mycobot-hardware.md`; the live state is the HANDOFF in `docs/mycobot-teleop-investigation.md` **Power (2026-10-11):** its cord is on Matter plug node 2, which stays OFF after an outage. Cutting it drops an arm that is not parked, and after power-on the serial port is unusable for ~90 s: `docs/mycobot-hardware.md` s13. TURN ARM ON / OFF (`arm_power`, `scripts/arm_stack.sh`, PARK on `/joy` 18) ran on the arm 2026-10-12, two full cycles (D-024). After a power-on, the port is ready only once `nvgetty` has finished: its `getty` hangs the port up as it exits. If it never finishes and the arm is limp, the servo bus is down: s13, 2026-10-20. **The lidar (2026-11-06)** is on its USB hub too, beside the flashlight's ESP32, read through `lidar_relay` piped over SSH, writing nothing (`docs/lidar.md` s18). **A replacement arm** is set up by `scripts/new_arm_setup.py` on the station computer (`docs/mycobot-hardware.md` s15, undo row 22; never yet run on an arm) |
| Spare laptop (native Ubuntu, a copy of this repo) | *the demo*: the station with a mock arm, and the control panel's Pi on one Ethernet cable, no router (2026-10-24, not yet set up) | `docs/demo-laptop.md`, which a session on the laptop should read first. Never the real arm |
| Control panel Pi (a Raspberry Pi 3 B+ since 2026-12-01, was a 1 B+; `192.168.0.73`, on a direct cable to the OptiPlex's `eno1` since 2026-12-01; `pi@raspberrypi`, by password: the OptiPlex's key is refused) | *the physical control panel's reader*, built by a teammate: five shift registers and an ADC on its GPIO, and switch 1 on its GPIO 3. Their scripts are in `~pi/`, run by hand | **Ours on it since 2026-12-01**, with the user's OK: `panel-sender.service`, running `scripts/panel_sender.py` at boot, and `scripts/panel-halt-wake` in its shutdown folder. What each is and how to take it off: `docs/control-panel.md` s15, "What of ours is on the panel's Pi". `scripts/panel_input_check.py` is piped in over SSH, reads only and writes no file. Re-run it after any rewiring: inputs move. `docs/control-panel.md` s9. Since D-060 (2026-11-05, never yet run there), `scripts/panel_player.py` too, piped in the same way: it plays the station's sound on USB speakers there and writes no file (`docs/sound.md` s8). **A replacement**: `scripts/new_panel_pi_setup.py` (`docs/control-panel.md` s26; never yet run on it) |

**Where these sit physically**: the enclosure itself (walls, door, ceiling
rack, floor, payloads), and what each smart plug and the emergency stop
power, are in `docs/enclosure.md` (the user, 2026-12-01).

**Changed 2026-09-22.** The station host was a Pi 4B until RViz froze it; it is
now an x86 mini-desktop in the trailer (D-015) and the Pi is reassigned to
camera capture (D-016). `bootstrap.sh` auto-detects x86_64 and picks the `dev`
profile, so nothing about the setup path changes. `docs/raspberry-pi.md` is
still correct for building and running the stack on a Pi.

`scripts/kill_sim.sh` reaps either. `scripts/bootstrap.sh` sets up either from
a fresh clone and picks its profile from the architecture.

The two stacks share the URDF, the controllers, the teleop nodes and the
enclosure bounds. They differ only in the `hardware_plugin` xacro arg, which is
the single seam the real arm driver will eventually plug into.

Keep simulator-only things in `arm_gazebo` and everything else out of it — the
Pi does not install Gazebo's runtime. See `docs/raspberry-pi.md`.

Each machine's ROS domain lives in `~/.config/arm_station/ros.env`, read through
`scripts/station_env.sh` by both `run_station.sh` and `~/.bashrc`. Never set it
only in `~/.bashrc`: the desktop icon does not read it, and that once put the
station on domain 0 while every terminal was on another graph (2026-09-28).
The same file names the Fast DDS profile that keeps ROS traffic between the
OptiPlex and the camera Pi on their shared switch rather than Wi-Fi
(`ARM_DDS_PROFILE`, applied only while the wired address is up); see
`docs/camera-pipeline.md` section 9.

## Operator station (the student GUI)
Started 2026-09-17. A native PyQt5 desktop app in `src/arm_station` — two windows
(cameras; ops + missions) for elementary students to fly the arm through missions.
Not a web app: no browser, no server, no HTML.

**It runs on the station host in the trailer, not the dev machine.** The finished
exhibit is self-contained: the GUI, RViz and the control stack all run on one
machine there. WSL2 is only where the station is *developed and tested* against
the simulator. If that host struggles, the answer is better hardware in the
trailer, never moving the GUI or RViz onto the dev laptop — see D-011 in
`station-decisions.md`. The host itself changed on 2026-09-22 from a Pi 4B to an
x86 mini-desktop (D-015); D-011's rule is unchanged, it is the box that moved.

**Read these before working on it, in this order:**
1. `docs/station-roadmap.md` — the only file that says what is next
2. `docs/station-contracts.md` — the frozen seams; read before writing any node
3. `docs/station-decisions.md` — what was chosen, what was rejected, and what
   evidence would overturn it
4. `docs/station-gui-testing.md` — EMPIRICAL: how to actually see and test the
   GUI on this Pi, and the traps that have already cost a session time

Invariants (the full list and its reasoning are in `station-contracts.md`):
- Nothing the station writes goes under `install/` — `colcon build` wipes it, and
  that has already destroyed RViz configs here once.
- Never encode structure inside a `std_msgs/String`. Wanting to is the signal to
  create an `arm_interfaces` package, not to reach for JSON.
- The GUI must run under `QT_QPA_PLATFORM=offscreen`. The Pi is normally driven
  over SSH with no display at all, and verification under WSLg is expensive, so
  nearly everything has to be provable headless. `QWidget.grab()` renders a real
  widget to a PNG with no display — see `station-gui-testing.md`.
- `/joy` is the only way anything drives the arm. Keyboard, on-screen panel and
  Arduino are peers; no input source gets a private channel.
- The GUI never touches hardware — no GPIO, no sound device, no serial port. It
  publishes a topic and a separate node owns the device.

**Every doc in `docs/` carries a STATUS banner** saying whether it is EMPIRICAL
(measured) or FORWARD-LOOKING INTENT (decided but unverified). Keep it accurate when
you add one — it is how a later session knows what it can trust.

## Git across the two machines

**The workspace is checked out on three machines and edited on more than one of
them.** That is the whole reason this section exists — it has already produced one
set of divergent branches (2026-09-29).

**One repo writes, the rest read.**

- **Commit on the machine you are working on. Do not `scp`, `rsync` or otherwise
  copy source files into another machine's `~/arm_ws`.** Doing that leaves a dirty
  working tree on a box nobody is watching. The next person to look at that machine
  sees real-looking work, commits it there, and now the same change exists as two
  different commits with two different hashes.
- **Other machines get code by `git pull`, never by file copy.** If a change has to
  reach the Pi before it is ready to push, put the file somewhere outside the repo
  and say so out loud, so nothing there ever looks committable.

**For an assistant working here: you may commit. You may not push.** Pushing is the
user's, because they are the one who knows what is on the other machines. An
assistant that pushes turns "I have a local commit" into "two machines disagree
about history", which is expensive to unpick and easy to avoid.

**If they have already diverged**, check which side is a superset before reaching
for anything clever — that is the common case here, because the divergence is
usually the *same* work committed twice:

```bash
git fetch origin
git diff --stat origin/main HEAD      # what local has that origin does not
git diff --stat HEAD origin/main      # what origin has that local does not
```

If the second is empty, local is a strict superset and nothing can be lost:
`git tag -f pre-reconcile-backup HEAD` for a safety net, then
`git reset --soft origin/main` keeps every file while dropping the duplicate
commit, and one `git commit` records only the genuine difference. Tag first — the
reset rewrites local history, and the tag is what makes it reversible.

**If neither side is a superset**, the two machines did *different* work, and
the reset above would throw one side away. Merge instead:
`git tag -f pre-merge-backup HEAD`, then `git merge origin/main`. Where both
sides edited the same doc, **resolve toward what is true of the hardware**, not
toward whichever side is newer. Mark the other side's overtaken lines
**Superseded** rather than deleting them, and check afterwards with
`git diff pre-merge-backup` that every removed line was removed on purpose.
This happened on 2026-09-29 (`23d5b7a`): a parallel session had written "GPIO25
wake, GPIO26 reset" into `docs/remote-power.md` before the hardware was built
with GPIO26 as the wake.

**An assistant here cannot fetch.** Its shell has no GitHub credentials:

```
fatal: could not read Username for 'https://github.gatech.edu': terminal prompts disabled
```

So `git status` in a fresh session is only as current as the last time *you*
synced. Before an assistant starts on a doc another machine might also be
editing, sync first, or it will build on a stale copy and produce exactly this
kind of divergence.

**The repo moved off `github.gatech.edu` on 2026-12-08**, to
`github.com/orbital-reach/code`, public: `docs/github-move.md` gives every
computer's step, and what still named gatech afterwards. Since then the
assistant's shell on the WSL dev machine reads `origin` over SSH (`git
ls-remote origin main` answered, 2026-12-08), so the "cannot fetch" above
no longer holds there; pushing is still the user's. `scripts/github_move.sh copy|switch NEW_URL`
does the git part, and refuses before pushing whenever a plain push would not
settle a difference. The user runs it, because it pushes.

**Since 2026-11-22, each session works on a branch of its own.** The
user: "rather than communicating with the other sessions, could you make a
branch and just work in that branch, and then at the end merge everything
and make the necessary adjustmenst for that merge then? i feel like you and
the other agents are wasting time communicating with one another right
now". So: a worktree outside `~/arm_ws`
(`git worktree add ~/arm_ws_branches/<name> -b <name> main`), commits
there, main merged into the branch and tested there, then
`git merge --ff-only <name>` in `~/arm_ws`, and the worktree and branch
removed. No messages to peers. `git checkout -b` in `~/arm_ws` would move
every session onto your branch. The rules below still hold wherever
`~/arm_ws` itself is touched: the merge, a peer's unstaged edits there,
and the shared index. The desktop icon runs `~/arm_ws`, so a change is
live only once merged, and a new file, node or package at the icon's next
start, which builds the workspace when `src/` has changed
(`scripts/install_sync.py`). **Resolve a conflict against `MERGE_HEAD`, not
`main`**: main can move while you merge. On 2026-11-22 it moved at
09:05:55 and again at 09:09:18, during a merge of the first, and a
resolver that read `git show main:CLAUDE.md` met a third session's lines
that the merge in progress did not hold. An assert stopped it before
writing; the merge was aborted and redone on the new main. Testing from a worktree: `station-gui-testing.md`
s4, "From a worktree, only the package you `cd` into is the worktree's".

**Two sessions can share one checkout, and neither is told.** On 2026-09-30 a
session found ~15 files it had never touched modified mid-task. A second Claude
session on the same machine was building camera groups in the same
`~/arm_ws`, including in `bridge.py` and `station_app.py`, which both were
editing. Nothing broke, because it was caught early. Two rules:

- **Run `git status` (or `git diff --stat`) before each commit and before
  editing a shared file, not only at the start.** Changes you did not make
  mean someone else is working here. `ListAgents` shows the other sessions;
  message them the files and sections you own. (Not since 2026-11-22:
  work on a branch, above.)
  **Its names say nothing about what a session is doing** (`arm-ws-c4`,
  `arm-ws-b3`). To find the one doing some work, search the transcripts:
  each session that ever ran `ListAgents` has its own name in its file, as
  `This session is arm-ws-XX [ref]`. On 2026-10-15 the control panel
  session was the one transcript in
  `~/.claude/projects/-home-orbitalreach-arm-ws/*.jsonl` that named
  `docs/control-panel.md` 97 times; the next most, 7, was the missions
  session. Read its last exchange before sending, to be sure.
  **A session that never ran `ListAgents` has no name in its file, and
  every file holds this paragraph.** On 2026-10-20 a grep for
  `This session is arm-ws-` gave `arm-ws-XX`, the example above, from every
  transcript; the peer (found by content: `SWITCH` 61 times) had never
  listed. What named it was the transcript's first `"timestamp"`
  (17:22:50 UTC) against `ListAgents`' "started 4m ago": one row fitted,
  and its reply confirmed it.
  **The Edit tool says it too.** "The file had been modified on disk since
  you last read it", on a file you have not edited yet, is someone else's
  edit. On 2026-10-20 that note, on the first edit to `control_panel.py`,
  was the first sign of a peer moving a button out of the same file;
  `git diff` showed its hunks beside the one just made. The two sessions
  then agreed an order by message: the peer committed first, staging its
  parts from HEAD (below), and the second commit had a working copy holding
  only its own hunks, so it needed no partial staging at all.
  Not always: on 2026-11-11 it came on a doc read only through Bash
  (`sed`, `grep`), never with the Read tool, and `git diff HEAD -U0`
  held only that session's own hunk. Read the diff before deciding whose
  it is.
- **Never commit a mixed working tree whole.** Stage only your own hunks, and
  leave the other session's unstaged, or its half-finished work goes out
  under your message. When hunks interleave in one file, ask the user how to
  split the commit rather than guessing.
  **Their STAGED files go in too.** `git add mine && git commit` commits
  the whole index, and a peer may stage between your `git status` and your
  commit. On 2026-10-15 a one-line doc fix went out with 13 of the D-041
  session's staged files under its message (undone at once with
  `git reset --soft HEAD~1`, which leaves their index as it was). Commit
  with `git commit --only <your paths>`, and read `git diff --cached --stat`
  in its own call before committing, never chained to the commit. The
  staging session's side of the same incident is "The index is shared
  too", below: `--only` protects the committer, staging and committing
  in one call protects the stager.
- **Write a shared file by rename, never by truncating it.** `Path.write_text`, and a
  shell `>`, empty the file before filling it, and a peer's commit reading it then
  ships it empty (the trap table has the numbers). An edit script here ends:

  ```python
  tmp = p.with_name(p.name + '.tmp'); tmp.write_text(t, encoding='utf-8'); os.chmod(tmp, p.stat().st_mode); os.replace(tmp, p)
  ```

  **The `chmod` is not optional.** The new file is made 664, and without it
  a script loses its x bit: on 2026-11-02 this recipe, as first written
  here, shipped `twin_scene.py` as 644 in `7039ad9`, and the twin could not
  start (the trap table). `git diff --cached --summary` shows a
  `mode change` line: read it before committing.

  **A rename does not save a peer's edit from yours.** Any write of a whole
  file (the Edit tool's included) is read, change, write, and a peer's
  edit landing in between is lost. On 2026-11-11 one of five `contact_stop`
  hunks in `cartesian_teleop.py` vanished during another session's Edit-tool
  edits of the same file; the peer saw it and put it back (which write lost
  it is not known). In a file a peer is editing, count one of its names
  after each of your writes (`grep -c contact_stop`, 13 every time after).

- **It works the other way too: commit your own doc edits promptly.** On
  2026-10-12 a session left a note in `docs/gripper-handoff.md` uncommitted
  while it ran a test; a peer staged the whole file and shipped the note
  under its own message (`431f2cd`). Nothing was lost, but the history no
  longer says who wrote what, or why.
- **The index is shared too: stage and commit in one call.** On 2026-10-15
  a session staged its 13 files, ran its full test suites, and meanwhile a
  peer's `git commit` shipped them under the peer's "docs(panel)" message
  (`e8b179d`). The peer saw it, reset its own commit and recommitted only
  its file. Staged is not yours: `git add <files> && git commit` together,
  and `git diff --cached --stat` before any commit, for files you did not
  stage.
- **Claim a decision number by committing its entry, before citing it.** On
  2026-10-12 two sessions both took D-030: the lighting session committed its
  entry in `station-decisions.md`; the tool session had already written
  "D-030" into about fifteen files, with no entry, and renumbered to D-031
  (`a1d6057`). The log is the only place that says a number is taken, so a
  stub entry goes in first and the code cites it after.
  **The same goes for undo-table rows in `mycobot-hardware.md`**: on
  2026-10-13 an approval text quoted row 20 while a peer committed its own
  row 20, and the operator had to paste the approval again.
  **And section numbers in a shared doc**: on 2026-11-10 two sessions were
  both about to append "section 15" to `assisted-mode.md`. A third, which
  each had told the sections it would add, not only the files, saw it. The
  written one was committed first (`97b9385`) and the other became 16
  after it (`ed39403`). Name the section number when you say what you own.
- **Your test run includes their half-finished files.** pytest from `src/`
  imports the working tree. On 2026-10-13 the whole `arm_station` suite hung
  past ten minutes while another session had uncommitted UI files (a PIN
  dialog) in it; once they committed, 1301 passed in 38 s. Very likely
  found the same day: a test in that tree reloaded a module, undoing its
  own patch, and opened a real modal dialog that offscreen Qt waits on
  forever (`station-gui-testing.md` s4, "reload"; measured on a copy, not
  in their run). Check `git status` before blaming your own change, and run
  under `timeout` with `-v` into a log, so a hang names its test.
- **Their build installs your uncommitted files.** `colcon build` copies
  whatever is in `src/` at that moment into `install/`, and the desktop icon
  runs that. On 2026-10-13 the sound session built `arm_station` while the
  lander session's uncommitted schema-4 `model.py` and seed missions were in
  the tree, and said so in a message. It did no harm only because the change
  was compatible. Before building, run `git status` for files you did not
  touch; if there are any, ask that session first, or build after it commits.
- **When your change and theirs share a file but not a hunk, stage yours
  alone from HEAD.** On 2026-10-13 D-035's stub had to be committed while
  the lander session's D-034 entry was half-written in the same file. Build
  the staged copy as HEAD plus your part, and leave theirs in the working
  copy:

  ```bash
  git show HEAD:docs/station-decisions.md > /tmp/staged.md   # then add your part to it
  git update-index --cacheinfo 100644,$(git hash-object -w /tmp/staged.md),docs/station-decisions.md
  git diff --cached   # yours only
  git diff            # theirs only
  ```

  Your part also has to go into the working copy, beside theirs. When the
  hunks interleave, this does not apply: ask the user, as above.
  **Copy in only what you wrote.** On 2026-10-20 a staged copy was built as
  HEAD plus "my" import block, taken whole from the working copy, and the
  D-043 session had added two import lines inside that block. Staged, the
  test file would have imported names only the peer's uncommitted code
  defines. It showed only as an absence: `diff` between the staged copy and
  the working copy listed the peer's new tests but not the imports they
  need. Take your part as explicit old/new pairs, and check that no staged
  file names anything of theirs that HEAD does not. And the recipe's
  `100644` is a plain file's mode: the same day it staged
  `scripts/run_station.sh` as `mode change 100755 => 100644`, seen in
  `git diff --cached --summary` before the commit. Take the mode from
  `git ls-files -s <path>`.
  **HEAD can move while you work: take it in the same call as the commit.**
  On 2026-10-15 the `git show HEAD:...` was made, tests ran, and meanwhile
  the peer committed the same file (`87c2bc1`); the commit then put the old
  HEAD back and removed 94 of the peer's lines (`9ccc81c`; `5e4c050`
  restored them). `git show --stat HEAD` after the commit showed it: a
  file you only added to cannot have deletions.
  **`--only` protects you from their staged files, not from their edits to
  your file.** `git commit --only <path>` commits that path's whole
  working copy. On 2026-10-15 the head-lock session listed the roadmap's
  hunks (4, all its own), checked its claims, and committed
  `docs/station-roadmap.md` with `--only` a few minutes later. By then the
  missions session had written its own 21-line entry into the same file,
  and `87c2bc1` carried it, 5 hunks, under the head-lock message. For a
  file a peer may be editing, list its hunks in the SAME call as the
  commit, and commit only if the count is yours (or stage it from HEAD,
  as above). Then compare `git show <commit> -- <file> | grep '^@@'`
  with what you listed.
  **Count those hunks against HEAD: `git diff HEAD -U0 -- <file>`.** Plain
  `git diff` compares with the index, and on 2026-10-31 an index holding the
  empty blob made the whole of `station-decisions.md` read as "1 hunk", the
  number expected, with nothing of the session's own left in it.
  **Or stage your hunks without retyping them**: split `git diff HEAD -U3
  -- <file>` into hunks at `^@@`, keep those whose changed lines hold a
  name only you use and none only the peer uses (stop on a hunk holding
  both), then `git apply --cached --check -v` and `git apply --cached`.
  Checked with `--check` on 2026-11-11, and used for this paragraph's own
  commit, but the peer had committed its hunks in this file a moment
  before (`496474b`), so that commit left nothing out and tested nothing
  (`station-gui-testing.md` s4, 2026-11-11).
  **Not with `-U0` hunks.** On 2026-11-11 `git apply --cached
  --unidiff-zero` of one session's `-U0` hunks, the peer's left out, put
  two pure insertions low, each by the lines the left-out hunks had added
  above it, and `--check` passed. A check on the index after the apply
  caught it. Apply into a copy first (`GIT_INDEX_FILE=<copy of
  .git/index> git apply --cached`), then check, then apply for real
  (`station-gui-testing.md` s4, "Lessons from the finish song").
  **Or commit from an index of your own.** On 2026-11-11 the shared index
  held a peer's staged copies of three files the contact-stop session had
  hunks in too; the peer committed first, when asked, and `d7eb1e8`
  was then built in one call: `GIT_INDEX_FILE=<scratch> git read-tree
  HEAD`, `git update-index --cacheinfo` with a HEAD-plus-yours blob for
  each shared file and `--add` for files only you touched, a check that
  HEAD had not moved, then `git commit`. **The shared index then holds
  your commit reversed**: `git diff --cached --stat` read `13 files
  changed, 9 insertions(+), 485 deletions(-)`, which anyone's plain
  `git commit` would have shipped. `git reset -q -- <your paths>` straight
  after put it right. The peer goes first because its staged copies were
  built on the old HEAD, without your lines. Staged files carry no name:
  a third session took those three for this one's, and `git diff
  --cached | grep -c contact_stop` said 0.

A symlink-installed package makes this worse: a saved edit is live at once for
every session and for the desktop icon. `docs/station-gui-testing.md` section
4 has the case where that stopped the station from starting.

**They share the arm, too - and a person may be at it.** Before anything moves
the myCobot, have the **user** confirm the arm is free - no other session or
person using it. Announcing to a peer and then going ahead is not coordination,
and the user would rather be asked than have sessions message each other. On 2026-10-02 a session
announced a run, started it two minutes later with no answer, and moved the
arm for 24 s while the operator stood at it, about to jog joints and turn
joint 1 by hand for another session. The peer's "please don't drive the arm"
arrived mid-run. The moves were small and slow, and that was luck, not design.
The relay takes one client, so whoever starts first also locks the other out
of the serial port.

**Ask for that approval as text the user pastes, never through a menu.** Write
the approval out in a quote block: what moves (joints, how far, how fast, how
long), the commands, that the arm is free and the user is watching, and what is
excluded. Then end the turn and wait for the paste. On 2026-10-07 the
permission check refused arm work the user had approved by clicking an
AskUserQuestion option, and accepted the same words typed as a message. The
user: "sometimes these option boxes dont work". It was missed again the same
day, by a session that had the rule in its memory under a title about
*refusals*, and so did not apply it when asking *up front*.
