# The enclosure and the control station: what is physically there

> **STATUS: DESCRIBED BY THE USER, 2026-12-01, from their knowledge of the
> build. Nothing in this file was measured.** Where the user said "I believe",
> this file says so too. Where another doc already recorded part of the
> hardware, it is cited here, and that doc wins on details. Its claims were
> checked against this description the same day. The one place where they
> differed, the flashlight's ESP32, the user settled the same day, and the
> two now agree (s7). When something here is measured or corrected, say so
> in this banner, with the date.

The rest of `docs/` covers each device on its own (the cameras, the lights,
the plugs, the door sensor, the panel). This file is the overall layout: what
the box is made of, what is in it, how it is powered, and how it connects to
the station where the student sits. Read it first when a question is about
where something is, or about what else goes off along with it.

## 1. Two parts, one cable

```
control panel (buttons, lights; a Raspberry Pi inside)
      | Ethernet, into the OptiPlex's own port (eno1)
OptiPlex: 2 monitors, mouse, keyboard, game controller, speakers
      | Ethernet, through a USB Ethernet adapter
enclosure: the router in its lower chamber, and the arm, cameras, lights
```

The cabling is from `control-panel.md`, "The panel's cable: to the OptiPlex,
not the router" (the user, 2026-11-18), which also says why it is that way
round (Wake-on-LAN on `eno1`). The whole exhibit is in a trailer (D-015).
**The control station is not behind the enclosure's emergency stop** (s7).

## 2. The control station

- **The control panel**: buttons and lights, all read and driven by a
  Raspberry Pi 1 B+ (`control-panel.md`; the Pi's address and scripts are in
  CLAUDE.md's host table).
- **The OptiPlex**, the station host: the GUI, RViz and the control stack all
  run here (D-011, D-015). On it: two monitors, a mouse, a keyboard, a game
  controller (`gamepad.md`), speakers (`sound.md`), and more.

## 3. The enclosure's box

A box with **two chambers**, framed in **aluminium extrusions** screwed
together:

- **The upper chamber** is the scene: everything the camera views in the GUI
  show, with the arm working in it.
- **The lower chamber** sits under the upper chamber's floor. It holds the
  arm's base and the enclosure's electronics (s7).

Size, from `src/arm_description/config/enclosure.yaml` (NOT MEASURED there
either): about 2.5 ft by 2.5 ft inside (0.762 m), "as the operator
remembers it", and about 2 ft 7 in (0.787 m) from the upper floor to the
ceiling the corner cameras hang from (the operator, 2026-11-18). How deep
the lower chamber is has not been recorded.

## 4. Walls and the door

Each wall has three layers:

- **outside**: black opaque acrylic, to keep light out;
- **inside**: clear acrylic with pegboard-style holes, for decorations and
  payloads to mount to (s6);
- **between them**: a **poster** that slides in and out to set the scenery.
  The posters are swappable; one set is a moonscape.

**The door.** One wall is hinged and swings open like a door, which exposes
both the upper and the lower chamber. It has:

- **a door sensor** that says whether it is closed. It is wired to the
  flashlight's ESP32 (D-061, `flashlight.md` s10) and reported on
  `/station/door/state` as `OPEN`, `CLOSED` or `UNKNOWN`. Anything but
  `CLOSED` holds the real arm (D-061 amended, 2026-11-30); DOOR SENSOR OFF,
  behind the PIN, switches that off when the sensor breaks. The screen arm
  keeps working. The flashlight's board is powered from the arm's plug
  (s7), so **the door reads `UNKNOWN` whenever the arm's plug is off**.
- **a lock**, to keep it closed during normal use. No other doc mentions it,
  and nothing in the software reads it.

## 5. The ceiling, and the lid above it

From the bottom up:

1. **A black wire rack**, the kind that holds clothes hangers in a closet.
   - **The corner cameras** clip onto it, each mount aimed and angled at the
     opposite corner of the floor (`camera-pipeline.md`,
     `camera-pi-runbook.md`).
   - Teachers can hook and hang things on it, and the hanging payloads hang
     from it (s6).
2. **LED strip lights** above the rack, each strip's colour and state
   changeable on its own (`led-strips/`, `firmware/led_strips/`).
3. **A black poster**, which can be taken out when needed.
4. **The lid**, sitting loose on top of the box; it can be lifted off. One
   side of the lid **flips up**, so the door can open with the lid on, or the
   lid can slide back a little for easier access to the wire rack. That
   flip-up side has **a lock** to keep it closed normally. As with the door's
   lock, no other doc mentions it.

## 6. The upper floor and the mission payloads

**The floor** the cameras show is two **birch plywood halves** with a hole in
the middle that the arm comes up through. The halves have pegboard-style
holes too, at a spacing slightly different from the walls' (the user
believes). On top of them goes either **a scenery poster** or **a grid of
3D-printed tiles** that forms a moonscape. With everything taken off them,
the two halves lift away and expose the lower chamber.

