# Block coding: Scratch blocks that drive the arm

> **STATUS: EMPIRICAL for sections 6.1, 6.2 and 9; sections 1-5, 7 and 8
> are the plan they were built from.** Agreed with the user on 2026-10-28;
> the tool facts in section 3 come from a web search that day. The same
> day the feasibility tests passed (6.1 HTTP, 6.2 WebSocket), and the first
> version was built and installed (section 9, D-050): `block_bridge`, the
> TurboWarp extension and a BLOCK CODE button, run end to end against the
> mock stack offscreen. **Not yet tried: TurboWarp loading the real
> extension, and anything a person has seen on screen** (9.4). Never run on
> the real arm, which it refuses.

## 1. What was asked

The robotics team may use the station for teaching as well, and asked for
a block-coding way to control the arm and the enclosure (lights, sound,
gripper). The user's rules for it, 2026-10-28:

- **Nothing that needs the internet.** The trailer must work offline.
- **It does not have to be our own GUI window.** A downloadable offline
  block editor is fine, if it sends commands that our machine interprets
  through a bridge.
- **It may be one more input that ends up on `/joy`.** Invariant 4 stands:
  no input source gets a private channel to the arm.
- **The GUI never touches hardware** (invariant 5) stands too.

The user's answers to the two open questions, 2026-10-28:

- **Who writes programs: not known yet, so plan for both** elementary
  students and the robotics team (section 8).
- **Real arm: not decided. Start with the screen arm only.** The real
  arm stays out until the user allows it (section 8).

## 2. The idea in one picture

```
TurboWarp Desktop (offline Scratch 3, its own window, not ours)
   |  our extension file adds the arm's blocks
   |  HTTP or WebSocket on 127.0.0.1 only, never the network
   v
block_bridge  (new ROS node, Python, owns the program's moves)
   |  /station/code/joy, a gamepad-like feed, exactly as the F310 and the panel do
   v
station GUI   (moves its on-screen controls, as for /station/gamepad/joy)
   |  /joy, the GUI's CONTROLS panel stays the only /joy publisher
   v
cartesian_teleop -> the real arm, or the screen arm
```

Why it fits the station as built:

- **It copies an existing seam.** The F310 publishes
  `/station/gamepad/joy` (D-027) and the panel `/station/panel/joy`
  (D-047); the GUI turns each into moves of its on-screen controls and is
  the only `/joy` publisher (`src/arm_station/arm_station/ros/bridge.py`,
  `GAMEPAD_TOPIC` and `PANEL_TOPIC`; `docs/gamepad.md` s1). The bridge
  would be a third feed. The enclosure guard, HALT, speed and
  `/arm_teleop/blocked` then apply to programs with no new code.
- **Students would see the program press the buttons**, since the GUI
  lights its own controls for any feed.
- **It is the assisted mode from CLAUDE.md.** "Move to part, grasp, move
  to destination, release" is a block program. The runner is most of
  assisted control, and `/joy` buttons 3-5 are already reserved for that
  (`arm_teleop_README.md`).
- **The screen arm** (`/station/arm/screen_request`, D-028) is where a new
  program runs first. The PIN dialog (`pin.py`) can gate the real arm.

## 3. The offline block editors looked at (web search, 2026-10-28, not tried)

