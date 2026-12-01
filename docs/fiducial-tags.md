# Printed tags

> STATUS: MIXED. **EMPIRICAL** (2026-10-20, the OptiPlex): everything in
> section 4 and the rehearsal in section 5, measured on synthetic pictures
> and on a private ROS domain with a synthetic camera. **EMPIRICAL**
> (2026-10-29, the real overhead camera): the size test in section 9, one
> hand-held run in a dim room, with no calibration, so tags read but are not
> yet located. **EMPIRICAL** (2026-10-29): the overhead and arm cameras'
> calibrations (section 10), and the camera tiles' outlines, the card window and
> teachers' objects (section 11), tested offscreen and on one real overhead
> picture with tags pasted in; the outlines seen by the operator on the
> station with the real cube, the card window and OBJECTS AND TAGS not yet.
> **FORWARD-LOOKING INTENT**: the arm camera's mount on the flange, and
> assisted mode (sections 6 and 9); and the fixed cameras' anchor tags
> (section 12, 2026-11-12), of which only the printed sheets were checked,
> read back from their PDFs.

*D-042, started 2026-10-20.*

Small black-and-white squares, AprilTags of the 36h11 family, printed and
stuck on things in the enclosure. A camera that sees one knows **which tag**
it is and, once that camera is calibrated, **where it is and which way it
faces**. Two uses are planned:

- **scan-to-learn**: a student flies the arm until its camera sees a tag,
  and the station shows a card about the thing it is on
- **assisted mode**: the overhead camera locates a tagged part and a drop
  zone, the arm plans the path, and a child only holds forward or back

## The short version

| | |
|---|---|
| Print the size test | `ros2 run arm_vision make_tag_sheet` writes `tag_sheet.pdf` here; `--out`, `--paper a4`, `--ids 500 505` |
| Run the detector | `ros2 launch arm_vision tags.launch.xml camera:=overhead` on the station host, camera publishing |
| See what it sees | `ros2 run rqt_image_view rqt_image_view /cameras/overhead/tags/image` |
| What it publishes | `/cameras/<id>/tags`, `arm_interfaces/TagDetections`, one per picture looked at, empty when none are in view |
| What each tag is | `src/arm_vision/config/tags.yaml`: number, name, printed size, role. The only place a size is written |
| Smallest tag that reads | **40 px across** through blur 1.5 and JPEG 80, synthetic (s4). Real camera: section 3 measures it |
| Smallest tag that locates | **70-100 px**: at 72 px 3 tilts in 103 came out wrong (all flagged), at 100 px none; at 30 px the position can be 4% of the distance out (s4) |
| Started by the station | **yes, since D-052**: `run_station.sh`, one per real camera (`wrist`, `overhead`, and since 2026-11-05 the four corners `front_left`, `front_right`, `back_left`, `back_right`, which replaced `side_left`), each logging to `/tmp/arm_station_tags_<id>.log` |
| On the camera tiles | yellow outline: seen; green: big enough and still, tap it to scan; a dashed one was missed, for up to a second; a scan opens the object's card in its own window (s11) |
| Make a new tagged thing | mission list, OPTIONS, Objects and tags... (PIN): NEW OBJECT, fill it in, SAVE TAG AS... (to a USB stick: the station host has no printer), print it elsewhere at 100%, measure the 100 mm bar, type it in, SAVE (s11) |

## 1. Why tags, and why these

**AprilTag 36h11, not QR codes.** A QR code carries its data in the pattern,
which only helps when something without our table (a phone) has to read it.
The station has the table. A 36h11 tag is 8 cells across, black border
included, against 21 for the smallest QR code, so the same printed size
reads from further off and through more blur, and its four corners give a
pose. 587 numbers.

**OpenCV, not `apriltag_ros`.** OpenCV 4.6 is already on the station host
with the 36h11 family in `cv2.aruco`, and Python is preferred here. Its API
is the older one: `detectMarkers` and `DetectorParameters_create`, no
`ArucoDetector` class (that is 4.7). What would overturn this is in D-042.

**One node per camera, in `arm_vision`.** It knows nothing about missions or
what a tag is on, so a camera, the GUI and assisted mode can each change
without the others.

## 2. The pieces

```
config/tags.yaml ──> make_tag_sheet ──> tag_sheet.pdf ──> printer ──> objects
       │
       └──> tag_detector <── /cameras/<id>/image_raw[/compressed] + camera_info
                 │
                 ├──> /cameras/<id>/tags        arm_interfaces/TagDetections
                 └──> /cameras/<id>/tags/image  outlines, only while watched
```

- **`arm_vision/tags.py`**: the catalog, finding tags, placing them, and
  drawing outlines. No ROS, so all of it is tested on plain arrays.
- **`arm_vision/tag_detector.py`**: the node. Takes the camera's transport
  from `cameras.yaml` the way the station's registry does, looks at no more
  than `max_rate_hz` pictures a second (10), and logs a size-test report
  every `report_period_s` (5 s).
- **`arm_vision/tag_sheet.py`**: `make_tag_sheet`, a vector PDF written by
  hand: each black cell a filled rectangle, so the sizes are exact at any
  printer resolution, and Helvetica, which every PDF reader has built in.
- **`arm_interfaces/msg/TagDetection(s).msg`**: what a tag is in a picture.
  Corners in printed order (top-left, top-right, bottom-right, bottom-left
  of the tag as printed), its size in pixels, and, with a calibration, its
  pose in the camera's optical frame with `reproj_px` and `ambiguity`.

**A pose needs two things the node does not invent**: a camera_info with a
real K (zeros mean uncalibrated, and the node then numbers and outlines but
does not locate; it says so once in its log), and the tag's printed size
from `tags.yaml` (a tag not listed is numbered, never located). Since
2026-10-29 the overhead and arm cameras are calibrated at 1600x1200
(section 10), and `cameras.launch.py` finds each one's file; `side_left` was
not, and passed an empty `camera_info_url`. The four corner cameras that
replaced it (2026-11-05) are not either: they run at 1920x1080, and their
files would be `<id>_1920x1080.yaml`.

## 3. The size test: what to do with the sheet

The question it answers: how big must a tag be for the **real** overhead
camera to read it from where it is? Section 4's numbers are synthetic.

1. `ros2 run arm_vision make_tag_sheet --out ~/tag_sheet.pdf`, and print it
   **at 100% / "Actual size"**. Measure the bar at the bottom: it must be
   100 mm. If it is not, the printer scaled the page; reprint, do not
   measure around it.
2. Lay the sheet flat on the enclosure floor where parts will sit, tags up.
   Tags 500 to 505 are 15, 20, 25, 30, 40 and 60 mm.
3. Turn the cameras on (RESTART CAMERAS, or `scripts/pi_wake.sh`), then on
   the station host:

   ```bash
   ros2 launch arm_vision tags.launch.xml camera:=overhead
   ```

4. Every 5 s it logs a line like this one, from the rehearsal (s5):

   ```
   1600x1200, 5.7 pictures/s, 9 ms each. | #500 15 mm: 0% | #501 20 mm: 0% | #502 25 mm: 0% | #503 30 mm: 100%, 72 px | #504 40 mm: 0% | #505 60 mm: 100%, 78 px
   ```

   The percentage is how many of the pictures looked at found that tag; the
   pixels are how big it was. **Write down the smallest size that stays at
   100%**, and the pixels the 60 mm tag has: from that, any size's pixels at
   that spot follow by proportion.