`enclosure.yaml` puts this floor about 70 mm above the bottom of the arm's
base block, where joint 1's turning part begins (the operator, 2026-11-30;
ESTIMATED there from the operator's words and the meshes).

**Payloads** are small 3D-printed things for the missions, mounted in three
ways:

- **Hanging from the ceiling rack.** Satellites and asteroids carry magnets.
  Each hangs on a fishing line from a mount clipped to the rack, the line
  ending in a complementary magnet. The arm grabs the payload and pulls; the
  magnets part, and the payload comes away from the line.
- **On a wall**, through the inner wall's holes: for example, a spaceship
  bay with a hole the arm reaches into to take cargo out.
- **On the floor**: loose (moon rocks), or held by pegs in the floor's holes.
  The user does not know of any pegged ones yet.

## 7. The lower chamber: electronics and power

Everything here sits on the bottom-most floor of the enclosure, and so does
the arm itself, which reaches up through the hole in the upper floor.

**The power chain:**

```
wall socket -> relay (wired to the emergency stop) -> the surge protector's cord, into the enclosure -> surge protector -> the router, and the three Matter smart plugs
```

**The emergency stop** cuts power to the whole enclosure, the router
included. It should never really need pressing. When it is, the router takes
about a minute to come back (the user; not measured). The OptiPlex and the
control panel are not behind it. What the station does about a cut, and
which plugs come back by themselves afterwards, is D-080, and the network
side of it is `camera-pipeline.md` s9, "When the address goes while nodes
run".

**The three smart plugs.** Their Matter node numbers and pairing are in
`remote-power.md` s15.

| Plug | What is plugged into it (the user, 2026-12-01) | What the other docs say |
|---|---|---|
| Cameras, node 1 | the camera Pi's power, and one USB strip's power ("I believe") | agrees: the four corner cameras are on a self-powered USB hub on the camera Pi, with its own brick (`camera-pipeline.md`, `camera-pi-runbook.md`). The other two cameras are on the arm's plug (next row). Comes back on by itself after a power cut |
| Arm, node 2 | the myCobot's power, and a USB hub's power ("I think"). That hub is the one on the arm's Jetson, and the only hub on this plug; the flashlight's ESP32 has no cord of its own on the plug, and plugs into that hub ("I believe"). Both from the user, later the same day | agrees: `lidar.md` s18 and `flashlight.md` s10 have the flashlight's ESP32 and the lidar on a self-powered USB strip on the Jetson, and since 2026-11-16 the wrist and overhead cameras are on it too (D-071, `camera-pipeline.md` s7, "What fits"). So with this plug off, those two cameras, the lidar, the flashlight and the door sensor all go with the arm. Stays off after a power cut until the station switches it on (`mycobot-hardware.md` s13) |
| Lights, node 3 | the 24 V supply for the LED strips, and the LED controller ESP32's power ("I believe") | agrees: `led-strips/README.md`, "The plug" (the user, 2026-11-24). Stays off after a power cut |

Each plug has a button on its side that cycles its power by hand. There
should never be a reason to press it.

## 8. Where the software models this box

In the code, "enclosure" means **the virtual walls**:
`src/arm_description/config/enclosure.yaml`, the single source for the
box's interior. Gazebo's walls, teleop's limits, RViz's markers, the
station's radar and the cameras' ceiling are all built from it (its header
lists every reader). The real box's door is called `door` for that reason
(`control-panel.md`, the door sensor's row). When the physical box changes
size or its floor moves, that file is what has to follow.

## 9. Not known yet

- The lower chamber's depth, and the box's real inside dimensions (s3).
- What the camera plug's "USB strip" is, if it is not the cameras' hub (s7).
- The door's and the lid's locks: what kind, and whether anything should
  ever read them (s4, s5).
- The floor holes' spacing against the walls' (s6).