| Tool | Offline | Linux | Custom blocks that talk to our machine | Verdict |
|---|---|---|---|---|
| **TurboWarp Desktop** (a Scratch 3 build) | yes | yes, listed | yes: custom JavaScript extensions, loaded from a file; "unsandboxed" ones since Desktop 1.7.0 | **first choice** |
| Scratch Desktop (MIT's official app) | yes | no official build (community Scratux only) | no custom extensions | no |
| Blockly (Google's library) | yes, it is a library and needs no internet | yes | yes, but we would build the whole editor around it, in a browser engine inside the Qt GUI | no: TurboWarp already is that editor |
| Snap! (Berkeley) | yes, run from a downloaded copy | in a browser | has an HTTP block | fallback only: needs a browser open |
| Scratch 2 offline + HTTP extensions | yes | dead (Adobe AIR) | was exactly this localhost idea | no |

What the search did **not** settle, and section 6 must:

- Whether a custom extension in TurboWarp Desktop **on Linux** may open a
  connection to `127.0.0.1`. One report says requests from custom
  extensions failed in Desktop (not tested on Linux by its author):
  https://github.com/TurboWarp/extensions/issues/222 . Another (Line-us)
  says WebSocket works in Desktop but not in the browser version:
  https://github.com/Line-us/Scratch .
- How an extension learns that the red stop sign was pressed. Expected:
  unsandboxed extensions see `Scratch.vm`, and its runtime emits
  `PROJECT_STOP_ALL`. Unverified.

Sources: https://desktop.turbowarp.org/ ,
https://extensions.turbowarp.org/ ,
https://docs.turbowarp.org/development/extensions/introduction ,
https://scratch.mit.edu/discuss/post/8019859 .

## 4. Blocks, first draft

Command blocks that **wait until the arm has finished**: a Scratch block
whose function returns a Promise holds the script until it resolves. So
"move, then close the gripper" happens in that order, as children expect.

- Moves: *move forward / back / left / right / up / down (5) cm*,
  *turn left / right (30) degrees*, *tilt*, *go home*, *park*
- Gripper: *open gripper*, *close gripper*
- Enclosure: *lights (blue)*, *say (hello)*, *play (song)*
- Flow comes from Scratch itself: wait, repeat, if, forever
- Later, reporters: *is the gripper holding something?*, *arm is blocked?*

A distance block means the bridge holds an axis until the tool has
**measured** to move that far, by forward kinematics from `/joint_states`
(`build_chain` plus `ChainFkSolverPos_recursive`, as
`test_mycobot_kinematics.py` does; CLAUDE.md says never to add joint
angles in your head). On the real arm "5 cm" will be approximate: it lags
and steps (`docs/mycobot-teleop-investigation.md`). How close it gets is
not measured. Show the distance actually moved.

## 5. Safety rules for the bridge

- Listen on **127.0.0.1 only**.
- **Ignore everything unless CODE MODE is on in the GUI** (a latched
  topic the GUI owns). The GUI's button is the only way in.
- **Let go of every axis** when the connection drops, TurboWarp closes,
  the stop sign is pressed, or no message arrives for a short timeout.
  HTTP alone cannot tell that the other end went away mid-move, so either
  WebSocket or a heartbeat from the extension.
- **HALT on the station always wins**, and a halted arm fails the block
  rather than waiting forever.
- A move refused by the enclosure (`/arm_teleop/blocked`) stops the
  program at that block with "the arm can't go there", never a silent
  skip.
- The bridge is a ROS node with a loop of its own, so per CLAUDE.md:
  `SignalHandlerOptions.NO` and a stop flag from the start.

## 6. Next step: the test that decides it (no arm, no ROS, no station)

Goal: one Scratch block in TurboWarp Desktop on the OptiPlex reaches a
Python program on the same machine, and gets an answer back.

1. **Install TurboWarp Desktop** from https://desktop.turbowarp.org/ (it
   lists Linux packages; the download needs internet once, then it runs
   offline). Note which package and version.
   If it is started from a VS Code terminal and dies with
   `symbol lookup error`, that is the snap trap:
   `docs/station-gui-testing.md` s4 (and `env -i` drops `XAUTHORITY`,
   same section).
2. **HTTP first: it needs only Python's standard library.** Save as
   `listen_http.py` outside the repo and run it:

   ```python
   # Untested sketch. Answers any request with "ok" and prints it.
   from http.server import BaseHTTPRequestHandler, HTTPServer

   class H(BaseHTTPRequestHandler):
       def _ok(self):
           self.send_response(200)
           # TurboWarp's page is another origin: without this the answer is refused.
           self.send_header('Access-Control-Allow-Origin', '*')
           self.send_header('Access-Control-Allow-Headers', '*')
           self.end_headers()
       def do_OPTIONS(self):
           self._ok()
       def do_POST(self):
           n = int(self.headers.get('Content-Length', 0))
           print('GOT', self.path, self.rfile.read(n), flush=True)
           self._ok()
           self.wfile.write(b'ok')

   HTTPServer(('127.0.0.1', 8765), H).serve_forever()
   ```

3. **The extension.** Save as `arm_test_extension.js` and load it in
   TurboWarp (Add Extension, then custom extension, from a file, and
   allow it to run **unsandboxed** when asked):

   ```javascript
   // Untested sketch of TurboWarp's unsandboxed extension format.
   (function (Scratch) {
     'use strict';
     if (!Scratch.extensions.unsandboxed) {
       throw new Error('Load this extension unsandboxed');
     }
     class ArmTest {
       getInfo() {
         return {
           id: 'armtest',
           name: 'Arm test',
           blocks: [
             { opcode: 'hello', blockType: Scratch.BlockType.COMMAND,
               text: 'send hello to the arm' },
           ],
         };
       }
       hello() {
         // Returning a Promise makes the block wait for the answer.
         return fetch('http://127.0.0.1:8765/hello', { method: 'POST', body: 'hi' })
           .then((r) => r.text())
           .then((t) => console.log('arm said', t))
           .catch((e) => console.error('no arm', e));
       }
     }
     // Expected, unverified: tells us the stop sign was pressed.
     Scratch.vm.runtime.on('PROJECT_STOP_ALL', () => {
       fetch('http://127.0.0.1:8765/stop', { method: 'POST', body: '' }).catch(() => {});
     });
     Scratch.extensions.register(new ArmTest());
   })(Scratch);
   ```

4. **Pass:** clicking the block prints `GOT /hello b'hi'`, and pressing
   the stop sign prints `GOT /stop`. Write down what actually happened, as
   EMPIRICAL, in this file.
5. **Then WebSocket**, for the connection-drop rule in section 5.
   `python3-websockets` is in apt (10.4-1 on Ubuntu 24.04) and was **not
   installed** on the dev machine on 2026-10-28; check the OptiPlex. If the
   bridge uses it, `arm_station`'s `package.xml` and `bootstrap.sh` need it
   too.

If step 4 fails, the fallbacks are, in order: a different load route for
the extension, Snap! in a browser, then a native step editor in the GUI.

### 6.1 Result, 2026-10-28, OptiPlex 5060 (EMPIRICAL): HTTP passes

TurboWarp Desktop **1.17.0**, the `.deb` from TurboWarp's apt repository
(`/opt/TurboWarp/turbowarp-desktop`), Ubuntu 24.04. The user loaded
the extension from a file, unsandboxed, and clicked the blocks. The
files were kept outside the repo in `~/block_test/`: the step 2
listener, with GET and a log of each request's `Origin` added, and the
step 3 extension, plus an *arm answer* reporter that shows the reply.

- **The hello block reached Python and got its answer back.** The
  listener logged 5 `POST /hello b'hi'`, and the reporter in TurboWarp
  showed `arm said ok`. So Desktop on Linux **does** allow a custom
  unsandboxed extension's `fetch` to `127.0.0.1`. The failure reported
  in TurboWarp/extensions issue 222 (section 3) did not happen here.
- **The stop sign reaches the extension.**
  `Scratch.vm.runtime.on('PROJECT_STOP_ALL', ...)` fired on each press:
  4 `POST /stop` (how many presses there were was not counted).
- **The requests' Origin is `tw-editor://.`**. The bridge can check for
  it to refuse requests from a browser page.
- **No CORS preflight was sent.** The log has no `OPTIONS` line, because
  a POST with a plain-text body is a "simple" request. The listener sent
  `Access-Control-Allow-Origin: *` throughout; whether TurboWarp needs it
  to read the answer was **not tested** (it was never removed).
  A JSON body (`Content-Type: application/json`) would trigger a
  preflight, so either keep the bodies plain text or keep the
  `do_OPTIONS` answer.
- **Not tested:** WebSocket (step 5), a block that waits for a long
  move, what happens when the listener is down mid-click (the
  extension's `catch` is meant to say `no arm: ...`), and TurboWarp
  started from the station.

**Install trap, cause unknown.** The site's one-line key install
(`wget ... | gpg --dearmor | sudo tee /usr/share/keyrings/turbowarp.gpg`)
failed for the user with a message about a broken key, and wrote no
file. The exact text was not captured. The key itself was fine: the
same download converted cleanly in the assistant's shell (rsa4096,
fingerprint `168EE1EBE4023F875F35A5797E0FEA84B8AFB1D6`). What worked:
convert the key first, without sudo, then
`sudo install -m 644 <converted key> /usr/share/keyrings/turbowarp.gpg`,
and then the site's remaining three lines unchanged.

### 6.2 Result, 2026-10-28, the same machine (EMPIRICAL): WebSocket passes

`~/block_test/listen_ws.py` (`websockets` 10.4, from `python3-websockets`,
server pings every 1 s) and `arm_ws_extension.js`, which keeps one
WebSocket open and has a *slow move* block whose answer the listener holds
back 3 s. The user clicked each block, pressed the stop sign during a
slow move, then quit TurboWarp. The listener's log:

```
19:34:32 CONNECT ('127.0.0.1', 60978) origin= tw-editor://.
19:34:32 GOT 'hello'
19:34:45 GOT 'slow'
19:34:54 GOT 'slow'
19:34:57 GOT 'stop'
19:35:02 DISCONNECT code= 1001 reason= ''
```

- **TurboWarp may open a WebSocket to `127.0.0.1`**, with the same Origin
  as `fetch`, `tw-editor://.`.
- **Quitting TurboWarp closes the socket at once, cleanly** (1001, "going
  away"). A crash or a hung TurboWarp was not tried; the server's ping
  is there for those.
- **The listener read the stop only once the slow answer had gone**: the
  'stop' is logged at 19:34:57, exactly 3 s after the second 'slow'. The
  test listener read one message at a time (`async for`, and the sleep
  inside it), so a stop sent during a move waited behind the move. When
  the user pressed it is not known. **The bridge must keep reading while a
  block runs**: the move is a task of its own, and a stop cancels it.


## 7. After the test passes, the build

*Done 2026-10-28, except step 5: section 9 is what was built, and where it
differs from this plan.*

1. A decision entry (section 8), then a contract row for
   `/station/code/joy` and the CODE MODE topic in `station-contracts.md`.
2. `block_bridge` node: server, CODE MODE gate, distance moves closed on
   FK, the safety rules in section 5. Tests against the mock stack.
3. The real extension: section 4's blocks, one request per block.
4. The GUI: a CODE MODE button that enables the bridge and starts
   TurboWarp (as a child process, the way the station starts its other
   programs), on the screen arm only (section 8); a PIN for the real arm
   later, if the user allows it.
5. Lights, sound and other enclosure blocks: **open question.** Those
   topics are the GUI's, and a latched one (`/station/lights/scene`) with
   two publishers fights. Probably route them through the GUI as well,
   not straight from the bridge.

## 8. Open, and who answers

- ~~Who writes programs.~~ **Answered 2026-10-28: unknown, plan for
  both.** So the first block set must make sense to an elementary
  student (a few plain move, gripper and enclosure blocks, distances in
  cm), and nothing in the bridge should stop the robotics team getting
  more later (numbers from Scratch variables, reporters, perhaps a
  second extension with more blocks). Whether a Python view matters is
  still open.
- ~~Real arm from the start, or screen arm only.~~ **Answered
  2026-10-28: screen arm only to start; the real arm is not decided.**
  So BLOCK CODE switches on only while the station is on the screen arm
  (it never switches the station itself: that is SWITCH TO SIMULATION,
  with its PIN), and the bridge refuses to run while it is on the real
  arm. The PIN path in section 7 step 4 is for later, if the user allows
  it.
- **The bridge is a server**, which the station's "no server" rule never
  pictured; that rule was about the GUI itself. Write a decision entry
  before building, and claim its number by committing the stub first
  (CLAUDE.md, "Claim a decision number"). **Done: D-050**, stub committed
  before the code.
- Lights, sound and other enclosure blocks (section 7 step 5): still open.
- A starter project that loads the blocks by itself, so nobody has to
  load the extension by hand each time TurboWarp opens (9.4).

## 9. What was built, 2026-10-28 (D-050)

### 9.1 How to use it (on the station, from the desktop icon)

1. The station opens on the screen arm (D-039). If it is on the real arm,
   press **SWITCH TO SIMULATION** first: BLOCK CODE refuses the real arm.
2. Open the **ARM VIEW** (CHOOSE A MISSION, or its tab). Press **BLOCK
   CODE** at the right of its title row. It turns into STOP BLOCK CODE, the
   MISSION LOG should say BLOCK CODE ON, and TurboWarp opens.
3. A box says where the blocks are: `~/Documents/Robot arm/arm_blocks.js`,
   copied there each time BLOCK CODE is switched on. In TurboWarp:
   **Extensions** (bottom left), **Custom Extension**, **Files**, pick that
   file, tick **Run without sandbox**, **Load**. A blue **Robot arm**
   category appears.
4. Build a program and click it, or use the green flag. The MISSION LOG
   should say PROGRAM CONNECTED once TurboWarp's blocks have connected
   (not yet seen, 9.4), and the on-screen controls move as the program
   drives.
5. The red stop sign lets go at once, and so do STOP and STOP BLOCK CODE on
   the station. Closing TurboWarp lets go too.

The blocks:

| Block | Does |
|---|---|
| move [forward/back/left/right/up/down] (5) cm | moves the tool that far along the **room's** axes (base_link: forward +x, left +y, up +z), and waits until it is there |
| [open/close] the gripper | until the jaws stop: at the end of their travel, or on something |
| go home | GO HOME, and waits for it to finish |
| arm ready? | true while a program may drive |
| arm message | the last thing the arm said: "Moved 5.0 cm.", "The arm can't go there.", ... |

A block that cannot finish makes the sprite say why and stops the program:
STOP on, the invisible walls, a pose the arm cannot reach, BLOCK CODE
switched off, the station on the real arm, or more than 30 cm in one block.

### 9.2 How it is put together

```
TurboWarp + resources/blocks/arm_blocks.js
   |  WebSocket, 127.0.0.1:9300, Origin tw-editor://. only, JSON per block
   v
block_bridge (arm_station/blocks/node.py; the logic is blocks/runner.py)
   |  /station/code/joy: axes forward, left, up, gripper; buttons running, home, head
   v
station GUI: resources/gamepads/code.yaml, the same engine as the F310 and the panel
   |  /joy, from the CONTROLS panel, still its only publisher
   v
cartesian_teleop, gripper_teleop
```

- **The gate.** The feed's `running` button is held only while TurboWarp
  is connected, BLOCK CODE is on (`/station/code/enabled`, latched, from
  the GUI), teleop has said its mode, and, where `run_station.sh` says the
  real arm is possible, `arm_power` says `ON_SCREEN`. The GUI checks BLOCK
  CODE and the screen too, and feeds the layout "all let go" otherwise.
- **Room axes, not the head's.** In Point the head the Move axes follow a
  frame carried by the gripper (`arm_teleop/control_frame.py`), so on the
  mock stack, in the first run, "forward" went mostly down and "up"
  mostly sideways (9.5). teleop broadcasts that frame
  on TF as `control_frame`, its rotation being where each Move axis goes,
  so the runner holds `R^T d`: the mix of the three axes that moves along
  the room direction `d`. On the CONTROLS the Move stick sits off-centre,
  as a person's would.
- **Distance from TF**, base_link to tcp, projected on the direction. It
  slows over the last 1.5 cm, lets go 1 mm short, then waits for the tool
  to be still (0.3 mm for 0.2 s, at most 1 s) and answers with where it
  stopped.
- **One block at a time.** A second one while the first runs is refused
  ("The arm is busy"). A block in One joint first presses Point the head.
- **Stall = can't go there.** No progress of 2 mm in 1.5 s (after a 1 s
  grace) ends the move; with `/arm_teleop/blocked` true it says the walls.

### 9.3 Measured (EMPIRICAL, 2026-10-28, OptiPlex, private domain 93)

The mock stack (`robot.launch.xml`, flexible gripper, no camera), the
station offscreen (`station_app.main`, BLOCK CODE clicked by a timer,
TurboWarp's start stubbed out), `block_bridge`, and a Python client
standing in for TurboWarp with its own TF listener. The last run was all
from `install/`, after the build:

| Block | Answer | TF, moved |
|---|---|---|
| up 3 | Moved 3.0 cm (2.96) | 2.96 cm, all in z |
| forward 5 | the invisible walls, moved 4.3 cm | 4.29 cm, all in x |
| left 4 | can't go there, moved 3.7 cm | 3.72 cm |
| down 3 | Moved 3.0 cm (2.96) | 2.96 cm |
| right 4 | Moved 4.0 cm (3.96) | 3.96 cm |
| back 5 | Moved 5.0 cm (4.98) | 4.98 cm |
| up 1 | Moved 0.9 cm (0.94) | 0.94 cm |
| down 10 | Moved 10.0 cm (9.98) | 9.98 cm |
| close / open the gripper | Closed. / Opened. | 2.1 s each |
| go home | Home. | 5.0 s |

- The answer agrees with an independent TF reading to 0.01 cm. Off-axis
  drift was at most 0.05 cm. Short by up to 0.06 cm (0.6 mm) on the
  mock; **the real arm lags and steps, and is not measured.**
- Stop sign 0.6 s into a 10 cm move: answered "Stopped.", 0.77 cm moved.
  Disconnecting 0.6 s into a move: 0.09 cm more in the next second.
- Refused, each with its sentence: Origins `http://example.com`, `null`
  and none (HTTP 403); BLOCK CODE off; and, with `real_arm_possible`,
  `/station/arm/power` at `ON` and at `CONNECTING`; `ON_SCREEN` let it
  drive. 31 cm: "too far for one block".
- `block_bridge` exits 0 on SIGINT and on SIGTERM. It was added to
  `kill_sim.sh`'s list (`lib_sim_procs.sh`); that teardown was not run.
- `arm_station` suite from `src/`, domain 94: 2000 passed. `test_blocks.py`
  (68) holds the runner, the layout against the contract, and the BLOCK
  CODE switch. On copies, a transposed rotation failed 12 (every tilted
  frame) and a move answering before it was still failed 1; their
  unbroken copies passed.
- The button, rendered offscreen at 1280x800 with the most the title row
  holds (TOOL, GO HOME, ARM POSES, SWITCH TO SIMULATION, STOP BLOCK CODE):
  the row needs 833 px of the 849 it gets. Not seen on the trailer's
  monitor.

### 9.4 Not tried yet

- **TurboWarp loading `arm_blocks.js`.** Its blocks, menus, the sprite
  saying why a block failed (`runtime.emit('SAY', ...)`) and the stop
  sign were written to TurboWarp's documented extension format but never
  loaded. The user's check, next.
- The MISSION LOG's BLOCK CODE and PROGRAM lines: wired and in the log
  catalog (`test_student_logs.py` passes), never read off a running
  station.
- The real arm: refused by design.
- Two programs, or TurboWarp's own project-loading of an extension:
  a starter project would save loading it by hand; not built.
- Lights, sound and enclosure blocks (section 7 step 5).

### 9.5 Lessons

- **A feed that switches on with a stick already pushed never moves the
  arm.** The layout engine holds off any input already pushed when a feed
  switches on until it is let go (`control/gamepad.py`), on purpose, for a
  gamepad plugged in with a stick knocked over. The first e2e program sent
  its block the instant it connected, so the first `running` frame already
  carried the axis, and the move went nowhere for 1.5 s and failed as
  "can't go there". The bridge now holds the feed at rest for 0.3 s after
  the gate opens (`SETTLE_S`). Any new feed into that engine needs the same.
- **ARM_HARDWARE is mock on the machine with the arm.** `run_station.sh`
  sets it to mock before the GUI starts (D-039: the station opens on the
  screen arm), so the GUI cannot learn from it whether a real arm exists.
  The first wiring read it, and would have let BLOCK CODE stay on after
  SWITCH TO REAL ARM (the bridge would still have refused). Caught reading
  `run_station.sh`, before any run. `run_station.sh` now exports
  `ARM_STATION_REAL_ARM`, and the GUI assumes a real arm where nothing
  says.
- **A harness that clicks a button clicks what it starts, too.** Twice in
  this session a test opened TurboWarp on the operator's display: once by
  running `turbowarp-desktop --help` (it has no help: it opens the
  editor), and once because the offscreen harness's click of BLOCK CODE
  really launched it, `QT_QPA_PLATFORM=offscreen` being Qt's alone. Both
  were closed by PID. Stub the launcher in a harness.
- **A spin thread left running at exit aborts the process:**

  ```
  terminate called without an active exception
  ```

  The bridge's first version spun its executor in a thread and did not
  join it, and its SIGINT stop ended in that line (its exit code was not
  read). `executor.shutdown()` then `spinner.join()` before
  `destroy_node()` fixed it: SIGINT and SIGTERM both exit 0, no line.
- **"Up" on the Move stick is not up.** Point the head's Move axes are in
  the gripper's frame, so a block that held the plain `up` axis moved the
  mock tool 0.43 cm forward, 0.67 cm right and 0.35 cm up for "up 1".
  Measuring with TF, not trusting the axis name, is what showed it.
