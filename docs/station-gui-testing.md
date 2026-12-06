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

**It kills RViz too, from any launch file (2026-10-02).** A real-arm run of
`joint_control.launch.xml rviz:=true`, started from the assistant's VS Code
shell, brought up the bridge and both controllers. Then RViz died with exit
code 127, and the operator watched the arm with no RViz beside it:

```
[rviz2-4] /opt/ros/jazzy/lib/rviz2/rviz2: symbol lookup error: /snap/core20/current/lib/x86_64-linux-gnu/libpthread.so.0: undefined symbol: __libc_pthread_init, version GLIBC_PRIVATE
```

`ldd` on `rviz2` shows no snap library, and that shell's `LD_LIBRARY_PATH`
had no snap entry. So the library is pulled in at runtime, through the
module-path variables above. The same script had drawn RViz fine that
morning, and it is not known what differed between the two shells. Launch
anything with a window through `env -i`, sourcing ROS inside it, as above.
Verified the same day: launched that way, RViz came up, initialised OpenGL
4.6, and ran for 8 s with no symbol error. When it was then stopped with
SIGINT it aborted with a core dump. That is at shutdown and only on SIGINT,
and nothing depends on it:

```
bash: line 13: 10652 Aborted                 (core dumped) setsid env -i HOME="$HOME" ... exec rviz2 -d .../view_arm.rviz' > "$LOG" 2>&1 < /dev/null
```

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
Not always 24: on 2026-11-02 one session's captures came back at 24 bits
per pixel for Mutter's frame and 32 for RViz's own window (`lidar.md`
s13, Lessons). Read `[11]` on every capture.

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
"rviz2"` too; `ui/x11.py` does. Re-hit 2026-11-02 by a preview script that
took the first window with RViz's title and captured the frame,
decorations and all (`lidar.md` s13, Lessons): the recipe above had been
read only as far as the decoder.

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

### Lessons from the simulation views (2026-09-30)

**pytest from the workspace root tests the INSTALLED copy, not your edit.** The
workspace is built without `--symlink-install`, so `install/arm_station/.../site-packages/arm_station`
is a copy, and after `source install/setup.bash` it comes first on the path.
Run from `~/arm_ws`, pytest imports that copy. Run from inside
`src/arm_station`, it imports the source tree. So the same command tests
different code depending on where it is run, and nothing says which. The
symptom that showed it: **a negative control that should have failed passed**.
Breaking `bridge.py` on purpose changed nothing, because the tests never loaded
`bridge.py` from `src/`. The reverse is worse: a green run after an edit
proves nothing until `colcon build` has copied the edit over. Check before
trusting either result:

```bash
python3 -c "import arm_station; print(arm_station.__file__)"   # install/... or src/...?
```

**Re-hit 2026-10-07, the other way round.** 73 tests run from
`src/arm_station` passed with a new `ControlPanel.set_speed`, and then a
headless render run from `~/arm_ws` died with

```
AttributeError: 'ControlPanel' object has no attribute 'set_speed'
```

because it imported the installed copy; `colcon build --packages-select
arm_station` fixed it. The session worked that out from the install tree
before searching here, and this section had the answer but not the error,
which is why the error is now quoted. The same day, a fresh `env -i`
environment imported `arm_teleop` and `arm_hardware` from `build/`, which
symlinks to `src/`, and only `arm_station` from a copy. So a teleop edit
reaches the icon the moment it is saved, and a station edit only after a
build.

**Re-hit 2026-10-12, from a third place.** A headless render script run from
a scratch folder imported the installed copy and died with `AttributeError:
'ControlPanel' object has no attribute 'set_arm_power'`. Python puts the
SCRIPT's folder on the path, not the current one, so running from inside
`src/arm_station` did not help; `PYTHONPATH=$PWD/src/arm_station` did, and
printing `arm_station.__file__` first showed which copy loaded.

To test the source tree from the root, put it first:
`PYTHONPATH=$PWD/src/arm_station:$PYTHONPATH`. Otherwise rebuild before every
run. Tests that read files by path, such as `test_sim_cameras.py` and
`test_station_rviz.py`, always see the source tree whichever way they are run.

**A negative control can break a copy instead of the tree (2026-10-11).** With
uncommitted edits in `src/`, breaking a file in place and putting it back
with `git checkout` would throw the edits away. Copy the package and its tests
somewhere else, break the copy, and run from there, printing the import path
first, so the run proves which code it loaded:

```bash
SCRATCH=$(mktemp -d) && mkdir "$SCRATCH"/neg
cp -r src/arm_station/arm_station src/arm_station/test "$SCRATCH"/neg/ && cd "$SCRATCH"/neg
# ... break arm_station/... in the copy ...
python3 -c "import arm_station; print(arm_station.__file__)"   # must be the copy
python3 -m pytest -q -p no:cacheprovider test/test_camera_pi_power.py
```

For the camera Pi's plug sequence, removing the 30 s settle with the ping
check after it, and the plug-OFF guard, failed exactly the 3 tests written for
those, and nothing else.

**Corrected 2026-10-12: that recipe reports false catches.** It puts `test/`
beside the package, so tests that read a sibling package by path look one
folder too high. Measured on the UNBROKEN copy, the four power test files gave
`1 failed, 133 passed, 40 errors`, every error this one:

```
FileNotFoundError: [Errno 2] No such file or directory: '/tmp/.../ctl_b/arm_teleop/config/joy_contract.yaml'
```

and the failure `test_the_park_pose_is_the_one_teleop_parks_at` (it reads
`arm_hardware`'s teleop config). Any mutation run that way reads "caught".
Seen again 2026-10-20 (the D-043 session), copying the whole
`src/arm_station`: `test_arm_power.py` alone fails 3 in any copy,
`test_the_park_pose_is_the_one_teleop_parks_at`,
`test_with_a_gripper_the_park_pose_is_the_grippers_own` and
`test_changing_to_the_lidar_saves_it_takes_its_park_and_restarts`. All three
read `arm_hardware/config/mycobot_teleop.yaml` through `parents[2]` (the
third by the code: with no file the tool change is refused, so the tool is
never saved). The unbroken copy failed the same 3; the copy with the old
`arm_sequence.py` failed those and 13 more, which were the catch.
Copy the whole `src/arm_station`, symlink every other package in `src/` beside
it, and **run the unbroken copy first**: it must pass (174 passed), or no catch
means anything. Then list which tests failed under each mutation, because a
catch by an unrelated test is not a catch. "Lessons from SHUT DOWN" below has
the layout.

**A Gazebo camera can be checked without a screen.** Subscribe from a
throwaway rclpy script and save the `rgb8` message with
`PIL.Image.frombytes('RGB', (width, height), bytes(data))`. It is quicker than
`xwd` (above), works headless, and shows exactly what the station would get,
`frame_id` included.

**Measure the claim a design rests on.** The switch only subscribes to the
side on screen because the Gazebo cameras render only while subscribed. That
was a comment in the xacro until it was measured: `gzserver` used 109% of a
core with the views unwatched, 136% with six subscribed, and 109% again
afterwards. The measurement is utime plus stime from `/proc/<pid>/stat`, read
twice 10 s apart, divided by `getconf CLK_TCK`. `top` averages over its own
interval and is harder to line up with a subscriber you started.

**A Gazebo arm driven by JointPositionControllers stops short of every
target: check where it spawned.** The twin's joints start at zero, and at zero
this arm stands straight up through the 0.45 m ceiling. With collisions on, it
spawned wedged there. Commanded to a pose, every joint moved a little in some
direction and none arrived, which looks like bad gains or a broken topic. The
topics were fine (`gz topic -l` listed all twelve). Removing the arm's
collisions made every joint land exactly, within a second. Anything spawned
without `initial_positions` starts at zero, so check that pose against the
walls first.

**XML launch cannot pass an SDF world to `gz_server` as a string.** It goes
through yaml.safe_load and the whole launch aborts:

```
[ERROR] [launch]: Caught exception in launch (see debug for traceback): Unable to parse the value of parameter world_sdf_string as yaml. If the parameter is meant to be a string, try wrapping it in launch_ros.parameter_descriptions.ParameterValue(value, value_type=str)
```

`arm_gazebo/CMakeLists.txt` already said so, which is why every world here is
a file built at build time; the twin's is too (`arm_world_twin.sdf`).
`arm_world.sdf.xacro`'s header claimed the opposite and has been corrected.
A URDF is different: `<param ... type="str">` works for it, as for
`robot_state_publisher`.

**`pkill -f` killed its own shell again** (2026-09-30), the fourth time,
while tearing down a spike: `pkill -f "twin_spike.launch"` matched the Bash
tool's own command line, and the command died with exit code 144. The trap is
above; kill by PID from `ps -eo pid,comm`, or by process group.

**`pgrep -f` with the bracket trick signalled its own shell** (2026-10-08).
`pgrep -f "fake_boar[d].py"` shared one Bash call with the
`python3 .../fake_board.py` that had started the process, so it matched that
call's own shell through the start command's text, and `kill -USR1 $FP`
killed the shell: the call's output stopped after an echo, exit code 1, and
the rest of the call never ran. The bracket only hides the pattern from
itself. Capture `$!` when you start something and signal that PID.

**The real `main()` can be clicked headless.** Replace `QApplication.exec_`
with a function that starts a QTimer and then calls the real one. The timer
finds the widget through `app.topLevelWidgets()`, clicks the real button, and
saves `window().grab()` to a PNG. That drove `station_app.main()` against a
live mock stack, through the same wiring the desktop icon uses, which no unit
test reaches. `exec_` is static, so call the saved original with no
arguments; passing the app gives:

```
TypeError: exec_(): too many arguments
```

**Measure the case the user will hit, not the easy one.** "The twin is gone
within a second of one SIGINT" was measured with nothing watching its
cameras. The user's first real flips were with six views watched, and the
twin's log (`/tmp/arm_station_twin.log`) showed three problems:
- `gzserver` ignoring SIGINT for 5 s
- the follower dying with a KeyboardInterrupt traceback in its cleanup
- the bridge segfaulting

Two causes:
- **Signalling the whole group gave every child SIGINT twice**, once from
  the station and once from the launch. Signal the launch alone.
- **gzserver hangs on exit while cameras are rendering, some of the time.**
  It hung in 2 of 5 watched stops, once for 15 s through SIGINT and SIGTERM.
  The station now SIGKILLs the group 6 s after asking.

The bridge's -11 on exit happens on every stop, watched or not. That line
is noise, not the fault:

```
[ERROR] [bridge_node-4]: process has died [pid 63959, exit code -11, cmd '/opt/ros/jazzy/lib/ros_gz_bridge/bridge_node --ros-args --log-level info --ros-args -r __node:=twin_camera_bridge -r __ns:=/ --params-file /tmp/launch_params_28vb9lwc'].
```

Read the station's own logs after the user has
used a feature. They record what was actually done, which no test did.

**One clean run is an anecdote, when the failure is intermittent.** The first
stop measured after the fix took 0.5 s, which would have closed the question.
Four more took 0.5, 6.2, 0.5 and 0.5 s: gzserver hangs on exit only some of
the time. Repeat any timing whose failure depends on a race, at least five
times, before writing it down as the answer.

**A process group can look alive with nothing in it but a zombie.**
`os.killpg(pgid, 0)` succeeds while the group's leader is exited but not yet
reaped, so "is anything left?" says yes after everything has died. It showed
up as `group gone after 15.0s, alive=True`, even though the group had been
SIGKILLed at 10 s; `ps` found nothing once the script holding the zombie had
exited. The parent has to `poll()` the leader. `SimTwin.reap` now keeps tracking a group
after SIGKILL until that poll has happened.

**Kill a spike by the process group you started it in, not by a pattern.**
`ps ... | awk '/pattern/ && !/awk/'` worked, but it only avoided matching
this shell because the shell's own command line happened to contain "awk".
It is the `pkill -f` trap in another form. When a spike starts under
`setsid`, its PID is its process-group ID, so record it at start (have the
spike write `os.getpgid(0)` to a file) and `kill -INT -- -<pgid>` that.

**When the user's app dies at the same moment as your kill, prove whose it
was.** On 2026-09-30 the desktop icon's station exited at 12:33:33, the same
second a spike was torn down. Three checks settled it without guessing:
- `date -d @<epoch>` on the last line of each `/tmp/arm_station_*.log`, to
  get the exact second
- the kill's pattern rerun with `print` in place of `kill`, to see what it
  can match
- `journalctl --user --since ... --until ...`: the icon's terminal is a
  `vte-spawn-*.scope`, and it ends when the station exits

Only the timing was damning, and the match could not have reached the
station. Say that to the user as it is: likely theirs, not proven.

**A shortened line on your screen is not a shortened error.** Twice this
session a line was pasted into these docs as it appeared, truncated:
- pytest's `short test summary info` cuts `ERROR` lines to the terminal's
  width
- one of these commands was piped through `cut -c1-110`, and the doc then
  said the log itself had cut the line short

Before pasting, get the line from the file with nothing in the pipe that can
shorten it, and check its length with `wc -c`. The one-line rule at the top
of `CLAUDE.md` only helps if the line is whole.

**When the choice is visual, render the options.** "Raise the overhead
camera" had a hidden constraint: 2 cm of room under the ceiling. The choice
was 2 cm inside, or above a ceiling it would have to see through. The twin
made that a four-picture comparison (0.42, 0.44, 0.55, 0.65 m) in a few
minutes, and the pictures showed what no description would have: 2 cm changes
nothing, and the translucent ceiling hardly shows. This is the same lesson as
"ask what the operator will see", with the answer rendered rather than
described.

**Counted, not recalled: again.** The roadmap first said `test_twin_process.py`
had 18 tests. `pytest --collect-only` said 16.

**Stuck on the loading screen? Read the stack's log before anything else.**
The splash stays up until `station_supervisor` sees `joint_state_broadcaster`
and `arm_trajectory_controller` active. So a stack that never started looks
exactly like a slow one, and the GUI itself is fine. The desktop icon's logs
are in `/tmp` (or `$TMPDIR`):

```bash
cat /tmp/arm_station_stack.log            # did the launch abort? (it did, 2026-09-30)
tail /tmp/arm_station_supervisor.log      # "Stack NOT ready - splash held" and never READY
```

That took two commands on 2026-09-30. The cause was the new-node trap
further down this section.

**Two sessions can be editing this working tree at once.** On 2026-09-30 a
second Claude session was adding the joint picker in the same `~/arm_ws`
while this one built the simulation views. The first sign was `git status`
listing nine files this session had never opened. Three things follow:

- Run `git status` before committing, and again before building. A file you
  did not touch is someone else's work in progress, not noise.
- `colcon build --packages-select arm_station` installs everything in
  `src/arm_station`, the other session's half-finished edits included, and
  the desktop icon then runs it. Say so before building a shared package.
- Commit only your own hunks (`git add -p`), and never the other side's
  files. Both sessions editing `bridge.py` and `station_app.py` is normal;
  sweeping the other's lines into your commit is the mistake.

A message from the other session is how this was sorted out. Neither side
reverted or rebuilt the other's work without asking.

**Two test files with one name, in two packages, break a combined pytest run.**
Neither package's tests have an `__init__.py`, so pytest imports both as the
top-level module `test_twin`, and collection stops before a single test runs:

```
E   _pytest.pathlib.ImportPathMismatchError: ('test_twin', '/home/orbitalreach/arm_ws/src/arm_gazebo/test/test_twin.py', PosixPath('/home/orbitalreach/arm_ws/src/arm_station/test/test_twin.py'))
```

(The summary line at the bottom, `ERROR  - _pytest.pathlib.ImportPathMismatchError: ('test_twin', ...`,
is cut short. The full line above is from a reproduction, with this repo's
paths filled in.)

`colcon test` runs each package alone, so it never sees this; running
`src/*/test` together in one pytest run does. Give test files names unique
across the workspace. The station's is `test_twin_process.py` for this
reason.

**Ask what the operator will see and do, not which mechanism to build.** The
first version of the simulation views asked: only while the Gazebo sim runs,
or also on the real arm? The user picked the first, sensibly: it was
recommended, and "Gazebo" is what the feature is made of. What the option
never said was its consequence: *the desktop icon runs no Gazebo, so the
switch will not appear there, and you will need a terminal to see it*. The
user's requirement was the desktop icon and no terminal, so a whole round was
built, tested and documented for the wrong goal. When the choices are
technical, write each option as what it looks like from the operator's chair,
especially the case where it does nothing. This is the same lesson as
"a parked decision's recorded reason may not be the operator's", from the
other direction.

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

### A launch file is live the moment it is saved; a new node is not (2026-09-30)

Adding `joint_highlight` to `robot.launch.xml` stopped the user's desktop-icon
station at its loading screen. The whole stack aborted at start:

```
[ERROR] [launch]: Caught exception in launch (see debug for traceback): executable 'joint_highlight' not found on the libexec directory '/home/orbitalreach/arm_ws/install/arm_teleop/lib/arm_teleop'
```

`arm_bringup` is symlink-installed, so the edited launch file went live when it
was saved. A new `console_scripts` entry point in `arm_teleop` exists only after
`colcon build --packages-select arm_teleop`. **Build the package that owns a new
node before you save the launch file that starts it**, on any machine where
someone might press the icon. The reverse also catches people out: `arm_station`
is a plain copy under `install/`, not a symlink, so GUI edits reach the icon only
after `colcon build --packages-select arm_station`. Tests run from
`src/arm_station` import the source tree, so they cannot tell you this.

**Since 2026-11-30 the icon does this build itself (D-081).** At its start,
`run_station.sh` builds the whole workspace when anything under `src/` has
changed since its last build, so a merge that adds a node, a file or a
package is installed before the stack starts. Everything else that sources
`install/` (`run_robot.sh`, `run_sim.sh`, a scratch launch, the Power
Switches icon) still needs the build by hand, in the order this section
gives. "Why a new feature stopped the icon", near the end of this section,
has the whole story. (`arm_station` is no longer a copy either: see the
SCREEN MODE lessons, 2026-11-22.)

**Re-hit 2026-10-13, through a xacro include.** `arm_description` is
symlink-installed too, so adding an include of a NEW file to
`arm.urdf.xacro` (the magnet's macro, D-037) went live the moment it was
saved, while the new file reached `install/` only with
`colcon build --packages-select arm_description`. For about a minute every
expansion of the description - every station launch, every tool change -
would have failed with:

```
xacro.XacroException: No such file or directory: /home/orbitalreach/arm_ws/install/arm_description/share/arm_description/urdf/magnet_mounts/adafruit_3872_macro.xacro [Errno 2] No such file or directory: '/home/orbitalreach/arm_ws/install/arm_description/share/arm_description/urdf/magnet_mounts/adafruit_3872_macro.xacro'
```

The session's own expansion check hit it, because `$(find arm_description)`
resolves to `install/`. Same rule, one step earlier: write the new file and
build, THEN save the file that includes it.

**The same line, another cause (2026-11-02).** A program that is installed
but not executable gives the same error:

```
[ERROR] [launch]: Caught exception in launch (see debug for traceback): executable 'twin_scene.py' not found on the libexec directory '/home/orbitalreach/arm_ws/install/arm_gazebo/lib/arm_gazebo'
```

`7039ad9` dropped `twin_scene.py`'s x bit (a write by rename), and the file
under `install/` is a symlink into `src/`, so building again would not have
fixed it. `ls -lL` on the path in the error tells the two apart: missing,
build the package; there without `x`, put the bit back and find what took
it. `flashlight.md` s9 has what it cost: the station retried the twin every
5 s, and the operator reported the GUI lagging.

### "had stderr output" is not a failed build (2026-09-30)

Every `colcon build` that includes `arm_station` ends with this line, which
reads like a failure:

```
1 package had stderr output: arm_station
```

It is setuptools complaining that `arm_station.missions_seed.first_flight` and
the other seed folders are "absent from the `packages` configuration". They are
data, not code, and `test_packaging.py` already proves that they ship. What
matters is the `Summary:` line: `N packages finished` and no `failed`. Or read
the exit codes directly:

```bash
grep -oE "JobEnded: \{[^}]*\}" log/latest_build/events.log    # every rc should be 0
```

On 2026-09-30 this was taken for a failed build. The build had worked, and
the GUI change it was supposed to install was already there.

### Your shell and the icon can import different copies of a package (2026-09-30)

Symptom: a change shows in every check run from an agent's or developer's
shell, and does not show on the station, or in any run launched under
`env -i`. Nothing errors. Here it was the control-frame triad: three rebuilt
sizes produced three identical screenshots.

Cause: when a package moves from `--symlink-install` to a plain
`colcon build`, the old symlinked `build/<pkg>` stays on `PYTHONPATH` in every
shell that sourced the workspace **before** the change, ahead of the new
copy under `install/`. That shell imports the source tree. A fresh
environment, which is what the desktop icon and `env -i` get, imports the
installed copy, so it runs whatever was last *built*. Check which one runs:

```bash
env -i HOME="$HOME" PATH=/usr/bin:/bin bash -c 'source /opt/ros/jazzy/setup.bash && source ~/arm_ws/install/setup.bash && python3 -c "import arm_teleop.control_frame as c; print(c.__file__)"'
```

A path under `install/` means the icon needs a rebuild before it shows a
source change. For a screenshot of unbuilt code, launch with
`export PYTHONPATH=$HOME/arm_ws/src/<pkg>:$PYTHONPATH`, and say that you did.

**Rebuild in the mode you found it in.** On 2026-10-13 `arm_teleop` and
`arm_station` were copies; a `colcon build --symlink-install` to pick up a
change turned both into symlinks (`install/<pkg>/lib/python3.12/site-packages`
then holds only `<pkg>.egg-link`), which puts every saved edit - another
session's half-finished one included - straight into the desktop icon. Look
first: a directory named after the package there is a copy, an `.egg-link`
is a symlink build. Both were rebuilt as copies the same day.

**A text marker's spaces are hundreds of pixels wide in this RViz**
(2026-10-13, the OptiPlex). The triad's label `HEAD   gripper   ENCLOSURE OFF`
shows only `gripper`; a probe marker `lower UPPER Mixed 123` showed only
`UPPER` and `Mixed`, about 530 px apart in a 1168 px view, with the outer
words off screen. So a missing word in RViz text is not missing from the
message: `ros2 topic echo` the marker before chasing it. Not investigated
further, and not fixed.

**Cause and fix, 2026-11-11: set `scale.x` on every text marker.** The user
saw it as "random words floating around in the 3d view": in an `xwd` of the
station's ARM VIEW, `tag 501` showed as `tag` alone, far left of its box,
and `HEAD   gripper` as `gripper`, far right of the arm. In rviz 14.1.23's
source (the installed version: `text_view_facing_marker.cpp` and
`movable_text.cpp` at that tag on GitHub, and the installed
`movable_text.hpp`), `TextViewFacingMarker` builds its `MovableText` from
the text alone, so at the header's default letter height of 1.0,
and the constructor fixes the space width then: `getGlyphAspectRatio('A') *
char_height_ * effective_char_height_factor`. `setCharacterHeight(scale.z)`
leaves it alone. Only `scale.x`, when it is not 0, sets it
(`setSpaceWidth`), and every label here left it at 0. A newline is not
affected: its line advance uses the current height, plus a fixed 0.01 m.
`object_markers.py` (labels and PATH's waypoint numbers), `control_frame.py`
and `joint_edit_markers.py` now set `scale.x` to 0.4 of the letter height.
That share was chosen by eye: a probe drew `tag 501 red block` at 0, 0.25,
0.4 and 0.6 for 3 s in the operator's ARM VIEW (642x281 px). At 0 it showed
`red` alone, off to the right; the other three drew whole lines. Any new
text marker needs `scale.x` too. The 2026-10-13 note above sat a month
unexplained, and two reads of RViz's source on GitHub answered it.

### A URDF cannot be passed as `-p` on the command line

```
rclpy._rclpy_pybind11.RCLError: failed to initialize rcl: Couldn't parse parameter override rule: '-p robot_description:=<?xml version="1.0" ?>
```

rcl's `-p` parser gives up on the XML. To run a node that needs
`robot_description` outside a launch file, write it to a params file,
`{node_name: {ros__parameters: {robot_description: <xml>}}}`, and pass
`--params-file`. A launch file's `<param>` already does exactly that.

Re-hit 2026-10-13 with the C++ `robot_state_publisher`, which says it
differently: it exits printing the URDF itself, and the log's last line ends

```
at ./src/rcl/arguments.c:352
```

Same cause, same fix.

### Lessons from the controls session (2026-09-30)

This session added the joint buttons, the joint colouring, the camera-relative
HEAD controls and the per-mode triad. The fixes are recorded in
`station-roadmap.md`. These are about how the checking went wrong, because each
mistake is easy to repeat.

**A request that seems ignored: read the node's log before you retry it.** A
mode request from the real `StationBridge` "did nothing", so it was retried ten
times. The node had died on the first one:

```
TypeError: 'NoneType' object is not iterable
```

That was `_set_mode` -> `_reseed_target` -> `_fk(self.q_cmd)` before the first
`/joint_states`. Retrying a request to a dead node looks exactly like a slow
discovery. `grep -E "Traceback|process has died" <launch log>` takes a second,
and it would have found the bug ten minutes earlier.

**Send every request to a node that has not been seeded yet.** Every
`set_*` test ran against an arm that had already had joint states, so none of
them could see the startup window. The station opens that window by drawing its
panel on the latched `/arm_teleop/mode`, which exists before any joint state.
`test_set_topics.py` now sends every set topic and every `/joy` button to an
unseeded node. Do the same for any new request topic.

**When a report contradicts a test, read the test.** Left and right were
reported backwards on the sticks, and
`test_a_stick_sends_on_the_axes_its_scheme_names` asserted the backwards sign.
The suite was green because it pinned the bug. A test that restates what the
code does holds nothing up. `test_the_convention_is_the_keyboards` reads the
keyboard's real key map instead.

**Check a deliberate break actually happened before trusting its result.** A
bash loop that swapped a line through nested quoting silently swapped nothing.
The tests stayed green, which read as "the lock test does not catch this".
Rerun with the swap confirmed (`grep -c` the new text first), the test failed
exactly as it should. It is the same rule as `CLAUDE.md`'s rename section:
count before and after, or a check that did nothing looks like a check that
passed.

**Do not judge "nothing changed" by eye.** Three triad sizes gave screenshots
that looked identical, and that was reported as fact before it was measured.
What settled it was publishing an unmistakable marker on the same topic: a
0.5 m triad labelled `TEST LABEL`. It appeared at once, so RViz was drawing the
topic, and the fault had to be in which code was publishing. That led to "Your
shell and the icon can import different copies" above. To prove a display is
showing *your* data, send it something you could not mistake for anything else.

**Measure motion against an independent source, not the node's own maths.**
The camera-relative checks read the camera's axes from TF, which
`robot_state_publisher` broadcasts, and the unit tests solve a separate KDL
chain out to `wrist_optical_frame`. Comparing the node's `move_basis` with the
node's `move_basis` would have agreed whatever the signs were.

**Keep live motion checks off the walls.** The first camera-relative run drove
the arm into the enclosure, and the next push inherited the leftover motion, so
"up" measured as "right". The launch log said so:

```
holding: wrist_camera_link would go 1.00 mm through the -y wall
```

Use short pushes, let each one settle, pair every direction with its opposite,
and `grep -c holding` the log before believing a direction.

**`KeyboardInterrupt` tracebacks after `user interrupted with ctrl-c (SIGINT)`
were our own teardown.** `os.killpg(..., SIGINT)` on a `ros2 launch` group
signals every node twice. That is the cause "Lessons from the simulation views"
above already names. Check the tracebacks come after that launch line before
reading anything into them.

### The linters disagree with each other, and where you run pytest decides who wins (2026-09-30)

Adding one script and one test file to `arm_teleop` cost four rounds of
chasing lint, for two reasons that are both about the harness rather than the
code.

**Running pytest from the workspace root makes the ament linters fail no
matter what you wrote.** `test_pep257.py` calls `main(argv=['.', 'test'])` and
`test_flake8.py` calls `main_with_errors(argv=[])`, both relative to the
current directory. From `~/arm_ws` that walks `build/`, `install/` and every
package at once:

```
E       AssertionError: Found 485 code style errors / warnings:
./build/arm_station/build/lib/arm_station/cameras/registry.py:93:5: A003 class attribute "id" is shadowing a python builtin
```

661 pep257 errors and 485 flake8 errors, almost all of them in `build/`, which
is gitignored and not yours. **Proven pre-existing** by moving the new files
out and re-running: `rc = 1` either way. So a root-run `pytest src/` is fine
for the real tests and worthless for the two linter tests. Run them the way
`colcon test` does, from the package directory:

```bash
cd src/arm_teleop && python3 -m pytest test/ -q     # 380 passed
```

That is also why the count moves: from the root you get ~1248 tests across
every package, from `arm_teleop` you get 380.

**`flake8`'s docstring plugin and `ament_pep257` want opposite styles, and
`ament_pep257` is the one that gates.** Running `python3 -m flake8` by hand
gives:

```
D205 1 blank line required between summary line and description
```

which pushes you towards `"""Summary on the first line.` — and then
`ament_pep257` rejects exactly that:

```
./src/arm_teleop/test/test_mycobot_probe.py:1 at module level: D213: Multi-line docstring summary should start at the second line
```

D212 and D213 are mutually exclusive by construction, and this repo's
convention is **D213**: a multi-line docstring opens with `"""` alone and the
summary starts on the next line. A *single*-line docstring still goes on one
line, so both styles appear in the same file and a regex that "fixes" them all
breaks half of them — that happened here too.

Check against the tool that gates, not against a hand-rolled flake8:

```bash
python3 -c "from ament_pep257.main import main; print(main(argv=['path/to/file.py']))"
```

`rc = 0` and `No problems found` is the answer. Note `scripts/` is outside
every package, so nothing gates it — `demo_control_panel.py` and
`twin_description.py` both trip D213 today and always have.

### The per-machine env file reaches into pytest, and it reached the robot (2026-09-30)

**`~/.config/arm_station/ros.env` is deliberately not in the repo, and
`station_env.sh` exports it into every shell on this host — including the shell
that runs the tests.** That is the point of the file. It is also a standing
hazard for any test that falls back to `os.environ`, and it has now cost
something real twice over in one afternoon.

**The first face: a unit test opened a socket to the arm.** Within minutes of
`scripts/mycobot_move.py` being taught to read `MYCOBOT_HOST` the way
`mycobot_probe.py` always had, this test stopped testing what it names:

```
FAILED src/arm_teleop/test/test_mycobot_move.py::test_no_arm_here_is_a_message_not_a_traceback
```

It builds an `Args` with a nonexistent serial device and expects `connect()` to
refuse. With `MYCOBOT_HOST=192.168.0.184` in the environment, `connect()`
correctly preferred the relay and tried to reach the physical arm on the bench.
Nothing moved, because `connect()` only connects. **It failed, and failing is
the only reason anyone noticed — had the relay been running it would have
passed, for the wrong reason, and a unit test would have gone on quietly
talking to a robot.**

**The second face is worse and was invisible: the suite was on the live ROS
graph.** The same file carries `ROS_DOMAIN_ID=16`, and the station runs
`ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET`. Several `arm_teleop` tests construct
real `rclpy` nodes. So the test suite had been joining the graph the trailer's
control stack sits on, and as of 2026-09-30 a physical arm sits on it too.
Nothing had broken, which is exactly why it went unnoticed — there is no
failing test for "quietly participating in production".

`arm_station` had already solved this for itself and the solution was sitting
in the tree the whole time, in `test_station_signals.py`:

```python
ISOLATED_ROS = {'ROS_DOMAIN_ID': '97', 'ROS_AUTOMATIC_DISCOVERY_RANGE': 'LOCALHOST'}
```

`arm_teleop` simply never got it. Both faces are now closed by one
`src/arm_teleop/test/conftest.py`.

**Two mechanics worth copying, because each was necessary:**

- **The arm address is cleared per test, by an autouse fixture.** A test that
  wants an address sets it explicitly, and the right value is `192.0.2.1` from
  RFC 5737's unroutable block, so that a bug cannot reach anything real.
  `test_mycobot_probe.py` already did this — those tests were written against
  the environment and were never exposed.
- **The ROS domain is set at conftest import, not in a fixture.**
  `ROS_DOMAIN_ID` is read when the DDS participant is created, which can happen
  while a test module is still importing, so a per-test fixture can run too
  late. This is the same reason `arm_station`'s conftest sets
  `QT_QPA_PLATFORM` at module level rather than in a fixture.

**The general rule: a fallback to `os.environ` is a fallback to whatever this
machine is configured to talk to.** On a developer laptop that is harmless. On
the station host it is the live robot. Any script in this repo that reads
configuration from the environment needs its tests to strip that configuration
explicitly, and the test for the guard has to be paired with a negative control
— assert the isolated value, then delete the guard once and watch the assertion
fail. Without that control, an assertion that the domain is 97 would also pass
on a machine that happened to be on 97 already, and would be proving nothing.

**Re-checked 2026-10-12: `arm_station` had NOT solved it for itself.** The
sentence above is true of `test_station_signals.py` only, which isolates the
subprocesses it starts. `arm_station`'s own `test/conftest.py` sets
`QT_QPA_PLATFORM` and nothing else, so every in-process `rclpy` test runs on
the shell's graph. On the station host that is `ROS_DOMAIN_ID=16` with
`ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET`, and
`test_bridge.py::test_the_panel_reaches_the_arm_on_joy` publishes a `/joy`
with axis 0 at 0.5 and button 6 held until its own listener hears it. With the
real-arm stack up, running the station's tests would put that on the arm's
input. Found while adding SHUT DOWN's request test, which uses a private
domain of its own (`test_station_shutdown.py`, `private_ros`). Nothing was
running that afternoon (`ps`: no teleop, no stack), so nothing moved.
**Not fixed yet**: the fix is `arm_teleop`'s conftest pattern above, the
domain set at import.
Run again 2026-10-13 (the gripper session) without a `ps` first:
`test_joint_picker.py`, `test_rest_pose.py` and `test_station_launcher.py`.
None of those publishes `/joy`, and nothing was running, so nothing could
move - by luck, not by a check. Still not fixed.
Run again 2026-10-14 (the magnet session), the whole suite (1623 passed),
but isolated in the environment of the shell that ran pytest rather than by
any conftest: `ROS_DOMAIN_ID=97`, `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`,
and `FASTRTPS_DEFAULT_PROFILES_FILE` unset, with VS Code's snap variables
removed. That works for any package and needs nothing in the tree; it is
not a fix, because the next session has to remember it. Still not fixed.
Run again 2026-10-20 (the D-043 session), the whole suite isolated the same
way on domain 113: 1739 passed in 88 s. Still not fixed.
Run again 2026-10-20 (the D-044 session), the whole suite (1747 passed),
isolated the same way, after a `ps -C python3` that said nothing was
running. The operator's station WAS running, on the real arm: no ROS node
is named `python3` ("Lessons from SET HOME and ARM POSES", below). Only the
isolation kept the tests' `/joy` off the arm. Still not fixed.
Run again 2026-11-05 (the D-060 session): `test_panel.py` and
`test_station_launcher.py` on the shell's graph (domain 16, SUBNET) while
the operator's station was open, then checked: neither starts a node on it
(`test_panel.py`'s one node test sets domain 87 itself). Luck again, caught
after, not before. The whole suite then isolated on domain 113: 2548
passed in 106 s. Still not fixed.
Run again 2026-11-11 (the contact-stop session), the whole suite with
`ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST` and the Fast DDS profile unset,
but on the shell's `ROS_DOMAIN_ID=16`, and with no `ps` first: two of the
2026-10-14 recipe's three parts. It ran from 11:18:39 to 11:20:49 while
the real arm was being flown on domain 16. The `/joy` test holds HALT,
and teleop logged no HALTED in that time, so its `/joy` did not reach
teleop; why not was not measured. Still not fixed ("Lessons from the
contact-stop switch", below).

### Two kills that miss a ROS node without saying so (2026-10-01)

**`ros2 run` does not pass SIGTERM on.** It is a wrapper around the node's own
process, installs no signal handler, and relies on the child receiving the same
signal - "the subprocess will also receive the signal", in
`ros2run/api/__init__.py`. That holds for Ctrl-C in a terminal, which signals
the whole foreground process group. It does not hold for `kill <pid>` aimed at
the wrapper: the wrapper dies, and the node is reparented to `systemd --user`
and keeps running. On 2026-10-01 that left a `mycobot_bridge` holding the arm's
single-client relay while nine relaunches failed behind it
(`docs/mycobot-teleop-investigation.md`). Signal the node's own PID -
`pgrep -P <ros2-run-pid>`, or start the entry point directly from
`install/<pkg>/lib/<pkg>/` so that `$!` is the node.

**In the assistant's shell, `grep` is ugrep, and it never matches a file with a
NUL byte in it.** Claude Code's Bash tool defines `grep` as a shell function,
from its shell snapshot, that runs a bundled ugrep with `-I` and
`--ignore-files`. `-I` treats any input containing a NUL byte as binary and
skips it, so this returns 1 although the string is there:

```
grep -q mycobot_bridge /proc/45439/cmdline; echo $?   # prints 1
```

`/proc/<pid>/cmdline` and `/proc/<pid>/environ` are NUL-separated, so every
check built on them that way silently fails. A kill guard written like that
refused to send - failing safe, but it would have failed safe forever. Use
`tr '\0' ' ' < /proc/<pid>/cmdline | grep ...`, or `grep -a`, or
`/usr/bin/grep`. **`--ignore-files` also makes `grep -r` skip everything
`.gitignore` names**: from the workspace root it finds nothing under `install/`
or `build/`, while naming `install/` explicitly does search it. Measured
2026-10-01: ugrep 7.8.4 returned 1 on a plain file holding `a\0bash\0`, GNU
grep 3.11 at `/usr/bin/grep` returned 0, and a recursive search from the root
for a string only in `install/` found 0 files against GNU grep's 2. Scripts run
as their own process get GNU grep and are not affected; this is the assistant's
interactive shell only. `type grep` shows which one you have.

**And under `-q`, its `-v` exits 1 whenever any line matches** (measured
2026-11-22, ugrep 7.8.4), so a gate on its exit status never stops:

```
printf 'lite/x\nsrc/y\n' | grep -qv '^lite/'; echo $?   # prints 1; GNU grep prints 0
```

`-v` with its output sent to `/dev/null` does the same; into a file it is
right. A gate on grep's exit status uses `command grep`. What it let
through, and the table: "Lessons from the gripper's busy lights" below.

### Lessons from SHUT DOWN and the icon's power-on (2026-10-12)

**Run the unbroken copy first, and name what caught each mutation.** The
negative controls for D-025 and D-026 copied `src/arm_station` to a scratch
folder, symlinked every sibling package in `src/` beside it, broke one rule,
and ran pytest there. Two checks make the result mean something. The control
run, with nothing broken: it first came out `1 failed, 173 passed`, because
`arm_hardware` was not beside the copy; with every sibling linked, 174 passed.
And the names of the failing tests under each mutation (`-rf`), checked
against the rule broken. All 14 real catches were by the tests written for
them.

```bash
S=$(mktemp -d) && cp -r src/arm_station "$S"/arm_station      # from ~/arm_ws
for p in src/*; do [ "$(basename "$p")" = arm_station ] || ln -s "$PWD/$p" "$S"/; done
cd "$S"/arm_station && python3 -c "import arm_station; print(arm_station.__file__)"   # the copy
python3 -m pytest -q -p no:cacheprovider -rf test/...          # unbroken: must pass
```

**A broken copy can pass on a stale `.pyc` (2026-10-13).** A mutation that
keeps the file the same size (`d[6]` to `d[7]` in
`scripts/mycobot_bus_decode.py`), made in the same second as the unbroken
run, is invisible to Python. The `.pyc` that the control run wrote matches on
size and on modification time, which it stores to the whole second. So the
"broken" copy ran the unbroken code and passed all 10 tests.
`-p no:cacheprovider` turns off pytest's cache, not Python's. Delete
`__pycache__` in the copy before each broken run, and run `python3 -B` so it
is not written again. The same mutation then failed the 3 tests that read
that byte.

**`git stash` is not a negative control.** Re-hit of the 2026-10-11 lesson
above, the same day it was in use: to undo one reordering in `shell.py` for a
control, `git stash push -- shell.py` was run, and it reverted every
uncommitted change in that file, not the one line. `git stash pop` straight
away put it back, and nothing was lost. Break the copy, never the tree.

**A missed mutation is a test gap or a false claim, and here it was the
claim.** Feeding the SHUT DOWN run before or after the shell drops repeated
reports changes nothing observable, so no test could catch it; the docstring
saying repeats mattered was what was wrong. Read the claim before writing a
test for it.

**A Yes/No box runs the event loop.** `QMessageBox.question` is modal and
spins Qt's loop while it is up, so ROS reports keep arriving: anything checked
before the box can be false after it. SHUT DOWN checked that no power node was
busy, asked, then showed its page and started; a report landing during the box
would have left both windows on a page with no run and no buttons. Found
reading the diff; `test_a_node_busy_by_the_time_yes_is_pressed_starts_nothing`
now holds it. Check again after the answer.

**The real `station_app` can be driven end to end with no hardware.** Fake
`arm_power` and `camera_pi_power` nodes that speak the real topics with the
real QoS (import `LATCHED` and `REQUEST` from the node modules), on
`ROS_DOMAIN_ID=97` with `LOCALHOST` and no `FASTRTPS_DEFAULT_PROFILES_FILE`.
Patch only the confirmation (a modal box cannot be clicked headless). Two
traps in the harness:
- **A `QTimer` made before `main()` creates the `QApplication` never fires.**
  Schedule the press from a patched `ShellController.show_all` instead.
- **Stop the fakes by the PID from `$!`**, never by pattern (CLAUDE.md).

It measured what the unit tests cannot: the PARK press went out 10 and 30 ms
after PARKING (under one 50 ms `/joy` tick), and the cameras were asked in the
same millisecond as the arm's OFF. The scripts were session scratch, not
committed.

**The station's logs hold the last launch only.** `run_station.sh` writes each
node's log with `>`, so every click of the icon empties them. At 09:45 and
10:08 the camera Pi's plug read OFF at launch, and nothing on disk said what
had switched it off; an earlier SHUT DOWN is the likely answer, not a recorded
one. Copy `$TMPDIR/arm_station_*.log` before reopening the icon if the last
session matters.

**A busy label that names one sequence misled the operator.** The camera
button said RESTARTING... for every busy state, and the station's new wake
(plug on as it opens) shares those states. The operator read it as a restart.
When several sequences share states, the button says PLEASE WAIT... and the
line under it says which.

**Screen words carry no decision ids.** "(D-026)" went into the SHUT DOWN
confirmation's text and was caught on re-read. Ids go in the comment above.

### A PyKDL solver built on a temporary chain reads freed memory (2026-10-12)

`kdl.ChainFkSolverPos_recursive(build_chain(...)[0])` keeps a reference to the
chain that Python does not count, so the chain can be freed while the solver
still uses it. Nothing raises. Writing the gripper-park clearance test, one
FK came back as:

```
fk.JntToCart(q, f, seg) returned -4 and a zero frame at exactly HOME; 1e-6 rad away it returned plausible numbers
```

The test said the gripper touched the table at HOME (-0.02 mm) when it is 81 mm
up. **Bind the chain to a name that lives as long as the solver**, and assert
`JntToCart(...) >= 0`: a "plausible" number from freed memory is the dangerous
case, and only the return code says so. Scratch scripts that kept their chains
in a dict were fine, which is why the two disagreed.

It can also abort outright. A scratch script on 2026-10-13 built its chain
inside a function that kept only the solver, and the process died with:

```
python3: /usr/include/eigen3/Eigen/src/Core/DenseCoeffsBase.h:181: Eigen::DenseCoeffsBase<Derived, 0>::CoeffReturnType Eigen::DenseCoeffsBase<Derived, 0>::operator()(Eigen::Index) const [with Derived = Eigen::Matrix<double, -1, 1>; CoeffReturnType = const double&; Eigen::Index = long int]: Assertion `index >= 0 && index < size()' failed.
```

**Re-hit 2026-10-15 with a third symptom, and no error at all:** IK. A
pytest fixture built `ChainIkSolverPos_LMA` and returned a closure that kept
the solvers but not the chain, and every target came back unreachable:

```
reach(0.19, 0.06, 0.05) -> False, a point a scratch sweep with the same IK and seeds reached
```

The scratch sweep kept its chain at module level. Diagnosed again from
scratch, because this entry was not searched for: the fix
(`reachable.chain = chain`) is the one above. A reach check that says no is
as untrustworthy as one that says yes until a control has been run through
it: here, a 5-high tower and a far corner had to come back False, and the
real targets True.

**And a negative control earned its keep the same day:** breaking teleop to
fall back to the bare park pose with a gripper fitted was MISSED by the new
"no pose, no PARK" test. It ran 50 ticks and asserted the bare pose was never
reached - too few ticks for the HOME leg to finish, so it passed vacuously.
Rewritten to assert PARK never starts (mode stays CARTESIAN, nothing sent),
it catches it.

### Rehearsing the real-arm stack while the station is running (2026-10-12)

The gripper bridge was rehearsed against `scripts/fake_mycobot_relay.py` with
the real `ros2_control` plugin and controllers, while the operator's station
had the real arm up on domain 16. Every trap below was hit once:

- **Build into a scratch install, and prove the import.** `colcon build
  --packages-select arm_hardware --build-base $R/build --install-base
  $R/install` leaves `~/arm_ws/install` - which the live station and any stack
  `arm_power` starts read - alone. Source `$R/install/local_setup.bash` (the
  per-package path does not exist in that layout), then stop unless
  `python3 -c 'import arm_hardware.mycobot_bridge as m; print(m.__file__)'`
  prints the scratch path. The first run sourced the wrong file, silently
  used the installed OLD bridge, and "showed" a gripper that never moved.
- **Never call `arm_stack.sh`'s `start_stack` for a rehearsal.** It writes the
  stack PID files the live station's cleanup and `arm_power` rely on. Run
  `ros2 launch arm_bringup robot.launch.xml ...` directly, under `setsid`, and
  stop it by its process group.
- **The `ros2` CLI on a fresh private domain may see nothing:**

```
Could not determine the type for the passed topic
```

  `ros2 topic echo --once` printed that for topics that existed, and
  `ros2 topic pub` reached no subscriber, most likely through a CLI daemon
  left on domain 88 by the previous run. A small rclpy driver that WAITS for
  discovery (and for the gripper command to stop being NaN, i.e. for its
  controller to be active) worked first time. Stop the daemon at the end:
  `ros2 daemon stop`. **Again on 2026-10-23**, domain 87 with the profile
  unset and localhost discovery: `ros2 topic echo --once
  /station/panel/joy` said `does not appear to be published yet` and
  `Could not determine the type`, and `ros2 topic hz` showed nothing,
  while `panel_driver` was publishing 50 a second. A waiting rclpy
  listener counted 330 messages in 8 s. Found the same way without
  searching for it: grep the message first.
- **A process-group kill can miss a node.** After `kill -INT` and `kill -KILL`
  to the launch's group, `joint_highlight` was still running on domain 88. It
  was found by reading every `/proc/*/environ` for the private
  `ROS_DOMAIN_ID` (with that variable UNSET in the checking shell, or it
  finds its own helpers), and stopped by its PID.
- **`PYTHONPATH=$PWD` replaces the ROS path:**

```
ModuleNotFoundError: No module named 'ament_index_python'
```

  in a negative-control copy. Prefix it: `PYTHONPATH="$PWD:$PYTHONPATH"`.
- **A scratch helper that SETS what it claims to read.** A clearance helper
  built its model with a mount yaw argument and overwrote the joint's yaw;
  called with 0 it printed `[0.0, 0.0, 0.0]` while the installed model had
  0.785, and its numbers were for an unturned gripper. Print what the model
  contains before trusting a number from it.
- **The earlier session's logs are under `~/.ros/log`, not `/tmp`.** When
  `arm_power` swapped to mock, `/tmp/arm_station_stack.log` was overwritten
  with the mock stack; `~/.ros/log/<stamp>/launch.log` still had the real
  arm's bridge, and `gripper_teleop`'s lines were only in its per-node
  `~/.ros/log/python3_<pid>_<ms>.log` (find it by `grep -l gripper_teleop`
  over the files newer than the launch).

### A native dialog hides behind the station and freezes it (2026-10-12)

**Symptom:** the station stops responding to clicks right after a button that
opens a dialog (here the mission editor's lighting "Custom..." colour picker),
and no dialog is to be seen. The process is not hung: its main thread sits in
`poll_schedule_timeout` (`ps -L -o tid,stat,wchan:24 -p <pid>`), which is Qt
waiting inside a modal dialog's own event loop. Find the dialog with:

```
xwininfo -root -tree | grep -i "choose a"
```

It showed two windows: Qt's own, `"Choose a colour": ("station" "Arm Station")
100x30`, **unmapped**, and GNOME's native one, `"Choose a colour": ("python3"
"Python3")`, mapped but **behind the Operations window**. Its `WM_TRANSIENT_FOR`
was not the station's top-level window but an inner panel (628x332): the ARM
VIEW embeds RViz (D-018), which makes the station's panels native windows, and
the native dialog attached to the panel that asked. GNOME only keeps a dialog
in front of a real top-level window.

**Getting out of it:** Alt+Tab to "Choose a colour", then Cancel.

**The fix** (both pickers, the colour one and the editor's picture one): Qt's
own dialog, `DontUseNativeDialog`, on `parent.window()`. Both are readable
under `space.qss` (rendered headless). `test_lights_station.py` and
`test_mission_editor.py` pin it; against the old code both tests fail. **Any
new dialog: same two rules.** The picture picker had the same exposure since
D-018 and had not been tried since.

### Lessons from mission lighting (2026-10-12 and 13)

**`set -u` before sourcing ROS stops the script.** ROS's setup files read
variables that may be unset, so a test script that turned on `set -u` first
died on its first line of ROS:

```
/opt/ros/jazzy/setup.bash: line 8: AMENT_TRACE_SETUP_FILES: unbound variable
```

Source `/opt/ros/jazzy/setup.bash` and `install/setup.bash` first, then
`set -u`.
Re-hit 2026-11-02 by the lidar hand test's wrapper (`lidar.md` s14,
Lessons): nothing had started, and it was fixed from the message, not found
by a grep.

**A script kept outside `src/` imports the installed `arm_station`**, even
run from inside `src/arm_station`: Python puts the script's own folder first
on `sys.path`, not the current directory. A render script in a scratch folder
hit it with the CLAUDE.md trap row already written:

```
AttributeError: 'MissionEditor' object has no attribute 'set_light_strips'
```

What works: `sys.path.insert(0, '<ws>/src/arm_station')` at the top, then
`assert '/src/arm_station/' in arm_station.__file__` before anything else.

**Rendering caught a styled checkbox with no box.** The lighting editor's
checkboxes came out with nothing drawn when unticked: the trap
`QCheckBox#missionHidden`'s rules already document in `space.qss`, re-hit by
new widgets. Section 1's render-and-look found it before the user saw it.
New checkboxes need their own `::indicator` rules.

**A whole-suite hang may be another session's.** See CLAUDE.md, "Your test
run includes their half-finished files": it hung past ten minutes with a
peer's uncommitted PIN dialog in the tree, and passed in 38 s once that was
committed. Run under `timeout` with `-v` into a log, so a hang names its test.

### Lessons from the tool dropdown, the PIN and the busy plug (2026-10-12 and 13)

**`importlib.reload` in a test makes a new class, and a patch on the old one
is gone.** A first `test_pin.py` patched `PinDialog.exec_` to return at once,
then reloaded `pin_dialog` to undo conftest's stand-in for `require`. The
reload built a second `PinDialog` class with the real `exec_`, so `require`
opened a real modal dialog. Under `QT_QPA_PLATFORM=offscreen` nothing can
ever answer it: the run printed nothing until its own `timeout 600` ended
it. There is no error to grep for. Measured afterwards on a copy of that test
(2026-10-13): the same patch with no reload passed in 0.07 s; with the reload
it was still waiting when a 30 s `timeout` killed it, and `-v` had printed
its name with no result. The fix was to take the decision out of the dialog
(`pin_dialog.require_mode()`, "set a PIN or enter one") and test that, with no
dialog. **Never reload a module in a test; patch what the code under test
looks up.** This is very likely the whole-suite hang in the lighting lessons
just above and in CLAUDE.md: that test sat in the tree for part of the time
the PIN dialog was uncommitted, and the suite passed once it was gone. Their
run printed no test names, so that part is not proven.

**A test that starts a script hands it the session's environment, a third
time.** The face of "The per-machine env file reaches into pytest" above:
a new `test_station_launcher.py` helper ran `bash -c` to read `arm_stack.sh`'s
`tool_args` with no `env=`, and `ARM_END_EFFECTOR=flexible_gripper` from
ros.env came with it:

```
E         Left contains 2 more items, first extra item: 'end_effector:=flexible_gripper'
```

`test_a_screen_arm_told_nothing_keeps_its_defaults` failed, which is the only
reason it was seen. The file already had `BARE_ENV` for this; the new helper
did not use it. Every subprocess a test starts gets an explicit `env=`.

**Which `arm_station` the icon runs: compare, do not remember.** A session's
notes said the package was not rebuilt; another session had rebuilt it hours
earlier, so the PIN and the TOOL dropdown were already in the icon's copy.
One command names every file the install lacks:

```bash
diff -rq src/arm_station/arm_station install/arm_station/lib/python3.12/site-packages/arm_station | grep -v __pycache__
```

Empty means the icon runs the source tree's code. A rebuild installs what
is in `src/` at that moment, a peer's uncommitted files included, so run
`git status` first.

**A Matter plug can answer "busy" for over half a minute, and quick retries
cannot outlast it.** SHUT DOWN's three reads of the camera Pi's plug, under a
second apart, all failed with `CHIP Error 0x000000DB`, and it stopped safely.
`docs/remote-power.md` section 15 has the error line and the times; reads are
now tried 10, 20 and 40 s apart.

### Lessons from the starfield and the gripper frame (2026-10-13)

**A mock stack's HOME is not the station's HOME.** `robot.launch.xml` loads
`arm_hardware/config/mycobot_teleop.yaml`, which holds `home_positions`, only
for the real arm. A mock arm's HOME is the pose it starts in: the URDF's
initial positions, with the head tilted down but not vertical (forward
(0.555, -0.080, -0.828) on the mock stack that day). The station's is
`[0, -0.349, -0.873, -0.349, 0, 0]`, which points the head straight down.
`99e4e4d` made Point the head's frame "upright at HOME", checked it on a mock
stack, and told the user that at HOME nothing had changed. At the station's
HOME "upright" has no meaning (a vertical heading has no compass direction,
so the heading frame falls back on a held one), and blue sat 45 deg off the
gripper's faces. The user saw the offset; `01e017a` replaced the rule.
To check anything "at HOME" as the station sees it, run `cartesian_teleop`
from a params file with the station's `home_positions`, plus a fixed
`/joint_states` at that pose; `docs/station-roadmap.md`, "Point the head
rolls with the gripper", has the scene. And before deriving a frame from a
reference pose, check the pose is not singular for that frame.

**Find a scratch RViz by the title you gave it, not by its class.** With a
station already running, `xwininfo -root -tree | grep '"rviz2": ("rviz2"'`
picked the station's embedded arm view (590x281) instead of the scratch
window (1168x756). Start the scratch one with `-t <unique title>` and grep
for that title; the child render window is the `"rviz2"` line under it.

**A node's `.py` run straight from `src/` imports its siblings from
`install/`.** `python3 src/arm_teleop/arm_teleop/cartesian_teleop.py` puts the
package's own folder first on `sys.path`, not its parent, so `from arm_teleop
import control_frame` found the installed copy, which was older, and the
node died at start:

```
TypeError: gripper_camera() missing 2 required positional arguments: 'tip_frame' and 'yaw'
```

The same trap as the `arm_station` copy row in CLAUDE.md, from the other
end. Rebuild and run the installed executable, or put `src/<pkg>` on
`PYTHONPATH` and say so.

**A backgrounded pytest with a relative path ran nothing.** `cd
src/arm_teleop && ... python3 -m pytest -v test`, run in the background,
logged this and exited 4, and the summary said `exit 0`:

```
ERROR: file or directory not found: test
```

The same command with the absolute test path ran 658 tests. Cause not
established. Pass absolute paths to a background run, and read the log's
last line, not only the exit status of the wrapper.

### Lessons from Lunar Lander and the teacher call (2026-10-13)

**"I can't see the new feature" has three causes, and the third is the
common one.** After D-034 was installed, the operator saw no Lunar Lander
anywhere. Check them in this order:

1. Is the icon's copy current? Run the `diff -rq` from "Which `arm_station`
   the icon runs" just above. It was.
2. Was the running station started after the build? Compare the station's
   start time with the build's. **The installed `.py` files cannot tell
   you**: setuptools keeps each source file's own mtime. The installed
   `lander/app.py` read 11:05, from when it was edited, while the build ran
   at 11:28. The build's time is in the name of its log folder, and on the
   entry scripts it writes:

   ```bash
   readlink log/latest_build                       # that day: build_2026-10-13_11-28-06
   ls -l --time-style=+%H:%M:%S install/arm_station/lib/arm_station/   # 11:28:10
   ps -eo pid,lstart,args | /usr/bin/grep '[l]ib/arm_station/station$'  # 11:32:13
   ```

   The last prints nothing when no station is running, and does not match
   `station_supervisor`. `latest_build` is the newest build of any package,
   so check its log mentions `arm_station`.

   It was: started at 11:32, four minutes after the build.
3. **Is the feature off until someone switches it on?** PLAY LUNAR LANDER
   shows only on a mission whose editor ticks it, and every existing mission
   loads with it off. That was the whole answer. Whoever hands over an
   opt-in feature should open with how to switch it on.

**PyQt5 cannot fake a touch.** In PyQt5 here, `QTest` has no
`createTouchDevice` (checked with `dir(QTest)`), and `QTouchEvent.TouchPoint`
has no setters, so a test cannot build a two-finger `QTouchEvent`. Keep the
touch handler thin: turn the touch points into positions and pass them to a
plain method (`GameView.buttons_under`), then test that method. The touch
path itself waits for a real touch screen.

**`deleteLater` leaves the old widget on screen until the event loop runs.**
Rebuilding a `QGridLayout`'s rows with `takeAt(0).widget().deleteLater()`
drew the new rows over the old ones in an offscreen `grab()` straight after.
`setParent(None)` takes a widget off the page at once. But after it, the
layout item's `widget()` returns None, so a second call on the item fails:

```
AttributeError: 'NoneType' object has no attribute 'deleteLater'
```

Take the widget out of the item first: `cell = layout.takeAt(0).widget()`,
then `cell.setParent(None)` and `cell.deleteLater()`.

**`a && b && cmd & P=$!` backgrounds the whole list, not `cmd`.** A check of
the installed game ran `D=$(mktemp -d) && cd $D && source ... && ros2 run
arm_station lander > $D/out.log 2>&1 & P=$!`. `$!` was the PID of a subshell
running the whole list, and `D` was set only inside it. The check read the
log at `/out.log` and reported the subshell's death by SIGTERM as the
game's exit:

```
ugrep: warning: /out.log: No such file or directory
```

with `exit after SIGTERM: 143`. Nothing was wrong with the game, which a
correct run then showed. Make assignments, `cd` and `source` separate
statements, and put `&` on the one command whose PID you want. CLAUDE.md's
"signal the PID you captured at launch (`$!`)" assumes `$!` is that command.

### Lessons from sound and the rest pose (2026-10-13)

The sound traps themselves are in `docs/sound.md` section 5: GStreamer loaded
beside ROS aborting the first Fast DDS participant, WirePlumber's remembered
stream volumes, and a `QTimer` started before the `QApplication`. These are
the ones about how the work was tested.

**One case is not the case.** The operator said LISTEN dimmed the voice along
with the music. A silent probe read PipeWire's volumes while ONE page was
read, found the voice stream at 1.0, and that went into a doc and a commit
message as "nothing turned the voice down"; a fix for loudness shipped
(0df7b09). The operator came back: "you fixed it on the mission start screen
for one mission, and none of the other mission start screens or steps
screens". With their station still running, `pw-dump` showed:

```
84 Arm station music | Playback Stream | running | channelVolumes [0.099999]
```

The voice, at the music's duck. WirePlumber gives each new stream the volume
last set under its name, and the first stream of a session has nothing
remembered yet. Two rules. When a symptom could depend on what came before,
probe the second and third time, not only the first. When the operator
reports something they are hearing or seeing now, read their live system
before building a model of it: here that was one command.

**Negative controls found three weak tests; the tests found one real bug.**
On copies, with the code broken, these passed:

- the GStreamer abort's regression test, with the fix removed, until its
  imports were put in the order that aborts (rclpy first);
- a sentence that arrives as the last one ends, which goes wrong only in a
  0.1 s window the test never entered: it now sleeps without polling, which
  forces the window;
- an old page's sentences arriving after a new page started: the fake helper
  answered at once, so none ever arrived late. It now pauses, and the test
  records what was handed to playbin instead of timing the page.

A fake that answers at once cannot test a race; assert what happened, not how
long it took. The fifth control showed the code it guarded, an explicit bus
flush, was redundant (playbin's `auto-flush-bus` does it), and the code went.
The other way round, the rest-pose tests refused the operator's own lidar
pose: PARK's line ended 1e-17 m below the pose, by rounding, and the check
compared with 0.0. Computed geometry compared with a constant needs a
tolerance.

**`ros2 launch` refuses an empty `name:=`; `<param>` takes no `if`.**

```
malformed launch argument 'park_store:=', expected format '<name>:=<value>'
```

```
ValueError: Unexpected attribute(s) found in `param`: {'if'}
```

An empty default inside the launch file is fine: it reaches the node as `''`
(measured with `ros2 param get`). Only the command line refuses it, so a
script that builds `name:="$var"` must leave the argument out when `$var` is
empty. D-035 first blamed the launch file for this, and was corrected.

**A test that pins today's value breaks on a peer's legitimate change.**
`assert ... == model.SCHEMA_VERSION == 3` failed the moment the lander session
moved missions to version 4. Pin the relation the test is about: music came
in at 3, so `>= 3`.

**`pytest -x` makes a short run read like a whole one.** `arm_teleop` stopped
at its first failure, a docstring, and printed `1 failed, 115 passed`: the
other 490 tests never ran. Leave `-x` out of any run whose count goes into a
doc or a commit.

**Three more from `arm_teleop`'s linters** (D213 is above): D401, a public
docstring starts with a verb ("Return the pose", not "The pose"); F811, a
fixture imported from another test module and then taken as an argument is
a redefinition, so define it in the module; C408, `dict(a=1)` in a
`parametrize` list wants a literal.

### Lessons from contact detection (2026-10-13)

**Your shell is on the station's domain.** `~/.bashrc` sources
`station_env.sh`: `ROS_DOMAIN_ID=16`, SUBNET discovery and the Fast DDS
profile. A session ran test suites, up to 16:27, without knowing the
operator had opened the station at 15:36, with the real arm, on that
domain. It was harmless only because `arm_teleop`'s
`conftest.py` pins every test to domain 97 on localhost, and the one
`arm_hardware` test that starts a node does the same. Check `ps` for the
station before running anything that might start a node, and give scratch
rclpy scripts their own domain:
`env -u FASTRTPS_DEFAULT_PROFILES_FILE ROS_DOMAIN_ID=<spare> ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`.

**The Fast DDS profile, re-hit in a rehearsal** ("A Fast DDS profile in your
shell makes localhost tests fail", above). A private domain with
`ROS_LOCALHOST_ONLY=1` and the profile still set: nothing crossed between
processes, and the launch's own spawner printed every 10 s:

```
[arm_trajectory_controller_spawner]: Could not contact service /controller_manager/list_controllers
```

Unsetting `FASTRTPS_DEFAULT_PROFILES_FILE`, with
`ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`, fixed it at once.
`ROS_LOCALHOST_ONLY` is deprecated in Jazzy and says so on every start.

**The negative-control copy without its siblings, re-hit** ("Corrected
2026-10-12", above). An `arm_teleop` copy on its own failed at collection,
because `test_park.py` reads `arm_hardware`'s config by path:

```
FileNotFoundError: [Errno 2] No such file or directory: '/tmp/.../negctl4/arm_hardware/config/mycobot_teleop.yaml'
```

A collection error is not a catch; it was seen only because the run was
read unfiltered. With every sibling package symlinked beside the copy, the
unbroken copy passed, then the broken one failed the two tests aimed at it.

**Importing rclpy starts two native threads** - 1 in `/proc/self/task`
before `import rclpy`, 3 after - and every later test that forks warns:

```
Warning: This process (pid=143124) is multi-threaded, use of fork() may lead to deadlocks in the child.
```

In `arm_hardware` it was `test_flake8` and `test_pep257`, which run after a
new test file that imported rclpy. A file that imports it should sort after
the lint tests, as `test_mycobot_bridge.py` and
`test_mycobot_bridge_contact.py` do; threads a test starts itself should be
joined before it ends.

**A test that sees nothing passes for the wrong reason.** A replay asserting
"no contact in the normal drive" passes just as well if the reader finds no
packets at all. Assert what was seen first - the reading counts, equal to
the offline decoder's - then what was not.

### Lessons from the welcome page (2026-10-15)

**A page in a stack widens every page of it.** A `QStackedWidget` is as
narrow as its WIDEST page, so a button added to one page sets the minimum
for the whole mission pane. The first welcome page put BACK in the mission
list's search row and gave CHOOSE A MISSION 36 px of side padding; the
pane's minimum width went from 341 px to 410, and one test noticed:

```
FAILED test/test_arm_view.py::test_restoring_gives_the_arm_view_a_real_share_again
E       AssertionError: [235, 401]
```

Nothing looked wrong in a 1280-wide render. The fix was to the layout, not
the test: BACK moved under the list, as BACK sits on the other mission
pages, and the padding came down to 24 px. Measure each page before adding
to one, and compare with HEAD from an exported copy
(`git archive HEAD src/arm_station | tar -x -C <scratch>`):

```python
for page in ('welcome_page', 'select_view', 'briefing_page', 'step_page', 'complete_page', 'editor'):
    print(page, getattr(panel, page).minimumSizeHint().width())
```

**A logo on black shows as a box on the station's black.** The theme's
darkest colour is `#05070f`, not `#000000`, and a pure-black picture on it is
a visible rectangle, even with its edges faded to transparent. The fix was
to make the black itself transparent: alpha is each pixel's brightest
channel, and its colour is divided by that alpha, so over black it composites
back to the original pixel (measured: within 0.5 of 255 in the unfaded
middle) and over the theme's near-black to almost the same. The page shows
the stars and the artwork, and no edge.

**Deleting `__pycache__` by command substitution is refused.**
`rm -rf $(find ... -name __pycache__)` in an agent's shell is stopped by
the tool's safety check before anything in the call runs:

```
Dangerous rm operation detected: the target is the output of a command substitution (`$(...)` or backticks) and cannot be checked before the command runs.
```

To break a copy without stale `.pyc` files, never copy them:
`rsync -a --exclude __pycache__ src/arm_station/ <scratch>/neg/arm_station/`.

**Change what a widget starts as, and old tests go quiet, not red.** When
the Ops window began opening with its arm view retracted, the whole suite
passed at once, 1632 of 1632. Two tests in `test_arm_view.py` built an
`OpsView`, retracted the arm view and checked the result; retracting a
drawer that is already retracted does nothing, and the state they checked
was the same, so they held up nothing. Reading them found it; no failure
would have. When a default changes, grep the tests for the call that sets
it (`set_retracted(True)`) and make them start from the state they mean to
leave: `opened()` in `test_arm_view.py`.

**A black capture of the station's RViz proves nothing.** `station_arm.rviz`
has a black background and no grid, so with nothing publishing (a private
domain, no robot, no stars) a correctly drawn view is pure black. Checking
that RViz drew after being adopted into a hidden panel, `xwd` gave:

```
mean 0.0 | fraction not black 0.0 | distinct colours 1
```

That is the same picture as a window that never drew. Check drawing with
the developers' `view_arm.rviz` (a 48,48,48 background and a grid) and run
the control beside it: adopted while open gave 597 colours, and so did
adopted while shut. The embed is the same whichever config it shows.

### Lessons from mission scenes (2026-10-15)

**Two traps re-hit, both already written down.** The KDL chain above, and a
`QTimer.singleShot` scheduled before `station_app.main` had made the
QApplication, which `docs/sound.md` s5 has, with its line:

```
QObject::startTimer: Timers can only be used with threads started with QThread
```

The harness ran 40 s and did nothing it was told; only the helper process
beside it, playing `/station/arm/power`, produced results. Schedule from
inside the app: the harness wrapped `station_app.ShellController` and set its
timers there.

**An end-to-end station beside the running one: give it its own everything.**
The operator's station was up throughout (domain 16, with a twin shown). The
offscreen station ran with `ROS_DOMAIN_ID=88`,
`ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`, no Fast DDS profile,
`ARM_STATION_DATA` in scratch (seeds copied out there, not into the
children's missions), and `TMPDIR` in scratch: `cameras/twin.py` writes its
log to `$TMPDIR/arm_station_twin.log`, the same file the running station's
twin writes to. Its twin then used its own Gazebo partition by the
station's own rule (PID and count). The full `arm_station` suite ran with
the same domain settings, for the `/joy` hazard above.

**The twin's arm is not the arm teleop flies.** The twin keeps the wrist
camera bracket for the `sim_wrist` view; the real arm has none. By FK the
bracket moves the grasp point 8 mm (flexible gripper) to 21 mm (adaptive),
and turns it. Anything that must line up with what the SIMULATION views
show - a block in the jaws - has to come from the twin's own URDF, not from
`/tf`, which is the flown arm's. `sim_scenes.Kinematics` does it, checked
against KDL.

**Gazebo's services answer fast, but only once the world is up.**
`set_pose` took 0.3 ms and the first `create` 100 ms (measured on a private
twin world). `twin_scene` retries building a scene once a second until
`create` answers; on the OptiPlex the twin's world answered
0.4-0.75 s after the node started.

### Lessons from the head locks (2026-10-15)

**A rehearsal that acts before the trajectory controller is up moves
nothing, and open-loop teleop believes it did.** The harness pressed Point
down 1 s after `cartesian_teleop` seeded, and 7 s before
`arm_trajectory_controller` was active. Teleop walked its command and logged
the lock as taken:

```
ground-facing heading lock acquired - it will hold while you drive, until Free aim (0) is chosen.
```

while TF said the head never left -55.88 deg, for the whole run. Wait for a
subscriber on `/arm_trajectory_controller/joint_trajectory` before the first
press (`count_subscribers`), then act.

**Read the node's log before believing a zero.** The second rehearsal
measured "turned 0.0 deg" under Point down and "nod moved 0 deg" in Free
aim, and both were the floor: the script's own Forward push, which under
Point down is DOWN, had put a finger 1 mm off it, and teleop's log said
`holding: gripper_finger_left would go 1.01 mm into the floor` every time.
The first rehearsal labelled a reading "gripper spun" when the ceiling had
refused the spin; the spin is now measured, not assumed.

**The lock's tests could not see the bug the user would hit.** Every lock
test ran on the bare arm with walls at +/-10 m, and passed, while Stay
upright from HOME was refused on the station's own arm (flexible gripper,
shipped enclosure) from both the screen arm's start pose and the real
arm's HOME - CLAUDE.md's "a check in a configuration the user does not
run". `test_head_mode.py`'s `station` fixture now runs both.

**Two edit scripts stopped before writing, both the expectation's fault:**
`lock_trim_stuck` counted 5 for its 4 uses, and an absence check found a
removed method's name still in a comment the replacement had not covered.
`git diff --stat` was unchanged both times.

### Lessons from D-039, D-041 and the space missions (2026-10-15)

**Re-hit, word for word: `a && cmd &` backgrounds the whole list.** The entry
above ("`a && b && cmd & P=$!`") was already here. A private twin was started
with `cd ~/arm_ws && set +m && env ... setsid bash -c '... ros2 launch ...' &
echo $!`, and `$!` was a wrapper subshell: `ps -p $!` showed the tool's own
command line, and the launch was a child of it with a process group of its
own (`ps --ppid $!` found it). It was caught before anything was signalled.
Separate the statements with `;`, so the `&` is on the launch alone.

**A running twin keeps the scene code it started with.** The symptom:

```
a changed goal ring rendered exactly as before, in all six views
```

`twin_scene` imports `sim_scenes` once. Scene files are read again every time
a mission's scene is built, but code changes are not, although both are
symlinked into `install/`. Restart the twin after editing `sim_scenes.py`,
`twin_scene.py` or `twin_description.py`: for a private twin, its process
group; for the station's, the station.

**The green boxes in every SIMULATION view were the cameras' own bodies.** The
user's words:

```
why are there a bunch of green blocks outside the enclosure walls in all the sim views
```

Each simulated camera's link carried a 25 mm green board, and each view saw the
others'. Seen from above, a board on a wall lands outside the floor's square,
which is why they looked outside the walls. Identified by projecting the
camera links through the overhead camera before changing anything: the front
camera was predicted at (160, 8) and seen at (160, 5); the right-side camera
predicted at u 320 and seen at 318. `arducam_static` has no visual now, and the
twin hides the wrist bracket (`twin_description.HIDDEN_LINKS`). If green boxes
come back, a camera macro has grown a visual.

**Lifting a block out of `run_station.sh` by its `if` line lifted the wrong
block.** The line `if [ "$ARM_CONFIGURED" = mycobot ] && [ -n
"${ARM_PLUG_NODE:-}" ]; then` opens two blocks: arm_power's start and D-039's
choice of stack. The test's first regex matched arm_power's, so the test ran
its `ros2 run arm_station arm_power` line. That was harmless only because
`BARE_ENV` has no `ros2` on its PATH. Anchor on the block's first body line,
and assert that the lifted text holds no `ros2` (`launch_choice` in
`test_station_launcher.py` does both).

**For a scene, look at the render: the tests passed over both of its flaws.**
Every reach and rules test passed on the space scenes while the launch tower
hid the pad from the front-right camera, and the green done-light lay under
the rover's deck and the ship's hull. Only frames from all six views showed
either. The way that worked: a private twin (`ROS_DOMAIN_ID=91`, its own
`partition:=`, `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST` with
`FASTRTPS_DEFAULT_PROFILES_FILE` unset, as for any rehearsal here), a node
publishing `/station/sim_scene` latched and IK joint states on
`/joint_states`, and one frame saved from each `/cameras/sim_*/image_raw`. The
twin follows `/joint_states` and `twin_scene` plays the rules on it, so a
scripted flight proves a mission can be finished: each logged `goal - ...`.
Plan the IK on the twin's own URDF (`twin_description.build_urdf`). Its
bracket puts the grasp point 8 mm further out than the station's arm, and
heights the station's arm reaches are not all reachable on the twin: 0.16 m
over the rocket's pad was not. The probe scripts were not kept in the repo.

**Six edit scripts stopped before writing, every one the expectation's
fault**, `git diff --stat` empty each time: `tool_yaw` expected 6 for 4;
`fly_the_hand` 9 for 7, and 5 for 4 in `robot.launch.xml`, whose argument
description never names it; `_open_gap` 5 for 6, a docstring mention
missed; and `\"\"\"` 3 for 2, one docstring's opening and closing. That
last count was in the repair of a seventh, which no gate caught: a test
appended with `cat >> file <<'EOF'` held `\"\"\"`, the quoted-heredoc trap
CLAUDE.md names, and only pytest's `SyntaxError` found it.

**Two commits went wrong through the shared index**, and both are in
CLAUDE.md's "Git across the two machines": the index is shared (stage and
commit in one call), and HEAD can move under the stage-from-HEAD recipe.
Both were caught by reading `git show --stat` after the commit, not before.

