# Design intent: the control panel, from its own documentation

Excerpts from the project's `docs/control-panel.md`, unchanged: section 9 (the panel
as a teammate built it on a breadboard, measured) and section 10 (the plan for the
lights, displays and key switch). They were written before and apart from the PCB
schematic, so they are the thing to check the board against. Left out: section 9's
network, login and software parts, which say nothing about the circuit. Section
references inside ("section 6", "D-040", file names) point at parts of the project
not included here.

---

## 9. The panel as built (EMPIRICAL, 2026-10-23)

A teammate built it, outside this repo. Nothing in their setup is
documented anywhere else, and none of it is ours to change: what follows was
read off the Pi without changing anything, and measured with the user
working the controls.

### The board

- **A Raspberry Pi 1 Model B+** (`/proc/device-tree/model`: "Raspberry Pi
  Model B Plus Rev 1.2", armv6l, 512 MB). Raspberry Pi OS 11 (Bullseye)
  with the desktop, Python 3.9.2. It cannot run ROS 2, which D-040 never
  wanted it to.

*(network, login and Pi housekeeping notes left out)*

### How it reads the controls

From the teammate's wiring diagram (*Capstone Control Board*, a PDF the
user had; on the OptiPlex it is
`~/Downloads/Capstone Control Board.pdf_6177.pdf`, outside the repo) and
their scripts:

- **Five 74HC165 shift registers, chained,** read on three GPIO pins:
  GPIO 23 load, GPIO 25 clock, GPIO 24 data. The chain is IR1 -> IR2 -> IR3
  -> IR4 -> IR5 -> Pi, so IR5's H comes out first. 40 inputs.
- **Every input is a 10 kOhm pull-up with the switch to ground:** LOW is
  pressed or switched on.
- **An ADS1115 on I2C at 0x48** reads the three sliders (A0, A1, A2).
- **A 74HC595 for lights** on GPIO 17 data, 27 clock, 22 latch. The
  teammate's early tests lit LEDs through it; nothing reads it now.
- **How fast it reads, measured 2026-10-23 on the Pi:** the teammate's way
  (gpiozero, with sleeps between clock edges) manages 17-23 reads of all
  40 inputs a second, with gaps up to 145 ms. RPi.GPIO with no sleeps:
  1261 a second on its own, 511 with the sliders read in between, and the
  same 40 bits both ways. The chips need no sleeps at all: on a Pi 1 a
  Python call already takes microseconds. Even the fast way's longest gap
  in 10 s was 47 ms.

### Which control lands where

Measured 2026-10-23 with `scripts/panel_input_check.py`, the user working
each control in turn. "Chip pin" is the 74HC165's own letter, so it is
physics; "Diagram IN" is the teammate's diagram's numbering; the last column
is the number and name the teammate's `input_test_1023.py` prints, **bold**
where its name is wrong. Places are from the layout sketch on the diagram's
third page.

| Control | Chip pin | Diagram IN | Teammate's # and name |
|---|---|---|---|
| Switch 1, top of the left column | IR4.H | 8 | 4 Red switch 1 |
| Switch 2 | IR4.D | 4 | 3 Red switch 2 |
| Switch 3 | IR4.C | 3 | 2 Red switch 3 |
| Switch 4 | IR4.B | 2 | 1 Red switch 4 |
| Switch 5, bottom | IR4.A | 1 | 0 Red switch 5 |
| Left 3-way knob (S1), turned right | IR3.G | 23 | 21 Selector 1 |
| Left 3-way knob, turned left | IR3.F | 22 | 22 Selector 2 |
| Right 3-way knob (S2), turned right | IR3.E | 21 | 23 Selector 3 |
| Right 3-way knob, turned left | IR2.A | 25 | 24 Selector 4 |
| Square button 1 | IR2.B | 26 | 25 LED button 1 |
| Square button 2 | IR2.C | 27 | 26 LED button 2 |
| Square button 3 | IR2.D | 28 | 27 LED button 3 |
| Big round button (4) | IR2.H | 32 | 28 Big red button |
| A1, top left of the knob | IR3.C | 19 | 18 **Aux 2** |
| A2, top right | IR3.B | 18 | 17 **Aux 1** |
| A3, bottom left | IR3.H | 24 | 20 **Aux 4** |
| A4, bottom right | IR3.D | 20 | 19 **Aux 3** |
| Forward, a new button (2026-10-24) | IR1.E | 37 | 39, "Unused" in its script |
| Backward, a new button (2026-10-24) | IR1.F | 38 | 38, "Unused" in its script |
| The knob (E), turned | IR2.G, IR2.F | 31, 30 | 29 Encoder CLK, 30 Encoder DT |
| The knob, pushed | none: it has no push | 29 | 31 Encoder SW, never changes |
| J1 up, right, down, left | IR4.E, IR4.G, IR5.A, IR4.F | 5, 7, 9, 6 | **7 J1 D, 5 J1 L, 8 J1 U, 6 J1 R** |
| J2 up, right, down, left | IR5.D, IR5.B, IR5.H, IR5.C | 12, 10, 16, 11 | **11 J2 D, 9 J2 L, 12 J2 U, 10 J2 R** |
| J3 up, right, down, left | IR5.E, IR5.F, IR3.A, IR5.G | 13, 14, 17, 15 | **15 J3 D**, 14 J3 R, **16 J3 U**, 13 J3 L |
| Slider P1 | ADC A2 | - | **Potentiometer 3** |
| Slider P2 | ADC A1 | - | Potentiometer 2 |
| Slider P3 | ADC A0 | - | **Potentiometer 1** |
| Nothing (spare) | IR1.A-D, G, H | 33-36, 39, 40 | Unused 32-37 |