5. Repeat at the far corner of the work area, and with the enclosure lights
   (D-030) on whatever scene the missions use. Coloured light on black and
   white is untested.

Nothing in this moves the arm. If no line appears but `no pictures for 5 s -
is the camera publishing?`, the camera is not; the station's cameras window
shows the same as STANDBY.

## 4. What was measured, on synthetic pictures

All 2026-10-20 on the OptiPlex, with `test/conftest.py`'s pictures: a tag
drawn flat and warped to exactly where a camera with fx = fy = 1200 (a
1600x1200 picture) would see it. So these are the arithmetic's limits, not a
lens's. Each is held by a test in `src/arm_vision/test`.

**Smallest tag that reads** (JPEG 80, 12 random spins and places each):

| Blur (Gaussian sigma, px) | Every tag read at | Partly |
|---|---|---|
| 0 | 20 px | 16 px: 5 of 12 |
| 1.0 | 32 px | 28 px: 10 of 12 |
| 1.5 | 40 px | 32 px: 0 of 12 |

JPEG at quality 80 changed nothing measurable. **40 px is the planning
number for reading a tag's number.** A real camera's blur is unknown until
section 3 is done.

**Placing a tag**: two poses fit a small square seen nearly face on, tilted
either way, and a fraction of a pixel of corner noise picks between them.
Blur 0.8, JPEG 85, tilts 0-35 degrees, random places, about 100 tags a row:

| Across | Tilt more than 5 degrees wrong | Worst position error, share of the distance |
|---|---|---|
| 30 px | 44 of 91 | 4.1% |
| 50 px | 7 of 104 | 1.3% |
| 72 px | 3 of 103 | 0.8% |
| 100 px | 0 of 89 | 0.6% |

**`ambiguity` flags the wrong tilts**: the best pose's corner error over that
of the best other candidate. Above 0.3 it flagged 51 of those 54 wrong tilts,
and 91 of 333 right ones. When it is high, take the tilt from what the tag
lies on (a table is flat) and keep the tag's position and its turn in its own
plane, which hold up better.

**Timing**: finding and placing two tags in a 1600x1200 picture, 6.9 ms;
placing alone about 0.3 ms a tag. Corner refinement SUBPIX, 6.9 ms a picture
against 7.1 for none and 20.7 for OpenCV's AprilTag refinement.

**The printed sheet reads back exactly**: rendered from the PDF at 300 dpi by
`pdftoppm`, every tag was found within 0.2 px of its listed size (0.02 mm),
and the check bar measures 100 mm. `test_tag_sheet.py` does this each run.

## 5. The rehearsal

2026-10-20, the OptiPlex, ROS domain 87 with
`ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST` and the Fast DDS profile unset
(CLAUDE.md's trap table). A script published a synthetic `sim_overhead`
picture, raw `rgb8` 1600x1200 with a calibration, at 10 Hz: tag 503 face on
at (-0.10, 0, 0.5) m, tag 505 tilted 40 degrees at (0.15, 0.05, 0.8) m. The
installed `tag_detector` ran against it:

- `ros2 topic echo --once /cameras/sim_overhead/tags`: 503 at
  (-0.1003, 0.0000, 0.5014) face on, ambiguity 3e-5; 505 at (0.1505,
  0.0500, 0.8021) tilted 40.2 degrees, ambiguity 0.027
- `/cameras/sim_overhead/tags/image` published `rgb8` once something
  subscribed
- the log line in section 3, 9 ms a picture; 16-17 ms while `ros2 topic
  echo` was also taking the 5.8 MB outlined pictures on the same machine

The first run of it is the third trap in section 7.

## 6. What comes next (not built)

**The size test on the real overhead camera** (section 3). Everything below
waits on its numbers.

**Scan-to-learn:** (written 2026-10-20. **Superseded by section 11** for the
wrist camera, which is real since 2026-10-29, the object catalog, which is
OBJECTS AND TAGS, the card, which is a window of its own, and the deliberate
scan, which is a tap on a green box. The mission step is still to do.)
- the real wrist camera, which does not exist yet: `wrist` in
  `cameras.yaml` is still `source: sim` because its bracket is not printed.
  Until then, on the screen arm with `sim_wrist` and tags on the sim's
  blocks
- an object catalog for the cards: a picture and a few sentences per tag,
  teacher content, so under `$ARM_STATION_DATA` with the missions, not
  under `install/`
- the card in the mission pane, where pictures and text already are and
  LISTEN can read it aloud, with a flash on the camera tile at the moment
  of the scan; a mission step that completes when a given tag is scanned
- a deliberate scan: the tag held inside a crosshair for about half a
  second, so waving the camera does not "discover" everything

**Assisted mode** (`/joy` buttons 3, 4 and 5 are reserved for it,
`station-contracts.md` s2):
- calibrate the overhead camera (intrinsics) and point its
  `camera_info_url` at the result; an `anchor` tag at a measured spot so the
  camera finds its own place relative to `base_link` each start
- an object-poses topic that Gazebo's truth can feed first (D-038's scenes
  know where every block is) and the tags later, so the planner never knows
  which
- how far off the jaws a located part really is: unmeasured, and the
  joints already fall about 1 degree short (`mycobot-hardware.md`). The
  magnet (D-037) forgives a few mm better than the gripper

## 7. Traps

**One cell of white is not enough.** The first sheet drew each tag with one
cell of white and a grey cut line around it, and not one of its six tags was
found in its own 300 dpi rendering. The same tag cut out and laid on
something dark fails the same way. OpenCV drops one of two candidate squares
closer together than `minMarkerDistanceRate` (0.05 of the perimeter), and
the one it drops is the tag: with that loosened to 0.02 the same one-cell
picture reads (measured), at 0 it reads four times over. 1.5 cells read
both ways in a synthetic test; the sheet draws 2 and the detector keeps
OpenCV's default. Symptom, for grepping:

```
make_tag_sheet's PDF looks right, but tag_detector finds no tags in it
```

**OpenCV 4.6's IPPE_SQUARE fails on a perfect square.** A tag exactly face
on projects to an exact square, and on those corners `solvePnPGeneric` with
`SOLVEPNP_IPPE_SQUARE` gave no turn at all with a 51 px error, or a confident
pose 22 degrees tilted. Wrong 94 times in 100 exact squares, 42 in 100 with
a millionth of a pixel of noise, none with a thousandth; the iterative
solver, none. A real camera's corners are far noisier, so this mostly
threatens drawn pictures (the next trap), but `tags.locate` scores both and
keeps the better (`test_an_exactly_face_on_square_is_placed_right`).
Symptom:

```
a face-on tag is placed 22 degrees tilted with its position right to 1 mm and ambiguity near 0
```

**A synthetic picture half a pixel off made that case.** The test pictures
first warped the tag's black square from pixel 40 to 200 rather than 39.5
to 199.5 (pixel centres are whole numbers). Every "true" corner was then a
quarter pixel off, and a face-on tag's detected corners an exact square,
which is what the rehearsal's 22-degree tag was. Fixed in `conftest.py`,
but first it was misread as the two-pose ambiguity, and a draft docstring
said so.

**Facing the camera is half a turn about x.** A tag's +z points out of its
face, the camera's +z out of the lens, so a tag the camera sees face on has
its +z pointing back at the lens. With no turn the camera sees the back of
the tag, mirrored, and finds nothing. The first synthetic test found no tags
at any size for this reason.

**A negative control that breaks its own fixture.** Reordering
`tags.tag_points` in a copy failed 21 tests, because the test pictures were
built with it too: caught, but not by the tests about it. `conftest.py` now
writes the corners out for itself.

