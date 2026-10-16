# Running on the Raspberry Pi

> STATUS: MIXED — sections 2-6 and 9 are EMPIRICAL (the Pi stack was built and run
> against mock hardware, September 2026; section 9 was measured 2026-09-20) and remain
> correct for a Pi. Section 1 was REVISED 2026-09-22 when the station host changed
> (D-015/D-016). Section 7 records one expectation that was **falsified**, and states
> plainly what is still unmeasured. Section 8 is FORWARD-LOOKING INTENT: none of the
> hardware links exist yet.

The arm stack has two homes now: the WSL2 development machine, where the Gazebo
simulation lives, and a **Raspberry Pi 4B**, which is the robot's own compute.
This is the reference for the second one.

> **Superseded in part, 2026-09-22.** The Pi 4B is no longer the station host.
> RViz froze it (section 7), and D-015 moved the GUI, RViz and the control stack
> to an x86 mini-desktop in the trailer; D-016 reassigned this Pi to camera
> capture. Sections 2-6 and 9 still describe how to build and run the stack on a Pi and
> are still correct for that board — they are simply no longer describing the
> machine the students look at. `docs/camera-pipeline.md` covers its new job.

The short version: `git clone`, `scripts/bootstrap.sh`, `scripts/run_robot.sh`.
Everything below is why, and what to do when that is not enough.

---

## 1. What runs where

**Revised 2026-09-22.** The Pi 4B used to be the box in the middle of this
picture. It is now the camera box, and an x86 mini-desktop is the station.

```
   5x Arducam UVC          ┌──────────────────────┐
   ──► powered USB hub ───►│ Raspberry Pi 4B      │──┐
                           │ MJPEG pass-through   │  │ Ethernet
                           └──────────────────────┘  │
                                                     ▼
  ┌──────────────────────┐   Ethernet   ┌──────────────────┐  internal  ┌────────┐
  │ OptiPlex 5060 SFF    │◄────────────►│ myCobot's Jetson │◄──────────►│ joint  │
  │ Ubuntu 24.04, Jazzy  │              │ vendor OS, NO ROS│   serial   │ boards │
  │ • ros2_control       │              │ • angle relay    │            └────────┘
  │ • cartesian_teleop   │              └──────────────────┘
  │ • RViz + the GUI     │
  └──────────┬───────────┘
             │ USB serial
      ┌──────┴───────┐
      │ Arduino      │◄── physical control panel: buttons, switches
      └──────────────┘
```

Two machines here run ROS 2 — the station and the camera Pi. The myCobot's
onboard computer deliberately does not: it ships a different Ubuntu and a
different ROS, and the way to avoid that question entirely is not to put ROS on
it. It relays joint angles and nothing else. That rule is about *that* board
specifically; the camera Pi runs Ubuntu 24.04 and hosts Jazzy natively.

**Note the Arduino moved with the station.** The control panel plugs into
whichever machine runs `cartesian_teleop`, and that is now the OptiPlex.

**The first link now exists, as of 2026-09-30.** The sentence here used to
read "None of these links exist yet", and the state half of it is now real:
`arm_hardware/mycobot_state_bridge` publishes the myCobot 280's measured joint
angles as `sensor_msgs/JointState`, verified at 25.0 Hz with zero bad reads
against the physical arm. `docs/mycobot-hardware.md` is the record.

**What still does not exist is the command half.** Nothing in this workspace
can make the real arm move through ROS; the only thing that moves it at all is
`scripts/mycobot_jog.py`, a bench instrument that bypasses ROS entirely and
says so. The control stack still runs against `mock_components/GenericSystem`,
which echoes commands back as state. That remains the point of stage one:
prove the build, the control loop, the IK, the teleop and the safety guard all
work before anything can move.

## 2. First-time setup

### 2a. Flashing the card

Raspberry Pi Imager, then: Device **Raspberry Pi 4**, OS *Other general-purpose
OS → Ubuntu →* **Ubuntu Desktop 24.04.x LTS (64-bit)**.

Two of those words are load-bearing and neither is a preference:

- **24.04.** `bootstrap.sh` checks the release codename and aborts on anything
  else. ROS 2 Jazzy has no packages for other Ubuntu releases, so a newer image
  is not "more up to date", it is unusable. Do not work around that check.
