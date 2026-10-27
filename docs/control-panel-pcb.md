# The control panel's PCB (KiCad)

> **STATUS: FORWARD-LOOKING INTENT, and a session handoff (2026-10-25).**
> Nothing is ordered, built or measured. **Except** "Layout traps" and
> "Routing runs" (2026-10-26), which are EMPIRICAL: what KiCad and
> Freerouting did, from their logs and DRC reports; and "A second
> opinion" (2026-10-27), an outside review's findings, each checked
> against the netlist; and "At the Hive" (2026-10-27), the change made
> for the Hive's PI, checked on the files. The user is learning KiCad by
> drawing the board, with an assistant walking them through it. It
> records what the user has said, what was recommended but not yet agreed,
> and how far the walkthrough has got. The circuit itself is in
> `control-panel.md`: section 9 is the panel as built and measured,
> section 10 the plan for the lights, displays and key switch. **Read
> section 10 fresh each time:** another session was still revising it on
> 2026-10-24 and 25 (the key switch moved to GPIO 3 and the ADC to GPIO 20
> and 21, both proposed). Its pin tables are not copied here on purpose.

## What the user wants

A printed circuit board to replace the panel's breadboard, so that it is
more compact and more durable. It is drawn in KiCad by the user. **The user wants a walkthrough, not
generated files:** explain each step and review their work; do not write
`.kicad_*` files unless asked. Screenshots or the project files (text)
are how to see their work. (On 2026-10-25 the user asked for the
schematic's fixes to be made, and they were: see "Where the walkthrough
is".)

## Said by the user (2026-10-24)

- **Every lit button and switch has its light on two terminals of its
  own**, so every light gets its own ULN2803 channel (answers
  `control-panel.md` s10, question 1).
- **No LED strips on the panel.** The panel lights are individual 12 V
  lights, so no MOSFET channel is needed.
- **The displays use bare MAX7219 chips**, not ready-made boards. So each
  display needs a small board of its own with its MAX7219 behind it (s10,
  "Wiring a display"), plus a 5-wire chain from the main board.
  **Superseded 2026-10-25:** the MAX7219s stay on the main board, and each
  display is wired to it by its 12 pins (below).
- **Chips go in sockets**, not soldered. Machined (round-pin) sockets
  recommended. In KiCad, use the footprints whose names end in `_Socket`.

## Decided by the user (2026-10-25)

- **The machine: the Hive's LPKF ProtoMat S103**, Georgia Tech's ECE
  makerspace (from the Hive's own page, which the user pasted). It drills
  and mills double-sided FR4, 18 or 35 um copper (0.5 or 1 oz), free to
  trained users. **No plated holes.** The Hive's advice: make each via a
  1 mm hole (not counting the annular ring) with a header pin soldered
  through, or design without vias. The Hive publishes a DRC file and a
  CAM file for the machine. The DRC file is in `pcb/pcb-hive-minimum.dru`
  (from the user, 2026-10-25): an **Eagle** rules file, which KiCad cannot
  load, so its values go into KiCad's Board Setup by hand. Questions go to
  hive-pcb@ece.gatech.edu.
  - **From the Hive's wiki (pasted by the user, 2026-10-25).** Copper is
    etched by the LPKF ProtoLaser U4; the ProtoMat drills and cuts the
    board out. FR4 is 1.55 mm. Recommended minimums: trace 0.25 mm,
    spacing 0.15 mm, isolation round a copper pour 0.75 mm, drill 0.4 mm
    (the wiki's mil figures beside these disagree with them; the mm ones
    are the larger). The `.dru` file adds 40 mil (1.02 mm) from copper to
    the board edge, and says to design above its minimums. Silkscreen and
    soldermask are not supported: labels have to be copper. "A very large
    board with lots of copper removed can take over 4 hours", and a
    non-PI can book 4 hours per tool per day, so a copper pour (less to
    etch) matters on a big board. The wiki's capabilities paragraph says
    "fully-plated vias", but its process guide is "Double sided, no
    plating" and it says the Hive does not support electroplating now.
    The largest board is not stated; a laser tip mentions 8 x 12 inch
    sheets. Ask a PI.
  - What that means here (the assistant's reading, not the Hive's words):
    a pin joins the top and bottom copper only where it is soldered on
    both sides. A socket, a terminal block or a box header sits on its
    top pads, so those can only be soldered underneath: their pins take
    bottom-layer traces only.
- **Board shape:** one main board with the Pi on a 40-pin ribbon
  (recommendation 1 below).
- **Connectors:** pluggable screw terminals (recommendation 3). The pitch
  comes from the parts bought. **Superseded the same day:** the panel's
  wires solder straight to the board. Daisy-chaining the returns is not
  simple, since the buttons differ and some come prewired (the user), and a
  return screw per control would need about 130 screws of board edge. So
  every control has its own pads: its signal and its return (GND for an
  input, +12V for a light).
- **The displays sit off the board, the MAX7219s on it** (the user,
  2026-10-25). Each display takes 12 wires (8 segments, 4 digits); how is
  not settled ("jumper wires maybe").
- **Input mapping:** "we'll figure this out later" (recommendation 4).
- **The user's plan:** put the whole circuit into the schematic from their
  paper wiring, asking along the way, then share it for review.

## Decided by the user (2026-10-26)

- **Wire pads, not terminals**, one pair per control (above, "Superseded the
  same day"); **the MAX7219s on the board, the displays off it**, 12 wires
  each.
- **No fuse on the board, no DC jack, and the master switch is not on the
  board** ("we dont technically need the fuse embedded", "instead of dc
  jack we coudl solder wire directly to board", "master swich wont be
  soldered directly to the board"). So the supply, its inline fuse and the
  master switch are wiring; the schematic keeps J2, F1 and SW42 to show
  that path, excluded from the board, and J8 "12V in" takes the wires
  after the switch (`SolderWire-1sqmm` pads, 1.75 mm holes). **The fuse
  part was superseded the same evening**: "maybe add the fuse if its not
  there already". F1 is on the board now (below).
- **Size:** "8x6 is fine", "no pressing need for it to be tiny".
- **Routing:** the assistant does the first pass ("you do a first placement
  and routing pass for me to review"), and "do what you feel is best".
- **The team's name on the board** (**Superseded 2026-10-27**: every
  copper text, this one too, moved off the copper; "At the Hive", below):
  "ORBITAL REACH" in 5 mm copper letters
  on the top, since the Hive makes no silkscreen (its wiki: chemicals and
  a process exist, "we do not recommend attempting this process"). A logo
  needs an image file, which KiCad's image converter turns into copper.
- **"assume each light takes no more than 50ma of current"** (not
  measured). What follows from it, ESTIMATED (IPC-2221 for the tracks, a
  10 C rise): 21 lights take 1.05 A, 1.20 A with the 3 spare outputs used;
  the Power class's 0.8 mm tracks carry about 2.0 A on 1 oz copper but
  only 1.23 A on 0.5 oz, so **ask the Hive for the 1 oz board**; a light's
  own 0.3 mm track, about 1 A. The whole 12 V supply about 2 A at worst
  (the lights, and the buck feeding three MAX7219s at up to about 0.33 A
  each at full brightness, datasheet, and the Pi): a 3 A (36 W) supply
  and a 3 A slow-blow fuse (F1) leave room. Measure one light to
  replace the 50 mA.
- **Single resistors, not networks** ("lets do single resisotrs", that
  evening, on learning that a network is one part): the five 9-pin
  networks are now 40 10k resistors, R101-R140, R1nn pulling up IN nn. In
  the schematic each sits where its network pin was, with a bus to +3.3V
  where the common pin was. On the board they lie flat, 10.16 mm (0.4 in)
  between holes, eight side by side under each 165's switch pads.
- **The fuse on the board** ("maybe add the fuse if its not there
  already"): F1, 5x20 mm clips
  (`Fuseholder_Clip-5x20mm_Littelfuse_111_Inline_P20.00x5.00mm_D1.05mm_Horizontal`),
  marked 3A slow-blow, along the bottom edge beside 12V IN. The path is
  the supply, the master switch (both wiring, off the board), J8 "12V in"
  (net `12V Switched`), F1, then +12V; the buck's +12 is on the fused
  side. Switch and fuse traded places from the inline drawing, which in
  series makes no difference.

## Recommended, not yet agreed (ask the user)

1. **Board shape:** one main board with the Pi on a 40-pin ribbon. A HAT
   (65 x 56 mm) is too small for about a dozen DIP chips plus connectors.
   **Agreed 2026-10-25.**
2. **Parts:** through-hole DIP chips (the 74HC165N and 74HC595N are on
   hand), with the ADS1115 and the buck as breakout boards on female
   headers.
3. **Connectors:** locking JST-XH (needs a crimper or pre-crimped leads), or
   pluggable screw terminals. Not Dupont leads on bare headers. Use one
   connector per area of the panel: the left switch column, the two
   3-way knobs, the squares and sliders, the A1-A4 cluster round the knob,
   the sticks, and the status lights. **Screw terminals, 2026-10-25.**
4. **Input mapping:** either keep today's chip pins, so `panel.yaml`'s
   `wiring:` is unchanged, or tidy them (for example four pins in a row per
   stick) and update `panel.yaml` and `test_panel.py`'s `MEASURED_*` once.
   The assistant leaned towards tidy. Either way, re-run
   `scripts/panel_input_check.py` on the finished board (s9, "Rewiring
   moves inputs"). **Left for later, 2026-10-25.**

Also suggested: empty footprints for a 6th 74HC165 and a 4th 595/ULN2803
pair; solder jumpers that can move the encoder onto two free GPIOs (s9's
fix if it misses steps); GPIO 5, 6 and 16 on a header for the teammate; a
ground plane, with the sliders' ground going back to the ADS1115 on its
own wire (the 0.38-0.46 V slider floor, s9, cause ESTIMATED). Tell the
teammate first: the breadboard is theirs.

Package by part, from the part numbers (the suffix is the package):

| Part | KiCad footprint |
|---|---|
| 74HC165N, 74HC595N | `Package_DIP:DIP-16_W7.62mm_Socket` |
| ULN2803A | `DIP-18_W7.62mm_Socket` |
| 74AHCT125, DIP version (e.g. SN74AHCT125N) | `DIP-14_W7.62mm_Socket` |
| MAX7219CNG (the narrow DIP) | `DIP-24_W7.62mm_Socket` |

Check any unfamiliar footprint by printing the layout at 1:1 and pressing
the real part onto the paper.

## Where the walkthrough is (2026-10-25)

The user's KiCad project is on their design computer. It is not in this
repo yet. `hardware/control_panel_pcb/` was suggested; ask where it is.

Done, on one schematic sheet, as practice:
- **IR1:** a 74HC165 with the `DIP-16_W7.62mm_Socket` footprint; `+3V3` on
  pin 16; GND on 8, 15 (CLK INH) and 10 (SER); a no-connect on 7 (QH');
  labels `IN_LOAD` (pin 1), `IN_CLK` (pin 2), `IR1_QH` (pin 9); an
  `R_Network08` 10k pull-up network (common pin 1 to `+3V3`, pins 2-9 to
  inputs A-H, which are chip pins 11, 12, 13, 14, 3, 4, 5, 6); a practice
  `Conn_01x09` (8 inputs and GND); a 100 nF capacitor; PWR_FLAGs.
- **The Pi:** `Connector:Raspberry_Pi_2_3` (the same 40-pin header as the
  Pi 1 B+), with `IN_LOAD` on GPIO 23, `IN_CLK` on GPIO 25, `+3V3` and GND.

ERC now: the warnings are the Pi's unused pins and `IR1_QH`, which waits
for IR2. The user chose to leave them for later. If the Pi symbol's 3V3
pin counts as a power output, the PWR_FLAG on `+3V3` has to go (not yet
seen).

### The whole schematic, first pass (2026-10-25 evening)

The user drew everything on one sheet in `pcb/` at the repo's root
(KiCad 10.0.7; untracked; the drawing runs past the edges of its A4
page). Its `.history/` holds a git repository of KiCad's own: keep it out
of any commit. Reviewed from a netlist that `kicad-cli` (inside the
running AppImage) exported from a copy, so nothing in `pcb/` was touched.
Right, against section 10: both shift-register chains and their Pi pins,
the enable on GPIO 18, the key on GPIO 3 to GND, the ADC on GPIO 20/21,
the '125's wiring, and every display's segment and digit pins.

Asked of the user, not yet done:
- **Duplicate references:** U1 (the ADS1115 and the first ULN2803) and C4
  (a 100 nF and all five units of the '125). The netlist kept one of
  each, so that ULN2803 and the whole '125 were missing from it.
- **The pull-up networks' common pins are on GND**, not +3.3V: every input
  would read pressed.
- **The 595s' 100 nF capacitors are in series with VCC** (C1-C3), so the
  595s get no power; the MAX7219s' 100 uF and 100 nF are in series with
  each other. The 165s have no 100 nF at all.
- **The sliders' ends are joined to each other and nothing else.**
- **The master switch has one side on +12V and the other on nothing**; the
  jack feeds +12V directly. No fuse, no buck, no source for +5V, and no
  PWR_FLAG on +12V, +5V or +3.3V.
- No 10 kOhm pull-up on the enable line (section 10).
- The ADS1115 is the bare TSSOP-10 chip, not the breakout; the panel's
  switches, lights, sliders and displays are on-board symbols with no
  terminals to land their wires.
- `IN4` is the one label written without a space (`IN 4` elsewhere).

**All of the above applied by the assistant, at the user's request, the
same evening.** The user's file is kept in
`pcb/backup-before-fixes-2026-10-25/`. The edit was made on a copy with
KiCad closed, then checked with `kicad-cli`: ERC 0 (was 26), and a netlist
check of every intended connection and of no other net moving. The panel's
own parts keep their symbols, marked exclude from board, and new screw
terminals carry their wires: J3-J7 (inputs, one per 74HC165), J8-J10
(`OUT 1`-`OUT 24`, the lights), J11 sliders, J12 key, J13 master switch,
J14 buck, J15 the ADS1115 breakout (U5 is its chip). Every part on the
board has a footprint. Assumed, for the user to check: J15's pin order
(VDD, GND, SCL, SDA, ADDR, ALRT, A0-A3), 3.5 mm terminals, 5x20 mm fuse
clips, the generic barrel jack, 5 mm capacitor leads. Not done: the
displays' own boards (asked where they sit), the three-way ground split,
the page size.

**Then the terminals gave way to solder pads (the user's choice, the same
evening).** Each panel part's footprint is now the pads its wires solder
to: switches and lights `SolderWire-0.5sqmm_1x02` (pad 1, the square one,
is a light's minus side), sliders `_1x03` (1 = +3.3V end, 2 = wiper,
3 = GND end), displays `PinHeader_1x12_P2.54mm` numbered as the display's
own pins, so the parts stay where the user drew them and the board gets
their pads. The screw terminals are gone; what is left: J3 the buck (4
pads), J4 the ADS1115 breakout, J5-J7 the spare light outputs (OUT 8, 16,
24). Rebuilt from the user's original and checked the same way: ERC 0, the
netlist check clean, all 118 board parts with footprints.

### Layout traps (2026-10-26)

The first placement and routing pass was scripted: KiCad 10's own Python
(`python3.11` inside the AppImage, mounted with `--appimage-mount`) to
place the footprints from the netlist, and Freerouting to route. What bit:

- **Freerouting 2.5.0's command-line build crashes as routing starts, then
  hangs.** It ran 10 hours after this, and `timeout`'s SIGTERM did not stop
  it; `timeout -k 30` kills it. No routes are written.

  ```
  Exception in thread "Thread-1" com.oracle.svm.core.jdk.UnsupportedFeatureError: SerializationConstructorAccessor class not found for declaringClass: app.freerouting.board.model.items.ComponentOutline (targetConstructorClass: java.lang.Object). Usually adding app.freerouting.board.model.items.ComponentOutline to serialization-config.json fixes the problem.
  ```

  The 2.5.0 jar needs Java 25, and this machine has 21:

  ```
  java.lang.UnsupportedClassVersionError: app/freerouting/Freerouting has been compiled by a more recent version of the Java Runtime (class file version 69.0), this version of the Java Runtime only recognizes class file versions up to 65.0
  ```

  The 2.1.0 jar (class file version 65) runs on Java 21 and routed the
  board: `java -Djava.awt.headless=true -jar freerouting-2.1.0.jar
  --gui.enabled=false -de in.dsn -do out.ses -mp 60`.
- **Freerouting sends usage analytics by default, and checks for new
  versions online** ("New version available: v2.5.0" in its log). Its
  settings files said `"disable_analytics": false` and
  `"allow_telemetry": true`: `/tmp/freerouting/freerouting.json` (2.1.0)
  and `~/.config/freerouting/freerouting.json` (2.5.0). Both set off on
  2026-10-26, after one routing run had already gone out with them on.
  The version check has no setting.
- **KiCad puts top copper back on every plated pad when it loads a
  board**, whatever the file says. The pads were saved bottom-only
  (`(layers "B.Cu" "B.Mask")`, 593 of them: an unplated board is soldered
  underneath), and the same board loaded and saved again had all 593 at
  `(layers "*.Cu" "B.Mask")`. So everything that loads it sees top pads:
  the Specctra export, DRC, and the Gerbers, where they would have been
  real shorts against top traces. ~~First written as the export's doing;
  it is the load's (found 2026-10-26).~~ Two fixes: the `.dsn` padstacks
  lose their `F.Cu` shape before routing, and after routing every plated
  pad is set to remove unconnected layers
  (`SetUnconnectedLayerMode(UNCONNECTED_LAYER_MODE_REMOVE_ALL)`), so it
  keeps copper only on a layer where something meets it, and no top trace
  meets any. Not before routing: an unrouted pad would then lose both
  layers. A pad with nothing connected (a socket's unused pin) has no
  copper at all, so it cannot be soldered; it does not need to be.
- **Freerouting 2.1.0 ignores both `-mp` and the `max_passes` in its
  settings**: a run given 80 was at pass 95 when stopped, and one with
  `"max_passes": 110` loaded was at pass 118. It stops when every
  connection is routed, or at its `job_timeout` (12 hours), and writes
  nothing before then. A board it cannot finish never comes out; five runs
  were stopped that way ("Routing runs", below).
- **And once a pad has no top copper, the router cannot see its hole on
  top**: it ran top traces straight over holes that would be drilled
  through them. KiCad's DRC shows it as shorts:

  ```
  [shorting_items]: Items shorting two nets (nets /OUT 7 and +12V)
  ```

  Fixed with a top-layer keepout on every pin of every footprint image in
  the `.dsn`, **the drill plus 0.6 mm** (1.4 mm for a socket pin), from
  `drills.json`. Keepouts the size of the pad (2.4 mm on the sockets) shut
  the top layer out from between neighbouring pins, and that run stalled
  at 20 unrouted (run 2). The router keeps its 0.3 mm clearance from a
  keepout too: measured on run 5, no top trace came nearer than 0.60 mm to
  a hole's edge.
- **The router keeps only its own clearance (0.3 mm) from the board edge**;
  the Hive asks for 1 mm. The `.dsn` boundary is pulled in 0.75 mm.
- **Freerouting's "0 unrouted" is not the check: its routes file can be
  missing wires.** Run 5 reported everything routed, and KiCad's DRC of the
  imported board found 18 unconnected items. They were in Freerouting's own
  file, not lost on import: `/IN 31` came out as two pieces 29 mm apart,
  one ending at a via whose top side is a zero-length wire, and `/IN 7`, a
  net of three pins, had one wire. Run 1's import had 15 unconnected
  items too, not looked into. The cause is NOT established. The first suspect
  was its post-route optimizer, run on 7 threads in both; but Freerouting's
  own issue #811 measured a 2.x build (commit 4a0ae4b, not 2.1.0) whose
  multi-threaded optimizer output was "byte-identical to running no
  optimizer at all". If 2.1.0 behaves the same, the optimizer did not
  change the routes; not checked. What fits better, from its issue tracker
  (2026-10-26): #433, the command-line route returning a routes file
  missing a trace while the window app routed the same board fully; and
  #523, on 2.1.0 exactly, a board that "routes 100%" coming out "littered
  with stubs of tracks that KiCad DRC throws errors about", closed
  unfixed. Hence 1.9.0 next (`pcb/tools/ROUTING_PLAYBOOK.md`). Whatever the
  router says, count `unconnected_items` in KiCad's DRC of the imported
  board.
- **The board's size decided whether it routed at all.** At 210 x 154 mm,
  with the holes kept out on top, the best any run did was 3 unrouted at
  pass 95, never finishing (runs 3 and 4). At 210 x 175, with the input
  groups, the 595/ULN2803 pairs and the MAX7219s spread apart, it routed
  completely by pass 56 (run 5). Where to spread came from run 1, routed
  with no hole keepouts: of the places its top traces crossed a hole, about
  60 were in the input groups (pads, resistor networks, 165s), 25 at the
  595/ULN2803 pairs, 15 at the MAX7219s and the Pi header. Width is the
  limit, not height: 210 mm is nearly the Hive's 229 mm sheet.
- **Turning Freerouting's `multi_threading` flag off made routing worse,
  not just slower**: the same board as run 5 was at 17 unrouted after 72
  passes and 28 minutes (run 6). One run each way, so a single case.
- **Re-routing only the broken nets stalled too**: with 146 nets' wires
  kept and 15 nets to route, its best after 63 passes was 5 unrouted
  (run 7).
- **1.9.0 leaves connections unrouted without saying so, and does not
  break the ones it routes.** In run 13's and run 14's routes files, IN 30
  is a complete path from its switch pad to RN2 pin 3 (two wires meeting
  at a point in run 13's, one in run 14's) and nothing to IR2 pin 5; KiCad's DRC is the only thing that reports it. (2.1.0's run 5, by
  contrast, wrote nets in pieces.)
- **Moving the Pi header in fixed the header and cut the route from 16
  minutes to 5** (run 13 against run 10): what was left moved elsewhere,
  the +12V link between the power entry (top left) and the light pads
  (bottom edge) at the Power class's 0.8 mm.
- **KiCad's Python reads a board's rules from the project file of the same
  name.** `LoadBoard('placed.kicad_pcb')` beside only a `pcb.kicad_pro`
  gets KiCad's defaults (0.2 mm tracks, 0.6 mm vias with 0.3 mm holes, no
  Power class), and exports them to the `.dsn`; `SaveBoard` then writes a
  `placed.kicad_pro` holding those defaults. Run 7 and run 11 routed with
  them. Copy `pcb.kicad_pro` to `<name>.kicad_pro` before loading a
  renamed board, and check the `.dsn` for `Via[0-1]_2000:1000_um` and
  `(class Power` before routing.
- **Nothing fits between the Pi header's pins.** Its pads are 1.7 mm on
  2.54 mm, which leaves 0.84 mm between neighbours, along a column and
  across the two; a 0.3 mm track with 0.3 mm clearance either side needs
  0.90. So each column can only escape to its own side or round the ends.
  With the header 6 mm from the board edge, the left column's side had
  room for about five tracks (ESTIMATED, arithmetic: about 3 mm of strip
  inside the 1 mm edge rule, at 0.6 mm a track) for about a dozen used
  pins, and the last two
  connections (runs 10 and 12) were both left-column pins. The sockets'
  long pads are 1.6 mm along the row, which leaves 0.94 mm: one track
  fits. Run 13 moves the header 10 mm in.
- **Freerouting 1.9.0, against 2.1.0 on the same `.dsn` (one run each):**
  it finished and exited by itself in 16 minutes (run 10), with fewer vias
  (122 against 154) and no dangling vias or stubs, where both 2.1.0 runs
  that produced routes (1 and 5) had them. But its log has no pass count and never says what it left
  unrouted, so only KiCad's DRC tells.
- **Freerouting 1.9.0 opens a window, and from the VS Code shell it dies
  at once** (exit 127), like RViz and the station
  (`docs/station-gui-testing.md` s4, found there by grepping the error):

  ```
  java: symbol lookup error: /snap/core20/current/lib/x86_64-linux-gnu/libpthread.so.0: undefined symbol: __libc_pthread_init, version GLIBC_PRIVATE
  ```

  2.1.0 was run headless and never met it. Launch it through `env -i`,
  as that section says (the playbook's command does).
- **A background run that hangs sends no notification.** The 2.5.0 build
  sat hung for 10 hours before anyone looked. Wrap every run in
  `timeout -k 30 <seconds>`. **Nor does one that stalls**: runs 3, 4 and 6
  were found stuck only because the user asked. Each run now has
  `pcb/tools/watch_route.sh` under Claude Code's Monitor tool: a line every
  5 minutes, and a last line (done, ended, dead, or no better for 15
  minutes) naming the step of `pcb/tools/ROUTING_PLAYBOOK.md` to follow.
- **Freerouting keeps its settings outside the project**:
  `/tmp/freerouting/freerouting.json` (2.1.0: `router.scoring.via_costs`,
  `router.max_passes`, `router.optimizer`, `feature_flags.multi_threading`,
  and the analytics switches) and `~/.config/freerouting/` (2.5.0).
- **KiCad 10's Python: deleting tracks one by one breaks the board's track
  list.** After `board.Remove(t)` in a loop, the next `GetTracks()` fails:

  ```
  TypeError: 'SwigPyObject' object is not iterable
  ```

  Filter the Freerouting `.ses` file by net instead, then import it.
- **KiCad 10's Python: `fp.GetFPID().Format()` no longer takes no
  arguments**:

  ```
  TypeError: Wrong number or type of arguments for overloaded function 'LIB_ID_Format'.
  ```

  Use `GetLibNickname()` and `GetLibItemName()`.
- **`kicad-cli pcb drc --format json` gives every item's uuid**, so a script
  can remove exactly the dangling vias and tracks KiCad names
  (`pcb/tools/cleanup.py`).
- **Copy each symbol's fields onto its footprint** (Description, Datasheet,
  `Sim.Pins`), and clear the exclude-from-BOM flag KiCad's
  `Connector_Wire` footprints carry: without both, the schematic parity
  check gave 183 warnings, and with them 0.
- **Copper labels near the edge break the 1 mm rule**: fallback positions
  above the top row of pads fell off the board. Labels are now kept 2.5 mm
  inside.
- **`solder_mask_bridge` warnings appear once pads drop their unconnected
  layers.** The Hive applies no soldermask, so they do not matter here.
- **KiCad 10's `kicad-cli pcb export pdf` has no
  `--exclude-drawing-sheet`**; leave it out (the sheet is only drawn with
  `--ibt`).
- **The flat pull-ups did not become crossings: the router joined the
  groups' +3.3V ends straight across** (2026-10-26, run 16). They lie IN
  end up and +3.3V end down so that an input's track could run on under
  the bodies, between the legs, and leave the row at its end, rather than
  cross the +3.3V line by vias. Freerouting 1.9.0 joined each group's
  row of +3.3V ends to the next group's in one straight line, which shuts
  that way out, and the input tracks crossed on top as before: 62 vias in
  the input band (the top 52 mm) against 61 with the networks (run 15).
  Routing each group's +3.3V by hand first might change it; not tried.
- **Which connections 1.9.0 leaves depends on small changes**: three
  placements differing only in the switch pads' height or the inputs'
  order left 3, 1 and 1 connections, different ones each time (595 to
  ULN2803, the 165 chain, the MAX7219 chain) (runs 16-18).
- **A repair run sometimes finishes what a full run left**
  (`pcb/tools/repair.sh`): it keeps every wire and routes only what is
  missing, in seconds. Run 16's routed 1 of its 3 (the 165 chain), run
  18's its 1 (the same chain), run 17's not its 1 (OR1 to U1). Try it
  before anything else. `pcb/tools/evaluate.sh` imports any routes file,
  finishes the board and prints its DRC.
- **A `Connector_Wire` footprint's name gives the wire, not the hole**
  (2026-10-26). `SolderWire-0.5sqmm_1x02_P4.6mm_D0.9mm_OD2.1mm` is for a
  wire 0.9 mm across its copper and 2.1 mm over its insulation; its hole
  is 1.15 mm. J8's `SolderWire-1sqmm_1x02_P5.4mm_D1.4mm_OD2.7mm` drills
  1.75 mm. The user was told "0.9 and 1.4 mm holes", read off the names,
  and corrected once the drill file said otherwise. Take a hole's size
  from the pad (`pad.GetDrillSize()`) or from the drill file.
- **Checking the Gerbers by script: a bare `X(\d+)Y(\d+)` also matches the
  format line** `%FSLAX46Y46*%`, as a point near 0, 0. The outline then
  read 240 x 205 mm, the origin to the board's far corner, where the board
  is 210 x 175 (its first corner is at 30, 30). Skip the `%` lines.
  (2026-10-26)
- **The drill file has two tools of one size**: `T2C1.000` (the vias,
  `ViaDrill`) and `T3C1.000` (the pads, `ComponentDrill`). Counting holes
  into a dict keyed by size merged them, and only the total still matched
  the board (782). Count by tool number. (2026-10-26)
- **KiCad 10's Python: `pad.GetSize(layer)` returns a live reference, and
  a padstack's back side reads the front's until it is set** (2026-10-27,
  `ring_holes.py`). Saving `bsize = p.GetSize(B_Cu)`, switching the pad to
  `MODE_FRONT_INNER_BACK`, shrinking the front to a ring, and restoring the
  back with `bsize` left all 585 bottom pads ring-sized, their shapes
  kept: `bsize` had shrunk with the front. No error. Once a back entry
  exists it starts as a circle of size 0, so set its shape, size and
  rounding. Save sizes as plain numbers (`.x`, `.y`). Caught by comparing
  the Gerbers pad by pad against the last good export, after the board
  had been installed because the check and the install shared one
  command; put back from git at once.
- **The scripts live in the session's scratch folder**, so they go when the
  session does; copies are kept in `pcb/tools/`, committed with the board.

### Routing runs (2026-10-26)

All Freerouting 2.1.0 on Java 21, from the bottom-only `.dsn`, via cost 50
unless marked; times from its log.

| Run | Board | Top keepouts | Settings | Result |
|---|---|---|---|---|
| 1 | 210 x 154 | none | multi-threaded, optimizer 7 threads | All routed at pass 53, 9 min, 176 vias (157 after import). Traces over holes (88 shorts), 15 unconnected after import |
| 2 | 210 x 154 | pad size | via cost 150 | Stopped at pass 55, 20 min: best 20 unrouted |
| 3 | 210 x 154 | drill + 0.6 mm | `-mp 80` | Stopped at pass 95, 16 min: best 3 unrouted |
| 4 | 210 x 154 | drill + 0.6 mm | `max_passes` 110 | Stopped at pass 118, 25 min: best 8 unrouted |
| 5 | 210 x 175, spread | drill + 0.6 mm | multi-threaded, optimizer 7 threads | All routed at pass 56, 13 min, 173 vias (154 after import). 0 shorts once pads drop unconnected layers; 18 unconnected, missing from its file |
| 6 | 210 x 175 | drill + 0.6 mm | `multi_threading` off, optimizer 1 thread, 20 passes | Stopped at pass 72, 28 min: best 17 unrouted |
| 7 | run 5's wires on 146 nets kept, 15 to route | drill + 0.6 mm | multi-threaded, optimizer off | Stopped at pass 63, 7 min: best 5 unrouted. **Not a valid test:** exported from a renamed board, so with KiCad's default rules (0.6 mm vias, 0.2 mm tracks, no Power class), found 2026-10-26 evening |
| 8 | 210 x 175 | drill + 0.6 mm | multi-threaded, optimizer off | Cut off at pass 15 (52 unrouted) when the session ended at 13:03: a background job dies with its session. No result |
| 9 | 210 x 175 | drill + 0.6 mm | multi-threaded, optimizer off: run 8 again | Stopped at pass 79, 38 min: best 5 unrouted, flat for 15 min |
| 10 | 210 x 175 | drill + 0.6 mm | **Freerouting 1.9.0**, `-mp 100 -mt 0 -da`, through `env -i` | Finished in 15 min 54 s and exited. In KiCad: 122 vias, no dangling items, 0 shorts, 0 clearance, 2 unconnected (Pi GPIO 10 to the '125, and the Pi header's GND pin 25), which its log never mentions |
| 11 | run 10's routes, 2 to route | drill + 0.6 mm | 1.9.0 | Routed both in 3 s, but with 0.6 mm vias and 0.2 mm tracks: KiCad's default rules again (the renamed-board trap). Not used |
| 12 | run 10's routes, 2 to route | drill + 0.6 mm | 1.9.0, the board's own rules | 10 s: could not route either |
| 13 | 210 x 175, Pi header 10 mm in from the edge | drill + 0.6 mm | 1.9.0 | Finished in 4 min 55 s. In KiCad: 138 vias, 0 shorts, 0 clearance, 0 edge, no dangling, no starved thermals, 2 unconnected: +12V in two islands (the power entry, and the light pads), and IN 30 not reaching IR2 pin 5. Nothing at the Pi header |
| 14 | run 13's routes, 2 to route | drill + 0.6 mm | 1.9.0, the board's own rules | 57 s: neither routed. Its routes file has no wire to IR2 pin 5 at all, and nothing joining the +12V islands. Installed in `pcb/` as the best board so far, then replaced by run 15 |
| 15 | 210 x 175; jack, fuse and master switch off the board, 12V-in and buck pads at the bottom left beside the light pads; the 165s 3 mm further from their resistor networks | drill + 0.6 mm | 1.9.0 | Finished in 3 min 21 s. **In KiCad: 0 unconnected**, 0 shorts, 0 clearance, 0 edge, no dangling, 0 schematic parity issues, 140 vias, all 87 labels placed; 4 pads with one thermal spoke (allowed, below). Installed in `pcb/` (2026-10-26), then replaced by run 18 |
| 16 | 210 x 175; 40 single pull-ups lying flat under the switch pads (in place of the networks), the fuse on the board, switch pads 1 mm lower | drill + 0.6 mm | 1.9.0 | 3 min 50 s. In KiCad: 134 vias, 0 shorts, 0 clearance, 3 unconnected (OR2 to U2, IR5 to IR4, M1 to M2). Repair: 5 s, 2 left |
| 17 | run 16 with the switch pads back at run 15's height | drill + 0.6 mm | 1.9.0, alongside run 18, a 15-minute limit and no watcher | 5 min 36 s: 153 vias, 1 unconnected (OR1 to U1). Repair: 0.6 s, still 1 |
| 18 | run 16 with the inputs in run 15's left-to-right order | drill + 0.6 mm | 1.9.0, alongside run 17 | 2 min 5 s: 153 vias, 1 unconnected (IR5 to IR4). **Repair: 1 s, then in KiCad 0 unconnected**, 0 shorts, 0 clearance, 0 schematic parity issues, 153 vias, all 89 labels placed (after more places to try for IN15's). **Installed in `pcb/` (2026-10-26)** |

### The board as it stands (2026-10-26)

`pcb/pcb.kicad_pcb`, run 18 (single pull-ups, the fuse on the board): 210 x 175 mm, two layers, every component pad on
the bottom only (each plated pad drops its unconnected layers), 153 vias
(1 mm holes: a header pin soldered top and bottom in each), a GND pour on
the bottom and ~~an unconnected fill on top~~ (removed 2026-10-27; and
every hole now has a copper ring on any side its pad lacked, for
CircuitPro: "At the Hive", below), labels for every set of
wire pads (on Cmts.User since 2026-10-27, a printed map rather than
copper: "At the Hive", below). KiCad's DRC with the project's settings: 0 errors, ~~one
warning, the top fill's isolated copper, which is on purpose~~ (no
warnings since the top fill went). The project
ignores what cannot matter at the Hive (footprints that differ from the
library, on purpose; silkscreen; soldermask), and allows one thermal spoke
(`min_resolved_spokes` 1, in `pcb.kicad_pro`'s board rules: a
`.kicad_dru` rule saying the same left all four pads reported).

### What to buy for the board (2026-10-26, from its footprints)

| What | How many | Note |
|---|---|---|
| DIP socket, 16 pins, 0.3 in (7.62 mm) rows | 8 | 74HC165 x 5, 74HC595 x 3. Machined (round-pin) ones grip best |
| DIP socket, 18 pins, 0.3 in | 3 | ULN2803A |
| DIP socket, 14 pins, 0.3 in | 1 | 74AHCT125 |
| DIP socket, 24 pins, **0.3 in (narrow)** | 3 | MAX7219CNG. 24-pin sockets also come 0.6 in wide, which will not fit |
| Shrouded box header, 2 x 20, 2.54 mm, straight | 1 | J1, for the Pi's ribbon |
| 40-pin IDC ribbon cable, female both ends, 2.54 mm | 1 | Pi GPIO to J1. Short as practical; red stripe on pin 1 at both ends |
| Female header, 1 x 10, 2.54 mm | 1 | J4, the ADS1115 breakout plugs in |
| Male pin headers, 2.54 mm, break-apart | 153 pins + spares | One per via, soldered top and bottom; and 3 x 12 if the displays plug in rather than solder |
| 100 nF ceramic, 5 mm lead spacing | 12 | 16 V or more |
| 100 uF electrolytic, 6.3 mm can, 2.5 mm leads | 3 | 10 V or more |
| 10 kOhm, 1/4 W axial | 44 | R1-R3 (MAX7219 ISET), R4 (light enable), R101-R140 (input pull-ups). At most 6.3 mm long and 2.5 mm across: the holes are 10.16 mm (0.4 in) apart |
| 4.7 kOhm, 1/4 W axial | 2 | R5, R6 (I2C) |
| 5x20 mm fuse clips for a PCB | 2 | F1. The footprint is Littelfuse's 111 series: two legs a clip, four holes in a line at 0, 5, 15 and 20 mm. Check other clips against a 1:1 print |
| 5x20 mm fuse, 3 A slow-blow (T3.15A in the IEC series) | 1, and spares | ESTIMATED size, from the 50 mA a light above: measure a light first |

Wires solder straight to their pads, so the panel side needs no
connectors. The 12 V supply and the master switch are wiring.

### Files for the Hive, and for a second opinion (2026-10-26)

- **`pcb/fab/gerbers/`** (and `gerbers.zip`), since 2026-10-27: KiCad's
  own export, as the Hive's PI expected ("At the Hive", below): the nine
  layers of the board's saved plot settings (`pcb-F_Cu.gbr`,
  `pcb-B_Cu.gbr`, `pcb-Edge_Cuts.gbr`, and masks, paste and silkscreen,
  which the Hive does not use), `pcb-job.gbrjob`, and the holes in
  `pcb-PTH.drl`, all 782 since the rings (the mounting holes are plated
  pads now, so KiCad's `pcb-NPTH.drl` comes out empty and is left out).
  Coordinates from the drill/place origin at the lower-left corner, so
  all positive. Made with
  `kicad-cli pcb export gerbers --board-plot-params` and `kicad-cli pcb
  export drill --excellon-separate-th --excellon-units mm
  --excellon-zeros-format decimal --drill-origin plot`. **Make them
  again after any change to the board.**
- ~~**`pcb/fab/pcb_GERBERS/`** (and `pcb_GERBERS.zip`)~~ (**Superseded
  2026-10-27** and removed: the PI found them unfamiliar, and their top
  copper held the text): `copper_top.gbr`,
  `copper_bottom.gbr`, `profile.gbr` (the outline) and `drill_1_16.xln`,
  named as the Hive's CAM job (`pcb/pcb-hive-basic.cam`) names them.
  Gerber X2 in mm, format 4.6 where the CAM job uses 3.4 (KiCad offers 4.5
  or 4.6), and one Excellon file in mm with every hole in it; it labels
  every hole plated but the four mounting holes (`NonPlated`), which
  should not matter where nothing is plated (a question for the Hive,
  below). Made from run 18's board with
  `kicad-cli pcb export gerbers --layers F.Cu,B.Cu,Edge.Cuts
  --no-protel-ext` and `kicad-cli pcb export drill --format excellon
  --excellon-units mm --excellon-zeros-format decimal --drill-origin
  absolute`, then renamed. **Make them again after any change to the
  board.**
- **The same export from KiCad's windows** makes the same files:
  `pcb/outputs/` held a set made from KiCad's window at 11:16 on
  2026-10-27, from the board before the text moved, and the command-line
  export of that same board matched it (same 12 names; drills and job
  file identical but for dates; Gerbers differing only in a few points
  of the fills' edges, the largest move seen about 0.1 mm, from KiCad
  refilling). ~~Rename them to the CAM job's names~~ (superseded the same
  day: do not rename). The board's saved plot settings put no layer on
  every layer (`plot_on_all_layers_selection` 0), so the outline stays
  off the copper.
- **Checked against the board:** 782 holes in the drill file and on the
  board; the bottom copper flashes 738 (585 pads with copper and 153
  vias), the top 153 (the vias only, as meant); the outline 210 x 175 mm.
- **Hole sizes** (since 2026-10-27, all in the Hive's 0.1 mm steps:
  "At the Hive", below): 0.80 mm x 390 (sockets, resistors, capacitors),
  1.00 x 243 (153 vias, J1, J4, the display pads, and the 4 mounting
  holes as pilots, to drill out to 3.2 by hand), 1.10 x 4 (fuse clips),
  1.20 x 143 (the panel's wire pads, for wire up to 0.9 mm across), 1.80
  x 2 (J8, wire up to 1.4 mm). Were 1.05, 1.15, 1.75 and 3.20. The 1:1
  print (`print_1to1_letter.pdf`) shows the old sizes.
- **What to ask the Hive** (2026-10-27, drafted for the user to send to
  hive-pcb@ece.gatech.edu, or to ask a PI):
  - The board, 210 x 175 mm: does it fit, and how long will it take (a
    non-PI books 4 hours per tool per day)? Is the copper done on the
    ProtoLaser and the drilling on the ProtoMat, as their wiki says?
  - **1 oz copper**: the foil already on the blank, 35 um, against 18 um
    for 0.5 oz. ESTIMATED (IPC-2221, outer layer): a 0.8 mm track rises
    about 10 C at the 2 A worst case and 24 C at the fuse's full 3 A on
    1 oz, and 30 C and 76 C on 0.5 oz. If only 0.5 oz is offered, widen
    the 12 V tracks before cutting.
  - **The hole sizes above.** The S103 changes its own bits (an automatic
    tool changer for up to 15 tools, LPKF's brochure), so the question is
    only whether their set covers 1.05, 1.15 and 1.75 mm. Where it does
    not, round up, never down: a part's legs may not fit a smaller hole.
    Rounding those three to 1.1, 1.2 and 1.8 mm on the board takes the
    question away (offered to the user 2026-10-27; done the same day,
    when the odd sizes turned out to crash CircuitPro: "At the Hive").
  - The files' format: 4.6 where their CAM job writes 3.4, and the plated
    labels. (Answered 2026-10-27, in part: the PI expected KiCad's own
    export.)
  - The top layer is mostly an unconnected fill, on purpose: less copper
    to remove. Pour clearance 0.75 mm (their figure), tracks and gaps
    0.3 mm, copper 1 mm from the edge.
  - Training first, or does a PI run the job?
- **`pcb/fab/print_1to1_letter.pdf`**: the board at 1:1 on US Letter,
  seen from the parts side: the holes at their real size and each part's
  outline and reference, no tracks. Print at 100 % ("Actual size"), check
  its 100 mm bar with a ruler, then push each part through the paper.
- **`pcb/review/`, zipped as `pcb/review_packet.zip`**: for another model
  (or person) to check the design. `REVIEW_BRIEF.md` is what to paste;
  `netlist.txt` lists every net with pin names, generated from the
  schematic; `design_intent.md` is `control-panel.md` sections 9 and 10,
  the independent statement of what the panel should do, without
  section 9's network and login notes; also the schematic PDF, the BOM,
  copper pictures, `checks.txt`, and the Gerbers. The brief names the
  open points the designer already knows of: the J4 pin order, the
  ULN2803s' COM pins left unconnected, one shared ground pour where
  section 10 asks for the light current kept off the logic's ground, no
  series resistors on the clocks, and the Pi powered through its own USB.
  Its Gerbers and top copper picture are from before the text moved off
  the copper (2026-10-27).

### At the Hive (2026-10-27)

The user took the files to the Hive. Their PI said the top copper file
was giving the ProtoMat problems, and suspected the text in the copper.
What the problem was, in the machine's or the software's words, did not
reach this session. She also expected KiCad's own export (`pcb/outputs/`,
made from KiCad's window: KiCad's file names, every layer, a job file,
and `.drl` files), not the set renamed to the Hive's CAM job.

Done the same day:

- **The 89 copper texts moved from F.Cu to Cmts.User** (the labels, the
  team's name, the notes), in `pcb/pcb.kicad_pcb` and in
  `pcb/tools/finish_board.py`, so a re-run keeps them off the copper; the
  fills refilled. Outside the fills, the board's only change is those 89
  layer lines. DRC as before: 0 errors, one warning (the top fill's
  isolated copper), 0 unconnected, 0 schematic parity issues.
- **In the new top copper file the text is gone**: the old one drew it
  with three `NonConductor` apertures, round, 0.25, 0.30 and 0.75 mm (the
  labels' stroke widths), and the new one has none of them. The bottom
  copper moved only by the refill, 0.006 mm at most; the drill files and
  the outline are identical but for dates. Still 782 holes, 153 pads on
  top (the vias) and 738 on the bottom.
- **`pcb/fab/gerbers/` is KiCad's own export** (above), and `pcb/outputs/`
  (untracked, the user's) now holds the same 12 files. The 11:16 set can
  be made again from commit `682fd19`'s board.

Not known: whether the text was the cause. If the top file still fails,
get the message's exact words first.

**Then adding fiducials in CircuitPro failed** (the alignment marks for a
two-sided board), the user reporting this message, with a log that
mentioned circle creation:

```
attempted to read or write protected memory
```

That is a program crashing inside itself, not a check on the data. The
holes were checked and are clean: 782, no zero sizes, slots, duplicates
or overlaps (the closest edges 1.18 mm apart), every pad within
0.0006 mm of its hole, and no arcs in the copper or the outline. Two
things in the files are unusual: every Y coordinate is negative (KiCad's
page origin), and the top copper is one large unconnected fill with
about 900 cut-outs. So two test sets, made from copies of the board by
`pcb/tools/variant.py` (`pcb/pcb.kicad_pcb` unchanged):

- `pcb/fab/try1_positive/`: the drill/place origin at the board's
  lower-left corner, so the outline runs 0 to 210 by 0 to 175 mm.
- `pcb/fab/try2_positive_no_top_fill/`: that, and the top fill removed,
  leaving the jumper tracks and via pads. The fill had no net, so the
  circuit is the same.

Not yet tried (2026-10-27). The cheapest test is CircuitPro itself:
fiducials on the outline and drill files alone, then with each copper
file added, shows which file sets it off.

**The user's tests, the same day:** the outline and drills alone, no
crash; those with the bottom copper (the top left out), the crash; and
then those with the top alone, the crash too. So either copper file sets
it off, and the macro (below) cannot be all of it: the top has none. A first
guess, that the top fill's one 34,113-point outline overran a 16-bit
count (32,767; the text's removal had grown it from 31,518), cannot
explain that: the bottom's biggest is 18,844. ~~The points limit~~
(withdrawn as the explanation for the bottom).

What only the copper files hold: X2 object attributes (net and part
names), which the outline does not carry; and, in the bottom file only,
KiCad's `RoundRect` aperture macro, which builds each of 91 rounded pads
from a polygon, four circles and four lines, with arithmetic in its
parameters (`1,1,$1+$1,$2,$3*`). The crash's log mentioned circle
creation. Many CAM programs read aperture macros badly (KiCad's
people, in a forum thread on JLCPCB's CAM), and KiCad's "Disable
aperture macros" plot option exists for them. Not confirmed for
CircuitPro. Two more test sets, by `variant.py ... plain`:

- `pcb/fab/try3_plain/`: try1, plotted with no aperture macros, no X2
  and no netlist attributes. The 91 macro pads become regions (bottom:
  647 flashes and 118 regions, from 738 and 27), each centred on its
  hole; holes and outline unchanged.
- `pcb/fab/try4_plain_no_top_fill/`: the same, without the top fill.

Both crashed too (2026-10-27). Plain files carry no X2 `FileFunction`,
so CircuitPro asks for each file's layer by hand. Another user's board
took fiducials on the same machine, so CircuitPro is not broken for
everyone. Not macros, not X2, not the top fill, then. Next, cornering
it: try4's outline with its top copper and no drill files, then
`pcb/fab/probe_one_pad/`: KiCad's own top copper holding one 2 mm via
pad and nothing else (`pcb-F_Cu.gbr`), and the same pad written by hand
in the Eagle CAM style, format 3.4 (`eagle_style_top.gbr`). The other
user's Gerbers, beside ours, would say the most.

**try4's outline and top copper with no drill files: no crash** (the
user, 2026-10-27). With the outline and drills alone, no crash either;
all three together, the crash. So the copper and the holes together set
it off. What is unusual about them together: no plating, so pads are on
the bottom only, and on the top 629 of the 782 holes have no copper
round them (625 part holes and the 4 mounting holes); only the 153 vias
have a top pad. No hole is as big as its pad: the thinnest ring is
0.35 mm (1.0 mm holes in the 1.7 mm Pi and ADC pads). `pcb/fab/probe_holes/`
splits try2's plated holes into `pcb-PTH-vias-only.drl` (153) and
`pcb-PTH-no-top-copper.drl` (625), beside try2's top copper, outline and
mounting holes, which carry X2, so CircuitPro assigns their layers
itself. A workaround to try first: add the fiducials with only the
outline and drills loaded, and import the copper after.

**Found (the user, 2026-10-27): the via holes alone with the top copper
took fiducials; the 625 holes with no top copper crashed.** So a hole
with no copper round it on a copper layer, loaded with that layer, is
what CircuitPro's fiducial step cannot take. The bottom file has 44 of
its own (40 unused socket pins, which an unplated board leaves bare, and
the 4 mounting holes), which fits its crash too.

**The fix, `pcb/tools/ring_holes.py`, installed in `pcb/pcb.kicad_pcb`:**
every hole now has copper on both sides. 625 top rings, 40 bottom rings
and the 4 mounting holes (made plated, on no net, so all 782 holes are in
`pcb-PTH.drl` and `pcb-NPTH.drl` is empty and left out), each its hole
plus 0.5 mm (a 0.25 mm ring; the nearest other top copper was 0.60 mm
from these holes' edges). Every pad that had copper on a side keeps it
exactly. The top fill is gone, as in the files that worked, and the
drill/place origin is at the lower-left corner. Checked: DRC no
violations at all, 0 unconnected, 0 parity; against try2's export, the
same 782 holes, every old pad unchanged in shape and size, the tracks
the same, 629 top and 44 bottom rings added, and no hole on either
side without a pad. The test sets and probes are removed from
`pcb/fab/` (in git at `f8a4136`). Tried: **it still crashed** (the user, 2026-10-27, CircuitPro showing
the new files: the bottom in green, the top's tracks and the new rings
in red). So the bare holes were not it, or not all of it. Tests A and B
had differed in two ways, not one: A's holes were all 1.0 mm, and B's
were 0.8, 1.0, 1.05, 1.15 and 1.75 mm. ~~The bare holes are the
trigger~~ (withdrawn: the rings did not stop it). Next suspect, the
hole sizes, the in-between ones first. `pcb/fab/probe_sizes/` holds the
current outline and top copper and the drill file split by size: one
file per size, and two groups, 0.8 and 1.0 mm (629 holes) and 1.05,
1.15, 1.75 and 3.2 mm (153). The direct answer is CircuitPro's tool
library: which drill sizes the Hive has.

**The groups (the user, 2026-10-27): 0.8 and 1.0 mm took fiducials,
part holes and all; 1.05, 1.15, 1.75 and 3.2 mm crashed.** So one or
more of those sizes sets it off, with any copper layer loaded; test B,
which crashed, held 1.05, 1.15 and 1.75 but no 3.2. The 3.2 mm mounting
holes are probably past the largest drill bit (not checked), which
CircuitPro would mill as a circle, but B says at least one of the
others counts too. Next: each size alone (`size_*.drl`), and the
Hive's tool library.

**The tool library (the user, 2026-10-27): drills in 0.1 mm steps, and
no 3.2 mm (3.0 at most, the user believes).** So a hole that matches no
bit is what CircuitPro's fiducial step cannot take, with copper loaded:
0.8 and 1.0 match, 1.05, 1.15 and 1.75 do not, and 3.2 is past the
largest. (Why only with copper loaded, and only at fiducials, is not
known.) **The fix, `pcb/tools/round_holes.py`, installed:** 1.05 -> 1.1
(fuse clips, 4), 1.15 -> 1.2 (wire pads, 143), 1.75 -> 1.8 (J8, 2),
rounded up so the parts still fit; their top rings grow with them. The
4 mounting holes become 1.0 mm pilots (the user's idea: drill them out
to 3.2 mm by hand), with 1.5 mm rings and a 2.0 mm pad clearance that
keeps the GND pour 2.75 mm from each centre, off the drilled hole. The
rings (`ring_holes.py`) stay: they cost nothing. Checked: DRC no
violations, 0 unconnected, 0 parity; against the previous export, the
same 782 positions, only those size changes, every other pad and every
track unchanged, every hole with a pad on both sides. The drill sizes
are now 0.8, 1.0, 1.1, 1.2 and 1.8 mm. `pcb/fab/probe_sizes/` is
removed. Tried: **still crashed** (the user,
2026-10-27). So 1.1, 1.2 and 1.8 mm fail as 1.05, 1.15 and 1.75 did,
or size was never it: group 2 differs from group 1 in place as well as
size (the wire pads, fuse clips, J8 and mounting holes, mostly near the
edges, where fiducials go; group 1 is sockets, resistors and vias, mostly
inside). `pcb/fab/probe_place/group2_places_at_1.0mm.drl` holds group
2's 153 holes in their places, all at 1.0 mm, beside the current top
copper and outline. Works: size, and every hole goes to 0.8 or 1.0 mm.
Crashes: place.

Lessons:

- **Give a fab shop KiCad's own export, not files renamed to look like
  their CAM job's.** The Hive's `.cam` file describes what Eagle writes;
  their staff load KiCad files every day and found the renamed set
  unfamiliar.
- **`NonConductor` in a KiCad Gerber is not a text count.** The
  unconnected top fill is `NonConductor` too (129 of them in the new
  file, against 158 in the old), so counting the word said the text was
  only partly gone. Count the apertures with the text's stroke widths.

### A second opinion (2026-10-27)

The user gave `pcb/review_packet.zip` and its brief to ChatGPT (the free
model) and pasted its answer back. Each finding was checked against
`netlist.txt` and `design_intent.md`:

- **Its netlist quotes were right** (spot-checked: IN 1 and IN 40 with
  their pull-ups and switches, M1.14 to L1.11, M1.2 to L1.12), so it read
  the files.
- **Its first finding was wrong for this panel**: move the ADC to GPIO 2
  and 3, the Pi's own I2C. The ADC was moved off them so that the key can
  sit on GPIO 3, the Pi's wake pin, and that reason was in the packet
  (`design_intent.md`, "So the key goes on GPIO 3"). It then found the key
  on GPIO 3 clashing with its own fix. Its fallback, keep GPIO 20 and 21
  and set up the software, is the plan already.
- **One was false**: that U5 is not marked OFF BOARD. `netlist.txt` marks
  it (line 157).
- **One did not apply**: that spare inputs read LOW on the breadboard.
  Each of the 40 has its own pull-up here, and IR1's serial input (DS) is
  on GND.
- **A slip**: R5 and R6 called the sliders' pull-ups; they are the I2C
  lines'.
- **Fair, and no board change**: the lights must be 12 V modules with
  their own current limit, since a bare LED on a D pad pair has none (tell
  whoever wires them); check the bought displays' datasheet before wiring
  L1-L3, which are wire pads, so a wrong map is a rewire; bring the board
  up a stage at a time.
- **The rest repeated the brief's open points** (the ground, the COM pins,
  the clocks, the Pi's 5 V) or was general advice. Nothing in it changed
  the board.

Lessons:

- **A check item without its reason reads as a suspected fault.** The
  brief asked for "I2C on GPIO 20/21 rather than the Pi's default pins" to
  be checked and did not say why; the reviewer recommended undoing it,
  though the reason was in another file of the packet. The brief now
  gives the reason beside the item, and names U5 as OFF BOARD.
- **Check each finding before acting on any.** A long, orderly review
  held one false finding and one that would undo a decision. The brief's
  demand for exact refs and pins made each a minute's check against
  `netlist.txt`; keep it.
- **Copied from ChatGPT's page, an answer carries invisible characters.**
  The Claude Code box in VS Code said 4 hidden symbols were removed on
  paste, and the answer's two formulas came through doubled
  (`I=3.3 V10 000 Ω=0.33 mA`), the look of copied rendered math and the
  likely source. Not confirmed: the removed characters never reached the
  session. A new VS Code file shows each invisible character boxed, with
  its name on hover.

## Next

1. **The user reviews the board in KiCad**: placement, what the labels
   say, where the wires will come in.
2. **Check footprints against the real parts**: print
   `pcb/fab/print_1to1_letter.pdf` and press each part on the paper (the
   ADS1115 breakout's pin order in particular, J4: VDD, GND, SCL, SDA,
   ADDR, ALRT, A0-A3, assumed).
3. **A second opinion**: done once, with ChatGPT ("A second opinion",
   above), and no board change came of it. A person (a Hive PI, an EE
   friend) looking at the schematic would still be the stronger review.
4. **Measure one light's current**: it sizes the fuse (F1) and the 12 V
   wire, and checks the Power class's 0.8 mm tracks.
5. **Ask the Hive** ("What to ask the Hive", above): 1 oz copper, and
   whether they have the drill sizes (the board, 210 x 175 mm, fits their
   229 x 305 mm sheet), then
   look at `pcb/fab/gerbers/` in KiCad's Gerber viewer and take them
   there. If the top copper file still gives the machine trouble, get the
   message's exact words ("At the Hive", above). **Drill the 4 corner
   mounting holes out from their 1.0 mm pilots to 3.2 mm by hand**
   before mounting. Then the bring-up order in `control-panel.md` s10, "Building it,
   a board at a time".