**Two objects with one name, and a tag that "changed".** 2026-11-10, the
operator's report, in their words:

```
when i edited an existing tag to add sound, it changed teh tag code! so now the tag i printed out no longer works!
```

The printed tag was #501, `tags.yaml`'s "test cube", which OBJECTS AND
TAGS did not list. The editor held a different object also named "test
cube", on tag 2, made 2026-10-30 and never printed, and the sound went on
that. No edit can change a number: the folder is named by the tag
(`objects/store.py`), and a session's printout of its `object.json` on
2026-11-06 already said tag 2. Read the number the tile or `tag_detector`'s log gives before
believing a tag changed.

**Held close to the wrist camera, a tag is too blurred to find.** The same
day:

```
the wrist camera shows the tag, big and blurred, and tag_detector finds nothing
```

#501 held about 7 cm from the wrist lens (ESTIMATED: 370 px across, against
52 px at 484 mm) was found in 0 of 40 frames, though its cells, read off
one of those pictures at each cell's centre, matched #501 with no error. It had been
found at 48 cm. The wrist camera's `focus_absolute` read 208 that day
(`camera-pipeline.md` recorded 1 when it was installed); nothing in this
repo sets it, and what did, and which distance each setting is sharp at,
is not known.

## 8. Where it stands, 2026-10-28

Written after a planning talk, NOT after any measurement: everything below
marked ESTIMATED is general computer-vision knowledge, not run in this repo.

**Decision: tags first.** The next step is the size test (section 3) on the
real overhead camera. Nothing else waits on a different answer.

To pick it up on the station host (the OptiPlex), which has the camera:

```bash
cd ~/arm_ws && git pull
colcon build --packages-up-to arm_vision      # not built on the WSL machine
source install/setup.bash
ros2 run arm_vision make_tag_sheet --out ~/tag_sheet.pdf   # print at 100%, bar = 100 mm
ros2 launch arm_vision tags.launch.xml camera:=overhead     # cameras on first
```

Run `git status` before building: `colcon build` installs whatever is in
`src/`, other sessions' uncommitted files included.

**Lighting is the open risk.** ESTIMATED, not measured: the detector works on
grayscale with a local threshold, so slow lighting changes matter little and
what matters is the contrast between the black and white cells. Saturated
blue or red enclosure light (D-030) darkens the white in grayscale and could
cut that contrast; glossy paper can glare; the arm's shadow and the camera's
auto-exposure can both swing it. Section 3 step 5 is the test: repeat the
size test under each scene the missions use. If it fails, things to try, none
tried yet: lock the camera's exposure, detect on the brightest of R, G and B
rather than plain grayscale, equalise contrast first, print on matte stock.

**A tag gives the tag's pose, not the object's.** Each object needs a fixed,
measured offset from its tag to its own origin (and grasp point). A tag
centred on a block's top face makes that trivial; an odd shape needs its CAD
or a ruler. `tags.yaml` has only the size-test tags (role `test`); object
tags (role `object`) are not added yet.

**Alternatives talked through, not built** (ESTIMATED costs):

| Option | For | Against |
|---|---|---|
| Colour-blob marker | no new library, about a day | thresholds shift under the coloured lights; no distance without a calibrated camera and a known floor; few distinct colours; a single square leaves yaw ambiguous by 90 degrees |
| White-on-black (inverted) tag | looks less like a tag | OpenCV's `detectInvertedMarker` exists but is not tried here; needs a dark margin as the normal tag needs a white one (section 7's first trap should apply); needs its own size test |
| Trained object detector | no marker on the object; a few hundred photos per object, taken under every light scene, with brightness and colour jitter, is the lighting answer | gives a box, not a pose: still needs calibration, a known floor and a size table; orientation is harder; labelling and training about one to two days; frame rate on the OptiPlex unknown; the popular ultralytics package is AGPL |

The tag stays the first choice unless the size test says the readable size is
too large to look acceptable (a rough rule from the talk: 25-30 mm is cheap,
60 mm is not). Then revisit the table.

## 9. The size test on the real camera, 2026-10-29

**EMPIRICAL, one run.** The overhead Arducam held by hand above the sheet in a
dim room (the operator's, not the enclosure), at 1600x1200 MJPEG, 8.8
pictures/s through `tag_detector`. No calibration. **The printer scaled the
sheet to 94.92%** (bar 94.92 mm, and it could not be told not to), so every
tag is 94.92% of its label; the sizes below are the real ones. Distances are
the operator's "about 3 ft, 2, 1"; by the 60 mm tag's pixels the last two
were nearer 1.7 and 0.8 ft (pixels go as one over distance), so treat them
as rough.

| Real size (label) | ~3 ft | ~2 ft | ~1 ft |
|---|---|---|---|
| 14.2 mm (15) | 0% | 68%, 36 px | 91%, 70 px |
| 19.0 mm (20) | 55%, 27 px | 98%, 48 px | 98%, 95 px |
| 23.7 mm (25) | 77%, 34 px | 98%, 59 px | 100%, 123 px |
| 28.5 mm (30) | 86%, 42 px | 98%, 71 px | 100%, 154 px |
| 38.0 mm (40) | 95%, 56 px | 100%, 99 px | 100%, 198 px |
| 57.0 mm (60) | 100%, 85 px | 100%, 149 px | 98%, 315 px |

The same test at 640x480, at about 3 ft, had **no tag** at 100% in the dim
room, and the 15 mm one near 0%; with a phone torch on it the 15 mm one was
still low (operator's report; no lines kept). That is what
moved the cameras to 1600x1200 (`camera-pi-runbook.md`, the size in
`ros.env`).

What it says:

- **Reliable reading starts at about 45-50 px across**, in this light. Below
  that it falls off: 42 px read 86%, 27 px 55%. Section 4's synthetic 40 px
  was close.
- **Moving costs about a third.** In the two 5 s reports taken while the
  camera moved between heights, even the 60 mm tag at 150 px read 73-77%.
  Motion blur is the likely cause, not separated from the lighting; the
  gscam pipeline sets no exposure, so the camera's own auto-exposure chose
  it. A scan has to be taken with the camera still.
- **A low percentage is not useless.** At 55%, 9 pictures a second still see
  the tag about five times a second, with its number. Far cameras can find
  and name tags; it is the pose that needs pixels (70-100 px, section 4).
- **Lighting is still untested**: the enclosure's coloured scenes (section
  8) are the next run of this table.

### The plan this led to (operator, 2026-10-29). INTENT; steps 3 and 4 built the same day (s11, D-052)

1. The fixed cameras find tags and their numbers, roughly.
2. The arm takes its own camera close to each, **stops**, and reads the pose
   from close up, where every size here is 70 px or more.
3. The camera tiles outline each tag they see: yellow while too far or
   moving, green when it can be scanned. Each green box is its own button,
   labelled with its name, so several in view each get one.
4. A scan opens that object's card.

Needed first: **each camera's calibration** (intrinsics, at 1600x1200, the
size it will be used at), and for the arm camera, **where it sits on the
flange**. As the operator measured it, 2026-10-29:

- the top of the camera bump is 3.3 + 7.75 + 4.55 = 15.6 mm out from the
  flange face; the lens's optical centre is a few mm behind that
- the camera's centre is 38.89 mm from the flange's centre, on the same side
  as the simulated camera's (`arducam_wrist.yaml`, camera_xyz +y, under
  mount_yaw pi)