What that says:
- **Every control has its own input**, and nothing is dead or doubled.
- **The teammate's table is right about which control each input belongs
  to**, apart from three naming errors: A1-A4 are swapped in pairs, J1
  and J2 name every direction by its opposite, J3 only up and down, and
  the sliders are numbered the other way round. J3's left and right not
  being reversed like J1's and J2's means J3 is wired differently from
  them.
- **The diagram's joystick arrows on IR5 are out of date:** they put one
  stick on IN9-12, where IN9 is J1 and IN10-12 are J2.
- **The 3-way knobs read one input at each end and neither in the
  middle.** Two inputs per knob, three positions.
- **The spare chip's inputs read LOW**, that is pressed, with nothing
  wired to them. Anything that reads them has to expect that. The two new
  buttons read high at rest, so they came with pull-ups.
- **Three numberings, and the user counts in the teammate's.** On
  2026-10-24 the user wired the new buttons to "inputs 39 and 40". That is
  the teammate's script's number plus one, and those are chip pins F and
  E. The diagram's printed labels for pins E-H run the other way, which is
  why its column here says 37 and 38. The checker prints all three; the
  chip pin is the one that is physics.
- **Diagonals on the sticks were not tried.**

Taken on trust, not measured: A1-A4 and P1-P3 are named by the order the
user worked them in, which followed the sketch's labels; and which end of
each knob is "right" is the user's memory of where they pointed at the
start. If the panel's own labels differ from the sketch, check those rows
again.

### Not working yet, or not wired (the user, 2026-10-23)

- **Not wired:** the five indicator lights, the three 7-segment displays,
  and the key switch. The plan for the lights and displays: section 10.
- **The knob (encoder) has no push switch, and its count is not settled.**
  At the teammate's read rate it could not be read: while it was turned,
  26 of the 56 changes seen had both its signals flip between two reads,
  and then which way it turned is lost. Counted on the Pi by
  `panel_sender.py` at 267-288 reads a second (below), it did better:
  in the user's first session it counted 124 steps net one way, and
  missed 7 steps in all, 5 of them in the first turn. Which way is
  clockwise, and how many steps make a click, are still guesses. If it
  misses steps a student notices, wiring its two signals to two spare
  GPIO pins is the usual answer.
- **The sliders work, but their bottom end reads 0.38-0.46 V, not 0.** The
  top reads 3.27-3.30 V. At the bottom all three read the same and rose
  together as more inputs were closed: 0.33 V with one switch on, 0.40 V
  with five, 0.46 V while the sticks were pushed. A ground shared with the
  switches' current would do that (ESTIMATED, not traced). The teammate's
  six levels end level 1 at 0.55 V, so that is about 0.1 V of margin.
- **Ten buttons since 2026-10-24**, the plan's ten (section 1): Forward
  and Backward were added on the spare chip.


---

## 10. Lights and displays: the wiring plan (FORWARD-LOOKING, 2026-10-24)

Nothing here is built or measured. It is a plan for the user, who is wiring
the panel's lights, made from the teammate's diagram (section 9) and the
parts on hand: more 74HC595N and 74HC165N, ULN2803s, 10 kOhm resistors.
What to buy is under "Parts", at the end. The decision, with what was
rejected: D-049. The printed board the user is drawing in KiCad, and what
they told that session: `control-panel-pcb.md`. Figures marked
(datasheet) are the makers' published limits; ESTIMATED ones are
arithmetic, to measure once built.

### What needs lighting (the user, 2026-10-24)

| Light | How many |
|---|---|
| Status lights across the top: L1 station host, L2 cameras, L3 arm, L4 door, L5 help (section 3, Outputs) | 5 |
| One beside each of switches 1-5 | 5 |
| A1-A4, the buttons round the knob | 4 |
| Squares 1-3 | 3 |
| The two 3-way knobs | 2 |
| Panel lighting | 1 or more, not yet known |
| The big round button, Forward, Backward: not yet said whether they are lit | 0-3 |
| **In all** | 19 known, up to 23 |

And three 4-digit 7-segment displays.

