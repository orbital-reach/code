# The teachers' manual: a second repo, and how to get it on another machine

> STATUS: MIXED, 2026-12-01. EMPIRICAL: the manual's repo is public, read
> with `git ls-remote https://github.com/orbital-reach/manual.git` from the
> dev laptop (`orbitalreach-latitude`) with no sign-in, which gave
> `9d7c00a`, the same commit as that laptop's `~/arm_manual`; that laptop's
> clone pushes over SSH (`git remote -v`), and an assistant's shell there
> can read over it (`ls-remote` under `BatchMode=yes`). Section 2's clone,
> venv and build were run on that laptop into a scratch folder the same
> day, from a ROS-sourced shell: clone with no sign-in, pip exit 0, build
> `No issues found`, `site/index.html` written. EMPIRICAL, 2026-12-08:
> `install-offline.sh` run once on the station computer
> (`orbitalreach-OptiPlex-5060`, manual `efd8330`, the same as GitHub's
> `main` after a fetch), on its Wi-Fi, from the assistant's VS Code shell
> under `env -i`. Its `.venv` held only pip (dated 14:35, the clone's
> time; how it was left so is not known), so the script installed
> zensical into it, built `site/` (`No issues found`, 205 MB), fetched
> the PDF and installed the Manual icon, marked trusted; exit 0. Until
> then the station's "Open the teachers' manual..." had opened the
> website, which the trailer cannot reach (the user, 2026-12-08). After,
> `manual.manual_address()` gives `file:///home/orbitalreach/arm_manual/site/index.html`
> and `offline`; not yet seen opening in a browser there. FORWARD-LOOKING:
> section 3's key setup is GitHub's usual steps, not tried here.

## 1. What it is

The teachers' manual (the website <https://orbital-reach.github.io/manual/>)
is **not in this repo**. It is its own repo,
**<https://github.com/orbital-reach/manual>**, public, and it lives at
**`~/arm_manual`**, beside `~/arm_ws`, never inside it. Both repos' docs and
scripts name those two paths, so keep them.

It is not a submodule: cloning `~/arm_ws` does not bring it, and nothing
here records which manual commit goes with which commit of this repo.

Both are on github.com, in the `orbital-reach` organization, since
2026-12-08 (the code was on `github.gatech.edu` until then:
`docs/github-move.md`), and both are public:

| Repo | Where | To read | To push |
|---|---|---|---|
| `~/arm_ws` | `github.com/orbital-reach/code` | nothing | a github.com account that can write it |
| `~/arm_manual` | `github.com/orbital-reach/manual` | nothing | the same, for the manual |

One github.com key or login does for both, if its account can write both.

## 2. Get it (any machine, reading only)

No sign-in needed, because the repo is public:

```bash
git clone https://github.com/orbital-reach/manual.git ~/arm_manual
cd ~/arm_manual
env -u PYTHONPATH python3 -m venv .venv
env -u PYTHONPATH .venv/bin/pip install zensical==0.1.2
```

`zensical` 0.1.2 is the version the website is built with
(`.github/workflows/docs.yml`). To check the clone builds:

```bash
cd ~/arm_manual && env -u PYTHONPATH .venv/bin/zensical build --clean
```

It ends `No issues found` and writes `site/index.html`. The
`env -u PYTHONPATH` is there because a ROS shell sets one and it leaks into
the venv's Python. Without it, the `pip install` in a ROS shell printed:

```
generate-parameter-library-py 0.7.6 requires setuptools, which is not installed.
```

harmless (pip exited 0 and the build passed), but clearing it gives a clean
install. The manual's `scripts/install-offline.sh` clears it for its build
for the same reason. To watch
pages while editing: `env -u PYTHONPATH .venv/bin/zensical serve`, then
<http://localhost:8000>; on a machine running the station, that port is
taken by `block_bridge`, so add `-a localhost:8001`.

**The station computer** (no internet in the trailer) also wants the
offline copy and its **Manual** desktop icon. There, instead of the venv
line above, run `~/arm_manual/scripts/install-offline.sh` once while it has
internet; it makes the venv, builds `site/` and installs the icon. To
update it later: `cd ~/arm_manual && git pull && scripts/install-offline.sh --build`.
Each build also fetches the manual's one-file PDF from the website, which
the copy's Offline Copy page opens; GitHub's build makes it (manual
`scripts/make_pdf.py`, since manual commit `b70b802`), and without
internet the build keeps the one it fetched last.

Keep `~/arm_manual` out of hidden folders (a name starting with a dot):
Firefox cannot open the offline copy there, and the install script refuses.

## 3. Push from that machine (the user only)

The HTTPS clone above can pull but not push. To push, give the machine a
github.com SSH key (once per machine):

```bash
ls ~/.ssh/id_ed25519.pub || ssh-keygen -t ed25519
cat ~/.ssh/id_ed25519.pub
```

