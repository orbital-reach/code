# Operator station — contracts

> STATUS: FORWARD-LOOKING INTENT — nothing here is measured. Topic names and
> schemas below are decisions, not observations. Once something is built and
> verified, the verification belongs in an EMPIRICAL doc, not here.

*Started September 2026.*

**Read this before writing any station node.** It is the frozen list of seams. If you
change anything in it, update the test named beside it in the same commit, or the two
drift and the next session believes the wrong one.

## The short version

| | |
|---|---|
| Input to the arm | `/joy` — the only input contract, already exists |
| Station health out | `/station/diagnostics`, `/station/ready` |
| Arm mode in | `/arm_teleop/set_*` — absolute, alongside the existing toggles |
| Cameras | `/cameras/<id>/image_raw`, `/cameras/<id>/camera_info` |
| Teacher content | `$ARM_STATION_DATA`, **never** under `install/` or `src/` |
| Room lighting | `/station/lights/scene` (`arm_interfaces/LightScene`), latched — D-030 |
| Sound | `/station/sound/music`, `/station/sound/volume` and `/station/sound/music_muted` latched; `/station/sound/say`, `/station/sound/stop` requests — D-033 |
| Tagged objects' sounds | `/station/sound/object_card` (`std_msgs/Int32`, the tag whose card is open; -1 none) and `/station/sound/objects_muted` (`std_msgs/Bool`) latched; `/station/sound/objects_reset` (`std_msgs/Empty`) a request — D-062 |
| What the sound node hears, and its radar | `/station/sound/heard` (`arm_interfaces/HeardObjects`), five a second from `sound`; `object_radar` draws it as the cameras `radar` and `sound_finder`, and `sim_radar` and `sim_sound_finder` — D-064 |
| Calling the teacher | `/station/attention` (`std_msgs/Bool`), latched, true while MISSION ACCOMPLISHED shows — D-034 |
| The arm's shake | `/station/vibration` (`arm_interfaces/Vibration`), twenty a second from `flashlight_driver` while its board answers; `shake_view` draws it as the camera `shake` — D-065 |
| The arm's motion | `/station/imu` (`arm_interfaces/ImuSamples`), twenty a second from `flashlight_driver` while its board answers with a BNO055 on it; `shake_view` draws it in place of the vibration while it arrives — D-067 |
| The arm hitting something | `/arm/contact` (`arm_interfaces/ArmContact`), latched, from `mycobot_bridge` — D-036 |
| The magnet end effector | `/magnet/command` (`std_msgs/Bool`, true = on) and `/magnet/reverse` (`std_msgs/Float32`, seconds; D-059) from `magnet_teleop`; `/magnet/state` (`std_msgs/Bool`), latched, the ESP32's own word, from `magnet_driver` — D-037. On the real arm `magnet_driver` hands both to `flashlight_driver` on `/magnet/board/command`, `/magnet/board/reverse` and `/magnet/board/state` — D-058 |
| The lidar's cloud, recording or paused | `/lidar/cloud/record` (`std_msgs/Bool`, true = record) from `lidar_teleop`; `/lidar/cloud/recording` (`std_msgs/Bool`), latched, from `cloud_builder` — D-059 |
| A mission's simulation scene | `/station/sim_scene` (`std_msgs/String`, a scene's name; `''` = the default), latched, from the GUI; the twin's `twin_scene` builds it — D-038 |

---

## 1. Invariants

These are the rules that keep the station from rotting. Each is cheap to state and
expensive to rediscover.

1. **Nothing the station writes lives under `install/`.** `colcon build` wipes it.
   This has already destroyed RViz display configs in this repo once. Teacher-authored
   missions must survive a rebuild.
2. **Never encode structure inside a `std_msgs/String`.** No JSON-in-String, no
   comma-splitting. The moment structure is wanted, that is the signal to create an
   `arm_interfaces` package — see decision D-003. This rule is what makes that
   decision falsifiable rather than permanent.
3. **The GUI must run under `QT_QPA_PLATFORM=offscreen`.** That is a design
   constraint on widget code, not just a test policy, because GUI verification under
   WSLg is expensive and rationed.
4. **`/joy` is the only way anything drives the arm.** Keyboard, on-screen panel and
   Arduino are peers. No input source gets a private channel.
5. **The GUI never touches hardware.** No GPIO, no sound device, no serial port. It
   publishes a topic and a separate node owns the device.
   This is about which *process* opens a device, not what the station does: it
   plays music, speaks, lights the room and switches the arm, each through a
   node started beside the window. Read aloud to the operator (2026-10-13), the
   first sentence alone sounded like "the station has no sound"; say it this way.

## 2. Existing contracts the station consumes

These already exist and are **not** ours to change. Source of truth is
`src/arm_teleop/arm_teleop_README.md`.