### Lessons from the control panel's layout (2026-10-20)

**One `processEvents()` after a relayout measures the OLD layout.** After a
mode change, the panel's scroll bar appeared, and STOP moved down 39 px, on
the second pass of the loop, not the first. A test that asked "does
anything need scrolling" after one pass passed on the old panel, which did
need it. Measured on a copy of the old code, pass by pass:
`[(False, 245), (True, 284), (True, 284), ...]` (scroll bar shown, STOP's
y). `test_control_panel.py`'s `settle` runs three passes. Before trusting a
geometry test, run it on something you know is wrong.

**The test suite's QApplication has no stylesheet.** `conftest.py`'s `qapp`
is bare, so a widget's size in a test is Qt's default, not the station's:
other fonts and padding. A test of whether something fits has to apply the
theme first, and on the widget, not the app, or it reaches every later test
in the session: `panel.setStyleSheet(load_stylesheet())` (`on_screen`).

**A widget inside a resizable `QScrollArea` cannot choose its layout from
its own width.** The scroll area never makes it narrower than its minimum
size, so a body choosing "side by side or stacked" in its own `resizeEvent`
would always see room for side by side, and scroll sideways instead. The
panel watches the scroll area's viewport (an event filter on `Resize`) and
decides from that.

**"STOP never moves" was a comment, not a fact.** `Scheme.controls_for`
put the always-on controls last so STOP "keeps that corner", but the panel's
grid flowed the mode's buttons in first: STOP was in the first column in
Point the head and the second in One joint, after Done. Rendering every
mode side by side showed it at once.
`test_stop_is_in_the_same_place_in_every_mode` holds it now.