- **Desktop**, not Server. Three things here need a real desktop session: RViz,
  `keyboard_teleop`'s pygame window (section 3 — it cannot take key events over
  a plain SSH connection), and the operator station GUI. Server would mean
  installing a desktop environment afterwards anyway.

Sizing, which is not checked by anything and is yours to get right:

| | |
|---|---|
| RAM | 4 GB works; **8 GB is the comfortable number** once GNOME, the ROS stack, RViz and the station GUI are all resident. On a 2 GB Pi 4, use Server plus a lightweight desktop instead. |
| Card | 32 GB minimum, 64 GB comfortable. Ubuntu Desktop alone is ~10 GB before ROS. |
| Long term | For a trailer exhibit that children power-cycle, a **USB 3.0 SSD is far more reliable than any SD card** — SD corruption is the classic Pi kiosk failure. Starting on SD and migrating later is fine. |

First boot runs Ubuntu's own setup wizard (user, locale, network). Then bring
the image up to date before anything else, because a freshly downloaded image is
usually months old:

```bash
sudo apt update && sudo apt full-upgrade -y && sudo reboot
```

### 2b. Then, on the booted Pi

```bash
sudo apt install -y git               # bootstrap.sh installs git too, but you
                                      # need it to clone bootstrap.sh first
git clone https://github.gatech.edu/bdavis382/mr_roboto-capstone-fall26.git ~/arm_ws
cd ~/arm_ws
scripts/bootstrap.sh                  # auto-detects the 'pi' profile on aarch64
```

The clone is GT enterprise GitHub and needs a personal access token as the
password — an account password will not work.

`bootstrap.sh` adds the ROS 2 apt repository (a fresh Pi has no
`ros-jazzy-*` packages available at all), installs ROS, resolves this
workspace's dependencies with rosdep, and builds. It is safe to re-run. Budget
30–60 minutes on a Pi 4, most of it the upgrade above and the ROS install.

**Whatever you clone must actually contain `scripts/bootstrap.sh`.** It is the
only thing that can configure a bare Pi, and a branch that predates it leaves
you with `install_deps.sh`, which assumes the ROS apt repository already exists
and fails on its first line. Check before you flash, not after.

Then, in `~/.bashrc`:

```bash
source /opt/ros/jazzy/setup.bash
source ~/arm_ws/install/setup.bash
source ~/arm_ws/scripts/station_env.sh   # see section 5 - matters on a shared LAN
```

with this machine's domain in `~/.config/arm_station/ros.env`, as the line
`ROS_DOMAIN_ID=42`. It used to be an `export` in `~/.bashrc`, which a desktop
icon never reads, and on the station host that put the icon's station on
domain 0 while every terminal was on 16 (2026-09-28, x86 station host; the
file and the script are host-independent, but this revision was not re-run
on a Pi).

**Re-run on the camera Pi, 2026-09-28.** Two things turned up:

- **Adding `ros.env` was not enough.** The Pi's `~/.bashrc` still ended with
  `export ROS_DOMAIN_ID=42`, *after* the `station_env.sh` line. A value already
  in the environment wins over `ros.env` by design, and a later `export` beats
  both, so the new file was silently ignored. Delete the old `export`; don't just
  add the file. Check with `bash -ic 'echo $ROS_DOMAIN_ID'`.
- **The camera Pi's domain is the station's, not its own.** The 42 above keeps a
  Pi *running its own stack* off the dev machine's graph (section 5). A Pi that
  only captures cameras for the station has to be on the station's graph, or its
  images never arrive. It is 16, the same as the OptiPlex. The Pi and the OptiPlex
  also share a switch, and DDS is kept on that cable by a second `ros.env`
  line, `ARM_DDS_PROFILE`; see `camera-pipeline.md` section 9.

### Updating after that

```bash
cd ~/arm_ws && git pull && colcon build --symlink-install
```

Re-run `scripts/bootstrap.sh` only when dependencies change. `--symlink-install`
means edits to launch files, YAML, URDFs and Python take effect without a
rebuild; only `arm_gazebo`'s generated world SDFs need one.

## 3. Running it

```bash
scripts/run_robot.sh                    # full stack: controllers, teleop, RViz
scripts/run_robot.sh rviz:=false        # no viewport - lighter, and SSH-safe
scripts/run_robot.sh keyboard:=false    # drive /joy from somewhere else
scripts/run_robot.sh camera:=usb        # a UVC camera plugged into the Pi
scripts/kill_sim.sh                     # reap it (despite the name, both stacks)
```