Paste that line at <https://github.com/settings/keys> (**New SSH key**),
signed in as the github.com account that is in `orbital-reach`. Then:

```bash
ssh -T git@github.com          # says "Hi <account>! You've successfully authenticated"
git -C ~/arm_manual remote set-url origin git@github.com:orbital-reach/manual.git
```

The dev laptop's clone already uses that SSH address. The same key
reaches this repo's `orbital-reach/code`, if its account can write that
one too.

Pushing to `main` rebuilds the website by itself; the repo's Actions tab
shows each build.

## 4. For an assistant working on the manual

- **Commit there; never push**, the same rule as this repo. The manual's
  `scripts/parts.py publish` pushes, so the user runs it, not an
  assistant. `add` and `refresh` commit nothing.
- **Pull first** (`git -C ~/arm_manual pull`): another machine, or the
  pencil button on each page of the website (GitHub's editor), may have
  changed it since. Over HTTPS this needs no credentials.
- **Its own guides** are `~/arm_manual/README.md` and
  `~/arm_manual/HOW-TO-EDIT.md`. It has no `CLAUDE.md`. A new page goes
  into `nav` in `zensical.toml`, or it is not in the menu.
- **Commit each repo's changes in that repo.** A change that touches both
  is two commits, one in each, and neither can see the other.
- **No photos: drawings and words instead** (the user, 2026-12-09: "i was
  unable to get good pictures of things for the manuals. so where
  necessary, can we give helpful descriptions/representative diagrams
  instead?"). Every `!!! photo` box went in manual `afa24d6`. A drawing
  says it is one, and shows nothing the notes do not hold: which of the
  camera Pi's USB sockets the hub is in is known only as a path
  (`1-1.1`), and which OptiPlex 5060 case the station has is not
  recorded, so neither is drawn (the camera page says to mark the
  socket; the station's sockets are drawn by shape). Nothing here
  renders an SVG (`rsvg-convert` and `cairosvg` are not installed);
  Playwright's Chromium, in `~/.cache/ms-playwright/`, does:
  `chrome-headless-shell --no-sandbox --window-size=W,H
  --screenshot=OUT.png file://IN.svg`.
- **The archive keeps one copy of each of the manual's drawings**
  (`~/arm_archive`, `github.com/orbital-reach/archive`, since archive
  `12e0194`). Since archive `710a558` (2026-12-13) it has a folder for
  each half of the exhibit, holding everything that is part of it:
  `enclosure/` (`structure/`, `power-and-lights/`, `arm/`,
  `payloads-and-backdrops/`) and `control-station/` (the desk, and
  `control-panel/`, whose `electronics/` holds its wiring, its schematic,
  the builders' two drawings and `unbuilt-circuit-board/`). Beside them:
  `computers-and-network/` (whose README holds the addresses, with no
  password), `reports-and-logs/` (final report, purchase log, AI usage
  record), `future-ideas/`, `miscellaneous-cad/` (since archive
  `bf08b4f`; the ME 4783 parts the user did not place: "dont label
  them as unknown but rather miscelaneous", 2026-12-13, when they
  placed four others: the ceiling camera mount in `enclosure/`, the
  arm-end electronics box, gripper test boxes and flashlight light cap
  in `enclosure/arm/`) and `to-remove/`. The user, 2026-12-13: "enclosure prob
  needs to include like payloards and backdrops and arm etc because they
  are part of it", and "not a fan of the fact that files are named with
  dates in them". So **no file or folder name carries a date**; a date
  that says something goes in the README line, and files the team named
  (CAD, the panel's build files) keep their names. Each README that
  lists a folder says where each drawing is kept up to date. Paths named
  in the entries below from before `710a558` are the old layout's
  (`d0fd768`, 2026-12-11: one folder per part, `project/` for the rest,
  names dated). The user, 2026-12-11: "diagrams should not be duplicated
  ever in the archive repo". So a drawing changed in the manual replaces
  its copy there, under the same name, and no second copy of a drawing
  goes in, in any form: another format, a preview picture, a
  compilation. An editable source (KiCad, a SolidWorks drawing,
  PowerPoint) sits beside its one picture. `to-remove/` holds the
  enclosure wiring PDF of 2026-12-11 (archive `c7d2a25`), a compilation
  of drawings already there; the user: "make a note to remove the pdf
  later. put in a to remove folder but dont delete yet". The manual's
  Project Records page points to the archive.

What in each repo names the other, and has to change with it:

| In this repo | Names in the manual |
|---|---|
| `src/arm_station/arm_station/resources/student_logs.yaml` (`manual:`) and `src/arm_station/test/test_student_logs.py` (`MANUAL_PAGES`) | page titles from the manual's `zensical.toml` `nav`. Rename a page there, rename it in both files here |
| `scripts/arm_end_drawings.py` | writes its drawings into `~/arm_manual/docs/hardware/images/arm-end` (`docs/arm-end.md`); `--only views`, the plate from above and from each long side, for the manual's Arm End Plate (2026-12-09) |
| `src/arm_station/arm_station/manual.py` (OPTIONS, "Open the teachers' manual...") | opens `~/arm_manual/site/index.html`, the copy `install-offline.sh` builds, else the website's address |
| `src/arm_station/arm_station/objects_seed/tag_479` to `tag_496` | one seed object per part on the Parts page, named as its page is (not linked: below) |

| In the manual | Names in this repo |
|---|---|
| `docs/maintain/replace-the-arm.md`, `docs/hardware/arm-cords.md` | `~/arm_ws/scripts/new_arm_setup.py` and its `--check` |
| `docs/maintain/replace-the-camera-computer.md` | `~/arm_ws/scripts/new_camera_pi_setup.py`, its `--stick` and `--check`, and the stick's `arm-setup/camera_pi_prepare.sh` (`scripts/camera_pi_prepare.sh`); the messages in both are quoted in its tables |
| `docs/maintain/replace-the-station-computer.md` | `~/arm_ws/scripts/new_station_setup.py`, its `--kit` and `--check`, and the kit's `station_restore.sh` (`scripts/station_restore.sh`) and its one paste; the messages in both are quoted in its tables |
| `docs/maintain/replace-the-panel-computer.md` | `~/arm_ws/scripts/new_panel_pi_setup.py` and its `--check`; its messages are quoted in its tables |
| `docs/maintain/replace-a-smart-plug.md` | `~/arm_ws/scripts/new_plug_setup.py` and its `--check`; its messages are quoted in its table |
| `docs/maintain/replace-a-board.md` | `~/arm_ws/scripts/new_board_setup.py` and its `--check`, and `scripts/install_board_tools.sh`; the wiring pages it links |
| `docs/maintain/internet-connection.md` | `git pull --ff-only` in `~/arm_ws`, and `~/arm_ws/scripts/install_sync.py`, whose `built in` and `the build FAILED` it quotes |
| `docs/maintain/replace-the-router.md` | the four set-up programs' `--check`s; the password list's Router Settings, whose template is `docs/password-list.md` here |
| `docs/fix/lost-passwords.md` and every page that says "the exhibit's password list" | `docs/password-list.md`: the list's rows, and how each is got back; the Wi-Fi command reads `firmware/led_strips/secrets.yaml` |
| `docs/software/index.md` | `~/arm_ws` and its packages |
| `scripts/install-offline.sh` | cites `docs/station-gui-testing.md` here |
| `docs/reproduce/parts/*/index.md`, "Its tag on the station" | each part's seed object's tag number (`src/arm_station/arm_station/objects_seed/`) |
| `docs/operate/run-a-mission.md`, Options | the OPTIONS lines, `MANUAL_TEXT` among them (`ui/mission_view.py`) |

**Part files** (STL, STEP, SolidWorks for printed parts) live in the
manual, one folder per part under `docs/reproduce/parts/`, added with its
`scripts/parts.py add`. They are kept apart from the station's tagged
objects and from the simulation's things: do not link them. Since
2026-12-01 most parts have a seed object in the station too, a copy of
its name and words with its own picture and tag, and no file shared: a
part renamed here is renamed there by hand, if at all.

**The STEP and SolidWorks files came on 2026-12-11**, in the team's
*Draft Submission Documentation*, for the team's own seven parts (the
double wall peg, electromagnet end effector, female wall mount, fishing
line clip, half digger, payload clip and wall platform): STEP, SLDPRT,
SLDDRW, and the drawing as a JPG, which the manual wraps in a PDF
(manual `e2a51fc`, by `scripts/parts.py sort`). The other parts are
other people's models and have only their STLs. Its STLs were the
manual's, byte for byte.

The part pages were first written from the team's 3D Model Catalog of
2026-11-16 (`additional cad/3D_Model_Catalog.docx` here). Its 2026-12-07
edition, a PDF, is in the archive's `payloads-and-backdrops/`; the
team's other teacher guides of the same delivery are each in the
archive's folder of what they are about; the manual's Payload Setup, Backdrop
Posters and Control Panel Part Replacement pages come from them (manual
`d3aead6`, archive `552bc26`). Three things found on the way, measured
from the files:

- The Moon floor's four centre tiles each lack a rectangle about
  77 x 93 mm, so the hole is about 6 x 7.25 in, as the 2026-12-07
  catalog says, not the 2.5 in round hole the first pages gave.
- Bennu's and OSIRIS-REx's STLs are in inches; their pages now say so.
- The package's arm-end STLs ("Camera Mount Print") are in inches too;
  the copies in a team member's ME 4783 folder, in the archive's
  `arm/end-plate/cad`, are in millimetres, and the archive keeps only
  the inch STLs that have no millimetre copy, in its `stl-in-inches`.

The arm end plate's eight printed parts have an STL and a SolidWorks
part each on the manual's Arm End Plate page (manual `95e96f7`): six
STLs from the ME 4783 folder, matching their SolidWorks parts in size
and surface area, and the flashlight strap's and the magnet post's,
which the user exported from SolidWorks on 2026-12-11.

The builders' KiCad schematic of the panel (revision 4, 2026-12-10, in
the archive's `control-panel/schematic/`) made revision 2 of the manual's
schematic (manual `73debd7`, `48852c8` and `676180d`, archive `857c125`,
`abe4b3c` and `e1fc78c`): the fuse's rating, GPIO 18's pull-up to every
74HC595's ~OE, the 68 kOhm ISET resistors, the encoder's CLK and DT, the
ADC's ADDR on GND, and the 74HCT125's unused fourth gate with its ~OE on
GND (the hand drawing had +5 V). Every other sheet of rev 4 agrees with
the manual's schematic, except which control or light is on which chip
pin, which the builders do not know (the user, 2026-12-11: "the only
thing they dont know is what lights/buttons go on what registers"):
there the manual's is measured, so IR1.D, which rev 4 draws as a used
input and the 2026-12-01 press test found nothing on, stays free, and
the lights follow the 2026-12-04 map (`control-panel.md` s22), not rev
4's seven lights and a spare socket per chip. Rev 4's 12 V connector, a barrel jack, is
the supply's end of the panel's 12 V cable, whose other end is the
screw terminal the manual draws (the user, 2026-12-11; manual
`ef662dd`, archive `f470722`, and `control-panel.md` s11).
KiCad is not installed in WSL; the
Windows KiCad 10.0.7 on this laptop exported it, its `kicad-cli.exe`
run through a wrapper that turns each path argument into a Windows one
with `wslpath -w`, and `scripts/panel_schematic.py --symbols-from`,
which takes the symbols from the drawn schematic, because KiCad 10's
own libraries are not laid out the way `kicadlib.py` reads them.

The panel's build files (`Orbital_Reach_Build_Files.zip`, received
2026-12-11) are in the archive's
`control-panel/box/2026-12-11-build-files/` (`376cb4a`); the
clear cover's, printed top's and computer shelf's files, and buy links
from its parts list, are on the manual's Control Panel Part Replacement
page (`e88a562`).

The project's purchase log (`bom.xlsx`, the user's, received
2026-12-11) is in the archive's `project/2026-12-11-purchase-log.xlsx`
(`b3be517`), its Purchaser column, one order-invoice link and the
file's author taken out. The user: "my purchasing log is correct as far
as i know", so the manual's buy links for the panel follow it where the
build files' parts list differs (manual `40b5af9`): the key switch, the
toggles and their covers, the lit buttons and the indicator lights. The
log names the buttons only "Panel Button 1" to "4", and Amazon refused
every fetch of the listings (503), so the manual links all four and has
teachers pick the one that looks like their button. The log's level
shifter is an SN74AHCT125N, where both builders' drawings say 74HCT125;
the wiring page now says both.

Both OneDrive folders, *Draft Submission Documentation* and *Final
Teacher Documentation*, were downloaded again on the evening of
2026-12-11, to see whether anything had changed. Nothing already filed
had: every guide, STL, STEP and SolidWorks file was the manual's or the
archive's byte for byte (by SHA-1), the build files zip was the
archive's, its `2026-12-11-bom (3).xlsx` was the archive's purchase log
cell for cell, and the seven parts' drawing pictures matched the
manual's PDFs to within JPEG re-encoding (no 8 x 8 pixel block more
than 4 grey levels apart). The two enclosure guides had moved from the
second folder to the first, unchanged. New, and filed in the archive
(`7017ee4`): the control panel's box in SolidWorks (22 parts and an
assembly), five sheets of drawings of the box, and the SolidWorks
drawings of the enclosure's frame and lid, with pictures of them. The
manual's Control Panel Part Replacement page points to the box's
drawings and model (`71d175f`).

Both folders were downloaded once more on 2026-12-13, beside the team's
final report (`Orbital Reach Final Report.pdf`), and compared the same
way with the archive, the manual and the 2026-12-11 download: of 177
files, 136 were already filed (one of them the enclosure wiring PDF in
the archive's `to-remove/`, now in the team's own folder too) and 13 were
2026-12-11 files left out then, unchanged. Filed in the archive (`0df86bf`): the report, as
received; the SolidWorks drawings of the enclosure's frame, lid, floor,
inside wall and seven outer walls, as PDFs numbered 1 to 11 (the team's
replacement for the frame's and lid's pictures, which went) and as
`.SLDDRW` files, with a newer `Lid.SLDDRW`; the enclosure's parts list;
the brainstorm's edition of the evening of 2026-12-11 (`II.e.docx`); a team member's
lesson plan ideas; and the panel's parts list in a later edition, with
part numbers, the box's materials and its made parts.

**Not filed: the team's edition of the purchase log** (`2026-12-11-bom
(3).xlsx`, saved at 22:14 on 2026-12-11; the report's Appendix D shows it,
and `III.a.v.pdf` prints part of it). It drops the two date columns and
adds three purchases with no dates: an H-bridge motor driver ($6.49), an
STM32 board ($37.21) and an enclosure fan ($9.99). Its running total is
not the archive's: it counts one of the two cameras on row 5 and the
other on row 14, and each new row adds $21.21 whatever its cost, so its
$4,600.35 is not what its rows add to ($4,590.41, the archive's
$4,536.72 and the three). The archive's log counts each row's cost
times its quantity, except four rows (the aluminium frame, the
plexiglass, the joystick grippers and the extra keys), which add their
cost once. The user said to add the three purchases: they are at the
end of the archive's log (`9a5b4e1`), with no dates, the Amazon numbers
from the team's links, and quantity 1 for the STM32 board, as that copy
and the report's Appendix D give it (an earlier print, `III.a.v.pdf`,
gives 5).

## 5. Checks taken out of the manual (2026-12-08)

The user, on the manual's to-check items: "im ignore the at the station:
watch it once things. ive done most. can circle back to later. dont
necessarily mark as done, but dont include in manual either." And on Arm
Replacement and Camera Computer Replacement: "no time to follow a page
for replacement. dont ignore, but remove from manual, and makea note."

So these came out of the manual in its commit `4d8cff8`. **None is
recorded as done.** The user has done most of the first list and will
come back to it; nobody has followed either replacement page. Each item
is as the manual had it, by page. The two replacement pages keep a
warning that they are untried, and to ask the team if anything differs.
The station and control panel computer pages, written the same day on
branch `part-replacement`, were made to follow the same rule in the
manual's `78c25ec`; their checks are under their own headings below.

### Watch it once, at the station

- **Daily Startup**: turn switch 1 on, then switch 2, and check the
  screens say STANDBY, then PLEASE WAIT. Both switches started the
  station on 2026-12-01, before these two loading screens were added.
  The page's banner said its steps and messages were taken from the
  station's software and notes, not watched on the real screen; the
  MISSION LOG's order was checked against the code on 2026-12-08.
- **Daily Shutdown**: watch SHUT DOWN and switch 1 once, and correct
  anything that differs.
- **Floppy Arm**: SHUT DOWN switching a floppy arm off has not been seen
  (worked out from the code, 2026-12-08). The page was taken from the one
  time this happened, 20 October 2026.
- **Arm Stopped**: watch the door hold the real arm once: open the door
  while flying, then shut it, and check both messages.
- **Hardware**: whether the door's messages appear on the station
  computer.
- **Station Restart**: run the emergency stop steps once (THE POWER WAS
  CUT and RESTART EVERYTHING have never been through a real power cut);
  how long the enclosure's network takes to come back ("about a minute"
  was not timed); where the station's terminal window is, and a photo.
- **Computer and Screens**: where the station's terminal window is while
  its windows are up.
- **No Camera Picture**: that the Wrist and Overhead cameras come back by
  themselves after the arm is switched off and on again; how long the
  slowest camera can take after startup.
- **Real Arm and Simulation**: watch each case on the page once:
  switching to the real arm and to the simulation, TURN ARM ON and
  TURN ARM OFF.
- **Control Panel**: try every control in each mode (Assisted mode has
  not been tried from the panel); the displays K, L and M have not been
  seen working.
- **Arm Controls**: try every control in the tables, and correct any
  direction described wrongly; fly one mission with a path in Assisted
  mode, and add what a teacher needs to know.
- **Student Mission Manual**: try every control in its tables; its
  control panel section was rewritten on 2026-12-05 from the station's
  map of the panel: try every row on the panel.
- **Mission Guides**: open a simulation mission with the real arm in
  use, then press SWITCH TO SIMULATION: does the scene then show?
- **Screen Layout**: which monitor shows which window at the student
  desk.
- **Block Code** (TurboWarp 1.17.0 was installed at `/opt/TurboWarp` on
  2026-10-28): run the starter program with the green flag and stop it;
  BLOCK CODE with the real arm in use switches to the simulation after
  the PIN; the pictures match the station (they were drawn from its code,
  and TurboWarp's from 1.17.1); the File menu says Save as....
- **Exploration Descent** (nobody had played it on the station): tick
  it for a mission, finish the mission, and play; the on-screen buttons
  with a finger on the touch screen; the pictures.
- **Mission Editing**: make a mission start to finish, with a picture
  from a USB stick and a song, and run it; change a ready-made mission
  and see it run; type a tag's name (`tag_12`) as a step for a mission
  you made, and check assisted mode's PATH offers it.
- **Music and Sound** (tested silently; most never heard on the
  speakers): add a song from a USB stick and hear it; a mission's song
  takes over; a finished-page song starts at MISSION ACCOMPLISHED; Mute
  the background music stops the songs and LISTEN still reads;
  headphones take the sound and give it back when unplugged; the Song
  Folder command opens the folder.
- **Room Lighting** (tested in code, not on the room's lights): SAVE a
  lighting between missions and see the room change; TEST LIGHTS then
  CANCEL goes back; a mission's own lighting, and the lighting between
  missions coming back after it; TEST LIGHTS on a mission's page (what
  shows, and when the lights go back); switch 4 off and on; each colour
  square against the strips; Blink and Smooth fade; the picture against
  the station's window.
- **Arm Tools** (nobody had followed the steps on the station): the
  magnet's push (Magnet on pressed twice) on the real magnet; set a home
  and a rest pose for one tool, and check GO HOME and GO TO REST POSE go
  there. Kept in the manual: photograph each tool on the arm. Checked in
  the code on 2026-12-08: a TOOL chosen while the real arm is off is the
  one TURN ARM ON starts the arm with.
- **Lidar Scanning**: record a scan in each of the three ways, on the
  screen arm and on the real arm. SCAN THE ROOM had never been run on
  the real arm; the cable check before it is now a warning on the page.
- **Power Switches Icon**: follow the steps once, with the station
  closed.
- **Terminal Commands**: in the station's offline manual (the Manual
  icon), a copy button at the top right of a grey command box, and what
  it copies pastes into the terminal whole.
- **Running Missions**: run one mission start to finish, and correct
  anything that differs. LISTEN was heard working on the station on
  2026-10-13.

### Arm Replacement

Nobody has replaced the arm, and `scripts/new_arm_setup.py` has only been
run against a pretend arm.

- Run its `--check` on the arm there now, with the station closed: every
  line should say OK.
- What holds the arm's base down, and what tool opens it.
- Follow the page once, start to finish, and fix what differs.

### Camera Computer Replacement

Nobody has replaced the camera computer, and both programs on the page
have only been run against a pretend one.

- Run the Check-Only Run on the camera computer there now: it should
  end READY, with one WARN, about the router (the wording of the
  manual's `24eb6ba`, on branch `part-replacement`, which changed this
  line as the box came out). Then run it once without `--check`, so the
  card keeps its network address itself.
- Where the camera computer sits, whether it is in a case, and how the
  case opens (photos); which of its USB sockets the cameras' hub goes
  into (photo).
- Whether Raspberry Pi Imager's and Ubuntu's first-start screens ask what
  New Card says they ask.
- The times on the page are guesses (it now says "estimates").
- Follow the page once, start to finish, and fix what differs.

### Station Computer Replacement

Nobody has replaced the station computer, and both programs on the page
(`scripts/new_station_setup.py`, and the kit's `station_restore.sh`) have
only been run against a pretend one (`station-computer-replacement.md`).

- Run its Check-Only Run on the station computer there now. If it names
  the router's port (that profile's autoconnect priority has never been
  read), run it once without `--check`.
- Make the first station kit, add it to the passwords repository's
  Releases and its passphrase to the list (the page's Station Kit, step
  6; `password-list.md` check 9). Neither that upload nor the restore
  steps' download from Releases has been tried.
- The setup screen settings the page gives (Wake on LAN/WLAN: LAN Only;
  Deep Sleep Control: Disabled) on the station computer there now, and
  whether switch 1 wakes it from off.
- Where its disk is and how it comes out (photo).
- Whether Raspberry Pi Imager, writing Ubuntu's `.iso`, and Ubuntu's
  installer ask what New Disk says.
- The times on the page are guesses (it says "estimates").
- Follow the page once, start to finish, and fix what differs.

### Control Panel Computer Replacement

Nobody has followed the page, and `scripts/new_panel_pi_setup.py` has
only been run against a pretend Pi (`control-panel.md` s26). The old
card has moved to a new board once, on 2026-12-01, without the page.

- Run its Check-Only Run with the panel there now: it should end READY.
- How the panel opens, and where its computer sits (photos); how the
  panel's wires reach the Pi: one ribbon cable to the red breakout board,
  or wire by wire (photo).
- Which system Raspberry Pi Imager should write, whether it carries
  `RPi.GPIO` and `smbus`, and whether Imager's settings screen matches
  the page's table.
- Follow the page once, start to finish, and fix what differs.

### Smart plugs, the two boards, the router, Lost Passwords (2026-12-08)

Written untried, each with the replacement pages' warning (manual
`784882b`). The user's answers that shaped them: "smart plugs: walk
teacher through. esp32 boards: teachers. router: fine with page", and,
with the team leaving the project, a private password list
(`docs/password-list.md`, the template: a private repository since
manual `f4a2df4`, not a printed sheet).

- **Smart Plug Replacement**: `new_plug_setup.py` has only met a pretend
  chip-tool. Pair one plug with it, and say how this plug model is factory
  reset (a used plug needs it); whether the three plugs' codes were ever
  photographed (`remote-power.md` s16).
- **Lights and Flashlight Board Replacement**: `new_board_setup.py` and
  `install_board_tools.sh` have only met stand-ins. Flash a spare ESP32
  with each program; check the lights board's log really prints `IP
  Address:` over USB within 45 s.
- **Router Replacement**: the router's model, for the list; whether its
  first login asks for a new admin password and offers to skip the
  internet set-up, as the page says; a reservation for the lights board
  at `.180` (none is recorded today).
- **Lost Passwords**: the station computer's recovery-screen steps (Esc
  at the Dell logo, Advanced options, recovery mode, root) have not been
  tried on the OptiPlex.
- **The password list itself**: fill in the private repository (the
  user made it on 2026-12-08), give it to whoever looks after the
  exhibit, and make a station kit the same day, into its Releases
  (`docs/password-list.md`, "How to make it").
- **Getting Help** (manual `25c5de2`) sends a reader to the engineering
  notes first, then to the team, saying it may not answer, and every
  page's warning sends a reader there. The school's own contact could
  go there too.

### GitHub Access (2026-12-08)

The manual's page (manual `efd8330`) gives GitHub's steps, with button
names from GitHub's help pages read that day. Nobody has followed them on
`orbital-reach`, and the page says so.

- Give someone the passwords repository (**Collaborators & teams**,
  **Add people**, **Write**), and see that GitHub emails them an
  invitation they must accept, as the page says. GitHub's page on
  outside collaborators implies the acceptance and says nothing of an
  email or of how long it lasts.
- Invite someone as an owner (**People**, **Invite member**, **Role in
  the organization**, **Owner**). The page's "within seven days" is
  GitHub's own, for an organization's invitation.
- Add a kit to the passwords repository's Releases, and delete the older
  one. The page's **Create a new release**, for a repository with no
  release yet, is from memory, not from GitHub's docs, which name only
  **Draft a new release**.
- Take a person off a repository, and an owner off the organization.

### Two-factor, the organization's own account, Internet Connection (2026-12-09)

Written from GitHub's, Duo's and Google's help pages, read that day
(manual `71b5062`). Nobody has followed them.

- GitHub Access, Two-Factor Codes on a Phone: turn two-factor on with Duo
  Mobile, sign in with a code and with a recovery code, and move the codes
  to another phone (**Edit** beside **Authenticator app**). Duo's page
  names **Add** and **Use QR code**, and says to tap "the indicator" beside
  an account for its code, where the manual says to tap the account's
  row. Whether the old phone's codes stop working after a move, GitHub's
  page does not say.
- That the organization's own account is an owner of `orbital-reach`:
  the user, the same day, "yes, it is owner".
- Its Gmail: Google's **Security & sign-in**, **Recovery phone**, **Edit**;
  and **Set up authenticator** at
  `https://myaccount.google.com/two-step-verification/authenticator`, which
  Google's help described for Android only, and without saying whether it
  shows a QR code.
- Internet Connection: joining a phone's hotspot from the Wi-Fi menu at the
  top right while the station is open, and whether the station's windows
  leave that corner in sight; then `git pull` and `install-offline.sh
  --build` over it. `install-offline.sh` ran on the station on 2026-12-08
  on its Wi-Fi (this file's banner), and nothing came in to pull. That the
  station keeps running on its cables while joined follows from its wired
  connection being never-default (`control-panel.md` s11, the `nmcli`
  lines), not from a test; the 14 drops are `control-panel.md` s21, "On
  the way (2026-12-04)".
- Internet Connection, Updating the Station's Code (manual `38f2a7b`, the
  user: "include how to update code from phone hotspot"): `git pull
  --ff-only` in `~/arm_ws`, then `scripts/install_sync.py` by hand after
  sourcing ROS, then the station; and Going Back, `git reset --hard` to
  the commit its `Before:` line printed. Rehearsed on a scratch clone of
  this repo on the dev laptop the same day: the `Before:` and `Now:`
  lines, `Already up to date.`, `HEAD is now at`, `fatal: Not possible to
  fast-forward, aborting.` after a local commit, and `error: Your local
  changes to the following files would be overwritten by merge:` after a
  local edit, as the page's table has them. Never run on the station
  computer, and `install_sync.py` not run from a teacher's terminal
  there. It updates the station computer only: how a teacher updates the
  camera computer's or the control panel computer's code, with no
  internet on either, is not written.
- GitHub Access, Signing In and Opening the Organization: GitHub's
  **Sign in** is from its help pages; the emailed code for an account
  without two-factor is from GitHub's "verify a new device via email",
  not seen.

### Student Handouts (2026-12-09)

Three short pages for elementary students (manual `48af1ff`): Startup
Checklist, Screens and Missions, Flying the Arm. The user, the same day:
"we should make short and simple ones. maybe also a simple startup
sequence that tells them what switches to flip to turn things on and
when", and the hands-in-the-box rule dropped, "they wont have access
anyway". Written from the station's code: `panel/startup.py`,
`panel.yaml` (`flipped: [switch_6]`, so switch 6 on flies the arm and
light J goes out), `student_logs.yaml`'s titles, and `BANNER_TEXT` in
`ui/screen_pointer.py`. Nobody has followed them with students, or on
the panel. The section's front page says they are untried.

- **Startup Checklist, once from everything off**: switches 1 to 6, then
  GO HOME, and each step's "wait until" seen: STANDBY, then PLEASE WAIT
  (`control-panel.md` s20: "Never seen on the monitors"), CAMERA FEED
  OFF going from the cameras window, the enclosure's lights coming on,
  REAL ARM ON, the SCREEN MODE banner going.
- **The lights beside switches 2-6 in daily use.** Each step says its
  light "stays on". They light only once the panel's Pi runs its sender
  with `--outputs` (`control-panel.md` s22), and `station-roadmap.md`
  still has "Each switch and light tried on the panel" open. Dark lights
  leave the screen signs in each step true and the light lines not.
- **Which way is on for switches 2-6.** Only switch 1 has OFF and ON
  printed on the panel. If students cannot tell, a photo of one switch
  each way.
- **"This can take a few minutes"** for switch 5 is the arm's own start,
  about two minutes from the station's opening (Daily Startup), not timed
  from switch 5.
- **Read each page with a student**, and change any word they trip on.
- **Flying the Arm**: every row tried on the panel. BIG MOVE and SMALL
  MOVE are still to be decided (below, the user's answers); the page
  gives them as the Control Panel page does.
- **Printing**: 2, 2 and 3 letter pages from headless Chrome on the WSL
  dev machine (`BensAcer`), 2026-12-09, with the print layout
  `extra.css` gives pages titled `{ .handout }`. Not printed from the
  station's Firefox.

### Follow a page once

Asked which of the rest should go the same way, the user said of these
three: "make a note of these and remove from manual" (manual commit
`7f84e79`). The pages' screenshot and photo items stay in the manual.

- **Adding Part Files**, Using a Web Browser (not yet followed by
  anyone): follow the steps once, start to finish, and fix anything
  that differs.
- **Printing a Tag** (nobody had followed it on the real station):
  follow it once, start to finish, and fix anything that differs.
- **Software**: set up a spare computer from scratch with its Fresh
  Computer Setup steps, and correct anything that differs.

### New, from the same day's answers: not tried

- **Switch 1 after surge protector A has been off.** The user recommends,
  as an optional last step of the day, switching surge protector A off
  and pressing the emergency stop, and the reverse in the morning (the
  manual's Daily Shutdown and Daily Startup, "Power Off at the Wall" and
  "Power On at the Wall"). A off takes the OptiPlex's standby power, which
  Wake-on-LAN needs. Whether it wakes after its power was cut, not only
  after a shutdown, is still the open check in `control-panel.md` s10
  ("The key switch") and s11 ("The panel's cable"): some PCs wake only
  after a clean shutdown. The manual says to press the computer's own
  button if switch 1 does not start it.

### The user's answers that changed the manual (2026-12-08)

- Getting Help: an email address and a text number, now on the public
  site.
- The PIN: teachers ask the team for it and write it down; it is never
  on the site. A lost PIN is cleared with `rm ~/.config/arm_station/pin`
  (`pin.py`: with no file, `pin_dialog.require` asks to choose one).
- A standing arm that cannot be rested: shut down anyway, FORCE SHUT
  DOWN if asked, and catch the arm. "not best for arm, but we've done it
  before and will likely be fine. there is also time after force shutdown
  to walk to arm and catch before falls."
- Classes can go on without the gripper (Floppy Arm: TOOL Nothing).
- Part files: teachers without a GitHub account keep them.
- No suggested mission order: Mission Guides groups them by kind.
- The organization's own account (2026-12-09, manual `babbbda`): "it is
  technically an owner and a new account does not need to be created for
  it", so whoever looks after the exhibit uses it, and personal accounts
  are for more people. And the user's address, the one Getting Help
  gives, "so they can email me if they want access to orbital reach
  email": the one place GitHub Access sends a reader to a person.
- BIG MOVE and SMALL MOVE: to be decided later; the manual's check stays.
- The code repository's address is on the Software page.
