# Verifying the station GUI on the Pi

> STATUS: EMPIRICAL — everything below was measured on this Raspberry Pi 4B on
> 2026-09-19, in the sessions that built `health/`, the log strip and
> `/arm_teleop/blocked`, except entries dated 2026-09-28 or later, which were measured
> on the x86 station host that replaced it (D-015). Contrast with `station-roadmap.md`,
> `station-contracts.md` and `station-decisions.md`, which are FORWARD-LOOKING
> INTENT.

**Read this before trying to look at the GUI.** The station now runs on the Pi
(D-011), and the Pi is normally driven over SSH with no display in the shell.
Every earlier doc assumed WSLg. This one records what actually works here.

## The short version

| | |
|---|---|
| Does the shell have a display? | **No.** `DISPLAY` is empty, `XDG_SESSION_TYPE=tty` |
| Is there a desktop running? | **Yes** — a full GNOME **Wayland** session on seat0 |
| X11 from an SSH shell | **Broken.** `DISPLAY=:0` hangs until killed; `DISPLAY=:1` dumps core |
| Wayland from an SSH shell | **Works, but only with a monitor plugged in** — see §2 |
| Screenshotting your own widgets | `QWidget.grab()`, works offscreen *and* on Wayland |
| Full-screen capture | Needs `gnome-screenshot` (**not installed**; `sudo` needs a password here) |

## 1. Default: render offscreen and look at the PNG

This needs no display at all and is how nearly everything should be checked.
`grab()` rasterizes the real widget through the real stylesheet.

```python
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt5.QtWidgets import QApplication
from arm_station.ui.shell import ShellController
from arm_station.ui.theme import load_stylesheet

app = QApplication([]); app.setStyleSheet(load_stylesheet())
shell = ShellController(layout='two_window'); shell.set_ready(True); shell.show_all()
app.processEvents()
shell.windows[1].grab().save('/tmp/ops.png')
```

`This plugin does not support propagateSizeHints()` on stderr is normal under
the offscreen platform. It is noise, not a failure.

## 2. Putting a real window on the Pi's screen

The operator has a monitor on the Pi. From an SSH shell, these three variables
reach it — no VS Code on the Pi, no X forwarding, no VNC:

```bash
export XDG_RUNTIME_DIR=/run/user/1000
export WAYLAND_DISPLAY=wayland-0
export QT_QPA_PLATFORM=wayland
ros2 run arm_station station --no-ros
```

**Wayland means no ARM VIEW** (2026-09-29, D-018). The arm view adopts RViz's
window, which only X11 can do, so under `wayland` it says "The arm view needs
X11" and starts nothing. That is fine for this recipe, since X11 from an SSH
shell was broken on the Pi anyway. On the OptiPlex use section 3's X11
variables instead.

Verified: the two station windows appeared on the physical screen and the
operator confirmed them. `grab()` still works in this mode, so you can show
something *and* capture it in one run.