- it looks straight out along the flange axis ("as straight as I could get
  it"), unlike the simulated bracket, which tilts toward a point 0.3 m out
- it is mounted upside down, its cable forcing it: a half turn about the
  lens axis, which the camera tile's flip button (a 180 degree rotation, not
  a mirror) undoes on screen. The detector reads the unflipped picture, so
  the half turn belongs in the mount's frame, not in the image

These are hand measurements, and a tag placed at a known spot and looked at
from several arm poses is what checks them.

**In the description since 2026-10-29**, as `wrist_camera:=arducam_flange`
(`config/camera_mounts/arducam_flange.yaml`, `urdf/camera_mounts/arducam_flange_macro.xacro`),
which `scripts/arm_stack.sh` passes for every tool (`ARM_WRIST_CAMERA=none`
in ros.env leaves it out). Two links off link6, `wrist_camera_link` and
`wrist_optical_frame`, and nothing else moved: the operator settled the
two open questions ("camera sits as shown in the sim mount, just the camera
view itself is upside down ... the top of its picture is technically closer
to the claw"). So: 225 deg round link6 from +y, where the twin's camera sits
with the flexible gripper on; 38.89 mm from the axis; the lens 15.6 mm out
from the flange face, as the operator gave it; looking straight along
link6 +z; image up toward the claw. Read back from TF on the station's own
mock stack (private domain): link6 to `wrist_optical_frame` at
(27.5, -27.5, 17.3) mm. `arm_teleop/test/test_flange_camera.py` (13 tests,
four mutations of a copied install each caught) and
`arm_bringup/test/test_wrist_camera_launch.py` hold it.

**Superseded 2026-11-28 by the operator's CAD** (`docs/arm-end.md`): the
camera is on their printed plate, and the description now places it where
that design does, 39.08 mm from the axis at 225.2 deg and its lens top
**27.54 mm** out from the flange face, 12 mm further than the 15.6 given
above. The operator chose the CAD's ("i never actually measured that before
i think"); the camera's frames, and every tag pose computed through them,
follow `arducam_flange.yaml`'s `lens_out`. The plate also puts a gripper 4.78 mm
further out, so `wrist_camera` no longer moves nothing else.

**Found on the way, and handled: the frame would have changed the stick.**
`cartesian_teleop` steers HEAD by its `camera_frame` parameter,
`wrist_optical_frame` by default, whenever the description has that frame;
without it, by a pretend camera on the gripper, which is what the station's
stick directions were set against (2026-10-20). The first live run with the
new frame logged

```
[cartesian_teleop]: HEAD moves follow the wrist_optical_frame picture: right on the stick is right in that image
```

which with an upside-down picture would have reversed the stick. So
`robot.launch.xml` passes `camera_frame` empty when `wrist_camera` is
fitted, and the run then logged "HEAD moves follow the gripper, as a camera
fixed to it would see them: camera_frame is empty". Steering by the real
camera's picture is a choice for later, not a side effect.

**The test cube**: a 3D-printed 30 mm cube carrying #501, the sheet's "20 mm"
tag cut out with its white margin. Its black square measured 18.71 mm, and
`tags.yaml` says so (role `object`, "test cube"). With its two cells of
white each side it is 28.1 mm across, inside the 30 mm face. 20 mm is the
largest tag that fits a 30 mm face with that margin (8 cells plus 2 each
side is 12 cells; 30 / 12 x 8 = 20).

**Since 2026-11-10 #501 can have an object too** (`objects/model.py`,
`STATION_OBJECT_TAGS`): a card, a name and a sound, without reprinting the
paper. Its size and box stay `tags.yaml`'s (`tags.with_objects`), and
OBJECTS AND TAGS will not print it again. The station's own copy was made
that day with the operator's `space 2.mp3` as its sound, printed 20 mm with
a 93.55 mm bar so the editor shows the same 18.71 mm.

## 10. The overhead camera's calibration, 2026-10-29

**EMPIRICAL.** In `src/arm_description/config/cameras/calibration/overhead_1600x1200.yaml`.
`cameras.launch.py` gives each camera `<id>_<width>x<height>.yaml` from that
folder as its `camera_info_url` when one exists for the size it runs at, and
none otherwise, so a camera switched to another size goes back to K = zeros
(tags numbered, not placed) rather than a wrong lens. A `camera_info_url` given
on the command line still overrides it for every camera.

How it was made, on the OptiPlex, with the overhead camera hand-held:

```bash
sudo apt install ros-jazzy-camera-calibration        # was not installed
ros2 run image_transport republish --ros-args -p in_transport:=compressed -p out_transport:=raw -r in/compressed:=/cameras/overhead/image_raw/compressed -r out:=/calib/overhead/image
ros2 run camera_calibration cameracalibrator --size 8x6 --square 0.01675 --no-service-check --ros-args -r image:=/calib/overhead/image -p camera:=/cameras/overhead
```

The board was a 7 x 9 checkerboard (8 x 6 inner corners) shown full screen on
a laptop, its squares measured with a ruler at 16.75 mm. The square size does
not enter the lens numbers (K and D are in pixels). SAVE writes
`/tmp/calibrationdata.tar.gz`: every capture as a PNG, and the tool's `ost.yaml`.

| | Run 1 | Run 2 (used) |
|---|---|---|
| Captures | 57 | 57 found of 58 |
| Board reached | x 441-1232, y 310-897 | x 47-1525, y 70-1092 |
| Distance, tilt | 17-35 cm, up to 29 deg (median 8) | 19-89 cm, up to 49 deg (median 18) |
| RMS, all captures (refitted with OpenCV) | 2.08 px | 2.28 px |
| fx | 1353-1395, moving with which captures are kept | 1322.3 from the 35 sharp captures |

**Run 1 was not used**: with the board always close, focal length and
distance trade off against each other, and fx moved 3% depending on which
captures were kept. **Run 2's high RMS was motion blur**: the tool grabs
frames on its own, mid-move too (its worst capture, at 6.8 px, is smeared
sideways), and blurrier captures had more error (correlation -0.45 against
image sharpness). So the file is OpenCV's refit of the **35 captures within
1 px**: RMS 0.51 px, coverage kept (corners x 54-1478, y 70-1090; 19-88 cm;
up to 49 deg). Refitted on 20 resamplings of those 35: **fx 1323.0 +/- 5.9
px (0.45%)**, cx +/- 4.4, cy +/- 3.0. fx 1322 at 1600 px wide is a 62.3
degree horizontal view; the simulated camera assumes 62.2.

**Checked against a tape measure, by eye**: the operator put the cube's tag
under the camera, compared the detector's "mm from the lens" with a
measurement, and judged it "pretty accurate" (2026-10-29). No numbers were
written down, so the error is still unmeasured; for assisted mode it wants a
recorded test at several distances and across the picture.

To redo it better: **stop and hold at each pose** (it is the blur, not the
coverage, that cost run 2 its captures), and keep run 2's spread.

Two snags on the way, for whoever does the arm camera next:

- **`ros2 run` does not take its child with it.** `ros2 run` starts the tool
  as a child process; SIGTERM to the `ros2 run` PID ended it and left the
  calibrator running, so the next start showed two camera windows. Stop the
  child's PID (`ps --ppid <ros2 run pid>`), as for `ros2 launch` (CLAUDE.md
  traps table).
- **The tool wants raw images**; the cameras publish only JPEG, hence the
  `republish` above. That decode runs on the OptiPlex, which D-016 allows; it
  is the Pi that must not decode.

