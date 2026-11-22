# Lunar Lander, for students waiting at a finished mission

> STATUS: MIXED. The rules, the high scores and the station's button are
> EMPIRICAL as far as the tests and offscreen renders named below go
> (2026-10-13, the OptiPlex). **Nobody has played it yet.** Every claim about
> a person at the station's screen, a touch screen, or a window opening in
> front of the station is FORWARD-LOOKING INTENT until section 5 says
> otherwise.

*Started 2026-10-13. Design and what was rejected: D-034 in
`station-decisions.md`.*

**Renamed on screen 2026-11-12: the game is now called "Exploration Descent"**
(window title, start page, PLAY EXPLORATION DESCENT, the editor's tick box,
Options' clear-scores line). The code, the `lander` package and the mission
file's `lander_game` key keep the old name, as do the dated notes below.
The longer button widens the finished page's floor from 553 to 632 px when
it shows (measured offscreen, 2026-11-12).

## 1. What it is

When a mission is finished, MISSION ACCOMPLISHED does two new things:

- **It calls the teacher.** The station publishes `/station/attention` true,
  latched, until the page is left (`station-contracts.md` section 3). Nothing
  lights up yet: the light and the node that owns it are still to be chosen.
- **It can offer PLAY EXPLORATION DESCENT.** In the mission editor, tick "Offer
  Exploration Descent on the finished page, for students waiting for the teacher".
  The button then shows on that mission's finished page, between LISTEN and
  CHOOSE ANOTHER MISSION. **If it never shows, that mission is not ticked**:
  every mission starts with it off, including every mission made before
  2026-10-13. Options > "Change this mission", tick it, SAVE.

The button opens the game in **its own window**. To stop, close the window,
or press CLOSE GAME on its start page. Pressing the button again while the
game is open brings it to the front instead of opening another. CHOOSE
ANOTHER MISSION closes the game, saving a game in progress first, so a game
left open never covers the next group's mission.

The game opens on its **start page**: the ten best scores, a name box and
START. A blank name makes the player "Space Cadet N", numbered in order; the
box then keeps that name, so playing again is the same Space Cadet. A score
is saved at GAME OVER, or when the window is closed with points on it.

**Grown-ups:** Options > "Clear the Exploration Descent high scores" asks for the
station PIN (D-032) and empties the board, which also starts the Space Cadets
from 1 again. The old board is kept as `scores.cleared.json` beside the new
one, in case it was a mistake.

## 2. How it plays

Lean with the left and right arrows (or A and D) and fire the rocket with
the up arrow, W or SPACE. The three round buttons on the screen do the same,
with a mouse or a finger. Land on a glowing pad slowly and standing up. The
light at the top right says SAFE TO LAND, TOO FAST, or STAND UP STRAIGHT.

| | |
|---|---|
| Landers | 3. A crash costs one, and that level is tried again with a full tank |
| Worlds | The Moon, Mars, Europa, Titan, Io; then round again with more gravity, less fuel and narrower pads |
| Pads | x1 (wide), x2, x5 (narrow), in a new order each level |
| A landing scores | pad x (100 + up to 50 for a soft one) + up to 100 for fuel left |
| A star | 50 points and 15% of a tank |
| Safe landing | under 45 down, 30 sideways, 20 degrees of lean (world units/s) |

Easier than the 1979 game on purpose. The lander stands itself back up when
the lean keys are let go, so it can never tumble. The tank is refilled for
each try. Every number is a constant at the top of
`src/arm_station/arm_station/lander/game.py`.

**To make it easier or harder, change those constants and run
`test_lander_game.py`.** Its autopilot flies two laps of every world on six
grounds. A change that makes a world impossible, or leaves less than a
quarter of a tank at a landing, fails it.

## 3. Where things are

| What | Where |
|---|---|
| The rules (no Qt) | `arm_station/lander/game.py` |
| The high scores (no Qt) | `arm_station/lander/scores.py` |
| The window: start page, game, drawing | `arm_station/lander/app.py`; start-page styles at the end of `resources/theme/space.qss` |
| Starting it from the station | `arm_station/lander/launcher.py`, wired in `station_app.py` |
| The scores file | `$ARM_STATION_DATA/lander/scores.json` (default `~/.local/share/arm_station/`) |
| The game's log | `$TMPDIR/arm_station_lander.log` (default `/tmp`) |
| The mission's tick | `"lander_game"` in `mission.json`, schema 4 |

Run it by hand, no station needed:

```bash
ros2 run arm_station lander          # the installed copy
python3 -m arm_station.lander        # whichever arm_station is on sys.path
```

## 4. How it is put together, and why

- **Its own process.** `launcher.py` starts `python3 -P -m arm_station.lander`
  with PR_SET_PDEATHSIG, as RViz is started, so the game goes when the
  station goes, even by SIGKILL. In the station's own event loop, a 60 Hz
  game would sit between the panel's `/joy` timer and the arm (D-034).
- **It runs the same copy of the code as the station.** The child gets the
  station's own package folder first on `PYTHONPATH`, and `-P` keeps the
  working directory off `sys.path`. `arm_station` installs as a copy
  (CLAUDE.md), so without this a station run from `src/` could play the
  installed game. `test_lander_launcher.py` checks it from a folder holding a
  decoy `arm_station`.
- **The station talks to it with signals only.** SIGUSR1 brings it forward,
  SIGTERM closes it the way the window's close button does, which is what
  saves a game in progress. No topic, no socket. **And one pipe since
  D-079**: the control panel in SCREEN MODE, one `PANEL` line a message
  on the game's stdin, which the station never waits on and the game reads
  in its own loop (`PanelInput`). Run by hand from a terminal, stdin is
  the terminal and it reads nothing.
- **PyQt5 and QPainter**, nothing new to install. The scenery (sky, planet,
  ground) is drawn once per level and window size into a pixmap; each frame
  draws the lander, pads, stars, sparks and the readouts over it.

## 5. Measured, and not yet

**Measured (2026-10-13, the OptiPlex, i5-8500):**

```
# One frame drawn by the real GameView into a QImage, 300 frames while flying:
#   1120x700  median 2.79 ms, p95 3.25 ms
#   1920x1080 median 4.13 ms, p95 4.81 ms;  physics 0.08 ms a frame
# Real child, offscreen: SIGUSR1 4 s after start -> still running; SIGTERM -> exit 0
#   (control: a plain python3 sent SIGUSR1 dies, exit 138, so "still running" means something)
# Test autopilot: 10 of 10 landings on seeds 0-5, least fuel left 26%
```

The frame times are offscreen. Getting the frame onto a real X11 screen is
not in them.

**Not yet tried, each one a person's job at the station:**

1. Tick a mission, fly it to the end from the desktop icon, press PLAY
   EXPLORATION DESCENT. Does the window open **in front of** the station? GNOME may
   open it behind, or only flash it in the dock. Untested.
2. Click back on the station, then press the button again. Does the game
   come back to the front? `activateWindow()` from a process in the
   background is exactly what GNOME's focus-stealing rules may refuse.
3. Play a game to GAME OVER and see the score on the board. Then play
   again, close the window mid-game, reopen it, and check the score was kept.
4. CHOOSE ANOTHER MISSION with the game open: the game should close.
5. If the station has a touch screen: lean and fire at once with two
   fingers. PyQt5 cannot build a touch event in a test, so the mapping from
   finger to button is tested and the touch path itself is not.
6. `ros2 topic echo /station/attention` while finishing a mission: true on
   MISSION ACCOMPLISHED, false after CHOOSE ANOTHER MISSION.

**Not in it, on purpose (D-034):** the F310 gamepad (the station would fly
the arm from it at the same time), and sound.

## 6. Lessons from building it

All 2026-10-13. Each was caught before a commit, by a test or a render.

- **A flat pad cut into rough ground can sit at the bottom of a hole.** The
  first version left the ground's own points either side of a pad, and a
  foot hanging over the edge caught a wall the child never saw. Pads now sit
  at the highest ground beneath them, and the ground falls away beside each
  one. The first try at that still failed `test_a_pad_is_never_at_the_bottom_of_a_hole`.
  The slope from the last lowered point to the next unlowered one rose back
  above the pad *inside* the zone, and a second pad's shoulder could bend
  the first pad's edge. Fixed by giving each shoulder an end point and
  spacing pads beyond each other's shoulders.
- **A tab is a control character.** `clean_name` dropped control characters
  before collapsing spaces, so "Leo\tthe" became "Leothe". Split on spaces
  first, then clean each word.
- **`deleteLater` leaves the old widget painted until the event loop runs.**
  Refreshing the score table drew the new rows over the old ones in an
  offscreen grab. `setParent(None)` first takes them off the page at once.
  After `setParent(None)`, the layout item's `widget()` returns None, so take
  the widget out of the item before detaching it.
- **SIGUSR1's default action ends a process.** So the game ignores it from
  its first line, before PyQt5 loads, and the station does not send it in
  the game's first 3 s.
- **Off by default looks like not installed.** Once it was in the icon's
  copy, the operator saw no Lunar Lander and asked whether to run `colcon
  build`. It was installed, and the running station had it. No mission had
  the box ticked, so no finished page had the button. The handoff had said
  to tick a mission, as step 1 of a test list, not first. Hand over an
  opt-in feature by opening with how to switch it on.
  `station-gui-testing.md` s4 has the three checks, in order, for "I can't
  see it".
- **A lean limit that suited a still day failed on a windy one.** At 12
  degrees the test autopilot, correctly leaning into Europa's gusts to hold
  over a pad, crashed with half a tank left. Children will do the same; the
  limit is 20.