**This needs a monitor physically attached, and silently does not when there
is none** (measured 2026-09-20, with the Pi's peripherals unplugged). GNOME
keeps running headless and `/run/user/1000/wayland-0` still exists, so every
check short of looking at the screen passes. Qt connects, then says:

```
qt.qpa.wayland: Creating a fake screen in order for Qt not to crash
```

That one line is the whole warning. The app then runs normally against a
**0x0** screen and paints nowhere. Confirm the output rather than trusting the
socket:

```bash
cat /sys/class/drm/card*-HDMI-A-*/status      # 'connected' or 'disconnected'
```

With no monitor, §1 is the only option — and it loses nothing, because
`grab()` rasterizes the real widget through the real stylesheet either way.

**Do not install VS Code on the Pi to "see better".** An agent session already
executes on the Pi; the editor is irrelevant to what it can reach, and a local
IDE would cost memory the Pi does not have spare (see §5).

## 3. End-to-end against the real stack

**Four layers, and the splash stays up until all four are running.** The chain
is `controller_manager` -> `station_supervisor` -> `/station/ready` -> the GUI.
Starting only `station` gives you the last link with nothing feeding it, which
looks exactly like a hang. Bring them up in this order — verified end to end on
this Pi 2026-09-20, with the GUI on a real monitor:

```bash
source /opt/ros/jazzy/setup.bash && source install/setup.bash

# 1. the control stack (mock hardware)
scripts/run_robot.sh rviz:=false keyboard:=false     # rviz off: see D-012

# 2. readiness, judged from controller state
ros2 run arm_station station_supervisor &

# 3. a /joy heartbeat, or the strip reads CONTROLS UNPLUGGED forever
ros2 topic pub -r 20 /joy sensor_msgs/msg/Joy \
  "{axes: [0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0], \
    buttons: [0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]}" \
  --qos-reliability best_effort &

# 4. the GUI itself (drop the exports to run it offscreen instead). X11, not
#    Wayland: the ARM VIEW adopts RViz's window and only X11 can (D-018). With
#    DISPLAY set and no QT_QPA_PLATFORM, the station picks xcb itself.
export XDG_RUNTIME_DIR=/run/user/1000 DISPLAY=:0 \
       XAUTHORITY="$(systemctl --user show-environment | sed -n 's/^XAUTHORITY=//p')"
ros2 run arm_station station
```

Step 1 can be `scripts/run_sim.sh rviz:=false keyboard:=false` instead: the
station starts its own RViz either way, and since 2026-09-29 the sim draws its
walls and scene objects without its own RViz running.

That produced `CONTROLLERS_READY` / `ARM_READY` / `CONTROLS_READY`, all OK, and
a strip reading **ALL SYSTEMS GO**. Confirm the GUI really connected rather
than guessing from the screen:

```bash
ros2 topic info /station/ready --verbose | grep -E "Publisher|Subscription"
#   Publisher count: 1      the supervisor
#   Subscription count: 1   the GUI. Zero here means it never matched.
```

**Tearing it down: `kill_sim.sh`, plus the `/joy` you started.** Since
2026-09-28 the supervisor and the GUI are in `SIM_ALL_PY`, so `kill_sim.sh`
takes both, and both go at its SIGTERM (see "The GUI used to ignore SIGTERM"
below). The heartbeat from step 3 is yours to stop:

```bash
scripts/kill_sim.sh
pkill -f "topic pub -r 20 /joy"
```

**Background jobs started from a tool call can die with their shell.** A
`nohup ... &` readiness publisher was gone by the next command here, which
looked like the GUI ignoring the topic. `setsid nohup ... < /dev/null &`
survives; check with `pgrep` before concluding anything about the subscriber.

`keyboard:=false` means nothing publishes `/joy` unless step 3 does, so without
it the strip correctly reads **CONTROLS UNPLUGGED**. That is not a bug in what
you are testing.

Reading a latched topic from the command line needs the matching QoS or you
will see nothing and conclude the publisher is broken:

```bash
ros2 topic echo --once --qos-durability transient_local \
                --qos-reliability reliable /station/ready
```

## 4. Traps that have already cost time here

**`station` on its own sits on the splash forever.** It is not hung. The
readiness chain is `controller_manager` -> `station_supervisor` ->
`/station/ready` -> the GUI, and running only `station` is the last link with
nothing feeding it. `--no-ros` does the same thing for the same reason. To
look at the interface without the stack, publish readiness by hand from a
second shell:

```bash
ros2 topic pub /station/ready std_msgs/msg/Bool "{data: true}" \
    --qos-durability transient_local --qos-reliability reliable
```

**Those QoS flags are load-bearing**, not tidiness. `bridge.py` subscribes
transient-local/reliable, so a default-QoS publisher never connects and the
splash stays up exactly as if nothing had been sent. Verified 2026-09-20 by
driving `StationBridge` itself: `ready_changed` fired and `showing_splash`
went false. Note the publisher must stay alive - `-1`/`--once` races
discovery, and a subscriber that starts later needs a live transient-local
publisher to get the latched value.


**A Fast DDS profile in your shell makes localhost tests fail.** The symptom, and it names the wrong thing:

```
Failed: station_gui never appeared on the graph
```

On the station host `~/.bashrc` sources `station_env.sh`, which exports `FASTRTPS_DEFAULT_PROFILES_FILE` pointing at a profile whose `interfaceWhiteList` names the wired address `192.168.0.220`. **A whitelist that does not include loopback filters localhost discovery out entirely.** So a test that puts itself on a private domain with `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST` starts its station perfectly, and then `ros2 node list` never sees it - because the two cannot discover each other over an interface neither is using. The station is fine; the shell that ran pytest is the problem.

Measured 2026-09-29 in `test_station_signals.py`: profile inherited, 2 failures in 62 s; profile dropped, 5 passed in 3.7 s. Fixed there by `isolated_env()`, which unsets the variable rather than merely setting a domain - **a private domain is not isolation if the transport is pinned to an interface the test does not use.** Any new test that starts a node in a subprocess needs the same treatment.

Check it before believing a discovery failure:

```bash
echo "$FASTRTPS_DEFAULT_PROFILES_FILE"      # empty is what a localhost test wants
```


**`pkill -f <pattern>` kills the shell running it.** An agent's tool wrapper
puts the whole command — including heredoc bodies — in its own command line,
so `pkill -f cartesian_teleop` matches *itself* and the session dies with exit
144. Even `[c]artesian_teleop` does not help if the plain word appears anywhere
else in the command. Split the literal:

```bash
P="carte""sian_teleop"; pkill -f "$P"
```

For a process whose own name is short, `-x` sidesteps the whole problem. It
matches the process *name* exactly, not the command line, so the tool's shell
can never match: `pgrep -x rviz2`, `pkill -x rviz2` (used throughout
2026-09-29 without incident). It only works up to 15 characters. Longer names
are truncated and `-x` silently matches nothing: `docs/camera-pi-runbook.md`
section 5.

**`isVisible()` does not mean "switched on".** It is false whenever *any*
ancestor is unshown, so it is false for every widget built before its window is
shown. Using it as state made the log strip quietly stop refreshing its help
text. Use `isHidden()` for "did someone open this"; keep `isVisible()` for "is
this really on screen", and then show the widget first.

**A widget that has never been shown gets no resize events.** `resize()` on it
changes its size, but Qt holds the `resizeEvent` until the widget is first
shown. So a headless test of "the embedded window follows the panel" saw no
resize call at all (2026-09-29):

```
E       assert ([])
```

`show()` the widget first. Offscreen, that costs nothing. The real station is
unaffected, because by the time RViz is adopted the Ops window has been on
screen for a while.

**A dead service leaves its future pending forever.** rclpy never resolves and
never raises on a request whose server died. Code that returns early while a
call is in flight will believe its last good answer for the rest of the
session — this made the supervisor report `CONTROLLERS_READY` over a stack that
was gone. Always time out an in-flight call. See
`test_supervisor.py::test_an_unanswered_call_stops_being_believed`.

**The GUI used to ignore SIGTERM, and Ctrl+C.** A plain `kill` on `station`
returned success and left it running, and restarting after a rebuild then left
**two** stations on the monitor. The cause was not that nothing handled
SIGTERM: `rclpy.init()`, in the bridge, installs handlers for SIGINT and
SIGTERM that shut ROS down and leave Qt's `app.exec_()` running. `SigCgt` in
`/proc/<pid>/status` showed both caught (2026-09-28), and Ctrl+C in the
launcher's terminal ended the supervisor and left the GUI on screen with a dead
bridge. Since the same day, SIGINT, SIGTERM and SIGHUP all quit it cleanly:
`station_app` installs handlers that quit the event loop, and the bridge tells
`rclpy.init()` to install none. See `test_station_signals.py`, whose bridge
test fails on the old code with exactly the symptom above. If a station still
outlives a `kill`, check for duplicates:

```bash
P="arm_""station"; pgrep -f "lib/$P/station$" | while read pid; do
  echo "$pid $(ps -o lstart= -p $pid)"; done
```

`scripts/kill_sim.sh` covers it too: SIGTERM first, then SIGKILL for whatever
is still there 5 s later.

**A `kill -9`'d node leaves a ghost subscriber behind.** After force-killing the
GUI and starting a new one, `ros2 topic info /station/ready --verbose` reported
**Subscription count: 2** with only one process and one `station_gui` node
alive. SIGKILL gives DDS no chance to unregister its endpoints, so the dead
one lingers until its lease expires — about fifteen seconds here, after which
the count returned to 1. Do not go hunting for a duplicate node on the
strength of that number; check `pgrep` and `ros2 node list` first, and wait.

**`ros2 topic echo --field status` printed nothing** for a `DiagnosticArray`
while a plain `echo` worked fine. Suspect the command before the node.

**`kill $!` after `ros2 run ... &` leaves the node running.** `$!` is the `ros2`
CLI wrapper, not the node. The node is its child, and when the wrapper dies it
is re-parented to init and carries on. Measured 2026-09-19: `station_supervisor`
survived its wrapper's kill with PPID 1. `run_station.sh` did exactly that until
2026-09-28, which is how one session's supervisor was still running in the next.
It is in `SIM_ALL_PY` now, so `scripts/kill_sim.sh` reaps it by name and the
launcher keeps no PIDs at all. To find it yourself, split the literal for the
reason above: `pgrep -f "station_""supervisor"`.

**Closing the launcher's terminal window sends two SIGHUPs, not one.** GNOME
Terminal signals the script's process group; then the tty hangs up, and the
kernel signals the session leader (the script) again. `run_station.sh`'s
cleanup used to die to the second one partway through, and its exit as session
leader SIGHUPed `kill_sim.sh` before it had sent anything. The stack, in its own
`setsid` session where the terminal never reaches it, ran on with no launcher,
GUI or supervisor. Measured 2026-09-28 by running the real script under a pty
and closing it the way VTE does: 50 ms between the two SIGHUPs left the stack
running, 150 ms did not. The cleanup now holds INT/TERM/HUP off with a no-op
handler until it is done. That is not `trap ''`: an ignored signal is inherited,
and the ros2 daemon `kill_sim.sh` restarts would ignore SIGTERM from then on.
`test_station_launcher.py::test_closing_the_terminal_window_still_reaps`.

**Tests run from VS Code's terminal crash in gdk-pixbuf.** VS Code here is a
snap, and it exports `GDK_PIXBUF_MODULE_FILE`, `GTK_PATH`, `GIO_MODULE_DIR`,
`LOCPATH` and more into every process it starts. The host's Python then loads
the snap's pixbuf loader and dies with `symbol lookup error:
/snap/core20/.../libpthread.so.0`, exit 127 and no traceback, in
`test_gdk_pixbuf_can_actually_draw_the_icon`. It also takes the rest of the
pytest run with it (2026-09-28). Run tests from a normal terminal, or strip the
variables first:

```bash
env -u GDK_PIXBUF_MODULE_FILE -u GDK_PIXBUF_MODULEDIR -u GTK_PATH \
    -u GTK_EXE_PREFIX -u GIO_MODULE_DIR -u LOCPATH -u GSETTINGS_SCHEMA_DIR \
    -u GTK_IM_MODULE_FILE python3 -m pytest test/ -q
```

**It kills the STATION too, not only that test (2026-09-29).** Starting
`scripts/run_station.sh` from a VS Code-derived shell gets the control stack and
the supervisor up and then:

```
QSocketNotifier: Can only be used with threads started with QThread
/usr/bin/python3: symbol lookup error: /snap/core20/.../libpthread.so.0:
        undefined symbol: __libc_pthread_init, version GLIBC_PRIVATE
[ros2run]: Process exited with failure 127
```

Which reads as the GUI being broken rather than the shell being poisoned — the
first two layers came up fine. **For launching, use `env -i` rather than
unsetting**, because that is effectively what the desktop icon gets and what
`--check` is tested against; a blocklist only holds until the snap exports one
more variable:

```bash
setsid nohup env -i HOME="$HOME" USER="$USER" PATH=/usr/local/bin:/usr/bin:/bin \
  XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0 \
  XDG_SESSION_TYPE=wayland DISPLAY=:0 \
  XAUTHORITY="$(systemctl --user show-environment | sed -n 's/^XAUTHORITY=//p')" \
  bash scripts/run_station.sh > /tmp/station.log 2>&1 < /dev/null &
```

(Until 2026-09-29 this set `QT_QPA_PLATFORM=wayland`. That now turns the ARM
VIEW off, and `XAUTHORITY` is the variable `env -i` drops that X11 cannot
do without. Both are covered in the traps below.)

That brought the whole stack up on a real monitor with live camera feeds from the
capture Pi, `/station/ready` true and the GUI's subscription count 1.

**A terminal could not see a station started from the icon.** The icon reads
no `~/.bashrc`, which is where `ROS_DOMAIN_ID` was, so its stack ran on domain 0
while `ros2 topic list` in a terminal looked at 16 and found nothing, not even
`/tf` (2026-09-28: the stack's `/proc/<pid>/environ` had no `ROS_DOMAIN_ID` at
all). The domain now lives in `~/.config/arm_station/ros.env`, which
`run_station.sh` and `~/.bashrc` both read through `scripts/station_env.sh`, and
`run_station.sh --check` prints the one in effect. When a graph looks empty,
compare domains before suspecting anything else:

```bash
tr '\0' '\n' < /proc/<pid of any node>/environ | grep ROS_DOMAIN_ID; echo "$ROS_DOMAIN_ID"
```

**`ros2 topic echo --once` can take longer than 5 s just to start.** With the
stack coming up (load average near 4), a `timeout 5` echo of `/station/ready`
came back empty four times running while the supervisor's own log already said
`Stack READY`. An empty echo under load says nothing about the publisher. Give
it 15 s, or poll the node's log.

**Keep `/joy` flowing in any scripted demo of an `arm` warning.** With
`keyboard:=false` and nothing publishing, the input subsystem is `STALE`, which
outranks `WARN` in `LogModel.worst()`. The collapsed strip then reads CONTROLS
UNPLUGGED however hard the arm is leaning on a wall. Publish zeros between
pushes, as `keyboard_teleop` does.

### The ARM VIEW's traps (2026-09-29, the OptiPlex)

The arm view is RViz's window adopted into the station through X11 (D-018).
Each of these cost a round trip while it was built.

**`env -i` drops `XAUTHORITY`, and X11 then refuses you.** RViz under a
stripped environment died at once with:

```
Authorization required, but no authorization protocol specified
```

```
qt.qpa.xcb: could not connect to display :0
```

On GNOME's Wayland session XWayland's cookie lives in
`/run/user/1000/.mutter-Xwaylandauth.<random>`, a new name every login. So read
it from the session rather than hardcoding it:
`systemctl --user show-environment | sed -n 's/^XAUTHORITY=//p'`. A desktop icon
gets it from the session and never hits this.

**The panel says "The arm view needs X11."** The station is on a non-X11 Qt
platform. Usually that is `QT_QPA_PLATFORM=wayland` left over in the shell or in
an old recipe; `station_app.choose_platform` never overrides an explicit choice.
Unset it. With `DISPLAY` set, the station picks xcb itself. It is also what
every test sees, correctly, because the suite runs `offscreen`.

**Do not assume Qt 5 falls back to X11 on GNOME.** Upstream Qt 5 ignores
`XDG_SESSION_TYPE=wayland` on GNOME, and this session's first plan rested on
that. Ubuntu's Qt 5.15 with `qtwayland5` installed does not: it picked
`wayland`. Ask Qt rather than remembering:

```bash
python3 -c "from PyQt5.QtWidgets import QApplication; print(QApplication([]).platformName())"
```

**You cannot screenshot the embed from inside Qt.** `QWidget.grab()` paints Qt's
widgets only, so RViz's window, which belongs to another process, comes out
empty. `QScreen.grabWindow(winId)` returned an **all-black** PNG, labels
included, because it reads the root window and the root of rootless XWayland
is black. Use `xwd -silent -id <window> -out f.xwd`, which reads the window
itself. PIL cannot open the result:

```
PIL.UnidentifiedImageError: cannot identify image file 'f.xwd'
```

Decode it by hand: a 100-byte big-endian header of 25 `uint32`
(`[0]` header size, `[4]` width, `[5]` height, `[7]` byte order, `[11]` bits per
pixel, `[12]` bytes per line, `[19]` colour count), then `ncolors * 12` bytes,
then rows. Here it was **24 bits per pixel, 3 bytes**, little-endian BGR. A
decoder that assumes 4 bytes gives diagonal colour fringes and a black band
down the right quarter, which looks like a rendering bug and is not one.

**A window moved inside ours is destroyed along with ours.** Adopt an RViz, let
the adopting process exit, and the `rviz2` process keeps running with **no
window**. Nothing can find it again, and it will not draw again. Qt does not
hand a foreign window back when it quits, and X destroys children with their
parent. This is why the station starts its own RViz (with
`PR_SET_PDEATHSIG`) rather than adopting one: if a spike leaves an orphan,
`pgrep -x rviz2` finds it and `kill_sim.sh` reaps it.

**Mutter's frame window has the client's title.** Searching the X tree for
RViz's title finds the frame first (`WM_CLASS "mutter-x11-frames"`), and
adopting that moves Mutter's decorations into the panel. Match on `WM_CLASS
"rviz2"` too; `ui/x11.py` does.

**Reparent a managed window and Mutter takes it back.** The window moves, and
then shows up under a *new* Mutter frame id: Mutter's unmanage step puts it
back on the root, and it gets managed again. Withdraw it first
(`XWithdrawWindow`). Mutter let go in 0.01-0.03 s in every run.

**RViz sits at the top-left corner, covers the panel title, and is the wrong
size.** That was `QWindow.fromWinId` + `QWidget.createWindowContainer`, D-004's
original plan. It put RViz at x=0 on one run and x=11 on the next, sized it
642x364 inside an 878x653 container, and a resize did not follow. Calling
`winId()` on the container afterwards made it worse. Reparenting into a
native `QWidget` with `XReparentWindow` and resizing it on `resizeEvent` with
`XMoveResizeWindow` put it exactly in the panel every time. D-018 has why.

**When you cannot see pixels, check the X tree.** Before any screenshot
worked, `xwininfo` answered every question about where RViz was:

```bash
xwininfo -tree -id <rviz window> | grep "Parent window id"   # the station's window, or a mutter frame?
xwininfo -root -tree | grep -i rviz                          # where is it, and how big?
```

The first spike's failure showed up this way before any picture did: the host
window reported `0 children.`, and RViz's parent turned out to be a *new*
Mutter frame id. Mutter had taken the window back.

**The ARM VIEW shows the arm but no walls and no scene objects.** No error
anywhere. Under Gazebo, `enclosure_markers` and `scene_object_markers` lived
inside `sim.launch.xml`'s `<group if="$(var rviz)">`, so `rviz:=false`, the
setting the station is normally run beside, silently stopped the only
publishers of `/enclosure_markers` and `/scene_objects/markers`. They have been
outside the group since 2026-09-29, as they always were in
`robot.launch.xml`. Check that the topics have publishers before suspecting
the RViz config:

```bash
ros2 topic info /enclosure_markers     # Publisher count: 0 means the launch, not RViz
```

### Lessons from RESTART CAMERAS and the log timestamps (2026-09-29)

- **`#panelButton` is a fixed 26 px square**, made for the enlarge/restore glyph.
  Words on it are clipped to a letter or two, with no error. A button that holds
  words gets its own object name and rule (`#cameraRestart` in `space.qss`).
- **A disabled button's default text is nearly invisible on this theme.**
  "RESTARTING..." has to be readable while the button is disabled, so
  `:disabled` gets a muted colour and a transparent background rather than
  Qt's greyed look. Render each state to a PNG (section 1): this showed up only
  in the render, not in any test.
- **A prefix on every row breaks every test that compares a whole row.** Adding
  `2:05 PM   ` in front of each log line failed tests that checked
  `item.text() == title`. Compare against `endswith(title)`, or strip the time,
  as `titles()` in `test_log_events.py` does. Also, a fresh strip is not
  guaranteed to have any given row first, so assert on the set of rows.
- **"The button is not working" was a message that disappeared.** See
  `remote-power.md` section 14. Any failure the GUI shows needs to stay until
  it has been read. When a feature reports it did nothing, read its node's log
  in `$TMPDIR/arm_station_*.log` before reading any code.

### Lessons from the arm-view build (2026-09-29)

The traps are recorded above. These are about how the work itself went.

**Spike the risky part in throwaway scripts before touching the package.** The
embed took four spikes (scratch Python, not the station), and between them they
turned up five failures that are all **silent**: the window reclaimed by
Mutter, the frame adopted instead of the client, the window destroyed with its
host, the wrong geometry, and the black grab. Each would otherwise have been a
bug in the station, found one debugging session at a time. D-004 had already
said the embed was "the riskiest unknown and should fail early". It was right,
and it still took until the host had changed for anyone to do it.

**Give every spike its own graph.** The spikes ran on `ROS_DOMAIN_ID=77` with
`ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`, so nothing they started could join
the station's domain 16, which the capture Pi shares. `run_sim.sh` does not read
`ros.env`: from a terminal it inherits domain 16 from `~/.bashrc`, and under
`env -i` it falls to domain 0. Neither is where an experiment belongs. Run
`scripts/kill_sim.sh` between rounds, too: a spike that exits leaves RViz
running with no window (see the adoption trap above), and the next round's
search then finds nothing, which looks like a new bug.

**A viewer can be an input device.** `view_arm.rviz` looks like pure display
config, but its InteractiveMarkers display is the drag ring that publishes
`/joint_jog` to `cartesian_teleop`. Embedding it would have given children a
second way to drive the arm, against invariant 4, with nothing on screen to show
it. Before embedding any existing tool, list what it can publish, not only what
it shows: find it with `ros2 node list` while it runs, then `ros2 node info` it.
Do not guess the name: a bare `rviz2` logs as both `rviz` and `rviz2`.
`test_station_rviz.py` now holds the station's config to that.

**Count, do not recall, anything written as evidence.** The first draft of the
roadmap's evidence block said `test_rviz_view.py: 22` from memory. `pytest
--collect-only` said 19. It was caught because it was checked, and the evidence
rule at the top of the roadmap exists for exactly this.

**A parked decision's recorded reason may not be the operator's reason.** D-012
parked the embed because the Pi's Wayland session cannot reparent windows. The
user remembered it as the WSL machine having trouble displaying it. Reasoning
only from the file, this session recommended against RViz, and the user wanted
RViz. Before arguing from a deferral's written rationale, ask the person why
they parked it: their reason is the one that decides whether it still holds.

### Lessons from the teardown hunt (2026-09-28)

The fixes are recorded above. These are about how the hunt itself went wrong,
because each of these mistakes is easy to make again.

**Test a teardown by closing a pty the way a terminal does, with a gap.**
Neither a plain `kill -HUP` nor closing the pty straight after signalling it
reproduced the orphaned stack. Close together, the two SIGHUPs merge into one.
It took `os.killpg(pid, SIGHUP)`, then 50 ms, then closing the master. Use
`test_station_launcher.py::reaps_when_its_terminal_closes` as the harness. For
the whole stack, make the same moves against the real `run_station.sh`,
headless (`QT_QPA_PLATFORM=offscreen`) and on a domain of its own.

**A signal experiment needs a control case, and the PID it thinks it has.** In
an agent's tool shell, job control is on. So `setsid cmd &` forks, and `$!` is a
parent that has already exited: every signal sent to it went nowhere. The first
"result" here was that the launcher's cleanup never runs on SIGHUP, and it was
false. A control case that had to pass (a normal exit runs the cleanup) exposed
it. Put `set +m` before `setsid ... &`, or find the process by its argv. The
`pkill -f` trap above also produces phantom matches: a check reported
`run_station.sh` still running, and the match was the tool's own command line.

**Run a new regression test against the bug before trusting it.** The first
bridge-signal test passed even with rclpy's default handlers put back. The app
installs its own handlers before `rclpy.init()`, and rclpy's defaults did not
stop them running. It became a real test only once it waited for the node
rather than for the handlers, and was seen to fail on the original code with
the original symptom. The terminal-close test got the same check: it fails
every run on the old launcher and passes every run on the new one.

**Ask `/proc` before trusting the code, or this doc.** This doc once blamed the
GUI's survival of SIGTERM on Qt installing no handler. It was wrong, and
`SigCgt` settled it in seconds:

```bash
grep -E '^Sig(Cgt|Ign)' /proc/<pid>/status   # bit N-1 set = signal N caught/ignored
```

Run a script, too, rather than only reading it.
`ros_environment/environment/1.ros_discovery.sh` reads as if sourcing ROS forces
`ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET` over any value already set. Sourced
for real, a set value survives (LOCALHOST stays LOCALHOST), and SUBNET only
fills in when the variable is unset. That matches the `set-if-unset` in the
`.dsv` beside it, not the `.sh`.

## 5. What the Pi actually has

```
Raspberry Pi 4 Model B Rev 1.5, 4 cores, 3.7 GiB RAM
GNOME idle:  ~2.5 GiB used, ~1.2 GiB available before anything else starts
```

That idle cost is a large part of why `rviz2` struggles here, and it bears on
D-011's open question about the Pi 4 carrying GUI + RViz + control stack
together. **Do not judge the Pi 4's ceiling from what it does under full
GNOME** — a lighter session would likely free a gigabyte. Nothing has measured
that yet, which is why it is a note here and not a decision.

`python3-pyqt5` is installed. `python-xlib` is **not** — D-004's rviz
window-finding step would have needed it. D-018 does without it, through
ctypes on libX11 (`ui/x11.py`), and neither is installed on the OptiPlex.