**Every light gets an output of its own**, the ones beside the switches
too, rather than being wired across its switch. What a light means is then
the station's choice, and can change without rewiring: a switch's light can
blink while the station acts on it, and a button can be lit only in the
modes where it does something (section 9's table). Which is section 8,
question 13.

### The shape

```
            3.3 V logic, like the rest of the board                       the lights' own supplies
Pi GPIO 17 data   --> OR1 --QH'--> OR2 --QH'--> OR3 --QH'--> (OR4 later)
Pi GPIO 27 clock  --> pin 11 of every OR
Pi GPIO 22 latch  --> pin 12 of every OR
Pi GPIO 18 enable --> pin 13 of every OR, 10 kOhm up to 3.3 V
                      each OR's 8 outputs --> its own ULN2803 --> the lights' minus sides
                                                                  the lights' plus sides <-- +12 V

Pi GPIO 10, 11, 8 --> 74AHCT125 at 5 V --> MAX7219 #1 --DOUT--> #2 --DOUT--> #3, one per display
```

- **The output chain mirrors the input chain.** One more 595 and ULN2803
  is eight more lights: the three shared lines, one wire on from the last
  chip's QH' (pin 9), and the supplies. Nothing on the Pi changes but a
  count in the code. Three pairs give 24 outputs for the 19-23 above.
- **The 595 gives the orders; the ULN2803 carries the current.** A
  74HC595's outputs are meant for a few mA (absolute maximum 35 mA a pin
  and 70 mA for the whole chip, datasheet), so eight LEDs straight off one
  are past what the chip may carry. A ULN2803 channel sinks up to 500 mA at
  up to 50 V (datasheet; far less with all eight on, as the chip heats).
  It only connects an LED's minus side to ground, so **one chip can switch
  5 V and 12 V lights side by side**: each light's plus side goes to the
  supply it is rated for.
- **The logic stays at 3.3 V, like the rest of the board**, so nothing
  wired to the Pi ever sees 5 V or 12 V. A ULN2803 input turns on from
  3.3 V: it needs at most 2.4 V for a channel carrying 200 mA (datasheet),
  and a light is 10-20 mA.