**A `-k` filter that misses is silent.** The negative control above ran
`-k 'station_size or ...'` against tests named `test_at_the_stations_size_*`.
Six of the fourteen meant were never selected, and `8 passed, 59 deselected`
read like a verdict on all of them. Count what was selected against what
you meant to run, before reading what passed.

### Lessons from the cameras window's tiles (2026-10-20)

**A `QLabel` showing a scaled pixmap asks for the size it was last drawn
at.** The operator's report: "sometimes one view will be bigger or smaller
than the other views in the main area, especially if they are real camera
views". `CameraTile._render` scales each frame to the label's size, and a
label holding a pixmap asks its layout for the pixmap's size, so each live
tile kept asking to stay as big as it was. Measured offscreen at 1600x1000 in
the theme, four at once, cameras of the real ones' shapes with one off: after
enlarging a camera and restoring it, the rows were 621 and 140 px (140 is the
tile minimum); after switching from four to six, the columns were 618, 485
and 447 px. A camera on STANDBY shows text, which asks for less, so a
real-camera grid with one camera off, and cameras of different shapes,
showed it most. The thumbnail strip did it too: one tap on a thumbnail took
the strip from 140 to 150 px and the first tile in the grid from 386 to 468
px tall. The fix is the Qt idiom for a scaled picture: `QSizePolicy.Ignored`
on the label, so every tile asks for the same room, plus a fixed strip
height. On a copy of the old file, `test_every_tile_in_the_main_area_is_the_same_size`
failed 3 of its 5 cases and `test_tapping_a_thumbnail_up_leaves_the_main_area_its_size`
failed; all pass on the new one. The grow-then-shrink case passed on the
old code too: the mess needs a tile that was once bigger than its
neighbours.

**The first fix shrank the thumbnails, and every test passed.** The strip's
height had come from the same picture hints, so with them ignored the
thumbnails fell to their minimum: 102 px tall, where the old code had 126 on
a fresh start and 136 after a swap. The grid's tests could not see it.
Measuring the strip and the enlarged view as well, and looking at a `grab()`
of each beside the old code's, did. A fix to a widget class reaches every
place that class is used: measure the places the report did not mention.

**A line the fix added did nothing, and its comment said it did.**
`d63fef0` also set the tile's own policy to Expanding, under a comment
saying it "keeps it growing to fill its cell". Never measured. A copy
without the line gave the same size for every tile in every case and
passed all 80 camera tests, so the next commit removed both. A line written
"to be safe" is a claim like any other: take it out on a copy and measure.

**A scratch script whose steps build on each other measures its history.**
The script that found this ran six steps in one window, and its "six at
once" columns (455, 594 and 201 px) came after the five steps before it,
the last of which left the window at 1300x800. The first draft of the paragraph above quoted them under
"1600x1000"; the test, starting fresh at that size, measured 618, 485 and
447. The same draft said "the grid's rows went from 386 to 468 px", from
the height of one tile. Both were caught by re-reading the draft against
the output before the commit. Quote the run that matches the sentence,
and only as much of it as was read.

### Lessons from moving the screen-arm switch (2026-10-20)

`329d46d` moved FLY ON THE SCREEN / USE THE REAL ARM out of the CONTROLS
title row and into the ARM VIEW's, renamed SWITCH TO SIMULATION / SWITCH TO
REAL ARM (D-028's note). The D-043 session had uncommitted edits in five of
the files it touched.

**Test your commit, not the tree, when a peer's work is in it.** Run from
`src/`, the suite failed in the peer's half-renamed test:

```
AttributeError: module 'arm_station.power.arm_sequence' has no attribute 'FAILED_NOT_PARKED'
```

So the files to commit were built as HEAD plus this change only (CLAUDE.md,
"stage yours alone from HEAD"), and the suite ran on a copy of the whole
repo with them laid over it:

```bash
git archive HEAD | tar -x -C "$COPY"      # the whole repo: sibling packages and scripts/ come too
cp -r "$STAGED"/. "$COPY"/                # HEAD plus your change, nothing of theirs
ln -s ~/arm_ws/install "$COPY"/install    # not in git, and the launcher tests need it
cd "$COPY"/src/arm_station
python3 -c "import arm_station; print(arm_station.__file__)"   # must be the copy
python3 -m pytest -q -p no:cacheprovider test/
```

Without the `install` link, 19 of `test_station_launcher.py`'s tests fail,
every one with this:

```
error: /tmp/claude-1000/-home-orbitalreach-arm-ws/55975099-4dd6-4279-9ef0-397a4ffccc42/scratchpad/copy/install is missing - run 'colcon build' first.
```

That is the copy, not the change: with the link, that file gave 84 passed,
and the suite 1734 passed in all. A whole-repo copy avoids the
sibling-package trap above (the 2026-10-12 correction), but not this one.
Read what failed before counting it as yours: 19 failures were one cause.

**A new test can be unable to fail from its first run.**
`test_back_from_the_screen_by_the_button_presses_nothing` checks that going
back to the real arm by the ARM VIEW's button sends no HOME. Its first draft
started at ON_SCREEN with nothing before it. But the panel presses HOME after
CONNECTING only when TURN ARM ON asked for the arm (`_arm_power_wanted is
True`), so with nobody having asked, it pressed nothing whatever the button
did. Read before it ran, it was rewritten to start from TURN ARM ON and
assert that HOME *was* pressed then: the bad path is shown to be reachable
before the test says it is not taken. On a copy whose button emitted
`screen_requested` itself, skipping `switch_screen`, it failed, and nothing
else in its file did (1 failed, 61 passed). A test of "this does not
happen" needs a setup where it would.

**A button moved to another panel is on screen at other times.** The ARM
VIEW is tucked away at opening (the welcome page), so SWITCH is out of sight
until the drawer is out. In the CONTROLS' folded title row it was always in
sight. Check when the new place is shown, not only where it is.

**It also takes the new row's width.** Measured offscreen, in the theme,
with the real arm connected and a rest pose known:

| ARM VIEW title row | at `329d46d` | at `df55209` (D-044's ARM POSES menu) |
|---|---|---|
| gripper, 1280x800 | needs 750 px; mission pane 468 (628 when even) | needs 583; fits, 628 and 628 |
| lidar, 1280x800 | not measured | needs 802; mission pane 416 |
| lidar, 1680x1050 | not measured | needs 802; drawer 840, mission pane 816 |

On `df55209`, SWITCH TO SIMULATION is 197 px of the lidar row's 802 (193 px
wide, plus 4 of spacing): hidden, the row needs 605. At an even split the
drawer's content measured 606 px on `329d46d`, so without SWITCH it would
just fit (worked out from the two, not rendered). Step & scan and CLEAR
SCAN are the 219 px the lidar row needs over the gripper's. D-044 changed
the row between the two measurements, so each describes the commit named.

### Lessons from SET HOME and ARM POSES (2026-10-20)

**`ps -C python3` cannot see a ROS node, and it said nothing was running
while the station was on the real arm.** Before running `arm_station`'s
whole suite, `ps -C python3 -o pid,args` came back empty. Later, `ps -eo
pid,lstart,args` showed the operator's station, started from the icon at
14:34 with the real arm connected: `arm_power`, `rviz2`, `robot.launch.xml`,
`mycobot_bridge` and `cartesian_teleop`. Every ROS 2 entry point in
`install/*/lib/`, and `ros2` itself, is a Python script started through its
shebang, and such a process runs under its script's name, cut to 15
characters, not under `python3`. Measured 2026-10-22 with a script named
`cartesian_teleop_probe`: `/proc/<pid>/comm` read `cartesian_teleo`, and
`ps -C python3` listed nothing. The run was safe only because the suite was
isolated anyway (the 2026-10-14 recipe above: private `ROS_DOMAIN_ID`,
`ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`, the Fast DDS profile unset), and
the `/joy` hazard above is still unfixed. Look for the stack by the nodes'
own names, and isolate whatever that says:

```bash
ps -C cartesian_teleop,arm_power,mycobot_bridge,rviz2,ros2 -o pid,lstart,args   # exit 1 = none
```

On the OptiPlex (procps-ng 4.0.4), `ps -C` compares only the first 15
characters of the name you give it, so the 16-character `cartesian_teleop`
matches, and so did `cartesian_teleoXXXXXX`; `pgrep -x` with a name that
long refuses instead. That is not what `camera-pi-runbook.md` s5 measured on
the Pi, where `ps -C` matched nothing for the long names. It has not been
re-checked there.

**Qt 5.15's `QAction.trigger()` fires a disabled action.** ARM POSES greys
out GO TO REST POSE while the arm has no rest pose, and a test that called
`trigger()` on the greyed item expected nothing to happen, and got:

```
AssertionError: assert ['go'] == []
```

A person cannot click a greyed menu item; `trigger()` is not a click. To test
what a person can do, open the menu and click the item where it is drawn,
with an enabled item clicked in the same test so a click that misses cannot
pass for a refusal (`test_rest_pose.py`, `click_in_the_menu`):

```python
menu.popup(QPoint(0, 0)); qapp.processEvents()
QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())
```

It works offscreen; the plugin's "does not support grabbing the keyboard" is
harmless.

**Teleop's first joint reading seeds its command; later ones do not move
it.** In `arm_teleop`'s tests (`test_park.Arm`, open loop), a test that fed
the new home and then START left the command AT the new home. HOME then had
nowhere to go, sent nothing, and the test died with an `IndexError` on
`arm.sent[-1]`. Feed the starting pose first, then the pose you want
measured (`test_set_home.py`, `set_here_from_start`).

**A test that the old code passes too is not a test.** The first draft of
"SET REST POSE checks from the new home" set a home turned at the base and a
rest pose that passes from either home, so it could not fail. It was
rewritten before it ran: from a home that passes the walls but sends the
shipped rest pose's way down too low, SET REST POSE must refuse, and in the
same test the same pose passes from the shipped home.

**The negative-control copy without its siblings, again.** For SET HOME's
three checks, `src/arm_teleop` was copied on its own, and the UNBROKEN copy
stopped at collection (`1 error during collection`): `test_park.py` reads
`arm_hardware`'s config by path. Running the unbroken copy first is what
showed it, before any mutation ran. With `arm_hardware` beside it the copy
passed (29), each mutation (no walls check, no check of PARK's way down, no
saved home at start) failed exactly the 2 tests aimed at it, and the
restored copy passed again.

### Lessons from D-045 and GO HOME (2026-10-22)

D-045 took parking out of SWITCH TO SIMULATION and deleted the PARKING
state; the same session moved Go home out of the CONTROLS into the ARM
VIEW's title row as GO HOME (D-044's note).