`run_robot.sh` is `run_sim.sh`'s sibling and tears down the same way — its own
process group plus a watchdog — because `keyboard_teleop` ignores SIGTERM and an
orphaned `cartesian_teleop` would drive the *next* run. Always `kill_sim.sh`
between runs.

**`keyboard_teleop` opens a pygame window, so it needs the desktop session.**
It works on the Pi with a monitor attached. It does **not** work over a plain
SSH connection — there is no window to take key events. Use `keyboard:=false`
and publish `/joy` from elsewhere in that case.

## 4. What is deliberately absent, and what replaces it

| On the dev machine | On the Pi | Why |
|---|---|---|
| Gazebo physics (`gz_ros2_control`) | `mock_components/GenericSystem`, later the real driver | One xacro arg, `hardware_plugin`. Nothing downstream notices. |
| The simulated world and its walls | `enclosure.yaml` bounds only | The walls were collision geometry; on hardware the software guard is all there is. See section 6. |
| Scene objects (the graspable blocks) | nothing | Sim-only, no hardware analogue. Lives entirely in `arm_gazebo`. |
| The simulated wrist camera | `camera:=usb`, later the Jetson stream | `arm_bringup/launch/camera.launch.xml` owns this choice and publishes identical topics either way. |

`arm_gazebo` is still **built** on the Pi — it needs only `ament_cmake` and
`xacro` to build, so nothing is excluded and no launch file goes missing. What
the `pi` profile skips is the ~2.6 GB of *runtime* Gazebo and MoveIt drag in
(measured: ~1.9 GB for `ros-gz` + `gz_ros2_control`, ~1.1 GB for MoveIt, beyond
the core control/RViz stack). `bootstrap.sh --with-sim` installs it if you want
to try. Expect it to be slow: with the camera and objects loaded the dev
machine measures a real-time factor of 0.74–0.92 (`docs/wrist-camera.md` section 3c),
and a Pi 4B is a long way below that machine.

## 5. Two machines on one network

ROS 2 discovers peers by multicast, and **every host on the LAN using the same
`ROS_DOMAIN_ID` joins the same graph**. Leave both machines on the default and
the Pi will discover the dev box's nodes: two `robot_state_publisher`s on `/tf`,
two controller managers, an RViz that blinks between poses. Set a different
`ROS_DOMAIN_ID` on each machine (0–101) unless you *want* them joined, in that
machine's `~/.config/arm_station/ros.env` (section 2 above, and
`scripts/station_env.sh` for why it is not in `~/.bashrc`).

If you do want RViz on the dev machine watching the Pi's stack, that is what
sharing a domain id is for — set both to the same value and run
`run_robot.sh rviz:=false` on the Pi.

That is a **debugging convenience, not the deployment.** The finished exhibit
runs its GUI and RViz on the Pi itself (`station-decisions.md` D-011). Expect it
to need more than a shared domain id from WSL2, too: WSL2's default NAT
networking does not pass the multicast DDS uses for discovery, so the dev box
will likely need WSL's mirrored networking mode or a unicast peer list. Not yet
measured.

## 6. The safety guard, which is now the only guard

`cartesian_teleop` clamps its IK target to the box in
`arm_description/config/enclosure.yaml`. Under Gazebo this was a soft limit in
front of a hard one: the walls were real collision geometry, so even switching
the guard off could not drive the arm through them.

**On hardware there is nothing behind it.** The bounds are the only thing
between the arm and whatever is actually around it, and `b` switches them off
at runtime. Verify they are loaded before trusting them:

```bash
ros2 param get /cartesian_teleop ee_bounds_max    # expect [0.25, 0.25, 0.4]
```

If that returns `[10.0, 10.0, 10.0]` the params file did not match and the
guard is inert. The usual cause is the node name: it must stay `cartesian_teleop`
to match the top-level key in the YAML.

Measured on the mock stack, driving +X into the wall from the home pose: the
tcp stops at x = 0.2499997 m against a bound of 0.25 m.

## 7. Performance notes, and what is not yet measured

What is measured, on the **dev machine**, and should travel:

- The workspace compiles **no C++ at all** — four `ament_cmake` packages that
  install files and expand xacro, one `ament_python`. A build is quick and
  low-memory even on a Pi.
