# Block coding: Scratch blocks that drive the arm

> **STATUS: EMPIRICAL for sections 6.1, 6.2 and 9; sections 1-5, 7 and 8
> are the plan they were built from.** Agreed with the user on 2026-10-28;
> the tool facts in section 3 come from a web search that day. The same
> day the feasibility tests passed (6.1 HTTP, 6.2 WebSocket), and the first
> version was built and installed (section 9, D-050): `block_bridge`, the
> TurboWarp extension and a BLOCK CODE button, run end to end against the
> mock stack offscreen. The user then loaded it by hand in TurboWarp and
> flew the screen arm ("nothing seems buggy"). The same evening the arm's
> picture on the stage and the starter project were added and run in a
> real TurboWarp with no window (9.3, second round), and the stick picture
> became RViz's own 3D models (third round). **Not yet seen by a person:
> the 3D picture and the starter project** (9.4). Never run on the real
> arm, which it refuses. **Section 9.7 (D-068, 2026-11-11), what the say
> block may say:** tested in a headless TurboWarp against a stand-in
> bridge; not yet built into `install/` or seen on the station.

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
2. Press **BLOCK CODE** at the top of the mission pane, just left of SHUT
   DOWN (it was at the right of the ARM VIEW's title row until 2026-10-29).
   It turns into STOP BLOCK CODE, the MISSION LOG should say BLOCK CODE ON,
   and TurboWarp opens. Open the **ARM VIEW** (CHOOSE A MISSION, or its tab)
   to watch the screen arm.
3. TurboWarp opens on the starter project, **Robot arm**: the blocks are
   already in the list (blue **Robot arm**, at the bottom), the stage shows
   the arm, and a short program waits under a green flag with a note
   beside it. Nothing is loaded by hand (9.6).
4. Click the green flag, or build a program and click it. The MISSION LOG
   should say PROGRAM CONNECTED once TurboWarp's blocks have connected,
   and the on-screen controls move as the program drives.
5. The red stop sign lets go at once, and so do STOP and STOP BLOCK CODE on
   the station. Closing TurboWarp lets go too.

**The starter project is written over each time TurboWarp is opened**
(`~/.cache/arm_station/blocks/Robot arm.sb3`), so every class starts from
the same one. To keep a program, **File, Save to your computer**, under
another name and somewhere else; a project saved that way opens with the
blocks again, and always gets the station's current blocks, not a copy.
The first version's `~/Documents/Robot arm/arm_blocks.js` is no longer
written or used (it knows the old port) and can be deleted.

**The stage shows the arm**, from the ARM VIEW's viewpoint: the same 3D
models RViz draws, with whatever tool is on, and their shadow on the floor
(a stick picture until they have loaded, or where 3D cannot be drawn), the
tool point with a dashed line down to the floor, the walls behind it as
glass while they are on, arrows in the
corner for forward, left and up (RViz's red, green and blue), and the
tool's place in the blocks' words along the top. While the arm will not
take blocks, an orange band says why. Sprites are drawn over it.

With the Stage selected, the block list has no Motion and no Looks blocks
(Looks since 2026-11-02): they move a sprite, or change a backdrop the
arm's picture covers, and seemed to do nothing. A sprite a student adds
has both.

The blocks:

In four groups in TurboWarp's list. Every command block waits until it
is done.

| Block | Does |
|---|---|
| **Move the arm** | |
| move [forward/back/left/right/up/down] (5) cm | moves the tool that far along the **room's** axes (base_link: forward +x, left +y, up +z) |
| move to forward (18) left (0) up (20) cm | to that point from the base, in a straight line |
| move above the [thing] | over a thing in the mission's simulation, 5 cm above the top of whatever is stacked there |
| move down until the arm stops | straight down until the floor of the invisible walls, or 30 cm; stopping is the point, so it is not a failure. With the magnet on, it also stops as the magnet catches something (D-057) |
| point the gripper [down/level/free] | the CONTROLS' Point down / Stay upright / Free aim, and waits for the wrist to finish turning |
| go home | GO HOME, and waits for it to finish |
| set arm speed to [slow/normal/fast/fastest] | the CONTROLS' speed row, which lights up as if pressed: it is the station's speed, kept after the program |
| **Tool** (the group was Gripper until 2026-11-02) | |
| use the [gripper/digger/magnet/nothing] | what the arm on the screen carries, for as long as BLOCK CODE is on (D-057): the station restarts the arm's controls with it, and the block waits for that. The real arm's tool stays the TOOL dropdown's; no program changes it. With the SIMULATION views showing, the simulation starts over with the new tool, so anything a program added is gone: put this block first |
| tool on the arm | gripper, digger, magnet or nothing (the digger is the flexible gripper, the gripper the adaptive one, since 2026-12-04: `adaptive-gripper.md` s8) |
| [open/close] the gripper | until the jaws stop: at the end of their travel, or on something. With the magnet on the arm, close turns it on and open turns it off, as the station's own gripper controls do (D-037) |
| turn the magnet [on/off] | until the magnet says it is |
| magnet on? | true while the magnet says it is on |
| holding something? | true while a block of the simulation is in the jaws, or on the magnet |
| what the gripper holds | that block's name ("red block"), or nothing |
| **Mission in the simulation** | |
| when the mission's tower is built | a hat: starts its script when the mission's goal is met (the twin's green light) |
| tower built? | the same, as a true/false |
| blocks in the tower | how many stand on the goal's platform, one on another |
| [thing] [forward/left/up] cm | where a thing in the simulation is from the base |
| put the blocks back | the blocks back where they started - keeping what a program added or changed |
| **The simulation's world** | |
| set the background to [plain/space/the Moon/Mars/Earth/a spaceship bay] | a whole landscape round the arm: sky, ground and scenery out to a few metres (`arm_gazebo/scripts/backdrops.py`); outdoors the enclosure's walls go, the bay is a room |
| [show/hide] the walls | the enclosure's walls in the simulation; the invisible walls that stop the arm stand either way |
| [show/hide] the floor grid | lines every 5 cm (stronger every 10), forward red and left green ticked every 10 cm, a forward/left/up marker in a corner: to see where things will go |
| set the [sky/ground] colour to (colour) | a sky, or ground, of any colour |
| set the light to [day/sunset/night/dark] | the twin's sun and fill light; night is dark enough to need the flashlight |
| set the light colour to (colour) | a light of any colour |
| turn the flashlight [on/off] | a spotlight in the gripper, shining where it points. Since D-056 (2026-11-02) the station's Flashlight slider lights the same spotlight: on is full, and whichever came last wins; a new mission goes back to the slider's level |
| add a [normal/red/...] [thing] at forward (20) left (5) cm | a new thing from the catalogue, dropped onto whatever is there; named for its colour ("red block 2"), "normal" keeps its own colours |
| move the [thing] to forward () left () cm | a block or stand to a new place; a stand takes what is on it along |
| make the [thing] colour (colour) | any thing a new colour |
| remove the [thing] | not a held block, nor the goal's platform |
| the last thing added | its name, for the blocks above |
| start the scene over | the mission's scene as its file has it: nothing added, nothing changed |
| **Station** | |
| say [Hello! v] out loud | one of the station's phrases, from its menu; anything else is refused (D-068, 9.7). The station's voice reads it (the one LISTEN uses), and the block waits until it has |
| say my own words [Hello!] out loud | shown only while a grown-up has ticked "Let block code say typed words" in the mission list's Options (PIN); typed words, refused if they hold a rude word (9.7) |
| arm ready? | true while a program may drive |
| arm message | the last thing the arm said: "Moved 5.0 cm.", "The arm can't go there.", ... |
| tool [forward/left/up] cm | where the tool point is from the base, signed (right and down are negative) |
| [show/hide] the arm picture | the stage picture; shown again when a project is loaded |

**The simulation blocks need a mission with a simulation scene open, and
the cameras window on SIMULATION**, because the scene lives in the twin,
which runs only then (D-038). Block Tower Training is the one with a goal;
the space missions' scenes work with the other scene blocks. The
"[thing]" lists fill themselves from the open mission. Without a scene the
blocks say what to do ("show the SIMULATION views in the camera window
first", or "open a mission that has one"). The stage draws the scene's
things too, and lights the goal's platform green once the tower is built.

The starter project has a second program, under "when this sprite
clicked": with Block Tower Training open, clicking the robot builds the
tower - point down, then for each block: move above it, down until the arm
stops, close, move above the pad, open - and says so out loud. A third,
under "when space key pressed", makes a night in space: the light down,
the flashlight on, and a yellow block added on a stand to find.

**What can be added** is `arm_gazebo/config/things.yaml`, one entry per
thing, written as a scene file writes its things (a shape the rules read,
parts that draw it). The list offers the open mission's own first, then
the everyday ones; any can be added anywhere by name. A part marked
`tint` takes the colour a program picks: a satellite's body, an
astronaut's badge, a crystal rock's crystals.

| Thing | Picked up? | Offered first in |
|---|---|---|
| block, ball, crate | yes | everywhere |
| stand, pad | no: things stand on them | everywhere |
| moon rock, satellite, astronaut | yes | Astronaut rescue |
| crater | no | Astronaut rescue, Mars sample return |
| landing pad | no | Build the rocket, Astronaut rescue |
| mars rock, crystal rock | yes | Mars sample return |
| sample box | no | Mars sample return |
| engine, fuel tank, capsule | yes | Build the rocket |
| docking module, fuel cell | yes | Astronaut rescue (the fuel cell: Build the rocket too) |
| docking port, spaceship | no: dock a module on the port, load the spaceship's deck | Astronaut rescue |
| rover | yes | Mars sample return |
| lander | no: land things on its deck | Mars sample return, Build the rocket |

With no mission open, or in Block stacking, everything is offered.

The astronaut, the crystal rock, the sample box, the rocket stages and the
landing pad are copies of the missions' own; keep them alike by hand.

**The world blocks work with no mission open too**: the first thing added
starts a scene of the program's own. Everything they change - things,
colours, sky, ground, light - lasts until the mission changes or "start
the scene over"; "put the blocks back" keeps it, as an edited scene. The
flashlight goes off when the mission changes. None of it touches the
room's real lights, nor the real arm.

A block that cannot finish makes the sprite say why and stops the program:
STOP on, the invisible walls, a pose the arm cannot reach, BLOCK CODE
switched off, the station on the real arm, or more than 30 cm in one block.

### 9.2 How it is put together

```
TurboWarp, opened by BLOCK CODE on blocks/starter.py's project
   |  GET http://localhost:8000/arm_blocks.js  (the blocks, any origin)
   |  WebSocket localhost:8000, Origin tw-editor://. only:
   |    JSON per block ->, <- answers, status and the arm's picture
   v
block_bridge (arm_station/blocks/node.py; the logic is blocks/runner.py,
   the picture blocks/picture.py)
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
- **The picture is RViz's models, placed by TF.** The bridge parses
  `/robot_description` (a new one on a TOOL change) into each link's
  visuals, sends them once, and then each link's pose from TF; it serves
  the `package://` models at `/mesh/...` and three.js 0.147.0 (kept in
  `resources/blocks/vendor/`, see its README) at `/vendor/...`. The
  extension loads three.js from there, builds the links as RViz does, and
  draws them with a shadow on a canvas of its own, laid over the 2D sky,
  floor and walls. The stick picture stays as the fallback: TF's chain
  from base_link to tcp (worked out again every 2 s), ending where the jaw
  frames hang from, each jaw a line 10.7 cm along its own z. The walls
  come from `arm_description/config/enclosure.yaml` while
  `/arm_teleop/enclosure` is true. Poses are sent when they change,
  rounded to 0.1 mm, so a still arm sends nothing. All of it is a 960x720
  bitmap skin on the stage's video layer, shown only while the project has
  an arm block.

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

**Second round, the picture and the starter project** (the same evening,
domain 93, the same mock stack and offscreen station from `src/`, BLOCK
CODE clicked by a timer, and this time the station's own launcher starting
a real TurboWarp 1.17.0 with no window, recipe in 9.5):

- The launcher wrote `Robot arm.sb3` and opened TurboWarp on it. With
  nobody to click anything, the blocks were loaded
  (`isExtensionLoaded('armblocks')` true), the project was called Robot
  arm with its Stage and Helper, and the bridge logged
  `program connected ..., origin tw-editor://.` then `Ready.`: no prompt.
- The green flag ran the starter program: Home. / Moved 5.0 cm. / Moved
  4.9 cm. / Closed. / Opened. / Home. The first version of it said
  "forward 5" second, which stopped at the walls after 4.7 cm; now "left 5".
- A one-block project, "move up 30 cm": the walls, after 13.6 cm, and the
  sprite said so in a bubble, read back from the sprite and seen in a
  screenshot. The stop sign 1.5 s into "down 20": "Stopped.".
- The picture followed the arm in screenshots taken mid-program and after;
  "tool" read 17.5, -7.9 and 34 cm with the readout saying 18 forward, 8
  right, 34 up; "hide the arm picture" left the backdrop's colour
  (11, 16, 32) and the sprite, "show" brought the arm back.
- `block_bridge` with a client connected, before the fix in 9.5: still up
  8 s after SIGINT, at HEAD (installed) and in `src/`. After: exit 0 on
  SIGINT and on SIGTERM, the client closed with 1001 within 0.06 s.
- `test_blocks.py`: 79; the `arm_station` suite from `src/`, domain 94:
  2011 passed. On a copy, without the count of HOMEs a "go home"
  from home failed its test, and a server handing out any path failed its;
  the unbroken copy passed.

**Third round, the 3D arm** (the same evening, the same setup):

- three.js loaded from the bridge (`THREE.REVISION` 147, the loaders
  there); the arm drawn from the mock stack's description with the
  flexible gripper: the myCobot's seven textured `.dae` links, the
  gripper's `.stl` models and its boxes, a shadow on the floor. The
  starter program ran again (Home., Moved 5.0 cm, Moved 4.9 cm, Closed.,
  Opened., ...) with the 3D arm following it in the screenshots.
- The first two tries were wrong, and both are lessons in 9.5: no `.dae`
  or `.stl` was served (404) and only the URDF's boxes were drawn; then
  the wrist hung apart from the elbow.
- Under software rendering (SwiftShader, no GPU) the models were drawn
  within about 25 s of TurboWarp starting (screenshots 15 and 25 s
  after; not timed closer). **Not measured on the OptiPlex's GPU.**
- `test_blocks.py`: 83. On a copy, refusing links out of the share folder
  (the first version) failed the serving test, and so did serving with no
  check that the path stays inside it; the unbroken copy passed.
  `arm_station` suite, domain 94: 2020 passed.

**Fourth round, the mission blocks** (the same night, the same setup
with a private twin: `twin.launch.xml` in its own Gazebo partition, the
scene named as opening Block Tower Training does, and `arm_interfaces`
and `arm_teleop` from a private overlay, not `install/`):

- The stage drew the scene: three blocks on their stands and the gold
  pad. "red block forward" read 19 cm and "up" 5, "pad left" -11, the
  scene file's numbers.
- The starter's tower program ran from a click on the sprite, start to
  finish: The gripper points down. / Opened. / Got there. / Stopped 5.4 cm
  up. / Closed. / Got there. / Opened. ... three times, then Home. The twin
  logged each pick-up and let-go and "goal - blue_block on green_block on
  red_block"; "blocks in the tower" read 3 and "tower built?" true. "Move
  above the pad" rose with the tower: 8.5, 11.5 and 14.5 cm. The first
  run of it was cut off by a disconnect: lessons, below.
- "put the blocks back": "The blocks are back where they started." and
  the twin rebuilt the scene.
- The hat fired: a project of only "when the mission's tower is built:
  say ..." loaded with the tower built, and the sprite said it.
- "say": against a stand-in for the sound node (it played nothing), the
  block answered "Said it." 1.53 s after the 1.5 s of speaking began; the
  stop sign half a second into another answered "Stopped." and the voice
  was told to stop. Without a sound node: "The station's sound is not
  running."
- "set arm speed", 4 cm down from the same place each time: slow 5.67 s,
  normal 3.03, fast 2.34, fastest 1.99, and teleop logged each change;
  this run used a Python client on another port (lessons).
- "move to forward 15 left 5 up 18": Got there, the tool read 15.1, 5.0
  and 17.8 cm. "point the gripper free" and "level" answered as they
  should; "move above the nothing_here" said there is none.
- `test_blocks.py`: 103; `arm_station` suite 2042 and `arm_gazebo` 133,
  with the overlay's `arm_interfaces`.

**Fifth round, the simulation's world** (2026-10-28 into the 29th. The
operator's station was running, so: test domain 93, the twin in its own
Gazebo partition on a world generated from today's `twin_description.py`,
the bridge on port 8010 with a Python client in TurboWarp's place, and no
TurboWarp on 8000.)

- First, whether a night could be dark. Gazebo's ambient light cannot be
  changed while it runs, and at its default (0.4, confirmed by setting it
  explicitly: the same 188.3 average brightness in a twin camera frame)
  the sun turned down only took the picture from 188 to 99. The twin's
  world now has ambient 0.02 and a fill light beside the sun: 208 by day
  with a 0.55 fill, 32 at night; the fill is 0.45 for a day nearer today's.
- A spotlight inside a model of its own, moved with `set_pose`, moved its
  pool of light from the red block to the blue one: so the flashlight is a
  model `twin_scene` carries at the grasp point.
- Every world change, through the bridge, answered: the space background;
  a purple block added on bare floor ("It is on the floor, where the
  gripper can't reach it: put a stand there.") then a grey stand added
  under it, which lifted it; the pad recoloured; the green block moved
  onto the pad; the blue block removed; night; the flashlight on, its spot
  moving when the arm moved 8 cm left; an orange light; a blue sky; the
  flashlight off. Refused with their sentences: removing the goal's pad,
  and a pad at 50 cm. Frames from a twin camera show each; the blue sky
  only in the scene state, as every sim camera looks down at the floor.
- "put the blocks back" kept the edits; "start the scene over" brought the
  mission back as its file has it, and the camera's average with it
  (201.2 before, 201.2 after).
- The stage, against a stand-in bridge on port 8011 (canned messages, the
  real files): Mars's and Earth's skies and grounds, sunset dimmed and
  tinted, night with the flashlight's spot. Drawn as sticks: the stand-in
  sent no link poses, so the 3D arm and the scene's things were not drawn.
  The starter project, loaded with the extension, has its three programs.
- `test_blocks.py` 106, `arm_gazebo` 148 (with the overlay's interfaces).

**Sixth round, things to add** (2026-10-29, the same isolated setup):
in Astronaut rescue a moon rock, satellite, astronaut ("astronaut 2": the
mission has one), crater and ball, each on a new stand; in Mars sample
return a Mars rock, crystal rock, engine, fuel tank and capsule. Each
answered "Added the ..." and shows in the twin's frames as drawn. The
list offered each mission's own first; "dragon" was refused with the
list. `test_sim_scenes.py`: every pickable thing added on a stand, picked
up, carried and stacked on the pad by the rules; every thing makes
well-formed SDF; tint colours only the marked parts. `arm_gazebo` 178,
`arm_station` 2045.

**Seventh round, landscapes, walls and the grid** (2026-10-29, isolated
as before, no mission open): the grid shown; a spaceship, docking port with
a docking module on it, lander with an orange rover on it, and a fuel cell
added; then each background in turn, with a corner and an overhead frame.
The Moon grey, Mars rust with its rocks and craters beyond the arm, Earth
green with trees and hills, space black with stars, the bay a room with its
hazard border, crates and door. Walls off and on, and "start the scene
over", answered. Every backdrop's scenery stands outside the walls (only
flat floor marks inside), is the same each time, and is at most 400 parts
(`test_sim_scenes.py`); the Moon is 325. `arm_gazebo` 200, `arm_station`
2076. The far scenery - hills, the Earth in the Moon's sky, the ringed
planet - is mostly out of the sim cameras' view, which look down.

**Eighth round, the stage matches the twin** (2026-10-29, isolated as
before, no mission open, and this time from a headless TurboWarp running
the blocks unsandboxed, 9.5): the operator found TurboWarp's stage did not
match the SIMULATION views. It drew the sky and ground as colours and the
things as boxes, skipped anything made only of parts (the spaceship,
lander and rover), and drew the walls whatever the twin did. `twin_scene`
now sends every part it draws on `/station/sim_scene/look`
(`arm_interfaces/SceneLook`), and the stage builds the same shapes. Seen
in stage shots beside twin frames: the Moon with the grid, a spaceship, a
moon rock and a satellite; the bay with its border, crates and back wall
(and its glass walls going and coming with the walls block); a spaceship
recoloured orange; Earth's trees and rocks at sunset; and after "start the
scene over", the twin's plain light grey. The sunset warms the stage's arm,
but its grass less than the twin's. TurboWarp's block list had all 33
blocks, walls and grid among them, and the KIND menu offered all 22 things,
with and without a twin. `arm_gazebo` 201, `arm_station` 2082.

**Ninth round, x y z, the invisible walls, and stands** (2026-10-29,
isolated as before, headless TurboWarp). The operator asked for x, y and z
on the stage, and for walls that can be switched off, not only hidden; and
found they could not pick up what they had added.

- The corner axes, the tool's caption and the axis menu say x, y and z, and
  so do the blocks that take a place: "move to x [] y [] z []", "add ... at
  x [] y []", "move the ... to x [] y []". Only the words: a saved program
  sends what it did. Checked that the axes and the places agree: blocks
  added at x 20 y 0, x 0 y 20 and x 10 y -15 sat on the red line, the green
  line and where they should, in the twin's overhead camera and on the
  stage.
- **"turn the invisible walls [off]"** presses the CONTROLS' Invisible
  walls button (`/joy` 13, through block code's button 10), only when they
  are not already as asked, as it is a toggle. With the walls on, "move
  down 25" from HOME stopped at z 6.1 cm; with them off, the next one went
  to z -18.8 cm, under the floor, on the screen arm. Their drawing in the
  twin goes and comes with them. They come back on by themselves when the
  program that turned them off disconnects or the gate closes (BLOCK CODE
  off, the real arm switched in): the bridge publishes
  `/arm_teleop/set_enclosure`, as the `/joy` button may no longer be
  pressed by then; seen in the bridge's log and on `/arm_teleop/enclosure`.
  The real arm gets a new stack, with teleop's walls on, whatever a
  program did (`scripts/arm_stack.sh`, D-024).
- **Nothing on the floor can be picked up with the walls on.** The
  operator's twin log: a satellite added on the floor ("where the gripper
  can't reach it: put a stand there"), the arm driven down until the walls
  stopped it, and three closes, each 33 mm above the satellite's centre.
  Teleop holds every link, the gripper's tips too, 20 mm off the floor. A
  pickable thing added on the floor now gets a stand under it
  (`SceneWorld.stand_under`): "Added the satellite, on a stand: the gripper
  can't reach the floor." Then a satellite added with no stand was moved
  above, moved down onto, closed on and carried, held throughout. Every
  pickable kind is picked up that way in `test_sim_scenes.py`.
  **Superseded the same day**: the operator asked for the stand to go, and
  the grab below now reaches the floor, so there is no stand and no
  warning.
- **Close is enough to grab** (asked the same day): the twin's grab
  counted the grasp point within 8 mm of a thing's box; now 20 mm
  sideways and 45 mm along the tool, so the operator's close 33 mm over a
  satellite's centre is a grab and one 80 mm over is not
  (`test_sim_scenes.py`). 45 mm, first 30, so that a thing on the floor
  can be picked up: pointing down, the guard stopped the grasp point at
  61 mm over the floor on the mock stack, 46 mm over a 30 mm block's
  centre. From TurboWarp: a satellite added on the floor, "move down"
  stopped at 5.4 cm, the close took it, and it was held 10 cm up. Every
  pickable kind is picked off the floor at 65 mm in the tests. A thing
  grabbed off to one side is pulled onto
  the jaws' line across them too; a copy without that line failed its
  test. Of things close together, the nearest is taken, as before. The
  twin only: the real gripper still has to close on the thing.
- `arm_gazebo` 215, `arm_station` 2085 (one run in three had one failure,
  while the private rig ran on the tests' own domain 93; not seen with it
  stopped, not looked into).

**Tenth round, squares, numbers, heights, groups, and BLOCK CODE's
switch** (2026-10-29, the private rig and a headless TurboWarp).

- **Squares, not cm.** One square is the grid's 5 cm (`runner.SQUARE_M`,
  `sim_scenes.GRID_SQUARE_M` and the extension's `SQUARE_M`, held together
  by `test_blocks.py`). "move up 2 squares", "move to x 4 y 0 z 4", "add
  ... at x 4 y 1 height 3"; reporters and answers in squares ("Moved 1
  square."). Measured: "move to x 4 y 1 z 4" said "Got there" with the
  tool at x 4; a block added at height 3 reported 3.3 (its centre).
- **The grid is numbered**: a line every square, all alike, and -6 to 6
  in seven-segment digits along all four edges, each row upright from
  outside its edge, so each corner camera reads two. Seen in the stage,
  the overhead and a corner camera; the first digits (2.5 mm strokes, pale)
  were too faint on the light grey floor and were made bolder and deeper
  (not looked at again after that).
- **Heights**: a thing added at a height stays there until picked up and
  let go of, then falls as anything does; "put the blocks back" puts it
  back in the air. A platform at a height holds what lands on it. 0 to 8
  squares. `SimEdit` gained `z`: `arm_interfaces` needs building, with the
  station closed.
- **Five groups**, each its own colour. TurboWarp runs one file once per
  address, one load at a time, and each load must register something, or
  the project does not load. With one address for all five groups it ran
  the file five times (every group five times, five connections); with a
  run that registered nothing, "Could not load project". So each group has
  its own address (`?group=`), the first run builds the shared state and
  later ones register their group on it. The file's own `const URL` (the
  bridge's address) hid the browser's: `new URL()` threw, every run thought
  it was for all groups, and four hung. `window.URL` now. The list's order
  is the project's first use, so the starter puts its blocks in group
  order. A program saved before the groups loses the blocks that moved.
- **BLOCK CODE switches to the simulation itself** (D-050 amended): the
  PIN and warning of SWITCH TO SIMULATION, then on by itself at
  ON_SCREEN, the cameras window turned to SIMULATION. Unit-tested only:
  not pressed on a station with the real arm.
- **From the HOME saved now, one square is too far most ways.** The tool
  at x 3.5, y -1.6, z 4.1 squares: up stopped after 0.7, left after 0,
  right 0.4, back 0.3, forward 0.8 (the walls); only down went its whole
  square. The starter's first program is now "go home, down 1, close,
  open, go home". Why the other moves stop was not looked into.
- The rig's stack was stopped at 18:59:47 by something outside it, with no
  line in its log, while the operator's station was being started
  (19:03-19:10). Not looked into; the rig was started again.
- `arm_gazebo` 221, `arm_station` 2156.

**Eleventh round, the programs on the Stage** (2026-10-29, the private rig
and a headless TurboWarp). The operator found Scratch's own blocks beside
the arm's "don't really apply": with the robot sprite selected, Motion's
"move 10 steps" moved the sprite. An extension cannot take Scratch's
categories away, so the starter project now has no sprite: its programs
and notes are on the Stage, which opens selected, and Motion says "Stage
selected: no motion blocks". The tower program starts on "when stage
clicked" (click the arm's picture). The Stage has no speech bubble, so a
block that fails there says why in a red banner over the picture for 6 s;
on a sprite a student adds, the sprite still says it. Seen: the project
opened with the Stage selected and nothing else; "move above the dragon"
showed its sentence in the banner, wrapped to two lines, and 6 s later
the banner was gone. `test_blocks.py` 117 passed. The full `arm_station`
run had 6 failures, all in `test_joy_frame.py`, which another session was
editing with `arm_teleop`'s contract at the time (22 buttons for 20).
**A private `arm_interfaces` goes stale**: the rig's own copy, built
earlier, lacked a message (`SceneObjects`) a peer committed since, and
the offscreen station died at start (`ImportError: cannot import name
'SceneObjects' from 'arm_interfaces.msg'`), which showed only as "Switch
on BLOCK CODE on the station" on the stage. Rebuild it before each rig
run.

**Twelfth round, block code's own look** (2026-10-30). The operator
asked for the numbered grid by default, and the walls off, while block
code controls the simulation. `twin_scene` reads `/station/code/enabled`:
while it is true, a scene built anew - a mission opening, "start the
scene over", or no mission at all, which then builds block code's own
scene - starts with the grid on and the walls not drawn
(`sim_scenes.block_code_look`). Switching BLOCK CODE on or off with a
scene up sets the two in place and puts them back, leaving what a program
added; "put the blocks back" keeps what a program changed. **Only the
walls' drawing**: teleop's invisible walls stay on, because "move down
until the arm stops" stops on them, and with them off it would go through
a thing and the floor (the starter's tower program uses it); "turn the
invisible walls off" still turns them off. Tested on `twin_scene`'s own
`_build` and `_show_code_look` with Gazebo stubbed out (no mission, on then
off; on before the first build; on mid-scene, a grid hidden and the blocks
put back, then started over), and `test_sim_scenes.py` 237 passed. No
private rig: the operator's station was running (s9.5, "A private rig
shares the station's process names"). `arm_gazebo` is symlink-installed,
so it was live for the station's next twin when saved, and **the station's
own twin ran it that evening** (its `twin_scene` log, read 2026-10-31; the
`block_bridge` beside it on port 8000, the station's): Block stacking
built at 22:42:51; BLOCK CODE on at 22:44:31, `block code on: grid on,
walls not drawn`, in place; block code's own scene at 22:47:38, with no
mission open; Block stacking again at 22:47:59, built with BLOCK CODE on;
`block code off: grid off, walls drawn` at 22:50:33. That the code ran in
Gazebo, in the operator's configuration; not how the picture looked,
which nobody has reported.

### 9.4 Not tried yet

- **"use the" on the station** (D-057, 2026-11-02): tested in pieces only.
  arm_power's swap is unit-tested with fakes, never run with the real
  `arm_stack.sh`; how long a change takes is not measured; the twin
  restarting with the new tool, and the stage's picture getting the new
  description while TurboWarp is open, were not seen. What was run: the
  twin's magnet in a private Gazebo (on: "picked up block"; off: "let go
  of block"), and the new blocks in a headless TurboWarp against a
  stand-in bridge (the Tool group's seven blocks; "tool on the arm" read
  "magnet" from the status).
- **The world blocks from a person's TurboWarp**: the eighth round ran
  them from a headless one, through the same block functions a script
  calls, not by clicking.
- **Why the operator saw no grid or walls blocks** (2026-10-29): the bridge
  their TurboWarp loaded from was serving the file with both, byte for
  byte, and a fresh TurboWarp listed both. Not found; to be looked at
  again on the next start. Their missing spaceships and rocks are
  explained: the first blocks ran before the twin was up, and until it
  is, the menu fell back to the five everyday things (fixed).
- **Anything a person has seen of the second to fourth rounds**: the 3D
  arm on the trailer's monitor, how smooth it is there, the starter
  project opening from the icon, the sprite's bubble. All of it was seen
  only in screenshots of a TurboWarp with no window.
- The MISSION LOG's BLOCK CODE and PROGRAM lines: wired and in the log
  catalog (`test_student_logs.py` passes), never read off a running
  station.
- The picture with the adaptive gripper, the magnet, or a camera or lidar
  mount: drawn from whatever the description holds; only the flexible
  gripper was run. A TOOL change while TurboWarp is open (a new
  description, so a new model message) was not tried.
- The real arm: refused by design.
- Two programs at once: the second replaces the first.
- The mission blocks on a person's station: the twin there is started by
  the cameras window, and the voice is the real one.
- The space missions' scenes with the scene blocks; only Block stacking
  was run.
- The room's real lights from block code: a program setting them would
  fight the mission's own lighting, which the GUI owns as one latched
  scene (D-030); not designed yet. The simulation's light is done.

### 9.4a Mission ideas the world blocks make possible (not built)

- **Night shift**: a scene with `light: night` (a scene file can start in
  the dark now); find and stack the blocks by flashlight.
- **Build it yourself**: an empty scene and a goal written as a program -
  add stands, add blocks, then fly them into a tower.
- **Colour sorting**: blocks of mixed colours; put each on the stand of
  its colour, checked with "[thing] [forward/left/up] cm".
- **Moving target**: the teacher's program moves the pad every 20 s;
  the students' program must find it ("pad forward cm") and deliver.
- **Day and night**: a program that turns the light down as a timer runs,
  the flashlight the only way to finish.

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
- **`turbowarp-desktop` with ANY argument opens the editor**, on the
  operator's display. A third time, the second round: `--version`. It
  takes every argument as a file to open. Start it only with `env -i` and
  no `DISPLAY` or `WAYLAND_DISPLAY`, below, and then nothing can appear.
- **TurboWarp runs with no window, for tests:**

  ```
  env -i HOME=$HOME PATH=/usr/bin:/bin /opt/TurboWarp/turbowarp-desktop --ozone-platform=headless --user-data-dir=<scratch>/profile --remote-debugging-port=9223 --use-gl=angle --use-angle=swiftshader --enable-unsafe-swiftshader [project.sb3]
  ```

  Its own profile keeps it off a TurboWarp already open: TurboWarp keeps
  one instance and a second start hands its files to the first, on screen
  (`second-instance` in its `src-main/index.js`); that the lock is per
  profile is Electron's rule, and was not tested against an open one. The
  stage renders, WebGL and all. Drive it over the DevTools protocol:
  `Runtime.evaluate` with the page's `vm`, `Page.captureScreenshot`.
  **The window is 1x1** until `Emulation.setDeviceMetricsOverride`, and
  the override lasts only as long as that DevTools connection: a later
  connection's screenshot was all black, which looked like a bug in the
  picture and was the harness.
- **A "go home" from home was missed.** With the arm already home,
  teleop is in HOME for a tick or two; the bridge read the mode at 20 Hz
  and never saw it, so the starter project's first block failed with "The
  arm didn't start going home." The bridge now counts every HOME it hears
  (`World.homes`). The offscreen Python client of the first round never
  sent "go home" from home.
- **Stopping clears speech bubbles.** The extension made the sprite say
  why, then stopped the program, and Scratch's stop resets every bubble:
  nothing was said. Stop first, then say.
- **block_bridge never exited while TurboWarp was connected.** No error,
  no log line: SIGINT closed the listening port and the process stayed,
  holding TurboWarp's connection, until killed. websockets 10.4's server
  waits for the listening server to close before closing its connections,
  and Python 3.12's `Server.wait_closed()` waits for the connections. A
  task dump (an asyncio `all_tasks()` stack print on SIGUSR2) showed it
  parked at:

  ```
  File "/usr/lib/python3/dist-packages/websockets/legacy/server.py", line 767, in _close
  ```

  The first round's "exits 0 on SIGINT" was measured with nobody
  connected. The bridge now closes its connections itself first.
- **A symlink-installed package's files live in `src/`.** The first mesh
  server refused any file whose real path left the package's share
  folder, and `arm_description` here is built with `--symlink-install`:
  every model is a link into `src/`, so every model got 404, and the
  stage showed only the URDF's boxes, which looked like a broken gripper.
  `curl` on one URL showed it. The check is now on the path as written
  (no `..`, inside the share folder).
- **RViz ignores a `.dae` file's up axis; three.js does not.** The
  myCobot's link4 is its one `Z_UP` file. three.js's ColladaLoader turned
  it a quarter turn, as Collada says to, and the wrist hung apart from the
  elbow. `strings /opt/ros/jazzy/lib/librviz_rendering.so` holds
  `IMPORT_COLLADA_IGNORE_UP_DIRECTION`, and the URDF's origins were written
  against RViz. The extension undoes the loader's turn.

- **Drawing on every message fell behind, and the bridge hung up.**
  The stage was redrawn for each picture and scene message, up to 20 a
  second, and under software rendering one draw took 112-119 ms (timed
  five times in the page). TurboWarp, busy drawing, read the WebSocket too
  late for the bridge's 2 s ping, and the bridge closed it between two
  blocks; the next block said "Not connected to the station." and the
  program stopped. Messages now only ask for a draw, done at most every
  50 ms from the newest state, and the tower program then ran to the end.
  How long a draw takes on the station's GPU is not measured.
- **A stick held at 35% moved the arm about as fast as a full one.**
  Teleop caps each tick's joint motion by the speed row's level, and at
  this arm's speeds both hit the cap: 4 cm took 4.6 s at 0.35 and 4.4 s at
  1.0, with `/joy` checked carrying 0.35 and 1.00. The first "set arm
  speed" scaled the stick; it now presses the speed row.
- **A TurboWarp test takes port 8000 from the operator's station.** The
  starter project's address is `http://localhost:8000/`, so a test bridge
  for TurboWarp has to sit there - and the operator restarted the station
  during one: its `block_bridge` logged

  ```
  [ERROR] [block_bridge]: cannot listen on localhost:8000: [Errno 98] error while attempting to bind on address ('127.0.0.1', 8000): address already in use
  ```

  and exited, so BLOCK CODE did nothing until the station was restarted
  again. The same restart ended the test stack's own `cartesian_teleop`
  (why was not looked into). Run TurboWarp tests only while the station is
  closed, and everything else on another port (`-p port:=8010`) with a
  Python client.
- **A symlink-installed node is live before its message is built.**
  `twin_scene.py` is installed as a link, so the first version, importing
  `SceneState` before `arm_interfaces` was rebuilt, would have failed to
  start in the operator's next twin: no blocks in any mission. Caught
  minutes later, with no twin running; the import is optional now, and
  the bridge's too.
- **Gazebo's ambient light is fixed while it runs**, and at its default
  of 0.4 a "night" with the sun off was still half as bright as day. The
  dark had to be built into the twin's world: almost no ambient, a fill
  light to keep the day.
- **A backgrounded `ros2 launch` left its nodes running again** (the
  trap in CLAUDE.md): SIGINT to the prototype twin's launch left its
  `gzserver`, bridge and nodes up, and the next two trials read frames
  from that old Gazebo, every number wrong. Found because two different
  worlds gave the same brightness to the decimal. Trials now stop every
  process in the launch's session, by PID.
- **The symlink trap, from the other side.** `twin_scene.py` is live from
  `src/`, and the installed `arm_interfaces` has neither `SimEdit` nor the
  look fields: the first version imported both in one `try` and would
  have stopped publishing the scene for the operator's next twin, then
  failed setting fields the old message lacks. Caught before any twin ran;
  the imports are separate and the look fields set only where the message
  has them.
- **A missing file killed the mission's scene.** The first catalogue
  version read `config/things.yaml` from `install/`, where it did not yet
  exist (a new file needs a build even in a symlinked package), and the
  error went up through the service callback and ended `twin_scene` - the
  scene with it, and every later block said there was no simulation. As
  `twin_scene` is live from `src/`, the operator's next twin had the same
  bug until `arm_gazebo` was built. An edit now never ends the node: any
  error is answered as a sentence.
- **Gazebo refuses a new model under a name it is still removing.**
  `remove` takes effect a moment later, so a sky taken away and put back
  under the same name in the same instant was refused - every other
  background came up without its ground and scenery, alternating, which is
  what gave it away. Things and decor made again now get a fresh name, and
  `twin_scene` keeps which name each has. The walls too. **And a whole
  scene** (2026-10-30): a mission's scene put up straight after another's
  reused `scene_sky` and `scene_ground` and lost them, leaving the last
  scene's ground. Seen as Gazebo's `Entity named [scene_sky] of type [2] not found, so not removed.` on leaving it; `_put_up` now renames
  anything named as a model it has just taken down (`station-roadmap.md`,
  "Five more space missions").
- **A method named like an attribute is never called.** The helper for
  those names was `_gz`, and `self._gz` is the node's Gazebo connection:
  every edit said `TypeError("'Node' object is not callable")`, and the
  first pose sent each tick ended the node. Live from `src/` for the
  operator's twin until renamed; none was running. `test_twin.py` now
  fails if a `TwinScene` method shares a name with an attribute it sets.
- **A test client that blocks misses pings.** The world client took twin
  frames with a blocking subprocess, and the bridge closed it for a
  missed ping, as it would a hung TurboWarp. The frames are taken in an
  asyncio subprocess now.
- **The installed `arm_teleop` predates `src/`.** A peer's Fastest
  (`00eac10`) put `speed_fastest` in the station's scheme and teleop's
  contract in `src/`, and only `src/`: a station from `src/` with the
  installed contract said `control panel unavailable (always:
  'speed_fastest' is not a button)` and had no CONTROLS. Build
  `arm_teleop` with `arm_station`, or the icon gets the same.

- **The stage drew a summary of the scene, and it showed.** Colours for
  the sky and ground, boxes for things, nothing at all for a thing made
  only of parts, and walls from teleop's setting rather than the twin's.
  Each was a fair stand-in while the twin's world was plain; the
  landscapes made every one visible at once. The stage now draws from the
  twin's own part list, so a new background or thing needs nothing on
  the stage's side.
- **A room seen from above is its roof.** The stage's camera sits at
  0.85 m; the bay's ceiling is at 0.75 m, and the first bay shot was
  nothing but grey. The twin's cameras are inside the room. The stage
  leaves out scenery starting above 0.55 m within 1.5 m of the arm, which
  takes the ceiling and its lights and keeps the planets and the Earth,
  all over 3 m away.
- **A menu reads the scene as it is when it opens.** With no twin yet the
  KIND menu had no scene to read, and offered the five everyday things.
  The operator's first 35 blocks that day ran before their twin was up.
  The bridge now sends the whole catalogue while no twin runs.
- **TurboWarp on another port runs the blocks sandboxed.** Only
  `localhost:8000` is trusted (9.6); `localhost:8010` gets a prompt, and
  "Allow" runs the extension in a worker, with no page, so no 3D stage.
  For a test on 8010, while the station holds 8000: click Deny over
  DevTools, then make the VM's security manager say yes, and load the
  project again:

  ```
  const s = vm.extensionManager.securityManager; s.getSandboxMode = () => Promise.resolve('unsandboxed'); s.canLoadExtensionFromProject = () => Promise.resolve(true);
  ```

  then `vm.loadProject(bytes)`. The Deny leaves a red "Could not load
  project" box over the stage, which every screenshot shows as a red wash
  until `.ReactModalPortal` is removed. A block is run with
  `vm.runtime._primitives['<group>_<opcode>'](args, util)`, `<group>`
  being its group's id since the five groups (the tenth round), and a
  dynamic menu read from `vm.runtime._blockInfo`'s `menuInfo`.
  **With the groups, the project asks once per address**: keep clicking
  Deny until no prompt is left, or the later `loadProject` waits behind
  the prompts still queued and never returns. And the red box is not
  always the Deny's: check `vm.runtime.targets` is not empty before taking
  a load as good.
- **And it still talks to port 8000.** The blocks' WebSocket address is a
  constant, `const URL = 'ws://localhost:8000'` in `arm_blocks.js`, and
  `serve_file` serves the file unchanged. So a TurboWarp that loaded the
  blocks from 8010 opens its connection to whatever holds 8000: the
  operator's station when it runs, whose bridge takes one program at a
  time and drops the one it had. Read from the code on 2026-11-11, not
  seen happen. D-068's test (9.7) served a copy with every
  `localhost:8000` turned into 8011, from a stand-in that asserted none
  was left, and the project's `extensionURLs` the same.
- **`a && cmd &` again.** `cd <kit> && source env.sh && setsid python3
  ... &` backgrounded the whole list: the shell stayed in
  `src/arm_station`, so the next line's headless TurboWarp put its
  profile there, and the PID files named a wrapper. Found in
  `git status` and with `ps --ppid`, before anything was signalled; the
  files were removed. The CLAUDE.md row, re-hit with it in context.
- **One file, several extensions: TurboWarp runs it once per address,
  one at a time, and each run must register something.** Read from its
  code (`app.asar`): the unsandboxed loader is a queue of one, adding a
  `<script>` per load, and a load is done when the script registers. Two
  ways it failed, the second worse:

  ```
  Could not load project: You may be able to recover an older version of the project from automatic restore points or other backups.
  ```

  With one address for all five groups, the loads all started before the
  first had finished, so the "already loaded" check missed, and the file
  ran five times: 25 categories, five connections taking turns with the
  bridge's one. A guard making later runs register nothing stopped the
  project loading at all: the box above, and no targets. What works: an address per group (`?group=`), each run
  registering only its group, the first one building the shared state
  (`window.armBlocksCore`), and each run using its OWN `Scratch` (the
  first run's refuses registrations once loaded: "Too late to register
  new extensions"). The list's order is the order the project's blocks
  first use the groups.
- **A name the file defines hides the browser's.** The extension's own
  `const URL` (the bridge's WebSocket address) made `new URL(...)` throw,
  and the `try` around it quietly answered "every group", so the first
  run took all five and the other four hung. `window.URL`. Found from
  `vm.extensionManager.workerURLs` (one address loaded of five),
  `_loadedExtensions` (all five ids from run 0) and
  `loadingAsyncExtensions` (4).
- **Search `app.asar` (about 70 MB) by fixed string and offset.** A
  `grep -o '.{0,300}word.{0,900}'` ran past two minutes; `grep -a -b -o -F
  'extensions.register='` gave the offsets in seconds, and `dd` around
  them showed the code.
- **A private rig shares the station's process names.** The station's
  scripts find stacks by name (`lib_sim_procs.sh`), on every domain:
  `kill_sim.sh` (the station's close) reaps them, and `run_robot.sh`
  (the station's start, TURN ARM ON/OFF) refuses to start beside another
  stack's publishers. On 2026-10-29 the rig on domain 93 lost its teleop,
  controllers and launch at 18:59:47, no line in its log, while the
  operator's station was being started; the station's stack log, written
  over at each start, held only its 19:09:56 start, so whether an earlier
  start was refused because of the rig is not known. The rig then went on
  failing quietly: every move "can't go there (moved 0 squares)", "go
  home" did not start, and `/arm_teleop/mode` was not heard, which is
  what showed it. Check `/arm_teleop/mode` on the rig's domain before
  blaming a block, and ask the operator before running a rig while they
  use the station.
- **The tests' domain is the rig's.** `test_blocks.py`'s station tests and
  the rig both used domain 93; one full run in three, made while the rig
  ran, had one failure, and none with it stopped (not looked into). Run
  the suites with the rig stopped, or give the rig another domain.
- **An interrupted call may have done part of its work.** The tool reported
  a call rejected, and its edit to the rig's `reload.sh` had gone in: the
  next run's assert, finding the new text instead of the old, said so.
  Read the file before running an edit again.

- **`twin_scene`'s logic can be run without Gazebo.** Make the node with
  `object.__new__(twin_scene.TwinScene)` (no `Node.__init__`), set the
  attributes `_build` reads (`_dir`, `_world`, `_built`, `_wanted`,
  `_spawned`, `_gz_names`, `_generation`, ...), and stub the methods that
  talk to Gazebo: `_spawn_decor`, `_replace_decor`, `_create` and `_remove`,
  `_apply_light`, `_set_hold`, `_set_walls` (record its argument) and
  `get_logger`. Then `_build`, `_put_up`, `_on_code` and `_show_code_look`
  run for real on real scene files. On 2026-10-30 that stepped block
  code's look through three cases while the operator's station was
  running, with no process of the station's names started.
- **A latched flag can arrive before the first build, and a state applied
  twice remembers itself.** `/station/code/enabled` is latched; if its
  `true` came before the twin's first build, the build applied block
  code's look and the next tick, still holding the change, applied it
  again - recording the walls it had just hidden as "the scene's own", so
  switching BLOCK CODE off would have left them hidden. Caught on reading,
  before any run: a fresh build reflects the flag, so `_build` clears the
  pending change. Anything that saves "what to put back" must save it
  once, from the state before it acted.
- **Log every change of state, and the operator's machine answers later.**
  `_show_code_look` logs each switch ("block code on: grid on, walls not
  drawn"). Written for debugging, it is what showed, the next morning,
  that the station's own twin had run the change in the operator's
  configuration, with times, though no session watched it happen
  (`~/.ros/log`, found by grepping that line).

- **A thing drawn by its parts alone was in no menu** (2026-11-02, the
  user: "once something is added to a scene ... unless it is a launch pad,
  it cannot be removed"). Every thing menu (remove, move, colour, "move
  above", "[thing] x") left out things marked `visible: false`, from
  before the stage drew parts; in Build the Rocket that is the engine,
  fuel tank, capsule and their carts, and in the catalogue the satellite,
  rocks, lander and more. So one added could never be picked again. The
  twin was not at fault: in a private Gazebo, `twin_scene` from `src/`
  added and removed a block, a crate, a stand and a pad, and `gz model
  --list` showed each gone. The bridge's log had no remove at all that
  day: the block never got a name to send. The menus now list a thing
  whose box or parts are drawn (`seen` in `arm_blocks.js`, from the look's
  part owners); the stand under a floating astronaut, which has neither,
  stays out. Measured in a headless TurboWarp fed Astronaut Rescue by a
  stand-in bridge: "airlock, astronaut", and "airlock" alone with the old
  file.
- **Scratch's categories can be cut after all.** The eleventh round's
  "an extension cannot take Scratch's categories away" holds for the
  extension API, but TurboWarp gives an unsandboxed extension its block
  editor (`Scratch.gui.getBlockly()`), and every change of the block list
  goes through that editor's `WorkspaceSvg.updateToolbox`. Wrapped, it
  drops `<category id="looks">` while the Stage is the editing target.
  Measured in a headless TurboWarp 1.17.0 (2026-11-02): the Stage's list
  lost Looks and kept Motion's "Stage selected" label, a sprite kept
  Looks, the starter project opened without them, and switching to the
  Stage with Looks open on a sprite landed on Motion, no error. Not seen
  on the station's screen.

### 9.6 TurboWarp loads `http://localhost:8000/` extensions without asking

Read from TurboWarp Desktop 1.17.0's own code (`app.asar`,
`dist-renderer-webpack/editor/gui/index.js`), 2026-10-28: an extension
URL is loaded automatically and unsandboxed when

```
e.startsWith("https://extensions.turbowarp.org/")||e.startsWith("http://localhost:8000/")||II.has(e)
```

(the last being ones the person allowed this session). `localhost:8000`
is its extension developers' test server. Any other URL in a project gets
a prompt; a `data:` URL, as "Files" makes, gets a prompt with an
unsandboxed tick box. So `block_bridge` serves the blocks there, on its
WebSocket's port (moved from 9300), and the starter project names that
address. **Would break if** a later TurboWarp drops the rule: the starter
project would then ask to load the blocks, which is the first version's
one click, not a failure. Nothing else on the station host uses port 8000
(`ss -ltn`, 2026-10-28).

### 9.7 What the say block may say (D-068, 2026-11-11)

The user: "the message feature in the block code is great, but im worried
about students typing something obscene...". The station's voice reads a
say block's words to the whole room. Of three options the user chose
"Both. Phrases by default, with filtered free typing unlocked by the PIN."

**What a student sees, from the desktop icon:**

- **say [Hello! v] out loud** has a menu of the station's 24 phrases
  ("Hello!", "Mission complete!", "Three, two, one, liftoff!", the
  starter project's two, ...). Anything else that reaches it, a join
  block, a variable, or an older project's typed words, is refused: the
  program stops and the picture says "The station says only the words in
  the say block's list. Pick some from its menu." A phrase is matched
  whatever its case and stops ("hello" is "Hello!").
- **A grown-up lets them type**: mission list, Options, "Let block code
  say typed words", then the PIN. The message strip says it lasts until
  the station closes and that no filter catches everything. In TurboWarp
  a new block, **say my own words [Hello!] out loud**, appears under
  Mission, with no reload. Typed words that hold a word on the lists are
  refused: the program stops with "The station won't say that. Try other
  words." The refusal never repeats the words.
- **Unticking it** (no PIN: it only makes the station safer) hides the
  block again, and the station says phrases only.
- **Every start of the station is phrases only.** The choice is not kept
  (this session's reading of "by default", D-068).

**Where things are:**

- `resources/blocks/say_words.toml`: the phrases, and the lists the
  typed words are checked against (`inside_words`, `whole_words`,
  `phrases` for words in a row like "mike hunt", and `allowed`). The
  bathroom words ("poop", "fart", "butt", ...) are a marked group a
  grown-up can delete. A change needs `colcon build --packages-select
  arm_station` and the station restarted.
- `blocks/words.py`: the lists read, and the check. `block_bridge` is the
  gate, not the extension: the blocks run inside TurboWarp, where a
  student can put any text into any block. The GUI sends the switch
  latched on `/station/code/typing` (`station-contracts.md`).
- A refused say goes in `block_bridge`'s log with its words (`say refused
  (typed, filtered): '...'`), so a false refusal can be found and the
  lists mended.

**How the check reads words: as the voice would say them**, since a list
of spellings misses misspellings that sound the same ("phuck"). Case,
accents and dots between letters go; numbers and signs inside a word read
as letters ("sh1t", "a$$"); letters typed one at a time are joined ("f u c
k"); "ph" is "f", "ck", "c" and "q" are "k", "x" is "ks". A root in
`inside_words` is refused anywhere in a word, any letter held longer
("fuuck"); a `whole_words` word only as the whole word, a letter typed
three times or more standing for one or two ("asssss"), never twice, so
"cook" is not "cock". A starred word ("f*ck") is refused if one or two
letters in place of a star make a listed word, a root needing typed
letters on both sides of the star, or if it is as many stars as letters
("f***"). The module's docstring has the rest.

**No list catches everything**: a rude word split by a space ("fu ck"),
one in another language, or a new sound-alike gets through. That is why
the phrases are the default.

**Measured (EMPIRICAL, 2026-11-11, the OptiPlex):**

- The station's own words: every sentence of the 13 seed missions, the
  MISSION LOG's messages, the starter project's notes and the 24 phrases,
  543 sentences: none refused, 72 ms for all of them.
- A dictionary, `/usr/share/dict/american-english`, 74,744 words: 145
  refused, 1.2 s. The everyday-looking ones among them: FCC (it reads as
  "fck"), Cox, Dix, Dick, Hell, secs and niggardly. The British list,
  74,181: 146. The first run refused 150: Fuchs, Fukuoka, Fukuyama,
  fuchsias and shiitakes went into `allowed`, and "fk" came off
  `whole_words` (FCC stayed, by "fck").
- A headless TurboWarp 1.17.0 (the 9.5 recipe), the real starter project
  and the real blocks, both pointed at port 8011, against a stand-in
  bridge there with the real lists and check, no ROS. The starter's two
  say blocks loaded as phrase menus (read from the VM), the one on screen
  drawn as a dropdown (a screenshot), and the menu held the 24 phrases
  from the status. "say my own words"
  was not in the block list; the stand-in sent `typing` true and it was;
  false, and it was not. Read back through "arm message": "Hello" said;
  "I like rockets" refused as not a phrase, and the program stopped (the
  extension sent `stop`); with typing on, said; "f u c k" refused as rude;
  typing off again, typed words refused.
- `test_block_words.py`, 114 tests; the whole `arm_station` suite, 2966
  passed, on the code as committed. Broken in a scratch copy, the
  unbroken copy run first (114 passed): the bridge's check taken out, 2
  failed; the old star rule put back, 3 failed (below).

**Lessons:**

- **Run a word filter over a dictionary and the station's own text
  before trusting it.** The first lists had four false refusals that only
  re-reading found ("rapist" in "therapist", "wank" in "swanky", "fck" in
  "selfcare", and "cock" in "cook" while any letter could be held
  longer), and the dictionary found six more.
- **A timing that is too fast for the code is a finding.** 40 starred
  words checked in 1 ms, where each should have tried 702 fillings: the
  first filling of "ro*ket" that matched had stopped it, at "ro" + "fu" +
  "ket", which holds "fuk". Every starred word with a k after the star
  was refused. A root through a star now needs typed letters on both
  sides of it; 40 starred words take 159 ms, so `block_bridge` checks in
  a thread, off the loop the 20 Hz tick runs on.
- **TurboWarp's first page is its update checker.** DevTools' `/json`
  lists `tw-update://./update.html` before the editor,
  `tw-editor://./gui/gui.html`; a driver taking the first page reads a
  page with no `vm`.
- **`said` is an Arm block**: `vm.runtime._primitives['armblocks_said']`,
  not `armmission_said`, though "say" is in Mission. The `<group>` is the
  block's own group (9.5).

**Not tried yet:** built into `install/`; seen on the station from the
icon (the Options line, the message strip, the menu in a real TurboWarp
window); the real `block_bridge` under ROS with the GUI's switch (its gate
is tested without ROS, the topic wiring by reading the code); the voice
saying a phrase through it.

### 9.8 z counts up from the floor (2026-11-30)

The enclosure's floor is 0.070 m up in base_link since 2026-11-30, where
joint 1 begins (`enclosure.yaml`), and no longer base_link's 0, the bottom
of the arm's base. A program's z stays the height over the floor, as it
was while the floor was base_link's 0, so its numbers keep their meaning:

- `runner.parse(request, floor)` adds the floor to a "move to" point's z;
  `World.floor` takes it off again for "Stopped N squares up".
- The picture always carries the floor (`floor`), with the walls hidden
  too, and the stage draws its floor there; the extension's `floorZ()`
  takes it off the stage's Tool line and the tool and thing reporters'
  z. x and y are from the base, as before.
- "add ... at height" was counted from the floor by the twin
  (`sim_scenes`), so height 0 is on the floor.
- `block_bridge` reads the floor from the enclosure file it already reads
  (`blocks/node.py`, `self.floor`).

Tested in `test_blocks.py` (four tests, the extension's part by its text);
not run in TurboWarp or on the station. Station Lite's block code is NOT
changed (`station-lite.md` s7, "Not done").