**A state sequence played by hand in a test keeps the old order after the
code that makes it changes.** D-043 (2026-10-20) took PARKING out of TURN
ARM OFF and SHUT DOWN. Two days later, eight tests still played it on the
way off: five in `test_station_shutdown.py`, two of which asserted that SHUT
DOWN pressed PARK; one in `test_sim_scene.py`, which also still had OFF from
the screen connecting first (`CONNECTING, PARKING, STOPPING`), another thing
D-043 ended; and two in `test_arm_power_button.py`. They passed because the
GUI takes any sequence it is given, and nothing held them to
`arm_sequence`. A grep for the state, run before deleting it, found them.
When a sequence changes, grep the tests for each state it no longer says,
not only for the function that says it.

**`Control.semantic` raises on a control that has none.** It is
`semantics[0]`, and the joint picker's `semantics` is empty, so a test
scanning the whole scheme with `getattr(c, 'semantic', None)` died with
`IndexError: tuple index out of range`. Scan with `'go_home' in
c.semantics`.

**Take a button out of a pair, and the one left takes the whole row.**
`_button_rows` gives a button left over before a choice row the whole of
its row. Go home sat beside Invisible walls, half a row each; without it,
Invisible walls is 350 px, STOP's width, and
`test_stop_is_bigger_than_the_buttons_beside_it` failed with
`assert 350 > 350`. That is the layout's rule, not a fault: STOP is still
taller and red, and the test now says so. Look at a render before changing
a layout test (`ops_controls_*.png` here, from the measuring script below).

**The ARM VIEW's title row, measured again.** The same way as above
(offscreen, in the theme, real arm connected, a rest pose known, teleop in
HEAD), from a script that builds the `ShellController`, settles, and reads
the title row's `QHBoxLayout.minimumSize()`:

| ARM VIEW title row | before GO HOME (on `300cabe`) | with GO HOME |
|---|---|---|
| gripper, 1280x800 and 1680x1050 | needs 583 px | needs 676 |
| lidar, 1280x800 and 1680x1050 | needs 802 | needs 895 |

The "before" column is the 583 and 802 that `df55209` measured, unchanged.
GO HOME is 93 px of the row, with its spacing. The drawer's content is 16
px more than the row (its 8 px margins either side): a first draft of the
script read the drawer's `minimumSizeHint()` and got 599 and 818, which
matched nothing above until the margins were seen.

### Lessons from the Fastest speed level (2026-10-28)

Fastest (D-022, amended) added `/joy` button 19, past the contract's
`num_buttons: 19`.

**The button count is written down in eight places, and the contract is
only one of them.** Adding index 19 meant changing `num_buttons` in
`joy_contract.yaml`, `NUM_BUTTONS` in `keyboard_teleop.py`, the test
harness's own `NUM_BUTTONS` in `test_set_topics.py`, two `[0] * 19` in
`test_control_panel.py`, and three `19`s in `test_joy_frame.py`. The harness
one was the surprise: it was **18**, sized to what that file pressed, so
pressing button 19 died in the harness, not in the node:

```
IndexError: array assignment index out of range
```

`test_head_mode.py` (14) and `test_park.py` (19) build their own too, and
are fine only because they never press past their size. Before adding a
button, list them all, with the count as it is now (20 since Fastest):
`grep -rnE "NUM_BUTTONS|num_buttons|\* 20\b|== 20\b" src`. It also lists
unrelated 20s (the arm's speed 20, test data); read the list, do not count it.

**A cross-package test reads the OTHER package's installed copy.**
`test_control_panel.py::test_the_speed_words_are_the_arms_and_the_contracts`
imports `arm_teleop.cartesian_teleop`, and run from `src/arm_station` that is
`install/arm_teleop`, which did not have Fastest yet. It failed on a correct
change. The same trap as "Your shell and the icon can import different
copies" above, across a package line: for a change that spans `arm_teleop`
and `arm_station`, run the station's tests with
`PYTHONPATH=<ws>/src/arm_teleop:$PYTHONPATH` until both are built, and check
`arm_teleop.__file__` once.

**A layout test that lights one level checks one level.**
`test_the_lit_choice_is_no_wider_than_the_others` lit Normal only, and the
risk was "Fastest" lit, the longest word in bold. Measured offscreen at the
station's 1260x350, in the theme: "Fastest" needs 68 px of its 84. The test
now lights every level and also asserts each button's `sizeHint()` fits its
width. Negative control: the same measurement with the label made "Fastest
of all the speeds" read 194 px needed against 204 given, CLIPPED.

**A peer's private stack runs from `install/` too.** At the end, another
session had a `robot.launch` and a private twin (`claude_probe_93`) running
from `install/`, and uncommitted `arm_station` files in the tree. The build
was left to after it, so Fastest was committed but NOT built into the
install that day. Check `ps -C cartesian_teleop,ros2` as well as
`git status` before a build.

### Lessons from GO HOME's return, BLOCK CODE's move and D-051 (2026-10-29)

GO HOME went back into ARM POSES (`ba83b0a`), BLOCK CODE moved to the
mission pane's title row beside SHUT DOWN (`aa2f886`), and SHUT DOWN stopped
greying out: a busy station is waited for or forced off (D-051, `77f7507`).

**A control moved into a container takes the container's visibility rule.**
ARM POSES was shown only while the real arm is connected; GO HOME, as its
own button, was shown on either arm once teleop had said its mode. Put back
into the menu as it was, GO HOME would have vanished from the screen arm,
where the students fly, and no test would have said so: the menu's tests
all connect the real arm first. The menu is now shown when either has
something, its rest and SET items hidden off the real arm, and
`test_on_the_screen_arm_the_menu_holds_go_home_alone` pins it. Before
moving a control, write down when it is shown, and when its new home is.

**A pane's width follows its title row's size hint, not only its minimum.**
BLOCK CODE in the mission pane's title row, measured offscreen in the theme
with a fresh `ShellController` per row, the ARM VIEW out and the CONTROLS
open, the button reading STOP BLOCK CODE (its longer text):

| Layout, window | mission pane without | with STOP BLOCK CODE |
|---|---|---|
| two windows, 1280x800 | 650 px | 707 |
| two windows, 1680x1050 | 857 | 933 |
| one window, 1280x800 | 359 | 410 |
| one window, 1680x1050 | 476 | 518 |

So the mission pane takes 51-76 px from the ARM VIEW whenever BLOCK CODE is
there, and at one window and 1280x800 it sits at its new minimum (410; 341
without, 368 reading BLOCK CODE). **The first run of that script said the
button changed nothing**: it measured the station as it opens, with the ARM
VIEW tucked to its tab and the mission pane 668-1630 px wide, where a 410 px
minimum cannot bind. The ARM VIEW comes out at CHOOSE A MISSION, which is
how the station is used. A layout check in the start state is a check of
the start state: measure the state the operator flies in too.

**A greyed-out button hides why.** SHUT DOWN was grey for about the first
two minutes of every session, because the icon switches the arm and the
camera Pi on (D-026) and each power node ignores a request while it runs
one. The reason was only in a tooltip, which shows on hover and says
nothing to a press. The nodes' rule was right; turning it into a dead button was not. A button
that has to refuse should say why when it is pressed, and offer the ways
on (D-051).

**A power node's request loop can be tested without ROS.** Build the node
with `object.__new__(ArmPower)`, set the attributes `_run` reads, give it a
`_pub` that records and a link whose `sleep` raises `Stopped` on the
interrupt event as `ArmLink.sleep` does, set `node._worker` (or `stop()`
has nothing to join), and run the real `_run` on a thread with the
sequences monkeypatched to slow fakes. `test_a_forced_off_interrupts_the_power_on_and_cuts`
does it for `arm_power`, and `test_camera_pi_power.py` for the Pi; each
runs in under a second. On a copy, treating the force's interrupt as the
node quitting failed it, which the sequence tests could never have caught.
The camera file's `QuietLog` had no `warning`, which the node's new log line
calls: a fake logger needs every level the node uses.

**Write the worst-case test before choosing the limit.** `FORCE_LIMIT_S` was
first 360 s for the camera Pi and 120 for the lights. Writing the test that
holds each above its node's worst case (the one blocking call it may have to
finish, then every timeout in `force_off`) gave 409 and 315: both limits
would have given up on a slow but working force. They are 480 and 360.

**A failing test can be a peer's half-written file.** Mid-session,
`test_blocks.py::test_the_bridge_names_colours_as_the_simulation_does`
failed on a list of backgrounds; `git status` showed another session's
uncommitted `arm_gazebo` work adding them (CLAUDE.md, "Your test run
includes their half-finished files"). The commit said so instead of
"fixing" the test, and the whole suite passed once that session committed
(`12191ae`).

**The new busy box keeps the dialog rules above.** It is a `QMessageBox`,
Qt's own and never native, on `self.windows[-1]`, a top-level
`StationWindow`, as SHUT DOWN's confirmation already was. Seen offscreen
only; how it sits over RViz on the trailer monitor is not yet seen.

### Lessons from BLOCK CODE's colour and the Stage project (2026-10-29)

BLOCK CODE went violet, outlined while off and filled while on (`8599c5e`),
and the starter project's programs moved onto the Stage (`0e001e3`;
`block-coding.md` s9, eleventh round).

**A stylesheet reads a dynamic property only when the widget is polished
again.** The filled face is `QPushButton#blockCode[running="true"]`, and
`ui/block_code.py` sets `running` with `setProperty`. Measured offscreen
the same evening: after `setProperty('running', True)` and `update()`,
the button's face still sampled `#152238`, the off colour (`panel_light`);
after `style().unpolish(b)` and `style().polish(b)`, `#a78bfa` (`code`).
The first test written checked only the property, which changes either
way, so it could not have caught the missing re-polish.
`test_block_code_is_drawn_filled_while_on` samples the colour shown, and,
run with `_draw`'s re-polish patched out in memory, failed:

```
AssertionError: assert '#152238' == '#a78bfa'
```

Test what the operator sees, not the attribute that is meant to cause it.

**A peer's build may already have installed your commits.** Asked to
build, `cmp` of each changed file against `install/` showed them all there:
the other session had built `arm_station` three times after this round's
last commit (`log/build_2026-10-29_22-*`), and `arm_interfaces`, with
`SimEdit`'s `z`, had been built at 20:04, 20:43 and 21:55, none of them by
this session. `arm_gazebo`'s scripts are links into `src/`. Compare
before building: it saved a build, and a build then would have installed
that session's uncommitted `arm_teleop` files had `arm_teleop` been in it.

**The full suite's failures can be a peer's half-finished contract.**
Six failures in `test_joy_frame.py` (`assert 22 == 20`, the button count)
were another session's `joy_contract.yaml` edit in progress; `git status`
showed the file. The block tests were run on their own, and nothing was
built while that session's `arm_station` file was uncommitted (CLAUDE.md,
"Your test run includes their half-finished files").

### Lessons from five more space missions (2026-10-30)

**A mutation patched into a second copy of a module is no control.**
`test_sim_scenes.py` loads `sim_scenes` by its file path (`_load`, with
`spec_from_file_location`), so a probe that says `import sim_scenes` gets a
second, separate module. A rule that let any planet count on any spot was
patched into that second copy, and the new places test still passed:
`NOT CAUGHT`. `test_sim_scenes.ss is sim_scenes` printed `False`. Patched
into `test_sim_scenes.ss`, the object the tests use, the unbroken test passed
first and the mutation was `CAUGHT`. Patch what the test holds, and print
that it is the same object before reading the result.

**Grey frames were blamed on time, and time was not the cause.** Space
Station Resupply's frames came out with the last scene's grey ground and no
stars. The user was told, mid-task, that they had been taken "before the
background had finished drawing", and the flight script's wait went from 6 s
to 14 s. The frames were grey again. The one grab that had come out right
had also followed a different scene (Comet Catcher, not Moon Base Builder),
so two things had changed, and the wrong one got the credit. The cause was
Gazebo refusing a model under a name it was still removing (`block-coding.md`
s9.5), fixed in `e935482`. When a rerun works, list everything that differed
before crediting one of them.

**That error comes one scene late, and not as you would grep it.** Gazebo
says nothing when it refuses the new `scene_sky`. It complains when that
scene is taken DOWN, about a model it never made:

```
Entity named [scene_sky] of type [2] not found, so not removed.
```

In the raw launch log the name is wrapped in colour codes, so that whole
line does not match. Grep for `not found, so not removed`, and read the
twin's log past the next scene change.

**A clear sent just before the real scene may never arrive.** The flight
script published `''` on `/station/sim_scene`, held 1 s, then published the
scene's name, both on one new latched publisher (TRANSIENT_LOCAL, depth 1).
In the first two flights from Moon Base Builder to Space Station Resupply,
the twin's log has no `the default scene` line between the two scenes (the
third, after the fix, was not searched for it). A probe that sent
`''` from its own process and held it 1 s did get one. Why the script's
`''` was lost is NOT measured. Do not count on a `''` step to separate
scenes in a scripted flight.

**A new seed changes other tests' search results.** `test_p2_demo` searched
the missions for "moon" and expected only its own; Moon Base Builder matched
too. A seed's words go into every mission search, so run the whole
`arm_station` suite after adding one, from `src/arm_station` (CLAUDE.md, the
copy-install row: from `~/arm_ws` this run read the installed seeds).

**Scratch scripts go with their session.** On 2026-10-30 the 2026-10-15
session's flight, montage and picture scripts were gone with its scratchpad.
They were rebuilt from the Bash calls that wrote them in its transcript,
`~/.claude/projects/-home-orbitalreach-arm-ws/00974623-2dc3-4f37-9dc1-3624b0ac5c2e.jsonl`.
By 2026-10-31 the rebuilt scripts, the scene generator and the twin's logs
had gone with the next session's scratchpad too. They are now only in
`cd88e810-22ff-4b51-9ba6-cf65d508c626.jsonl`, beside the first transcript. A
script a later session will need belongs in `scripts/`, not in a scratchpad.

### Lessons from POWER SWITCHES (2026-10-31)

**VS Code's snap breaks `gio` too, so `--install-launcher` cannot mark an icon
trusted from its terminal.** The installer said:

```
installed /home/orbitalreach/Desktop/power-switches.desktop (could not mark trusted - right-click it and choose Allow Launching)
```

and `gio set` by hand said why:

```
gio: Setting attribute metadata::trusted not supported
```

The snap's `GIO_MODULE_DIR` is the whole cause: `env -u GIO_MODULE_DIR gio
info -a metadata::trusted` read the station's icon as trusted, and plain `gio
info` from the same shell listed no `metadata::trusted` at all, for an icon
that has it. So from VS Code's terminal, reading the flag says nothing either.
The new icon was marked with `gio set` under `env -i` (with
`XDG_RUNTIME_DIR` and `DBUS_SESSION_BUS_ADDRESS`), and read back as `true`.
The trap table's snap row in CLAUDE.md has the others.

**Tests that read `scripts/` fail in the package copy, under every
mutation.** The negative-control recipe above copies `src/arm_station` into a
scratch folder, and a test that finds the workspace as `parents[1]` of the
package then finds the scratch folder, with no `scripts/` in it. Six such
tests failed in the unbroken copy and again under each mutation; running the
unbroken copy first is what showed they were not catches. Count them as the
baseline, and read each mutation's catches as the tests beyond it.

**A colour test catches a missing re-polish only when the state changes after
the window is first drawn.** `test_a_plug_on_is_drawn_green_and_one_that_did_not_answer_amber`
was run with `_restyle`'s re-polish patched out in memory. Its first two
checks still passed (the arm's plug green, the lights' amber), because those
properties were set before the window's first polish, and a first polish
reads whatever is set. Only the third, the arm switched OFF after a
`processEvents()`, failed:

```
AssertionError: assert '#4ade80' == '#8296b0'
```

BLOCK CODE's lesson above says to test the colour shown; this says when:
draw first, then change the state, then read. A label's colour needs no grab
and no pixel sample: after a polish, `label.palette().color(QPalette.WindowText)`
is the stylesheet's colour. Measured offscreen: `#8296b0` unread, `#4ade80`
ON, `#fbbf24` no answer, and still `#8296b0` after ON was set with the
re-polish skipped.

**A test count written into the roadmap went stale before the commit, and
shipped.** The evidence said "test_power_switches.py alone is 52". That was
true when it was written. A 53rd test, for the station's teardown, was added
afterwards, and `23a46c4`'s message, written later still, said 53. It was
found while writing these lessons and corrected. A count describes the file
it was taken on: re-count after adding a test, before committing the doc
that quotes it. CLAUDE.md's "expectation" row has the other three from this
session, all caught before the commit.

### Lessons from the lidar's scanning modes (2026-10-31, D-054)

**A config symlinked into `install/` goes live before the copied code that
reads it.** `arm_description` is symlink-installed and `arm_station` is a
copy, so a new camera group saved in `cameras.yaml` was in the installed
registry at once, while the installed station still knew two groups. HEAD's
`arm_station`, loading the new file:

```
arm_station.cameras.registry.RegistryError: lidar: unknown group 'lidar' - one of cameras, simulation; lidar_front_left: unknown group 'lidar' - one of cameras, simulation; lidar_front_right: unknown group 'lidar' - one of cameras, simulation; lidar_back_left: unknown group 'lidar' - one of cameras, simulation; lidar_back_right: unknown group 'lidar' - one of cameras, simulation; lidar_overhead: unknown group 'lidar' - one of cameras, simulation
```

That window lasted 15 minutes, 10:24 to 10:38 by the session's transcript,
from the save to `colcon build --packages-select arm_station arm_teleop`.
Nobody is known to have opened the icon then, and what the station does
with that error was not tried; the error itself was reproduced afterwards
from a copy of HEAD. CLAUDE.md's symlink row the other way round: there the
symlinked file needed something not yet built; here the copied code was too
old for the symlinked file. Change the reader first and build it, then save
the file it reads.

**A width probe of the ARM VIEW must open the drawer first.** `OpsView`
starts with the ARM VIEW retracted, and a retracted drawer's header widgets
are hidden, so the title row's `sizeHint()` counted the title alone: 122 px
for the gripper and the lidar, at HEAD and with the change, every case
alike. A number that cannot tell apart cases that must differ is measuring
something else. With `ops.arm_panel.set_retracted(False)` first, HEAD gave
386 (gripper) and 605 (lidar), and 605 plus SWITCH's 197 is the 802 in the
table above. Print the visible widgets beside the number, so the probe says
what it counted.

**`pytest.approx` does not compare a list of tuples, and its message says
nothing was wrong:**

```
E             comparison failed. Mismatched elements: 0 / 3:
```

`test_the_lens_is_the_simulation_views_with_more_pixels` failed that way with
every pixel right. `np.allclose` on arrays did it.

**A node-less launch file tests a substitution in seconds, and no preflight
sees it.** `$(equals ...)` gives the words `true` and `false`, and `$(eval)`
reads its text as Python, where both are undefined names. Written into
`robot.launch.xml` as `$(eval '\'pi\' if $(var real_arm) else \'sim\'')`,
caught on re-reading; the same expression in a file of only `<let>` and
`<log>`:

```
[ERROR] [launch]: Caught exception in launch (see debug for traceback): name 'false' is not defined
```

Quoted, `'$(var real_arm)' == 'true'`. The shipped expressions, copied by a
script out of `robot.launch.xml` and `lidar_views.launch.xml` into such a
file, gave `driver=sim scan_topic=/lidar/sim/scan` with the mock plugin and
`driver=pi scan_topic=/lidar/scan` with the real arm's. It starts no node,
and `ros2 launch <a scratch file>` matches none of `lib_sim_procs.sh`'s names.

**A private rig that leaves out the preflight's names does not block the
station.** `run_robot.sh` refuses while anything matches
`STACK_PUBLISHER_EXES` or `STACK_PUBLISHER_PY` (`scripts/lib_sim_procs.sh`):
`robot_state_publisher`, `static_transform_publisher`, `ros2_control_node`,
teleop's nodes, `mycobot_bridge`, and `ros2 launch arm_bringup` or
`arm_hardware`. D-054's end-to-end run (`lidar.md` s12) was a twin,
`ros2 launch arm_lidar lidar_views.launch.xml` and a probe that published
`/joint_states` and the lidar's `/tf` itself, from FK: none of those.
`kill_sim.sh`'s wider lists do name the twin's processes (`gzserver`, the
bridge, `twin_follower.py`), so the station may reap such a rig, which loses
the run, not the station. With teleop in it, it is a stack again, and needs
the user's go-ahead (CLAUDE.md).

### Lessons from assisted mode's controls and the tag placer (2026-10-30)

**`QTest.mouseMove` made no move event offscreen.** `test_tag_placer.py`'s
drag pressed, moved and released with `QTest`, and the square never moved:

```
E       assert (0.0, 0.0) == approx((8.0 ±....0 ± 5.0e-01))
```