- **A 1 lights the light:** 595 output high, ULN2803 channel on.
- **The enable moves off ground, onto GPIO 18.** OR1's pin 13 is tied to
  ground today, so its outputs are live from power-up, in whatever state
  the chip happens to start in (a 595's power-up state is not defined).
  With the 10 kOhm pull-up, every light stays dark from power-on until the
  panel's program has shifted in a known pattern and pulls GPIO 18 low, and
  goes dark again when the program stops. That matters more if a relay
  ever goes on an output (the key switch, below): a random start could
  close it. GPIO 18 is also the Pi's hardware PWM pin, so all the lights
  can later be dimmed together; it shares that hardware with the Pi's
  headphone sound, which this Pi does not use. **The teammate's
  `led_test.py` and `button_led_test.py` were written with the enable on
  ground** (not re-read: the Pi was not on the network on 2026-10-24), so
  they will light nothing once it moves unless they drive GPIO 18 low.

### A 74HC595 and its ULN2803, pin by pin

Each output board is one of each. Pin 1 is beside the notch or dot.

```
          74HC595                               ULN2803
        +----U----+                           +----U----+
    QB  |1      16| VCC                   in1 |1      18| out1
    QC  |2      15| QA                    in2 |2      17| out2
    QD  |3      14| SER (data in)         in3 |3      16| out3
    QE  |4      13| OE (enable)           in4 |4      15| out4
    QF  |5      12| RCLK (latch)          in5 |5      14| out5
    QG  |6      11| SRCLK (clock)         in6 |6      13| out6
    QH  |7      10| SRCLR                 in7 |7      12| out7
   GND  |8       9| QH' (data out)        in8 |8      11| out8
        +---------+                       GND |9      10| COM
                                              +---------+
```

| 74HC595 pin | Goes to |
|---|---|
| 16 VCC | 3.3 V bus, with a 100 nF capacitor to GND beside the chip |
| 8 GND | GND bus |
| 14 SER | OR1: Pi GPIO 17, as now. OR2 and on: pin 9 of the 595 before |
| 9 QH' | Pin 14 of the next 595. On the last: nothing |
| 11 SRCLK | The out clock bus, GPIO 27, as now |
| 12 RCLK | The latch, GPIO 22, as now |
| 13 OE | The enable line, GPIO 18. **New: it was GND.** One 10 kOhm from this line to 3.3 V serves the whole chain |
| 10 SRCLR | 3.3 V bus, as now |
| 15, 1, 2, 3, 4, 5, 6, 7 (QA-QH, the diagram's outputs 1-8) | ULN2803 pins 1-8, in that order |

| ULN2803 pin | Goes to |
|---|---|
| 1-8, the inputs | The 595's QA-QH: 595 pin 15 to ULN2803 pin 1, then 595 pins 1-7 to ULN2803 pins 2-8 |
| 18 down to 11, the outputs | The lights' minus sides: input 1 switches pin 18, input 8 pin 11 |
| 9 GND | Ground, **by its own wire to the supply's ground point**, not along the logic's GND bus ("Power and grounds", below) |
| 10 COM | **Nothing**, for lights. It is the common side of the chip's built-in diodes for coils. If a relay goes on a channel, COM goes to the relay's supply, which must then be the highest voltage of anything on that chip: a 12 V light on a chip whose COM is at 5 V lights by itself, through the diode |

### One light

```
+5 V or +12 V ---[ R ]---(+ light -)--- ULN2803 output pin
```

| The light | Its plus side to | Resistor |
|---|---|---|
| Sold as 12 V (a lit button or switch sold as 12 V usually has its resistor inside) | +12 V | None |
| Sold as 5 V | +5 V | None |
| A bare LED (unmarked, or rated 2 V or 3 V) | +5 V | Red, yellow, older green: 220 Ohm. White, blue, bright green: 120 Ohm |

Those resistors give about 10 mA, plenty for an indicator: ESTIMATED, from
typical forward voltages of 2 V and 3 V and about 0.8 V across the
ULN2803. Measure one of each colour. On +12 V a bare LED needs about
1 kOhm, and the resistor turns the difference into heat, so 5 V suits
them better.

**Before wiring a lit button or switch, find out whether its light has two
terminals of its own.** Some join the light to the switch inside, or to a
ground terminal, so that it lights with the switch and cannot be switched
apart from it. A light whose minus side is fixed to ground cannot be
switched by a ULN2803 at all, since that works on the minus side; such a
light needs a different driver.

**The user's lights (2026-10-24):** "panel lights are individual 12v",
and the switches' and buttons' lights are sold as 12 V too; on some the
direction matters, on others it does not. So each light's plus side goes
to +12 V with no resistor. One that works either way round (most likely
it has a rectifier inside, not checked) works either way on a ULN2803 too.
**Every lit button and switch has its light on two terminals of its own**,
and there are no LED strips (the user, 2026-10-24, recorded in
`control-panel-pcb.md`), so every light takes a ULN2803 channel and none
needs a MOSFET.

### Which output is which

Any order works. The station will hold the map, as `panel.yaml`'s
`wiring:` does for the inputs, and once wired a check that lights one
output at a time, with the user naming it, records where each landed (the
inputs' way, section 9). Name outputs by board and pin (OR2.QC), like the
inputs (IR4.H): adding a board then moves nothing already named. A
suggestion that keeps each board near its lights:

| Board | QA | QB | QC | QD | QE | QF | QG | QH |
|---|---|---|---|---|---|---|---|---|
| OR1 | L1 | L2 | L3 | L4 | L5 | Left 3-way knob | Right 3-way knob | Spare |
| OR2 | Switch 1 | Switch 2 | Switch 3 | Switch 4 | Switch 5 | Square 1 | Square 2 | Square 3 |
| OR3 | A1 | A2 | A3 | A4 | Big round button | Forward | Backward | Panel lighting |

Each board can sit beside its lights on its own piece of stripboard.
Between boards run six wires (3.3 V, GND, data on, clock, latch, enable),
plus the lights' supplies.

### Building it, a board at a time

- **Sockets for the chips**, so a board can be tested without its 595, and
  a chip changed without desoldering.
- **Two grounds on each board, not joined there:** the 595's pin 8 to the
  logic GND bus, the ULN2803's pin 9 by its own wire to the ground point.
  They meet at the ground point. **While the Pi runs from its own USB
  supply, one wire must join its GND bus to the lights' supply ground**,
  or the ULN2803's inputs have nothing to be measured against and nothing
  lights. It can stay once the Pi runs from the buck.
- **Test the lights before the 595 goes in.** With the 595 out of its
  socket and the lights' supply on, touch a wire from 3.3 V to one
  ULN2803 input (pins 1-8): that channel's light comes on, and goes off
  when the wire comes away. The inputs take up to 30 V (datasheet), so
  3.3 V or 5 V are both safe. A light that never comes on is most often
  backwards; one lit with nothing touched has its minus side reaching
  ground some other way.
- **Check each light's + and - before it goes on 12 V.** A bare LED is
  typically rated for only 5 V backwards, and a light wired backwards has
  nearly the whole supply across it whenever its channel is on.
- **Then the 595 and the chain**, and a check from the Pi that lights one
  output at a time (not yet written: the input checker's twin for the
  lights). The teammate's LED tests do not drive the enable (above).
- **Testing the lights needs the 12 V supply**: they are all sold as 12 V,
  and on 5 V one glows dimly if at all (ESTIMATED).
- **Measure one light's current** with the meter in series, on 12 V: the
  12 V supply's size depends on it, and nothing here knows it yet.

### The displays: three MAX7219s

- **One MAX7219 per display**, chained: DOUT (pin 24) of one to DIN
  (pin 1) of the next, with CLK (pin 13) and LOAD (pin 12) to all three.
  A MAX7219 can drive 8 digits, so two would cover 12; one each puts every
  display on its own board and gives each its own brightness.
- **From the Pi's SPI pins, all free:** GPIO 10 (pin 19) to DIN, GPIO 11
  (pin 23) to CLK, GPIO 8 (pin 24) to LOAD. The code can drive them as it
  drives the shift registers, which changes nothing on the Pi, or through
  the Pi's SPI hardware, which has to be switched on in its settings (a
  change to the teammate's Pi).
- **Through a 74AHCT125 powered at 5 V.** A MAX7219 runs on 4.0-5.5 V and
  needs 3.5 V to see a high (datasheet); the Pi gives 3.3 V. Wired
  straight, it is outside its specification: it may work, and when it does
  not, the symptom is wrong digits that come and go. The '125 takes 3.3 V
  as a high (its threshold is 2.0 V, datasheet) and puts out 5 V. **It
  must be an HCT or AHCT part:** an HC chip, like the 595s and 165s on
  hand, has the same 3.5 V threshold at 5 V. Nothing goes from the
  displays back to the Pi, so one direction is enough. A small
  "bidirectional level shifter" board (BSS138 transistors) does the same
  job.
- **Why not a spare 74HC595 as the shifter** (the user asked): powered at
  5 V it needs 3.5 V for a high too, so the problem moves one chip back;
  powered at 3.3 V its outputs reach only 3.3 V; and it is a shift
  register, not a pass-through, so every edge the MAX7219 needs would cost
  a full 8-clock write and a latch.
- **A stopgap from parts on hand: a spare ULN2803.** GPIO 10, 11 and 8 to
  three of its inputs, a 10 kOhm from each of those outputs up to +5 V,
  and the outputs to DIN, CLK and LOAD. It inverts, which the code can
  undo because it drives the pins itself. The catch: a ULN2803 output never
  pulls quite to 0 V, perhaps 0.6-0.7 V at this tiny current (ESTIMATED,
  not a datasheet figure), against the MAX7219's 0.8 V limit for a low.
  Measure an output switched on before trusting it.

```
          MAX7219                                74AHCT125
        +----U----+                             +----U----+
   DIN  |1      24| DOUT                   1OE  |1      14| VCC
  DIG0  |2      23| SEG D                   1A  |2      13| 4OE
  DIG4  |3      22| SEG DP                  1Y  |3      12| 4A
   GND  |4      21| SEG E                  2OE  |4      11| 4Y
  DIG6  |5      20| SEG C                   2A  |5      10| 3OE
  DIG2  |6      19| V+                      2Y  |6       9| 3A
  DIG3  |7      18| ISET                   GND  |7       8| 3Y
  DIG7  |8      17| SEG G                       +---------+
   GND  |9      16| SEG B
  DIG5  |10     15| SEG F
  DIG1  |11     14| SEG A
  LOAD  |12     13| CLK
        +---------+
```

| 74AHCT125 pin | Goes to |
|---|---|
| 14 VCC | +5 V, with 100 nF to GND beside it |
| 7 GND | GND |
| 1, 4, 10, 13, the enables (active low) | GND |
| 2 in, 3 out | GPIO 10 in; MAX7219 #1's DIN out |
| 5 in, 6 out | GPIO 11 in; all three CLKs out |
| 9 in, 8 out | GPIO 8 in; all three LOADs out |
| 12, the unused input | GND |

| MAX7219 pin | Goes to |
|---|---|
| 19 V+ | +5 V |
| 4 and 9 GND | Both to ground; the datasheet requires both |
| 18 ISET | A resistor to V+, which sets the segments' current. 10 kOhm (about 40 mA peak) is the usual value on ready-made boards; higher gives less; never under 9.53 kOhm (datasheet). Brightness is also set in software, in 16 steps |
| Across V+ and GND | **10 uF electrolytic and 100 nF ceramic, as close to the chip as they fit** (datasheet). It draws its current in steep steps as it scans the digits; without them the digits flicker or the chip resets |
| 1 DIN, 13 CLK, 12 LOAD | As above |
| 24 DOUT | DIN of the next MAX7219; on the last, nothing |
| 2, 11, 6, 7 (DIG 0-3) | The display's four digit pins, its common cathodes, left to right |
| 14, 16, 20, 23, 21, 15, 17, 22 (SEG A, B, C, D, E, F, G, DP) | The display's segment pins with the same letters |
| 3, 10, 5, 8 (DIG 4-7) | Nothing |

**Choosing displays:**
- **Common cathode.** A MAX7219 drives common-cathode digits;
  common-anode ones do not work with it wired the usual way.
- **About 2 V per segment** in the listing. Digits of about an inch and up
  often have two or more LEDs in series per segment (4 V and up), which a
  MAX7219 on 5 V lights dimly or not at all.
- **No colon** (the user, 2026-10-24): the displays have none. The time
  (section 3, display 1) can light digit 2's decimal point between the
  hours and the minutes (`12.34`), a choice in software.
- A MAX7219 starts blank (datasheet), so the displays need nothing like
  the lights' enable line.

### Wiring a display

- **Each MAX7219 sits right behind its display**, so its twelve wires to
  the display stay short. Between display boards run five: +5 V, GND,
  CLK, LOAD, and the data on (DOUT to the next DIN).
- **Ready-made MAX7219 boards** carry the chip, its resistor, its
  capacitors and the display already: then only their five-pin header is
  wired, and each board's out header goes to the next one's in. **Not
  chosen:** the user uses bare MAX7219 chips (`control-panel-pcb.md`).
- **The display's pins go by segment letter:** MAX7219 SEG A-G and DP to
  the display's A-G and DP, DIG 0-3 to its digits, left to right. The
  common 12-pin 4-digit display (face up, decimal points at the bottom,
  pin 1 bottom left, counted anticlockwise) is usually laid out as below,
  **but check the datasheet of the one bought; the test below confirms
  it**:

| MAX7219 pin | 14 A | 16 B | 20 C | 23 D | 21 E | 15 F | 17 G | 22 DP | 2 DIG0 | 11 DIG1 | 6 DIG2 | 7 DIG3 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Display pin, common 12-pin layout | 11 | 7 | 4 | 2 | 1 | 10 | 5 | 3 | 12 (left digit) | 9 | 8 | 6 (right digit) |

- **Test a display before wiring it**, from 5 V through a resistor
  (220 Ohm-1 kOhm; 10 kOhm works too, glowing faintly): plus on a segment
  pin and minus on a digit pin lights that segment of that digit. That
  maps an unknown display and proves it common cathode. If it lights only
  the other way round it is common anode, and will not work with a
  MAX7219.
- **A finished display shows nothing until the Pi sends it something**
  (it starts blank), so its check needs a program on the Pi, like the
  lights' (not yet written).
- **Before the 5 V buck arrives**, one display can run from the Pi's 5 V
  pin (pin 2) for a bench test. All three belong on the buck: each
  MAX7219 can draw up to about 330 mA (datasheet).

### Power and grounds

- **Two supplies, +12 V and +5 V**, the 5 V from a buck on the 12 V, as the
  user plans. The 3.3 V for the chips stays the Pi's own pin 1, as now:
  the logic draws a few tens of mA at most (ESTIMATED: under 1 mA per lit
  ULN2803 input, datasheet, and a third of a mA per closed switch through
  its 10 kOhm).
- **How big, ESTIMATED, to measure with a meter once built.** On 5 V: the
  Pi 1, a few hundred mA; the MAX7219s, up to about 330 mA each with every
  segment lit at full brightness (datasheet); the 74AHCT125, next to
  nothing. A buck rated 3 A or more covers that with room. On 12 V: the
  buck's own draw (about 1 A for 2 A out) and the lights, 19-23 times one
  light's current, not yet measured ("Building it", above).
- **The Pi from the buck through its micro-USB socket** (a buck with a USB
  output, or a short lead), not into the header's 5 V pin, which skips the
  protection on the Pi's power input.
- **One ground point, and the light current kept off the logic's wires.**
  Every ground joins at one point, the buck's or the supply's minus
  terminal: the Pi, the logic board's GND bus, each ULN2803's pin 9, each
  MAX7219's pins 4 and 9, the 74AHCT125. The ULN2803s and MAX7219s get
  their own wires to that point, so their current never runs along the
  logic board's GND bus or through the Pi. **Why:** the sliders' bottom
  end already reads 0.33-0.46 V, not 0, rising as more switches close
  (section 9). A closed switch passes a third of a mA; the lights and
  displays together can pass an amp. If they share the sliders' ground,
  the sliders will read the lights.
- **The check that settles it:** once the lights are wired, read the
  sliders at their bottom end (the `adc=` field of the RAW line, or the
  checker) with everything dark, then with every light and segment on. If
  the readings move, light current is in the sliders' ground.
- **A fuse after the 12 V supply**, sized once the load is known.
- **If the lights or digits go wrong now and then**, suspect the clock
  wires first: a long clock wire can ring, and a chip then counts one
  clock twice. A 100 Ohm resistor in series at the Pi's end of GPIO 27 (and
  GPIO 11 for the displays) is the usual cure; a missing 100 nF beside a
  chip looks the same.

### The Pi's pins, now and planned

| Pi pin | GPIO | Now (the teammate's diagram) | Planned |
|---|---|---|---|
| 1 | 3.3 V | 3.3 V bus | Same |
| 3 | 2 | ADS1115 SDA | Free: the ADC moves (the key switch, below) |
| 5 | 3 | ADS1115 SCL | **The key**, which also wakes the halted Pi |
| 38, 40 | 20, 21 | Nothing | **ADS1115 SDA, SCL**, on a software I2C bus |
| 6, 39 | GND | GND bus | Same, joined to the one ground point |
| 11 | 17 | OR1 data | Same: the start of the output chain |
| 12 | 18 | Nothing | **The outputs' enable** |
| 13 | 27 | Out clock | Every OR |
| 15 | 22 | Out latch | Every OR |
| 16 | 23 | IR load | Same |
| 18 | 24 | IR data | Same |
| 22 | 25 | IR clock | Same |
| 19 | 10 | Nothing | **Displays' data**, through the '125 |
| 23 | 11 | Nothing | **Displays' clock**, through the '125 |
| 24 | 8 | Nothing | **Displays' LOAD**, through the '125 |
| 29, 31, 36 | 5, 6, 16 | Labelled on the diagram, nothing wired | Left alone, in case the teammate has a use for them |

### More inputs, the same way

IR1's SER (pin 10) is tied to GND. A sixth 74HC165 goes there: its QH
(pin 9) to IR1's SER, its own SER to GND, and its LOAD, CLOCK and CLK INH
wired as the other five. Its eight bits then come out after IR1's, so
**every input already measured keeps its place**, and the RAW line grows
from 40 bits to 48. IR1 still has six spare inputs (A-D, G, H), each
needing a 10 kOhm pull-up like the others: they read LOW with nothing
wired (section 9).

### The key switch (proposed, 2026-10-24)

**What the user wants:** the key turned on wakes the panel, the panel
starts the OptiPlex over the Ethernet cable, and the station's GUI starts
once it is up. The first turn to off starts the shutdown, the OptiPlex's
included. A key left off does not hold the OptiPlex off (the maintenance
route, section 8, question 6). The user's first idea for the power: a
12 V supply, a buck to 5 V for the Pi, a second buck to 3.3 V, and the key
switching that 3.3 V onto the Pi's wake pin.

**Proposed: the Pi halts with the key off, the key wakes it, and a master
switch cuts the 12 V.** (First proposed the same day with the Pi always on
and the key on a spare input. Changed when the user asked what turns the
12 V off and allowed moving pins: a halted Pi makes cutting the power
safe, a running one does not.)

- **The wake pin works the other way round.** A halted Pi wakes when
  GPIO 3 is pulled to ground. It already sits at 3.3 V (the Pi's own
  pull-up on it), so 3.3 V from the key would do nothing.
- **While it is halted, the Pi's 3.3 V stays live.** Halting stops the
  processor, not the regulator, as long as 5 V reaches the Pi (not yet
  measured on this Pi: a meter on pin 1 after `sudo halt` settles it).
  The pull-up on GPIO 3, and the chips on pin 1, stay powered.
- **So the key goes on GPIO 3** (pin 5): one side to GND, the other to the
  pin, and no pull-up of ours. Key on is LOW: it wakes a halted Pi, and a
  running one reads it as on.
- **The ADC moves off GPIO 2 and 3**, its I2C pins today: SDA to GPIO 20
  (pin 38), SCL to GPIO 21 (pin 40), as a software I2C bus (the
  `i2c-gpio` overlay, a line in the Pi's `config.txt`, with the hardware
  I2C switched off so that GPIO 3 is free). GPIO 2 and 3 have the Pi's
  own pull-ups for I2C; 20 and 21 do not, so the ADS1115 board needs its
  own: most breakout boards carry two, and otherwise 4.7 kOhm from each
  line to 3.3 V. Every script that reads the ADC changes its bus number:
  `panel_sender.py` (`smbus.SMBus(1)`) and the teammate's.
- **No 3.3 V buck.** The logic's 3.3 V stays the Pi's own pin 1, as now:
  it draws a few tens of mA, and chips fed from the Pi go off when the Pi
  does. A second 3.3 V source wired to the Pi's pins can push current into
  a Pi that is off.

| Rail | From | Feeds |
|---|---|---|
| 12 V | The supply | The lights, through the ULN2803s; the 5 V buck |
| 5 V | A buck | The Pi (its micro-USB socket), the MAX7219s, the 74AHCT125 |
| 3.3 V | The Pi's pin 1 | The 165s, 595s, ADS1115, sliders and pull-ups, as now |

**The master switch.** Nothing turns the 12 V off in daily use: the key is
the everyday switch. For maintenance and long breaks, a switch between the
12 V supply and everything else, after the fuse, rated for DC at the
fuse's current; or the supply on a switched power strip, which needs no
mains wiring of one's own. Somewhere the students do not reach. **The
rule: key off, wait for the panel to go dark, then the master switch.**
Dark means the Pi has halted, and then a cut harms nothing, whether the
master switch, an unplugged panel, or the trailer's power at night. The
OptiPlex stays plugged in apart from it: Wake-on-LAN needs its standby
power.

**Who does what:**
- **Key turned on:** the halted Pi boots, and its program sees the key on
  and sends a Wake-on-LAN packet down the cable; the OptiPlex boots, and
  the station starts (with T1 on, section 3).
- **Key turned off:** the station host sees the key go off in the panel's
  line it already receives, runs SHUT DOWN, then powers itself off. It
  already reads every input 50 times a second and knows when SHUT DOWN
  has finished; for the Pi to tell it, the Pi would need a login on it.
  Meanwhile the Pi blinks L1, waits for the host to go, puts the lights
  and displays out, and halts. Only a turn to off counts, so an OptiPlex
  started by its own button with the key off stays on.
- **Power arriving with the key off** (the master switch, or the end of a
  power cut): a Pi always boots when its power comes. Its program finds
  the key off and halts again without touching the OptiPlex. With the key
  on, everything starts.
- **The relay** is the fallback, if Wake-on-LAN fails. It would go on an
  output, where the enable line keeps it from closing at power-up.

**What it needs, none of it built or tried:**
- The OptiPlex's BIOS: Wake on LAN on, and Dell's Deep Sleep Control off
  (it powers the network port down while the PC is off). Then check that
  it wakes after a power cut as well as after a shutdown.
- The Pi's program started at the Pi's own boot: when the key turns on,
  no station is running to start it over SSH. That is something of ours
  installed on the teammate's Pi, the roadmap item waiting for their OK.
- The Pi and the OptiPlex on one wired network.
- **The Pi's boot comes first in every start**, then the OptiPlex's. How
  long a Pi 1 takes to reach its program is not measured (section 9: it is
  slow).
- Waking on GPIO 3 has not been tried on this Pi, and what a halted Pi
  draws over days is not measured.
- **A two-minute check before rewiring anything**, on the Pi as it is:
  `sudo halt`, and wait for the green light to stop; a meter on pin 1
  should read 3.3 V; then touch pin 5 (GPIO 3) to pin 6 (GND) for a moment,
  and the Pi should boot. That settles both assumptions above on this Pi.
  Waking this way is what the pin is for, so nothing is at risk.
- A power cut while the Pi is running (the key on) can still harm its SD
  card; with the key off it is halted, and safe.

### What the wiring does not settle

- **`panel_sender.py` lights nothing today.** It would take one more line
  from the station saying which outputs are on and which blink, and blink
  them itself (section 6). Not built.
- **L1 is to blink while the station host boots** (section 3). The sender
  runs only while the station holds it over SSH (section 9), so until the
  host is up nothing on the Pi can light anything. That needs the sender
  started at the Pi's own boot: the roadmap item waiting for the
  teammate's OK.

### Questions for the user

1. ~~The lights in the buttons and switches: sold as 12 V, 5 V, or bare
   LEDs?~~ **Answered 2026-10-24: 12 V, and each on two terminals of its
   own** ("One light", above).
2. Are the big round button, Forward and Backward lit?
3. The panel lighting: what is it (a 12 V strip? how long, or how many
   amps), and should it dim? A ULN2803 channel is rated 500 mA, but near
   that it drops over a volt and heats (datasheet); a strip drawing more
   than a few hundred mA is better on a MOSFET, with a PWM pin of its own
   (GPIO 13, pin 33) to dim it apart from the rest. **Answered
   2026-10-24:** "panel lights are individual 12v", and no LED strips
   (`control-panel-pcb.md`), so no MOSFET. How many is open, and "don't
   worry about rest for now" (the user).
4. The five status lights: which parts, and what colours? Sold as 12 V,
   by the same answer, if "panel lights" means them.
5. ~~The displays, once chosen: their pin diagram, for the colon.~~
   **Answered 2026-10-24: no colon.** The bench test maps the pins.
6. Does switch 1 still decide whether the GUI starts once the key has
   started the OptiPlex (section 3)? The user said the GUI launches when
   the OptiPlex is on; with switch 1 on, that is the same thing.

### Parts

To buy, for the plan as it stands:

| Part | How many | For |
|---|---|---|
| MAX7219CNG (the DIP chip), with a 24-pin socket | 3 | The displays |
| 4-digit 7-segment display, **common cathode**, about 0.56 inch, about 2 V a segment | 3 | The displays |
| 74AHCT125 (or 74HCT125), with a 14-pin socket | 1 | The displays' level shifter |
| 10 uF electrolytic capacitor | 3 | One per MAX7219 |
| 100 nF ceramic capacitor (marked 104) | 10 | One per MAX7219, 595 and the '125, and spares |
| Sockets: 16-pin for the 595s, 18-pin for the ULN2803s | 3 each | The light boards |
| 12 V supply, its size from one light's measured current | 1 | Everything |
| 5 V buck, 3 A or more, a USB output is handy for the Pi | 1 | The Pi, the MAX7219s, the '125 |
| A fuse and holder for the 12 V | 1 | After the supply |
| A master switch rated for the 12 V's current as DC, or a switched power strip | 1 | Maintenance and long breaks |

On hand already: 74HC595N, 74HC165N, ULN2803, and 10 kOhm resistors,
which serve as the 595s' enable pull-up and the MAX7219s' ISET resistors.