### The arm camera, the same evening

In `wrist_1600x1200.yaml`, beside the overhead camera's. The same recipe
with `wrist` for `overhead`, the laptop's board held in front of the camera
on the arm, the arm not moved; the laptop's squares were 15.36 mm this time.

| | All 39 boards (40 captures) | The 36 within 1 px (used) |
|---|---|---|
| RMS (OpenCV refit) | 0.89 px | **0.42 px** |
| fx, fy | 1338.0, 1338.9 | **1337.1, 1338.2**; 20 resamplings: fx +/- 8.1 px (0.6%) |
| cx, cy | 823.9, 643.1 | 816.9, 635.9 (+/- 3.2, +/- 1.8) |
| Board | 16-71 cm, tilted up to 57 deg (median 12) | the same |
| Corners reached | x 137-1539, y 22-1127 | the same |

The three left out were at 4.35, 2.04 and 1.22 px. Their error did not follow
sharpness this time (correlation -0.11), so they were not clearly blur. The
tool's own answer, fx 1355, included them. The left edge, from x 137, was
reached less than the rest, which weighs on the distortion out there most.
61.8 degrees across; the simulated camera assumes 62.2. **Not yet checked
against a known distance**, and its mount on the flange is still not in the
description, so its distances are from the lens, not from the arm.

Two snags, both known:

- **The calibrator died at once** when started from the assistant's VS Code
  shell with only two snap variables unset:

  ```
  (python3:159927): GLib-GIO-ERROR **: 18:59:34.164: Settings schema 'org.gnome.settings-daemon.plugins.xsettings' does not contain a key named 'antialiasing'
  ```

  It is the snap trap (`station-gui-testing.md` s4): `GSETTINGS_SCHEMA_DIR`
  points at the snap's own schemas. Started through `env -i`, as that
  section says for anything with a window, it ran.
- **Its window was very laggy with the station running**: load average 36
  on the OptiPlex's 6 cores, from the station decoding three cameras, two
  tag detectors, a peer session's test twin and a crash report, besides the
  5.8 MB raw pictures the calibrator takes. The operator: calibrate with the
  station off next time.

## 11. On the camera tiles (D-052), 2026-10-29