Sending the three events to the widget did it, through its own handlers:
`QApplication.sendEvent(view, QMouseEvent(QEvent.MouseMove, at, Qt.NoButton,
Qt.LeftButton, Qt.NoModifier))`, the press and release the same way (the
test's `mouse`). Why `QTest` sent nothing was not looked into. A drag test
that calls the widget's own method (`place_at`) instead would pass with the
mouse code broken; this one presses where the square is drawn.

**A colour set in code was not drawn, and only a grab said so.** PATH's GO
TO row was given a tint with `QListWidgetItem.setBackground`. In a grab
under `space.qss`, whose `QListWidget#waypointsList::item` rule sets padding
and a border but no background, the row had no tint. The line came out,
rather than staying "to be safe" (CLAUDE.md's expectation row). Whether
that rule is what stops it was not checked. Look at the picture before
describing a colour.

**A search cut off with `| head` said a log did not exist.** The operator
reported the real arm jittering as it neared a tagged cube. The station's
own logs were gone: `/tmp/arm_station_*.log` goes with a restart (`uptime
-s`: 2026-10-30 19:07:34). A search of `~/.ros/log` for teleop's
assisted-mode lines, piped through `| head`, printed ten files, all test
runs, since pytest leaves a log for each node it makes (24 to 30 a run,
counted 2026-10-31), and the next searches looked only from 12:00 on. So
the operator was told no log had survived, and given a cause argued from
the code. The run was there all along:
`python3_40201_1793366375459.log`, 43 re-plans. It came up the next day
only because a draft of this paragraph said "the only ones were test runs",
and checking that summary word meant listing them all by process. A
search's silence is a finding only if the search was whole: count first
(`| wc -l`), and tell the station's teleop from a test's by `camera_frame
is empty` in its log. `tag_objects`' log did go with `/tmp`, and with it
where the cube was placed, which is what would have said why it moved.
And `~/.ros/log` holds too many files for a glob:

```
/bin/bash: line 1: /usr/bin/ls: Argument list too long
```

`find ~/.ros/log -maxdepth 1 -name 'python3_*' -newermt '2026-10-30 12:00'`
lists them.

**Read the state the arm was in before naming the cause.** The refusal
"the arm cannot point straight down above tag_501" came 88 s after a
`holding: gripper_finger_left would go 21.89 mm through the +x wall`
warning, so the walls looked like the cause. The same log said the
operator had switched the enclosure OFF in between. A probe on the
station's URDF, walls on and walls off, gave the same answer both ways:
reach. Pointing straight down, the tcp reaches nothing 0.295 m out
(`assisted-mode.md` s11).

**A fixed ladder of fallbacks hides how far over the limit a step is.**
Forward and back first tried each step at 1, 1/2 and 1/4, and moved at a
quarter of the stick's speed. An offscreen probe printed each try's joint
steps: the full step wanted joint 3 at 2.8 times its ceiling, so 1/2 failed
too and 1/4 was the first to pass. Scaling the step by the ceiling over the
worst joint, as the IK ladder's velocity rescale does, gives about 0.35 of
it. Compute the scale from the limit; a ladder only says which rung passed.

**A measure the input can move by itself proves nothing.** The first probe
of that jitter (`assisted-mode.md` s14) counted how far the tcp moved away
from its stop: 204 mm with a target shifting +/-6 mm, 0 with a steady one.
But a stop that shifts sideways makes any arm "move away" from where the
stop was. A sideways shift cannot move the height, so the second probe
counted upward motion: 3 mm in all going straight down, which threw out the
explanation behind the probe for that case, and 60 mm on the tilted
approach, which kept it. Choose the quantity the cause under test moves and
the input does not.

### Lessons from the cameras window following the arm (2026-10-31)

**A Qt slot connected after a cross-thread emit never hears it.** The bridge's
signals are emitted on the executor's thread, and `bridge.start()` is what
subscribes, so a latched message can be emitted while `station_app` is still
connecting slots. An emit reaches only the slots connected at that moment.
Measured with a thread and a `QCoreApplication`: a slot connected before the
emit ran on the main thread once the event loop started, and one connected
after it never ran. `/station/ready` is latched and the supervisor says it
only on a change, so `ScreenArmViews` is connected before `bridge.start()`,
and `test_the_station_listens_for_the_ready_before_it_subscribes` keeps it
there. Connect a new latched slot above that line.

**That looked like why buttons go missing, and where it was measured it is
not.** Six latched signals are still connected after `start()`:
`tool_changed`, `arm_power_changed`, `camera_pi_power_changed`,
`rest_pose_known`, `rest_result` and `assist_state`. They draw TOOL, TURN ARM
ON / OFF, SWITCH and ARM POSES, the very buttons the operator asked about. So
the real `station_app.main()` was started 8 times, offscreen, on domain 91
with localhost discovery and no Fast DDS profile, against a stand-in holding
latched `/station/arm/tool` and `/station/arm/power`:

```
wiring finished           140-154 ms after bridge.start() was called, all 8
latched messages arrived  574, 846, 1187, 1550 ms after it, in 4 starts
                          not within about 1.65 s, when the run ended, in 4
```

Every message that arrived found its slot. The margin is wide here, but the
station's own `ARM_DDS_PROFILE` was not measured, and why the arrivals grew
run on run was not looked into. What the operator saw has plainer causes:
`mycobot-hardware.md` s13, "What the station shows while it opens".

**Closed off, 2026-11-20, unmeasured as that day's cause.** The station
opened at 17:29:39 with `arm_power` already saying ON_SCREEN (17:29:24) and
tool `magnet`, both latched; `ros2 topic info -v` listed `station_gui`
subscribed to each, TRANSIENT_LOCAL and RELIABLE. An `xwd` of the
Operations window minutes later showed the ARM VIEW title row with ARM
POSES alone: no SWITCH TO REAL ARM, no TOOL, the two drawn by slots
connected after `bridge.start()`. Since 2026-10-31 the work between
`start()` and those connections had grown (`startup_controller.start()`,
D-072, among it); how long it now takes was not measured, because doing so
meant a second station GUI beside the operator's. So the bridge now keeps
the last value of each latched state signal (`KEPT_SIGNALS`), and
`bridge.connect_latched(name, slot)` connects, then hands the slot that
value. Every kept signal connected after `start()` goes through it, and
`test_latched_slots.py` holds the order (on HEAD's `station_app.py` its
source check lists all five kept signals connected plainly after
`start()`). Events (`rest_result`, `home_result`) are not kept: handing one
over twice would show its dialog twice.

**How to time a station's start without a stack.** Subclass `StationBridge`
and, in `start()`, connect recorders with `Qt.DirectConnection`: they run in
the executor's thread at the emit itself, where a normal connection would
report when the event loop got to it. Subclass `ShellController` to keep the
instance. Patch `QApplication.exec_` to note the time and schedule the quit
from inside, since a `singleShot` made before the app never fires (`sound.md`
s5). `exec_` is static in PyQt5, so the saved one takes no arguments:

```
TypeError: exec_(): too many arguments
```

**A negative control's harness can break its own unbroken run.** To load the
old `ScreenArmViews` it gave the class a do-nothing `station_ready`, and did
so whichever class it had loaded. The "unbroken" run therefore had the new
class with its method overwritten, and passed 2 of 11. Running the unbroken
side first is what showed it; patched only where the method is missing, it
passed 11, and the old class failed 10. Patch what is absent, not everything.

**A truncating write during a commit can ship the file EMPTY.** On 2026-10-31
the shared index was found holding `docs/station-decisions.md` as the empty
blob (`e69de29`), neither session having staged it. By the transcripts, an
edit script ending in `Path.write_text` on that file was started 130 ms before
the peer's `git commit --only` of it. `write_text` truncates, then writes. Reproduced in a
scratch repo with a 178 KB file, one rewrite within 12 ms of one commit
starting, 600 trials each way:

| Outcome | `write_text` | temp file + `os.replace` |
|---|---|---|
| commit has the old text | 398 | 415 |
| commit has the new text, index agrees | 57 | 78 |
| commit has the new text, index differs | 5 | 107 |
| commit has the new text, index EMPTY (2026-10-31's result) | 6 | 0 |
| **commit holds an EMPTY file** | **26** | **0** |
| git killed by SIGBUS | 108 | 0 |

So that morning's cause is very likely this, though one instance cannot be
proved after the fact. The right column shows why it can happen at all: with only
two versions of the file, 107 commits held the new one and an index the old, so
git reads the path twice in an `--only` commit, once for the shared index and
once for the commit. A truncate under it can also kill git, with signal 7
(SIGBUS, presumably from a mapped read; not looked into), and what that leaves
blocks the next command:

```
Bus error               (core dumped) git -c user.name=t -c user.email=t@t commit -q --only f.md -m "c$i"
```

```
fatal: Unable to create '.../gitrace/.git/index.lock': File exists.
```

Whether the Edit tool truncates was not measured. CLAUDE.md, "Two sessions
can share one checkout", has the rule.

**Race one event at a time.** The first two runs of that experiment had a
writer going flat out against a loop of commits. In the first, one crash left
an `index.lock` that stopped every commit after it. In the second, 272 of 300
commits failed for a reason nobody read, and the counts meant nothing.
One rewrite per commit, the outcome classified, and the repo put back between
trials gave the table above. A crash also leaves `_usr_bin_git.1000.crash` in
`/var/crash`, which can raise Ubuntu's problem-report box on the operator's
desktop: remove the one you made, having checked its `ProcCwd`.

### Lessons from SCAN OPTIONS and the ARM VIEW's floor (2026-11-02)

**A splitter child's title row is its floor.** The ARM VIEW and the mission
pane share a `QSplitter`, which will not drag a child narrower than its
`minimumSizeHint()`, and the ARM VIEW's is its title row of buttons. So a
wider button is paid for in how far the operator can shrink the ARM VIEW,
long before it stops fitting. Renaming LIDAR ▾ to SCAN OPTIONS ▾
(`502d6af`, the operator's request) added 63 px to the row, and after a
restart the operator said: "now the window for the 3d arm view cannot be
manually shrunk". Measured afterwards offscreen, `OpsView` alone at
1920x1080 in the theme, the drawer opened, the lidar fitted, Automatic, on
the screen arm (SWITCH TO REAL ARM):

| Title row | ARM VIEW at an even split | Smallest it drags to | Room to shrink |
|---|---|---|---|
| LIDAR ▾, ARM POSES hidden (as before `56f003e`) | 948 px | 709 px | 239 px |
| LIDAR ▾, ARM POSES shown | 948 | 828 | 120 |
| SCAN OPTIONS ▾, ARM POSES shown (the station now) | 948 | 891 | 57 |

SCAN MODE ▾ with ARM POSES shown: 869. The mission pane's own floor is 341.

**The width probe measured a state the operator was not in.** `502d6af`
said the new row "fits with 150 px over" at 1920x1080, in a code comment,
`lidar.md` s16 and its commit message. Its probe set the tool, the mode,
the scan and the arm, and never made the control panel ready, so ARM POSES,
which shows on the screen arm since `56f003e` (another session's, committed
earlier that evening and already in the install), stayed hidden. The probe
printed the visible widgets, as the 2026-10-31 lesson above says to, and
ARM POSES's absence was there in the printout, unread: the list was checked
against what the change touched, not against the operator's screen. Read a
probe's printout against what the operator sees, and when another session
has just changed the same row, start from their commit. And for a splitter
child "fits" is the wrong question: ask how far it still shrinks.

**Open, FORWARD-LOOKING: let the title row wrap.** The fix in hand when this
was written: a flow layout for the row, so its buttons go to a second line
when the ARM VIEW is dragged narrower, and its floor becomes the widest
single button. Not built, not measured.

### Lessons from the missing TOOL dropdown (2026-11-02)

*Not solved; what was measured is marked.* The operator, with the station
opened at 19:29 on the screen arm: "the toggle for changing the arms end
effector is gone". TOOL is hidden as the ARM VIEW is built and shown by
`OpsView.set_tool` alone (`views.py`), from arm_power's latched
`/station/arm/tool`.

**Measured, from outside the GUI, between 19:33 and 19:40:** arm_power held
`flexible_gripper` on `/station/arm/tool`, and `station_gui` was subscribed
to it, TRANSIENT_LOCAL (a waiting rclpy listener on domain 16, and
`get_subscriptions_info_by_topic`). So the tool was there to be had. Whether
that GUI ever passed it to `set_tool`, nobody can say now:

- the GUI keeps no log. Its stdout is the terminal that started it, and its
  ROS log file (`~/.ros/log/python3_<pid>_*.log`, found through
  `/proc/<pid>/fd`) was 0 bytes;
- whether TOOL was back after the station was reopened at 19:44:40 was not
  asked;
- which code it ran was half checked: the tree was clean when this session
  started, about 19:32, and `station_app.py` in `install/` matched `src/`
  before 19:40, but `views.py` was not compared before a peer's build
  replaced `install/` at 20:42.

**The latched-slot race was taken for the cause, and told to the operator as
"very likely", before the lesson that had measured it was read.**
`bridge.tool_changed` is still connected after `bridge.start()`
(`station_app.py` lines 552 and 609, `start()` at 482), and so are
`camera_pi_power_changed`, `rest_pose_known`, `assist_state`,
`scan_progress`, one slot of `mode_changed` and four of `arm_power_changed`.
"Lessons from the cameras window following the arm", above, measured that
race on 2026-10-31 against this very dropdown: wiring done 140-154 ms after
`start()`, the latched messages 574 ms or later, every one heard. This
session read `station_app.py`'s own comment on the rule, grepped the tests
and the roadmap, wrote a reproduction (never run), and found the measurement
only while writing these lessons. `grep -rn "bridge.start()" docs/` finds
it. What that measurement left open is still open: the station's own
`ARM_DDS_PROFILE`, and a start on a host busy starting the rest of the
station. Measure those before moving `bridge.start()` for this.

**Re-sending the tool on the live graph was refused.** A `flexible_gripper`
request on `/station/arm/tool_request` makes arm_power log "already the
tool" and publish it again (`_change_tool`), moving and restarting nothing,
and TOOL appearing on it would have shown that the GUI had missed the first.
The permission check refused it:

```
Permission for this action was denied by the Claude Code auto mode classifier. Reason: [Modify Shared Resources].
```

Listening on the same graph was allowed. Ask the operator, in text, before
publishing anything on the station's domain, a no-op included.

### Lessons from greying SWITCH and the screen arm's poses (2026-11-02)

`56f003e`: SWITCH TO REAL ARM stays in the ARM VIEW's title row, greyed
with the reason in an amber line under the row unless the real arm is on,
and on the screen arm ARM POSES' GOs go to the real arm's poses while its
SETs are greyed under "Real arm only: ..." (D-028, D-035 and D-044's
notes). The SCAN OPTIONS lessons above start from it.

**A reason in a folded pane is not on screen, and the station opens with
two panes folded.** The operator, with the real arm on its way up: "it used
to say somewhere that the real arm was powering up when it was still
turning on (or pleas wait or something) but now i dont see that anymore".
Three things added up to nothing in sight:

- SWITCH was hidden in every state outside POWERED, so the one button about
  the real arm went away while it came up.
- The CONTROLS' line about the arm's power (`ARM_POWER_STATUS`) is hidden
  while they are folded (`ControlPanel.set_collapsed`), and they open folded
  since `5c064c0` (2026-10-15, the welcome page).
- UNKNOWN, while arm_power reads the plug as the station opens, had no text
  there, and adds nothing to the log (`log_model.ARM_POWER_EVENTS`): 47.3 s
  that evening, from `arm power: UNKNOWN` at 19:28:58.76 to
  `the arm's plug reads ON` at 19:29:46.06, in
  `/tmp/arm_station_arm_power.log`.

Which earlier screen the operator remembered was not established. The new
line is in the ARM VIEW, and the ARM VIEW is tucked away as the station
opens too. Measured offscreen after the change, `OpsView` from `src/` at
1600x900:

| Layout, arm state | ARM VIEW's line | CONTROLS' line |
|---|---|---|
| as the station opens, UNKNOWN | hidden | hidden |
| as the station opens, STARTING | hidden | hidden |
| ARM VIEW out (CHOOSE A MISSION), STARTING | shown | hidden, folded |

So the welcome page still says nothing while the arm is checked (UNKNOWN);
the roadmap has it open. STARTING does add a log entry, and whether the
log's one-line strip shows it as the station opens was not checked. It is
the 2026-10-20 lesson "A button moved to another panel is on screen at
other times" again, for a line: check when the place you write to is in
sight, starting from the layout the station opens with.

**"It fits" was the wrong check for the title row.** This session's render,
in the station's stylesheet at 1600x900 with the lidar fitted on the screen
arm, read the row as needing 647 of the 691 px it had, and stopped there.
What showing ARM POSES on the screen arm cost is in the SCAN OPTIONS table
above, at 1920x1080: the ARM VIEW's smallest drag went from 709 to 828 px,
before SCAN OPTIONS took it to 891. For a splitter child, ask how far it
still shrinks.

**A hidden QAction says it is disabled.** Since this change ARM POSES hides
its GOs until the controls can send and a mode is said. A test from before
it, that GO TO REST POSE ungreys once a rest pose is known, never readied
the controls, and failed on code that was right:

```
E        +  where False = <built-in method isEnabled of QAction object at 0x7f65b6ae45f0>()
```

Measured afterwards with Qt 5.15.13 and PyQt 5.15.10, offscreen, one
`QAction` in a `QMenu`:

| Steps | `isEnabled()` |
|---|---|
| new | True |
| `setVisible(False)` | False |
| then `setEnabled(True)`, still hidden | False |
| then `setVisible(True)` | True |
| `setEnabled(False)`, hidden, shown again | False |

Hidden, it reports False whatever it was set to; shown again, it reports
what it was set to. `test_rest_pose.py`'s `with_controls` readies the
controls before a test asserts on a GO. And `trigger()` fired the action
while it was both disabled and hidden (the 2026-10-20 lesson, "Qt 5.15's
`QAction.trigger()` fires a disabled action", was for one only disabled).

**A click "on" a hidden menu item lands on the first item shown.** A
hidden item's `actionGeometry()` is at 0,0 and 0x0, and its centre is the
menu's top-left corner, where the first visible item is. Measured on
`OpsView`'s ARM POSES with the GOs hidden (controls ready, no mode said):
on the screen arm, GO HOME's centre is on the greyed "Real arm only: SWITCH
TO REAL ARM first"; with the real arm connected it is on SET HOME, live,
which asks for the PIN and then a yes or no, and an offscreen test that
opens a real modal box waits on it (the `importlib.reload` trap above). So
`click_in_the_menu` asserts `action.isVisible()` before it clicks.

**A parameter the node does not declare is dropped without a word.**
CLAUDE.md's "goes live before what it needs is built" row has the incident:
`robot.launch.xml` (symlinked) and `arm_stack.sh` (run from the tree) were
live 19.6 minutes before `cartesian_teleop` was built, and the screen-arm
teleop started at 19:54:45 was given the real arm's `park_store` with
`park_store_read_only: true`, a parameter its installed code did not have.
Nothing said so. Measured afterwards on domain 119, localhost: an rclpy
node that declares only `park_store`, given a params file holding both,
warned of nothing, exited 0, and its `has_parameter('park_store_read_only')`
was False. What found it was the running node's own command line:

```bash
tr '\0' '\n' < /proc/<pid>/cmdline
```

lists a `/tmp/launch_params_*` file after each `--params-file`, holding what
the launch gave the node. Read at 20:01, they held the flag, and
`~/.config/arm_station/rest_poses.yaml` still had its 14:39:48 mtime, so
nothing had been written. A flag that keeps something
safe does so only in a node checked to declare it: build the node before
the launch file that hands it the flag goes live.

**Check a launch substitution without launching.** `robot.launch.xml` now
chooses the teleop's poses with `$(if $(or ...))`. Evaluated directly, with
ROS sourced:

```python
from launch import LaunchContext
from launch.frontend.parse_substitution import parse_substitution

ctx = LaunchContext()
for real_arm, poses in (('true', 'false'), ('false', 'true'), ('false', 'false')):
    ctx.launch_configurations.update(real_arm=real_arm, real_arm_poses=poses)
    subs = parse_substitution('$(if $(or $(var real_arm) $(var real_arm_poses)) YAML ENCL)')
    print(real_arm, poses, ''.join(s.perform(ctx) for s in subs))
```

It printed `true false YAML`, `false true YAML` and `false false ENCL`.

**An existing test held what the change forgot.** The first `arm_stack.sh`
change gave every mock stack the real arm's poses and store, a development
machine's too, and `test_station_launcher.py` failed:

```
E       AssertionError: assert ['real_arm_po...t_poses.yaml'] == []
```

Its docstring says why: "A development machine with no tool set runs the
mock stack as before." The poses now go only with `ARM_END_EFFECTOR` set,
as the station sets it. Read a failing test's docstring before changing
what it expects.

**Three traps written here, hit again.** `set -u` before sourcing ROS
(`AMENT_TRACE_SETUP_FILES: unbound variable`, "Lessons from mission
lighting" above); flake8's D205 fixed into `ament_pep257`'s D213, in the
order "The linters disagree with each other" describes; and the
negative-control copy of `arm_teleop` with no sibling packages beside it
(`FileNotFoundError` at collection, CLAUDE.md's row). The first two were
fixed from the message without a grep, a re-run each. The third was caught
as before, by running the unbroken copy first: with the siblings symlinked
in it passed 4, and with the read-only guard taken out (`if False and
self.park_store_read_only:`) the same 4 gave 2 failed, 2 passed, the two
failures the read-only tests.

### Lessons from the gripper's OPEN and CLOSE (2026-11-05, D-059)

`d8b5938`: the gripper's slider in CONTROLS became two hold buttons, OPEN
and CLOSE, whose words follow the tool (`docs/station-decisions.md` D-059).

**The button column had no room for one more row.** At the station's
1260 x 350, offscreen in its stylesheet, the pair in the column made it need
310-323 px against a viewport of 299, and the vertical scroll bar came on
in every mode; `test_at_the_stations_size_nothing_needs_scrolling_to`
caught it. Where the slider was, beside the sticks, nothing scrolls, and
Point the head still fits beside the buttons, by 7 px.

**How narrow before it scrolls sideways, as a probe.** Step the panel's
width down 4 px at a time and stop at the first width where
`scroll.horizontalScrollBar().isVisible()`. Point the head: 892 px at HEAD,
908 with the pair in a stick's box (10 px sides), 896 with 4 px sides.
`test_too_narrow_puts_the_buttons_under_the_sticks` resizes to 900, between
the first two, and failed until the sides came in.

**HEAD measured from a copy, not a stash.** The 892 came from
`git archive HEAD src/arm_station src/arm_teleop/config` unpacked in a
scratch folder, with the probe's `sys.path` entry, its contract path and its
`'/src/arm_station/' in arm_station.__file__` assert pointed at the copy.
The working tree was never touched: CLAUDE.md's "negative control done in
the tree" row.

**A lit button is bold, and bold is wider.** "Record scan" measured 108 px
plain and 118 lit, so the pair's width (124) is set by the lit word, and
`test_every_word_fits_its_button_lit_or_not` tries every tool both ways.

**The lit Magnet on is the board's word, not the magnet's.** The same day
the board answered every command from the station while the magnet did
nothing: a loose wire (`electromagnet.md` s9).

**Two rows of CLAUDE.md's trap table, hit again.** `test_magnet_teleop.py`,
run from `src/arm_teleop`, imported the installed `arm_hardware` and failed
on a name only `src/` had, until it was built (the copy-install row). And
`robot.launch.xml`, symlinked, named `magnet_driver`'s new backend about 7
minutes before the installed driver knew it (the symlink row); the station
was closed. The session's second launch change, `lidar_teleop`, was built
first.

### Lessons from the panel's speakers (2026-11-05, D-060)

**A `run_station.sh` that is running reads an edit made in place.** The
operator's station was open, from `bash .../scripts/run_station.sh`, and
that bash held the script open (`ls -l /proc/<pid>/fd`: `255 ->
.../scripts/run_station.sh`). Bash reads a script as it goes, and resumes
at a byte offset, so a file rewritten in place under it runs from the
middle of a line. Measured in a scratch folder: a 4-line script asleep on
its third line, rewritten with one comment line added above, printed

```
./inplace.sh: line 4: bove,: command not found
```

then ran its first `echo` a second time. The same script replaced by
rename (`os.replace`) ran as it began: the old bash keeps reading the old
file. So `run_station.sh` (and `lib_sim_procs.sh`) were written by rename,
the recipe CLAUDE.md gives for shared files, which keeps the mode with its
`chmod`. The Edit tool's way of writing was not checked: do not use it on
a script that is running.

**Count what the edit says, comments included.** One gate fired on a
miscount (`panel_player.py` three times in the new `run_station.sh` text,
twice in its comment, expected 2) and one on the forbid-check
`"'the panel program" not in t`, which the new default argument
`what='the panel program'` holds. Both stopped before writing.

### Lessons from the lidar cloud's paused start (2026-11-05)

`f64893f`: `cloud_builder` starts paused until Record scan (`lidar.md`
s12, "Paused at the start", whose lessons are the lidar's own).

**A negative control against the installed copy, with nothing copied.**
`arm_teleop` is copy-installed, and its installed `lidar_teleop.py` was
byte-identical to HEAD; this printed nothing:

```bash
diff <(git show HEAD:src/arm_teleop/arm_teleop/lidar_teleop.py) install/arm_teleop/lib/python3.12/site-packages/arm_teleop/lidar_teleop.py
```

So the edited test file, copied alone into a scratch folder and run from
there, imported the installed module: a run against HEAD. A `conftest.py`
beside it said which file loaded:

```python
def pytest_sessionstart(session):
    import arm_teleop.lidar_teleop as m
    print('LIDAR_TELEOP_FILE', m.__file__)
```

Run with `-s`, it printed the `install/` path, and the new toggle test
failed as it should (`[False, False, True]`). It works only before the
build, and only for a copy install: `arm_lidar` is egg-linked to `src/`,
so its control was the copy recipe above, unbroken copy first.

**A node's own `__init__`, with no ROS graph.** `test_cloud_builder.py`
joins no graph, and its `bare_node` skips `__init__`, so no test held a
parameter's default. `test_it_starts_paused_and_says_so` runs the real
`__init__` under pytest's `monkeypatch`: `Node.__init__` a no-op;
`declare_parameter` (returning its default), `create_publisher`,
`create_subscription`, `create_service`, `create_timer` and `get_clock`
set on the node's class; and `tf2_ros.transform_listener.TransformListener`
replaced in its module, since the node imports it inside `__init__`. A
callback that logs needs a `get_logger` set on the instance as well;
without it, measured on a copy:

```
AttributeError: 'CloudBuilder' object has no attribute '_logger'. Did you mean: 'get_logger'?
```

`raising=False` is not needed for an inherited method, though the first
version had it, untried: `monkeypatch.setattr` checks with `getattr`,
which finds it, and reads the class's own `__dict__` only to know what to
put back. Taken out on a copy, 51 passed; then out of the test.

**A half-run edit script measured nothing.** One probe script patched two
scratch copies, writing the first before asserting the second. That
assert fired (`node.get_logger = lambda: logger` is in `bare_node` too, 2
for 1), and the second copy's run, unpatched, passed and read for a moment
as "the line is not needed"; the traceback above the run said otherwise.
CLAUDE.md's "with two files, assert both before writing either", re-hit on
copies, and redone with an anchor only the new test holds.

### Lessons from the adaptive gripper's TOOL entry (2026-11-06, D-063)

`docs/adaptive-gripper.md` s5 and s6 have the numbers.

**A QComboBox is as wide as its widest item, whatever its size policy.**
`AdjustToContents` and the default measured the same, to the pixel, in
every state probed: naming both grippers would have cost the ARM VIEW's
title row 59 px with every tool, the lidar's included. Only overriding
`sizeHint` and `minimumSizeHint` changed it (`ToolBox`, `views.py`). And
`horizontalAdvance` is not what Qt sizes by: the first override came out
2 px wider than a plain QComboBox holding the same text, unstyled, and the
test that compared them said so:

```
E       assert 164 == 162
```

With `fm.boundingRect(text).width()` and a height of
`max(ceil(QFontMetricsF.height()), 14) + 2` before the style's
`sizeFromContents`, which is Qt 5's `recomputeSizeHint` as remembered (its
source was not re-read), the two agree: the test holds them equal.

**Reproduce the recorded number before measuring a new one.** The probe's
first lidar row read a 748 px floor at HEAD, against 2026-11-02's 891:
scan mode was never set, so SCAN THE ROOM, which shows only in Automatic,
was not in the row. Set, HEAD gave 891 and 57 px to spare, the lesson
above's numbers, and only then were the new ones read. The probe printed
the row's visible widgets with their widths beside each number.

**A negative control for a symlink-installed package, with nothing in the
tree touched.** `arm_description` is symlinked, so the tests read the tree
whatever is built. A copy of HEAD's description in a scratch prefix, put
first on `AMENT_PREFIX_PATH`, is what `get_package_share_directory` and
xacro's `$(find ...)` then find:

```bash
mkdir -p $S/neg/share/ament_index/resource_index/packages && touch $S/neg/share/ament_index/resource_index/packages/arm_description
git archive HEAD src/arm_description | tar -x -C $S/neg && mv $S/neg/src/arm_description $S/neg/share/arm_description
AMENT_PREFIX_PATH=$S/neg:$AMENT_PREFIX_PATH python3 -m pytest -q test/test_adaptive_gripper.py
```

Print `get_package_share_directory('arm_description')` in the same shell
first, to be sure which copy loads. Against HEAD the new fitting tests and
the PARK test failed, 3 of 22. The same prefix, holding an edited copy,
measured the other fitting (+45 deg) without writing it into the tree.

### Lessons from Forward and back on the real arm (2026-11-10)

The sections named here are `docs/assisted-mode.md`'s; its s16 has the
numbers.

**A control that waits for a state needs a test with whatever resets that
state.** Forward and back (s12, 2026-10-30) acts only at an arrived leg
(`if leg.arrived`), and following a moved target (s6, 2026-10-29) makes a
new leg, un-arrived. Each was tested on its own: three tests pushed
Forward and back, none after a shift, and the one that shifted the target
after arriving checked that it planned again and went there. In the sim
nothing moves but what is held (s6: the end-to-end flight planned again
0 times). On the real arm the leg was planned again 16 times in 41 s and
Forward and back did nothing. s14 (2026-10-30) had measured the same
re-planning and proposed the sphere so that "Forward and back does the
rest", and nowhere says the re-planning already stopped it. Before
shipping a gate on a state, grep for what writes it (`self.assist_leg =`)
and test the two together.

**A new axis reached the screen and not the gamepad.** s12 put
`assist_approach` in `joy_contract.yaml` and the on-screen scheme;
`f310.yaml` and `panel.yaml` got nothing. `test_gamepad.py`'s
`test_every_axis_it_drives_has_an_on_screen_control` checks gamepad to
screen only, so the other direction passes whatever is missing. When a
semantic goes into a mode, grep every file in `resources/gamepads/` for
that mode. Nothing checks it yet.

**"Joystick" is the operator's word for the on-screen slider too.** s12's
request, "add a forward/backward joystick like in point the head to the
assisted pane", was the CONTROLS slider, and the F310 was plugged in that
night. The log cannot say which was used; both were broken, so both were
fixed.

**A negative control's "off" for a `<=` threshold must be a value the
measure cannot reach.** To bring the old rule back, the radius was
patched to 0: the probe moved 8.2 mm, as with 3 cm, and the new test
passed. An arm exactly at its stop is 0.0 m from it, and 0 <= 0. At -1
the old rule came back: 0.0 mm, phase travelling. Run on its own, the 0
would have said the fix changed nothing.

**A doc's section number is claimed like a decision number: by committing
it.** This session and the PATH session both meant to write "section 15"
of `assisted-mode.md`. The collision session saw both claims in its
messages and said so; the PATH session committed its s15, and this one
took s16, before writing a line of the doc. Its code comments already said
"s15", and were changed before the commit.

### Lessons from greying SIMULATION on the real arm (2026-11-10)

`c82a951`: the cameras window's SIMULATION is greyed while the real arm is
flown (D-039, amended 2026-11-10). The operator found the gap by a misclick:
Mars Sample Return, opened on the real arm, turned the window to SIMULATION
and started the twin.

**Two rules turned the same window, and each was tested alone.** D-038's
`SceneDirector` turns it to SIMULATION when a mission with a scene opens;
since 2026-10-31 `ScreenArmViews` turns it to follow the arm flown. Before
`c82a951`, `test_sim_scene.py` had a fake for each (`Director`, `Views`), and
no test used both, so no test asked what a scene mission does while the real
arm is flown. The new test wires the real `MissionPanel`, `CamerasPanel`,
`SceneDirector` and `ScreenArmViews` the way `station_app.py` does, and it
fails on a scratch copy with the lock taken out. When a second rule starts
turning something, test it together with every rule that already turns it.

**A fake that accepts every call cannot see their order.** The real
`CamerasPanel` refuses SIMULATION while it is locked, so the lock has to come
off before SWITCH TO SIMULATION's turn. `Views` recorded the turns and refused
none, so with the lock moved after the turn (mutation C, on the copy) its
`turned` list came out the same. Two tests caught it, 2 of the 20 that `-k`
picked: one list that records locks and turns in the order they come
(`calls == ['free', 'simulation']`), and the test with the real panel. Also,
the first rewrite of `Views` put the lock calls into `turned` itself, which
the existing tests compare whole (`v.turned == ['cameras']`). It was rewritten
before any run. A new kind of call gets its own record.

**`twin_scene: the default scene` in the twin's log does not prove the models
went.** `twin_scene` logs it after `_take_down`, and `_remove` ignores what
`_request` returns: Gazebo's answer, False on a refusal or after
`REQUEST_TIMEOUT_MS` (1 s). So the 17:49:09.698 line says only that the
removes were asked for. It follows the Mars line by 0.49 s, so no request in
between waited out its 1 s; that much comes from the code and the log
together, and the answers themselves were never recorded. A reproduction (the
roadmap's open item under Mission scenes) has to ask Gazebo directly: log
`_remove`'s answer, or ask the world which models it still holds after the
take-down.

**A log line that does not say which.** The roadmap's draft gave the sound
log's two lines as the mission "opening" at 17:49:06.16 and "closing" at
17:49:09.69. Both lines read `object sounds: a mission opened or closed`, and
which is which was inferred from their order. The same draft said "137 passed
in the two files", from the run before the wiring test was added; the next run
gave 138. Both were caught on re-reading before the commit (CLAUDE.md's "An
expectation written where a finding belongs").

**A lint baseline must strip each linter's own line format.** `arm_station`
runs no linter in its tests, so a new finding shows up only against the old
file's findings. flake8 prints `file:LINE:COL: CODE` and ament_pep257 prints
`file:LINE in ...`. Stripping with `s/:[0-9]*:/:/` removed flake8's numbers and
left pep257's, so every pep257 finding below an added line looked removed and
added again: 71 changed pep257 lines for `c82a951` against its parent, for one new
finding. This strips both, from `~/arm_ws`:

```bash
B=<a scratch folder>; mkdir -p $B/old $B/new
for f in arm_station/ui/camera_view.py test/test_sim_scene.py; do git show HEAD:src/arm_station/$f > $B/old/$(basename $f); cp src/arm_station/$f $B/new/; done
for v in old new; do (cd $B/$v && { ament_flake8 *.py; ament_pep257 *.py; } 2>&1 | grep -E ': [A-Z][0-9]{3}' | sed -E 's/:[0-9]+:[0-9]+:/:/; s/:[0-9]+ in / in /' | sort > ../$v.txt); done
diff $B/old.txt $B/new.txt
```

The `for f` list is the files changed. With `c82a951`'s five files taken from
it and its parent by `git show`, the diff showed one new D213 on
`set_simulation_locked`, in the same style as the file's other docstrings, and
one I100 reworded: the first out-of-order import is now `registry`, not
`scene`, so it is the same finding.

### Lessons from the real box's size, the radar and thinner margins (2026-11-10)

The printed tag's lessons are in `fiducial-tags.md` s7 (one name on two
objects; a tag held too close to the wrist lens), the radar's in
`sound.md` s10, "Reading them" (its distances are from the base, a card's
from the lens; a tag past its edge was drawn off the picture), and the
object sounds' first tuning in `sound.md` s9, "The levels".

**A box's size is copied into numbers that do not name it.**
`enclosure.yaml` went from +-0.30 m and 0.45 m tall to +-0.381 m and
1.067 m (`e048ed0`: the operator's recollection of 2.5 x 2.5 x 3.5 ft,
not measured). What reads the file followed it. Five places held the old
size as a number instead, and the tests found three of them:

- `radar/draw.py`, whose reach was a constant, 32 cm. The operator found
  that one ("radar scaling is off"); the radar reads the file now
  (`radar/node.py`, `enclosure_walls`), and the constant is only its
  fallback.
- The twin's scenery, put just outside the old walls: ground stars from
  0.34 m (`sim_scenes.py`) and backdrops from 0.36 m (`backdrops.py`),
  which would have stood inside the new box. No test failed for them; a
  grep of the twin's scripts for `0.3x` and `0.45` found them. Moved to
  0.42 and 0.44, the same gap.
- `test_blocks.py`, which copied +-0.30 and 0.45. It reads the file now.
- `test_sim_cameras.py`, which held the overhead camera above the
  ceiling. Under a 1.067 m ceiling it is inside; the simulated cameras
  were left where they were, and the test now asks for 0.55 m or more,
  and a see-through ceiling only while the camera is above it.
- `test_head_mode.py`'s JOINT_EDIT wall test, whose jog of joint 2 by +1
  met a wall only because one was near. At the new size +1 met nothing in
  800 ticks (probed), and -1 was stopped within 100.

When a size changes, grep for the numbers just past it, not only for the
file's name. The file is symlink-installed, live at the next station
start, so the operator was asked not to restart before the copy-installed
readers were built (the trap table's "goes live before what it needs is
built").

**A margin sits in tests that never name it.** `d48c457` cut `ee_margin`
from 0.05 to 0.02 and `body_margin` from 0.02 to 0.01, at the operator's
ask. Three `arm_teleop` tests failed, and none names a margin: the floor
lean stopped 24.3 mm up, over the tool point's new 20 mm floor, because a
link's bound was met first (probed); the rest pose was 4.4 cm under the
floor bound, not 5.4; and assisted mode picked up the 60 mm block its
refusal test used. Each new value was probed before its test changed, and
each test says why.

**Read the rule before choosing a probe's values.** That refusal's first
probe tried blocks 60 to 120 mm tall, guessing from the old 60 mm that
taller ones were refused, and none was. `assist.py` refuses a pick-up
whose lowest reach stays above the thing's top less `MIN_GRIP_DEPTH`
(8 mm): the jaws cannot get low enough round a SHORT block. Blocks 25 to
50 mm tall were refused (probed), and the test uses 40 mm.

**`pytest -k` matches a module's name, not only a test's.** That probe,
`test_probe_tall.py`, star-imported `test_assist` for its fixtures, so its
module held every `test_assist` test too, and `-k test_probe_tall` chose
them all, because each test's keywords include its module's name:

```
FAILED test_probe_tall.py::test_a_thing_the_jaws_cannot_get_far_enough_round_is_refused
```

```
1 failed, 47 passed in 10.97s
```

`'test_probe_tall.py::test_probe_tall'` ran the probe alone. Select a
probe by its node id, or name its file apart from its test.

**A function added under a name a local already uses.** `draw.py` gained
`reach(walls)` while `radar()` kept a local `reach`, the sweep's radius
in pixels. A name assigned anywhere in a function is local in all of it,
so the new call, above the assignment, failed:

```
UnboundLocalError: cannot access local variable 'reach' where it is not associated with a value
```

The radar tests caught it on their first run; the local is `reach_px`
now. Grep the module for a new name before adding it.

**The wall in teleop's "holding" line is the margin's, not the drawn
one.** The operator, the same afternoon:

```
it says arm at invisible wall when i dont see it touching in the 3d view (although it is clsoe)
```

Since the station's restart the teleop log held 13 stops, all one line:

```
holding: gripper_left_finger would go 1.32 mm through the +x wall
```

That wall is the body bound, then 2 cm inside the drawn wall, and nothing
draws it. The log answered it at once. A line in the ARM VIEW where the
arm stops was offered and not taken up; the operator asked for thinner
margins instead (above).

**The same words a second time, from no wall at all (2026-12-04).** The
operator, flying the real arm:

```
it will say arm is at the invisiable walls when it is clearly not...
```

The running teleop's log (found from its PID's open files, `ls -l
/proc/<pid>/fd`) held nine stops from 13:08:03 to 13:08:23, all one line:

```
holding: link4 would go 1.00 mm into wrist_camera_mount_base:flashlight. Aim the other way to back off.
```

That is the self check of 2026-11-30 (`arm-end.md` s7), not a wall.
`/arm_teleop/blocked` was one bit, so the strip told every hold as the
invisible wall. Teleop now also says which test held it
(`/arm_teleop/blocked_by_self`), and the strip says ARM WOULD BUMP INTO
ITSELF (D-013, amended). 2.7 s after the last stop the operator switched
the walls off, which switches the self check off with them
(`self_collision` rides the same switch). Read the `holding:` line before
saying which wall: twice now it has answered the report at once.

**A feature the log shows working can look missing.** The operator asked
for the radar to reset "whenever a new mission is clicked". It already
did: the station's log had the reset eight times, 17:49 to 17:53, and each
time #501 came back the same second, because the wrist camera still saw
it. Read the log for a feature asked for before building it again. The
RESET added that day says in its tooltip that anything a camera still
sees comes straight back.

**A test that holds a design the operator overturns.**
`test_the_loud_levels_sit_round_the_musics` kept the near level under the
music, on purpose. The report "too faint to be heard over the background
music until basically right next to the object" was that design, heard.
The test changed with the levels and says why.

### Lessons from one Forward and back in Follow a path (2026-11-11)

The sections named here are `docs/assisted-mode.md`'s; its s17 has the
change and the numbers.

**`-B` after `-m pytest` is pytest's argument, not Python's.** The
negative-control script ran `python3 -m pytest ... -B` for the unbroken
copy and eight mutations, and every run printed only

```
__main__.py: error: unrecognized arguments: -B
```

The output filter kept lines matching `error`, so each mutation's block
looked like a result. The unbroken copy, run first, is what showed it: it
should have said "100 passed". `python3 -B -m pytest` ran all nine, the
unbroken copy 100 passed and each mutation caught. The rule in this
section, run the unbroken copy first, caught a broken harness, not only a
broken copy.

**A peer's hunk went missing while two sessions edited one file.** The
contact-stop session was in `cartesian_teleop.py` at the same time, and
one of its five hunks vanished during this session's Edit-tool edits;
which write lost it is not known. The Edit tool's "the file had been
modified on disk since you last read it", on the first edit, was the
first sign of the peer; nothing here counted the peer's names after that
until the peer reported the loss. CLAUDE.md, "Write a shared file by
rename", now says to count them after every write.

**A background suite's count describes the code it started on.** The
full `arm_teleop` run began before a one-line flake8 fix and reported 920
passed and `test_flake8` failed. The commit cites the rerun on the final
code, 921 passed, 1 skipped, not 920 plus the fix assumed to pass.

**"Goes as Point the head's does" was a claim about two vectors.** Point
the head's Forward and back goes along the camera's line of sight
(`move_basis`), and assisted mode's along the tool's own axis. On the
station's description they are 0.0 deg apart (measured, `tip_to_camera`),
so s17 says it as a measurement; on another camera mount it would need
measuring again.

**The 2026-11-10 rule, "grep every gamepad file for the mode", applied.**
A grep for `assist_approach` across `src/` found every reader before it
was removed: the contract, the scheme, `f310.yaml` and four test files.
`code.yaml` (block code) and `panel.yaml` have no ASSIST at all. And
`test_in_follow_a_path_the_sticks_are_point_the_heads_with_no_trigger`
holds the F310's ASSIST sticks to its Point the head LT layer, so a change
to one fails until the other follows.

**Staging only your hunks without retyping them.** CLAUDE.md's recipe for
a shared file builds the staged copy as HEAD plus your edits, retyped as
old/new pairs. Here the shared file's `git diff HEAD -U3` was split into
hunks at `^@@`, each kept only if its changed lines held a name only this
session used (`ASSIST`, `_on_leg`, ...) and none only the peer used
(`contact_stop`), and a hunk holding both would have stopped it: 10 hunks,
5 and 5, none both. `git apply --cached --check -v` took all five (the
last three at an offset of -44 lines, the peer's lines above them). **Checked, not used**: the peer
committed first (`d7eb1e8`), leaving the file all this session's, and
`git commit --only` went in the same call as a gate on four shared
files' hunk counts against HEAD, zero `contact_stop` lines and an empty
index (`9a63ed2`). The lessons' own commit then used it for CLAUDE.md,
whose working copy held a peer's four hunks when the patch was made, and
its paragraph first said the commit had left them out. Read back after
the commit, they were already in HEAD: the peer had committed them
(`496474b`) between the patch and the commit. The claim was written
before the commit, an expectation where a finding belongs, and was
corrected by amending before anyone else committed. After a commit meant
to leave someone's edits out, `git log -2 -- <file>` says whether they
were still uncommitted when it ran.

### Lessons from the finish song (2026-11-11)

The feature is in `sound.md` s1 and D-033's amendment (`f534d47`).

**PyQt holds a bound method's object weakly: an object that is only
connected is collected.** A test helper made a `SoundDirector`, connected
its methods to a `MissionPanel`'s signals, and returned the panel. At
MISSION ACCOMPLISHED nothing arrived, and the test failed as if the code
were wrong:

```
E       AssertionError: assert '' == '/tmp/pytest-...a/music/b.mp3'
```

A probe that kept the director in scope got the finish song. Reproduced
alone the same day (PyQt5, the OptiPlex): a plain Python object whose
method was a signal's only hold on it, after `gc.collect()`, read
`alive=False, received=[]`; kept on the panel, `alive=True,
received=['x']`. The station is safe because `main` holds `sound` until
the app exits. A helper that builds and wires an object must keep it
(`panel.sound = sound` in `test_sound_station.py`'s `flown`).

**`git apply --cached --unidiff-zero` with a peer's hunks left out puts an
insertion low.** Three files held arm-ws-28's hunks beside this session's.
This session split `git diff HEAD -U0 -- <file>` into hunks, kept its own
by their old start line, and applied them to the shared index with
`--unidiff-zero`. `--check` passed for all three, and two were wrong:
`station_app.py`'s new `connect` line landed 1 line low, after
`mission_closed`'s connect instead of before it, and `station-contracts.md`'s
`complete.music` paragraph 5 lines low, after the `lander_game` paragraph
instead of after `music`'s. Each is the number of lines the left-out
hunks had added above it (1; and 2 + 0 + 3). A check after the apply
caught it: the working copy against the index held 5 hunks in
`station_app.py`, where the peer's 3 were expected.

Reproduced in a scratch repo: 20 lines, a peer's line added after line 2,
a change to line 10, and an insertion after line 15. Applied without the
peer's hunk, the insertion went after line 16, and the change landed
right. Only the pure insertions moved: every hunk that changed lines,
in the real files and the scratch one, landed where it belonged, and so
did `station-decisions.md`'s insertion, with no peer lines above it.
The three that moved fit
placement by the hunk's new-side line number, which counts the left-out
lines, less what the hunks applied before it added. That is arithmetic
on the results; git's source was not read.

What worked: HEAD's lines, with this session's hunks spliced in by HEAD
line number, last first. Two checks ran before `git update-index
--cacheinfo`: HEAD to staged changes exactly this session's lines, and
staged to working copy exactly the peer's (each a `Counter` of
`difflib`'s `+`/`-` lines). The `-U3` method above ("Staging only your
hunks without retyping them") places each hunk by its context. The same
scratch case, split from `git diff -U3` and applied into a copy of the
index, said `Hunk #1 succeeded at 7 (offset -1 lines)` and put the
insertion after line 15. A peer's line within 3 of yours puts both in
one `-U3` hunk, which that method's stop rule catches.

**The check ran after the write.** It read the index, so it ran after
`git apply --cached` had written all three entries. That was harmless
here, since `git reset -q -- <path>` puts an entry back. But a check that
should gate must come first: `GIT_INDEX_FILE=<copy of .git/index> git
apply --cached` applies into the copy and leaves the shared index alone
(tried in the scratch repo, real index empty after).

**HEAD moved between the staging and the commit, and the gate held.**
A peer's `d0cda96` landed between the first apply and the rebuild.
`git show --stat d0cda96` named none of this session's files, so
`station-decisions.md`'s index entry, built on the old HEAD, still held.
The commit then ran in a shell `if`, only with HEAD at `d0cda96`, the
index listing exactly the 24 recorded files, and `git diff --cached`
holding none of the three strings arm-ws-28 had asked about.

**The contracts' mission schema was a version behind, and nothing tests
it.** `station-contracts.md` s6 still said `schema_version: 5` at version
6, because D-053's waypoints never reached it. It now says 7 and shows both.
Nothing holds that section to `model.SCHEMA_VERSION`, so a schema bump has
to update it by hand.

### Lessons from the contact-stop switch (2026-11-11, D-066 amended)

**Half the isolation recipe, with the real arm flying on the same
domain.** The full `arm_station` suite, `2781 passed, 3 warnings in
129.63s`, ended at 11:20:49 by its log's mtime, so it ran from 11:18:39.
It was started with `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST` and
`FASTRTPS_DEFAULT_PROFILES_FILE` unset, copied from the session's narrower
runs minutes before, and the shell's `ROS_DOMAIN_ID=16`, which is the station's
(`ros.env`). LOCALHOST keeps discovery on this machine, and the station is
on this machine. The real arm's stack was up the whole time: the launch
from 10:57:00 wrote its `launch.log` until 11:21:28, with
`mycobot_bridge` writing poses in the window (`write 20.9 Hz`), and
teleop's own log has HOME at 11:20:04 and PARK at 11:20:38, neither a
button the test presses. `test_bridge.py::test_the_panel_reaches_the_arm_on_joy`
publishes axis 0 at 0.5 with button 6, HALT, held, and `_set_halted` logs
every change: the log's only HALTED near then is at 11:21:10, after the
suite. So the test's `/joy` did not reach teleop. Why not (LOCALHOST
against the station's SUBNET and wired profile?) was not measured, and
nothing says it would not the next time. Found only while writing these
lessons, on reading the warning in "Re-checked 2026-10-12" above. `ps -C cartesian_teleop,arm_power,mycobot_bridge,rviz2,ros2`
first, or a private domain as well: all three parts, or none of them
counts. `arm_teleop`'s suite was safe, its conftest setting domain 97 at
import, which is the fix `arm_station` still lacks.

**Teleop's log is not in `launch.log`.** The launch's log held one line
from `cartesian_teleop`, "process started with pid [4981]"; what it
said is in `~/.ros/log/python3_4981_*.log`, the per-node file
`gripper-handoff.md` already names. Take the PID from `launch.log`, then
read that file.

**A test that sends a safety setting latched names its own domain.**
`test_contact_stop.py` sends `set_contact_stop` false, LATCHED: on domain
16 a running teleop would take it, and no longer stop the arm on a hard
hit.
It calls `rclpy.init(domain_id=203)` itself, because the shell is the
part that gets forgotten (above).

**A peer's lost write showed as an AttributeError on a name just
added.** All 15 tests in `test_arm_contact.py` errored at the fixture,
`AttributeError: 'CartesianTeleop' object has no attribute
'contact_stop_pub'`. The second of five Edit calls, sent in one message,
was gone, and the other four were there. The tool's note after them said
the file was changed by a "PostToolUse hook ... (likely a formatter)";
another session was editing the same file (its side is in the section
above, and CLAUDE.md's "A rename does not save a peer's edit from
yours"). A test failing on a name you have just written: look for your
hunk before looking for a cause.

**`-q` and `-v` together count nothing.** `pytest -q -v ... | grep -c
PASSED` read 0 for a file of 13 passing tests: the two flags cancel, and
only `-v` prints PASSED. With `-v` alone, 13. A zero is a finding only
from a count that could have seen something.

**The latched test was broken on purpose once.** With the bridge's
`LATCHED` patched to a volatile profile, from a `-p` plugin whose autouse
fixture printed the patched module's path (the tree's `bridge.py`),
`test_the_choice_is_latched_for_a_teleop_that_starts_later` failed on
`assert arrived` (`1 failed in 5.78s`).

**A count stopped an edit before it wrote.** `contact_stop_off_action`
expected 8 in `mission_view.py` and there 7, four where the action is
made and three in its handler: a plain miscount, `git diff --stat`
empty.

### Lessons from the Volume slider (2026-11-11)

**`ament_pep257` reports on stderr: `2>/dev/null` makes every file read
clean.** A before-and-after lint table for the slider's twelve files ran
`ament_pep257 $f 2>/dev/null | grep -c ': D'` and printed no finding for
any of them (`0 -> 0` for the nine changed, `new -> 0` for the three new),
`bridge.py` included, which an unfiltered run minutes before had shown
full of findings such as:

```
arm_station/ros/bridge.py:1 at module level: D213: Multi-line docstring summary should start at the second line
```

Counted again on `bridge.py`: stdout 0, stderr 65, both together 65.
Nothing was written or said from that table. The recipe that gets it right,
`2>&1`, is in "Lessons from greying SIMULATION on the real arm" above ("A
lint baseline must strip each linter's own line format"), and was not
read: the lint check was improvised without grepping `docs/` for
`ament_pep257`, which finds it. CLAUDE.md's "Verifying with the wrong
tool": a probe that cannot tell apart cases that must differ.

**Measure the layout that ships, not the one that failed.** The slider
first went under the Flashlight slider, and
`test_at_the_stations_size_nothing_needs_scrolling_to` failed in all four
modes. The probe that said one row would fit read the left zone as 862 px,
in that stacked layout, whose vertical scroll bar was showing; as built,
side by side with no scroll bar, it is 876. The row's needs were first
written as sums, 637 and 777 px, with a 12 px gap assumed where the row
uses `GROUP_GAP`, 10; `sliders_row.minimumSize()` measured 635 and 775.
All three were in a code comment and `sound.md` s11 until a re-measure
before the commit.

**A reason given for not building was inferred.** The station was open
with the real arm connected, so the slider was left unbuilt, and the user
was told a copy-install build under a running station "can mix old and new
code in its later imports". Not measured. Read afterwards: the sound
node's lazy `from arm_station.sound.voice import SystemVoice` would get the
module already in `sys.modules`, the old one, so as far as its imports
go, a build changes nothing for that node until it restarts. A module the GUI imports for the first
time after a build would be new code beside old; whether a running station
does that, and whether it matters: not looked into. Asking before building
under a running station stands without the reason; the reason needed
"inferred".

**A lesson's own summary word was wrong.** CLAUDE.md's entry for this
session's three count gates was drafted as "`git diff --stat` empty each
time". For the second it was not: the file held the session's earlier
edit, and what showed nothing new written was `grep -c sliders_row`
reading 0. Caught on re-reading before the commit.

### Lessons from the message strip's X and timeout (2026-11-11, D-014 amended)

**The decision log was searched after the code it ruled out.** Asked to
give the mission list's messages "a duration ... and an x", this session
wrote a timeout for every message, a delete's UNDO included (30 s,
`UNDO_SHOW_MS`), tested it (`200 passed`), broke it on a copy, and ran the
whole `arm_station` suite on it (`2788 passed`), all started before
searching `docs/`. The first search, by the code's names (`undo_strip`,
`missionUndo`, `_show_undo`, "undo strip"), found nothing about the strip.
The second, by the word on the button, `UNDO`, found D-014, whose Rejected
list holds "A timed undo that disappears after a few seconds": a child
reading at seven would lose it before finishing the sentence. The UNDO now
never times out, D-014 is amended rather than overturned, and the operator
was told so and offered the timeout. No test held the rejection, so
nothing had failed; `test_an_undo_never_goes_by_itself` holds it now.
Before changing what a control does, grep `docs/` for the words on it as
well as its code names: the decision log is written in the operator's
words.

**A negative control quoted after its code had changed.** The commit
message said "with the timer start removed, the 4 timing tests failed".
That was measured on the first version, whose fourth was the 30 s UNDO's
test, gone by the commit. On the committed code, from `git archive HEAD`
into a scratch folder: `3 failed, 7 passed`
(`test_a_message_goes_by_itself`,
`test_a_new_message_gets_its_own_full_time`,
`test_the_pointer_on_the_strip_holds_it_up`). Found on reading the message
back after the commit, and amended before any push (`ae4a1f9`). The
`2789 passed` in the same message is from a run after the last code edit.

**The commit gate's counts were wrong, and it held.** It expected 12 added
lines in `station-decisions.md` and in `space.qss`, counted with
`^+[^+]`, which skips a blank added line: 11 and 10. And it expected 5
hunks in `mission_view.py`, where `-U0` splits a changed block at every
unchanged line inside it: 9. It printed `NOT COMMITTED`; the diffs, read
whole, held only this session's lines, and the next call committed with
the counts corrected. Expect what the counter's own rule counts.

**Hover is stubbed, not seen.** Offscreen Qt has no pointer, so
`underMouse()` is false there. `test_the_pointer_on_the_strip_holds_it_up`
replaces it on the strip's instance with a lambda, which
`_note_timed_out`, Python, calls. The test sees the strip held up while
the stub reads true and gone once it reads false, so the stub takes.
Whether a real pointer holds it on the station's screen has not been seen.

**Not built while a peer's files were in the tree.** At the commit, `git
status` showed another session's uncommitted sound files in
`src/arm_station` (`voice.py`, `object_player.py`, a new `volume.py`), and
`arm_station` installs as a copy, so a build would have installed them
half-done (CLAUDE.md, "Their build installs your uncommitted files"). No
build was made. The peer committed `22d126e` afterwards. At 22:20 the
installed `mission_view.py` still differed from `src/` and held no
`note_timer`: the icon does not have this change until `colcon build
--packages-select arm_station`.

### Lessons from the operator's names and controls pass (2026-11-11)

**A test of two equal lines used the real clock, so its lines were never
equal.** The MISSION LOG tells two history lines apart by identity (`is`):
two lines with the same words in the same minute are two lines, and a click
on the second must explain the second. The first test of it noted twice
through `LogStrip`'s default clock, `time.time()`, so the two `LogEntry`s
differed by microseconds and were unequal by `==` as well. A scratch copy
comparing with `==` passed all 29 tests. On one clock reading
(`clock=lambda: at`) the entries are equal, and the same copy failed 1. A
test of identity needs objects that are equal: it now asserts
`entry_at(0) == entry_at(1)` and `is not` before clicking.

**A menu icon painted at 20 px and drawn at 16 comes out half-grey.** The
station's menu draws icons at `PM_SmallIconSize`, 16 offscreen (measured
with the theme applied). The first tick box, painted at 20 px with a
1.6 px pen, was scaled down, and its lines came out two pixels wide in
`#8b94a3` where the theme's text is `#e2e8f0`. The pixel test, which asks
for more than 20 pixels within 40 of the text colour beside an unticked
line, found 0. Painted on a 16 px grid with 2 px lines on whole pixels
(and again at 20, 24 and 32 for a screen that scales), it passes. A
checkable action given a `QIcon` with an On and an Off pixmap is drawn
with the one its state picks: seen in a render, ticked beside the checked
line and empty beside the other.

**A wrapped QLabel under a stretched sibling gets one line.** With the
MISSION LOG expanded the history list has the stretch, and the help box
above it was 29 px high where `heightForWidth` asked 45 (700 px wide,
measured at HEAD and on the new code alike); collapsed it got its 45. Why
the layout gives it one line was not looked into. Setting its minimum
height to `heightForWidth(width())` on each resize and each new text
(`log_strip.FittingLabel`) gives it 45. The test's first version used the
test catalogue's short text, which fits one line at 300 px
(`heightForWidth` 24 against a line spacing of 23), and failed on the
fixed code at its own precondition, "the words fit on one line". Give a
layout test words that need the case, and assert that they do.

**A test's reason for a rule was not the code's.** `test_control_schemes.py`
let every mode in the mode list leave by the list, except One joint, which
it said "still need[s] a button, because the list does not offer them as a
way back". The list does offer Manual mode while in One joint, and
teleop's `_on_set_mode` takes any of its five modes from any mode (ASSIST
once the arm's pose is known), and `_set_mode` refuses only CARTESIAN
without `fly_the_hand`. So Done could
go, and the exemption with it. What is read and what is tested: JOINT_EDIT
to CARTESIAN through `/arm_teleop/set_mode` is driven in
`test_set_topics.py` (`test_a_held_stick_goes_faster_at_each_level_and_never_past_its_ceiling`),
and HEAD takes the same branch of `_set_mode`; JOINT_EDIT to HEAD through
the topic has no test of its own, and the station's side
(`test_single_joint_mode_has_no_done_button`) stops at the panel's
`mode_requested`. Nobody has left Single joint mode from the list on the
station yet. Read the handler before keeping a rule a docstring explains.

**The button words live in another package's install.** Head mode's
Horizontal, Downward and Free are the labels in `arm_teleop`'s
`joy_contract.yaml`. The `arm_station` tests read the contract from `src/`
(`contract_path(share_dir)`) and passed with the new words, while the
icon, which asks ament (`get_package_share_directory`), would have shown
Stay upright until `arm_teleop` was built. Build every package whose files
the change touched, not only the one whose tests ran.

**"When was it built" came from the wrong clock, and from a memory.**
Before building, the installed `joy_contract.yaml` read 11:14 and
`default.yaml` 11:15, and this session's memory said `9a63ed2` (one
Forward and back, which changes both packages) was "NOT installed".
Together they said a lone `arm_station` build would pair a new scheme with
an old contract. Neither held. An installed file keeps its source's mtime:
"I can't see the new feature" above says so (2026-10-13), and this
re-hit it. And `log/` holds `build_2026-11-11_11-47-54`, with
`arm_station` and `arm_teleop` in it, 18 minutes after `9a63ed2`'s
11:29:16. The `diff -rq` of each package against its install, run before
the build, settled it: `arm_teleop`'s code matched `src/`, and only the
contract differed. What is installed: `diff -rq`. When: the `log/build_*`
folder names. Not the mtimes, and not a memory.

**Lint in a package that runs none.** `arm_station` has no `ament_flake8`
test, and on the 17 changed `.py` files it printed 175 findings, nearly
all from before. Kept to the lines `git diff -U0` adds (each `@@ -a,b
+c,d @@` gives the added range; keep a `path:line:` finding inside it), 23
were left: docstring and import-order style that the package uses
throughout, and no line over 99. Run it with `2>&1`, as "Lessons from
the Volume slider" says for `ament_pep257`.

**Two icons of one outline read as one kind (2026-11-12).** The tick box
and the small window were both outlined squares 16 px across, and the
operator found them "very similar". What tells them apart now is shape and
colour together: a grey or green switch, wider than tall, against a blue
window with an arrow. The test reads the rendered menu, not the icons:
blue pixels only beside window lines, grey or green only beside switches.

**A stylesheet's `icon-size` does not reach a QMenu; a style does.** A
menu draws its icons at `PM_SmallIconSize`, 16 here. A 64 px test icon
was drawn 16 px wide with `QMenu { icon-size: 24px; }` in the stylesheet,
and 24 wide with a `QProxyStyle` answering 24 for that metric set on the
menu, the stylesheet's look kept (measured offscreen). Qt's documentation
says a base style handed to a `QProxyStyle` becomes the proxy's to delete,
so `icons.MenuIconStyle` is made with none, and `_mark_options` parents it
to the menu, as `setStyle` does not keep it.

**The scratch copy without its siblings, once more.** The negative
controls' first copy held `arm_station` alone, and the unbroken copy
failed 8: `FileNotFoundError` for `arm_teleop`'s `joy_contract.yaml`,
and missions whose scenes had no things (`arm_gazebo`'s). Each break then
added one failure, which read like a catch and was not yet one. With
every sibling package symlinked beside the copy, the unbroken copy passed
106 and each break failed 1.

### Lessons from the ARM VIEW's scattered labels (2026-11-11)

**A quirk noted and left became the user's bug.** The 2026-10-13 note
above gave the symptom exactly ("shows only `gripper`") and stopped at "Not
investigated further, and not fixed". A month later the user reported it
as "random words floating around in the 3d view". The cause took two of
RViz's source files, and the fix was a field the marker message already
had. When a library misdraws something, read its source at the installed
version before writing it down as a quirk: `dpkg -l` gives the version,
GitHub's raw files at that tag give the code, and `nm -DC --undefined-only`
on the installed library says whether the call is in the build you run
(`librviz_default_plugins.so` imports `MovableText::setSpaceWidth`).

**"14.1.23's source" was written before 14.1.23's file had been read.**
`a70e71b`'s message and the first version of the paragraph above said it
of both files. `text_view_facing_marker.cpp` had been read at the tag,
`movable_text.cpp` only on the `jazzy` branch. Read at the tag while these
lessons were written, it says the same (the constructor sets
`space_width_` from `char_height_`, and `setCharacterHeight` changes only
`char_height_`), and the installed `movable_text.hpp` gives
`charHeight = 1.0`. True, but by luck: a branch is not a version. Both
files were read through WebFetch, whose model quotes excerpts; what
settled it on this RViz was the probe below.

**A probe in the operator's own view.** The ARM VIEW draws
`/scene_objects/markers`, and with the real arm flown nothing published
there (no message in a 10 s listen). Four yellow text markers went there,
`tag 501 red block` at `scale.x` 0, 0.25, 0.4 and 0.6 of an 18 mm
`scale.z`, each with a 3 s `lifetime` and a DELETE at the end, and an `xwd`
of RViz's window (the recipe above, `("rviz2" "rviz2")`; 32 bits per pixel
here) 2 s in. At 0 it showed `red` alone, far right: the bug, reproduced,
which is what made the other three whole lines a finding. The user was
told in the message before it ran, not asked. A second probe, larger, at
(0.05, 0.22) m and 0.12-0.22 m up, showed nothing at all; why was not
checked (behind the back wall is a guess). A probe that shows nothing says
nothing: give it a case known to show.

**The Edit tool's "modified on disk since you last read it", with no
peer.** It came on this session's first edit of this file, which had been
read only with `sed` and `grep` in Bash, never with the Read tool, and
`git diff HEAD -U0` then held one hunk: the 19 lines just written.
CLAUDE.md calls that note, on a file you have not edited yet, someone
else's edit; here it was not. Read the diff before deciding whose it is.

### Lessons from two monitors (2026-11-16)

The user plugged a second monitor into the OptiPlex: DP-1 at x 0 (primary)
and DP-2 at x 1920, both 1920x1080 (`xrandr --listmonitors`). The station
already opened two windows, but both landed on DP-1 at 1280x800, one over
the other (`xwininfo`: client corners (116, 119) and (165, 168)). Now
`ShellController.show_all` gives each a monitor of its own, left to right,
and maximizes it there (`screens_for`, `StationWindow.show_maximized_on`).

**Mutter did not maximize a window asked before it was on screen.** Two
`StationWindow`s with a label inside, from a probe on the real display,
read 4 s after showing, with `WA_ShowWithoutActivating` so that they took
no focus from the station running on the same monitors:

| How | Qt's `isMaximized()` | Frame (Qt) | `_NET_WM_STATE` |
|---|---|---|---|
| `move()` to the monitor, then `showMaximized()` | False, both | 1280x837 at (320, 140) and (2240, 140) | no MAXIMIZED |
| `showMaximized()` alone | False, both | 1280x837 at (66, 32), both on DP-1 | no MAXIMIZED |
| `move()`, `show()`, `showMaximized()` 0.7 s later | True, both | 1854x1048 at (66, 32); 1920x1080 at (1920, 0) | `MAXIMIZED_HORZ, MAXIMIZED_VERT` |
| `show_maximized_on` as committed: maximize on the first expose | True, both | the same as the row above | `MAXIMIZED_HORZ, MAXIMIZED_VERT` |

DP-1's 1854x1048 is the monitor less Ubuntu's dock and the top bar; DP-2
has neither. `xwininfo`'s client corners sit 37 px (the title bar) below
Qt's frames in every row. The expose was
chosen over a timer because how long a window takes to map while the whole
stack starts was not measured. **Not tested:** a window allowed focus. Every
probe window was refused it, and whether that changes Mutter's answer to
the early maximize is unknown. The expose path works either way, since a
second maximize of a maximized window does nothing.

**Offscreen Qt maximizes either way**, so the suite cannot see the trap
above. `test_the_maximize_waits_until_the_window_is_on_screen` asserts the
order instead: not maximized when `show_all` returns, maximized after
events (two passes, in 20 of 20 offscreen trials). A copy calling
`showMaximized()` at once failed it, 1 of 15. Offscreen,
`normalGeometry()` keeps the place from before the maximize (x 322 and
2242 for the fake monitors at 0 and 1920), which is how the tests tell
the monitors apart.

**The order Qt lists monitors in is not left to right.** Here it listed
DP-1 first, which is also the left one, so a missing sort would have
passed on this desk. The tests list the right monitor first. Without the
sort, a copy failed 4 of 15; without the maximize, 2.

**Not yet seen:** the station itself, from the icon, on two monitors. The
probes were plain windows: no cameras, and no RViz adopted into the ARM
VIEW, whose resize after the maximize is unchecked.

**From the icon, 15:16:38 the same day**, after the build: cameras
maximized on DP-1 (client 1854x1011 at (66, 69)) and operations on DP-2
(1920x1043 at (1920, 37)), both `MAXIMIZED_HORZ, MAXIMIZED_VERT`
(`xwininfo`, `xprop`). The user: "seemed to work right". The operations
window was on WELCOME, so RViz in a maximized ARM VIEW is still unseen.

**"Part of the gui is cutoff on the new monitor", and nothing the
computer reports was.** The user's words after that start. Checked in
this order, and each said whole:

- `xwininfo`: each window inside its own monitor, as above.
- `xwd -id` of each window (32 bits per pixel, both): every edge drawn,
  BLOCK CODE and SHUT DOWN top right, MISSION LOG at the bottom, the PATH
  tab on the cameras window's right edge.
- The monitors themselves: both Samsung S24E450, with 1920x1080 their
  preferred mode and the one in use, so nothing is scaled between the
  computer and the panel. `strings /sys/class/drm/card1-DP-1/edid` gives
  the model and `head -1 /sys/class/drm/card1-DP-1/modes` the preferred
  mode, with no tool to install.

The one clipping in the captures was the small tiles under the cameras
grid, which cut their names: "Back-left corner - STANDBY" drawn as "left
corner - STA", "Back-right corner" as "ight corner", "Sound finder" as
"nd finder". Asked whether that was it, the user answered "nevermind, i
fixed it". At 15:23 the computer's side was as before: the same station
process (PID 32129), the same window geometry, the same `xrandr`, no
`~/.config/monitors.xml`. So what was cut off, and the fix, are not
known: they lay outside anything X reports. When every window measures
whole, the next suspect is what the monitor does with the picture, which
only the person in front of it can see. Ask before changing code.

**`xwd -root` cannot capture XWayland's screen.** It writes a 0-byte file
and says:

```
X Error of failed request:  BadMatch (invalid parameter attributes)
```

(`X_GetImage`, opcode 73.) Rootless XWayland's root has no picture, as
`grabWindow` found above. Capture each window with `xwd -id`; what the
monitor shows cannot be captured from X at all.

**A probe window refused focus asks for attention.** The probes'
`WA_ShowWithoutActivating` kept the keyboard on the running station, and
Mutter marked the left one `_NET_WM_STATE_DEMANDS_ATTENTION` in all
four probe runs, and the right one too in one of them. What that showed
on screen in the 4 s was not looked at.

**Which monitor was main followed the order they were switched on
(2026-12-04).** The user: "if i turn it on after the other monitor, it
will no longer show main view". On 2026-11-16 DP-1 was primary at x 0.
On 2026-12-04 Mutter's own answer (`gdbus call` to
`org.gnome.Mutter.DisplayConfig.GetCurrentState`) had DP-2 (serial
HCHKC00944) primary at x 0 and DP-1 (HCLK902735) at x 1920, with the
operations window on DP-1 (`xwininfo`), where on 2026-11-16 the cameras
window was. There was still no `~/.config/monitors.xml`, so Mutter had no
stored layout for the pair and (inferred) made one up each time the set
of monitors changed, with its primary at x 0. The dock and top bar move with the
primary, and so, through `screens_for`'s left-to-right order, do the two
station windows.

The fix is a stored layout: `~/.config/monitors.xml`, written by hand that
day with DP-2 primary at x 0 and DP-1 at x 1920, each monitor named by
connector, vendor, product and serial. A cable moved to the other port,
or a monitor replaced, will not match it, and the guessing comes back.
Its element names were checked against `strings` of the installed
`libmutter-14.so.0` (Mutter 46.2), where `layoutmode` is nowhere, so the
file has none; it parses with `xml.dom.minidom`. It was written by
hand, not through `ApplyMonitorsConfig`'s persistent method, because that
method saves only once someone confirms it on screen (as remembered, not
tried here), and the station was open. **Not yet seen:** Mutter reading
the file; whether it does before the next login was not checked. The
test is a boot with DP-1 switched on first: the dock should still come
up on DP-2. To move the main monitor or swap sides later, use GNOME
Settings, Displays, and Apply: that rewrites this file.

### Lessons from six cameras at once (2026-11-19)

The user asked for the cameras window to open showing six, with the six
cameras big. `DEFAULT_GRID_SLOTS` went from 4 to 6 (`ba0a0e6`); the
roadmap's "Six cameras at once when the station opens" has what changed on
screen.

**A new default turns a test that sets it into a no-op, and the test still
passes.** At four slots, `test_showing_more_pulls_them_back` set six and
found the strip empty; at six the set does nothing and the strip was empty
already. The same went for the dropdown test, a picture kept across a count
change, an enlarge kept across one, and the `six_at_once` case of the
same-size layout test. A fixture sized against the old default goes the
same way: with five cameras, `test_tapping_a_thumbnail_promotes_it` and
`test_a_press_and_release_without_moving_is_a_click` assert `'cam_4' in
panel.grid_ids()` after the tap, and at six slots that is true before it.
None of these failed; 9 others did, and those were the easy part. When a
default changes, grep the tests for the new value set explicitly, and for
fixtures counted against the old one. Here the strip tests ask for four
slots (`CamerasPanel(cams, grid_slots=4)`), and the count tests start from
another count.

**`THUMBNAIL_HZ` throttles nothing, and that was taken for no throttle at
all.** The module docstring said thumbnails repaint at `THUMBNAIL_HZ`, and
D-017 that it "throttles *painting*". No code has ever read it:
`git log -S THUMBNAIL_HZ -- src` gives one commit, the file's first. From a
grep that found it unused, the user was told every feed was "decoded at full
rate whether its tile is big or small", and the roadmap's draft had each one
"scaled at its full rate". Reading
`ros/bridge.py`'s `_on_camera_frame` before the commit showed
`CAMERA_DRAW_HZ` (15, since `11a6d76`) dropping each camera's frames before
the decode; the roadmap went in right, and the turn's last message to the
user said 15 a second. An unused throttle is not the absence of one: follow
a frame from its subscription to its paint before saying how often it is
drawn.

**Measure at the window the user has.** The first probe sized the cameras
view 1920x1080. The station's cameras window is 1854x1011 inside (the left
monitor less Ubuntu's dock, its top bar and the window's title bar,
"Lessons from two monitors" above),
and it holds nothing but the cameras view (`StationWindow`'s stack). There
the six tiles are 590x386 px, against 612 by 420-421 at 1920x1080. The
probe: `sys.path.insert(0, '<ws>/src/arm_station')` and an assert on
`arm_station.__file__`, then `CamerasView(registry.load('<ws>/src/arm_description'))`
with `load_stylesheet()`, `resize(1854, 1011)`, a frame into every tile,
three `processEvents()` passes, and `grab()`. For the LIDAR side,
`set_lidar_available(True)` before `set_group('lidar')`.

### Lessons from the warning while the arm moves by itself (2026-11-21)

The user asked for a warning to students while the arm goes home, the same
for the rest pose, with no PIN. `control_panel.AUTO_MOVE_WARNING`, an amber
box beside STOP for as long as teleop reports HOME or PARK (`15fe026`,
merged as `8d1c03a`).

**Above the controls, it moved STOP, and the test for STOP's place could
not see it.** The first place was a line under the CONTROLS title, over the
power line. Offscreen at the station's 1260x350, STOP's top-left went from
(899, 44) to (899, 83) in HOME and PARK: 39 px down, while the arm moves by
itself, which is when STOP is wanted. `test_stop_is_in_the_same_place_in_every_mode`
cannot see it: its `MODES` are CARTESIAN, HEAD, JOINT_EDIT and ASSIST, so
"every mode" leaves out HOME, PARK and SCAN. With the warning put back
above the controls (patched in memory), `test_control_panel.py` passed all
90. HOME, PARK and SCAN draw no sticks (the sticks zone hidden, measured),
so the left zone above Flashlight and Volume is empty there and level with
STOP. The warning went there, and STOP stayed at (899, 44) in all six
modes. `test_auto_move_warning.py` holds STOP's place in HOME and PARK; the
old test's list is unchanged. A test named "every" is a claim about a list:
read the list.

**A test that could not fail, found by breaking the code for it.**
`test_all_of_it_shows` (the label's `heightForWidth` within its height)
passed with the warning's font at 60 px, the break meant for it. A
word-wrapped QLabel in a layout gets the height its text needs, so what
failed was STOP's place and the box's top beside it. A height cap of 30 px
failed it. It stays, with the cap in its docstring as what it guards. Every
one of the file's 12 test functions failed under at least one break, each
patched in memory after collection, with a print that the patched module
was the tests' own (the commit message has the counts).

**Said to the user: the warning "goes away when the arm finishes or is
stopped".** Not when stopped. Teleop's `_tick` returns while halted, before
`_tick_home`, and the mode stays HOME, which the session's own new
`test_halt_holds_home_where_it_is` asserts (`arm.node.mode == MODE_HOME`
after the halt). So the warning stays while STOP is lit, and rightly: by
the code, STOP's second press lets the tick reach `_tick_home` again, and
the arm carries on by itself. It goes when the arm arrives, or when GO HOME
is pressed again (teleop goes back to its base mode). Found while writing
these lessons, and corrected to the user then. A behaviour described from
the design is a claim, and here the test that disproved it was the
session's own.

**A comment left behind by a move.** The constants' comment began "Said
under the title", written for the first place, and still said so after the
move beside STOP. `_draw_auto_move`'s docstring had been rewritten with the
move; the comment 300 lines above it had not. Caught on re-reading the
diff before the commit. When a widget moves, grep for every comment that
says where it is.

**`arm_teleop` lints and `arm_station` does not.** `test_park.py`'s new
docstring had its summary on the `"""` line, as `arm_station`'s files do
(`control_panel.py` had 30 pep257 findings at HEAD before the change), and
`arm_teleop`'s `test_pep257.py` failed it (D213) before the commit.

**From a worktree, only the package you `cd` into is the worktree's.**
Moved mid-task to a branch in `~/arm_ws_branches/` (the user, 2026-11-22),
the tests were run there. `python3 -m pytest` from the worktree's
`src/arm_station` imported `arm_station` from the worktree (`-m` puts the
current folder first on `sys.path`) and `arm_teleop` from
`~/arm_ws/build/arm_teleop/arm_teleop`, a link to `~/arm_ws/src`. So a
test that imports a sibling package reads the main checkout's copy. Put
every package the branch changes first, and print where each loaded:

```bash
export PYTHONPATH=<worktree>/src/arm_station:<worktree>/src/arm_teleop:$PYTHONPATH
```

with a pytest plugin (`-p`) whose `pytest_collection_finish` imports each
module and prints its `__file__`. Before the merge, `git merge-tree
--write-tree --name-only main <branch>` tried it without touching any
working tree (exit 0, no conflicts listed); `main` had moved one commit,
which touched none of the branch's files.

### Lessons from the lidar's slice, its forgetting and its leaving (2026-11-21, D-078)

The user asked for three things: the LIDAR side's corner and overhead views
gone (the code kept), a SCAN OPTIONS choice that keeps only the last
sweeps, and no lidar cloud left in the ARM VIEW after a TOOL change. Built
in `78ecfa3`, `bf92178` and `349980a`; `lidar.md` s20 has the evidence and
the lidar's own lessons.

**RViz keeps drawing what it was sent last, after its sender has gone.**
`station_arm.rviz`'s lidar cloud is a PointCloud2 display with Decay Time
0. A scratch RViz on that config still drew the old `cloud_builder`'s ring
3 s after the node had been stopped, and the user saw the same after a TOOL
change, with no CLEAR SCAN left to press: the stack that could have cleared
it was gone. The beams went because their markers have a lifetime
(`beam_lifetime_s`, `lidar.md` s13); the cloud and the live slice had none.
So a node that draws in the ARM VIEW has to take its drawing away as it
stops: `cloud_builder` now sends an empty cloud, an empty slice and the
beams' delete, and waits for RViz to acknowledge them. rclpy's default
signal handlers left it no chance: they shut the context down, and the node
exited 0, with no traceback and nothing sent (CLAUDE.md's rclpy row has
the two earlier cases, both with a traceback). The ARM VIEW's other
displays were not checked for the same thing.

**`python3 -I` drops ROS.** An offscreen render script, run with `-I` after
sourcing ROS, stopped at `slice_view.py`'s `import rclpy`:

```
ModuleNotFoundError: No module named 'rclpy'
```

`-I` ignores every `PYTHON*` variable, and `PYTHONPATH` is where
`setup.bash` puts rclpy and the workspace's packages. After sourcing ROS,
`python3 -c 'import rclpy'` works, and `python3 -I` and `python3 -E` both
fail the same way (2026-11-22). The script's own `sys.path.insert`s of
`src/arm_station` and `src/arm_lidar` still worked. `-I` is for running
Python over files from outside; run your own scripts without it.

**pep257's D403 refuses a docstring that begins with a lowercase name.**
`test_cloud_builder_stop.py`'s fixture docstring began "rclpy on the test's
own domain", and `arm_lidar`'s `test_flake8.py` and `test_pep257.py` both
failed it:

```
test/test_cloud_builder_stop.py:31 in public function `ros`: D403: First word of the first line should be properly capitalized ('Rclpy', not 'rclpy')
```

It now begins with a verb, "Start rclpy ...". `arm_lidar` lints its tests,
as `arm_teleop` does and `arm_station` does not (the section above).

**A passing test shows nobody what it printed.** For the stop test's
negative control, both copies' `main()` were made to print `LOADED <path>`,
and the first draft of `lidar.md` s20 said the unbroken run and the broken
one had each printed which file they loaded. The node's output goes into
the test's `communicate()`, which the test shows only in a failing assert's
message: the two failures named the copy's `cloud_builder.py`, and the
unbroken run said `2 passed` and nothing else. Caught on re-reading the
draft before the commit. To show which file a passing run loaded, assert it
in a test of its own, as the in-process controls' `test_zz_where` did, run
with `-s`.

**One picture cannot tell apart two things drawn in one place.** In the
scratch RViz, the pixels whose channels spread more than 120 apart were
counted while the lidar scanned, 16,142, and the draft called them "the
cloud, the green live slice and the red beams". With the lidar held still
(the rig's `lidar_link` was a fixed transform, no arm), the cloud lies
under the slice at the same places, so the count cannot say the cloud was
drawn at all. It now says "the green live slice, drawn over the
cloud's same points, and the red beams". Caught on re-reading before the
commit. What the capture does show is the point of it: the 3D view black
after the stop.

**An edit and its commit in one call, in a worktree of its own.**
`bf92178` was committed in the same Bash call as the edit script before
it, on the line after the heredoc, so the commit did not wait on the
script's exit at all. The call before had written the rest of that commit
to the same file, so had the script's assert fired, the commit would have
shipped the sentence the script was correcting, the one above. It did not
fire (`git show bf92178` holds the new sentence). A branch of your own
changes nothing about CLAUDE.md's rule: the commit message is still the
only record of what was meant.

Three edit scripts stopped before writing during the work, and the script
that wrote these lessons three times more, every one the expectation's
fault (CLAUDE.md, "When a count assertion fires").

### Lessons from the gripper's busy lights (2026-11-21 and 22)

The user asked for a sign that the end effector is "doing something",
"especially if the claws are already around an object and they are just
squeezing it tighter". `gripper_teleop` now says OPENING, CLOSING or IDLE
on `/arm_teleop/gripper_state`, and CONTROLS lights OPEN or CLOSE from it
(`1579efa`, merged into `main` as `7ad9104` on 2026-11-22; the topic's row
is in `station-contracts.md`). It is the jaws' command, not the jaws. Not
yet run on the real arm or a live station.

**Judge a step by the step, not by the command before and after the
tick.** The first draft compared `g_cmd` before and after `_drive()`. A
hold starts from where the jaws are read (`_reseed`), so with the command
left at open and the jaws read halfway, the first tick of a held OPEN put
the command at halfway plus one step: lower than before the tick, and the
word was CLOSING. `test_a_hold_from_a_stale_command_says_the_holds_way_at_once`,
written for that case, failed on both grippers:

```
E       AssertionError: assert ['CLOSING'] == ['OPENING']
```

`_drive` now returns the word itself, from `_motion(self.g_cmd, new)`,
taken after any reseed and before the step is applied.

**A held button filled like a lit one would have hidden the light in the
user's own case.** `space.qss` gave a pressed hold button the lit fill,
`$accent_dim`. Rendered offscreen with CLOSE held (`setDown(True)`), the
button's pixel at (10, half its height) was `#0e7490` both CLOSING and
IDLE: CLOSE held on jaws round something, the case asked for, looked the
same squeezing or not. None of the new lighting tests held a button down,
and all of them passed; a render of the held state found it. A held hold
button is now outlined in `$accent`, and
`test_held_close_is_filled_while_closing_and_not_after` fails on the old
theme with `{'CLOSING': '#0e7490', 'IDLE': '#0e7490'}`. The magnet's and
the lidar's buttons share the rule. Render the state the person is in
while they look: here, their finger is still on the button.

**A gate stops its own script, not the line after it.** To test HEAD plus
this session's hunks in a scratch copy, a script split the working tree's
diff into hunks, kept those holding a gripper word, left out those holding
the auto-move session's words, and asserted that every hunk held one or
the other. A one-line `gripper_teleop.py` hunk held neither: every hunk
outside `control_panel.py` and `space.qss` was this session's, and the
rule was needed only in those two. The assert fired before `mine.patch`
was written, as it should, and the next try sorted only the two shared
files (23 hunks kept, 6 left out). But the `git apply` on the line after
the script ran anyway, and stopped only at `can't open patch`; a patch
left from an earlier try would have been applied. CLAUDE.md's "An
assertion is only a gate if something stops when it fires", with an apply
in place of the commit. Delete the output before the script runs, or apply
it in the next call.

**A merge and a fast-forward in one call put untested code on `main`.**
The fast-forward was refused twice as peers merged into `main`. After the
first (`8d1c03a`), `main` was merged into the branch and both suites run
again. After the second (`fcd2191`, Station Lite: `lite/` and three docs),
one call merged `main` into the branch and fast-forwarded `main`, behind
this guard:

```
git diff --name-only 8d1c03a $M | grep -qv '^lite/\|^docs/station-decisions.md$\|^docs/station-lite.md$\|^docs/station-roadmap.md$' && echo "MAIN MOVED BEYOND THE CHECKED LITE MERGE - STOP" || { git merge --no-edit $M ...; git merge --ff-only gripper-busy-light; }
```

At 05:01:44 on 2026-11-22 a peer fast-forwarded `main` to `dea08c9` (the
help box's manual links: three `arm_station` files, three tests and the
contracts doc). At 05:01:47 the call merged it and fast-forwarded `main`
to `7ad9104` over it, with no test run on the pair. The call's own output
showed it (`main`'s log); tested at once, `arm_station` 3243 passed, the
only failures the 19 launcher tests of a worktree with no build, and the
gripper, PARK and set-topic tests 172 passed. `arm_teleop`'s files were
the same as at `34ca535`, where the whole suite had run (1031 passed, 1
skipped).

The guard could not stop: in the assistant's shell `grep` is ugrep ("`grep`
is ugrep" above), and under `-q` ugrep's `-v` exits 1 whenever any line
matches, as if nothing were selected. Measured 2026-11-22, ugrep 7.8.4
against GNU grep 3.11 (`command grep`), pattern `^lite/`:

| input lines | ugrep `-qv` | ugrep `-v >/dev/null` | ugrep `-v >file` | GNU `-qv` |
|---|---|---|---|---|
| `lite/x`, `src/y` | 1 | 1 | 0 | 0 |
| `src/y`, `lite/x` | 1 | 1 | 0 | 0 |
| `src/y` | 0 | 0 | 0 | 0 |
| `lite/x` | 1 | 1 | 1 | 1 |

Run on `dea08c9` afterwards, the guard printed `GUARD WOULD PASS`. Two
rules. Never merge and fast-forward in one call: merge, test the merged
commit, then fast-forward only while `git rev-parse main` still names the
commit merged in (an equality, which needs no grep). And any gate on
grep's exit status uses `command grep`, and is tried once on a case that
must trip it before it guards anything.

**A run that dies reads as one that hangs.** The new worktree's baseline
of `test_station_launcher.py`, run alone and without the snap variables
stripped, left a log holding only `..........FFFF..FFF............`, with
no summary and no FAILED line. So its list of failures was empty, and the
diff against the scratch copy's 19 printed all 19 as new; that was caught
on reading, as a comparison that proved nothing. Then the run was taken
for a stall and re-run with `-v` "so the log names the test it stalls on",
and that run printed `exit 127` after
`test_gdk_pixbuf_can_actually_draw_the_icon`: the snap trap at the top of
this section, which says "exit 127 and no traceback". With the variables
stripped, the clean worktree failed the same 19 as the scratch copy. The
whole `arm_station` suite had passed that test twice the same night, in
`~/arm_ws` and in the scratch copy, from calls with no `env -u` in them.
Re-checked on 2026-11-22, the test alone, and the test after one
`test_control_panel.py` test, both exit 127. Why the whole suite gets past
it was not looked into, so a whole suite passing it says nothing about a
smaller run. Read the exit status before calling a run a hang, and check
that a baseline has its summary line before comparing anything with it.
The SCREEN MODE session met the same log of dots on 2026-11-22, its 127
hidden behind a `| tail -2` (the next section).

**The shared tree's 31 failures were a peer's.** The whole `arm_station`
suite in `~/arm_ws` failed 31, 30 in `test_panel.py` and 1 in
`test_startup_switches.py`, files this change did not touch, while the
SCREEN MODE (D-079) session had uncommitted edits in the tree. HEAD plus
this session's 23 hunks, in a scratch copy, failed only the 19 launcher
tests (3221 passed). CLAUDE.md's "Your test run includes their
half-finished files"; the scratch copy is what settled it.

**A range joined from two measurements.** `gripper_teleop.py`'s docstring
said the real gripper's jaws "trail every command by 0.13-0.27 s", so that
CLOSING "ends about that much before they stop", and the user was told the
same. `gripper-handoff.md`'s "The jaws, read while they move" holds two
numbers for two things: no motion for 0.13-0.2 s after each command, and
the jaws ~0.27 s behind the station's stream. The second is the one for
when the light goes out against when the jaws stop, and even that is
inferred: the two were never timed together. The docstring now says so.
Found writing these lessons (CLAUDE.md, "An expectation written where a
finding belongs").

### Lessons from SCREEN MODE (2026-11-22, D-079)

The panel drives the station's own widgets in SCREEN MODE
(`control-panel.md` s13). The Qt traps in making events for them (a wheel
event that does not propagate, an empty `visibleRegion()`, a QMessageBox's
ESC) are in s13's Lessons, by symptom.

**`arm_station` is an egg-link now, not the copy this file describes.**
The whole-workspace builds of 2026-11-09 and 2026-11-18
(`log/build_*/logger_all.log`: `symlink_install=True`, no package
selected) left every Python package here an egg-link to `src/`:
`arm_hardware`, `arm_lidar`, `arm_station`, `arm_teleop` and `arm_vision`.
`arm_interfaces`, whose Python is generated messages, is a copy.
So "built without `--symlink-install`" (the simulation views' lesson) and
"`arm_station` is a copy" (the lidar's scanning modes) are overtaken, and
a merge into `main` is in the icon at its next start, with no build.
`ls install/<pkg>/lib/python3*/site-packages/` says which, as "Rebuild in
the mode you found it in" has it. (An edit, that is. A new file, node or
package was not, until D-081 had the icon build at its start: "Why a new
feature stopped the icon", below.)

**A new test anchored inside an old one splits it.** Three times in one
session. Twice new tests went into `test_screen_pointer.py` after a line
in the middle of a test: the first time that test's tail joined the last
new one, which failed `NameError: name 'missions' is not defined`; the
second, printing the edited region showed a new `def` straight under an
`assert`. Once a rewrite of a loop in `test_startup_switches.py` replaced
its head and kept its last two lines, one asserting the old switch 6;
printing the region showed them. Anchor an insert at a test's boundary
(the next `def`), and replace a whole test, `def` to `def`.

**Exit 127, and a log of dots.** `test_station_launcher.py` in the main
checkout, from VS Code's shell, into a log: exit 127, 31 bytes, all dots,
no summary line. The first try piped it through `| tail -2`, which printed
the dots and hid the 127. The snap trap above (`127` in this file finds
it); with the `env -u` list, 92 passed.

### The station's suite rewrote the operator's desktop icon (2026-11-30)

The operator, after closing the station to pick up a new build: "icon doesnt
ork again". `~/Desktop/arm-station.desktop` had been rewritten at 16:42:07
with:

```
Exec=/home/orbitalreach/arm_ws_branches/floor-height/scripts/run_station.sh
```

a branch's worktree with no `install/`, so the icon could only fail. 16:42
was the `arm_station` suite, run from that worktree.
`test_installing_writes_a_substituted_file` and
`test_the_installed_file_passes_the_freedesktop_validator` ran
`run_station.sh --install-launcher` with `XDG_DATA_HOME` in `tmp_path` and
the REAL `HOME`, and the installer also copies the icon to
`$(xdg-user-dir DESKTOP)`. Run from `~/arm_ws` that wrote the same path
back, which is why nobody saw it; from a worktree it repointed the
operator's icon. Both tests now set `HOME` to `tmp_path` too; run from the
worktree, the icon's mtime was the same before and after. Put back with the
installer itself, under `env -i` (with `XDG_RUNTIME_DIR` and
`DBUS_SESSION_BUS_ADDRESS`, the Power Switches lesson above), which printed
`installed /home/orbitalreach/Desktop/arm-station.desktop (trusted)`.

A test that runs an installer must move every place the installer writes,
not the one the test reads back. When the icon fails, read its `Exec=` line
first.

### Why a new feature stopped the icon, and the icon now builds (2026-11-30, D-081)

The operator: "often, we would add a new feature and build, and then the
icon would stop working". The `Exec=` above was one cause, once. The one
underneath all the others is how `install/` is built.

**`install/` is half live.** Since the whole-workspace `--symlink-install`
builds of 2026-11-09 and 2026-11-18, every Python package is an egg-link to
`src/` and every launch, config, URDF and mesh file of the CMake packages is
a symlink to its file in `src/` (`ls -la install/<pkg>/share/<pkg>/`). An
edit to an existing file is in the icon the moment it is merged. A new file,
a new node, a new package or a new dependency is not, until the package that
owns it is built, and a feature usually brings both: an edit to a live file
that names something new. Each time, the icon ran one half without the
other:

| When | The live edit | What was not installed | What it did |
|---|---|---|---|
| 2026-09-30 | `robot.launch.xml` starts `joint_highlight` | its entry point | the stack aborted, `not found on the libexec directory` (above) |
| 2026-10-13, 2026-10-29 | a xacro includes a new file | the file | every expansion of the description failed, about a minute each |
| 2026-10-24 | `arm_station` depends on `arm_interfaces` | the package | `--packages-select arm_station` failed twice (`log/build_2026-10-24_02-10-4*`) |
| 2026-11-30 | the URDF names `meshes/arm_end/*.stl` (`3b64c0c`) | the meshes | not looked at |
| 2026-11-30 | `robot.launch.xml` loads `enclosure_real_floor.yaml` for the real arm (`3ea907f`) | the file | see below |

On `orbitalreach-latitude` both of the last two came in by `git pull` at
18:02:21 (`git reflog show main --date=iso`), committed on another
machine (the station host, by the roadmap's evidence), and were installed at 18:08:28 by a peer session's
`colcon build --symlink-install --packages-select arm_description`
(`log/build_2026-11-30_18-08-28`). The session that wrote the floor file
had built it too, "into a scratch overlay" on its branch (the roadmap's
evidence for the real enclosure's floor): built, and not where the icon
looks. A missing params file is NOT an error to launch. A probe launch on
domain 97, a `demo_nodes_cpp` talker with `<param from=...>` naming a file
that does not exist, printed this and started the talker:

```
[WARNING] [launch_ros.actions.node]: Parameter file path is not a file: /home/orbitalreach/arm_ws/install/arm_description/share/arm_description/config/no_such_file_probe.yaml
```

So on a machine flying the real arm without that file installed, SWITCH TO
REAL ARM would start teleop with `enclosure.yaml`'s `floor_z: 0.000` (and
`ee_bounds_min` z 0.020) where the real floor is 0.070 (0.090):
`mycobot_teleop.yaml`, loaded after, sets no bounds. The laptop has no real
arm (no `ARM_HARDWARE` in its `ros.env`); the OptiPlex, which has, was not
read.

**First drafted wrong, and shipped in `860ce76`:** "from 16:54 to 18:08",
16:54 being `3ea907f`'s commit time. The reflog says when a commit reached
this checkout; a commit's date says when it was made, on whichever machine.

**And the window that should have said why closed.** The `.desktop` file has
`Terminal=true` so a failed start can show its reason, but the default GNOME
Terminal profile's `exit-action` reads `'close'` on `orbitalreach-latitude`,
where the icon is (`gsettings`, read 2026-11-30), so the window went the
moment `run_station.sh` exited, and the icon looked as if it did nothing.

**What changed.**

- `scripts/install_sync.py`, called by `run_station.sh` after sourcing ROS
  and before sourcing `install/`, fingerprints every file under `src/` (path,
  executable bit, contents; caches skipped) and, when that differs from the
  fingerprint saved by its last build, or a package is missing from
  `install/`, runs `colcon build --symlink-install` for the whole workspace:
  the mode the workspace is in, and every package, since picking one is how
  2026-10-24 failed. The fingerprint is taken before the build, so a file
  changed during it is built next time; a lock makes two clicks build once;
  the stamp is `build/station_install.stamp`, not under `install/`. A failed
  build is said, not saved, and the station starts on what was built before.
  Measured in a worktree, 10 packages: 51 s from nothing, 6.7 s with nothing
  to do. Hashing `src/` (617 files, 46 MB) took 0.06 s.
- `--check` says `install : up to date with src/` or `build due (...)`,
  and builds nothing.
- `hold_window()` keeps the window open on a failed start ("The station did
  not start (exit N). ... Press Enter to close this window."): from `die`,
  and from `cleanup()` when the GUI never ran or closed with an error inside
  its first minute. Not under `--check`, not without a terminal, and not for
  129, 130 or 143 (the window closed, Ctrl-C, `kill_sim.sh`). A long session
  that ends badly closes as before, because whether the station exits 0 on
  a normal close was not measured: running it headless here starts its twin.

`test_install_sync.py` (17 tests, a fake `colcon` first on `PATH`, nothing
built for real) and 8 new or changed tests in `test_station_launcher.py`
hold it. On a scratch copy the unbroken copy passed all 25 of them, and
each of 15 breaks failed at least one: the sync call removed, its `--check`
guard removed, `hold_window` doing nothing, holding under `--check`, holding
with no terminal, `cleanup()` always or never holding, `--packages-select`,
a build without `--symlink-install`, the executable bit or the cache skips
left out of the fingerprint, the fingerprint taken after the build, the
stamp saved after a failed build, no check for a package missing from
`install/`, and no lock.

**For a session:** after a merge into `main`, nothing. The icon builds at its
next start, and `run_station.sh --check` says whether it will. A build by
hand does not save the fingerprint, so the next start builds again (about
7 s). Not covered: the Power Switches icon and `panel_keeper` source
`install/` without this, and `run_robot.sh` and `run_sim.sh` too.

#### The station host is not all symlinks: each package in its own mode (2026-11-30)

The first run of `install_sync.py` on the station host
(orbitalreach-OptiPlex-5060), by hand at 20:18, failed in 4 s:

```
failed to create symbolic link '/home/orbitalreach/arm_ws/build/arm_interfaces/ament_cmake_python/arm_interfaces/arm_interfaces' because existing path cannot be removed: Is a directory
```

"Half live" above does not describe the station host. There, read
that evening, the five Python packages and `arm_interfaces` are installed
as COPIES (no egg-link; `install/<pkg>/share/<pkg>/package.xml` a plain
file), and only `arm_description`, `arm_bringup`, `arm_gazebo` and
`arm_moveit_config` as symlinks; `log/build_*/logger_all.log` shows nearly
every build there since 2026-11-12 with `symlink_install=False`. A
`--symlink-install` over the whole workspace cannot turn a copied
`arm_interfaces` into a symlink, so the icon's build would have failed at
every start (the station still opens, on the old install).

The failed configure also left `AMENT_CMAKE_SYMLINK_INSTALL:BOOL=1` in
`build/arm_interfaces/CMakeCache.txt`, and a plain `colcon build
--packages-select arm_interfaces` then failed the same way: colcon passes
that flag only to turn it on. `--cmake-args
-DAMENT_CMAKE_SYMLINK_INSTALL=OFF` built it.

So `install_sync.py` now builds each package in the mode its installed
`package.xml` shows (symlink, copy, or not installed: symlink), one colcon
call per run of one mode, in dependency order, and the copies with that
flag OFF. A workspace with no copies still gets the one
`colcon build --symlink-install`. On the station host that is three calls
(`arm_description` and `arm_moveit_config`, then the six copies, then
`arm_bringup` and `arm_gazebo`), printed by `build_plan` that evening.
`test_install_sync.py`'s four new tests; three of them fail on the old
script (a scratch copy, the unbroken copy run first).

### Lessons from SET HOME anywhere (2026-11-30, D-044 amended)

The operator: once the real arm's floor went up 70 mm, SET HOME refused
every home, "and it never hit the floor before". PARK now plans its way down
when its straight line from HOME would dip lower than the rest pose, and
neither SET checks that line (D-044, `b6fb376`).

**"It never hit the floor before" was true, and proved nothing.** The check
had never fired because it compared against a floor 70 mm too low: until
the floor went up, PARK's line was held to 0.010 m in `base_link`, 60 mm
under the real floor (0.070, ESTIMATED). Against the arm's meshes, with the magnet's
rest pose, 51 of the 71 lines it then refused (of 300 random homes inside
the walls) take the arm itself under the real floor, and the median of the
71 goes 17 mm under it. Switching the check off, the fix the report points
at, would have sent PARK there. When a safety check starts refusing after
its limits move, measure whether it is right before loosening it.

**The collision boxes are not the arm.** Teleop's checks use the URDF's
boxes, which are bigger than the arm: at the magnet's rest pose the lowest
box corner is at 0.0790 m and the lowest point of the meshes at 0.0846 m,
link4 both. Whether a path really reaches the floor is a question for the
meshes. `scripts/park_way_survey.py` places every link's visual mesh by FK
(its convex hull) and answers it, read-only, on a private domain, with
teleop's own `_advance_park_plan` for the planned way. It checks itself
first: link1's mesh bottom (0.0674 m, as `enclosure.yaml` has it) and its
tool point against KDL's (0.000 mm off). Committed after the fix, it gave
the first run's numbers again: 625 drawn, 71, 51, -17.0 mm, 30 of 30
planned, +14.6 mm. `--home j1 .. j6` does one home: the shipped HOME's line
dips 3.0 mm by the boxes and stays 10.9 mm over the floor by the meshes,
14.5 s at SLOW, where the planned way takes 27.8 s.

**Said to the user: the station's logs "were in `/tmp` and were lost when
this machine rebooted".** This laptop, `orbitalreach-latitude`, flies no real
arm: its `ros.env` holds only `ROS_DOMAIN_ID`, and SET HOME is greyed on
the screen arm. The refusals came from the machine that flies the real arm,
which this reboot did not touch; its stack's output is in
`${TMPDIR:-/tmp}/arm_station_stack.log` there (`arm_stack.sh`), and ROS's
copy under `~/.ros/log`. The session had said so itself earlier ("the
refusal logs are on the station host, not here"), and the closing summary,
written from memory, contradicted it. Corrected to the user the next turn.
Before saying a report's evidence is gone, name the machine it came from.

**`ament_flake8 <file> | tail -3` hid its own findings.** A lint loop over
the changed files read `Checked files:` and `* test/test_floor_height.py`,
the list `ament_flake8` prints LAST, and the `No problems found` under it
was the next command's, `ament_pep257`'s. The two import-order findings
were above the cut, and the exit status, 1, went unread:

```
./test/test_floor_height.py:33:1: I100 Import statements are in the wrong order. 'from test_park import Arm, TICKS' should be before 'import xacro'
```

The package's `test_flake8` failed the whole suite on them. The first
explanation, that one file is linted without the package's settings, was a
guess: on a scratch copy with the old order, `ament_flake8` on the one file
exits 1 and prints both. A linter's findings come first: read its exit
status, and never cut its output from the end (the trap table's `| head`
row, from the other end).

**pytest's summary line can lose its whole message.** Written to a file,
pytest 7.4.4 fits its `FAILED` lines to 80 columns, and when a test's name
alone is longer it adds no message at all: the 24 launcher failures in the worktree (no
`install/`) showed no reason at all, and `grep -c 'install is missing'` over
those lines read 0. With `install` linked to `~/arm_ws/install`, the same
file passed 103 of 103. Reproduced with a throwaway test: a short name's line,
80 characters, ends `- AssertionError: install is missing...`; a long
name's, 94, ends at the name; `COLUMNS=300` gives both whole. `--tb=line` named the missing install on 16
of the 24; the run with `install` linked settled all of them. The same cut
as "A shortened line on your screen is not a shortened error", above, on
`FAILED` lines.

**A hash with one digit too many.** `git merge --no-edit 89f8eab8
>/dev/null 2>&1` exited 1, and the redirect hid why: no such commit. It read
for a moment as the conflict expected, until `git status` was clean and
`MERGE_HEAD` absent. Take a hash from `git rev-parse`, never retyped, and
do not send a merge's words to `/dev/null`.

**The fast-forward gate held.** `main` moved from `f25a9c6` to `f3c7238`
while the branch was being committed, and to `89f8eab` between the merged
commit's tests and the fast-forward; `test "$(git rev-parse main)" =
<the commit merged in>` refused. The second merge met a conflict, both
sides' new roadmap sections in one place, resolved by keeping both and
checked against each parent with `diff` (no line of either lost), then
tested again before the fast-forward.

### Lessons from Sound Hunt's lag (2026-11-30)

The user: "i opened up the sound hunt sim mission and there is massive
lag". It was the GUI running out of memory, and the kernel ended it:

```
Out of memory: Killed process 214289 (station) total-vm:11919700kB, anon-rss:9233064kB, file-rss:112kB, shmem-rss:13660kB, UID:1000 pgtables:19672kB oom_score_adj:200
```

**What was measured.** The mission opened at 21:03:40 (the sound log's
`a mission opened or closed`); `top` read the station at 5.8 GB at
21:05:05, four `/proc` samples 6368 to 6981 MB from 21:05:13 to 21:05:26
with the 4 GB of swap nearly gone, and the kill came at 21:05:58, at
anon-rss 9233064 kB (9017 MB, in the MB of the other numbers here).
Nothing else was
killed. Another session's scratch script ran at about 80% of a core from
21:04:47, after the climb had begun. A second run, launched by the user
with the probe below, asked to wait on the welcome page first: flat at
396-401 MB from 21:20:41 to 21:21:14, then from 21:21:15, the second the sound log says `object sounds: tag 497 seen
first by sim_front_left`, 485 MB at 21:21:16 to 1556 MB at 21:21:30, about
75 MB a second. Its census found `QImage 672 (+383)`, `ThingInView 597
(+342)` and `SeenTag 591 (+336)` in one 10 s step, then `QImage 730`,
where the tiles hold one picture each. During the climb the busiest thread
but the main one ran 45-56% of a core (35-68% in the half minute before
it), and the main thread 24-32% (10-21% before), each a sample of about a
second. That busy thread is
`station_ros`: the only other Python thread was the probe's, which slept
2 s at a time.

**Why.** `ros/bridge.py` handed every camera picture, tag view and outline
view to Qt's thread as one queued signal each, and Qt's queue keeps all it
is given. A GUI thread behind holds every picture it has not drawn. WHY it
fell behind once the twin's views and their tags began is not measured:
the main thread was nowhere near a whole core, so it was waiting, very
likely for the GIL that `station_ros` held (inferred, as the 2026-11-16
note over `CAMERA_DRAW_HZ` is).

**A harness that did not reproduce it.** Offscreen, the real
`CamerasView` at the cameras window's 1854x1011, all 17 feeds at that
night's sizes (overhead 1920x1080, wrist 1600x1200, corners 1024x576 as
JPEGs at 15 a second through `frame_from_compressed`; the twin's 320x240
and the drawings' 480x360 raw at 10), from one thread through a queued
signal as the bridge does: 200 drawn a second, a backlog of 16 frames at
most and not growing, about 190 MB, 74-79% of a core, on either side. With Sound Hunt's tags, things and three
waypoint badges on the six simulated views, 93-100% and still no growing
backlog; pinned to one core (`taskset -c 5`), 86-95%, and none either. What the harness leaves out
is rclpy's own work on `station_ros` (the probe caught it in
`_camera_info.py`, building a CameraInfo as it took one), the leading candidate for
the difference, unmeasured. A probe that does not reproduce is a finding
about the probe: measure the live process next.

**Seeing inside the running station.** `ptrace_scope` is 1 here and
py-spy is not installed, so nothing can attach, and a SIGSTOP meant to
hold the 9 GB station still was refused by the assistant's permission
check (ask the user to close it instead). What worked: a
`sitecustomize.py` in a scratch folder, put on `PYTHONPATH` for one
launch from a GNOME Terminal (`PYTHONPATH=<folder> ~/arm_ws/scripts/run_station.sh`).
Every node the station starts imports it, so it acts only when
`os.path.basename(sys.argv[0]) == 'station'`, and loads Ubuntu's own
`/usr/lib/python3.12/sitecustomize.py`, which it shadows. In the GUI it
starts a daemon thread that writes RSS and the last frames of
`sys._current_frames()` every 2 s, and a `gc.get_objects()` census by type
name every 10 s (0.02-0.15 s each in that run). Beside it, a read-only
watcher of `/proc/<pid>/task/*/stat` for each thread's CPU (utime and
stime counted from the END of the line, since a thread's name may hold a
space). One run named the pile.

**The fix** (`_post`): the newest picture, tag view and outline view per
camera wait in a mailbox, and only the first of them wakes Qt's thread; a
later one replaces it. A camera whose picture is still waiting skips the
next decode altogether. From Qt's own thread the wake-up is a direct call,
so the tests that call `_on_camera_frame` there still see each frame at
once. Two new tests send 30 frames and 20 tag views from another thread
while Qt's thread does nothing; on a copy put back to one signal per
message, both failed, with every frame and every view delivered. Whether
Sound Hunt now runs smoothly is NOT yet seen: the fix bounds the memory,
and leaves the work as it was. The CAMERAS group stays subscribed while
SIMULATION is shown, so the hidden real tiles are still decoded and
smooth-scaled 15 times a second each; what that costs the live station is
not measured.

**The twin outlived the station.** A station killed this way cannot stop
its twin, and `kill_sim.sh` (run by `run_station.sh`'s cleanup) knew only
`twin_follower.py`: `twin_scene.py`, `sim_objects.py` and
`sim_view_objects.py` ran on with no parent, to double up with the next
twin's. `lib_sim_procs.sh`'s `SIM_ALL_PY` now has all four, and
`test_the_reaper_knows_every_program_of_the_twin` takes its list from
`twin.launch.xml`; with `main`'s list, three of its four cases failed.

**From a worktree, `test_station_launcher.py` fails 24 tests** on the
worktree having no `install/`, all of them like:

```
error: /home/orbitalreach/arm_ws_branches/frame-mailbox/install is missing - run 'colcon build' first.
```

With `install` linked to `~/arm_ws/install` for the run, and removed
after, all 108 passed.

### A tool change left the arm on the screen frozen (2026-12-02)

The user: "earlier i tried to switch end effectors (the arm not connected,
so just for sim) and the station froze out". The OptiPlex had been
powered off at 00:56 and booted again at 08:42, so every
`/tmp/arm_station_*.log` was the new run's. `~/.ros/log` keeps each
node's lines across a reboot, one file per process, named
`<exe>_<pid>_<ms since 1970>.log`: the number gives the start time.

Three TOOL changes went through `arm_power` that night: 23:19:52 (to the
flexible gripper), 00:17:30 (adaptive gripper) and 00:32:28 (lidar). At
00:32 the stack's controller manager loaded `joint_state_broadcaster`
2.6 s after it started, and 0.25 s later its reply to the spawner was
lost:

```
[WARN] [1796189554.780901142] [controller_manager.rclcpp]: failed to send response to /controller_manager/load_controller (timeout): client will not receive response, at ./src/rmw_response.cpp:153, at ./src/rcl/service.c:400
```

The spawner waited its 40 s (`--service-call-timeout 40`), sent the load
again, was told the controller was loaded already, and quit:

```
[WARN] [1796189594.435897913] [joint_state_broadcaster_spawner]: Failed getting a result from calling /controller_manager/load_controller in 40.0. (Attempt 1 of 3.)
```
```
[ERROR] [1796189594.436555165] [controller_manager]: A controller named 'joint_state_broadcaster' was already loaded inside the controller manager
```
```
[FATAL] [1796189594.437917420] [joint_state_broadcaster_spawner]: Failed loading controller joint_state_broadcaster
```

`joint_state_broadcaster` stayed loaded and never active, so nothing sent
`/joint_states`. The supervisor wants it active, and held the splash over
both windows (`shell.py`, `_show`) from 00:32:31 until the stack was
stopped at 00:55:43, 20 s before the OptiPlex powered off:

```
[INFO] [1796189551.423153168] [station_supervisor]: Stack NOT ready - splash held
```

`lidar_cloud_builder` said the same thing 138 times, about every 10 s:

```
[WARN] [1796189554.952345108] [lidar_cloud_builder]: no base_link -> lidar_link yet (LookupException): is the arm up and the lidar mounted?
```

The arm's trajectory controller came up at 00:33:19, after 41 s waiting
for the spawners' file lock (`~/.ros/locks`, shared by every spawner on
the machine), which the broadcaster's spawner held while it waited.

**The installed spawner (ros2_control 4.48.0) does not look before its
retry.** `service_caller` resends the same request, and a second
`load_controller` of a loaded controller is refused. Its own docstring
says why it retries at all: "With some middlewares it can happen, that
the service response doesn't reach the client". A spawner started
afresh does look (`is_controller_loaded`), and skips the load.

**Measured 2026-12-02** against the real `ros2_control_node` with this
repo's `ros2_controllers.yaml` and the lidar's description, on domain 91,
localhost, its own `ROS_HOME` (for the lock), the binaries started through
renamed links so that `lib_sim_procs.sh` cannot match them: a spawner for
`joint_state_broadcaster`, with the controller left in each state first.

| Left in | Spawner | Then |
|---|---|---|
| not loaded | exit 0 | active |
| loaded, unconfigured (00:33's state) | exit 0, `Controller already loaded, skipping load_controller` | active |
| inactive | exit 0 | active |
| active | exit 1, `Failed to configure controller` | active |

So `control.launch.xml`'s three spawners now run through
`arm_bringup/scripts/spawner_retry.py`. It passes the launch's arguments
to the real spawner unchanged; when one fails it asks `list_controllers`,
is done if every controller named is active, and otherwise runs the
spawner again, three runs in all. A stop signal is passed on to the
spawner, and after one it starts no other. Its lines reach `~/.ros/log`
as `spawner_retry_<controller>`. With the same rig: last night's case (a
stand-in first run that loads the controller and exits 1, then the real
spawner) ended active, exit 0, two runs; the script as launched, with the
controller active already, exit 0 and one run (`they are active already,
done`); from nothing, exit 0 and one run; SIGINT while its spawner waited
for a controller manager on an empty domain, both gone in 0.19 s, and no
second spawner.

Not changed: `arm_gazebo`'s `sim.launch.xml` and `gravity_drop.launch.xml`
(the development simulator) still run the spawner bare. Not measured: why
the reply is lost. The same `failed to send response` is in 3 of the 593
`ros2_control_node` logs in `~/.ros/log`, each 2.9-5.4 s after its
controller manager started: 2026-11-05 21:42 and 2026-12-01 23:19 (the
first of the three TOOL changes above) on `list_controllers`, which the spawner can
ask again harmlessly, and 00:32 on `load_controller`. Not changed either:
a stack that never becomes ready holds the splash with no word of why.

**Lessons**

- **A glob over `~/.ros/log` searches nothing, and says nothing.** It held
  81,133 files. `/usr/bin/grep -l '<the error>' *.log 2>/dev/null \| wc -l`
  printed 0, minutes after the file it named had been read. Run again
  without the `2>/dev/null`: `/usr/bin/grep: Argument list too long`, exit
  126. `find . -name
  '<pattern>' -print0 \| xargs -0 grep -l` found 3. A count of 0 is a
  finding only from a search that ran.
- **Stand-ins can pass while the program cannot start.** The wrapper's 16
  tests, stand-ins for the spawner and the controller manager, all passed;
  its first run as a script died making its logger, before any
  spawner, `AttributeError: module 'rclpy' has no attribute 'logging'` (a
  plain `import rclpy` does not load `rclpy.logging`). A 17th test now
  makes the logger as the script does. Run the program once as it will
  be run.
- The bracket-free `pgrep -a -f 'probe/(cm_probe|desc_pub)|spawner-retry/src'`,
  run to check that the probe had left nothing behind, printed its own
  `bash -c`: the "A `-f` process pattern matches its own shell" row of
  CLAUDE.md's table, read-only. `ps -C cm_probe,spawner_probe` (by name)
  said none.

**Evidence (2026-12-02, the OptiPlex, the branch's worktree)**: the new
`test_spawner_retry.py` 17 passed, and all of `arm_bringup`'s tests 106;
`ament_flake8`, `ament_pep257`, `ament_xmllint` and `ament_lint_cmake`
clean on the changed files. Negative controls on a copy of `arm_bringup`
(with `scripts/` linked beside it), the unbroken copy first, 16 passed:
no look at the states, 1 failed; one run only (`ATTEMPTS = 1`), 6
failed; the broadcaster's launch line back to `controller_manager`'s
spawner, 1 failed; and on the 17-test version, the logger made through
`import rclpy`, 1 failed. `arm_station`'s files that read
`lib_sim_procs.sh`: `test_station_launcher.py` 109 passed with `install`
linked to `~/arm_ws/install` for the run, the other five 364 passed and
1 skipped. `arm_bringup` built from the branch into a scratch install:
`spawner_retry.py` installed executable, and `ros2 pkg executables
arm_bringup` lists it.

### A TOOL pick held behind the start-up check (2026-12-02)

The user, the same morning: "also it wont swtich end effectors for the
stim arm while it is checkng that the real arm is on". Both of the
previous night's first two TOOL changes ran within 11 ms of `arm_power`'s
start-up check giving up on the arm's plug, 8 minutes 15 s after the
station opened:

```
[INFO] [1796185192.865043853] [arm_power]: arm power: FAILED_NO_PLUG
```
```
[INFO] [1796185192.872628629] [arm_power]: the tool changed to flexible_gripper
```

(23:19:52.86 and .87; at 00:17:30.14 and .15 the same, to the adaptive
gripper.) `arm_sequence.wake` reads the plug without saying CHECKING, so
the power state stays UNKNOWN, the TOOL dropdown (greyed only on a BUSY
state) stays open, and `_ask` takes the pick and holds it, unseen, until
the check ends. Had the plug been off and answering, the check would have
said STARTING while the arm's computer booted, and the dropdown would have
been grey instead, for as long. No check of the arm's plug from
2026-12-01 12:00 until this morning got an answer: 19 ended
`FAILED_NO_PLUG` and none any other way, and 197 chip-tool reads timed out
in the station's logs across the three plugs. So each station start spent
8 minutes there.

**Built**: during the start-up check, a tool request restarts the arm on
the screen's stack at once, on a thread of its own (`_change_tool_beside`),
saying nothing on `/station/arm/power`, which stays the check's. The check
never touches the stack before its last step, which waits for the mock
stack to be up; the loop after it runs under the same lock as that swap,
so nothing it does can overlap one. `arm_power` publishes
`/station/arm/tool_open` (station-contracts.md), and the dropdown greys
from it instead of from the power state: open through the check, STARTING
included, shut while the swap runs and while anything else BUSY runs.
Other requests during the check wait as before.

**Evidence (2026-12-02, the OptiPlex, the branch's worktree)**:
`test_arm_power.py` 145 passed, 6 of them new, through the node's real
loop and threads (`bare_node`) with a stand-in plug, link and stack.
Negative controls on a copy of `arm_station` with its sibling packages
linked beside it, the unbroken copy first (145 passed): the routing in
`_ask` taken out, 4 failed; `tool_open` blind to the check, 2 failed; the
loop not under the swap lock, 1 failed; two swaps let run at once, 1
failed. `test_latched_slots.py`'s two new tests: a latched `tool_open`
from a real publisher reaches a slot connected after `bridge.start()`;
and the wiring, which with the old power-state line put back in a copy
failed 1 of 9. The whole `arm_station` suite from the worktree, with
`install` linked for the run: 3800 passed. Not run: `arm_power` itself
against a real plug and stack, which would have read the real plug and
restarted the open station's stack.


### Lessons from the missions' step pictures (2026-12-05)

`scripts/mission_pictures.py` flies each simulated mission in a private
twin and keeps a frame from each of the six views at every step
(`station-roadmap.md`, "Every step of the simulated missions has its
picture"). Three things it met:

**A twin's picture lags the joint states it is sent.** Station Resupply's
"over a crate" frame, from the first run, had the gripper still swinging
round the base, while the shot after it had the crate in its jaws. The
script's commanded tool point, projected into that frame with
`sim_view_objects`' own camera model (`cameras_from_urdf`, `project`), fell
on the food crate; the rendered gripper was elsewhere. A frame taken
1.65 s after the last command (a 1.5 s hold, then the first frame
received 0.15 s later) was too soon after a long swing. Why the twin was
that far behind was not measured: its controllers cap each joint at the
URDF's velocity limit (`twin_description.py`), and the sim's pace against
the wall clock, with six views rendering on this laptop, was not read.
The fix is a gate on the pictures
themselves: a shot is taken once two frames 0.6 s apart differ by under 0.3
grey levels on average in every view. Block Tower's eight shots, flown
again with it, went still 2.06 to 4.76 s after the last command. By
the code, not seen in a frame: `twin_scene` plays its rules on the joint
states it is sent (`_tcp_and_gap`), not on the rendered arm, so a held
block is drawn at the commanded jaws while the arm catches up. A frame
taken a fixed time after a command is a claim that the arm got there.

**rclpy's own SIGINT handler, in a script.** The first batch, interrupted
with SIGINT, stopped in its cleanup:

```
rclpy._rclpy_pybind11.RCLError: Failed to publish: publisher's context is invalid, at ./src/rcl/publisher.c:423
```

rclpy's handler had shut the context down, the cleanup's `send_scene('')`
raised, and the `finally` never reached the twin's stop: its launch,
`gzserver`, bridge and four nodes ran on. They were found by the session id
of the `gzserver` (`ps -o sid=`, then `ps -eo pid=,sid=`) and stopped by
PID. The script now starts rclpy with `SignalHandlerOptions.NO`, as
CLAUDE.md's trap table says a node with a loop of its own must.

**With the tool pointing straight down, the arm reaches only a little
way up.** The first plan carried blocks at 0.20 m and found no IK there.
On the twin's URDF (adaptive gripper and the plate), over 24 headings,
the tool point reached z 0.15 m and not 0.17 m at (0.167, 0.030), a
stand's place, and 0.11 m but not 0.13 m at (0.19, 0.13), Planet Order's
first orbit spot. The script caps each point at the reach it finds by
bisection. A straight line from one side of the base to the other also
needed a 0.44 rad jump in a joint between two samples 4 mm apart; the
script swings round the base on an arc instead, as joint 1 turns.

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