- A clone is ~19 MB, 17 MB of which is meshes.
- `/joint_states` runs at exactly 100 Hz on the mock stack; `cartesian_teleop`
  commands at 50 Hz.

What is **not** measured and should not be assumed:

- ~~**RViz performance on the Pi.**~~ **FALSIFIED 2026-09-22.** This section used
  to expect that the Pi 4B's real GL driver (Mesa/V3D) might beat WSLg's llvmpipe
  software path per-clock. The first real attempt froze the 4 GB Pi 4 and ran
  slowly. That triggered D-015 in `station-decisions.md`: the station host is now
  an x86 mini-desktop and this Pi is reassigned to camera capture — see
  `docs/camera-pipeline.md`.

  **The lesson outlives the hardware.** A performance expectation written here as
  "it *may* do better" was read downstream as though it were a finding. If it is
  not measured, write that it is not measured and do not reason from it. The
  remaining unmeasured item below deserves the same suspicion, and so does every
  performance claim in D-015.
- Controller activation timing. On the dev machine `joint_state_broadcaster`
  took 4.84–4.85 s against the spawner's 5.00 s default, and roughly one launch
  in three failed. `control.launch.xml` now passes `switch-timeout 30` and
  `service-call-timeout 40` on every spawner for that reason. A Pi is slower, so
  if controllers still fail to come up, raise those two numbers — they are two
  different clocks and both matter.

Before blaming the CPU for anything here, rule out the power supply — a browning-out
Pi throttles and resets under exactly the loads you would be measuring. See section 9.

**The measurement logs in `docs/gazebo-physics.md` section 5 and `docs/wrist-camera.md`
section 3 are about the WSL2 machine specifically** — llvmpipe, `/dev/dxg`, the d3d12
driver, the RTX 3050 Ti. None of it transfers to the Pi. Do not port those
numbers; take new ones.

## 8. The three seams, for later stages

Each of these is a place the architecture already opens, not work to be done
first.

**The arm driver.** `hardware_plugin` is a xacro arg with exactly one job.
Today it is `mock_components/GenericSystem`; the real driver replaces that one
string and nothing downstream changes. Two decisions already made: stream
**joint angles** (`send_angles`/`get_angles`), never Cartesian poses —
`cartesian_teleop`'s KDL IK stays authoritative and the arm's own firmware
solver is an unverifiable black box. And set `closed_loop:=true` for real
servos, which genuinely lag their commands, unlike mock where `q_meas == q_cmd`
exactly.

**FALSIFIED 2026-09-30.** This paragraph used to end: *"The plant is roughly
25 Hz with a ~40 ms round trip, so the network hop to the Jetson is small next
to what is already in the budget."* Both halves of that were wrong, and section
7 of this file is an essay about exactly this mistake — an expectation written
where a finding belongs. Measured on the arm, over the Jetson's internal serial
link at 1000000 baud (`docs/mycobot-hardware.md` section 6):

| | guessed here | measured |
|---|---|---|
| `get_angles()` round trip | ~40 ms | **8.8 ms p50, 12.0 ms p95, 30.7 ms max** |
| sustainable read rate | ~25 Hz | **102.6 Hz**, 514 reads in 5.01 s, zero failures |
| holding a paced 50 Hz | assumed impossible | **50.1 Hz achieved, zero late ticks, zero bad reads** |

So the plant is roughly **four times faster** than this doc claimed, and the
conclusion drawn from the guess inverts: the network hop is *not* small next to
the serial budget, it is comparable to it (~1 ms of ping against ~9 ms of
serial). It still does not matter, but for the opposite reason — there is
budget to spare at the 100 Hz `update_rate` the controllers already run at.

The one number that does matter is **9 ms of blocking serial inside a 10 ms
control period**. That, not the network, is what shapes the driver: device I/O
has to be asynchronous to the `controller_manager` read/write cycle, which
argues for a topic-based plugin with its own bridge process over an in-loop
`SystemInterface`. See section 7 of `docs/mycobot-hardware.md`.

**The camera.** `arm_bringup/launch/camera.launch.xml` owns the single question
of where images come from, and everything downstream subscribes to
`/wrist_camera/image_raw` without knowing the answer. It has `usb` and `none`
today (and `sim`, reached through the sim launch files). The Jetson's network
stream becomes a third branch **in that file** — not a second pipeline.

