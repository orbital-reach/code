# Review brief: the control panel PCB

Paste this to the reviewing model, with the other files in this folder
attached. Everything below the line is written to the reviewer.

---

You are reviewing a printed circuit board before it is milled. It was
designed with an AI assistant's help, so do not assume it is right, and
do not assume the descriptions in this brief are right either: check the
board against `design_intent.md`, which was written apart from it.

## What the board is

The control panel of a robot-arm exhibit. A Raspberry Pi (on a 40-pin
ribbon to J1) reads and drives the panel through this board:

- **40 inputs** (buttons and switches, wired to solder pads SW1-SW40)
  through five 74HC165 shift registers, IR1-IR5. Each input has a 10 kOhm
  pull-up to +3.3 V (R101-R140; R1nn is on net IN nn); the switch pulls it
  to GND. A key switch, SW41, goes straight to Pi GPIO 3.
- **24 light outputs** through three 74HC595s (OR1-OR3), each into a
  ULN2803A (U1-U3) sinking a 12 V light. Lights are off-board, wired to
  pad pairs D1-D21 (OUT n and +12V); J5-J7 are three spare outputs. R4
  pulls the 595s' output enable high so the lights stay dark until the
  Pi drives it low.
- **Three 4-digit 7-segment displays** (off-board, common cathode, wired
  to 12-pad rows L1-L3) driven by three MAX7219s (M1-M3) at 5 V, chained,
  with the Pi's 3.3 V signals raised to 5 V by a 74AHCT125 (U4). R1-R3 set
  the segment current. C5-C10 decouple them.
- **Three sliders** (pads Pot1-Pot3) read by an ADS1115 breakout that
  plugs into J4 (U5 in `netlist.txt` is the breakout's own chip, drawn
  for clarity and marked OFF BOARD), on I2C at GPIO 20/21 with pull-ups
  R5/R6. GPIO 20/21 rather than the Pi's own I2C pins (GPIO 2/3) is
  deliberate: the key is on GPIO 3, the Pi's wake-from-halt pin
  (`design_intent.md`, "So the key goes on GPIO 3"), and the ADC runs as a
  software I2C bus (the `i2c-gpio` overlay).
- **Power:** a 12 V supply (J2) and master switch (SW42), both wiring off
  the board, land on J8 as net `12V Switched`; fuse F1 on the board makes
  it +12V. A buck module off the board (J3) turns +12V into +5V. +3.3 V
  comes from the Pi's own pin. Parts marked OFF BOARD in `netlist.txt`
  are drawn for clarity only.

## How it will be made

At a university makerspace on an LPKF ProtoMat S103 mill: two copper
layers, 1.55 mm FR4, **no through-hole plating**. So every component pad
has copper on the bottom only; parts sit on top and are soldered
underneath. The top layer only carries jumpers between vias, and each
via is a 1 mm hole with a header pin soldered on both sides. Board 210 x
175 mm. The routing rules and the checks KiCad ran are in `checks.txt`.

## The files

- `netlist.txt`: every part and every net with its pins and pin names,
  generated from the schematic. **The authoritative list of connections.**
- `design_intent.md`: how the panel is meant to work, from the project's
  own documentation (the breadboard version as built and measured, and
  the plan for lights and displays). Some of it is a plan the board may
  have deliberately changed; report differences rather than assume
  either side is wrong.
- `schematic.pdf`: the schematic (a large page; zoom in).
- `bom.csv`: parts grouped by value and footprint.
- `board_top_copper.png`, `board_bottom_copper.png`: the routed copper,
  both seen from the top.
- `checks.txt`: KiCad's electrical and design-rule check results, and the
  rules.
- `pcb_GERBERS.zip`: the manufacturing files. Gerbers carry no net names;
  use them only for manufacturability, never to work out connectivity.

## Please check

1. **Connections against intent.** For each function in
   `design_intent.md` (inputs and the 165 chain, outputs and the
   595/ULN2803 chain, the MAX7219 chain and display pins, the ADC, the key
   switch, the Pi pin assignments), find the nets in `netlist.txt` and
   report every disagreement.
2. **Electrical soundness:** logic levels between the 3.3 V and 5 V parts;
   pull-ups and their values; decoupling; MAX7219 segment current from
   R1-R3; the fuse rating and the 0.8 mm power tracks, given the
   assumption that each light draws at most 50 mA (not measured); I2C on
   GPIO 20/21 as a software bus (deliberate, see above: check that it
   works, not whether to move it); GPIO 3's other roles.
3. **Points the designer already knows are open; say whether they
   matter:**
   - The ADS1115 breakout's pin order on J4 (VDD, GND, SCL, SDA, ADDR,
     ALRT, A0-A3) is assumed, not checked against the part.
   - The ULN2803s' COM pins are not connected.
   - `design_intent.md` asks for one ground point, with the light current
     kept off the logic's ground. The board has one shared ground pour on
     the bottom layer instead.
   - No series resistors on the clock lines (the intent mentions 100 Ohm as
     a cure if needed).
   - The Pi's 5 V header pins are not connected; the Pi is meant to be
     powered through its own USB socket.
4. **Anything else that would stop it working**, or make it hard to build
   or fix.

## How to answer

Number your findings. For each: how serious (will not work / risky /
suggestion), the exact refs, pins and net names from `netlist.txt`, why,
and the fix. Keep what you checked and found fine separate from what you
could not check. Do not guess at the content of a file you could not
open; say so instead.