| Topic | Type | QoS | Notes |
|---|---|---|---|
| `/joy` | `sensor_msgs/Joy` | best-effort, depth 5 | 10 axes, 15 buttons, 20 Hz. Buttons edge-triggered — a publisher must hold one high for ≥1 cycle (keyboard holds 3) |
| `/joint_states` | `sensor_msgs/JointState` | best-effort | 100 Hz on the mock stack |
| `/arm_teleop/mode` | `std_msgs/String` | **transient-local**, depth 1 | `CARTESIAN` / `HEAD` / `JOINT_EDIT` / `HOME`, and `PARK`, `ASSIST`, and `SCAN` (the lidar's automatic scan, D-054) |
| `/arm_teleop/scan/progress` | `std_msgs/Float32` (0 to 1) | transient-local, depth 1 | how far a `SCAN` has got: the share of its stops scanned (D-054). The ARM VIEW's STOP SCAN says it as a percentage |
| `/arm_teleop/halted` | `std_msgs/Bool` | transient-local, depth 1 | latching stop |
| `/arm_teleop/enclosure` | `std_msgs/Bool` | transient-local, depth 1 | workspace guard on/off |
| `/arm_teleop/selected_joint` | `std_msgs/String` | transient-local, depth 1 | JOINT_EDIT selection. Lights the "Pick a joint" buttons |
| `/arm_teleop/heading_lock` | `std_msgs/String` | transient-local, depth 1 | `none` / `ground-parallel` / `ground-facing`, the words `set_heading_lock` takes. Lights the "Keep the head" row (Stay upright / Point down / Free aim). Added 2026-09-30; before it the row could never light. **Since 2026-10-15 a lock holds**: it changes only on a set, when the pose cannot take it (back to `none`), or when the arm leaves HEAD (`none`). Aiming no longer releases it |
| `/arm_teleop/speed` | `std_msgs/String` | transient-local, depth 1 | `slow` / `normal` / `fast` / `fastest` (since 2026-10-28), the words `set_speed` takes. Lights the "Speed" row. Added 2026-10-07 |
| `/robot_description` | `std_msgs/String` | transient-local, depth 1 | the URDF, latched by `robot_state_publisher`. The station walks `base_link` -> `tcp` for the joint buttons (`control/joints.py`) |
| `/arm_teleop/joint_highlight` | `visualization_msgs/MarkerArray` | transient-local, depth 1 | `joint_highlight`'s coloring, drawn in the ARM VIEW. Markers only, so invariant 4 allows it there |

`/joy` **button 22** is `lidar_scan` (D-054, 2026-10-31): into teleop's `SCAN`,
the lidar's automatic scan, or out of it. Only with the lidar on the flange; the
ARM VIEW's SCAN THE ROOM presses it, and no scheme draws it.

`/joy` **button 18** is `park` (since 2026-10-12): HOME, then one slow line into
the real arm's resting pose. No scheme draws it; the station presses it before
switching the arm off. `joy_contract.yaml` is the authority for every index.
**Since 2026-11-11** (D-035 amended) PARK puts the tool to rest first: jaws
closed, magnet off, the lidar's cloud paused, asked of each tool's node on
`/arm_teleop/tool_rest` and, for jaws, waited for on `/arm_teleop/tool_rested`
(both `std_msgs/Empty`, volatile; `arm_teleop_README.md` has them). And since
D-043 (2026-10-20) TURN ARM OFF no longer presses it: the station's GO TO
REST POSE does.

Assisted mode's `/joy` indices (D-053, `docs/assisted-mode.md` s6): **button
3** = manual/assisted (into ASSIST, or pause it), **button 4** = the waypoint
is reached, **buttons 20 and 21** = the previous / next waypoint, **axis 0**
in ASSIST = along the leg, and **button 23** = LOOK AROUND, for a thing only
a fixed camera has seen and not found where the arm looked (D-075). 3 and 4
were reserved for this long before the station and are claimed since
2026-10-29; **button 5** = grasp stays reserved. Since D-075 `AssistState`'s
phase can also be `looking` and `not_found` (`docs/assisted-mode.md` s18).
The plan and its state are `/arm_teleop/assist/plan` and
`/arm_teleop/assist/state` (`arm_interfaces/AssistPlan`, `AssistState`, both
latched), and the gripper's open/close from it `/arm_teleop/gripper_command`.
Where things are in a camera's picture: `/cameras/<id>/objects`
(`arm_interfaces/ObjectsInView`), from `arm_gazebo`'s `sim_view_objects` for
the twin's views (`docs/assisted-mode.md` s8).

## 3. New contracts the station publishes

| Topic | Type | QoS | Owner |
|---|---|---|---|
| `/station/diagnostics` | `diagnostic_msgs/DiagnosticArray` | reliable, depth 10 | `supervisor`. Its device lines (D-046) are subsystems `arm_network`, `camera_network` and `lights_network`, sent only for a device the station has an address for and has pinged; a silent device is WARN. Once a power cut has been seen (D-080), a `power` line comes first: `POWER_CUT` (ERROR) while it lasts, with values `cut` and `off` (the supervisor's device names, comma-separated: what went silent together, and what is still silent) and `at` (the cut's name, a wall-clock time), then `POWER_BACK` (OK) |
| `/station/ready` | `std_msgs/Bool` | transient-local, depth 1 | `supervisor` |
| `/station/mission_event` | `std_msgs/String` | reliable, depth 10 | the GUI |
| `/station/attention` | `std_msgs/Bool` (true = a finished mission wants the teacher) | transient-local, depth 1 | the GUI (D-034) |
| `/station/starfield` | `visualization_msgs/MarkerArray` (the ARM VIEW's stars, ns `starfield`, in `base_link`) | transient-local, depth 1, sent once | the GUI's bridge (`ros/starfield.py`); only `station_arm.rviz` subscribes. A look on trial, user request 2026-10-13 |
| `/station/camera_pi/restart` | `std_msgs/Empty` | reliable, depth 1, **volatile** | the GUI |
| `/station/camera_pi/shutdown` | `std_msgs/Empty` | reliable, depth 1, **volatile** | the GUI (SHUT DOWN) |
| `/station/camera_pi/force_off` | `std_msgs/Empty` | reliable, depth 1, **volatile** | the GUI (FORCE SHUT DOWN, D-051) |
| `/station/camera_pi/wake` | `std_msgs/Empty` | reliable, depth 1, **volatile** | the GUI (RESTART EVERYTHING, D-080); `camera_pi_power` runs what `wake_on_start` runs |
| `/station/camera_pi/power` | `std_msgs/String` | transient-local, depth 1 | `camera_pi_power` |
| `/station/arm/power_request` | `std_msgs/Bool` (true = on) | reliable, depth 1, **volatile** | the GUI; later a physical control panel |
| `/station/arm/screen_request` | `std_msgs/Bool` (true = fly the arm on the screen, false = the real arm) | reliable, depth 1, **volatile** | the GUI (D-028) |
| `/station/arm/force_off` | `std_msgs/Empty` | reliable, depth 1, **volatile** | the GUI (FORCE SHUT DOWN, D-051) |
| `/station/arm/restart_request` | `std_msgs/Empty` | reliable, depth 1, **volatile** | the GUI (RESTART EVERYTHING, D-080); `arm_power` runs `back_on`: the screen arm's stack, then the plug |
| `/station/arm/power` | `std_msgs/String` | transient-local, depth 1 | `arm_power` |
| `/station/lidar/clear` | `std_msgs/Empty` | reliable, depth 1, **volatile** | the GUI (CLEAR SCAN, in the ARM VIEW and, since D-054, on the cameras window's LIDAR side while a tile there draws the cloud, none since D-078); `arm_lidar`'s `cloud_builder` answers by emptying `/lidar/cloud` |
| `/station/lidar/keep_sweeps` | `std_msgs/Int32` (how many sweeps the lidar's cloud remembers, 0 = every one) | **transient-local**, depth 1 | the GUI (SCAN OPTIONS, D-078); `arm_lidar`'s `cloud_builder` keeps only what its last n kept sweeps saw |
| ~~`/station/lidar/step_mode`~~ | ~~`std_msgs/Bool`~~ | | **Retired 2026-10-31 (D-054).** Was the Step & scan box (D-031). Every scanning mode now keeps still scans only, so the GUI no longer publishes it and `cloud_builder` no longer listens |
| `/lidar/state` | `std_msgs/String` (`ONLINE` / `OFFLINE`) | transient-local, depth 1 | `arm_lidar`'s `lidar_remote`, wherever it runs (the real lidar only): ONLINE once a scan arrives, OFFLINE after 2 s without one, or with none in the first 15 s; nothing before. The MISSION LOG logs each change (2026-12-04, `lidar.md` s22) |
| `/station/arm/tool_request` | `std_msgs/String` (`flexible_gripper`, `lidar` or `none`) | reliable, depth 1, **volatile** | the GUI's TOOL dropdown (D-031); `arm_power` answers, or `screen_tool` where no real arm is configured (D-083) |
| `/station/arm/tool` | `std_msgs/String` | transient-local, depth 1 | `arm_power`: the tool the station runs with; since D-057 the arm on the screen's own tool while block code has given it one. Where no real arm is configured, `screen_tool` (D-083): the arm on the screen's |
| `/station/arm/fitted_tool` | `std_msgs/String` | transient-local, depth 1 | `arm_power` (D-057): the tool on the real arm, as the TOOL dropdown saved it; the dropdown shows this one. Where no real arm is configured, `screen_tool` (D-083) says the same word as on `/station/arm/tool` |
| `/station/arm/tool_open` | `std_msgs/Bool` | transient-local, depth 1 | `arm_power` (2026-12-02): whether it takes a `/station/arm/tool_request` now. True while it is idle, and through the start-up check, beside which the arm on the screen gets a tool at once; false while anything else runs, and while that tool swap does. The TOOL dropdown greys from this, not from `/station/arm/power`. `screen_tool` (D-083) does not publish it, and the dropdown is open until told otherwise |
| `/station/arm/screen_tool_request` | `std_msgs/String` (`flexible_gripper`, `magnet`, `none`; `''` = the fitted one again) | reliable, depth 1, **volatile** | `block_bridge`'s "use the" block (D-057). `arm_power` restarts the screen arm's stack with it, saves nothing, and only while it is on the screen arm with `/station/code/enabled` true; BLOCK CODE going off puts the fitted tool back. Not a way to drive: the tool's own blocks still go through `/station/code/joy` and `/joy` |
| `/station/gamepad/joy` | `sensor_msgs/Joy` (6 axes, 21 buttons on the F310) | sensor data (best-effort) | `game_controller_node`, started by `run_station.sh` |
| `/station/panel/joy` | `sensor_msgs/Joy` (9 axes, 27 buttons, named by `resources/gamepads/panel.yaml`; the startup switches `switch_1`-`switch_6` among them since D-072) | sensor data (best-effort) | `panel_driver`, started by `run_station.sh` where `~/.config/arm_station/panel.toml` exists (D-047); or `panel_keeper`, the same program started with the desktop session, which `run_station.sh` then leaves it to (D-072) |
| `/station/panel/lights` | `arm_interfaces/PanelLights` (each light's name and `OFF`, `ON`, `SLOW`, `BLINK` or `FAST`) | transient-local, depth 1 | the GUI (D-072, `panel/startup.py`); `panel_driver` or `panel_keeper` sends it to the panel's Pi, and shows its own lights while nothing publishes it |
| `/station/mission_clock` | `arm_interfaces/MissionClock` (a wall-clock `stamp`, `running`, and `seconds`, the mission's time at the stamp) | transient-local, depth 1 | the GUI (2026-12-04, `panel/displays.py`'s `MissionTimer`): START MISSION starts it, MISSION ACCOMPLISHED or the mission list stops it, and it holds until the next START MISSION. `panel_driver` or `panel_keeper` draws it on the panel's mission display, blank while nothing publishes it (`control-panel.md` s24) |
| `/station/code/joy` | `sensor_msgs/Joy` (4 axes, 11 buttons, named by `resources/gamepads/code.yaml`; button 10, the invisible walls block, since 2026-10-29) | sensor data (best-effort), 20 Hz | `block_bridge`, started by `run_station.sh` (D-050) |
| `/station/code/enabled` | `std_msgs/Bool` (true = BLOCK CODE on) | transient-local, depth 1 | the GUI (D-050); `block_bridge` lets no program drive without it; `twin_scene` starts a scene with the numbered grid on and the walls not drawn while it is true (2026-10-30) |
| `/station/code/typing` | `std_msgs/Bool` (true = block code may say typed words) | transient-local, depth 1 | the GUI's Options switch, behind the PIN (D-068); false at every GUI start, never kept. Without it `block_bridge` says only `say_words.toml`'s phrases; with it, typed words its filter passes |
| `/station/lights/scene` | `arm_interfaces/LightScene` | transient-local, depth 1, **latched on purpose** | the GUI (D-030) |
| `/station/lights/state` | `std_msgs/String` | transient-local, depth 1 | `lights` |
| `/station/lights/power_request` | `std_msgs/Bool` (true = on) | reliable, depth 1, **volatile** | the GUI (SHUT DOWN) |
| `/station/sound/music` | `std_msgs/String` (a song's absolute path; `''` = silence) | transient-local, depth 1, **latched on purpose** | the GUI (D-033) |
| `/station/sound/say` | `std_msgs/String` (the words to read aloud) | reliable, depth 1, **volatile** | the GUI's LISTEN (D-033); `block_bridge`'s "say ... out loud" (D-050) |
| `/station/sound/stop` | `std_msgs/Empty` | reliable, depth 1, **volatile** | the GUI's STOP, and every page change after LISTEN; `block_bridge`, when the stop sign cuts a "say" short |
| `/station/sound/state` | `std_msgs/String` | transient-local, depth 1 | `sound` |
| `/station/sound/object_card` | `std_msgs/Int32` (the tag whose card a scan opened, again at every scan; `-1` once it closes) | transient-local, depth 1, **latched** | the GUI's object card (D-062) |
| `/station/sound/objects_muted` | `std_msgs/Bool` (true = Options muted every object's sound) | transient-local, depth 1, **latched** | the GUI, at its start and on each change in Options (D-062) |
| `/station/sound/objects_reset` | `std_msgs/Empty` (a mission opened or closed, or a radar tile's RESET since 2026-11-10: nothing heard yet) | reliable, depth 1, **volatile** | the GUI (D-062) |
| `/station/sound/heard` | `arm_interfaces/HeardObjects` (every object seen since the mission began: its place, scanned or not, whether a camera sees it now (`in_view`, since 2026-11-10), and its sound's volume, clarity and pan now; the static, the mute, the open card, the arm's facing and tool point) | reliable, depth 1, volatile, five a second | `sound` (D-064); `object_radar` draws it |
| `/station/sound/volume` | `std_msgs/Float32` (the Volume slider's position, 0 silent to 1 the station's normal levels; the node's gain is its cube) | transient-local, depth 1, **latched on purpose** | the GUI's Volume slider in CONTROLS (D-033, amended 2026-11-11); `sound` multiplies every level it keeps by it. Not on `/joy`, like the flashlight's |
| `/station/sound/music_muted` | `std_msgs/Bool` (true = Options muted every song; the voice and the objects' sounds are not touched) | transient-local, depth 1, **latched on purpose** | the GUI, at its start and on each change in Options (D-033, amended 2026-11-18); `sound` holds the music at no level while it is true, the song playing on |
| `/station/flashlight/level` | `std_msgs/Float32` (0 dark to 1 full, as bright as it should LOOK) | transient-local, depth 1, **latched on purpose** | the GUI's Flashlight slider in CONTROLS (D-056); `twin_scene`'s spotlight follows it, whichever arm is flown. Not on `/joy`: the slider holds its level, where every stick centres |
| `/station/flashlight/real_level` | `std_msgs/Float32` (the same scale) | transient-local, depth 1, **latched on purpose** | the GUI (D-056): the slider's level while `/station/arm/power` is `ON` or `ON_PARKED`, 0 otherwise; nothing before arm_power has reported. `flashlight_driver` follows it |
| `/station/flashlight/state` | `std_msgs/String` (`ONLINE` / `OFFLINE`) | transient-local, depth 1 | `arm_hardware`'s `flashlight_driver` (D-056), only where `flashlight.toml` exists; ONLINE only once its ESP32 has answered, nothing before the first try ends. The MISSION LOG logs each change |
| `/station/door/state` | `std_msgs/String` (`OPEN` / `CLOSED` / `UNKNOWN`) | transient-local, depth 1 | `arm_hardware`'s `flashlight_driver` (D-061): the enclosure door's switch, on the flashlight's ESP32; only where `flashlight.toml` exists. UNKNOWN when the link is lost or the board has not said the door for 3 s; nothing before the first try ends. The MISSION LOG logs OPEN and CLOSED, each change. Since 2026-11-30 the real arm's `cartesian_teleop` holds the arm while it is anything but CLOSED (D-061, amended) |
| `/station/vibration` | `arm_interfaces/Vibration` (the vibration sensor on the arm: each 10 ms window's lowest, highest and mean reading in mV at the ESP32's pin, those since the last message, oldest first) | reliable, depth 10, volatile, twenty a second | `arm_hardware`'s `flashlight_driver` (D-065), while the flashlight's board answers, only where `flashlight.toml` exists and `arm_interfaces` has `Vibration`; `shake_view` draws it |
| `/station/imu` | `arm_interfaces/ImuSamples` (the BNO055 on the arm, read every 10 ms: acceleration with gravity taken out in m/s^2 and turn rates in rad/s, in the chip's axes, those since the last message, oldest first; the chip's latest orientation and calibration) | reliable, depth 10, volatile, twenty a second | `arm_hardware`'s `flashlight_driver` (D-067), while the flashlight's board answers with the chip on it, only where `flashlight.toml` exists and `arm_interfaces` has `ImuSamples`; `shake_view` draws it |
| `/station/sim_scene` | `std_msgs/String` (a scene's name, a file stem in `arm_gazebo/config/sim_scenes`; `''` = the twin's default world) | transient-local, depth 1, **latched on purpose** | the GUI (D-038); `arm_gazebo`'s `twin_scene` subscribes |
| `/station/sim_scene/state` | `arm_interfaces/SceneState` (every thing's place, what is held, the goal; since D-062 each thing's printed tag, `tags`, -1 for none) | transient-local, depth 1; on change and once a second; nothing while no twin runs | `twin_scene` (D-050); `block_bridge` reads it |
| `/station/sim_scene/look` | `arm_interfaces/SceneLook` (the background, the walls, every scenery, sky, ground and grid part, and each thing's own parts) | transient-local, depth 1; only when it changes | `twin_scene` (D-050); `block_bridge` reads it for TurboWarp's stage |
| `/station/sim_scene/reset` | `std_msgs/Empty` (put the blocks back) | reliable, depth 1, **volatile** | `block_bridge`'s "put the blocks back" (D-050); `twin_scene` builds the scene again, as edited |
| `/station/sim_scene/edit` | service `arm_interfaces/SimEdit` (add, remove, move, colour, background, sky, ground, light, flashlight, walls, grid, restart; `z`, a height for add, since 2026-10-29) | service | `twin_scene` serves it (D-050); `block_bridge` calls it |

The two `camera_pi` topics are the RESTART CAMERAS button (invariant 5: the GUI
asks, a node owns the SSH and the power plug). **The request is never latched**,
because a latched request would restart the Pi each time `camera_pi_power`
restarts. The state is one code from `power/sequence.py`, and the button is drawn
from it and never from the click. `remote-power.md` section 14 has the details;
`test_camera_pi_power.py` holds both up.

**SHUT DOWN (D-025) adds no topic of its own to the arm.** Since 2026-10-13
it ends with the room's lights (D-030): `/station/lights/power_request`
false, judged by `POWERING_OFF` then `OFF`, after the camera Pi is `OFF`. It asks `arm_power`
on `/station/arm/power_request`, as TURN ARM OFF does, which switches the arm
off where it is (D-043); then it asks `camera_pi_power` on `/station/camera_pi/shutdown`, also never
latched, which halts the Pi and leaves its plug OFF. It judges both by their
state topics alone, one device at a time, and closes the GUI when both report
`OFF`. The other half is a node parameter, not a topic: `run_station.sh` starts
`camera_pi_power` with `wake_on_start:=true`, which switches the Pi on only if
its plug is OFF, and `arm_power` with `power_on_start:=true`, which does the
same for the arm (D-026); both start before the stack.
`test_station_shutdown.py` holds the order and the rules.

**Since D-051 (2026-10-29) a busy node is waited for or forced**, never a
reason to grey SHUT DOWN out. A plain run holds a device whose node is busy
and asks it once its state is anything not busy. FORCE SHUT DOWN asks
`/station/arm/force_off` and `/station/camera_pi/force_off` instead, also
never latched, because a replay would cut a plug whenever its node
restarted. Each node takes it even while it runs something else,
interrupts that, and reports as ever on its state topic; a forced run
counts `OFF` however it was reached. The lights are asked the plain way.

**RESTART EVERYTHING (D-080) is the way back from the emergency stop.** The
supervisor says the power was cut when two or more devices it pings go
silent together while no power node says it is switching its device off
(`health/power_cut.py`); both windows then show THE POWER WAS CUT, and the
button, after a yes, asks each device the cut left off:
`/station/arm/restart_request`, `/station/camera_pi/wake`, and
`/station/lights/power_request` true where `lights.toml` names a plug. All
three are never latched, for SHUT DOWN's reason: a replay would switch a
device on whenever its node restarted. Each node answers on its state topic,
and the notice is drawn from those answers and the supervisor's `power`
line alone. The arm comes back on the screen arm and says no `CONNECTING`,
so the GUI presses nothing.

The two `arm` topics are TURN ARM ON / TURN ARM OFF (D-024), on the same
pattern: the request is never latched, the state is one code from
`power/arm_sequence.py`, and the button is drawn from it alone. The GUI does
one more thing on its own, through its `/joy` frame like any press: **HOME**
when `CONNECTING` becomes `ON_PARKED`, only on a transition it saw happen,
and only when this station asked for ON (D-026: an arm the icon switched on
stays at rest). A first report is history replayed from a latched topic and
presses nothing. Until 2026-10-22 it also pressed PARK on `PARKING`; nothing
parks the arm by itself since D-045, and the state is gone. `arm_power` exists
only where `ros.env` has `ARM_HARDWARE=mycobot` and `ARM_PLUG_NODE`; without
it the button is not shown.

**`/station/arm/screen_request` is SWITCH TO SIMULATION / SWITCH TO REAL ARM**
(D-028), in the ARM VIEW's title row since 2026-10-20 (it was FLY ON THE
SCREEN / USE THE REAL ARM, in the CONTROLS'), on the same pattern and never latched either. True swaps the station to
mock and leaves the real arm switched on where it is (D-045: not parked; the
GUI asks for the PIN and warns first), and reports `ON_SCREEN`. False
reports `CONNECTING`, then `ON_PARKED` if the arm is resting or `ON` if not,
and the GUI presses nothing. `ON_SCREEN` is in `POWERED` (TURN ARM OFF is
offered, and SHUT DOWN turns it off) but not in `CONNECTED`.

**`/station/gamepad/joy` is the gamepad as its reader sees it, never `/joy`**
(D-027). Its indices are SDL's standard gamepad layout, not the `/joy`
contract's. Only the GUI subscribes: it turns each message into moves of its
own on-screen controls, so the panel stays the one `/joy` publisher and
invariant 4 holds without a second input fighting the first. What each
control does, per mode, is `resources/gamepads/f310.yaml`; `docs/gamepad.md`
has the measurements and `test_gamepad.py` holds the layout.

**`/station/panel/joy` is the physical control panel, the same way round**
(D-047). `panel_driver` reads the panel's Pi over TCP and publishes one
message per line it sends, 50 a second, and nothing while the Pi is
unreachable. Its indices are the ones `resources/gamepads/panel.yaml` names,
and that file's `wiring:` says which chip pin each one comes from. A 3-way
knob is three buttons and the speed slider's band one button per band, one
held at a time, so moving them is a press; the turning knob is two buttons,
each held for a moment after a click. Only the GUI subscribes, and it treats
the panel as a second gamepad layout. Not `/joy`, for D-027's reason. The
link from the Pi is not ROS: `docs/control-panel.md` s9 has its lines.

**The startup switches ride on it, and the lights go back the other way**
(D-072, `control-panel.md` s11). The GUI reads switches 1-6 out of
`/station/panel/joy` as well, and publishes every light's pattern on
`/station/panel/lights`; the driver turns that into the line its Pi reads,
`LIGHTS out=` and one character per 74HC595 output, OR1's QA first (`0`
off, `1` on, `s` slow, `b` blink, `f` fast), on each change and twice a
second, and the Pi does the blinking. The three 7-segment displays go the
same way (2026-12-04, `control-panel.md` s24): `DISPLAYS seg=` and one
hex byte a digit in the MAX7219s' own segment order, MAX 1's leftmost
first; the driver draws the digits (the time, `/station/mission_clock`,
the gripper's speed from TF), and the Pi shows dashes after 2 s
without a line. Switch 1 is on the Pi's own wake pin,
not a chip: with `--wake-pin` its RAW line carries `wake=0` (on) or
`wake=1`, and a line without it reads as switch 1 on. A sender from
D-084 on adds `asked=0` or `asked=1` after it (switch 1 on with no
computer to see it; `control-panel.md` s15), and a line without it reads
as 0; a station before D-084 refuses a line that has it. A station
`panel_keeper` starts has `ARM_STATION_FROM_SWITCHES=1` in its
environment, and since D-085 `ARM_STATION_SPLASH_PID=<pid>`, the loading
screen the keeper put up at switch 1, which `run_station.sh --splash`
takes over and the station ends once its windows are up
(`ui/early_splash.py`); the GUI leaves `/run/user/<uid>/arm_station_closed_by_switch`
as it closes after a SHUT DOWN a switch asked for; the keeper reads it,
and removes it, at the close (`panel/keeper.py`). **No pattern flashes
three times a second or more** (`panel/startup.py`'s
`MOST_FLASHES_PER_S`; the fastest is 0.4 s a cycle), for the reason
`Blink.msg` gives the room's strips.

**Switch 6 is SCREEN MODE** (D-079, `control-panel.md` s13). The GUI reads
it out of `/station/panel/joy` too: on, it freezes the arm on
`/arm_teleop/set_halted`, and the panel's sticks and two buttons drive the
GUI's own windows instead of the on-screen controls, so nothing of the
panel reaches `/joy`: there even the freeze button's press is kept off it,
and the arm simply stays frozen. THE SCREEN IS IN CHARGE, behind the
PIN, is the panel's off: its sticks, buttons and switches ignored, its
freeze never.

**`/station/code/joy` is a Scratch program, the same way round again**
(D-050). `block_bridge` takes TurboWarp's blocks over a WebSocket on
`localhost:8000`, from TurboWarp's Origin only (and serves the blocks
file itself there over plain HTTP, `block-coding.md` s9.6), and publishes what each
block holds: the Move axes, the gripper, and GO HOME and Point the head as
presses. Its `running` button is held only while TurboWarp is connected,
`/station/code/enabled` is true and, where the real arm is possible,
`/station/arm/power` is `ON_SCREEN`; the GUI also ignores it unless its
BLOCK CODE is on and the controls fly the screen arm. Only the GUI
subscribes, as a third gamepad layout. Not `/joy`, for D-027's reason. The
WebSocket's messages are in `blocks/node.py`'s docstring; it is not ROS.

**`/station/lights/scene` is the room's lighting, and the first topic of an
`arm_interfaces` type** (D-030, which overturned D-003). Unlike the power
requests it **is latched**: a scene is state, not a request, sending it twice
changes nothing, and the `lights` node must pick it up again after a restart.
Each `StripLight` names a strip by its id in the machine's `lights.toml`; an id
the machine lacks is ignored, and a configured strip the scene does not name is
off. Brightness is 0-1 as the eye sees it; the node maps it through
`lights.toml`'s curve. A blink interval under 0.5 s is never sent (seizure
safety). `/station/lights/state` is one code from `lights/plan.py`:
`NOT_CONFIGURED` (no `lights.toml` or no password), `OFFLINE`, `ONLINE`, and
where `lights.toml` names a plug, `POWERING_ON`, `POWERING_OFF`, `OFF`,
`FAILED_ON`, `FAILED_OFF`. `ONLINE` means the ESP32 answers and has what was
last asked for, which is also true before anything has been asked.
`run_station.sh` starts the node where `~/.config/arm_station/lights.toml`
exists, with `power_on_start:=true`: a plug that reads off is switched on, as
the arm's and camera Pi's are (D-026). **`/station/lights/power_request` is
never latched**, for the arm's reason: a replayed "off" would darken the room
each time the node restarted. Off reports `POWERING_OFF` and then `OFF` only
on the plug's SUCCESS, which is SHUT DOWN's test for a device (D-025); SHUT
DOWN sends it as its last step, after the cameras (2026-10-13), and only
where `lights.toml` names a plug: the shell is fed the lights' reports only
then, and a node reporting `NOT_CONFIGURED` is left out of the run.
`test_lights.py` holds the node's rules, `test_station_shutdown.py` the order.

**`/station/sound/*` is the station's sound** (D-033), on the lights' pattern:
the GUI says what should be heard and the `sound` node owns the sound output
(invariant 5). **The song is latched**, being state ("this should be playing"),
and the node ignores the song it is already playing, so a repeat never restarts
it. It is a plain path, one value and no structure (invariant 2); the node plays
only a file inside `$ARM_STATION_DATA` with a song's extension, since any node
on the graph can publish there. **The words to read, and STOP, are never
latched**: replayed to a restarted node they would read out a page nobody
asked for. `/station/sound/state` is one code from `sound/state.py`:
`NO_VOICE`, `READY` or `SPEAKING`; the LISTEN buttons are drawn from it alone,
hidden on `NO_VOICE` (and with no node at all), STOP on `SPEAKING`. While the
voice reads, the node turns the music down and brings it back after.
**The Volume slider's level is latched too** (2026-11-11), and scales every
one of those levels together; the machine's own output volume is never
touched (`sound.md` s11).
`run_station.sh` starts the node on every machine. Everything plays to the
machine's default output, so headphones in the jack take over from the speaker
with nothing in the station knowing. `test_sound.py` holds the node,
`test_sound_station.py` the GUI's side; `docs/sound.md` has the rest.

**The same node plays the tagged objects' sounds** (D-062). It hears
`/cameras/<id>/tags` from every camera (a tag seen once is heard), reads
where each is from `/objects` by `tag_id` (and, for a thing `/objects` has
not placed, roughly from `/objects/vicinity`, which pans its sound but
gives it no distance, D-073), and where the arm's tool is from
tf (`tcp` in `base_link`); which objects have a sound it reads straight from
their `object.json` files (section 6). The GUI says three things: which
card a scan has open (latched, `-1` once it closes, sent again at every
scan so a second scan replays the sound), whether Options has muted them
(latched), and that a mission opened or closed (a request: a restarted node
has heard nothing anyway). Each is one value, no structure (invariant 2).
`docs/sound.md` s9 has the rules and the levels; `test_object_sounds.py`
and `test_object_sounds_station.py` hold them.

**`/station/attention` is the teacher's call** (D-034). The GUI publishes true
when MISSION ACCOMPLISHED comes up and false when it is left, and false once
at start. Only on a change: it is state, so **latched**, for the same reason
as the lights' scene. Whatever lights up for the teacher is a node of its
own (invariant 5), not built yet; nothing subscribes today. A light that
needs more than on and off is the signal for an `arm_interfaces` message
(invariant 2), not a second meaning for this Bool. The finished page's PLAY
LUNAR LANDER starts a game in its own process and needs no topic at all:
`docs/lander.md`. `test_lander_station.py` holds both. Since D-079 the
station also writes the control panel to the game's stdin while SCREEN
MODE is on, one line a panel message, `PANEL lean=<-1|0|1> rocket=<0|1>
press=<0|1> back=<0|1>` (`lander/launcher.py`'s `panel_line`), never
waiting on it; `test_screen_mode.py` holds it.

**`/station/sim_scene` is the open mission's simulation scene** (D-038). The
GUI publishes the mission's `sim_scene` from the moment it opens until it
closes, `''` when it closes, and `''` once at start. **Latched**, because it
is state, and the twin that shows it is started later, whenever the
SIMULATION switch is flipped. A plain name, one value and no structure
(invariant 2); a scene's contents live in its file, never on the topic.
`twin_scene` (started with every twin, `twin.launch.xml`) adds that scene's
platforms and blocks to the twin's Gazebo and plays them; a name it has no
file for is logged and shown as the default. The same name opened twice
starts the scene over, because closing in between published `''`. Nothing
else subscribes. A full simulator (`run_sim.sh`) shows its own world, not
the scene: the twin is not started there. `test_sim_scene.py` holds the
GUI's side, `arm_gazebo/test/test_sim_scenes.py` the scenes and their rules.

**`/station/sim_scene/state` is that scene as it stands** (D-050), for
block code: `twin_scene` sends an `arm_interfaces/SceneState` - each
platform's and block's centre, turn, size and colour, the held block, the
goal and its tower - whenever any of it changes and at least once a
second, so a reader can tell a twin that has gone (`block_bridge` gives up
on one after 3 s). Structured, so a message, not a string (invariant 2).
`/station/sim_scene/reset` asks `twin_scene` to build the scene again,
which puts the blocks back; `SceneState.generation` counts the builds, so
the asker can see it done. **`/station/sim_scene/edit` changes the scene as
it plays**: block code's world blocks. An edit changes the scene itself,
so a reset builds the edited one; `restart` reads the file again. With no
mission open, the first `add` starts a scene called `own`. Light and
flashlight are the twin's alone: nothing here reaches the room's lights.
**`/station/sim_scene/look` is how the twin's world looks**: every part
Gazebo draws that `SceneState` does not list - the background's scenery,
the sky, the ground, the floor grid, each thing's decoration (a
spaceship is all parts) - and whether the walls are drawn. Latched and
sent only on a change, as it is up to some 500 parts. Block code's stage
draws the same parts, so TurboWarp shows what the SIMULATION views show.

`DiagnosticStatus` field usage, which is the whole reason no custom message was needed for health:

- `name` — subsystem: `arm`, `controllers`, `input`, `cameras/<id>`
- `level` — `OK` / `WARN` / `ERROR` / `STALE`
- `message` — **a stable code** from `health/codes.py`, e.g. `ARM_NOT_RESPONDING`
- `values[]` — `KeyValue` detail: `age_s`, `controller_state`, `device`

The code in `message` is the seam. Kid-facing text is **never** transmitted — it is
looked up locally from `resources/student_logs.yaml`, so wording can change without
touching a node, and the teachers' manual stays in sync via `manual`: the title of
the manual page that covers it (a page number until 2026-11-22, when the manual
turned out to be a website with no page numbers).

**`/objects`, `arm_interfaces/SceneObjects` (D-053).** Every object the arm
may pick up or put something on, in base_link, the whole list in each
message, from whoever knows: `arm_gazebo/scripts/sim_objects.py` from the
twin's `SceneState` on the screen arm; `arm_vision`'s `tag_objects` from
the cameras' printed tags on the real arm. **One at a time, by
`/station/arm/power`**: while it reads ON or ON_PARKED only `tag_objects`
publishes, otherwise only `sim_objects` (with no `arm_power` at all, as
under `run_sim.sh`, `sim_objects`). An empty list is nothing known; a quiet
topic is no feeder. The assisted planner goes only to what this says; a step to a thing only on
`/objects/vicinity` sends the arm to look for it with the arm camera first, never to it (D-075). The station's bridge draws it on
`/station/objects/markers` for the ARM VIEW. `docs/assisted-mode.md`.

## 4. New contracts the station consumes

All implemented in `cartesian_teleop.py` — `blocked` in P1, the `set_*` topics in P3
(2026-09-20). Every one calls the same private setter the existing `/joy` handler
calls, so the toggles keep working unchanged and no piece of state has two owners.
Held up by `arm_teleop/test/test_set_topics.py`.

| Topic | Type | Meaning |
|---|---|---|
| `/arm_teleop/set_mode` | `std_msgs/String` | absolute mode set; invalid values ignored with a warning |
| `/arm_teleop/set_heading_lock` | `std_msgs/String` | `none` / `ground-parallel` / `ground-facing`. A lock is taken only in HEAD: asked for in any other mode, or before the first joint state, it is refused with a warning and nothing is published (2026-10-15; it used to be remembered). A switch that re-asserts its position should do it in HEAD only |
| `/arm_teleop/set_gravity_lock` | `std_msgs/Bool` | Nothing on the station sends it since 2026-10-15: its "Stay upright" switch is gone, and `ground-parallel` levels the moves itself. The keyboard's `g` still toggles it |
| `/arm_teleop/set_enclosure` | `std_msgs/Bool` | |
| `/arm_teleop/set_halted` | `std_msgs/Bool` | absolute: true freezes, false lets go. **The GUI publishes it since D-079**, for the control panel's SCREEN MODE (`bridge.request_halted`): on freezes, off lets go of a freeze SCREEN MODE made. Answered on `/arm_teleop/halted` |
| `/arm_teleop/set_contact_stop` | `std_msgs/Bool` | whether a `HARD` on `/arm/contact` holds the arm and latches the halt: true unless the station's Options say otherwise (D-066, amended 2026-11-11). **Transient-local at both ends**, unlike the other `set_*` topics, because every SWITCH TO REAL ARM starts a teleop after the station has sent it. Answered on `/arm_teleop/contact_stop` |
| `/arm_teleop/contact_stop` | `std_msgs/Bool` | **published by** `cartesian_teleop`, transient-local: the stop in force, true at start. The supervisor reads it to choose `ARM_PUSHING_HARD` over `ARM_HIT_HARD` |
| `/arm_teleop/set_door_stop` | `std_msgs/Bool` | whether the enclosure's door holds the real arm: true unless the station's Options say DOOR SENSOR OFF (D-061, amended 2026-11-30). **Transient-local at both ends**, as `set_contact_stop`. Answered on `/arm_teleop/door_stop` |
| `/arm_teleop/door_stop` | `std_msgs/Bool` | **published by** `cartesian_teleop`, transient-local: whether the door's hold is switched on, true at start |
| `/arm_teleop/door_frozen` | `std_msgs/Bool` | **published by** `cartesian_teleop`, transient-local, at start and on each change: true while the door holds the arm (`door_freeze` on, the sensor on, `/station/door/state` not `CLOSED`). `gripper_teleop` holds the jaws on it as on `/arm_teleop/halted`; the GUI logs it. Only the real arm's teleop ever says true |
| `/arm_teleop/set_speed` | `std_msgs/String` | `slow` / `normal` / `fast` / `fastest`. The station's "Speed" row sends `/joy` buttons 15-17, and 19 for Fastest (2026-10-28), instead, as the lock row sends 0-2; this is for scripts and missions. Added 2026-10-07 |
| `/arm_teleop/select_joint` | `std_msgs/String` | a joint name, a **request**. Existed before the station for `joint_edit_markers`; the "Pick a joint" buttons use it too. Also switches the arm into JOINT_EDIT. Unknown names are ignored with a warning. Answered on `/arm_teleop/selected_joint` |
| `/arm_teleop/blocked` | `std_msgs/Bool` | **published by** `cartesian_teleop`, transient-local; true when the enclosure guard refuses a move — see below |
| `/arm_teleop/blocked_by_self` | `std_msgs/Bool` | **published by** `cartesian_teleop`, transient-local; true while `blocked` is and the self check, not the walls, refused the move (2026-12-04) — see below |
| `/arm_teleop/set_park` | `std_msgs/Empty` | SET REST POSE (D-035): a **request**, volatile, never latched. Make where the arm is now PARK's pose for what is fitted; answered on `/arm_teleop/park_result` |
| `/arm_teleop/park` | `sensor_msgs/JointState` | **published by** `cartesian_teleop`, transient-local: PARK's pose in force, by joint name; empty when there is none (mock, Gazebo). GO TO REST POSE is shown only while it has one |
| `/arm_teleop/park_result` | `std_msgs/String` | **published by** `cartesian_teleop`, volatile: what a `set_park` came to, one word from `PARK_RESULTS` (`SET`, `NO_STORE`, `MOVING`, `NO_POSITION`, `NO_HOME`, `OUTSIDE_LIMITS`, `NOT_SAVED`; `PATH_TOO_LOW` until 2026-11-30). `arm_power` re-reads its park pose on `SET` |
| `/arm_teleop/set_home` | `std_msgs/Empty` | SET HOME (D-044): a **request**, volatile, never latched, as `set_park` is. Make where the arm is now HOME's pose for what is fitted; answered on `/arm_teleop/home_result` |
| `/arm_teleop/home_result` | `std_msgs/String` | **published by** `cartesian_teleop`, volatile: what a `set_home` came to, one word from `HOME_RESULTS` (`SET`, `NO_STORE`, `MOVING`, `NO_POSITION`, `OUTSIDE_LIMITS`, `OUTSIDE_WALLS`, `INTO_ITSELF` since 2026-11-30 (two of the arm's parts overlap there, `LinkHull.check_self`), `NOT_SAVED`; `PATH_TOO_LOW` until 2026-11-30). Nothing else listens: `arm_power` never uses HOME |
| `/arm_teleop/scan_result` | `std_msgs/String` | **published by** `cartesian_teleop`, volatile: what a press of SCAN (`/joy` 22) came to, one word from `SCAN_RESULTS`: `STARTED`; `NO_LIDAR`, `NO_POSITION`, `OUT_OF_REACH`, `OUTSIDE_WALLS`, `INTO_ITSELF` or `NO_WAY`, each with nothing moved; `STOPPED`, the guard ending one partway. Since 2026-12-04 (`lidar.md` s22). The GUI puts every word but `STARTED` and `NO_LIDAR` in the MISSION LOG |
| `/arm_teleop/gripper_state` | `std_msgs/String` | **published by** `gripper_teleop`, transient-local: what it is doing to the jaws' command, one word from `GRIPPER_STATES` (`OPENING`, `CLOSING`, `IDLE`), sent when it changes, and `IDLE` as it starts. The command, not the jaws: CLOSE held on jaws already round something says `CLOSING` until the command reaches closed, then `IDLE`. The station lights OPEN or CLOSE from it while a gripper is fitted, and puts both out while `/station/arm/power` is BUSY (2026-11-21) |

**ARM POSES** (D-044) is one menu in the ARM VIEW, shown while
`/station/arm/power` is `ON` or `ON_PARKED`: GO HOME, GO TO REST POSE, then
SET HOME and SET REST POSE (D-035), each SET behind the PIN and a yes that
names the tool. GO HOME is HOME, `/joy` button 10, and GO TO REST POSE is
PARK, `/joy` button 18, both pressed through the panel like every press
(invariant 4); GO TO REST POSE is greyed while `/arm_teleop/park` is empty.
SET REST POSE publishes `set_park`; `cartesian_teleop` takes the arm's
measured pose, checks it (the joint limits, and not deeper under the floor
than the arm can lie), saves it and answers. SET HOME publishes `set_home`,
and teleop does the same for HOME: the joint limits, and every link inside
the walls (HOME is guarded). Until 2026-11-30 both also checked PARK's
straight line from HOME into the rest pose; PARK plans its way down instead
now when that line would dip (D-044). Held up by
`arm_teleop/test/test_set_park.py`, `test_set_home.py` and `test_rest_pose.py`.

`/arm_teleop/blocked` is **state, not an event**: it answers "did the enclosure
stop the last move that was asked for?" and is published only when that answer
changes. What counts, as implemented in `cartesian_teleop._set_blocked`:

- **True** when every attempt at a commanded move was refused by the enclosure,
  *or* the EE box clamp cut the move short. The clamp is the common case. Leaning
  on a key toward a wall puts the target *on* the wall, IK solves it cleanly, and
  nothing is ever rejected.
- **False** when a move gets through unclamped, when the arm stops for a reason
  of its own (a joint stop, running out of reach), or when the enclosure is
  switched off.
- **Unchanged** on ticks that command nothing. Letting go of the key leaves the
  arm where the wall stopped it, so the answer stays true.
- A large step the body guard refused does **not** count if a smaller one got
  through. That is the arm slowing into a wall, and it is still moving.

The supervisor reports it as `ARM_AT_WALL` (WARN) in the `arm` subsystem, below
`ARM_STOPPED`. See D-013.

`/arm_teleop/blocked_by_self` (2026-12-04) says which test refused. It is
true while `blocked` is true and the refusal was teleop's self check
(`LinkHull.check_self`, the arm's own parts), and false otherwise. That
includes a planner finding no way at all (HOME, SCAN, PARK), which cannot
say which test stopped it. It is published before `blocked` changes. The
supervisor reports a hold with it true as `ARM_INTO_ITSELF` (WARN), at
`ARM_AT_WALL`'s rank, in its place. Held up by `test_assessment.py`,
`test_head_mode.py`'s `blocked` section and `test_self_collision.py`.

All are idempotent and safe to re-send. The existing latched state topics are the
confirmation channel — the GUI never assumes a set took effect, it waits to see it.

**`/arm/contact`** (`arm_interfaces/ArmContact`, D-036) is not teleop's: the
real arm's bridge, `mycobot_bridge`, publishes it, transient-local, from the
servos' own replies. It was off by default from 2026-10-13, saying `OFF`
once and nothing more (D-036), and D-066 switched it back on on
2026-11-10. How it is decided is in
`docs/mycobot-hardware.md` section 14. Its `level` is
`OFF` (no servo-bus stream, so not watching), `NONE`, `CONTACT` or `HARD`;
`HARD` also carries `hold_name`/`hold_position`. Nothing publishes it on
mock hardware or in Gazebo. The GUI hears it too, since D-072, for the
panel's light C, which blinks fast while it says `CONTACT` or `HARD` on
the real arm. The supervisor reports `CONTACT` as
`ARM_TOUCHING` and `HARD` as `ARM_HIT_HARD`, both ERROR (red), above
`ARM_STOPPED` and `ARM_AT_WALL`, and neither while `/arm_teleop/mode` is
`PARK`. `cartesian_teleop` reads it too, volatile, and on `HARD` holds the
arm and latches the halt, unless `/arm_teleop/set_contact_stop` has said
false (the station's Options, D-066 amended 2026-11-11): then it only logs
the hit, and the supervisor reports `HARD` as `ARM_PUSHING_HARD`, red,
with no word of a stop. Held up by `arm_station/test/test_assessment.py`,
`test_contact_stop.py`, `arm_teleop/test/test_arm_contact.py` and
`arm_hardware`'s `test_mycobot_bridge_contact.py`.

**`/magnet/command` and `/magnet/state`** (`std_msgs/Bool`, D-037) belong to
the electromagnet end effector, and neither is the GUI's. `magnet_teleop`
turns `/joy` button 14 and axis 9 into `/magnet/command`, so input still
arrives only through `/joy`; `magnet_driver`, the one owner of the magnet's
ESP32, publishes `/magnet/state`, transient-local, **only from the board's
own answers**. Nothing on it means no answer yet, which is not the same as
off. On mock hardware and in Gazebo its `fake` backend echoes the command.
Since D-059 the GUI reads it to light CLOSE (Magnet on), and since D-057
`twin_scene` reads it (a magnet
that is on picks the simulation's blocks up; nothing heard counts as off)
and so does `block_bridge` ("turn the magnet on" is done when it says so).
`arm_power`, the power node, publishes one
`/magnet/command` false in TURN ARM OFF and SHUT DOWN, once the arm is
parked and before the stack stops, and listens for `/magnet/state` to say
so (D-037). `docs/electromagnet.md` section 7; held up by
`test_magnet_teleop.py`, `test_magnet_driver.py` and `test_magnet_relay.py`.
`/magnet/reverse` (`std_msgs/Float32`, seconds, D-059) is `magnet_teleop`'s
too, for CLOSE double-clicked; the board ends a reverse by its own clock,
and `/magnet/state` is true while it lasts. On the real arm (D-058)
`magnet_driver` hands commands and reverses to `flashlight_driver`, the
shared ESP32's one owner, on `/magnet/board/command` and
`/magnet/board/reverse`, and passes `/magnet/board/state` on.

**The flashlight (D-056)** is the GUI's, not `/joy`'s: it moves nothing, and
its slider holds its level. `/station/flashlight/level` is the slider's,
which `twin_scene` (the screen arm's spotlight) follows whichever arm is
flown; `/station/flashlight/real_level` is what the real light should show,
the same while the real arm is flown and dark otherwise (the user,
2026-11-02), which `flashlight_driver` (the only owner of its ESP32)
follows. Block code's flashlight on/off, through `/station/sim_scene/edit`,
shares the spotlight, whichever came last winning. `docs/flashlight.md`; held up by `test_flashlight.py`,
`test_flashlight_driver.py`, `test_flashlight_relay.py` and `test_twin.py`'s
spotlight section.

**The enclosure door (D-061)** is read by the flashlight's ESP32 and said by
`flashlight_driver` on `/station/door/state`. The GUI keeps its own copy of
the topic and words (`arm_station/door.py`) and logs each change. Since
2026-11-30 (D-061, amended) the real arm's `cartesian_teleop` holds the arm, and `gripper_teleop` the
jaws, while `/station/door/state` is anything but `CLOSED`: `OPEN`,
`UNKNOWN` (the board silent, or still starting after TURN ARM ON) and
nothing heard yet alike (the user chose UNKNOWN to hold too, 2026-11-30).
HOME, PARK and a SCAN under way are cancelled as it holds, and refused
while it holds, so shutting the door never sets the arm off by itself: it
waits to be driven. The screen arm is never held. Only the real arm's
launch passes `door_freeze`, and `arm_stack.sh` only where
`flashlight.toml` exists (no board, nothing could say the door is shut).
Teleop says it on `/arm_teleop/door_frozen`, and the MISSION LOG shows THE
ARM WAITS FOR THE DOOR, then THE ARM CAN MOVE AGAIN. **DOOR SENSOR OFF**,
in the mission list's Options behind the PIN ("Don't stop the arm when the
door is open"), is for a broken sensor: kept in
`~/.config/arm_station/door_sensor` and sent latched on
`/arm_teleop/set_door_stop`, as the contact stop's switch is.
`docs/flashlight.md` s10; held up by `test_door.py`, `test_door_sensor.py`,
`arm_teleop`'s `test_door_freeze.py` and `test_gripper_teleop.py`,
`test_flashlight_driver.py` and `test_flashlight_relay.py`.

## 5. Camera contract

Every camera, in every source mode, publishes the same shape. Downstream cannot tell
which source produced it — the same trick `camera.launch.xml` already uses for the
wrist camera.

```
/cameras/<id>/image_raw          sensor_msgs/Image           \  exactly ONE
/cameras/<id>/image_raw/compressed  sensor_msgs/CompressedImage /  of these two
/cameras/<id>/camera_info        sensor_msgs/CameraInfo      always
frame_id:  <id>_optical_frame
```

**`camera_info` is always published. Exactly ONE of the two image topics is
guaranteed, and the camera's `transport` says which** (`raw` | `compressed`, D-017).
This listed both as though both always exist, which was never true of any real
driver: `v4l2_camera` publishes raw and cannot produce JPEG at all, `usb_cam` in
`raw_mjpeg` publishes compressed and no raw topic. The other topic appears only if
something republishes it.

Getting this wrong is silent, which is why it is spelled out: `camera_info` keeps
arriving either way, so a station subscribed to the wrong topic shows **WAITING**
forever — "coming back on its own" — rather than STANDBY.

`<id>` is a logical name (`overhead`, `front_left`, `wrist`), declared in
`arm_description/config/cameras/cameras.yaml` along with its per-camera `source`
(`sim` / `usb` / `net` / `render`, the last a picture a node draws from other topics: the lidar's views, `docs/lidar.md`), its **`transport`** (`raw` / `compressed`) and, for USB, its
**`/dev/v4l/by-path/` port path** and optionally its own **`image_width` and
`image_height`**, which beat the capture launch's one size for every camera
(since 2026-11-05: the corner cameras have no 1600x1200, `camera-pipeline.md` s7).
A usb camera's **`host`** (since 2026-11-16, D-071) says which machine it is
plugged into: `pi`, the default, whose camera service starts it, or `jetson`,
the arm's, relayed by `arm_hardware`'s `jetson_cameras` on the station host.
Its port path is that machine's, and one on the Jetson gives its own size.
The topics are the same either way.
Both readers ignore keys they do not know. So a station built before then
reads the new file (the registry at `80949f2~1` loaded all six cameras,
tried 2026-11-05), and a size misspelled in both names (`width` and
`height`, say) is ignored too, leaving the camera at the launch's size.
One name of the two misspelled is refused.

Each camera also has a **`group`**: `cameras` (the default, the exhibit's own
cameras, real or stand-in), `simulation` (views that exist only inside Gazebo,
D-019) or `lidar` (what the lidar has measured, D-054: `arm_lidar`'s drawings,
which must be `source: render`, subscribed only while the cameras window shows
that side). A `simulation` camera must be `source: sim`, and it gets its own `sim_`
id rather than sharing a real camera's. The sim and the camera Pi share a ROS
domain, so a shared id would put two cameras' frames on one topic. The group
changes nothing about the topics; the station uses it to choose which feeds to
subscribe to. The `simulation` views come from a full sim when one runs, and
otherwise from the station's twin (D-019). Either way the topics are the same,
and the twin publishes nothing else: in particular no `/clock`.

`source` and `transport` are **orthogonal**: a networked camera may be compressed, a
USB one may be raw. The one combination refused at parse is `sim` + `compressed` —
the Gazebo bridge only ever publishes raw images, so it could never produce a picture.

One field, two readers: `arm_bringup/launch/cameras.launch.py` picks the driver from
`transport`, and the station picks its subscription from the same field, so producer
and consumer cannot drift apart. That is the argument `joy_contract.yaml` already won.

Bind cameras by port path, not `/dev/videoN` and not USB serial — the numbering is
not stable across boots and Arducams frequently share a serial number. Physical hub
port = logical camera name.

**Liveness is judged from `camera_info` age, not image age.** Same publisher, same
rate, ~200 bytes, and no JPEG decode cost on the Pi.

**Printed tags in a camera's pictures (D-042).** `arm_vision`'s `tag_detector`,
one per camera, adds two topics beside the camera's own. Since D-052
`run_station.sh` starts one for each `usb` or `net` camera in the `cameras`
group, and the GUI subscribes to `tags` with that camera's pictures, to
outline them on its tile:

```
/cameras/<id>/tags        arm_interfaces/TagDetections   one per picture looked at, EMPTY when none in view
/cameras/<id>/tags/image  sensor_msgs/Image (rgb8)       the picture with outlines; drawn only while subscribed
```

Its catalog is `tags.yaml` plus the teachers' objects (section 6), re-read
whenever an `object.json` changes. Teachers' tags are 1-499; `tags.yaml`'s
are 500 up, and win a clash.

**The simulation's views publish `tags` too** (D-062): `arm_gazebo`'s
`sim_view_objects`, from the twin's truth, for every scene thing that
carries a tag (`SceneState.tags`), seen whole and at least 1/40 of the
picture's width across. The corners are the box round its outline, the
pose its centre in the view's optical frame, `size_m` 0. So a SIMULATION
tile outlines it and scans it, and the sound node hears it, as a real
camera's printed tag.

**Drawn views of the tagged objects (D-064).** `arm_station`'s
`object_radar` publishes `/cameras/<id>/image_raw` and `camera_info` for
`radar` and `sound_finder` (group `cameras`) and `sim_radar` and
`sim_sound_finder` (group `simulation`), all `source: render`, drawn from
`/station/sound/heard`. `camera_info` goes out only while `/objects`
arrives, so the tiles are live exactly while something says where things
are; a picture is drawn only while subscribed. The simulation group takes
`render` as well as `sim` for this (the registry's rule), never hardware.
The `sim_` pair went into `cameras.yaml` once an `arm_station` that allows
it was installed (2026-11-06, `sound.md` s10). A drawing is never Gazebo's:
the twin neither renders nor bridges one (`test_twin.py`), and the sound
node hears the tags of lenses only (`heard_cameras`).

**A drawn view of the arm's shake (D-065).** `arm_station`'s `shake_view`
publishes `/cameras/shake/image_raw` and `camera_info`, group `cameras`,
`source: render`, drawn from `/station/vibration`. `camera_info` goes out
only while that arrives, so the tile is live exactly while the
flashlight's board answers; a picture is drawn only while subscribed. No
`sim_` twin: the sensor is on the real arm. Since D-067 it draws
`/station/imu` instead whenever that arrives, and either keeps it live.

Each `TagDetection` is a tag's number, its corners in printed order, its size
in pixels and, only with a calibrated `camera_info` and a size in
`arm_vision/config/tags.yaml`, its pose in `<id>_optical_frame` with
`reproj_px` and `ambiguity` (above 0.3, do not lean on its tilt). What a tag
is ON is not in the message: listeners look the number up.
`docs/fiducial-tags.md`.

## 6. Where files live

| What | Where | Why |
|---|---|---|
| Teacher-authored missions | `${ARM_STATION_DATA:-$HOME/.local/share/arm_station}/missions/<id>/` | survives `colcon build`; one dir per mission so edit/delete are atomic and a corrupt mission cannot take out the list; copyable to another trailer on a USB stick |
| Deleted missions | `$ARM_STATION_DATA/trash/` | children plus a delete button |
| Teachers' tagged objects (D-052) | `$ARM_STATION_DATA/objects/tag_<NNN>/object.json`, its `picture.<ext>` and its `tag.pdf` | teacher content, made in OBJECTS AND TAGS; one folder per object, saved atomically as missions are. `tag_detector` reads each `object.json`'s `tag` and `size_mm` (the measured size) and nothing else; its other fields are the station's. For assisted mode it may carry a `model.<stl|obj>` and `model_file`, `model_units`, `model_size_mm` and `model_centre_mm` (x, y, z: the bounding box's size and centre, mm, in the model's own axes), and where the tag is on that box: `tag_face` (top +Z, bottom -Z, front -Y, back +Y, left -X, right +X), `tag_up` (which face beside it the tag's printed top points to; '' for the usual: top for a side, back for the top, front for the bottom) and `tag_offset_mm` (the tag's centre from the face's centre, mm right and up as seen looking at the tag). `arm_vision/placement.py` defines them; `tag_objects` reads them. Files from before 2026-10-29 lack the last three and read as centred, the usual way. Since D-062 it may carry a `sound.<ext>` (a song's kinds) and `sound` and `sound_near` (heard before a scan; true when missing), read by the `sound` node without opening the store. Deleted ones go to `trash/object-tag_<NNN>-<stamp>/`, and their numbers are not given out again |
| Seed objects (D-062) | `src/arm_station/arm_station/objects_seed/tag_<NNN>/` | **copied out** once each into the objects above, as seed missions are, and never over a number a teacher's object has, live or deleted; `$ARM_STATION_DATA/seeded_objects.txt` remembers them. 497-499: the Sound Hunt scene's three machines, their sounds made by `scripts/make_seed_object_sounds.py` |
| Whether the objects' sounds are muted | `~/.config/arm_station/object_sounds` | `muted` or `on`; no file is on. Options, behind the PIN (D-062) |
| Seed missions | `src/arm_station/arm_station/missions_seed/` | **copied out** on first run, never read in place |
| Window layout prefs | `~/.config/arm_station/station.toml` | per-machine, not per-checkout |
| A mission's song | `$ARM_STATION_DATA/missions/<id>/music/<name>` | copied in by the editor, one per mission (D-033), and one more for its finished page (2026-11-11) |
| Songs for between missions | `$ARM_STATION_DATA/music/` | teacher content; Options adds to it, or a grown-up copies songs in |
| Which song plays between missions | `~/.config/arm_station/idle_music` | a file NAME in the folder above, or empty for none |
| Whether the music is muted | `~/.config/arm_station/music_mute` | `muted` or `on`; no file is on. Options, behind the PIN (D-033, amended 2026-11-18); the `sound` node reads it as it starts |
| Lunar Lander's high scores and Space Cadet count | `$ARM_STATION_DATA/lander/scores.json` | the children's, so it survives a rebuild like the missions; Options clears it behind the PIN, keeping `scores.cleared.json` (D-034) |
| Rest poses and homes set with SET REST POSE and SET HOME | `~/.config/arm_station/rest_poses.yaml` | per-machine, one per tool, in `mycobot_teleop.yaml`'s shape; wins over it. Rest poses under `park_positions*`, homes under `home_positions*` (D-044). Written by `cartesian_teleop` (its `park_store`, named by `arm_stack.sh` for the real arm only), read by it, and the rest poses by `arm_power` (D-035) |
| Simulation scenes a mission can name | `src/arm_gazebo/config/sim_scenes/<name>.yaml`, installed with `arm_gazebo` | code, not teacher content: a scene's numbers are checked against what the arm can reach (`test_sim_scenes.py`), so a new one goes through the repo (D-038) |
| LED strip settings | `~/.config/arm_station/lights.toml` | per-machine: which strip is which, and the brightness curve, tuned inside the enclosure. Example: `docs/led-strips/lights.example.toml` |
| The rviz config the arm view loads | `src/arm_description/rviz/station_arm.rviz`, reached through the install tree's symlink | **src, never install** — see invariant 1. Not `view_arm.rviz`: that one's joint-edit rings drive the arm without `/joy` (invariant 4, D-018) |

Mission schema, `schema_version: 7` (2026-11-11; version 6 had no
`complete.music`, version 5 no `waypoints`, version 4 no `sim_scene`,
version 3 no `lander_game`, version 2 no `music`, version 1 no `lighting`):

```json
{"schema_version": 7, "id": "satellite_panel", "name": "...", "difficulty": 3,
 "visible": true, "created": "...", "modified": "...",
 "briefing": {"image": "images/briefing.png", "text": "..."},
 "steps": [{"images": ["images/steps/01_a.jpg"], "text": "..."}],
 "complete": {"image": "images/complete.png", "music": "music/hooray.mp3"},
 "lighting": {"same_for_all": false,
              "all": {"color": "#FF8000", "brightness": 0.6,
                      "blink": {"enabled": false, "interval_s": 1.0, "fade": false}},
              "strips": {"ceiling": {"color": "#0000FF", "brightness": 0.4,
                                     "blink": {"enabled": true, "interval_s": 2.0, "fade": true}}}},
 "music": "music/space_theme.mp3",
 "lander_game": false,
 "sim_scene": null,
 "waypoints": [{"object": "red_block", "action": "move_to"}]}
```

**`lighting`** (D-030) is `null` unless the teacher gave the mission lighting of
its own; `null` means the station's dim white from `lights.toml`, and a version 1
mission migrates to it. `strips` is keyed by strip id from `lights.toml` and is
kept while `same_for_all` is on, so unticking it brings the per-strip settings
back. A strip the mission does not name gets dim white; a strip the machine does
not have is kept in the file but not lit. Brightness is 0-1 as the eye sees it;
`interval_s` must be 0.5-10, and a mission with a faster blink does not load.

**`music`** (D-033) is `null` for a silent mission, which is what a version 2
mission migrates to. Otherwise one file under `music/`, played on a loop from
the moment the mission opens until it closes: `.mp3`, `.m4a`, `.ogg`, `.oga`,
`.opus`, `.flac` or `.wav`.

**`complete.music`** (D-033, amended 2026-11-11) is the finished page's
song, under `music/` with the same rules, or `null`, which is what a
version 6 mission migrates to. From MISSION ACCOMPLISHED it replaces
`music` on the same latched topic, looped, until the mission closes; with
`null`, `music` carries on. It may name the same file as `music`, which the
folder then holds once.

**`lander_game`** (D-034) is true where the finished page offers PLAY LUNAR
LANDER for the wait for the teacher. False for a new mission, and for every
version 3 mission, which migrates to it.

**`sim_scene`** (D-038) is `null` for the twin's default world, which is what
a version 4 mission migrates to and what every mission made in Options gets.
Otherwise a scene's name, lower case with underscores, published on
`/station/sim_scene` while the mission is open. The editor does not offer it
but keeps it: a teacher's edit of a pre-made mission leaves its scene alone.

Image and music paths are relative to the mission directory. A mission whose `schema_version`
is higher than this build knows loads **read-only and flagged**, never crashing.

## 7. Tests that hold these contracts up

Following `src/arm_gazebo/test/test_enclosure_consistency.py`, which already asserts
on the contents of config files rather than trusting them.

| Test | Asserts |
|---|---|
| `test_student_logs.py` | every code in `health/codes.py` has catalog text, and vice versa |
| `arm_teleop/test/test_head_mode.py`, the `/arm_teleop/blocked` section | the section 4 meaning of `blocked`, against the shipped `enclosure.yaml` |
| `test_config_installed.py` | every `arm_teleop/config/*.yaml` reaches `share/` on install — arm_station reads `joy_contract.yaml` from there |
| `test_joy_contract.py` | `joy_contract.yaml` matches the constants in `cartesian_teleop.py` and `gripper_teleop.py`, in both directions, including the reserved buttons 3-5. `test_keyboard_contract.py` still holds `keyboard_teleop.py` against them by driving the real node |
| `test_control_schemes.py` | every `semantic` in every scheme exists in `joy_contract.yaml`, is an axis in the mode that uses it, and is not one of the reserved buttons |
| `test_control_panel.py` | a released stick centres, a switch is lit only by the arm, and the panel relayouts on `/arm_teleop/mode` rather than on the dropdown |
| `test_joint_picker.py` | the joint buttons list exactly `cartesian_teleop`'s chain joints on the real URDF, `TIP_LINK` matches both launch files, the palette reads the same as `joint_highlight`'s, a press only asks, and the arm's `selected_joint` lights the button |
| `arm_teleop/test/test_joint_highlight.py` | outside JOINT_EDIT only a DELETEALL; every link is tinted by the chain joint that moves it; the selected joint's ring goes around its real axis |
| `test_joy_frame.py` | axes are levels and buttons are edges: a held stick re-reports, a press reports exactly once |
| `test_missions.py` | seed missions validate at the current `schema_version` |
| `test_radar.py` | the radar's ahead is the arm's facing and its left the arm's left; scanned blips green and named, the rest amber "Unknown"; the finder's spike in the middle when faced, to the left when on the arm's left, taller nearer and narrower clearer, wrapping behind; the node is live only while `/objects` arrives and draws once, only for subscribers; the simulation group takes a drawing but never hardware (D-064) |
| `test_object_sounds.py`, `test_object_sounds_station.py` | an object's sound is silent until a camera sees its tag, faint far off, only the nearest louder and clearer, in full once on its card with the rest quiet, quiet after the card closes until scanned again, and muted by Options; a card's sound starts over at each scan and ducks the music; the card, the mute and a mission change reach the node, the card and mute latched; seed objects never take a teacher's number (D-062); a sound on the arm's left is panned left, and the real chain keeps its power at any pan (D-064) |
| `test_volume.py` | the Volume slider holds its level, never reaches `/joy`, sits beside the flashlight's in every mode, and keeps a drag once where it rests; the station sets the kept level before it listens and sends it before the first song; the node scales the music (ducked too), both voices and the objects' sounds by the cube of the level, and starts at the kept one (2026-11-11) |
| `test_music_mute.py` | Options' "Mute the background music" is off until ticked, sits just above the objects' mute and apart from it, needs the PIN, and is kept; the node holds every song at no level while muted, through the voice's duck and the Volume slider, with the song playing on, and starts at the kept tick; the tick is latched, and the station sends it once ROS is up (2026-11-18) |
| `test_sound.py`, `test_sound_station.py` | the song is latched and the requests are not; the node plays only songs inside `$ARM_STATION_DATA`; LISTEN is drawn from `/station/sound/state` alone and a page change stops the reading; GStreamer loaded first does not abort a ROS node (D-033); the finished page's song takes over at MISSION ACCOMPLISHED, and without one the mission's song carries on (2026-11-11) |
| `test_sim_scene.py` | a mission's `sim_scene` migrates from version 4 as null, round-trips, survives the editor, and names a scene `arm_gazebo` has; `/station/sim_scene` is latched, `''` while no mission is open; the cameras window turns to SIMULATION when a scene mission opens, and follows the arm flown: SIMULATION at the first ready and when SWITCH TO SIMULATION lands, CAMERAS when the real arm is connected, once each on the change (2026-10-31); the twin carries the tool by `arm_stack.sh`'s table (D-038) |
| `arm_gazebo/test/test_sim_scenes.py` | the scenes' rules (picked up only by closing jaws, carried, let go upright, stacked, tipped off an edge, a block on the floor sent back); the twin's FK against KDL; each gripper's jaw width against its URDF; every scene file builds, starts its blocks where the arm can take them, and its goal can be reached by IK with the gripper pointing down (D-038) |
| `test_lander_station.py` | MISSION ACCOMPLISHED sets `/station/attention`, latched, and leaving it clears it, told only on a change; `lander_game` migrates from version 3 as false, round-trips, and shows PLAY LUNAR LANDER only where ticked; clearing the high scores asks for the PIN (D-034) |
| `test_lander_game.py`, `test_lander_scores.py`, `test_lander_window.py`, `test_lander_launcher.py` | the game's rules, and an autopilot landing every world; the board and the Space Cadet count; a score saved at GAME OVER or on closing mid-game; one game window, brought forward and closed by the station (`docs/lander.md`) |
| `test_screen_nav.py`, `test_screen_pointer.py`, `test_screen_mode.py` | SCREEN MODE (D-079): where a jump lands and how a held stick repeats (never three a second); the ring and presses on real widgets and on the station's own pages; the freeze sent, kept and let go; the game's PANEL lines read from its stdin |
| `test_set_topics.py` | every `set_*` topic reaches the same private setter its `/joy` button does, and is idempotent |
| `test_p2_demo.py` | the roadmap's P2 demo, executable: author through the picker, hide, search, fly to MISSION ACCOMPLISHED, restart, still there |
| `test_packaging.py` | every file under `resources/` and `missions_seed/` is named in `setup.py`'s `package_data`, so `colcon build` actually installs it |
| `test_camera_registry.py` | `cameras.yaml` parses, every camera gets contract topics regardless of source, no camera binds `/dev/videoN`, liveness comes from `camera_info` age, and `transport` picks the topic the station reads |
| `arm_bringup/test/test_camera_launch.py` | `cameras.launch.py` starts one node per `usb` camera and no two share a name; each `video_device` equals what the registry's own parser computes for the same entry; `transport` picks the driver |
| `test_arm_view.py` | the ARM VIEW drawer retracts to a tab, keeps its handle on its own side, hides rather than rebuilds its body, and hands the freed width to the mission panel |
| `test_rviz_view.py` | the arm view's RViz starts `--fullscreen` on the station config with the right `use_sim_time`, only on X11; its window is matched by class as well as title and withdrawn before it is adopted; a dead RViz is restarted; an X display means the station asks for xcb unless a platform was chosen |
| `test_station_rviz.py` | `station_arm.rviz` has no display or tool that can drive the arm (invariant 4), and otherwise shows exactly what `view_arm.rviz` shows, from the same viewpoint - except its one deliberate look: a black background, the grid disabled, and the `Starfield` display on `/station/starfield`, latched (2026-10-13) |
| `test_starfield.py` | the stars are the same on every start, all sit on the 4-6 m shell, go all the way round, and are one opaque POINTS marker per size class; `test_bridge.py` holds that an RViz started after the bridge still gets them |
| `test_camera_view.py` | STANDBY drops the last frame, WAITING keeps it, `swap`/`promote`/drag move tiles between grid and strip, enlarging does not reorder them, and a tap is not swallowed by the drag threshold |
| `test_camera_pi_power.py` | a restart reads the plug before shutting anything down, is judged by ping, and never cuts power while the Pi answers; a plug that will not switch is tried again, and reading chip-tool's log fails closed; the request topic is never latched; the RESTART button is drawn from the node's report and asks before sending; `shut_down` keeps the same rules and leaves the plug OFF, and `wake` switches on only a plug that is OFF |
| `test_power_cut.py` | two or more devices going silent together, each for two pings, is a cut; one device, one missed ping, silences far apart, a device silent from before, and devices whose power node says it is switching them off are not; a cut lasts until every device in it answers, and its `power` line then says the power is back, so the next cut is logged too (D-080) |
| `test_power_restart.py` | THE POWER WAS CUT shows in both windows over the splash too; RESTART EVERYTHING asks after a yes, and only for what is still off and can be asked; it waits while a device switches, says why one did not come back, and offers itself again; NOT NOW lasts for one cut; the arm coming back on the screen presses nothing (D-080) |
| `test_power_cut_wiring.py` | over ROS, the bridge's RESTART EVERYTHING requests reach `arm_power` and `camera_pi_power`, and the supervisor hears each power node's state on the topic that node publishes (D-080) |
| `test_station_shutdown.py` | SHUT DOWN asks the arm first and the cameras only once the arm is `OFF`; a device counts as off only after its node took the request up; a failure stops the run and leaves the station open; it cannot start while a power node is busy; the page stays up through readiness changes; the cameras' request topic is never latched |
| `test_arm_power.py` | turning the arm off parks it first and judges by ping; power is never cut while its computer answers, never without the arm seen parked, never on a live plug with a silent computer; power-on waits for the serial port, not SSH, then starts a whole new stack; the request topic is never latched |
| `test_arm_power_button.py` | TURN ARM ON / OFF is drawn from `arm_power`'s report, asks before sending, and presses PARK or HOME only on a transition seen live, never on a first (latched) report; HOME only after the operator asked for ON, and an arm the icon switched on is said to be at rest until it goes home |
| `test_gamepad.py` | the F310 layout names only semantics the contract has, in the modes that use them, and each axis it drives has an on-screen control there; every control does what the operator's layout of 2026-10-12 says, per mode and trigger layer; Fly the hand gets nothing; speed and joint steps come from what the arm reports; a held input waits to be let go after a mode or joint change; it starts off, the Logitech button switches it on and off and the MISSION LOG says so, and 0.5 s of silence lets go of everything and switches it off; and all of it reaches `/joy` only through the panel |
| `test_panel.py` | the physical panel's wiring in `panel.yaml` is the one measured on 2026-10-23 (`control-panel.md` s9), pin for pin; every control comes out as its own index, sticks up and left positive; knobs, slider bands and the knob's clicks become held buttons; the layout does what s9's table says in each mode; switch 6 switches it on and off, and the big button freezes whatever switch 6 says and the MISSION LOG says so; a layout naming both or neither switch is refused; the TCP link hands over whole lines, tells the Pi where the knob is on every connection, and says when it drops; and the line `panel_sender.py` writes is the one the station reads |
| `test_startup_switches.py` | the startup switches and lights in the user's words of 2026-11-18 (D-072): each light A-J from what the station reports, no blink at three flashes a second or more, and the Pi blinking at the station's rates; who is in charge of switches 3-5, the panel or the screen, and the screen following the panel while it is; only a turn to off counts for switches 1 and 2, and switch 5 is acted on once per move; Startup switches in the CONTROLS list asks the arm nothing; the screen's switches ask what the screen's own buttons ask and the panel's ask nothing; switch 3 blanks only the real cameras and switch 4 puts the strips dark; the LIGHTS line is the one the Pi reads; and `panel_keeper` starts the station, blanks the screens and powers off only on a move, after the station has closed, and is not swept away by the station's close; since D-085 the screens and a standing loading screen follow switch 1, switch 2 off goes back to the loading screen, and the power-off waits for the screens' command |
| `test_flashlight.py` | the GUI's copy of the flashlight's topics and words matches `flashlight_driver.py`'s source; the slider is in CONTROLS in every mode, holds its level through relayout, release, fold and hide, and sends nothing on `/joy`; the MISSION LOG says connected and not once per change (D-056) |
| `test_door.py` | the GUI's copy of the door's topic and words matches `flashlight_driver.py`'s source; the MISSION LOG says open and shut once per change, nothing for UNKNOWN, and the door again after an UNKNOWN (D-061) |
| `arm_hardware/test/test_flashlight_driver.py`, `test_flashlight_relay.py` | against a fake board on a pty: ONLINE only once it answers, OFFLINE said once; the level kept and sent again after a lost link or a restart; only the latest level sent; the relay refuses all but `LIGHT <0-255>`, `MAGNET ON/OFF/REVERSE`, `STATE` and `DOOR`, writes nothing, parses as Python 3.8, imports nothing of the package, and puts the light out however it ends; the door comes from the board's word, is asked for every second, and is UNKNOWN on a lost link or 3 s without it (D-061) |
| `test_log_events.py` | station events (cameras, camera computer, mission steps) reach the MISSION LOG once each, with a time, in the real catalog's words, and never replace the summary line |
| `test_camera_consistency.py` | `cameras.yaml` ↔ xacro camera links ↔ `view_arm.rviz` displays — **not written**, needs the simulator half |
| `test_station_launcher.py` | the `.desktop` `Exec` path exists, and `run_station.sh --check` builds its own ROS environment under `env -i` — a desktop icon reads no `~/.bashrc`; `--check` says whether `install/` is behind `src/`; a start that fails keeps its terminal window until Enter, and `--check`, a run with no terminal, a clean close and a long session's end never do (D-081) |
| `test_install_sync.py` | the icon builds before it sources `install/`, and never under `--check`: when `src/` has a new, removed, edited or newly executable file since its last build, or a package is missing from `install/`, the whole workspace with `--symlink-install`, once for two starts at once; nothing when `src/` is unchanged or only caches changed; a failed build is said and tried again next start; a file changed during the build is built next time (D-081) |
| `arm_vision/test/test_tag_detector.py` | `/cameras/<id>/tags` gets a message for every picture looked at, empty with no tags; a pose only with a calibration for that picture size and a listed size; the transport comes from `cameras.yaml` |