**The control panel.** The Arduino panel is another `/joy` publisher, alongside
`keyboard_teleop`. `cartesian_teleop` ignores the `Joy` header stamp and
timestamps arrival with its own clock, so a new input source needs no downstream
change at all. Run with `keyboard:=false` once the panel exists.

> **Superseded 2026-10-15 by D-040.** The panel will not publish `/joy`: the
> station's on-screen panel already does, and two publishers fight (D-027).
> It drives the on-screen controls, as the gamepad does. `docs/control-panel.md`.

---

## 9. Power: the brownout that looks like a crash

> Measured on this Pi 4B, 2026-09-20.

The Pi reset four times in twenty-five minutes during a build-and-test session.
It was **not** an OOM kill, a kernel panic or a clean reboot: every boot ended
mid-log on

```
kernel: hwmon hwmon1: Undervoltage detected!
```

with no shutdown sequence. That is the 5V rail sagging until the SoC
brown-out-resets.

**How to tell this apart from a software crash.** Undervoltage is a kernel
message, so it survives in the journal of the boot that died:

```bash
journalctl --list-boots                       # unexpected resets show as short boots
journalctl -b -1 -n 20                        # ends mid-sentence? not a clean reboot
journalctl -b -1 | grep -c "Undervoltage"     # the smoking gun
journalctl -b -1 | grep -iE "oom-kill|panic"  # rule out the alternatives
```

`vcgencmd get_throttled` is the usual advice and **does not work on this
machine** — `/dev/vcio` is missing. The `hwmon` journal lines carry the same
signal and need no device node.

**What set it off here.** Zero undervoltage events appear in any boot from
2026-09-08 to 2026-09-20 01:43. A USB keyboard declaring `bMaxPower 500mA`
plus a mouse were plugged in at 01:43:10; the first undervoltage event in the
machine's retained history is at **01:44:33**, 83 seconds later.

**Unplugging them did NOT fix it, and that is the important part.** Later the
same day, with the keyboard gone and a monitor attached instead, the Pi
brownout-reset twice more (20:27 and 20:38) and undervoltage warnings kept
appearing at idle — 8 or 9 per boot with almost nothing running. Counts per
boot that afternoon: 11, then **260** during a session running the control
stack, the GUI and a test suite together, then 8, then 9.

So the peripherals were the trigger that exposed the problem, not the whole of
it. The supply has no margin left on this machine in its current
configuration, and an HDMI monitor plus the GUI is already enough to sit on
the edge of it. **Treat a fix as replacing the supply and cable, not as
unplugging accessories.**

**Load is the trigger, not the cause.** With the peripherals attached the rail
complained constantly but survived 16 hours idle. The resets all landed inside
a window of `colcon build` and a 390-test `colcon test` run — sustained
four-core load raises SoC draw and pushes an already-marginal rail past the
brown-out threshold. So:

- Undervoltage warnings at idle mean the margin is already gone.
- Resets only under compile/test load mean the *margin*, not the supply, is
  what changed.
- A Pi that reboots "only when I build" is a power problem, not a toolchain one.
- Once warnings appear at idle, the load threshold that resets it keeps
  dropping. On 2026-09-20 the first resets needed a full `colcon` build; by the
  end of the day a test suite alongside the GUI was enough.

**What it costs in practice.** With the control stack, the GUI and a test suite
running together the one-minute load average reached **16.6 on four cores**,
and the `arm_teleop` suite took **5m07s against its usual ~2m**. The stack
alone idles at roughly 230% CPU — `cartesian_teleop` ~63%, `gripper_teleop`
~47%, `joint_edit_markers` ~39%, `ros2_control_node` ~39%. Shut it down before
running tests; it is the largest load that is trivially removable, and nothing
in the test suites needs it.

**Check, in this order:** whether a USB hub's own power brick is actually
plugged in (a hub can declare itself self-powered while running off the Pi);
then the Pi's supply, which must be a 3 A+ USB-C unit — phone chargers and thin
cables are the usual culprits, and cable voltage drop is as common as the
supply itself.

**Why this matters beyond the dev loop.** D-011 has the finished exhibit
running the GUI, RViz and the control stack together on this board. That is a
heavier sustained load than the test run that was resetting it. Bringing the
full stack up here took the one-minute load average to **6.49 on four cores**.
Power headroom is therefore part of the D-011 escalation question, alongside
RAM and GPU — a board that cannot hold its rail under load will not be fixed by
a lighter desktop session.