The operator's plan, step 3 (section 9), built. **What a student sees:** a
tag in a camera's picture gets an outline on that camera's tile, with its
name above it, and its distance from the lens from a calibrated camera
("Test cube  23 cm"). **Yellow** until it has been seen **3 times in
roughly one spot**, then **green**, with "TAP TO SCAN" (roughly one spot:
moving under a quarter of its own size per half second, sighting to
sighting, or under a tenth between two, for a hand's tremor). Any size: the
first rule also wanted 70 px across, and the operator asked for "detected
in roughly one spot for a couple of times" instead. A tag the detector misses stays on
screen for a second, **dashed**, where it was last seen, and keeps its
green. Tapping the green box opens the object's card in a window of its
own over the cameras: its name, what kind of thing it is, its picture, the
facts a teacher wrote, and "Found by the Overhead camera, 23 cm away" (the
distance only from a calibrated camera); LISTEN reads it aloud, CLOSE shuts
it. A tag nobody has written about gets a card saying so. A tap on a
thumbnail's tag brings that camera up into the grid first, as any tap on a
thumbnail does.

**Teachers make the objects (OBJECTS AND TAGS).** In the mission list's
OPTIONS, behind the PIN, a window of its own: a list of objects, and a form
for one. NEW OBJECT takes the lowest free tag number from 1 to 499 (500 up
are `tags.yaml`'s; a deleted object's number is not given out again, since
its paper may still be stuck to something). Name, what it is, facts one per
line, a picture, and the size its tag prints at (20, 30, 40 or 60 mm; 20 fits
a 30 mm cube face). SAVE TAG AS... saves the object and its tag's PDF where
the teacher chooses (a USB stick: the station host has no printer, no
internet in the trailer), keeping a copy as `tag.pdf` beside the object:
the same page as the size test, with the 100 mm bar. Printed elsewhere at
100%, the teacher measures the bar and types it in, and the tag's real size is the
drawn size times that over 100 (80-120 mm believed). `tag_detector` reads
each object's `object.json` for `tag` and `size_mm`, and notices a new or
changed one within a report period (5 s), with no restart (checked live,
2026-10-29: 0 objects, then 1, about 10 s after the file was written).
Stored as missions are: `$ARM_STATION_DATA/objects/tag_<NNN>/`, atomic
saves, trash, copyable on a USB stick.

**An object may carry a sound (D-062, 2026-11-06).** OBJECTS AND TAGS takes
a sound file; once any camera has seen the tag it plays faint, louder as
the arm comes near, and in full when the card opens (`sound.md` s9). And a
thing in a mission's simulation scene may carry a tag number: the twin's
views then publish it on their own `/cameras/<sim id>/tags`, so a
SIMULATION tile outlines it, scans it and opens that object's card, as a
real camera's tile does. The Sound Hunt mission hides three, the seed
objects 497-499.

**The manual's printed parts ship as seed objects (2026-12-01).** Tags 496
down to 479, one per part on the teachers' manual's Parts page, each with
its `tag.pdf`, its catalog picture and a few facts from the team's 3D Model
Catalog; four parts have none (`station-roadmap.md`, "The manual's printed
parts as tagged objects"). Copied out once, like Sound Hunt's, so a teacher
edits, reprints or deletes them in OBJECTS AND TAGS as their own.

**Where it lives:** `arm_station/cameras/tags.py` (the view the bridge
hands over, and `ScanJudge`, the yellow-or-green rule), the outlines and
tap in `CameraTile`, `scan()` in `CamerasPanel` (`ui/camera_view.py`), the
card in `ui/object_card.py`, the teachers' window in `ui/objects_editor.py`,
and the objects in `objects/` (model, store, printing, and the library that
names tiles and fills cards). The bridge subscribes to `/cameras/<id>/tags` with
the camera's pictures. `run_station.sh` starts one `tag_detector` per
`usb`/`net` camera in the `cameras` group.

**Why the afterimage (added the same evening):** the operator found the
lock dropping with the cube held in the hand. The station's own detector
log for that session, five seconds a line, had the cube 20-34 cm from the
overhead camera at 70-127 px, big enough, but found in only 29, 48, 64,
77, 79, 84 and 86% of pictures. The first rule forgot a tag after 0.3 s
unseen, and started its half second of stillness again from a tag's
first place, so a slow hand drift turned it yellow too. Most likely motion
blur from a long exposure in a dim room (not measured). Tracking the tag
between detections with optical flow was the other option; not built.

**Why there is no size limit any more:** the first rule wanted 70 px,
where the real overhead camera placed every tag it saw (section 9: 70 to
100 px), so from 3 ft (about 45 px) a tag stayed yellow. The operator asked
instead for a tag "detected in roughly one spot for a couple of times" to
be clickable: a decoded 36h11 number is right at any size. The size still
decides how good the distance is (section 4: at 30 px the position can be
4% out), and the tile shows that distance. `READY_SIGHTINGS` (3) is the
number to change.

**When the tag numbers run out** (1 to 499 are teachers'): NEW OBJECT offers
the number of the object deleted longest ago, saying its old printed tags
would open the new card and should be thrown away; with every number on a
live object, it says to delete one first.

**A 3D model, optional, for assisted mode:** an STL or OBJ exported from a
CAD program (every one exports one or the other; STEP and the programs' own
files need a geometry kernel the station has not got). The editor shows its
size in mm in the units chosen (STL has none; millimetres by default), so a
units mistake shows against the real thing, and refuses anything under 1 mm
or over 600 mm across. It also asks which face of the model's bounding box
the tag is centred on (top +Z, bottom, front -Y, back, left -X, right).
`object.json` keeps `model_file`, `model_units`, `model_size_mm` and
`tag_face`; nothing reads them yet. With them, assisted mode can turn a
located tag into where the object is and how big. `objects/shape.py`.
**Superseded 2026-10-29 (`assisted-mode.md` s10):** the face alone said
where the tag is but not which way it is turned, so the model's heading
was unknown (the operator: "i dont think we actually made a way to say
where the tag exists on the model itself"). The editor now also asks which
way the tag's top points along that face and how far its centre is from
the face's centre; `object.json` adds `tag_up`, `tag_offset_mm` and
`model_centre_mm`, and `arm_vision`'s `tag_objects` reads all of them.

**What it costs:** one detector on the real overhead camera, 1600x1200,
about 8.8 pictures a second, used **29% of one core** of the OptiPlex's 6
(20 s, from `/proc/<pid>/stat`, 2026-10-29). Three cameras, ESTIMATED at
three times that.

**Tested:** `arm_station/test/test_camera_tags.py`, 22 tests, offscreen:
the rule, the message's translation, the names, green and yellow pixels
where the tags are, the outlines turning with a flipped picture, going when
the detector falls silent or the camera to STANDBY, which taps land, and
the card. Negative controls on a copy, after the unbroken copy passed: no
flip, no picture offset in the tap test, no wait for stillness, no
stillness check, no staleness, and scanning an unready tag were each
caught. The offset one at first was not, because the test tile was the
picture's own shape; it is wider now. Then one real overhead picture with
two tags pasted in (110 px and 50 px), the real detector, and the new panel
rendered offscreen: the big one green, the small one yellow, and the card.
**Not yet seen on the station's screen with a real tag.** The arm camera,
which the plan scans with, was calibrated the same evening (section 10);
before that its cards gave no distance.

**A trap re-hit on the way**, the rclpy signal one (CLAUDE.md's table): the
detector, stopped with SIGINT while a picture was in hand, ended its log in

```
rclpy._rclpy_pybind11.RCLError: Failed to publish: publisher's context is invalid, at ./src/rcl/publisher.c:423
```

and exit 1. The station stops its detectors with SIGTERM at every close.
`tag_detector` now takes the signals itself (`SignalHandlerOptions.NO`, as
`panel_driver` does). `test_the_detector_stops_cleanly_while_pictures_arrive`
signals a real one mid-stream; against the old code its SIGTERM case failed
in 6 runs of 7. A race: a pass is likely, not certain, proof.

**Tested (objects):** `arm_station/test/test_objects.py`, 28 tests: the size
from the bar, the store, a printed tag rendered at 300 dpi by `pdftoppm`
and read back by the real detector as its number at 30.0 mm (+/- 0.3), the
editor's buttons, the PIN in OPTIONS, the card and LISTEN. Negative controls
on a copy, each caught: no bar scaling, trashed numbers reused, a size
change keeping its old measurement, the PDF at the wrong size, tiles not
using teachers' names, delete without asking, and the card not stopping
speech when shut.

**Next:** the arm camera's calibration and mount (section 9); a mission step
that completes on a scan.

## 12. Fixed cameras and anchor tags: the plan, 2026-11-12

**FORWARD-LOOKING INTENT**, except the anchor sheets' read-back. Nothing
here has been in front of a camera.

**What the operator wants** (2026-11-12): a camera in each corner of the
enclosure (the Innomakers, `camera-pipeline.md` s7), one overhead (an ELP
USB fisheye, listed as 180 degrees and 1080p, in place of the Arducam
there), and the Arducam on the arm. The fixed cameras are to say roughly
where a tagged thing is, "a general vicinity so that hte arm can know what
rough direction to turn", and to start its sound at once; the arm camera,
close up, says exactly. Where the fixed cameras will hang is known only as
"approximatly overhead and corners", and their mounts sit loosely on rails
and may slide.

**What is already there.** A sound starts when any camera reads a tag's
number (D-062), which needs no calibration. `tag_objects` keeps the more
exact of two sightings, so the arm camera's replaces a far camera's
(`assisted-mode.md` s10). What is missing is each fixed camera's place:
`tag_objects` leaves out a camera TF does not know.

**Anchors, not measured mounts.** A few tags at tape-measured spots on the
floor, role `anchor`. Each fixed camera works out its own place from the
anchors it sees, and again whenever it sees them, so a mount that slid puts
itself right. A thing's rough spot then comes from where its tag is in the
picture, a line from the camera down to the thing's height, so its tag has
only to be read, not placed. **Not built**: no node reads an anchor, the
catalog has no field for an anchor's place, and `tag_detector` refuses a
fisheye's `equidistant` calibration (`DISTORTION_MODELS`).

**The anchor candidates** (`tags.yaml`, 2026-11-12): four spots, A to D, at
each of three sizes, because which size the fixed cameras read is not
measured.

| Size | Numbers | Paper, with its margin | File | Pages (letter) |
|---|---|---|---|---|
| 50 mm | 510-513 | 75 mm | `~/anchor_tags_50mm.pdf` | 1 |
| 75 mm | 520-523 | 112.5 mm | `~/anchor_tags_75mm.pdf` | 4 |
| 100 mm | 530-533 | 150 mm | `~/anchor_tags_100mm.pdf` | 4 |

Made on the OptiPlex, from `src/arm_vision`, with `python3 -m
arm_vision.tag_sheet --catalog config/tags.yaml --ids 510 511 512 513 --out
...` (and the 520s, the 530s). Each PDF was rendered at
300 dpi by `pdftoppm` and read back by `tags.Finder`: all 12 found, each
within 0.05 mm of its listed size. A size has its own four numbers so that
the detector knows how big each paper is, and its log says which size it
read. **The sizes in `tags.yaml` are as drawn**: each page's 100 mm bar is to
be measured and the sizes corrected (section 9's printer gave 94.92%). The
two sizes not chosen come out of `tags.yaml` again.

**How big a tag would be in the picture: ESTIMATED.** None of this is
measured. The fisheye's and the Innomaker's angles are sellers' listings,
and the Innomaker's disagree (`camera-pipeline.md` s7). The enclosure is
`enclosure.yaml`'s, 0.762 m square and 1.067 m high, itself the operator's
recollection, and each camera is taken to hang at that height.

| Camera, and what it looks at | px per mm | 50 mm | 75 mm | 100 mm | Worked from |
|---|---|---|---|---|---|
| Arducam overhead, the floor straight below | 1.24 | 62 px | 93 px | 124 px | its calibration's fx, 1322 px (s10) |
| Fisheye overhead, the floor straight below | 0.57-0.66 | 29-33 px | 43-49 px | 57-66 px | 180 degrees across the picture's 1920 px width, or across its diagonal; an equidistant lens |
| Innomaker in a top corner, the floor's middle, 1.195 m off | 0.43-0.64 | 22-32 px | 32-48 px | 43-64 px | 130 degrees across the diagonal, or 103 across the width; a tag's tilt to the camera not allowed for |

Against section 9's column at about 3 ft, the Arducam hand-held in a dim
room: a tag was read in 55% of pictures at 27 px, 77% at 34 px, 86% at
42 px and 95% at 56 px. By its calibration the Arducam sees 1.29 m by
0.97 m of floor from 1.067 m, the whole floor if it hangs over the middle;
by the same arithmetic the fisheye puts that floor's width on 419 to 481 of
its picture's 1920 px, a fifth to a quarter.

**2026-11-18: the ceiling is 0.787 m, not 1.067 m** (the operator: about
2 ft 7 in inside, floor to the ceiling the cameras hang from;
`enclosure.yaml` follows). Every camera above is nearer the floor, so every
tag is bigger in its picture than the table says, by the ratio of the
distances: the Arducam 1.68 px per mm straight below (1.36 times), the
fisheye 0.77-0.89, and a corner Innomaker 0.953 m from the floor's middle
0.54-0.80 (1.25 times). The table is left as worked on 2026-11-12. The
corner cameras' position allowance is 0.18 m since the same day (within
7 in of the corner, the operator), where s13 says 0.10.

**When the cameras arrive, in this order:**

1. Label each camera with its id: a calibration belongs to the lens, not to
   the hub port.
2. All six at once, which has never been tried (the Innomaker's USB
   reservation, `camera-pipeline.md` s7), and `ls /dev/v4l/by-path/ | grep
   index0` on the Pi against the runbook's port table, whose ports 4 and 5
   are assumed.
3. Each camera's calibration on the bench, before it is mounted, at the size
   it runs at, by section 10's recipe: the station closed, the calibrator
   started through `env -i`, stopped and held at each pose, the board taken
   to every edge of the picture. For the fisheye, the calibrator window's
   "Camera type" slider at 1 (read in the installed `camera_calibration`
   package's source, which then names the model `equidistant`; not tried).
   Saved as
   `<id>_<width>x<height>.yaml` beside the two there.
4. `overhead` given its own size in `cameras.yaml`. Without one it is asked
   for `ros.env`'s 1600x1200, and by section 10's rule a fisheye that has
   that mode would be handed the Arducam's `overhead_1600x1200.yaml`.
5. Mounted, the size test (section 3) on the floor under each camera, in
   the enclosure's light, with the anchor sheets beside the size sheet.
   `arm_vision` was built with the anchors in its catalog on 2026-11-12
   (`log/build_2026-11-12_14-52-46`, the station closed; the installed
   `tags.yaml` then matched the source's). The detector's log lists a
   size-test tag in every report, at 0% when unseen, and any other tag only
   in a report in which it was seen (`Tally.line`): no entry for an anchor
   is its 0%.
6. The chosen size's four anchors stuck down and measured from the arm's
   base.
7. The test cube at a few taped spots, and the numbers written down this
   time (section 10's check was by eye). The same anchors check the arm
   camera's hand-measured mount (section 9).

**Anchors paused (the operator, 2026-11-12):** "put a pause on the anchor
tags specifically ... the achor tag may or may not be soething i ge tto
later". The twelve candidates stay in `tags.yaml` and as PDFs; nothing
reads them. A half-written node that placed a camera from anchors, with
its synthetic measurements, is set aside outside the repo, in
`~/arm_ws_parked/anchor-places-2026-11-12/` on the OptiPlex (a patch of
the tree as it was, and the files). Section 13 is what was built instead.

## 13. A fixed camera's rough place, from where it hangs (D-070), 2026-11-12

**EMPIRICAL on drawn pictures and synthetic numbers only.** No fixed
camera has been mounted; nothing here has seen a real picture.

**What the operator asked for** (2026-11-12): with no anchors, each
camera should say roughly "i am in the back left corner ... attached to
the ceilign which is __ above the floor", "with a wide uncertainty so that
when distance/direction si reported from these cameras, it is really
rough". The corner cameras "as much in the cornes as possible", the
fisheye "as centered as possible".

**What it does.** `src/arm_vision/config/camera_places.yaml` gives each
fixed camera (`overhead`, `front_left`, `front_right`, `back_left`,
`back_right`) a corner of the ceiling, or its middle, a spot it aims at,
and how far off its position and its aim may be. The distances are not
in that file: the corners and the ceiling's height come from
`arm_description`'s `enclosure.yaml`, so the cameras move with the
enclosure. `tag_objects` takes each fixed camera to be there
(`arm_vision/camera_place.py`), and a tag it sees is placed through that
place, with its error grown by the place's: `error_m + distance x
tan(error_deg)`. With the file's 0.10 m and 20 degrees for a corner and
0.15 m and 15 degrees for the overhead camera, a thing on the floor comes
out 0.4 to 0.6 m off (`test_the_shipped_places_leave_a_thing_on_the_floor_about_half_a_metre_out`).
**2026-11-18**: a corner's 0.18 m since then, under the 0.787 m ceiling
(s11), computed with `reach_error`: a thing on the floor comes out 0.36 m
off straight under the overhead camera and 0.41 m in a floor corner, and
0.47 m straight under a corner camera and 0.67 m in the floor corner
across from it. The test holds the nearest at 0.35 to 0.6 m.
A rough place outside the walls is moved inside them, standing on the
floor at the lowest.

**Where it goes.** Not on `/objects`, which the assisted planner acts on:
that topic is as it was, the arm camera's things only. A new topic,
`/objects/vicinity` (the same `SceneObjects`), carries every thing at its
best-known place, rough or exact. Nothing read it at first. **Since
2026-11-18 the sound node does** (D-073): a thing `/objects` has not
placed takes its rough place from here, which pans its sound and puts it
on the radar and the sound finder (they draw what is heard), but never
makes it louder for the tool coming near. The ARM VIEW does not read
it, and assisted mode only to look for a thing with the arm camera,
never to go to it (D-075, `assisted-mode.md` s18). Each 5 s the log
(`/tmp/arm_station_tag_objects.log`) says, per thing, which camera placed
it, `(nominal place)` for a fixed camera, and `/objects/vicinity only`
when it is not on `/objects`; at the start, one line per fixed camera:
"taken to be at the back-left ceiling corner (...), within 180 mm and
20 deg" (100 mm until 2026-11-18).

**Rough, then exact.** The arm camera's measurement wins when it sees the
thing. After that a fixed camera's rougher sighting replaces it only
when it says the thing has moved: further from the held place than both
errors together, or further from where that same camera first saw it
since than the two tags' own errors together. Its place is out by the
same amount in both of its own sightings, so their difference holds up
where neither does. A corner camera that keeps seeing a block where it
was leaves the arm camera's measurement alone; one that sees it carried
across the enclosure moves it, on `/objects/vicinity`. A thing any
camera still sees is not forgotten after `keep_s`.

**The fisheye.** `tag_detector` now locates tags through an `equidistant`
calibration, the model the ROS calibrator writes for a fisheye
(`tags.ideal_points`, `tags.locate`), on the pinhole models as before.
Checked on a drawn fisheye (`conftest.fisheye_picture`, made-up lens, not
the ELP's): found, its corners within 1 px of the lens's own projection,
placed within 5 mm at 0.5 m. The same corners taken as a pinhole put a tag
34 degrees off the axis more than 30 mm wrong. A point more than about 80
degrees off the axis is not placed (`MAX_TAN`).

**ASSUMED, to set right from the first pictures** (all in
`camera_places.yaml`): that each camera is in the corner its id names
(front is +x, left is +y, as the SIMULATION views), that the corner
cameras aim at a spot 0.2 m over the arm's base and hang the right way
up, and that the front wall is at the top of the overhead camera's
picture. A camera upside down, in the wrong corner, or an overhead picture
turned, puts things on the wrong side of the arm, which no error figure
covers. And each camera needs its calibration (section 12, step 3), or it
reads tag numbers and places nothing.

**Tests**: `test_camera_place.py` 13; new or rewritten, 13 in
`test_tag_objects.py`, 7 in `test_tags.py` (two of them parametrized) and
2 in `test_tag_detector.py`; `arm_vision` 152 passed, 1 skipped. 21 breaks of a
copy (with the sibling packages beside it, the unbroken copy run first, 151
passed), each caught: a picture upside down, cameras on the floor, the aim
adding no error, a fixed camera's thing on `/objects`, the old any-stale
rule, one camera speaking for another, a fisheye solved as a pinhole, its
coefficients dropped, the detector passing no lens model, front_left and
front_right swapped, the overhead picture turned, and ten more.

**Lessons.**
- An array sliced from a matrix product is not laid out whole, and OpenCV
  4.6's `solvePnPGeneric` refuses it with an assertion that reads as if
  the points were too few:

  ```
  cv2.error: OpenCV(4.6.0) ./modules/calib3d/src/solvepnp.cpp:831: error: (-215:Assertion failed) ( (npoints >= 4) || (npoints == 3 && flags == SOLVEPNP_ITERATIVE && useExtrinsicGuess) || (npoints >= 3 && flags == SOLVEPNP_SQPNP) ) && npoints == std::max(ipoints.checkVector(2, CV_32F), ipoints.checkVector(2, CV_64F)) in function 'solvePnPGeneric'
  ```

  Four corners, sliced: refused; `np.ascontiguousarray` of the same: two
  poses (checked on its own after the test that hit it).
- A rough sighting judged by its whole error can never say a thing moved:
  half a metre covers anywhere the arm reaches. The first rule kept a
  carried-off block at its old place for good; its test caught it.

## 14. A fixed camera learns its place from the arm camera (D-074), 2026-11-18

> Built and tested offscreen, on synthetic sightings only. No real
> camera's picture has been through it.

The operator, 2026-11-18 (`docs/corner-camera-direction-handoff.md`, part
3): when the arm camera and a corner camera see the same tag together, the
arm camera's exact place for it says where the corner camera is and how it
is aimed, and after a few such sightings it should be good to a few cm. No
anchor tags (s12, paused).

**How.** `tag_objects` keeps where the arm camera last saw each tag's
centre in base_link, and the time before. A fixed camera's sighting of a
tag the arm camera saw at most `PAIR_S` (0.5 s) before, and that stayed
within `STILL_M` (10 mm) across the arm camera's last two sightings (at
most `STILL_S`, 1 s, apart), makes a SPOT: the tag's centre in the fixed
camera's optical frame, and in base_link. Only while the real arm is flown
(ON or ON_PARKED): on the screen arm the arm camera's TF is the screen
arm's. `camera_place.PlaceLearner` fits the camera's pose to its spots
(Gauss-Newton), starting from the nominal place and pulled towards it by
the nominal errors, read as two standard deviations. It uses positions only:
from across the enclosure a tag's orientation is far worse than its
position. A spot's error along its line of sight comes from the tag's size
(`placement.error_share`, its worst taken as two standard deviations). Across
the line it is a quarter of that (`ACROSS_SHARE`, ESTIMATED), and the arm
camera's own error is added (its share, plus 5 mm for its joints and TF,
`ARM_PLACE_SD_M`, ESTIMATED).

- **Spots within 30 mm of each other are one place.** A still tag seen
  again has the same error, so it must not count as many. The newer
  replaces the older, at most every 5 s; at most 20 are held.
- **A spot more than 4 standard deviations off what was learned is
  turned away.** Three in a row, each at a place of its own, and the
  camera is taken to have moved: it learns again from those three,
  starting from the nominal place. A spot that fits ends the run.
- **How far off a learned place may be is worked out at the point seen**
  (`place_error`, the fit's covariance carried there), never under 2 cm
  (`MIN_ERROR_M`, ESTIMATED). Near its spots a learned place is far finer
  than its `error_m` and `error_deg` added would say: in one test the place
  is 0.3 mm off, the carried figure 2 cm, the added one 6.9 cm.
- Its things are still only on `/objects/vicinity` (D-070), with the
  smaller error.
- **Nothing is written**: each start of `tag_objects` learns afresh from
  the nominal place. `learn_places: false` turns learning off.

**Measured, on synthetic sightings** (2026-11-18, a scratch probe, 300
trials a row). Each trial hangs the camera within its stated errors of its
nominal place, spreads the spots over the floor, and adds noise the way
the fit assumes it. "Off" is how far the place puts a fresh tag on the
floor, "said" what `place_error` claims (`reach_error` with no spots), and
"covers" counts the trials whose claim was at least the error:

| Camera | Spots | Off, median | Off, 95th | Said, median | Covers |
|---|---|---|---|---|---|
| front_left | 0 | 22.6 cm | 37.7 cm | 53.5 cm | 300 |
| front_left | 1 | 3.9 cm | 9.5 cm | 10.1 cm | 297 |
| front_left | 3 | 1.3 cm | 3.8 cm | 2.7 cm | 281 |
| front_left | 6 | 0.8 cm | 2.2 cm | 2.0 cm | 287 |
| front_left | 12 | 0.5 cm | 1.3 cm | 2.0 cm | 299 |
| overhead | 0 | 15.8 cm | 28.0 cm | 37.0 cm | 300 |
| overhead | 1 | 3.3 cm | 8.0 cm | 8.0 cm | 294 |
| overhead | 3 | 1.2 cm | 3.2 cm | 2.7 cm | 290 |
| overhead | 6 | 0.7 cm | 2.0 cm | 2.0 cm | 292 |
| overhead | 12 | 0.5 cm | 1.2 cm | 2.0 cm | 298 |

**These numbers check the fit against its own noise model, not against a
camera.** `ERROR_SHARE` is from synthetic pictures (s4), `ACROSS_SHARE`
and the arm's 5 mm are guesses. And an error every spot shares, such as a
lens calibration's scale in depth, is not in the model: no number of spots
averages it away. One fit with 20 spots took 7.6 ms on this machine (an
i5-8265U, the mean of 50), and a fit runs only for a new spot, a
refresh or a move.

**In the log** (`/tmp/arm_station_tag_objects.log`), one line each time a
camera holds a new spot. This one is from the node test, where front_left
hangs 0.15 m and 10 degrees off its nominal place:

```
front_left: learned from 4 spots shared with the arm camera, at (0.285, 0.306, 0.733): a thing at the floor's middle within 22 mm by its place (nominal: 527 mm)
```

A warning when a camera is taken to have moved
(`... spots shared with the arm camera in a row disagreed with its learned place: taken to have moved`),
and the 5 s report marks such things `(learned place)`.

**To check it on the real arm** (not done): set a tagged cube where the
arm camera and a corner camera both see it, hold the arm still for a
second, and do the same at three or four places across the floor,
reading the log each time. Then set a tag where only that corner camera
sees it, and measure how far its `/objects/vicinity` place is from where
it is, against the error it gives.

**Tests**: `test_camera_place.py` 7 new, `test_tag_objects.py` 2 new;
`arm_vision` 161 passed, 1 skipped. Seven breaks of a copy (the sibling
packages beside it, the unbroken copy run first: 52 passed), each caught:
the still check gone, learning on the screen arm, `reach_error` for a
learned place, no same-place merging, no gate, every repeat of a turned-
away spot counted, and `place_error` ignoring the covariance.
