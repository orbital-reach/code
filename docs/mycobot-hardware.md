# The myCobot 280 Jetson Nano

> STATUS: MIXED — sections 2, 3, 4 and 6 are EMPIRICAL (2026-09-30: measured
> from the OptiPlex, read off the Jetson over SSH, read back off the arm's own
> firmware, and measured end to end with the relay held up in the foreground).
> Section 5 is mixed — the vendor's code has been read, the arm's behaviour has
> not. Section 1 is a **rule**, not a measurement, and applies from now on.
> Section 7 is the lessons, including one claim in this file that was **false**
> until it was measured.
>
> ~~**The arm has never been commanded to move**, and nothing is installed on its
> computer. The whole write path is unmeasured.~~ **Superseded 2026-10-01:** the
> arm has been commanded since section 6's first motion, and teleop drives it.
> Nothing is installed on its computer still.
> Section 11 (2026-10-02) is EMPIRICAL for what the arm's own desktop offers,
> and FORWARD-LOOKING for the field procedure until it has been done.
> Section 12 (2026-10-07) is EMPIRICAL: why the arm jitters, measured on the
> servo bus and through the station's own stack, with the fixes' before/after.
> Section 13 (2026-10-11) is EMPIRICAL: the arm on a Matter smart plug, a
> clean shutdown and two power cuts in its resting pose, and why its serial
> port is unusable for the first ~80-90 s of a cold boot.
> Section 14 (2026-10-13) is MIXED: the servo status rows marked CHECKED,
> the recordings and the detector's replay of them are EMPIRICAL, and so is
> the stack's rehearsal against a fake arm, and the live test on the arm,
> which did not fire: joint 2 had gone unreadable (D-036). Why it goes
> unreadable is a HYPOTHESIS, marked as such. Contact detection is
> switched OFF since 2026-10-13, the operator's decision.
>
> Section 15 (2026-12-01) is FORWARD-LOOKING: `scripts/new_arm_setup.py`,
> which sets up a replacement arm, tested against a fake arm only.

The real arm, and the one machine in this project we did not build. Everything
before it — the URDF, the controllers, `cartesian_teleop`, the station GUI — was
proved against `mock_components/GenericSystem`, which echoes commands back as
state. This file is where that stops being true.

The plan this follows is `~/.claude/plans/soon-i-plan-on-drifting-parnas.md`.
Read section 1 below before touching the arm's computer.

---

## 0. The numbers, in one place

*Everything below is measured on this arm, 2026-09-30, bare flange. Section 6
is the working record with the reasoning and the several wrong turns; this is
what survived. Nothing here is a guess — where a figure is still an estimate it
says so and points at what is missing.*

### The link

| | Serial, on the Jetson | Through the vendor relay |
|---|---|---|
| `get_angles()`, arm **idle** | 8.8–10.7 ms p50 | 17.2 ms p50, 21.5 p95 |
| sustained, arm **idle** | 102.6 Hz | 55.6 Hz |
| **while the arm MOVES** | **2.6–11 Hz** | not measured |
| `send_angles()` | 4–8 ms | not measured |
| failures | 0 / 200 | 0 / 200 |

**The moving figure is the one that matters and it is 9–40× worse than idle.**
Every rate number in this repo before 2026-09-30 was taken with a stationary
arm, which is the condition under which it does not matter.

### The arm

| | |
|---|---|
| Joint limits | **firmware, per-joint**: J1 ±168, J2 ±140, J3/J4 ±150, J5 **−155/+160** (asymmetric), J6 ±180 |
| Position accuracy | **0.77–1.05° undershoot**, a *fixed offset* at every amplitude — no gain error |
| Velocity, J1 | **Re-measured 2026-10-01: 0.53 rad/s (30 °/s) at speed 20**, 0.64 (37) at 25, about 0.74–0.82 (43–47) at 30, by `scripts/mycobot_speed.py`. **Superseded:** the earlier 0.37–0.40 rad/s at speed 20, whose arrival times were seen late through stalling reads |
| Velocity, every joint, speed 20 | **Measured 2026-10-07 from the ready pose (J2 −20, J3 −50, J4 −20), °/s, + then −: J1 28.8 / 29.5, J2 31.2 / 30.7, J3 30.2 / 30.5, J4 30.1 / 30.0, J5 29.1 / 30.3, J6 29.3 / 30.5.** + lifts J2–J4 at that pose, and gravity cost them nothing measurable. 20 legs per joint, every read fresh, error code 0. Slowest 0.503 rad/s, so the URDF's `joint_velocity` is 0.50. Not measured at a pose leaned further out |
| Dead time, command → motion | **19–78 ms, median 44** (7 clean reps; 4–8 ms of it is `send_angles`) |
| Servo voltages | `[12.2, 12.3, 12.2]` J1–J3, `[7.0–7.6]` J4–J6 — two sizes, both healthy |
| Position at power-on | **known without homing, SETTLED 2026-10-01.** The encoders are
absolute: cut power, the arm droops, and it reports the drooped pose on boot. But it
*does* droop — up to 130° at the shoulder — so park it compact, and check the headroom
before commanding anything after a power cycle. Section 6 |
| `get_fresh_mode()` | **0** by default — a sequential queue. The bridge must set 1 |
| Command → servos | **~22 ms** from `send_angles` to the board's write to the servos; it first polls all six positions (2026-10-07, section 12) |
| Speed floor | **the board's own**: it writes 300 steps/s (26.4 °/s) to every servo not being moved, 340 (29.9 °/s) to the moved one at speed 20 (section 12) |
| Dead zone, streamed | joints 1, 2, 3, 6 wait for **~1.1–1.4°** of error, trail **0.7–1.3°**, stop **0.7–1.4°** short, stand still **0.2–0.4 s** at a reversal (1.4 s at 1.5 °/s), and stick-slip below ~2 °/s. J4/J5 not readable on the bus (section 12) |
| Error state | 0 throughout every run, including 20+ legs of motion |
| Servo status on the bus | before every command the board polls all six servos, 15 bytes from 0x38 (layout in section 14). Intact on the Jetson's copy: 1, 3 and 6 always; **2 only while cool** (99.8% at 33 C, 1.6% at 46 C, 2026-10-13); 4 and 5 never |
| Load (0x3C) | the motor's drive, not force: -0.96 to -0.99 correlated with the position gap (section 14) |
| Counts to angle | (counts - 2048) x 360/4096; servo 3 counts with the angle, the rest against it. Checked against 5673 commands (section 14) |
| Reads while the arm moves | **none answered**: 0 of 10 `get_servo_data` and 0 of 10 `get_angles` while joint 1 streamed (2026-10-13). At rest, 600 of 600 in ~2 ms (section 14) |
| `get_servo_data` two-byte mode | ignored: the board reads one byte, the low one. Read a two-byte register byte by byte (section 14) |

### What these mean for the stack

- **The URDF's joint limits were wrong on four of six joints** and are now
  corrected from the firmware. `joint_velocity` is still `1.0 rad/s` and still
  ESTIMATED — it is **2.5–2.7× too generous** for speed 20. **Superseded:** 0.37 on
  2026-10-01, then the measured 0.50 on 2026-10-07, the slowest of all six
  joints at speed 20.
- **`set_fresh_mode(1)` is mandatory in the bridge**, not optional. The
  sequential queue was observed overlapping commands (section 6).
- **First teleop should run `closed_loop:=false`.** The command path is fine;
  the *feedback* path stalls for up to half a second at random, so a closed
  loop would periodically correct from stale positions.
- **A blocking driver cannot work.** 17 ms through the relay against a 10 ms
  control period is nearly two periods. See D-020.

### The three things not yet measured

1. **The speed table.** Only speed 20 is known, and the URDF's velocity limit
   should be the measured rate at whatever speed teleop actually sends.
   **Measured for joint1 on 2026-10-01** at speeds 20-30, and **for all six
   joints at speed 20 on 2026-10-07** (rows above). Speeds above 20 are still
   joint1 only.
2. **Joints 2–4.** Only J1 and J6 had moved by 2026-09-30; all six have been timed since (2026-10-07). J1's axis is vertical so it lifts
   nothing; J2 lifts the whole arm and is probably slower. **Confirm the base is
   bolted before moving J2.** The operator confirmed it bolted down on
   2026-10-01.
3. **Why reads collapse while moving.** Refresh mode helps measurably
   (p = 0.034) but does not fix it. This is the main open question.
   **Narrowed 2026-10-01:** a single read 0.15 s or more after one command
   never stalled in 72 tries, while reads right after a command stall about
   half the time. See `docs/mycobot-teleop-investigation.md`.

---

## 1. The reversibility rule

**Treat the Jetson as appliance firmware, not as a host we administer.** It runs
a vendor microSD image carrying an NVIDIA L4T kernel and Elephant's own demo
applications. We did not build it, we cannot re-download it quickly, and a
mistake on it is not a `git revert`.

### Elephant publish images, which lowers the stakes — but not to zero

*Checked 2026-09-30. Record the links here because **the Jetson has no
internet**; anything it needs has to be fetched on the OptiPlex first.*

`docs.elephantrobotics.com/docs/mycobot_280_jn_en/3-FunctionsAndApplications/5.BasicFunction/5.4-TFcard/tfcard.html`
offers three, hosted by Elephant on Aliyun OSS:

| Image | File | Note on the page |
|---|---|---|
| Ubuntu 18.04 | `myCobot_280_Jetsonnano_V221101-shrink.zip` | sha256 `2f1e40c1480b077bcc83abd3b79ac175f25d21e9cc344a014636167ee2eb087c` |
| Ubuntu 20.04 | `myCobot_280_ubuntu_V20250326_20.04JN_aarch64.zip` | "for machines purchased **before** October 9, 2024" |
| Ubuntu 20.04 | `myCobot_280_ubuntu_V20241108_20.04JN_aarch64.tar.gz` | "burn this image system for machines purchased **after** 2024/10/09" |

**Three traps in that table.**

- **Elephant's own guidance is contradictory.** The `V20250326` file has the
  *later* version date but is labelled for the *older* machines. Do not
  reason it out; ask them which one this arm takes, quoting order 12 / serial 1.
- **There is an older doc set that offers only the 18.04 image**, at the nearly
  identical URL `.../mycobot-280-JN-en/...` (hyphens, not underscores). This
  arm runs **20.04.6 with L4T R32.6.1**, so flashing the 18.04 image is not a
  restore, it is a downgrade to a different OS.
- **Which one matches this arm is inferred, not known.** Its home directory's
  original files are dated 2024-09-26, `colcon_ws` 2024-10-15 and `pymycobot`
  2024-10-21, which points at the `V20241108` build. That is an inference from
  mtimes, not a version string, and nothing on the box states its image
  version.

**So a re-download is a real safety net for the OS, and no safety net at all
for this arm's particular contents.** A stock image does not contain:

- **`~/mycobottesttool`** — Elephant's own test tool for this arm, cloned from
  their **internal** server `http://192.168.1.10/testtool/mycobot_280_testtool.git`.
  We cannot reach that host and never will. This is the one genuinely
  irreplaceable thing on the card.
- `pymycobot` **4.0.4b5**, a beta that is not a PyPI release, plus its wheel.
- `~/.bash_history` and the factory test report (the report is already copied
  out; see section 3).

**Recommended, and cheaper than a full image:** copy the irreplaceable
directories off instead of imaging 59 GB. It is a read on the Jetson and a
write only to the OptiPlex.

```bash
# On the OptiPlex. Read-only as far as the Jetson is concerned.
ssh er@192.168.0.184 'tar czf - mycobottesttool pymycobot pymycobot-*.whl .bash_history' \
  > ~/mycobot-jn-irreplaceable-$(date +%F).tar.gz
```

Take the full card image as well if reflashing would cost more time than the
`dd` does — before section 4 installs anything, not before section 3, which
writes nothing.

### The full card image, if you want the byte-exact undo

59 GB card, 35 GB used, so budget accordingly. This is the only undo that
covers mistakes nobody thought of.

```bash
# On the OptiPlex, card out of the Jetson, in a USB reader.
# Identify it FIRST. Be certain it is the card and not a system disk.
lsblk -o NAME,SIZE,MODEL,TRAN
sudo dd if=/dev/sdX of=~/mycobot-jn-baseline-$(date +%F).img bs=4M status=progress conv=fsync
sudo fdisk -l ~/mycobot-jn-baseline-$(date +%F).img   # prove it is a real image
sha256sum ~/mycobot-jn-baseline-$(date +%F).img
```

Store it **outside the repo** — it is tens of GB and `colcon build` has no
business near it. Record its path and hash here when it exists:

| Baseline | Taken | Size | sha256 |
|---|---|---|---|
| full card image | *(not taken — see above; the OS is downloadable, so this was judged not worth 59 GB)* | — | — |
| `~/mycobot-jn-irreplaceable-2026-09-30.tar.gz` on the OptiPlex | **2026-09-30** | 416 MB, 870 entries | `e8355a0f51d5894915e77390b842f61522ac1d636087ae2c3a6d063d7012f47d` |

That archive holds `mycobottesttool`, `pymycobot`, the 4.0.4b5 wheel and
`.bash_history` — verified listable with `tar tzf`. It covers what a
re-downloaded image cannot.

### The undo table

**Nothing goes onto the Jetson until its undo is a row here, written before the
change is made.** A change with no row is a change we cannot promise to reverse.

| # | Change | Made | Undo |
|---|---|---|---|
| 1 | our SSH public key appended to the Jetson's `~/.ssh/authorized_keys` | **2026-09-30** — `ssh-copy-id er@192.168.0.184` from the OptiPlex | delete the line ending `orbitalreach@orbitalreach-OptiPlex-5060` from `~/.ssh/authorized_keys` on the Jetson |
| ~~2~~ | ~~new directory `~/mycobot-relay/` holding the relay~~ | **WITHDRAWN 2026-09-30** | nothing to undo — no file is written; section 4 |
| ~~3~~ | ~~`/etc/systemd/system/mycobot-relay.service`~~ | **WITHDRAWN 2026-09-30** | nothing to undo — out of scope; section 4 |
| 4 | while the relay runs it holds `/dev/ttyTHS1`, so the vendor's own desktop demos cannot reach the arm | only while running | **Ctrl-C** - but only since 2026-10-01. Before that, Ctrl-C ended the station's `ssh` and the relay survived on the arm as an orphan. See the note below this table |
| — | *(not a change)* our key in the **OptiPlex's** `~/.ssh/known_hosts` | 2026-09-30 | `ssh-keygen -R 192.168.0.184` — local to the OptiPlex, nothing on the arm |
| 5 | DHCP reservation `3c:6d:66:a9:cf:5d` -> `192.168.0.184` on the Archer | **2026-09-30**, by the user | **not on the Jetson at all** — router-side, delete the entry at `http://192.168.0.1` |
| 6 | Elephant's relay appends to `~/server.log` — **this happened before it was noticed**, on 2026-09-30 | happened, then suppressed | the file is Elephant's own, created by their earlier runs, capped at 10 MB with one backup. Nothing to undo; `jetson_relay.py --vendor-log console` (the default) now stops it entirely. See section 4 |
| 7 | **the arm's servos, not the Jetson:** joint1 servo register 23 (I, the integral gain) from 0 to 1, for one stop-short trial (section 10, "three more things") | ~~PLANNED 2026-10-02, not made.~~ **MADE AND UNDONE 2026-10-08**, on the operator's pasted go-ahead: set to 1 (read back 1), joint1's stop-short cases and a slow bus capture run, set back to 0 (read back 0). A full read of joint1's registers afterwards matched the read taken before the trial, register for register. Only `scripts/mycobot_servo_params.py --set` writes it | `~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py --set 1 23 0`, then read it back as 0, which is also the factory value (`mycobot_data.xls`). A servo register may survive a power cycle, so undo it by **writing**, never by switching off and on |
| 8 | **the arm's servos, not the Jetson:** joint1 servo register 21 (P, the proportional gain) from 15 to 25, for one stop-short trial and one slow bus capture (row 7 showed I does not cure slow stick-slip; joint1's P 15 is the softest on the arm, joints 4-6 run 25) | ~~PLANNED 2026-10-08, written before the change~~ **MADE AND UNDONE 2026-10-08**, on the operator's pasted go-ahead: set to 25 (read back 25), stop-short cases and a slow bus capture run, set back to 15 (read back 15); joint1's full register read afterwards matched the one before, register for register | `~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py --set 1 21 15`, then read it back as 15, the factory value, and compare joint1's full register read with the one taken before. Undo by **writing**, never by a power cycle |
| 9 | **the arm's servos, not the Jetson:** joint1 registers 21 (P), 22 (D), 23 (I), 24 (minimum startup force) and 26/27 (dead zone) swept through 16 settings by `scripts/mycobot_bus_probe.py --tune`, each written, measured and replaced by the next (P 15-40, D 8-32, I 0-1, startup force 0-20, dead zone 1-3) | ~~PLANNED 2026-10-08~~ **MADE AND UNDONE 2026-10-08**, on the operator's pasted go-ahead: all 16 settings ran, none hunted, and the script wrote the found values back and read back 15, 20, 0, 0, 3, 3 | the script itself writes the found values back (15, 20, 0, 0, 3, 3) and reads them back, in a `finally` that also runs on SIGHUP/SIGTERM. If it ever reports NOT RESTORED or dies without that line: `~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py --set 1 21 15`, then `--set 1 22 20`, `--set 1 23 0`, `--set 1 24 0`, `--set 1 26 3`, `--set 1 27 3`, each read back; then a full read of joint1 compared with the one before. Undo by **writing**, never by a power cycle |
| 10 | **the arm's servos, not the Jetson - and KEPT:** joint1 register 21 (P) from 15 to 32, joints 2 and 3's factory value, chosen from the row 9 sweep (section 12, Finding 2) | ~~PLANNED~~ **MADE 2026-10-08 and KEPT**, on the operator's pasted go-ahead: written 32, read back 32; a full read of joint1 before and after differs in register 21 only. **UNDONE later on 2026-10-08, on the operator's instruction** - "pid tuning of servos should be separate from trying to solve other potential causes ... go back to the original pid gains that came with the arm so you have a good baseline" - written 15 before the factory-baseline runs, read back 15; a full read of joints 1-3 before and after differed in that register only. **Joint1 is at factory now.** Whether 32 goes back on is the operator's call; to put it back: `--set 1 21 32`, read back 32 | `~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py --set 1 21 15`, then read it back as 15 and compare joint1's full register read with the one taken before. Until then **joint1 is NOT at factory**, and anything that compares against the factory table will flag register 21. Undo by **writing**, never by a power cycle |
| 11 | **the arm's servos, not the Jetson:** joints 1, 2 and 3, registers 21 (P) and 22 (D), swept one joint at a time by `scripts/mycobot_bus_probe.py --joint N --tune` - P 32-50, D 8-64, the D sweep chiefly for joints 2 and 3, whose factory D 8 is the lowest on the arm (section 12) | ~~PLANNED~~ **MADE AND UNDONE 2026-10-08**, on the operator's pasted go-ahead: joints 2, 3 and 1 each swept (`base;D=16;D=25;D=40;D=64;P=40,D=25;P=50,D=40;base`, joint1 `base;D=8;D=40;D=64;P=40,D=40;P=50,D=20;P=50,D=50;base`), twice - the first sweeps ran while the probe was walking the arm down (section 12, Finding 6) and were re-run at the ready pose - then D 64 against factory three times each on joints 2 and 1. None hunted; every sweep wrote the found values back and read them back. Joint1's expected values became factory P 15 when row 10 was undone | the script refuses to start unless the joint reads what is expected (joint1 P 15 D 20 since row 10 was undone - P 32 before - joints 2 and 3 P 32 D 8; I 0, startup force 0, dead zone 3/3 on all three), and writes those values back and reads them back in a `finally` that also runs on SIGHUP/SIGTERM; a setting that hunts is put back at once. If it ever reports NOT RESTORED or dies without that line: `~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py --set N 21 32`, then `--set N 22 20` for joint1 or `--set N 22 8` for joints 2 and 3, each read back, then a full read of the joint compared with the factory table (joint1 differs in 21 only, row 10). Undo by **writing**, never by a power cycle |
| 12 | **the arm's servos, not the Jetson:** if a row 11 setting runs without hunting and scores better, it is written to that joint for the station-stack runs that follow it the same day (`mycobot_servo_params.py --set`), then put back | ~~PLANNED~~ **MADE AND UNDONE 2026-10-08**: D 64 written to joints 1 and 2 (read back 64) for each of two station passes, and put back after each - joint1 to 20, joint2 to 8, read back | the same commands as row 11: joint1 back to P 32 D 20, joints 2 and 3 to P 32 D 8, each read back. Keeping any of it is a new row and the operator's decision |
| 13 | **the arm's servos, not the Jetson - for the operator to drive:** joint1 register 21 (P) from the factory 15 to 40, the best P on joint1 in both sweeps (section 12, Findings 2 and 5); joints 2 and 3 stay at their factory 32, which P 40-50 did not beat | ~~PLANNED~~ **MADE 2026-10-08**, on the operator's typed instruction: "as far as p can, put it at what seems to have worked best so far so i can test. the arm is free." Written 40, read back 40; a full read of joints 1-3 before and after differed in that register only. **UNDONE 2026-10-28, and KEPT at factory** ("the factory gains worked the best ... lets keep for now", the operator), on the operator's pasted approval, for the vendor-gamepad jitter comparison on factory gains (`docs/vendor-gamepad-test.md` s8): read 40 first, wrote 15, read back 15; a full read of all six joints before and after differed in this register and row 14's two only. **Joint1 P is at factory now.** To remake it, on the operator's word: `--set 1 21 40`, read back 40. ~~**Joint1 is NOT at factory while this stands**~~, and `mycobot_bus_probe.py --tune` refuses joint1 until its TUNE_EXPECTED says 40 or this is undone | `~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py --set 1 21 15`, read back 15, and compare joint1's full register read with the one taken before. Undo by **writing**, never by a power cycle. Side effect to expect: the bridge's joint1 lead (1.2 deg) was sized for P 15's lag, and at P 40 joint1 stops ~0.5 deg past its goal |
| 14 | **the arm's servos, not the Jetson - for the operator to drive:** register 22 (D) to 64 on joint1 (factory 20) and joint2 (factory 8), the setting that damped slow slips by 9-43% on those joints in the row 11 repeats (section 12, Finding 5); joint3 stays at factory 8, where D showed nothing | ~~PLANNED~~ **MADE 2026-10-08**: both written 64 and read back 64; a full read of joints 1-3 before and after differed in those two registers only. **UNDONE 2026-10-28, and KEPT at factory** ("the factory gains worked the best ... lets keep for now", the operator), with row 13 and on the same approval: read 64 and 64 first, wrote joint1 20 and joint2 8, read back 20 and 8; the full read differed in these and row 13's register only. **Joints 1 and 2 are at factory D now.** To remake: `--set 1 22 64` and `--set 2 22 64`, each read back. ~~**Joints 1 and 2 are NOT at factory D while this stands.**~~ On the operator's pasted go-ahead: "I approve writing servo register 22 (D) to 64 on joint1 and joint2 with mycobot_servo_params.py --set, reading each back, with an undo row written first (back to 20 and 8). Nothing moves. The arm is free." | `~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py --set 1 22 20` and `--set 2 22 8`, each read back, then a full read of joints 1-3 compared with the one taken before. Undo by **writing**, never by a power cycle |
| 15 | **the arm's servos, not the Jetson:** joints 1, 2, 3 and 6, registers 21 (P) and 22 (D), swept one joint at a time by `mycobot_bus_probe.py --joint N --tune` - P 15-50, D 8-100 (D above 64 for the first time; joint6 for the first time) - then the best against the current settings three times each, then written temporarily for up to 10 station passes | ~~PLANNED~~ **MADE AND UNDONE 2026-10-08**, on the operator's pasted go-ahead ("I approve the next gain tests ...", excluding joints 4 and 5, I, dead zone, startup force, and keeping any new gain): four sweeps, D 100 against current three times each on joints 1 and 3, and D 100 on joints 1 and 3 for five of ten station passes, put back after each. None hunted; every write was read back, and a full read afterwards matched the one taken after row 14, register for register | the script refuses unless the joint reads what the arm runs now - joint1 P 40 D 64 (rows 13-14), joint2 P 32 D 64 (row 14), joint3 P 32 D 8, joint6 P 25 D 25 - and writes those back and reads them back in a `finally` that also runs on SIGHUP/SIGTERM (rehearsed on the fake board, a hang-up at D 100 included). If it ever reports NOT RESTORED: `~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py --set N 21 <P>` and `--set N 22 <D>` with the values above, each read back. Undo by **writing**, never by a power cycle |
| 16 | **the arm's servos, not the Jetson - for the operator to drive:** register 22 (D) to 100 on joint1 (was 64, row 14) and joint3 (factory 8), the best D for each in the row 15 repeats (section 12, Finding 5) | ~~PLANNED~~ **MADE AND UNDONE 2026-10-08**: both written 100 and read back 100; a full read of all six joints before and after differed in those two registers only. The operator drove it - "its hard to tell, but i dont think i likw it as much" - and asked for it undone: written back to 64 and 8, read back, and a full read matched the one taken before this row was made, register for register. On the operator's pasted go-ahead: "I approve writing servo register 22 (D) to 100 on joint1 and joint3 with mycobot_servo_params.py --set, reading each back, with an undo row written first (back to 64 and 8). Nothing moves. The arm is free." | `~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py --set 1 22 64` and `--set 3 22 8`, each read back, then a full read compared with the one taken before. Joint1's factory D is 20 (row 14 has that undo). Undo by **writing**, never by a power cycle |
| 17 | **the arm's servos, not the Jetson - for the operator to drive again:** row 16 remade - register 22 (D) to 100 on joint1 (64) and joint3 (8) - because "its hard to tell" | ~~PLANNED~~ **MADE AND UNDONE 2026-10-08**: both written 100 and read back 100; only those two registers changed, and the full read matched row 16's, register for register. Driven a second time - "super similar ... i like the one before this one every so slightly better" - and undone on the operator's pasted go-ahead: written back to 64 and 8, read back, and a full read matched the one taken before this row, register for register. On the operator's typed request: "could you put it the way you just had it so i can test it again. its hard to tell" | `~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py --set 1 22 64` and `--set 3 22 8`, each read back, then a full read compared with the one taken before. Undo by **writing**, never by a power cycle |
| 18 | **the gripper's servo (id 7, on the Atom's bus), not the Jetson - and KEPT:** its stored position offset (registers 31/32) from 1575 to 1531, by Elephant's `set_gripper_calibration()` called once with the jaws 44 counts short of fully open, so the firmware's "closed" (value 0) lands 44 counts nearer truly closed. Why: value 0 stopped 50 counts (~4.4 deg of servo) short of the jaws' real closed, with nothing in the way (`docs/gripper-handoff.md`, 2026-10-13) | **MADE 2026-10-13 and KEPT**, on the operator's pasted go-ahead ("I approve: Claude recalibrates ONLY the myCobot's gripper ..."). Read back: offset 1531, the calibration pose reads 2048. Value 0 now stops at 1463 on the new scale, 1419 on the old, against 1414 held shut by hand; the operator: "almost fully closed, with about a quarter of an inch gap at the end. this is acceptable". Value 100 now opens ~44 counts (~7%) short of fully open; not looked at, by the operator's choice. **This row was written AFTER the change**, against the rule above: the undo value was in the approval text, not here. No other register was written | Make the jaws limp (on 2026-10-13 a `set_encoder(7, ...)` below the firmware's closed released the servo's torque - `docs/gripper-handoff.md`; pymycobot's `set_gripper_state(254, ...)` "release" is untried), have a person hold them fully OPEN by hand, read the position (about 2093 = 2049 + 44 on the new scale), then `set_gripper_calibration()` once and read registers 31/32 back as about 1575. A normal command (`set_gripper_value(0, 50, 4)`) gives the torque back. Undo by **writing**, never by a power cycle |
| 19 | **the gripper's servo (id 7), not the Jetson:** its acceleration, register 41, from 20 to 50 and then 100, for one watched trial of whether the jaws answer sooner (`docs/gripper-handoff.md`, "The servo's motion profile"). ASSUMED, not checked: 41 is in the servo's RAM (the usual Feetech STS layout puts 40 onward there), so it would not survive a power cut; and Elephant's firmware may rewrite it on every gripper command, which the trial reads back to find out | ~~PLANNED 2026-10-13, written before the change~~ **MADE AND UNDONE 2026-10-13 23:00**, on the operator's pasted go-ahead. Written 50, read back 50 - and the next gripper command put it back to 20: **Elephant's firmware writes 20 with every gripper command**, so it cannot be set once. Then written 20 ms AFTER each command (50 twice, 100 three times): it held for the whole move and the jaws answered sooner (`gripper-handoff.md`). Restored: written 20, read back 20. The arm's log shows only register 41 of servo 7 written, values 50, 100, 20 | `set_servo_data(7, 41, 20)` through the relay, then read register 41 back as 20 and compare servo 7's registers 16-47 with the read of 2026-10-13 22:50 (P 32, D 8, I 0, acceleration 20, goal speed 1000, goal time 300). Undo by **writing**; if it reads 20 after a power cycle that only confirms the RAM assumption |
| 20 | **the gripper's servo (id 7), by the station - and KEPT:** `mycobot_bridge` writes register 41 (acceleration) = 100 about 20-40 ms after EVERY gripper command, because Elephant's firmware writes 20 with each one (row 19). Nothing persists that the firmware does not overwrite itself: the next gripper command puts 20 back, and the register is RAM by the usual STS layout (ASSUMED) | **MADE 2026-10-13**: built into install (`ee42145`, `124961b`) after a watched A/B on the arm through the station's path (71 writes, all answered) and the operator's "do what you think is best". Written before the install | On a running station: `ros2 param set /mycobot_bridge gripper_acceleration 0` (the writes stop; the next gripper command puts 20 back). For good: `GRIPPER_ACCELERATION = 0` in `mycobot_bridge.py`, or revert `ee42145`. To put 20 back at once: `set_servo_data(7, 41, 20)` through the relay, read back 20 |
| 21 | **the Jetson itself:** user `er` added to the `dialout` group, so the electromagnet's relay (`arm_hardware/magnet_relay.py`, piped in over ssh, writes nothing) can open the ESP32 on the base USB port as `/dev/ttyUSB0`, which udev gives to `dialout` (`50-udev-default.rules`). `er` was in `tty`, `uucp` and `sudo`, not `dialout` (read-only check, 2026-10-13). D-037, `docs/electromagnet.md` | ~~PLANNED~~ **MADE 2026-10-13**, on the operator's pasted OK, after this row was committed (`876fa83`): `sudo -n usermod -aG dialout er`, exit 0; a fresh login then listed `dialout`, and `getent group dialout` read `dialout:x:20:er` | `sudo gpasswd -d er dialout` on the Jetson; takes effect at the next login, which every ssh session is |
| 22 | **a REPLACEMENT arm's Jetson, by `scripts/new_arm_setup.py`** (section 15): rows 1 and 21 made again on the new arm (the station's key in `authorized_keys`, `er` in `dialout`); a NetworkManager profile `laptop-direct`, manual `192.168.50.2/24`, IPv6 off, autoconnect priority 100, on its wired device, as this arm's group-member profile (section 2); and, only if its image does not let `er` run `sudo -n shutdown -h now`, `/etc/sudoers.d/orbital-reach-shutdown` allowing that one command | **PLANNED 2026-12-01**, written before the script has run on any arm. Each item is done only when missing; the script's log in `~/.local/share/arm_station/new_arm_setup/` says which were | on the new arm: `sudo nmcli connection delete laptop-direct` (the arm then takes the router's DHCP address, and the station no longer finds it at `192.168.50.2`), `sudo rm /etc/sudoers.d/orbital-reach-shutdown` if the log says it was added, `sudo gpasswd -d er dialout`, and the line ending in the station's name deleted from `~/.ssh/authorized_keys` |

**A row's number is taken by committing it**, as a decision number is
(CLAUDE.md). On 2026-10-13 an approval text quoted row 20 while a peer
session committed its own row 20; the operator had to paste the approval
again as row 21. Commit the row as PLANNED first, then quote its number.

**Row 6, an observation, 2026-10-13:** `~/server.log` on the Jetson had
an mtime of 17:55 by the Jetson's clock, about 15 minutes before the
magnet's ESP32 was plugged in (18:10, same clock), so something wrote
it that evening. Not the magnet relay, which had not run yet and opens
no file. Not investigated; `jetson_relay.py` says its handler is
suppressed, so whatever wrote it is worth finding.

Row 4 is the one that surprises people: it is not a file we can delete, it is
the relay doing its job. Two things cannot own one serial port. It lasts
exactly as long as someone holds an SSH session open.

**Nothing is added, but that took a correction to become true.** Rows 2 and 3
were withdrawn on 2026-09-30 once it became clear the relay needs no file on
the arm — section 4. But running the relay *did* write, via a rotating log
handler buried in Elephant's own `get_logger`, and this file claimed otherwise
until it was measured. See row 6 and section 4.

The running total of what exists on this Jetson because of us is **one line in
`~/.ssh/authorized_keys`**, verified rather than asserted: after a 200-command
run through the relay, `~/server.log` was byte-identical — same size, same
inode, same mtime — and the relay process held exactly one file descriptor,
`/dev/ttyTHS1`.

**Prefer a change that is not on the arm.** Where there is a choice, put it on
the router or the station host: a DHCP reservation rather than a static address
configured on the Jetson; a script in our git piped in over SSH rather than a
file copied onto the card. The arm may go home in somebody's bag; our
repository will not.

**Ctrl-C did not stop the relay, and nobody noticed for a day.** On
2026-10-01 the operator pressed Ctrl-C on the relay, as row 4 said, and found it
still running on the arm twelve minutes later, holding port 9000 and the serial
port. Ctrl-C ends the `ssh` on the station; on the Jetson the vendor server sits
blocked in `accept()`, never touches its closed stdout, and is re-parented to
init. Two of the assistant's own relays had orphaned the same way earlier that
day, which was noted and not fixed. `scripts/jetson_relay.py` now watches its
own parent process and exits within half a second of the session ending -
verified on the arm by ending the station's `ssh` and finding nothing on port
9000 two seconds later. `--stay` opts out. **If a relay from before this fix is
ever found running**, `ss -tlnp | grep :9000` on the Jetson gives its PID; kill
that PID, not a pattern.

### Forbidden without a separate conversation

These are the changes whose undo is "reflash". None of them are needed to run a
serial relay.

- **`apt upgrade`, or `apt install` of anything.** A JetPack image's kernel,
  bootloader and CUDA stack are version-pinned by NVIDIA; upgrading them through
  plain apt is a well-known way to end up with a board that no longer boots or
  no longer has a working GPU stack. `pymycobot` and `pyserial` are already on
  the image, so there is nothing to install.
- **`pip install`, and especially `pip install -U pymycobot`.** Elephant's own
  demos import that package. Changing its version changes the API underneath
  them, and the vendor image is the only place that combination is known to
  work.
- **Editing a vendor file in place.** As it turns out the relay needs no edit
  and no copy either — section 4 — but the rule stands for anything else:
  read it, work out what it wants, and pass that in from outside.
- **Anything under netplan, NetworkManager or `/etc/network`.** SSH over the one
  Ethernet link is the *only* way into this board — no serial console is wired
  up, and the VNC desktop needs the same network to be reachable. A network
  mistake here is not "revert the file", it is "find a keyboard and a monitor
  for a Jetson". This is why section 2 deliberately declines to apply the
  `ipv4.never-default` fix that `camera-pipeline.md` section 9 applied to the
  other two hosts.
- **Reflashing, or any write under `/boot`.**

**Read-only is not a change.** `lsb_release`, `ls`, `ip`, `groups`, `df` and an
`import` need no row in the table and no permission beyond logging in.

---

## 2. The network segment

*Measured 2026-09-30 from the OptiPlex, arm plugged into the Archer and powered.
No login to the Jetson; everything here is from the outside.*

**The arm needs no network configuration.** The plan expected an unmanaged
switch with no DHCP and proposed inventing a static `192.168.50.x` scheme. That
premise was wrong. The segment is the TP-Link Archer that
`camera-pipeline.md` section 9 documents — `192.168.0.0/24`, nothing in its WAN
port, factory DHCP at `192.168.0.1` — and the Jetson took a lease the moment it
was plugged in.

| Host | Address | MAC | Runs ROS 2? |
|---|---|---|---|
| OptiPlex 5060 (station) | `192.168.0.220` | `54:bf:64:7e:ef:88` | yes — domain 16 |
| Camera Pi 4B | `192.168.0.246` | `d8:3a:dd:40:01:08` | yes — domain 16 |
| **myCobot's Jetson** | **`192.168.0.184`** | **`3c:6d:66:a9:cf:5d`** | **no** — TCP 9000 only |

Domain 16 is from `~/.config/arm_station/ros.env`, not a guess.

### How the arm was identified, given that a DHCP lease carries no label

Four independent signals, none of which needed a login:

- It **appeared in ARP only when the arm was plugged in**. Before that the
  segment held exactly three hosts.
- SSH answers `OpenSSH_8.2p1 Ubuntu-4ubuntu0.13`, which is **Ubuntu 20.04
  focal** — so this is the 2023-refresh image, not the 18.04 one. That settles
  the revision question before logging in, and it is why the vendor login to try
  is `er` rather than `jetson`.
- **VNC is listening on 5900**, and is closed on both other hosts. The vendor
  image ships a VNC desktop; nothing else here does.
- Ping is **0.85–1.13 ms**, so it is on the cable and not routed.

For contrast, the camera Pi answers `OpenSSH_9.6p1 Ubuntu-3ubuntu13.19` (24.04)
and the OptiPlex runs no sshd at all. Reverse DNS and mDNS both returned
nothing, so the banner and the ARP timing are the evidence.

### What was measured

```
ping -c3 192.168.0.184        -> 0% loss, 0.852/0.991/1.131 ms min/avg/max
nc -vz 192.168.0.184 22       -> Connection to 192.168.0.184 22 port [tcp/ssh] succeeded!
nc -vz 192.168.0.184 5900     -> Connection to 192.168.0.184 5900 port [tcp/*] succeeded!
nc -vz 192.168.0.184 9000     -> nc: connect to 192.168.0.184 port 9000 (tcp) failed: Connection refused
nc -vz 192.168.0.184 80/443/3389/8080 -> all refused
```

**Port 9000 refused is the correct state**, not a fault: the vendor's
`Server_280.py` relay is neither deployed nor running. That is section 4's job.
Its host key is now in the OptiPlex's `~/.ssh/known_hosts`, and password auth is
offered (`Permission denied (publickey,password)`), so a login is possible but
has not been attempted.

### Four things to get right

- **One change is needed, and it is on the router, not the arm.** Add a DHCP
  reservation `3c:6d:66:a9:cf:5d -> 192.168.0.184` at `http://192.168.0.1`,
  matching the two reservations section 9 of `camera-pipeline.md` already keeps.
  Without it, `MYCOBOT_HOST` rots at the next lease. Being router-side it
  touches nothing on the Jetson — row 5 of the undo table.
- **Do not add the Jetson to `fastdds.xml`.** That profile's
  `interfaceWhiteList` names *this machine's own* wired address, to stop DDS
  spraying camera traffic across Wi-Fi. It is not a peer list. TCP 9000 is not
  DDS traffic and the Jetson is not a ROS node, so the profile has nothing to
  say about it. Editing it is how local discovery gets broken outright — that
  trap is measured in `camera-pipeline.md` section 9.
- **The Jetson now has a default route to a router with no WAN, so it probably
  has no internet.** Same trap section 9 documents for the other two hosts,
  where it was fixed with `nmcli con mod ... ipv4.never-default yes`. **Do not
  apply that fix here** — section 1 forbids touching this board's network
  config. Treat no-internet as a design constraint instead: everything the
  Jetson needs arrives by `scp` from the OptiPlex. That is the same conclusion
  section 1 reaches by banning `apt` and `pip` there, so the constraint costs
  nothing. Confirm with `ip route` at first login, and check whether a Wi-Fi
  interface is also up — the Nano in this arm usually carries an AC8265.
- **`ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET` still means any ROS machine on this
  switch joins domain 16 and can drive the arm.** The hazard `station_env.sh`
  was written about, now with a real arm on the far end. Nothing in the bench
  stage needs ROS to reach the arm, which is one more reason to keep the relay
  as the only crossing.

### Where the address is configured

In the per-machine file, never in the repo — the same file that holds the domain
id. **Done 2026-09-30**, after the reservation:

```bash
# ~/.config/arm_station/ros.env
MYCOBOT_HOST=192.168.0.184
MYCOBOT_PORT=9000
```

`scripts/station_env.sh` already exports any well-formed `KEY=value` from that
file and lets the environment win, so this needed **no code change** — verified
three ways: sourcing the script exports both values; presetting
`MYCOBOT_HOST=10.0.0.1` overrides the file, as documented; and
`scripts/mycobot_probe.py` with no `--host` now reaches the arm's address
rather than complaining that none is set.

The original file is backed up at `~/.config/arm_station/ros.env.bak-before-mycobot`.

**The reservation itself is believed correct but is NOT verifiable from either
machine.** `camera-pipeline.md` section 9 records why: renewing a lease proves
nothing, because a client asks for its previous address and gets it whether or
not it is reserved. It can only be read back inside the router, comparing MACs
character by character. So if the arm ever answers somewhere other than
`.184`, check the router's list *before* editing anything here.

---

### 2026-10-07: the arm moved to `192.168.50.2`, and its own logs say how

*Read-only on the Jetson. Its clock resets to 2024-06-17 every boot, so only
the order of events counts, not their times.*

```
ssh: connect to host 192.168.0.184 port 22: No route to host
```

ARP for `.184` failed, and so did IPv6 link-local - the new profile disables
IPv6. The operator read `192.168.50.2/24` off the arm's desktop. The logs show
a deliberate change, made from a terminal on the arm:

- `/var/log/auth.log`: `sudo nmcli connection add type ethernet ifname eth0 con-name laptop-direct ipv4.method manual ipv4.addresses 192.168.50.2/24 ipv6.method disabled`, then `nmcli connection up laptop-direct`.
- 2 minutes later: `Accepted password for er from 192.168.50.1`, a session of
  2 h 12 min. `~/.bash_history` ends with `192.168.50.2:5900` - a VNC address.
  So: a laptop cabled straight to the arm, to reach its desktop.
- `syslog`: NetworkManager's `connection-add` audit for uuid `55e8b3dd-...`,
  auto-activated at once. Before it, `eth0` took `192.168.0.184` by DHCP from
  NetworkManager's unsaved default. A saved profile with autoconnect wins at
  every boot, which is why the arm came back on `.50.2` after a reboot.
- When: after 2026-10-03 00:27 and before 2026-10-07, in the boot before the
  one running on 2026-10-07. That is as close as the arm's clock allows.

**This is a change to the arm's network config, which section 1 says needs an
undo row first.** It was not made by an assistant and is not undone here: a
group member's laptop workflow depends on it, so they should be asked.

How the station reached it on 2026-10-07 without touching the arm: a
runtime-only second address on the OptiPlex,
`nmcli device modify eno1 +ipv4.addresses 192.168.50.220/24` (gone on reboot
or `nmcli device reapply eno1`), and `MYCOBOT_HOST=192.168.50.2` per command.
Ping 0.57-1.10 ms, the same as on `.184`. ~~The desktop icon still uses
`192.168.0.184` from `ros.env`, so it cannot reach the arm until one side
changes.~~ **Superseded the same day: option 2 below was taken.** Options as
they stood:

1. Arm back on DHCP, laptop profile kept for direct use: on the arm,
   `sudo nmcli connection modify laptop-direct connection.autoconnect no` and
   a DHCP profile for `eth0`. Changes the arm; needs its undo row.
2. Arm stays on `.50.2`, station follows: `MYCOBOT_HOST=192.168.50.2` in
   `ros.env` and a saved second address on the OptiPlex's wired profile.
   Changes only the station. **TAKEN 2026-10-07**, at the operator's request
   ("fix the arm ip ... so the desktop icon works"): `nmcli connection modify
   "Wired connection 1" +ipv4.addresses 192.168.50.220/24` (the profile stays
   DHCP for `192.168.0.220`), `nmcli device reapply eno1`, and `ros.env`
   edited, with this undo in its comment. Verified: both addresses up from
   the saved profile, the switch side still answering, `run_station.sh
   --check` under `env -i` reporting `mycobot at 192.168.50.2:9000` with the
   DDS profile still applied (its gate looks for `.0.220`, which is
   unchanged), and the launcher's own ssh check passing. Not yet launched
   from the icon. **Undo** once the arm is back on DHCP: `.184` back in
   `ros.env`, then `nmcli connection modify "Wired connection 1"
   -ipv4.addresses 192.168.50.220/24` and `nmcli device reapply eno1`.
3. Both addresses on the arm's one profile. Changes the arm.

## 3. What the arm's computer actually has

*Read off the Jetson over SSH on 2026-09-30. Every command in this section is a
read: `lsb_release`, `ls`, `ip`, `grep`, `sed`, `nmcli ... show`, `ss`, `df` and
one `import`. Nothing was written, installed or started. Per section 1 this needs
no row in the undo table.*

Access was set up by the user running `ssh-copy-id er@192.168.0.184` on the
OptiPlex once — undo-table row 1, now **done**. The login is `er`, the host calls
itself `nano`.

### The box

| | |
|---|---|
| OS | Ubuntu **20.04.6** LTS focal — the 2023-refresh image, as the SSH banner predicted |
| Kernel | `4.9.253-tegra`, L4T **R32.6.1** (JetPack 4.6), built 2021-07-26 |
| Arch | `aarch64` |
| Card | 59 GB usable, **35 GB used, 22 GB free** — so a full `dd` baseline image is ~59 GB |
| Python | **3.8.10** — *not* 3.6, which this plan had assumed |
| `pymycobot` | **4.0.4b5**, a *beta*, user-installed in `~/.local/lib/python3.8/site-packages` from `~/pymycobot-4.0.4b5-py3-none-any.whl` |
| `pyserial` | 3.4, from system `dist-packages` |
| ROS | `/opt/ros/galactic` and `/opt/ros/noetic` both present, plus `~/colcon_ws/src/mycobot_ros2` and `~/catkin_ws/src/mycobot_ros` |
| Docker | installed, `docker0` down |

**Python 3.8, not 3.6, which relaxes a constraint.** Anything we put in
we **pipe into** this machine can use f-strings, `dataclasses` and the walrus
operator. It still cannot use anything 3.9+ — no `dict |` merge, no `list[int]`
annotations without `from __future__ import annotations`. That constraint
applies to `scripts/jetson_relay.py`, which runs here while living in our repo.

**But `python3` is a pyenv shim, which is why we always name the interpreter.**
`~/.bashrc:123-125` runs `eval "$(pyenv init -)"`, so in a login shell
`which python3` gives `/home/er/.pyenv/shims/python3`, while a non-interactive
SSH command gets `/usr/bin/python3`. Both are 3.8.10 today, so nothing breaks
*now*. But if anyone later sets a pyenv global version, anything invoking a
bare `python3` would silently change interpreter. So every command we send
names it absolutely — `ssh er@... '/usr/bin/python3 -'` — and nothing here
relies on `PATH`.

### The serial port

```
crwxrwxrwx 1 root tty     238, 1 /dev/ttyTHS1
crw-rw---- 1 root dialout 238, 2 /dev/ttyTHS2
```

- **No `/dev/ttyUSB*`, no `/dev/ttyACM*`, no `/dev/ttyAMA*`.** This settles the
  question the plan flagged as a stop-and-re-plan: there is **no** external
  USB-serial path to the servo bus on this revision, so the OptiPlex genuinely
  cannot talk to the arm directly and a relay on the Jetson is required.
- **`/dev/ttyTHS1` is mode 0777.** `er` is *not* in `dialout` — its groups are
  `er adm tty uucp cdrom sudo audio dip video plugdev i2c lpadmin gdm lightdm
  nopasswdlogin sambashare weston-launch gpio jtop` — but the port is world
  read/write, so it can open it anyway. Do not "fix" the group membership; the
  permissions already work and changing them is a change with no benefit.
- The vendor's own nodes confirm the parameters: `/dev/ttyTHS1` at **1000000**
  baud, in `mycobot_280jn/listen_real.py:14-15`, `follow_display.py:13-14`,
  `simple_gui.py:10` and `slider_control.py:20`.
- **Nothing is holding the port.** No mycobot/elephant/robot systemd units exist
  at all (`systemctl list-units` returns "0 loaded units listed"), and nothing
  listens on 9000. Undo-table row 4 — the relay taking the port from the vendor
  demos — is therefore a future conflict with *manually started* demos, not with
  a service.

### What is listening, and the second way in

```
0.0.0.0:22     sshd
0.0.0.0:5900   x11vnc (pid 7981)
0.0.0.0:111    rpcbind
127.0.0.1:631  cups        127.0.0.1:2947  gpsd        127.0.0.1:43737
10.42.0.1:53   dnsmasq
```

**Nothing on 9000**, as expected before section 4.

**The arm broadcasts its own Wi-Fi access point.** `wlan0` is not a client —
it is a NetworkManager AP:

| | |
|---|---|
| SSID | `ElephantRobotics_AP_53d7` |
| Mode | `ap`, `ipv4.method: shared` → `10.42.0.1/24` with dnsmasq handing out leases |
| Security | **`wpa-psk`** — so it is not an open network. `psk-flags: 0` means the passphrase is stored in the connection file and readable with sudo. |
| Clients | none attached at the time of measurement |

So there are **two** network paths onto the arm's computer, not one: the Archer
cable, and this AP. That matters twice over. It is a second route to the
unauthenticated port 9000 once the relay runs, and it is a second route to a
login on a box where **`er` has passwordless sudo** (`sudo -n true` succeeds).
Turning the AP off would be a change under section 1's netplan/NetworkManager
ban, so **do not**: it is also plausibly how the arm is meant to be reached when
there is no switch, and killing it could strand us. Record it, keep the segment
WAN-less, and revisit if the exhibit ever goes somewhere public.

### The network, from the inside

```
eth0   192.168.0.184/24         default via 192.168.0.1 dev eth0 metric 20100
wlan0  10.42.0.1/24 (its own AP)
INTERNET: NO          (ping 8.8.8.8 -> unreachable)
```

**No internet, exactly as section 2 predicted** — and NetworkManager has
*already* demoted the Archer's default route to metric 20100, the same +20000
connectivity-check penalty `camera-pipeline.md` section 9 measured on the other
two hosts. So the route problem is self-correcting here and needs no `nmcli`
change, which is convenient given that section 1 forbids one.

### Who touched it last

`~/.bash_history` ends in Elephant's own factory QA work. **Do not trust the
date on it.** Both this machine and the OptiPlex report their clocks as
`2024-06-17`, the Jetson has no internet and so no NTP, and the home directory
holds files stamped Sep 2024 through Jun 2025 — i.e. in that clock's future. So
file mtimes here order events but do not date them, and every `2026-09-30` in
this document comes from the working session rather than from either machine.

**Worse: the clock restarts at the same moment on every boot, so mtimes do
not even order events across boots** (found 2026-10-02). Every boot in
`last -x reboot` reads `Sat Jan 1 02:00`. After boot, the clock is set to
about `2024-06-17 22:29`, presumably a saved time that never advances
without NTP. `~/.bash_history` was last written at `2024-06-18 12:28` by
that clock, by the operator's bench run from the stick, which is LATER
than the clock read after that day's boot. A file stamped
`2024-06-17 22:35` therefore says nothing about *which* boot wrote it. That
day, `~/mycobottesttool/main.py` and two test reports carried times 6-13
minutes after boot. They read as someone using the factory tool that
morning, and an assistant said so. The 2026-09-30 archive held all three
with identical times. **To date anything here, compare it with the archive,
not with the clock.**
What the history shows is: building
a test tool with `pyinstaller`, cloning
`http://192.168.1.10/testtool/mycobot_280_testtool.git` from an internal
Elephant server, and installing from Tsinghua's PyPI mirror. `~/mycobottesttool`
is that tool. **Nothing of ours is on this box**, which is worth knowing: the
undo table exists to preserve the *vendor's* state, not our own earlier work.

### The factory test report, and why it is worth reading

`~/myCobot 280 for Jetson Nano_12_1_2025-04-17.xlsx`, root-owned, is Elephant's
出厂测试报告 — factory test report. Product `myCobot 280`, spec `Jetson Nano`,
production order 12, **serial number 1**, inspector `QC1`, dated 2025-04-17.

**Seventeen of its twenty test rows say 未测试 — "not tested".** Every functional
one:

| Marked 合格 (pass) | Marked 未测试 (not tested) |
|---|---|
| appearance check | DC power, product connection, servo parameter query, return-to-zero, **joint test**, atom IO, atom colour, atom button, **gripper**, motor voltage, version query, suction pump, current, burn-in/ageing, basicIO, network, USB |
| packaging and accessories | |
| structure ("no foreign objects inside") | |

The verdict row 结果判定 has **neither** 合格 nor 不合格 ticked, and the
inspector signature line is blank.

Most likely this is unfilled paperwork rather than twenty skipped tests — but
the cells do not say "blank", they say *not tested*, which is an assertion. Two
things follow, and neither is alarmist:

- **Do not treat the arm as known-good out of the box.** A dead servo or a
  non-responsive Atom is consistent with this sheet. That raises the value of
  section 5's `set_color` and `get_angles` probe, which is precisely a
  DC-power/connection/servo-query test done ourselves, at zero mechanical risk.
- **It is a reasonable thing to raise with Elephant**, quoting order 12, serial
  1, QC1, 2025-04-17 — while the arm is new. Their answer costs nothing and
  might be "here is the real report".

A copy is outside the repo; the original on the Jetson is untouched.

---

## 4. The relay

*STATUS: the vendor's file has been **read** on the box, so what it does is
EMPIRICAL. Running it is FORWARD-LOOKING — as of this writing it has not been
started, and **nothing has been written to the Jetson**.*

On the 280 JN the Jetson reaches the basic board over an internal UART,
`/dev/ttyTHS1` at 1000000 baud, and section 3 confirmed there is no external
USB path. So something on the Jetson has to hold that port and offer it over
the network. That something is the "passthrough", and the word is worth being
precise about:

**A passthrough is not a mode the Jetson has.** It is not a setting to enable.
It is a *program* that listens on a TCP port and copies bytes to and from the
serial port. Elephant supplies that program — `~/pymycobot/demo/Server_280.py`,
already on the vendor image, from a git clone dated 2024-10-21. "Use the Jetson
as a passthrough" therefore means "run that program", and the whole job is
running it with the right arguments.

### Why no edit to the vendor's file is needed

Two of its defaults are wrong for this machine:

- it opens **`/dev/ttyAMA0`**, a Raspberry Pi's serial device, which does not
  exist here;
- it derives its bind address from **`wlan0`** via a `SIOCGIFADDR` ioctl, and
  on this arm `wlan0` is the Wi-Fi access point at `10.42.0.1` — so it would
  bind somewhere unreachable from the switch.

**Both live only inside its `if __name__ == "__main__":` block**, which does not
run on import. The class takes every value as an argument:

```python
class MycobotServer(object):
    def __init__(self, host, port, serial_num="/dev/ttyAMA0", baud=1000000)
```

and the module is inert on import — checked statement by statement: ten
imports, a docstring, one constant, one function, the class, and the guard.
Nothing acts.

So Elephant already built it to be pointed wherever you like. The right move is
to import their code and construct it with the right arguments, which uses
their protocol handling **verbatim** — the point being that a failure then
indicates our wiring rather than our framing.

**Superseded in part, 2026-10-01:** their framing turned out to be the failure.
Their `read()` loses replies on this arm and is now replaced in our file - see
"Their read() loses replies on this arm" below. Everything else of theirs is
still used verbatim, and their file is still untouched.

**This corrects an earlier plan.** The plan for this work was written before the
arm arrived, from reading the file on GitHub, and called for vendoring a patched
copy into `scripts/jetson/` plus a systemd unit and a README, all deployed onto
the arm. Finding the file already on the box should have shrunk that plan;
instead it kept its shape until the question "are you suggesting more than a
passthrough?" was put directly. It was.

### How it is started

`scripts/jetson_relay.py` **lives in this repository and is never copied onto
the robot.** It is piped in over SSH, runs in memory, and is gone when the
session ends:

```bash
ssh er@192.168.0.184 '/usr/bin/python3 -' < scripts/jetson_relay.py
```

Ctrl-C and the Jetson is byte-identical to five seconds earlier — nothing
created, nothing edited, nothing enabled, and the vendor's desktop demos can
reach the arm again at once.

It refuses with an explanation rather than a traceback if `/dev/ttyTHS1` is
absent, if it is not readable, if `Server_280.py` has moved, or if something
already holds port 9000. Run on any other machine it says so and exits, which
is how it behaves on the OptiPlex.

**The systemd unit is out of scope.** It was the only part of this that would
persist across reboots and the only part that would change the arm's behaviour
unattended — holding the serial port so Elephant's own demos could not reach
it. Nothing in the bench stage needs it. If the finished exhibit does, that is
a separate decision taken with the arm in a trailer, not with a robot that may
go home in a bag.

### What the vendor's relay does, read from their code

| | |
|---|---|
| Transport | `bind`, then `listen(1)` — **one client at a time** |
| Blocking | `__init__` ends in `self.connect()`, an infinite accept loop. There is no `run()` and it never returns |
| Serial | `serial.Serial(dev, baud, timeout=0.1)` — a **0.1 s** read timeout, not the 0.5 s an earlier draft assumed |
| Framing | raw byte relay. **Corrected 2026-10-01:** its `has_return` check is commented out, so it waits up to 0.5 s for a reply after EVERY command; and its `read()` loses replies on this arm (below) |
| GPIO | `import RPi.GPIO as GPIO` at module top, reached only when `command[3] == 170` |

Three things in there to know about.

**The `RPi.GPIO` import works, with noise.** Jetson.GPIO provides the shim and
prints, on one line so a symptom-grep finds it:

```
WARNING: Carrier board is not from a Jetson Developer Kit. WARNNIG: Jetson.GPIO library has not been verified with this carrier board, WARNING: and in fact is unlikely to work correctly.
```

(`WARNNIG` is the vendor library's own typo.) GPIO is only touched on opcode
170, which our stack never sends, so this is stderr noise — but **do not send
GPIO commands to this arm**, because the library itself says it is unlikely to
work on this carrier board.

**There is no `SO_REUSEADDR`.** A relay stopped with Ctrl-C leaves port 9000 in
`TIME_WAIT`, and the next start dies with:

```
OSError: [Errno 98] Address already in use
```

Characterising the arm means starting and stopping many times, so
`jetson_relay.py` sets the option on the socket their class is about to create
— in **our** file, rather than by editing theirs. `--no-reuseaddr` turns that
off.

**Port 9000 is unauthenticated.** Anything that can reach this Jetson can drive
the arm by opening a socket — over the switch, *or* over the
`ElephantRobotics_AP_53d7` Wi-Fi the arm broadcasts (section 3). That is
Elephant's design and is not fixable without replacing the relay. It is a
reason the segment has no WAN.

### Their read() loses replies on this arm, and is replaced (2026-10-01)

Through their relay about half of all `get_angles` requests came back empty,
and most `set_fresh_mode(1)` requests, while limits, `get_fresh_mode` and
`set_fresh_mode(0)` were answered every time. Raw serial with the relay stopped
(`scripts/mycobot_raw_serial.py`) showed the board answering every one, in
7-10 ms for `get_angles`. Their `read()` was losing the answers, in two ways:

- **This port also carries the servo bus.** About 140 bytes of servo traffic
  arrive before each `get_angles` reply. When the byte just before the reply
  is `0xfe` - servo 6's checksum, which moves with the readings it reports -
  the stream reads `fe fe fe 0e 20`. Their parser takes the first two `fe` as
  the header and the third as a signed length of -2, and ignores everything
  after it until its 0.5 s wait expires. How often depends on the pose.
- **It discards any frame equal to the command**, as if the line echoed. It
  does not, and the board's acknowledgement of `set_fresh_mode(1)` is byte for
  byte the command.

`scripts/jetson_relay.py` therefore runs their class through
`with_strict_reads()`, a subclass whose `read()` takes the first complete frame
whose opcode matches the command, reading the length unsigned and requiring the
closing `fa` where the length puts it. At one pose, minutes apart: `get_angles`
unanswered 114 of 235 with theirs, 0 of 906 with ours, and the bridge's reads
went from about 2 Hz to the 15 Hz it asks for. `--vendor-parser` restores
theirs. The full story is in `docs/mycobot-teleop-investigation.md`, entry "the
board answers every read".

### The relay writes a log file, and this document said it did not

**A claim in this file was false and the measurement caught it.** Section 1 and
an earlier draft of this section both said that running the relay writes
nothing to the Jetson. It does. Elephant's `get_logger` contains:

```python
save = logging.handlers.RotatingFileHandler("server.log", maxBytes=10485760, backupCount=1)
```

A **relative** path, opened when `MycobotServer.__init__` runs. The relay's
working directory is the login home, so starting it appends to
`/home/er/server.log` — a file their own earlier runs had already created
(365,139 bytes, and no `server.log.1`, so it has never rotated). It then gets
two records per command, each formatting every byte as hex.

This was found by looking at `/proc/<pid>/fd` while the relay was up, which
showed `3 -> /home/er/server.log` open write-only. It was not found by reading
the code first — the handler is three levels down from anything the relay's
own docstring mentions.

**How it is stopped.** The constructor opens the file and never returns, so
there is no window in which to remove the handler afterwards. The only point of
control that does not involve editing Elephant's file is to replace the handler
*class* before their module is imported, which is what
`jetson_relay.py --vendor-log` does:

| `--vendor-log` | Behaviour | `get_angles()` p50 |
|---|---|---|
| `file` | Elephant's original. **Writes `server.log`.** | 19.74 ms |
| `console` | **default** — no file, their stdout kept | **17.17 ms** |
| `none` | neither; drops the per-command hex formatting too | 16.71 ms |

So the file handler cost **2.6 ms per round trip** and the console handler a
further 0.5 ms. `console` is the default because it takes almost all of the
win while leaving the relay's output visible, which is worth more than half a
millisecond when something goes wrong.

**Verified, not assumed.** With the default, a 200-command latency run left
`~/server.log` byte-identical — same size, same inode, same mtime — and
`/proc/<pid>/fd` held only `/dev/ttyTHS1`.
`test_the_vendor_log_file_handler_is_suppressed_by_default` guards it, including
that the patch happens *before* the vendor import, since afterwards is too
late.

### Port 9001: the servo bus, passed on (2026-10-13, D-036)

The relay also listens on port 9001 (`--bus-port`; 0 switches it off) and
streams to one client what it used to drop: the board's poll of every servo
before each command, and its goal writes. `mycobot_bridge` reads it for
contact detection (section 14). With nobody connected the command path is
exactly as before; with someone connected it reads what it would have
dropped, as `--tap` does, into a bounded queue sent from its own thread, so
a slow client cannot delay a command. Unauthenticated, like 9000, but it
only ever sends. A port that will not bind turns detection off, never the
relay.

---

## 5. Joint conventions

*PARTLY EMPIRICAL as of 2026-10-01. **joint1, joint2 and joint6 are verified
against the physical arm.** joint3, joint4 and joint5 are **ASSUMED identity by
an explicit operator decision** - see "The three joints nobody checked" below,
which records what that assumption rests on and what would overturn it. The vendor's code has also been
read, which is evidence about intent but never settles it. See "What the arm
itself confirmed" below for what was observed and what it does and does not
cover.*

**The hypothesis:** `q_urdf[i] == deg2rad(get_angles()[i])` for each joint — no
sign flip, no offset.

**What the vendor's own code for this exact model does**, from
`~/colcon_ws/src/mycobot_ros2/mycobot_280/mycobot_280jn/mycobot_280jn/listen_real.py`
on this Jetson:

```python
radians_list = [ res[0] * (math.pi / 180), ... res[5] * (math.pi / 180) ]
```

Six elements, degrees to radians, **no negations and no offsets**. So the
hypothesis is not a guess about what the firmware might do, it is what Elephant
themselves do with the same numbers on the same hardware. It is still not
verified: their URDF uses different joint names and a different link
decomposition, and ours was re-derived from `github.com/tylerjw/mycobot`. Two
chains that agree on the *numbers* can still disagree on which physical joint
each number belongs to.

**Their joint names, for reference when comparing** — note they are offset by
one from the obvious reading, and there are six of them:

```
joint2_to_joint1  joint3_to_joint2  joint4_to_joint3
joint5_to_joint4  joint6_to_joint5  joint6output_to_joint6
```

### What the arm itself confirmed, 2026-10-01

**joint1 and joint6 move the right link, in the right direction.** Observed by
the operator with RViz beside the physical arm, using
`arm_hardware/launch/conventions_check.launch.xml`.

**How it was done safely, which took two wrong turns to arrive at.** The first
instruction given was "push a joint by hand". That was bad advice and the
operator was right to decline it: *with the servos energised the arm is rigid*,
and forcing it fights the position loop, spikes current and is how hobby-grade
servo gearing gets stripped. They wiggled it gently instead, which proved the
read path was live but could settle neither sign nor joint identity.

The method that works is `release_servo(j)` on **gravity-neutral axes only**:

| Joint | Why it is safe to release | Why it is informative |
|---|---|---|
| **joint1** | its axis is **vertical at every pose**, so gravity exerts no torque about it and it cannot slump | the base yaw, one end of the chain |
| **joint6** | bare flange, negligible mass | the wrist roll, the other end |

joint2 to joint5 carry the arm's weight, so releasing any of them drops it.
They were deliberately left energised.

**What this does and does not establish.** It establishes **joint identity and
direction** for those two: the right link moved on screen, the right way. It is
a qualitative check and not a calibrated magnitude one — the pose moved only
1.2 deg on joint1 and 0.8 deg on joint6 across the session, which is plenty to
see a direction in RViz and not enough to measure a gain. The magnitude was
already settled separately, numerically, in section 8: four joints converted to
exactly the degrees the probe reported.

**What is still open: joint2 to joint5.** A sign flip there is entirely
plausible — shoulder and elbow axis conventions are the ones vendors most often
differ on, and an index swap between joint4 and joint5 would be invisible in
anything measured so far. **So Cartesian control stays gated.** Joint-space
control does not: a wrong mapping there moves a visibly wrong joint and is
obvious and harmless, which is why it comes first.

**How those four get verified without releasing them**: under power, through
the command half of the bridge. Commanding joint2 a couple of degrees and
watching RViz is the same observation as above with the servos doing the work
instead of fingers, and it needs no throwaway code — it is the first
integration test the command path earns.

**`is_servo_enable()` is not the check for this.** It returned `1` for all six
joints both before and after `release_servo`, while the joints really were
free. Whatever it reports, it is not torque state, and reading it as
confirmation would have been wrong in both directions. The tactile test is the
check, and `focus_servo(j)` put both back - verified by
`is_all_servo_enable()` returning 1 with error code 0.

### joint2, verified by making the model predict first

*EMPIRICAL, 2026-10-01.*

**Identity**: commanding `joint2` through `arm_trajectory_controller` moved the
physical second joint, the one directly above the base rotation. The operator
watched an 18-second sweep of 21.8 degrees and confirmed it.

**Direction** took three attempts and the method is the lesson. A 5-degree move
was missed because nobody was looking at that second. A plus-and-minus sweep was
seen, but a sweep goes both ways so it cannot say which way *positive* goes.
What worked was **making the model commit first**: read `base_link` to `tcp`
from TF, command one direction only with a ten-second countdown, read TF again,
and print what the URDF says happened before asking the operator anything:

```
THE MODEL PREDICTS the tool went UP by 31.9 mm, and BACK by 32.9 mm
```

The operator confirmed up and back. **The prediction being on the record before
the question is asked is what makes the answer evidence** rather than agreement -
asking "did it go up?" invites yes.

### The three joints nobody checked

**joint3, joint4 and joint5 are assumed identity. This is a decision, not a
measurement**, taken by the operator on 2026-10-01 in these words: *"lets go
ahead and assume the other joints are good for now too and go ahead and start
testing, and then we can reevaluate by comparing rviz with real arm if we see
divergence. well just be careful when testing."*

**What the assumption rests on.** Elephant's own `listen_real.py` for this model
converts all six angles with nothing but `deg * pi/180`. Three of six joints -
one at each end of the chain and one in the middle - are now measured to match
that. A mapping that is identity on joint1, joint2 and joint6 and non-identity
on exactly joint3 to joint5 is not impossible, but it is not the shape vendor
differences usually take.

**What it costs, stated plainly.** A sign error on joint3 to joint5 would not
show up in joint-space control as anything worse than a visibly wrong joint
moving. Under Cartesian control it shows up as the end effector travelling
somewhere nobody asked for, because IK distributes a Cartesian request across
*all* joints - so one wrong sign corrupts the whole solution, not one joint.

**The mitigation the decision depends on, and it is a real one**: RViz running
beside the arm, with the operator watching for divergence. That works because
the state path is verified exact - `/joint_states` matches the arm's measured
pose to the digit - so the model is a faithful rendering of what the URDF
believes. If the arm and the model ever disagree about which link is where, the
assumption is wrong and visible in the same second.

**What would close it properly**: the same model-predicts-first procedure above,
run on joint3, joint4 and joint5. Each takes about a minute with the stack
already up. **Do it before anything carries a payload or runs unattended**, and
before the enclosure is the only thing between the arm and a person.

### Two things in that file worth copying

**`get_angles()` can return garbage, and the vendor guards against it.** Their
loop contains:

```python
if res[0] == res[1] == res[2] == 0.0:
    continue
```

An all-zeros read is treated as a bad frame and skipped, not published. Our
bridge needs the same guard — an all-zeros `/joint_states` on a real arm would
be read as "fully extended at the home pose" and, with `closed_loop:=true`,
could produce a large commanded correction from a frame that meant nothing.
Write the guard before the arm ever moves, not after.

**They poll at 30 Hz** (`rate = self.create_rate(30)`). That is supporting
evidence for the "roughly 25 Hz" guess in `raspberry-pi.md` section 8 — which
section 6 has since **measured at 102.6 Hz and falsified**. So their 30 Hz was a
conservative choice, not a hint at a limit.

---

## 6. Proof of life, and the joint limits

*EMPIRICAL — 2026-09-30, arm powered, over SSH to the Jetson using the
`pymycobot` already installed there, straight down `/dev/ttyTHS1`. **No relay
and no installation was needed for any of this.** Nothing called `send_angles`,
`send_radians` or `send_coords`; the only command that wrote anything was
`set_color`, which changes an LED.*

### The arm answers, and it is healthy

| Call | Result |
|---|---|
| `is_power_on()` | `1` |
| `is_controller_connected()` | `1` |
| `is_all_servo_enable()` | `1` |
| `get_error_information()` | `0` — no error |
| `get_system_version()` | `7.3` |
| `get_basic_version()` | `-1` — a failed or unsupported read, see below |
| `get_fresh_mode()` | **`0`** — sequential queue, *not* refresh mode |
| `get_servo_voltages()` | `[12.2, 12.3, 12.2, 7.3, 7.0, 7.6]` V |
| `get_angles()` | `[-15.64, -1.49, -1.05, 1.14, 0.96, -72.33]` deg, stable across five reads |
| `set_color(0, 255, 0)` | accepted; the Atom turns green |

**This is four of the factory report's blank rows, done ourselves.** DC power,
product connection, servo parameter query and motor voltage all pass. The joint
test and return-to-zero rows stay blank until something moves, which is plan
section 5.

**The voltages split into two groups**, `[12.2, 12.3, 12.2]` for J1-J3 and
`[7.3, 7.0, 7.6]` for J4-J6. That is the 280's two servo sizes, not a fault —
the large base joints and the small wrist joints run different rails. Both
groups are tight, which is what a healthy arm looks like. Re-read them if a
joint ever misbehaves.

**`get_fresh_mode()` is 0.** Sequential-queue mode is the default, and it is the
wrong one for teleop: `cartesian_teleop` publishes at 50 Hz, and a sequential
queue would build an unbounded backlog so the arm falls further behind the
operator forever. `set_fresh_mode(1)` — always execute the latest command — must
be sent at connect time by whatever ends up owning the socket. Do not rely on
the default.

**`get_basic_version()` returning `-1` is unexplained** and worth one look
later. `get_system_version()` answers 7.3, so the link is fine; `-1` is what
pymycobot returns for a reply it could not parse. It is not blocking anything
and may be a quirk of the 4.0.4b5 beta on the Jetson.

### The joint limits were wrong in our URDF

**The headline finding.** `get_joint_min_angle` / `get_joint_max_angle` read
off the firmware, against what `mycobot_280_macro.xacro` claimed "from the
vendor spec sheet":

| Joint | Firmware | URDF before | Verdict |
|---|---|---|---|
| J1 | −168 / +168 | ±165 | URDF tighter — fine |
| J2 | **−140 / +140** | ±165 | **URDF was 25° too loose** |
| J3 | **−150 / +150** | ±165 | **URDF was 15° too loose** |
| J4 | **−150 / +150** | ±165 | **URDF was 15° too loose** |
| J5 | **−155 / +160** | ±165 | **too loose, and firmware is ASYMMETRIC** |
| J6 | −180 / +180 | ±179 | URDF tighter — fine |

So the vendor's spec sheet disagrees with the vendor's own firmware on four of
six joints, and the firmware is the one that rejects commands — with error
codes 1-6, the "joint limit exceeded" range. A URDF looser than the firmware
buys no travel at all; it just lets teleop issue commands that bounce. This
also matters for `enforce_command_limits` (section 1 of the plan): that clamp
is *against the URDF's* `<limit>`, so it is worthless wherever the URDF is the
looser of the two.

**Fixed 2026-09-30.** `mycobot_280_macro.xacro` now carries a per-joint
`lim_table` holding the **tighter of firmware and spec on each side**, so J1
stays at 165° and J6 at 179° while J2/J3/J4/J5 come in to the firmware's
values. `test_joint_limits_match_the_firmware` pins the numbers and
`test_no_joint_limit_is_looser_than_the_firmware` pins the *invariant*
independently — and that second test earned itself immediately by catching
J5's upper limit rounded 3e-6 rad the wrong way. **Round a limit inward,
always.**

**What it cost, measured rather than assumed.**
`scripts/measure_jog_limits.py` run either side of the change:

| | summed six-direction jog | `-z` travel | `-z` limited by |
|---|---|---|---|
| before | 1.904 m | 0.4133 m | nothing — ran out of reach |
| after | **1.894 m** | **0.4043 m** | **joint2** |

Five of the six directions are bit-identical. The whole cost is **9 mm on
`-z`**, and in exchange `-z` is now honest about walling on joint2 — the joint
the firmware cuts hardest. 370 tests in `arm_teleop` pass.

### Round-trip latency and sustainable rate

*Measured 2026-09-30 on the Jetson, straight down `/dev/ttyTHS1` at 1000000
baud. **No TCP relay in the path** — these are the serial numbers alone, and
every call is a getter.*

| Call | p50 | p95 | p99 | max | failures |
|---|---|---|---|---|---|
| `get_angles()` | **8.84 ms** | 12.03 | 18.05 | 30.73 | 0 / 200 |
| `get_coords()` | 9.04 | 12.97 | 15.83 | 15.83 | 0 / 100 |
| `is_all_servo_enable()` | 9.69 | 12.74 | 17.81 | 17.81 | 0 / 50 |
| `get_error_information()` | **2.95** | 3.68 | 4.13 | 4.13 | 0 / 100 |
| `is_moving()` | **2.06** | 3.11 | 3.83 | 3.83 | 0 / 100 |

```
sustained get_angles():  514 reads in 5.01 s  ->  102.6 Hz, 0 bad (0.0%)
paced 25 Hz -> 25.2 Hz achieved, 0/75  ticks late, 0 bad reads
paced 30 Hz -> 30.1 Hz achieved, 0/90  ticks late, 0 bad reads
paced 50 Hz -> 50.1 Hz achieved, 0/150 ticks late, 0 bad reads
all-zero frames: 0 out of 300 reads
```

**This falsifies the repo's standing assumption.**
`docs/raspberry-pi.md` section 8 said *"roughly 25 Hz with a ~40 ms round
trip"*. The link is about **four times faster** than that on both axes, and
that doc has been corrected with the guess quoted, per its own section 7 rule.

Four things follow.

- **`/joint_states` at 50 Hz from real hardware is comfortable**, not
  aspirational. `cartesian_teleop` runs at 50 Hz and the controllers at 100 Hz;
  the link holds a paced 50 Hz with zero late ticks.
- **The two cheap calls are a third the cost of the expensive ones.**
  `is_moving()` and `get_error_information()` come back in 2-3 ms, so a
  continuous error poll — which section 6 of the plan wants anyway — is nearly
  free and should not be traded away to save bandwidth.
- **9 ms of blocking serial does not fit in a 10 ms control period**, and
  through the relay it is **17 ms**, which is nearly two periods. The
  controllers' `update_rate` is 100. This is the fact that decides the driver
  architecture, and it is in plan section 7 — measuring the relay turned a
  close call into a settled one.
- **Zero all-zero frames in 300 reads.** The vendor's
  `if res[0] == res[1] == res[2] == 0.0: continue` guard (section 5) is still
  worth copying — it costs one line and guards a mode we have not provoked —
  but it is not a common failure on a healthy link.

**Reproduced, and the spread matters.** The table above came from an ad-hoc
script; `scripts/mycobot_probe.py latency` now does the same thing and was run
again on the same arm minutes later:

```
get_angles()  n=60   p50 10.73  p95 16.09  p99 32.04  max 32.04 ms  bad 0
```

So `get_angles()` p50 sits somewhere around **8.8-10.7 ms** across runs, which
**straddles the 10 ms control period** rather than sitting comfortably under
it. Quote the range, not either single figure. It strengthens the architecture
conclusion below rather than weakening it: a call whose median is sometimes
*above* the period definitively cannot block inside it.

### End to end, through the relay — measured 2026-09-30

*The relay was held up in the foreground over SSH for a few minutes and then
stopped. Client is `scripts/mycobot_probe.py` on the OptiPlex via a venv at
`~/.venvs/mycobot` (pymycobot 4.0.7).*

**The prediction above was wrong, and by a lot.** It said "ping is ~1 ms, so
end-to-end should land near 10-12 ms and 80-90 Hz, but that is arithmetic."
The arithmetic was the mistake — the second time on this task that adding
numbers up beat measuring them, and the second time it lost:

| | serial only, on the Jetson | through the relay, from the OptiPlex |
|---|---|---|
| `get_angles()` p50 | 8.8 – 10.7 ms | **17.2 ms** (19.7 with the vendor log on) |
| p95 | 12.0 ms | 21.5 ms |
| max | 30.7 ms | 25.8 ms |
| sustained | 102.6 Hz | **55.6 Hz** |
| paced 50 Hz | achieved, 0 late | achieved, 0 late |
| failures | 0 / 200 | **0 / 200** |

The relay costs **roughly +7 ms and halves the rate**, not the +1 ms that
adding the ping suggested. Round-trip ping is genuinely ~1 ms; the rest is the
relay's own single-threaded `recv` → serial write → serial read → `sendall`
cycle on a Jetson Nano, plus 2.6 ms of log writing that is now suppressed.

**Nagle's algorithm was the obvious suspect and it is not the cause.** Elephant
set no `TCP_NODELAY`, so a classic 10-40 ms coalescing delay was the
hypothesis. Tested by patching the client socket: p50 19.28 ms without,
19.65 ms with — a 2% difference, inside the noise. **Hypothesis falsified**;
recorded because a plausible wrong answer left unrecorded gets re-derived.

### The 50 Hz problem this creates

`cartesian_teleop` runs at **50 Hz**. The relay sustains **55.6 Hz**, and it
accepts **one client at a time** (`listen(1)`). So:

- reading `/joint_states` at 50 Hz uses **90% of the whole link**, with nothing
  else on it;
- a bridge that both reads state and writes commands at 50 Hz needs **100 Hz of
  round trips on one connection** — nearly double the ceiling.

That is a design constraint on the bridge, not a tuning detail. Either the
state reads get decimated (25-30 Hz state against 50 Hz commands), or both run
near 25 Hz. It cannot be discovered from the serial-only numbers, where 102 Hz
made 50 + 50 look comfortable.

**What these numbers are still not.** They are all **reads**. The write path,
`send_angles`, is completely unmeasured, because nothing has been commanded to
move — and a write may well cost more than a read, since the arm has to act on
it.

**Re-run them rather than citing them.**

```bash
# on the arm's Jetson, over its internal serial
ssh er@192.168.0.184 '/usr/bin/python3 - --serial /dev/ttyTHS1 latency' < scripts/mycobot_probe.py

# from the station host, once the relay of section 4 exists
python3 scripts/mycobot_probe.py latency        # reads $MYCOBOT_HOST
```

### The arm knows where it is at power-on — SETTLED 2026-10-01

*EMPIRICAL AND SETTLED. **The encoders are absolute.** The first attempt to
prove it, on 2026-09-30, was void - the arm had been hand-straightened to the
zero pose before boot, so a true read and a re-zero emitted identical numbers.
The second attempt, on 2026-10-01, settled it decisively and by accident: the
arm was powered down standing up, drooped under gravity while unpowered, and
reported the new drooped pose on power-up. See "Gravity settled it" below.*

**No homing sweep, and no need to park it anywhere particular first.** On the
very first connection, before anything had been commanded, `get_angles()`
returned:

```
[-15.64, -1.49, -1.05, 1.14, 0.96, -72.33]
```

**J6 read −72.33°.** An incremental encoder zeroes at power-up and would have
reported `0.00`; reading an arbitrary non-zero angle means the servos know
their absolute shaft position. That is also why nothing in this workspace homes
the arm and why the first `get_angles()` ever issued returned a usable pose.

**The gap, as written before the power cycle:** this does not separate
"absolute encoder" from "value retained in RAM since the last power-up",
because it is not known whether the arm was power-cycled between Elephant's
factory work and that first read. The test that settles it: read the angles,
hand-pose a joint a long way with the servos released, power-cycle, read again.
If the new pose comes back, it is absolute.

#### Gravity settled it, 2026-10-01

The arm was powered down standing near vertical and left alone. While unpowered
the servos cannot hold, so it **drooped**. On power-up:

| Joint | Before power-off | After power-on | moved | can gravity torque this axis? |
|---|---|---|---|---|
| J1 | 0.87° | 1.14° | **0.3°** | **no** - its axis is vertical at every pose |
| J2 | 0.00° | **130.60°** | **130.6°** | yes, the shoulder |
| J3 | −0.70° | −0.43° | 0.3° | yes, but see below |
| J4 | −0.70° | **−132.53°** | **131.8°** | yes |
| J5 | 0.43° | −20.21° | **20.6°** | yes, partially |
| J6 | −0.43° | −0.70° | 0.3° | **no** - bare flange, negligible mass |

**The pattern is the proof, not the magnitudes.** The joints gravity can torque
moved by 20–132 degrees. The two it cannot — J1, whose axis is vertical at
every pose, and J6, a bare flange — moved 0.3 degrees, which is read noise.
Nothing but a physical fall produces that split.

So the three hypotheses this document carried for a day resolve cleanly:

- **re-zero at boot** would have reported zeros. It did not.
- **a value retained in RAM** would have reported the pre-shutdown pose. It did
  not, and RAM does not survive a power cut anyway.
- **absolute encoders** predict exactly this: a new, physically plausible pose
  that nobody commanded. **Confirmed.**

The operator confirmed by eye that the arm was drooping, which is what rules
out the remaining reading — that the numbers were fiction that merely happened
to look plausible.

**What this buys.** `get_angles()` immediately after power-on is trustworthy,
no homing sweep is needed, and nothing in this workspace has to find a datum.
The state bridge can publish from its first read.

**What it costs, and this is the operational half.** The arm **falls when power
is cut**, and this run shows how far: 130 degrees at the shoulder, ending with
part of the arm resting on something. Two consequences:

- **Park it folded and compact before powering down.** A compact pose has
  nowhere to fall to. This was already the advice below; now it has a number
  attached.
- **A drooped arm wakes up near its limits.** J2 came back at 130.6° against a
  ±140° firmware stop — **9.4 degrees of headroom**, inside the 5-degree margin
  the bench scripts keep. Before anything is commanded after a power cycle,
  read the pose and check the headroom. The first commanded move out of a droop
  is the most constrained move the arm will ever make.

**J3 moving only 0.3° is unexplained.** It is a pitch joint like J2 and J4, so
gravity should have driven it too. Either it reached a geometry with no
leverage, or friction held it, or the arm came to rest on something before J3
could travel - the operator confirmed it was in contact. Not chased, because
nothing depends on it.

**Recovery from a droop needs the jog script, not the move script.**
`mycobot_move.py` only does out-and-back sweeps, so it always returns the joint
to where it started - a 5-degree probe on J2 confirmed the command path and
then undid itself. `mycobot_jog.py` is one-way, incremental, and keyboard-held,
so the operator sees the direction immediately and releases on anything
unexpected. That is the right shape for recovery, and it worked: the arm went
from a 130-degree droop back to within 1 degree of zero on every joint, with no
scraping and error code 0 throughout.

#### The power cycle happened, and the run was void

*EMPIRICAL, 2026-09-30. This paragraph is the finding; the heading above it is
the expectation it undercuts.*

The arm was shut down and powered off at the end of the first bench session and
powered back on 15 minutes later. The prediction written down beforehand was
that it would report the **new, slumped** pose and settle the question. It
reported neither the slumped pose nor the old one:

| Joint | Last read before power-off | First read after power-on | Change |
|---|---|---|---|
| J1 | −9.49° | **0.52°** | 10.0° |
| J2 | −1.40° | 0.61° | 2.0° |
| J3 | −1.05° | 1.14° | 2.2° |
| J4 | −0.43° | −3.77° | 3.3° |
| J5 | 1.75° | 0.52° | 1.2° |
| J6 | −60.99° | **0.35°** | **61.3°** |

**Every joint moved toward zero, and the two that were furthest from zero moved
furthest.** The conclusion drawn from that, on the spot, was that "random
handling of the arm while it was unplugged does not produce that pattern —
something zeroed," and two firmware mechanisms were written up as the surviving
explanations.

**That was wrong, and the operator corrected it in one sentence: they had
straightened the arm to vertical by hand before switching it on.** The arm
really was at its zero pose at boot. The readings are simply *correct*. J6's
61° is a person squaring up the flange, not a servo losing its place.

**The inference failed in a specific and repeatable way.** The pattern in the
data was real — every joint did move toward zero, and the largest displacements
did collapse the most. A mechanism was fitted to that pattern, and the actual
cause was *not in the data at all*: it was an unrecorded human action between
the two reads. Ruling out "handling" without knowing what the handling was is
not ruling it out. The arm's state is not changed only by commands, and a
measurement across a power cycle is not a measurement unless what the human did
to the arm in between is written down beside it.

**So the question is exactly where it was, and for a sharper reason than
before.** Because the physical pose *coincided with zero*, a correct absolute
read and a boot-time re-zero emit identical numbers. The run had **no
discriminating power** — not a surprising result, no result. The two hypotheses
still standing are the ones named above:

- **absolute encoders reporting truthfully** — the claim in the heading, still
  the most likely reading of everything else measured here, including J6's
  −72.33° on the very first connection;
- **encoders that re-zero at boot** — in which case `get_angles()` after a
  power cycle is fiction until the arm moves, and a bridge publishing
  `/joint_states` at startup publishes a lie.

**The controlled test, and the one instruction that makes it work:**

```bash
# 1. displace one joint by a large, known amount and record what it reads
python3 scripts/mycobot_move.py --joint 1 --degrees 25 --speed 20
ssh er@192.168.0.184 '/usr/bin/python3 - --serial /dev/ttyTHS1 --samples 3 check' \
    < scripts/mycobot_probe.py
# 2. graceful shutdown, cut power, wait, power on
# 3. read again, WITHOUT touching the arm first
```

**Do not straighten, square up, or reposition the arm before powering it back
on.** That single reflex is what cost the first attempt — it is the natural
thing to do with a robot arm, it is good practice at every other time, and it
destroys this particular measurement by moving the initial condition onto the
value being tested. The displaced pose has to survive the power cycle
untouched, or the run reads out the operator's hands instead of the encoders.

Reads 25° → absolute, claim holds. Reads 0° while still visibly displaced →
the encoders re-zero, and this section needs rewriting around that.

**What the cycle did settle.** The original gap had two halves and one is
closed: the arm has now been power-cycled by us, deliberately, and it came back
reporting six stable, non-zero, physically plausible angles rather than exact
zeros. A value merely retained in RAM cannot survive a power cut, so that
explanation is dead. The surviving ambiguity is entirely about *what* happens
at boot, not about whether anything is remembered.

**Two process lessons, and the second one is the expensive one.**

The prediction was specific and still wrong. The note written at shutdown said
the probe would report "the new slumped angles rather than zeros or the old
values", and listed only those three outcomes. Enumerating the outcomes you can
imagine is not the same as measuring.

But the real failure came after that. Faced with an unlisted outcome, the
response was to *build a mechanism* for it — two firmware hypotheses, a table,
a consequence for the bridge — and commit it, before asking the one person who
knew what had physically happened to the arm. **The cheapest question in the
room was "what did you do to it?", and it was asked last.** On a bench where a
human lifts, steadies and squares the hardware between runs, the operator is
part of the apparatus, and their actions belong in the log next to the numbers.

**What does matter at power-on regardless.** The servos energise and hold
*wherever they are*, so a raised arm comes back up still raised. The habit
worth having is therefore not homing but **parking it folded and compact before
powering down** — a compact pose cannot be resting against anything, and the
first commanded move out of it is less likely to swing into something.

`initial_positions.yaml` ships `[0.00, 0.43, -1.33, -0.08, -0.08, 0.10]` rad as
a home pose. On hardware that is a *convention for the model*, not a place the
arm returns to by itself.

### First commanded motion, and four bugs in measuring it

*2026-09-30. Joint 6 by +10°, then joint 1 by +25° swept three times, both at
speed 20 of 100, bare flange.*

**The arm did exactly what it was told.** Six legs of motion on J1 plus one on
J6, `get_error_information()` returned 0 after every single leg, zero bad
reads, and it finished at −15.64° where it started. The command path works end
to end.

**Two real measurements came out of it:**

- **Steady-state error is 0.68–0.97°, and it always undershoots.** Same sign,
  same magnitude, both directions, every leg. This is the first real number for
  the tracking error that `enclosure.yaml` reserves `body_margin: 0.02` — 20 mm
  — against, with the note that it "has not been measured yet". (It is 0.01
  since 2026-11-10, `d48c457`, at the operator's ask.)
- **Command-to-first-motion is 0.55–1.16 s** at speed 20. Startlingly long, and
  not yet explained — it may be the servo's own acceleration ramp, or the
  vendor's sequential queue (`get_fresh_mode()` is 0). Worth isolating before
  teleop, because half a second of dead time is felt by an operator.

**But the velocity figures from that run are worthless, and the fault was mine
in four places.** Recorded because each one is a trap in writing this kind of
measurement:

| Bug | Symptom | Cause |
|---|---|---|
| tolerance tighter than the hardware | every leg ran the full 15 s timeout | `0.5°` arrival band against a measured 0.68–0.97° undershoot, so it never arrived |
| stationary tail in the statistics | `p95 rate 0.0 deg/s` beside `peak 27.8` | ~1400 samples per leg, of which under 60 were during motion; the percentile is over the wait |
| a max that one bad frame owns | `peak 845.1 deg/s = 14.750 rad/s` | one garbled angle over a small `dt`. Nothing here moves at 845 °/s |
| wrong origin in the report | `start -> final -8.26 -> 8.61` on a leg that began at −15.64 | the first *sample* was passed as the start; it lands 0.6 s into the motion, so two identical legs reported different starts |

Fixed: arrival band `1.5°` **plus** a stillness test, since an undershooting
arm never satisfies a target test; rates computed over the moving window only,
reported as median / p90 / max rather than a bare peak; samples above
`RATE_SANITY = 200 °/s` dropped **and counted**, so a drop is visible; and the
commanded pre-move angle passed through as the origin. Five regression tests,
one per bug plus the tolerance-versus-hardware relationship.

**The most that can be said about velocity so far:** plausible peaks clustered
at 22–39 °/s (0.39–0.68 rad/s) **at speed 20 of 100**. That is *not* a figure
for the URDF, and extrapolating it to speed 100 would be the same
arithmetic-for-measurement mistake section 7 is about. `joint_velocity` stays
marked ESTIMATED.

### Reads collapse to 2.6–11 Hz while the arm is moving

**The most consequential number found so far, and the third run is what
exposed it.** With the arrival bug fixed, each leg stopped sampling on time —
and the sample counts fell off a cliff:

| Leg | Samples | Window | Implied read rate |
|---|---|---|---|
| out | 12 | 1.39 s | 8.6 Hz — 116 ms apart |
| back | 2 | — | — |
| out | 15 | 1.37 s | 10.9 Hz — 91 ms |
| back | 7 | 1.35 s | 5.2 Hz — 193 ms |
| out | 3 | 1.11 s | **2.7 Hz — 370 ms** |
| back | 3 | 1.17 s | **2.6 Hz — 390 ms** |

**Against 102.6 Hz measured on the same link with the arm stationary.** That is
a 9–40× collapse, and it invalidates the framing of every rate number taken
before it: the 102.6 Hz serial figure and the 55.6 Hz relay figure were both
measured with a **stationary** arm, which is the one condition under which the
number does not matter.

**This threatens D-020's reasoning and has to be resolved before the bridge is
built.** That decision's "50 Hz problem" paragraph argues the relay sustains
~55 Hz against `cartesian_teleop`'s 50 Hz, so state reads must be decimated. If
the true figure while moving is under 11 Hz, decimation is not a tuning choice
— **closed-loop teleop at 50 Hz is not possible at all**, and `closed_loop:=true`
would be feeding the controller state that is up to 400 ms stale. D-020's
*conclusion* (asynchronous bridge, no in-loop C++) only gets stronger; its
sizing is wrong.

**Two candidate causes, not yet separated:**

- **The sequential command queue.** `get_fresh_mode()` is 0, so the basic board
  is executing a queued motion and may be deprioritising or delaying replies.
  If so, `set_fresh_mode(1)` may fix it, and that is cheap to test.
- **Retries being swallowed.** The sampling loop caught every failed read with
  a bare `continue` and counted nothing, so "116 ms between samples" might be
  one slow reply or twelve fast failures. **This was an instrumentation gap,
  now closed** — `watch()` counts attempts, exceptions and malformed replies,
  and `report()` prints them with a marker when any are non-zero.

Until it is separated, treat "the link does 100 Hz" as **true only of an idle
arm**.

### Velocity cannot be measured by differentiating these samples

A 25° move lasting ~1.3 s sampled at 2.6–11 Hz gives **3 to 15 points**. The
third run's output shows exactly what differentiating that produces:
`max rate 180.6 °/s` from timing jitter, and a `median rate 60.0 °/s` computed
from two samples.

So the approach was wrong, not just the constants. `scripts/mycobot_move.py`
now:

- always prints **travel ÷ total time**, which needs only the first and last
  sample and is therefore immune to sample density. It is a **lower bound**,
  since it includes dead time and the acceleration ramp.
- **refuses to differentiate** fewer than `MIN_SAMPLES_FOR_RATE = 25` samples,
  and points at `--ramp` instead.
- offers **`--ramp 5 10 20 30`**, which times several amplitudes and fits
  `t = t_dead + θ/ω` by least squares. Two unknowns, two or more timing pairs,
  **no differentiation at all** — so the sparse reads stop mattering. It
  separates the 0.5–0.6 s dead time from the steady rate as a side effect,
  which is the other open question. The fit was validated against synthetic
  data first: it recovers a known 0.55 s / 28 °/s exactly, and to within ~4%
  with ±80 ms of noise on every point, which is the granularity one read
  actually buys.

### Joint 1 at speed 20: 0.37-0.40 rad/s, and 0.32-0.42 s of dead time

**Superseded 2026-10-01: joint1 at speed 20 is about 30 °/s (0.53 rad/s)**,
re-measured without polling during motion by `scripts/mycobot_speed.py` - see
`docs/mycobot-teleop-investigation.md`, entry "joint1's real speed". This
section's arrival times came from reads that stall while the arm moves, so
arrival was seen late, which is the likely reason the rate below reads low.

*EMPIRICAL — `mycobot_move.py --joint 1 --ramp 5 10 20 30`, 2026-09-30, bare
flange. Eight legs, error code 0 throughout, timing only — nothing
differentiated.*

```
   5.0 deg out     0.63 s   travel  4.13 deg    2 samples ( 3.2 Hz)   0 retried
   5.0 deg back    0.60 s   travel  4.03 deg    2 samples ( 3.3 Hz)   0 retried
  10.0 deg out     0.59 s   travel  8.61 deg    3 samples ( 5.1 Hz)   0 retried
  10.0 deg back    0.62 s   travel  9.03 deg    1 samples ( 1.6 Hz)   0 retried
  20.0 deg out     1.33 s   travel 19.15 deg    8 samples ( 6.0 Hz)   0 retried
  20.0 deg back    1.21 s   travel 19.12 deg    4 samples ( 3.3 Hz)   0 retried
  30.0 deg out     1.74 s   travel 29.17 deg    7 samples ( 4.0 Hz)   0 retried
  30.0 deg back    1.68 s   travel 29.03 deg    6 samples ( 3.6 Hz)   0 retried
```

| Fit | Dead time | Rate | Worst residual |
|---|---|---|---|
| all eight points | 0.324 s | 21.1 °/s = **0.367 rad/s** | 0.143 s |
| the four ≥20° only | 0.424 s | 22.6 °/s = **0.395 rad/s** | **0.060 s** |

**The rate is well constrained; the dead time is not.** The two fits agree on
rate to 7.5% but differ by 30% on dead time. So: **0.37–0.40 rad/s at speed
20**, with **0.32–0.42 s** of fixed overhead.

**Why the small amplitudes had to be thrown out.** A 5° move and a 10° move
*both* took ~0.60 s. That cannot happen under `t = t_dead + θ/ω` — doubling the
amplitude cost nothing. With reads 200–400 ms apart, a 0.6 s move is resolved
to ±one read, so both points were really "whenever the second read landed".
Their residuals are ±0.11–0.14 s against ±0.03 for the large ones. The script
now excludes any ramp point with fewer than `MIN_RAMP_SAMPLES = 4` reads and
prints why. **Use amplitudes of 20° and up.**

**One candidate cause eliminated: `0 retried` on all eight legs.** The slow
reads during motion are genuinely slow *replies*, not failures being retried.
That leaves the sequential command queue (`get_fresh_mode()` is 0) as the
remaining suspect, and `set_fresh_mode(1)` as the cheap test.

### What this means for the URDF, and the rule that follows

`joint_velocity` in `mycobot_280_macro.xacro` is **1.0 rad/s**, marked
ESTIMATED, and its comment warns that "guessing high here would let teleop
command steps the servos cannot follow".

**Measured at speed 20, the arm does 0.37–0.40 rad/s — the guess is 2.5–2.7×
too generous.** That is the exact failure the comment predicted, now evidenced
rather than feared.

**It is still not the number to write down**, because `joint_velocity` is a
*maximum* and 20 is not the maximum speed. But the fix is not to extrapolate to
speed 100 — that is the mistake section 7 is about. The fix is a rule:

> **Teleop sends only a speed that has been measured, and the URDF's
> `joint_velocity` is that speed's measured rate.**

Then no extrapolation is ever needed and the two numbers cannot drift apart.
`mycobot_move.py --speeds 10 20 30 50` builds the table; `MAX_SPEED = 50` caps
it, deliberately, so the table cannot become a back door to speed 100.

**Still open before the limit changes:** the table itself, and whether joints
2–4 differ enough to need per-joint velocities rather than one shared figure.
J1 is unloaded by gravity; J2 lifts the whole arm and may well be slower.

### The speed table came out impossible, and why

*`--speeds 10 20 30 50` on joint 1, 2026-09-30. **The result is discarded.***

```
  speed   dead time   rate deg/s   rate rad/s
     10      0.718 s         17.5        0.306
     20      0.848 s         57.3        1.000
     30      0.572 s         47.2        0.823
     50      0.291 s         32.9        0.574
```

**Rate rises then falls as speed rises**, and the speed-20 row (57.3 °/s)
disagrees with the previous run's speed-20 result (21.1 °/s) by 2.7×. A faster
command cannot produce a slower arm, so the measurement is wrong, not the arm.

**The tell was in the travel column, not the times.** Commanded 30°, the legs
travelled 29.17, 29.04, 29.17, **28.60**, 29.17, 29.12, 29.17, 29.12. One leg
stopped 1.40° short in 1.28 s where the same motion took 1.68–1.74 s elsewhere
— so it did not finish, it *stopped being watched*.

The cause: the stillness test could fire while the joint was still moving,
because reads 100–400 ms apart can return the same value twice running. Three
fixes:

- **Stillness only counts as arrival if the joint is also near its target**
  (`ARRIVE_NEAR = 2.5°`). Stillness far from target means stale reads, not
  arrival.
- **A leg that ends more than `MAX_SHORTFALL = 1.2°` short is excluded from the
  fit.** That threshold is **absolute, not fractional**, and that distinction
  matters: legs that arrived fell 0.77–1.05° short *regardless of amplitude*,
  while legs that stopped early fell 1.40–1.49° short. As fractions those
  overlap — 9.23/10 = 0.923 is a good 10° leg while 28.60/30 = 0.953 is a bad
  30° one — so **no fractional threshold can separate them.** A test asserts
  this against all fourteen real legs, and asserts that no fraction would have
  worked.
- **The motion's end is now taken from the data** — the last sample that was
  still away from the final value — rather than from when the script noticed it
  had stopped. Detection latency is up to one moving read, 100–400 ms, which is
  a large fraction of a one-second motion.

**So the only velocity figure that survives is the first ramp's**: joint 1 at
speed 20, **0.37–0.40 rad/s**. The table has to be re-run.

### Do the joints reach the commanded angles? Yes, ~0.9° short, always

**Consistent across every leg and every amplitude measured:**

| Commanded | Travelled | Short by |
|---|---|---|
| 10° | 9.23, 9.04, 8.95, 9.05 | 0.77–1.05° |
| 20° | 19.15, 19.04, 19.12 | 0.85–0.96° |
| 30° | 29.17, 29.04, 29.12 | 0.83–0.96° |

**A fixed offset, not a scale error.** The shortfall does not grow with
amplitude, so the joint is not mis-calibrated and there is no gain error — it
simply stops shy, which is what a servo deadband or position tolerance looks
like. That is good news for the kinematics: `deg2rad(get_angles())` can be
trusted as a position, and the error is a constant to be budgeted rather than a
correction to be applied.

Budget it where tracking error already has a home: `enclosure.yaml` keeps
`body_margin: 0.02` (20 mm) against an unmeasured tracking error. ~0.9° at
joint 1 is about 4 mm of arc at a 250 mm reach, so 20 mm still covers it — with
the caveat that the Cartesian error compounds across six joints and only J1 and
J6 have been moved so far.

**Since 2026-11-10 `body_margin` is 0.01 (10 mm)** (`d48c457`, at the
operator's ask, with the walls widened to +-0.381 m the same day). ~0.9° at
joint 1 is about 4 mm at 250 mm and about 6 mm at the 361 mm the tool point
may now reach (arithmetic, not measured): inside 10 mm, with the same caveat.

### Teleop latency: ~150 ms, not the 556 ms first reported

> **SUPERSEDED** by "Teleop latency, measured properly" below, which gets
> **19–78 ms** from reps that needed no back-correction at all. Kept because
> the reasoning — how a falsified justification produced a plausible wrong
> number, and how back-correcting exposed it — is the useful part.

*`--latency` on joint 1, twelve reps, 2026-09-30. **The raw figure was wrong
and the reasoning behind it was falsified.***

The tool was justified on this claim: *before the joint starts moving the arm
is idle, so reads run at ~100 Hz and dead time resolves to ~10 ms.* Measured
**idle read rate: 1.7–8.6 Hz, median 3.6.** Falsified.

Worse, the consequence shows up in the output's own `first move` column: by the
time the first read returned, the joint had **already travelled 7–13° of a 20°
command**. So "556 ms of dead time" was really *time until my first successful
read*, and it overstated the problem badly — I reported it as "a serious
problem" for teleop, which the evidence does not support.

**Back-correcting for the travel already done**, at the one trustworthy rate
(21 °/s, J1 at speed 20):

| | Raw "dead time" | Back-corrected |
|---|---|---|
| median | 0.556 s | **0.150 s** |
| min | 0.518 s | 0.110 s |
| max | 0.777 s | 0.222 s |
| spread | 259 ms | **111 ms** |

The spread *tightens* by more than half, which is what a correction removing a
real confound looks like rather than one adding noise. So the working figure is
**~150 ms**, which is *noticeable* to an operator but not disqualifying — a
different conversation from 556 ms.

**It is an inference, not a measurement.** It leans on a 21 °/s rate that came
from a single fit, and it is still an upper bound, because `send_angles()` was
never timed separately and sits inside every figure above.

### What the tool measures now, kept apart

Three things that were being conflated:

1. **How long `send_angles()` itself blocks.** Unmeasured until now and
   included in every "dead time" figure. This one matters differently from the
   others: **a bridge can send without waiting, so time spent blocking here is
   ours to fix, not the arm's.**
2. **Time to `is_moving()` going true.** Polled instead of `get_angles()`
   because it costs 2 ms against 9 ms stationary, so it resolves the start of
   motion several times finer.
3. **The travel already completed at first detection**, which back-corrects the
   raw figure explicitly with a stated rate (`--rate-degps`) rather than
   silently.

### Fresh mode, and the one setting we now change on the arm

`get_fresh_mode()` is **0** — a sequential queue. A 50 Hz teleop stream into a
sequential queue builds an unbounded backlog, so refresh mode (1, always execute
the latest command) is what teleop needs regardless of what it does to latency.

**`--fresh-mode` was approved by the user on 2026-09-30 and is opt-in.** Default
is to leave the setting alone. When used it reads the old value first, prints
what it is changing and how to undo it, and says plainly that **persistence
across a power cycle is unverified** — check that before relying on either
value. This is the only arm *setting* anything here changes; it is a runtime
value, not a file, so it earns no row in section 1's undo table beyond this
paragraph.

### Teleop latency, measured properly: **31–78 ms, median 50 ms**

*`--latency --degrees 20 --reps 12 --fresh-mode 1` on joint 1, 2026-09-30.*

**`send_angles()` blocks 4–8 ms.** That is the first solid number here and it
is good news: the send is not a bottleneck, so a bridge can command at 50 Hz
and beyond with negligible cost. It also retires the suspicion that the send
was hiding inside every earlier "dead time" figure — it was, but it is tiny.

**The result is bimodal, and that matters more than the median.** Twelve reps
split cleanly in two:

| | Reps | Poll rate | Travelled at detection | Time to `is_moving()` |
|---|---|---|---|---|
| **clean** | 6 | **25–64 Hz** | **0.00°** | **31–78 ms, median 50** |
| confounded | 6 | 1.8–3.3 Hz | 11.42–11.68° | 553–608 ms |

The six clean reps caught motion onset with nothing yet travelled, so they
**measure the dead time directly** — no correction, no assumed rate. That is
the number: **31–78 ms, median 50 ms**, which is *fine* for teleop.

**The other six carry almost no information**, and this is worth being precise
about rather than counting them as agreement. Their correction is about as
large as their result — rep 0 is `0.561 − 11.68/21.0 = 0.004 s` — so a 5% error
in the assumed rate moves each by ~26 ms, which is the whole answer. They are
*consistent with* a small dead time; they are not independent evidence for one.
The tool now reports the two groups apart and headlines only the clean ones.

**Unexplained: poll responsiveness is ~20× bimodal.** `is_moving()` sometimes
answers in 15–40 ms and sometimes takes 300–550 ms, intermittently, on the same
arm within one run. No pattern by direction or rep index. This is the same
read-collapse seen during motion (2.6–11 Hz) and it is now the main open
question about this link.

### The control ran: refresh mode genuinely improves read responsiveness

**Two variables were changed at once** — the previous pair of runs swapped both
the poll method (`get_angles()` → `is_moving()`) and the fresh mode, so neither
could be credited. The control fixed that by holding the tool constant:

| Fresh mode | Reps catching onset cleanly |
|---|---|
| **1** (refresh) | **6 of 12** |
| **0** (sequential, factory) | **1 of 12** |

Fisher exact, one-sided: **p = 0.034**. Same tool both times, so refresh mode
is the variable. **Hypothesis confirmed** — though on 12 reps per arm, so treat
it as established in direction and loose in magnitude.

### The queue's backlog hazard, observed directly

Two reps in fresh mode 0 corrected to **−0.358 s**, which cannot exist. The
diagnosis is in the arithmetic: both showed **18.19° travelled within 0.51 s**,
implying **≥36 °/s** where the ramp puts this joint at 21 °/s at this speed.

So the travel was not all caused by the command being timed. **The previous
move was still executing when the next was sent**, so `base` was read
mid-motion. That is the unbounded-backlog hazard the sequential queue was
suspected of, seen directly — and **no overlap occurred in fresh mode 1**,
where the latest command replaces the queued one.

This settles the design question independently of latency: **the bridge must
set `set_fresh_mode(1)` at connect time.** A 50 Hz teleop stream into a
sequential queue would overlap commands continuously, and the arm would fall
further behind the operator with no bound.

The tool now detects this rather than averaging it in: a negative corrected
dead time is excluded from the statistics, and the overlap is reported with its
implied rate so the reasoning is visible. The previous run printed
`min -0.358` inside a summary as though it were data.

### Pooled result: dead time 19–78 ms, median 44 ms

Seven clean reps across both runs — `0.019, 0.031, 0.040, 0.044, 0.050, 0.070,
0.078` s. `send_angles()` accounts for 4–8 ms, so **the arm contributes roughly
13–72 ms** and the rest is ours.

**That is fine for teleop.** For scale, a 60 fps display has 17 ms per frame, so
this is two to four frames of lag — perceptible if looked for, not something
that fights the operator.

**The feedback path, not the command path, is the risk.** Dead time is fine;
what is not understood is why `is_moving()` answers in 15–40 ms sometimes and
takes 300–550 ms other times, intermittently, within one run. With
`closed_loop:=true` that means the controller periodically works from positions
up to half a second stale. Refresh mode improves the odds substantially but
does not eliminate it — 6 of 12 is not 12 of 12.

### Still to measure

Everything that needs the arm to **move** — plan section 5. Nothing above
commanded motion, so the whole write path is untouched: the per-joint rad/s at
each `speed` value, the `send_angles` round trip, tracking error and settle
time.

Three guesses remain, each marked as a guess in its own source:

| Number | Where it is guessed | Guess | Needs |
|---|---|---|---|
| joint velocity limit | `mycobot_280_macro.xacro`, `joint_velocity` | 1.0 rad/s, "ESTIMATED, not measured" | motion |
| `ee_mount` z-offset | `config/mycobot_280/kinematics.yaml:33-35` | 75 mm, flagged UNVERIFIED | calipers |
| relay round trip | — | serial is 8.8 ms; +~1 ms ping is arithmetic, not measurement | the relay to exist |

The velocity limit is the expensive one: `cartesian_teleop` derives its
per-tick step ceiling from it, so it propagates into every jog number via
`scripts/measure_jog_limits.py`.

The `ee_mount` measurement is the cheap one and needs no software at all — a
caliper from the `link6` flange face. Worth doing while the flange is bare,
because fitting a gripper pushes `tcp` 107 mm further out and moves every reach
number with it.

---

## 7. Lessons from the first bring-up

*2026-09-30. Written because four of them are repeats of things this repo had
already written down, and one of them is a claim in this very file that turned
out to be false.*

### Asserting what a program does to a machine is not knowing it

**Sections 1 and 4 of this file both said that running the vendor relay writes
nothing to the Jetson. It wrote.** Elephant's `get_logger` builds a
`RotatingFileHandler("server.log", ...)` on a relative path, opened inside
`MycobotServer.__init__`, and the claim survived being written into a doc, a
commit message, and a promise to the user before anyone checked.

Reading the code did not catch it — the handler is three levels below anything
the relay's own docstring mentions. What caught it was looking at the machine:

```bash
ls -l /proc/<pid>/fd        # 3 -> /home/er/server.log, open write-only
```

**So verify a claim about a machine's state against the machine.** The three
cheap checks, each of which would have caught this:

| Check | Answers |
|---|---|
| `ls -l /proc/<pid>/fd` | what the process actually has open, right now |
| `stat -c '%s %i %y'` before and after | did this file change — size, **inode**, mtime |
| `find ~ -newermt ...` | did anything else appear |

Capture the baseline **before** the first run, not after. The first attempt
here measured `server.log` only once traffic had already flowed, which made the
size meaningless and left "how much did we add" unanswerable.

### Arithmetic keeps losing to measurement, and this is the third time

`docs/raspberry-pi.md` section 7 already contains an essay on not recording an
expectation where a finding belongs. It happened twice more in one session:

| Guess | Reality | Cost |
|---|---|---|
| "roughly 25 Hz with a ~40 ms round trip" (`raspberry-pi.md` §8) | 102.6 Hz, 8.8–10.7 ms | the conclusion drawn from it inverted |
| "ping is ~1 ms, so end-to-end should be 10–12 ms and 80–90 Hz" | 17.2 ms, 55.6 Hz | hid the 50 Hz ceiling problem entirely |

The second is the instructive one, because the arithmetic was *correct* — ping
really is ~1 ms — and still produced the wrong answer, because the relay's own
single-threaded `recv` → serial → `sendall` cycle was not in the model. A sound
calculation over an incomplete model is indistinguishable from a wrong one until
someone measures.

**And the measurement paid for itself.** 55.6 Hz sustained against
`cartesian_teleop`'s 50 Hz, on a relay that takes one client, is a design
constraint on the bridge. At the guessed 80–90 Hz it would not have existed.

### Record the hypothesis you falsified

Nagle's algorithm was the obvious explanation for the relay's doubled latency —
Elephant set no `TCP_NODELAY`, which classically costs 10–40 ms. It is **not**
the cause: 19.28 ms without against 19.65 ms with, inside the noise.

That is worth a paragraph precisely because it is a dead end. The next person
to look at 17 ms will reach for `TCP_NODELAY` first, exactly as this session
did, and an unrecorded dead end gets walked twice.

**2026-10-13: "load will rise before a position gap builds".** Told to the
operator as the reason to build collision detection on load. The bytes that
falsified it were already in the repo, a 2026-10-01 capture in a test file:
at rest, load was 0 on the joints holding the arm up. Driving, load moves
with the gap, -0.96 to -0.99. Current was the earlier signal. Recorded so
the next person does not reach for load first (section 14).

### Assert the invariant, not just the values

The URDF's joint limits were replaced with a per-joint table read off the
firmware. Two tests went in: one pinning the numbers, and one pinning the
*property* — that no limit is looser than the firmware's on either side,
stated independently of the table.

**The second test failed on its first run** and caught a real mistake: J5's
upper limit had been rounded to `2.79253` where 160° is `2.7925268`, putting
the URDF 3e-6 rad *outside* the firmware. Physically nothing; logically the
exact bug the table exists to prevent. The value-pinning test could not have
caught it, because it was asserting the same wrong number.

Round a limit **inward**, always.

### When two sources from one vendor disagree, ask the machine

`mycobot_280_macro.xacro` carried ±165° for J1–J5 "from the vendor spec sheet".
The arm's own firmware reports ±140° for J2, ±150° for J3 and J4, and an
asymmetric −155/+160° for J5 — so the spec sheet was wrong about four of six
joints and about J5's symmetry. The firmware is the one that rejects commands,
with error codes 1–6.

Related, and unresolved: the factory test report on this arm (section 3) marks
**seventeen of twenty tests 未测试, "not tested"**, with the verdict row
unticked and the signature line blank. Paperwork, most likely. But it is an
assertion, not an absence, and it is worth asking Elephant about while the arm
is new.

### Exhaust read-only before proposing a write

Everything in sections 2, 3, 5 and 6 of this file — the network, the OS, the
serial device, the Python version, the conventions, the joint limits, the
latency, the sustainable rate, the servo voltages, the error state — came from
reads plus one foreground process. The plan expected to need a deployed relay
and a systemd unit to learn any of it.

The single write to the Jetson in all of it is one line in
`~/.ssh/authorized_keys`.

**2026-10-13, again:** the servo status layout was checked against bytes
already in a test file - its voltages matched `get_servo_voltages()`
exactly - before any arm time was asked for, and each new test was proposed
only after the recordings already made had been mined for the answer.

### A plan written before the hardware keeps its shape after it

The plan called for vendoring a patched copy of the relay into `scripts/jetson/`
plus a systemd unit and a README, because it was written from reading the file
on GitHub. Then the file turned out to be **already on the arm**, and its two
bad defaults turned out to live only in its `__main__` block — so no copy and
no edit were needed at all.

**That discovery did not shrink the plan.** It was noted as a detail and the
three-file design carried on until the user asked, directly, "are you
suggesting more than a passthrough?" It was.

So: when a discovery makes a step cheaper, **re-derive the step** rather than
annotating it. And a scope question from the person who owns the hardware is
usually load-bearing, not a request for reassurance.

### Measure the thing under the condition it will be used in

**`102.6 Hz` and `2.6-11 Hz` are the same link.** The first was measured with
the arm stationary, the second while it moved, and every rate figure in this
repo before 2026-09-30 was the first kind. The whole 50 Hz feasibility argument
in D-020 was built on a number taken under the one condition where it does not
matter.

Nothing about the stationary measurement was wrong. It was answering a question
nobody had.

**Before quoting a number, say out loud what state the system was in when it
was taken**, and whether that is the state it will be in when the number
matters. Here that would have been: *"idle — and teleop is never idle."*

**2026-10-13, the same lesson at a smaller scale:** joint 2's current, read
through the board, answered 600 of 600 at rest in 2 ms - and 0 of 10 while
the arm moved, the only condition in which a collision detector needs it.
The at-rest result alone looked like the way to get joint 2 back.

### An anomaly marked "not looked into" can be the one that decides (2026-10-13)

The hits recording showed joint 2 losing a third of its readings, and
section 14 wrote it down as "Not looked into". The detector was then wired
through the relay, the bridge, teleop and the station, rehearsed and
installed - and the live test failed on exactly that: joint 2 was down to
1.6%. One idle recording would have shown it before the build. **Before
building on a signal, look into every anomaly in that signal**, however
small when it was seen: the cheap test of whether a feature can work at all
comes before the expensive one of whether it works well. The operator,
plainly: "if knowing joint 2 is require to do collision detection, and if
joint two cant be read, then there is no point".

### A monitor must say what it cannot see (2026-10-13)

During the live test the bridge logged "contact detection is on", and it
was - for joints 1, 3 and 6. Joint 2 had dropped out, and nothing said so.
From the station, a detector quiet because nothing happened and one quiet
because it is blind look the same. Anything that watches for trouble should
report its own coverage - here, readings arriving per joint - or its
silence means nothing.

### A rehearsal against a recording replays the recording's world (2026-10-13)

The fake relay replayed the real desk hit and the stack did everything
right - including commanding the recording's hold pose, 86 deg from where
the fake arm stood, which the bridge then slewed it to. On the arm that pose
would have been where the arm was. But the surprise was a real question: a
hold far from the command is a wrong reading on the real arm too, and
teleop now refuses one more than 10 deg away. Read a rehearsal's surprises
as questions about the real system, not only as artefacts of the fake.

### Change one variable

Two runs, two conclusions, neither valid: the poll method changed from
`get_angles()` to `is_moving()` **and** the fresh mode changed from 0 to 1 in
the same step. Clean-detection went from 0/12 to 6/12, which proved only that
one of the two had helped.

The control cost one command and settled it — same tool, fresh mode off, 1/12,
Fisher p = 0.034. **Refresh mode was the variable.** But that is knowable only
because the control was run, and it nearly was not: the improvement was so
large and so welcome that it read as a finding.

**A pleasing result from a two-variable change is the most tempting kind to
keep.** Run the control precisely then.

### An impossible value is a finding, not noise

A back-corrected dead time of **−0.358 s** cannot exist. The first instinct is
to clamp it, drop it, or widen a tolerance. Following the arithmetic instead:
18.19° inside 0.51 s needs ≥36 °/s where the joint does 21 °/s at that speed,
so the travel was not all caused by the command being timed — the previous move
was still running.

**That impossible number is how the sequential queue's command overlap was
discovered**, and it is the reason `set_fresh_mode(1)` is now a hard
requirement on the bridge rather than a preference. The tool reports it with
the implied rate now, instead of averaging it into a percentile as it did
first.

### Report the populations, not the median

Twelve latency reps split 6/6 into two groups differing 20-fold in how well
each was measured: one polled at 25–64 Hz and caught motion onset directly, the
other polled at 1.8–3.3 Hz and only saw the joint after it had travelled 11°.

A single median over both is not a compromise between them — it is a number
describing nothing, and it *understates the uncertainty* by hiding that half
the data needed a correction as large as its own result. **When a measurement
comes out bimodal, the bimodality is the result.**

### Verify the justification, not just the measurement

The pattern behind four of the wrong numbers on this task was the same, and it
is not carelessness about arithmetic. Each time, a measurement was built,
justified with a claim about the hardware, and shipped — **without the claim
being checked**, even when the tool was printing the falsifying evidence
alongside.

The clearest case: `idle read rate 3.6 Hz` was on screen, in a column of the
same output, while "the arm is idle so reads run at ~100 Hz" was the stated
reason for trusting the 556 ms figure beside it.

**A measurement's justification is a claim about the world and needs its own
evidence.** Where the justification is checkable from data the tool already
collects, make the tool check it and say so.

### Verify with the tool that will read the file, not the one that wrote it

Documenting the velocity finding meant adding a prose comment to
`mycobot_280_macro.xacro` citing two script flags. **XML forbids `--` inside a
comment**, so `--ramp` made the file malformed:

```
xml.parsers.expat.ExpatError: not well-formed (invalid token): line 99, column 36
```

`xacro` accepted it and exited 0. `xml.dom.minidom`, which `arm_teleop`'s tests
use to read the description, threw immediately — **253 test errors from a change
that was only a comment.** The verification step ran, passed, and confirmed
nothing.

Two things follow, and the second is the general one:

- in this repo's `.xacro` prose, write flag names without the dashes;
- **a change is verified by the tool that will consume it.** Checking a
  description with `xacro` when the tests read it with `minidom` is checking a
  different question. Where the end state is cheaply assertable — every
  `<!-- ... -->` in the file scanned for `--` — assert that instead of trusting
  one parser.

### Two clocks, both wrong

The Jetson and the OptiPlex both report `2024-06-17`, and the Jetson has no
internet and so no NTP. Its home directory holds files stamped Sep 2024 through
Jun 2025 — its own clock's future. **mtimes there order events; they do not date
them**, and a finding in section 3 was briefly written as "the vendor's last QA
work was on 2026-06-17" on that basis. Every date in this file comes from the
working session, not from either machine.

### A test that falls back to the environment falls back to the real robot

The address added to `~/.config/arm_station/ros.env` in section 2 is exported
into every shell on the station host, which is the point of that file. It is
also exported into the shell that runs `pytest`. Teaching
`scripts/mycobot_move.py` to read `MYCOBOT_HOST` — closing a real
inconsistency, since `mycobot_probe.py` had always read it — immediately turned
one unit test into a client of the arm on the bench:

```
FAILED src/arm_teleop/test/test_mycobot_move.py::test_no_arm_here_is_a_message_not_a_traceback
```

Nothing moved; `connect()` only connects. **It failed, which is the only reason
it was caught. With the relay running it would have passed for the wrong
reason.** Looking for the same shape elsewhere found the quiet version: the same
file carries `ROS_DOMAIN_ID=16`, discovery is `SUBNET`, and several
`arm_teleop` tests build real `rclpy` nodes — so the suite had been joining the
graph the control stack and now this arm live on, with nothing failing to say
so. `arm_station` had already isolated its own tests to domain 97; this package
never had. Both are fixed in `src/arm_teleop/test/conftest.py`.

**The lesson that generalises past this repo: an environment fallback is a
fallback to whatever this machine is wired to, and on the station host that is
the robot.** Two rules. Strip the configuration explicitly in the test harness
rather than per test, so the next script to grow a fallback is already covered.
And pair the guard with a negative control — assert the isolated value, then
delete the guard once and watch the assertion fail, because an assertion that
the domain is 97 also passes on a machine that was already on 97 and would be
proving nothing. The full write-up, including why the domain has to be set at
conftest import and not in a fixture, is in `docs/station-gui-testing.md`
section 4.

### The jitter, and a hypothesis that lasted one test

*EMPIRICAL on the observation, HYPOTHESIS on the cause. 2026-09-30.*

First teleop-shaped control of this arm was `scripts/mycobot_jog.py`, keyboard
to relay, no ROS. It worked on the first run. The operator's verdict was **"it
seemed a little jittery, but that's okay"** — and the jitter turned out to be
worth more than the success.

**The first explanation fitted the arithmetic and was wrong.** 12 deg/s at
25 Hz is 0.48 deg per command, and this arm's measured steady-state error is
0.77–1.05 deg, so every command was asking for less movement than the arm was
already off by. That is a real mismatch and it was written up as the cause,
with a `--tick-hz` flag added to fix it. At `--tick-hz 10` the step is 1.2 deg,
clear of the error band, and the operator reported **it was still jittery**.
So the explanation is **FALSIFIED**, and it took one run to find out — which is
the argument for making the fix a flag instead of a new constant.

**What survives is the opposite shape.** `send_angles` carries a speed, and
speed 20 was measured at ~21 deg/s. Commanding 12 deg/s means the arm covers
each step *faster* than the next command arrives and then waits:

| `--tick-hz` | step | time to travel it at 21 deg/s | then idle for |
|---|---|---|---|
| 25 | 0.48° | 23 ms | 17 ms |
| 10 | 1.20° | 57 ms | **43 ms** |

Move, stop, move, stop. **Lowering the tick rate made each hop bigger, not
smoother**, which is exactly what the operator saw, and it is why the second
measurement discriminated between the two explanations when the first did not.

**This is the first time the unmeasured speed table has blocked something
concrete.** If the hypothesis holds, smoothness requires the commanded step to
match what the servo actually travels in one control period — jog rate at the
commanded speed's *measured* rate. Speed 20 is the only one known, its rate is
21 deg/s, and that is the script's own ceiling, so the test needs either a
measured slower speed or permission to jog at the ceiling. Until then the
jitter stays, and it is cosmetic: `get_error_information()` read 0 before and
after, all six servos stayed enabled, and sub-degree corrections at 12 deg/s on
a 1030 g arm are nowhere near a load that damages anything.

**The lesson is the same one this file keeps relearning, in a new costume.**
The first explanation was not careless — the error band was measured, on this
arm, that morning. It was a sound calculation over an incomplete model, with
the servo's own motion profile left out of it, and it read exactly like a
correct answer until a second run contradicted it. What made the difference was
that the fix shipped as a tunable knob with the reasoning written beside it, so
one command could test it. **A guess that can be falsified in one run is worth
far more than a guess that gets built in.**

## 8. The bridge, state half

*EMPIRICAL, 2026-09-30. Verified against the arm, not only tested.*

`arm_hardware/mycobot_state_bridge` reads `get_angles()` and publishes
`sensor_msgs/JointState`. It is the read-only half of what D-020 chose, and it
is the first thing in this workspace that connects ROS to this robot at all.

```
ros2 topic echo /joint_states --once
  name:     [joint1 ... joint6]
  position: [-0.006109, 0.0, -0.002967, -0.007505, 0.012217, 0.006109]
```

**Sustained 25.0 Hz, 0 bad reads, over several minutes with the arm idle.**

**The conversion was checked against the probe rather than assumed.** Joints 2,
3, 5 and 6 came back as exactly the probe's degrees once converted — 0.0,
−0.17, 0.7 and 0.35 deg — which is plain `deg -> rad`, no sign flip, no offset.
That is the first evidence on this hardware for what section 5 only had
Elephant's source code for. **It is not the whole check**: matching numbers
prove the scaling, not that each number belongs to the joint our URDF thinks it
does. That still needs `arm_hardware/launch/conventions_check.launch.xml` and a
human looking at RViz beside the metal.

### Why the read-only half came first

1. **It cannot move the arm.** No command path exists in it, so there is
   nothing mechanical to get wrong, and a test scans the file for all 24
   `pymycobot` calls that move something and requires that none appear. A
   negative control confirms the test bites: sneaking `set_fresh_mode` into
   `tick` fails it, and fails nothing else.
2. **It unblocks the hard gate on Cartesian control.** A sign error shows up in
   RViz the instant a joint moves. Joint jogging is immune to that class of
   error; Cartesian is not, which is why this ordering is not merely caution.
3. **It is the thing that lives or dies on the read collapse**, so it reports
   its own achieved rate every five seconds.

### Two things it had to get right

**The message length is the dangerous one, and it protects the stack rather
than the arm.** A `JointState` whose length disagrees with the hardware
interface throws `std::out_of_range` **inside `controller_manager`'s read**,
which kills the control stack rather than the bridge process. So `read_pose`
returns six floats or `None` and never a short list. The cases covered are the
ones this arm's getters really produce — `None`, `[]`, five angles, seven
angles, a string, and a list with a `None` inside it. `get_basic_version()`
answering `-1` on this unit every single time is the standing reminder that a
nonsense return is normal here, not exceptional.

**The rate is decimated on purpose.** The relay accepts one client and
sustained 55.6 Hz; `cartesian_teleop` publishes at 50 Hz. State at 50 plus
commands at 50 needs nearly double the ceiling, so the state half gives way
first, at 25 Hz.

### How pymycobot reaches a ROS node — the question the plan deferred

Plan section 3 left this open: `pymycobot` has no rosdep key, Ubuntu 24.04 is
PEP 668 marked so a plain `pip install` refuses, and a `colcon`-installed entry
point runs under the **system** interpreter rather than the venv's.

**The answer needed no system change at all.** The venv is python3.12, the same
version as the system interpreter, so its `site-packages` on `sys.path` is
enough:

```
export MYCOBOT_PYTHONPATH=$HOME/.venvs/mycobot/lib/python3.12/site-packages
```

Verified both ways on 2026-09-30: `~/.venvs/mycobot/bin/python` imports `rclpy`
from `/opt/ros/jazzy` *and* `pymycobot`, and the plain system `python3` imports
`pymycobot` with that path added. **No `--break-system-packages`, nothing
installed system-wide, and the undo is deleting the venv.** That variable
belongs in `~/.config/arm_station/ros.env` beside `MYCOBOT_HOST`, and **was
added there on 2026-09-30** with a backup at `ros.env.bak-before-pythonpath`;
the undo is deleting those two lines. Verified by sourcing `station_env.sh` and
confirming the variable exports *and* that `pymycobot` actually exists at the
path it names — a configured path that points nowhere fails exactly like a
missing package. A missing import says all of this instead of raising
`ModuleNotFoundError` three frames down, which is how it first failed.

### An unexplained result, recorded rather than smoothed over

Verifying this took longer than it should have, because **two ROS processes on
`ROS_DOMAIN_ID=97` did not discover each other on this box**, while the same
test on domain 98 worked immediately. Measured, in this order:

| Domain | Fast DDS profile | Two-process discovery |
|---|---|---|
| 98 | unset | works |
| 98 | `fastdds.xml` loaded | works |
| 97 | `fastdds.xml` loaded | **fails** |
| 97 | — | publisher runs fine; the lister sees nothing |

The first suspicion was the `interfaceWhiteList` in `fastdds.xml`, which names
only `192.168.0.220` and sets `useBuiltinTransports` to false — so
`ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST` asks for a transport that profile
cannot carry. That is a real trap and `camera-pipeline.md` section 9 warns
about it, **but it is not this**: the domain-98 run with the same profile
loaded worked. The publisher on 97 also runs correctly on its own, so it is
discovery between participants specifically.

**This is not explained, and it is written down unexplained on purpose.** It
cost nothing in the end — the verification was done on domain 98 — and it is
harmless for its one dependant, `src/arm_teleop/test/conftest.py`, which pins
tests to domain 97 precisely so they *cannot* reach the live stack; every test
there is single-process, and all 466 pass. But a future multi-process test on
that domain would fail mysteriously, and this paragraph is what that session
should find when it greps.

### "Fixed Frame [base_link] does not exist", and two bugs behind it

*EMPIRICAL, 2026-09-30.*

The first time the operator ran
`ros2 launch arm_hardware conventions_check.launch.xml`, RViz said **`base_link`
does not exist** and drew no arm. Three things were wrong, in increasing order
of interest.

**1. A leftover process held the relay, and it was mine.** The relay accepts
**one** client. A verification run left in the background still owned it. The
evidence took one command, on the Jetson rather than on the station:

```
ss -tnp | grep ':9000'   ->   ESTAB 192.168.0.184:9000  192.168.0.220:48352  users:(("python3",pid=10715,fd=9))
```

One connection, from the OptiPlex, and `pgrep -af 'mycobot_state_brid[g]e'`
named the owner. **The bracket in that pattern is load-bearing** — it stops the
pattern matching the shell that runs it, which is the read-only face of the
`pkill -f` trap in `station-gui-testing.md` section 4.

**2. The failure mode was far worse than the failure.** The relay is
`listen(1)` and single-threaded, so a *second* connection is accepted by the
kernel's backlog and then **never serviced**. `connect()` therefore succeeds,
every read times out, and the bridge logged "connected to the relay", logged
"publishing joint_states at 25.0 Hz", and published nothing. The operator's
only symptom was an RViz frame error two machines away from the cause.

`verify_readable()` now does five reads at startup and refuses to run if none
answer, naming the single-client cause and printing the two commands that find
the other client. **A successful TCP connect to this relay is not evidence that
anything works**, and that is the generalisable part.

**3. The guard I was most confident about crashed on the commonest value.**
Reproducing the contention did not produce the new message — it produced this:

```
TypeError: object of type 'int' has no len()
```

`pymycobot` signals failure by returning a bare **int**. `-1` is truthy, so it
sailed past `if not angles` and reached `len(-1)`, and `except (OSError,
ValueError)` does not catch `TypeError`. The length guard — written
specifically to stop a bad message reaching `controller_manager` — was itself
killed by a bad message.

**The test suite had six parametrised cases and missed it.** `None`, `[]`, five
angles, seven angles, a string, and a list containing `None`: every shape I
could imagine, and not the one the hardware uses. **`get_basic_version()`
answers `-1` on this unit on every single call, and that is written down twice
in this very document.** Knowing a fact and testing it are different acts.

`isinstance` now comes before `len`, `TypeError` is caught, and `-1, 0, 1, 1.5,
True` are in the parametrised list with a comment saying they are there because
their absence was a bug rather than for completeness.

**The lesson is about where the cases came from.** Six invented cases passed and
one real run found the defect in under a minute. When a function exists to
tolerate a device's garbage, the garbage has to come from the device — the
imagination's version of malformed is tidier than the hardware's, and tidier in
exactly the direction that passes.

### "Missing transforms between the links" — four correct steps from cause to symptom

*EMPIRICAL, 2026-09-30.*

The second attempt at the conventions check failed differently, and the chain
is worth keeping because every link in it was behaving correctly.

1. `MYCOBOT_PYTHONPATH` was appended to `~/.config/arm_station/ros.env` **while
   the operator's terminal was already open.** `~/.bashrc` reads that file at
   shell startup, so their shell had `MYCOBOT_HOST` — added earlier — and not
   the new line.
2. The bridge could not import `pymycobot`, printed its message, and **exited
   in 0.56 s**.
3. `robot_state_publisher` therefore had no `/joint_states` at all, so it
   published only `/tf_static` for the two fixed joints.
4. RViz reported **missing transforms between the links**, because for
   `link1`–`link6` there genuinely were none.

**Nothing was broken. Each step was the correct response to its input**, and
the symptom surfaced two components away from the cause.

**How it was found, and the one command that did it.** The launch log gave the
exit code and nothing else, because `output="screen"` sends a node's own stderr
to the terminal rather than the log. What settled it was reading the live
process's environment directly:

```
tr '\0' '\n' < /proc/34942/environ | grep -E "^MYCOBOT|^ROS_DOMAIN_ID"
```

`MYCOBOT_HOST` present, `MYCOBOT_PYTHONPATH` absent. **Ask the process, not the
shell you are standing in** — the same technique that found the relay's
`server.log` handle in section 4 and the relay's single client earlier in this
section. Three times now, one command each.

**A wrong theory was also tested and discarded in under a minute**, which is
worth recording because the discipline is cheap: the first hypothesis was a QoS
mismatch between the bridge's `qos_profile_sensor_data` publisher and
`robot_state_publisher`'s subscription — a real and common ROS 2 trap. One
`ros2 topic info /joint_states --verbose` showed **both sides BEST_EFFORT** and
`/tf` flowing at 12.5 Hz in a working run. Dead, with no code touched.

### The check that should have been run first

The original verification confirmed the bridge *published*. It never confirmed
anything *consumed* it. The difference is one loop:

```bash
for L in link1 link2 link3 link4 link5 link6 ee_mount tcp; do
    ros2 run tf2_ros tf2_echo base_link $L
done
```

All eight resolve when the bridge runs. **A publisher is not a link in a chain
until something at the far end has been asked.**

That loop also settled an assumption the plan had left open. `ee_mount` and
`tcp` come back with **identical** translations, `[0.121, -0.064, 0.410]`,
confirming `tcp_joint` is a zero offset — so on a bare flange `tcp` *is*
`ee_mount`, the launch default `tip_link:=tcp` needs no override, and one
caliper measurement will validate both frames. `kinematics.yaml`'s 75 mm
z-offset is still UNVERIFIED; what is now verified is that there is only one
number to measure, not two.

### The fallback, and why implicit search is reported out loud

`venv_candidates()` now tries the conventional `~/.venvs/mycobot/lib/python3.*/
site-packages` when `MYCOBOT_PYTHONPATH` is unset, which removes step 1 above
entirely. Three choices in it are deliberate:

- **The environment variable still wins.** An explicit answer is never
  second-guessed by a search.
- **A glob, not a pinned `python3.12`.** The venv only works while its version
  matches the system interpreter, so pinning the version would turn the next
  Python upgrade into this same silent failure.
- **A fallback is logged, never used silently.** Implicit search is worth
  having; an unreported one is how somebody loses an hour to the wrong
  `pymycobot` version. The node says which path it loaded.

Verified with the variable unset — the exact failing condition — on
2026-09-30: it reports the path it found, connects, and holds 25.0 Hz.

## 9. ros2_control against the real arm

*EMPIRICAL, 2026-10-01.*

`arm_hardware/launch/joint_control.launch.xml` brings up `controller_manager`,
`arm_trajectory_controller` and `mycobot_bridge` against the physical arm.
`arm_bringup/launch/robot.launch.xml` routes to it automatically when
`hardware_plugin` names the topic plugin, so one knob still selects the
backend.

**The chain works end to end.** Commanding `joint2 +5` deg through
`/arm_trajectory_controller/joint_trajectory`:

```
joint2 moved +4.57 deg
others:   J1 +0.00  J3 +0.00  J4 -0.80  J5 +0.00  J6 +0.00
```

Four joints at exactly 0.00 is the name-matching path working. `/joint_states`
matches the arm's measured pose digit for digit, so the state half is exact.

### Numbers that matter for teleop

| Commanded | Delivered | Deficit |
|---|---|---|
| 1.6 deg over 3 s (0.53 deg/s) | **0.53 deg** | 1.07 |
| 5 deg over 3 s | **4.57 deg** | 0.43 |
| 15 deg over 4 s (3.75 deg/s) | **14.77 deg** | 0.23 |
| 30 deg sweep, 3 s legs | **21.8 deg of range** | 8.2 |

**The deficit shrinks as commanded velocity rises, which means it is stiction
and not the fixed offset section 6 measured.** That earlier figure, 0.77 to
1.05 deg, came from fast step commands at speed 20; through the trajectory
controller at 0.53 deg/s the arm barely breaks away at all. **Commands below
about a degree, given several seconds to execute, produce almost no motion.**
That is the resolution floor for fine teleop and it is a different regime from
the bench measurement, not a contradiction of it.

**A 3-second reversal loses about 27% of commanded amplitude** - the arm trails
the setpoint and the trajectory turns around before it arrives. Commanded
amplitude is not delivered amplitude.

**joint4 sags about 0.8 deg while joint2 swings, and does not drift at rest.**
Forty-five seconds idle with nothing commanded showed `+0.00` on all six
joints, so this is load-induced compliance during motion rather than sag. It
recovers when commanded back.

### A trajectory seeded from measurement inherits the arm's error

joint4's sag looked at first like a ratchet in the bridge: minus 0.8, then
minus 0.79, monotonic across two runs. It is not. **The accumulation was in the
test script**, which built each trajectory starting from `/joint_states` - so
every run inherited the previous run's undershoot as its new origin.

The mechanism generalises past the script that found it. **`cartesian_teleop`
with `closed_loop:=true` re-seeds IK from measured state every tick**, which is
this same loop at 50 Hz. On mock hardware `q_meas == q_cmd` exactly and it costs
nothing; on an arm with a systematic undershoot it walks. Keep it false until
somebody measures what it does here - which is what `robot.launch.xml` already
defaults to, for a reason that was previously about noise and is now about
drift.

### Real-time scheduling is not enabled, and that is fine here

```
[controller_manager]: Could not enable FIFO RT scheduling policy: with error number <1>(Operation not permitted).
```

Appears on every bringup, mock and real. The 100 Hz loop is not RT scheduled
because the process lacks `CAP_SYS_NICE`. It does not matter at this stage: the
bridge decimates to 25 Hz writes and 15 Hz reads against a 17 ms round trip, so
scheduling jitter is two orders of magnitude below the transport. Worth
revisiting only if the relay is ever replaced by something fast.

**It also matched a grep for "error".** The word appears in `error number`,
which is how a benign warning reads as a failure in a log scan - the same shape
as "had stderr output is not a failed build" in `station-gui-testing.md`.

### A joint past the URDF's limit: SWITCH TO REAL ARM fails (2026-11-02)

*EMPIRICAL, from the station's logs; the arm was not touched.* The operator
pressed SWITCH TO REAL ARM at 19:32:57. The new real-arm stack came up, the
bridge read the arm at 15 Hz and every spawner finished cleanly, and at
19:34:33, 95.6 s later, arm_power said `FAILED_CONNECT`. In
`/tmp/arm_station_stack.log`, at 19:33:16, as `arm_trajectory_controller`
was activated:

```
[ros2_control_node-2] [ERROR] [1793665996.658342647] [joint_limiter_interface]: Joint position is out of bounds for the joint : 'joint1' actual position: 2.9651398662131663 limits: [-2.87979, 2.87979]. This could be due to a hardware failure (or) the physical limits of the joint being larger than the ones defined in the URDF. Please recheck the URDF and the hardware to verify the joint limits.
```

```
[ros2_control_node-2] [ERROR] [1793665996.658522018] [controller_manager]: Deactivating controllers : [ arm_trajectory_controller ] as their update resulted in an error!
```

The spawner still printed `Configured and activated arm_trajectory_controller`
1.7 ms later, and finished cleanly. arm_power's `arm_ready()` wants the
controllers active, so it waited out `CONNECT_TIMEOUT_S` (90 s) after the
swap.

Joint 1 read 169.89 deg; the URDF allows 165.0 and the firmware 168 (section
0). **Not known:** how joint 1 got there (teleop keeps every joint
`JOINT_LIMIT_MARGIN` inside the URDF's limits; what else may have moved it was
not looked into), and whether turning it back by hand inside 165 deg lets the
next SWITCH TO REAL ARM connect. Neither was tried here. The station was
reopened at 19:44:40, and its next SWITCH TO REAL ARM, at 19:48:19,
connected in 19.9 s (arm_power's log); what was done to joint 1 in between
is not recorded. The GUI's
words for it were the CONTROLS' line, "The arm is on, but the station could
not connect to it", folded away; since the same day they are also under the
ARM VIEW's title row (D-028).

**Then arm_power said ON, with the controller still off.** At 19:35:03.6,
30.1 s after `FAILED_CONNECT` (its log), with `arm_trajectory_controller`
deactivated: the supervisor's last line, read at 19:39:54, was still
19:33:00's `Stack NOT ready - splash held`. That is the idle check: a FAILED
state is held for `FAILURE_HOLD_S` (30 s), then `monitored_state` says ON for
a real stack and an arm that answers one ping (`arm_power.py`). It asks no
controller; `arm_ready()`, which does, is used only by the sequences
(`arm_sequence.py`). ON is in `arm_sequence.CONNECTED`, so after a failed
connect the station is told the real arm is connected. What the GUI showed
from 19:35 to the reopening was not seen.

**Which way is back.** Joint 1 turns about `base_link`'s z (`mc_joint`'s
axis, and no rotation between the base and joint 1 in `kinematics.yaml`), so
taking it down from 169.9 deg is clockwise seen from above. From the URDF;
not checked on the arm.

### Again with joint 6, and the fix (2026-11-20)

*EMPIRICAL for the failure, from the station's logs; the fix is tested
offline only, not yet run on the arm. Built into install at 17:26
(`log/build_2026-11-20_17-26-37`, `arm_teleop`; `arm_bringup` is
symlink-installed, so the yaml was live from the moment it was saved).* The operator
pressed SWITCH TO REAL ARM at 17:10:26 (arm_power's log), and the station
stayed on its loading screen. The bridge seeded from the arm at
`71.98 86.30 -11.77 114.60 -148.71 -144.05`: joint 6 at -144.05 deg, 9 deg
under the -135 deg limit `c1e7d58` gave it on 2026-11-18. At 17:10:41.671:

```
[ros2_control_node-2] [ERROR] [1795212641.671301580] [joint_limiter_interface]: Joint position is out of bounds for the joint : 'joint6' actual position: -2.514146787497832 limits: [-2.35619, 0.78539]. This could be due to a hardware failure (or) the physical limits of the joint being larger than the ones defined in the URDF. Please recheck the URDF and the hardware to verify the joint limits.
```

The controller was deactivated, the spawner again said `Configured and
activated` 1.4 ms later, `/station/diagnostics` read
`CONTROLLER_NOT_ACTIVE` with `arm_trajectory_controller=inactive`, the
supervisor held the splash, and arm_power said `FAILED_CONNECT` at
17:12:01. How joint 6 got to -144 is not known; before `c1e7d58` its limit
was +/-179 deg, so a rest there broke nothing.

**Why it throws.** ros2_control 4.48's `enforce_command_limits`
(`joint_limits_helpers.cpp`, `verify_actual_position_within_limits`, read at
the 4.48.0 tag) raises whenever a joint's MEASURED position is outside the
URDF's limits, whatever the command. The controller_manager then
deactivates the controller. No setting keeps its clamp without the throw.

**The fix (the operator's rule: a joint out of range may not go further
out).** `enforce_command_limits` is false in `ros2_controllers.yaml`, for
Gazebo, mock and the real arm alike. `cartesian_teleop`'s `self.limits` is
now `limits_holding(base_limits, q_cmd)`: each limit widened just to the
commanded position, so a joint out of range stays put or comes back in at
its usual speed, and the widening closes behind it. Before, the plain
limits refused every IK solve there ("at its lower limit"), and
`clamp_joint_step` pulled the joint to its limit in one tick on any JOINT
EDIT step, of any joint. Saved poses (`_park_unusable`, PARK's pose at start)
still take the strict `base_limits`. Teleop also logs a warning naming the
joint when it seeds outside. `test_out_of_limits.py`: 14 pass; with the old
`self.limits` patched back in, 5 of them fail.

**What is lost.** A URDF-limit layer beneath teleop. On the real arm,
`mycobot_bridge`'s clamp to 5 deg inside the firmware's own stops is still
there, and on joints 1-5 it is the tighter of the two (its log: `-163..163
-135..135 -145..145 -145..145 -150..155`, against the URDF's 165, 140, 150,
150, -155..160). On joint 6 the URDF's -135 .. +45 is inside the bridge's
-175 .. +175, so there nothing beneath teleop keeps to it. In Gazebo and
mock, teleop is the only joint-space guard.

## 10. What Elephant's own control code does, read 2026-10-01

*EMPIRICAL - read from the vendor's code on the arm, not inferred.*

`~/colcon_ws/src/mycobot_ros2/mycobot_280/mycobot_280jn/mycobot_280jn/` on
the Jetson holds Elephant's own control nodes for this exact model. **It
should have been read before the bridge was designed, not after**, and the
operator had to suggest it. Most of what is there agrees with what was built;
the parts that do not are the useful ones.

**Elephant does NOT use `ros2_control`.** Every node calls `pymycobot`
directly. Their 280 JN package declares no velocity limits anywhere, because
nothing of theirs reads a URDF to drive the arm. So they never met the
controller-startup lunge, D-020's plugin traps, or the streaming-rate problems
in section 9 - they never built the stack that has them. **Their code is
evidence about the firmware, not about an architecture like ours.**

The Atom firmware itself was disassembled on 2026-10-20, for what it writes
to the gripper's servo: `scripts/atom_firmware_scan.py`, and in
`gripper-handoff.md`, "Who sets the gripper's torque cap".

### What it confirms

| Decision made here | What Elephant does |
|---|---|
| `set_fresh_mode(1)` is mandatory for streaming (section 6) | `slider_control.py` sets it at startup, before anything else |
| identity `deg <-> rad` mapping (section 5) | `math.degrees()` on each value, no sign, no offset - a third independent confirmation |

### What it does differently, and what that means

**`slider_control.py`** subscribes to `joint_states` and calls
`send_angles(degrees, 25)` on **every** message, paired **by index** - no rate
limit, no slew limit, no name matching. It gets away with all three because
`joint_state_publisher_gui` publishes about 10 Hz, exactly six joints, in
order. **Speed 25.**

**`teleop_keyboard.py`** does not stream at all:

- each keypress moves **12.5 mm or 9 degrees** in one discrete step
- through **`send_coords`** - the arm's own firmware IK, not a host-side solver
- at **speed 30**
- followed by **`time.sleep(1)`** - **one command per second**

**So Elephant's own interactive control runs at 1 to 10 Hz, at speed 25 to
30.** This workspace streams at 25 Hz of writes behind a 100 Hz controller, at
speed 20. We are driving this firmware an order of magnitude harder than its
vendor does, and nothing in their code attempts smooth continuous motion.

That reframes the jitter in section 6. Each `send_angles` starts a fresh
accelerate-cruise-decelerate profile; at 25 Hz the arm may rarely leave the
accelerate phase. **Part of the jitter may be inherent to streaming setpoints
into firmware built for discrete moves**, rather than something a parameter
fixes.

### Paths this opens, none of them taken yet

1. **Measure speeds 25 and 30.** Elephant evidently considers them right for
   interactive use, and section 6 has only ever timed speed 20. Measuring them
   is what would let `joint_velocity` and the bridge go faster with evidence
   instead of extrapolation.
2. **A lower write rate in the bridge**, toward Elephant's 10 Hz, with the
   step sized to what the servo covers in one period at the commanded speed.
   That is the surviving jitter hypothesis, and it needs (1) first.
3. **`jog_angle` / `jog_coord` / `jog_stop`.** `pymycobot` exposes the
   firmware's native continuous jog: start moving, keep moving, stop. That
   would make the firmware generate the motion instead of chasing setpoints,
   which is the textbook fix for this kind of jitter. **Elephant never uses
   it** - grep finds no call anywhere in their ROS 2 package - so it is
   untested from their side, and it bypasses `ros2_control` entirely. Worth a
   bench experiment with `mycobot_jog.py` before it is worth an architecture
   conversation.

### Read 2026-10-02: three more things Elephant does that this stack does not

*EMPIRICAL as to what the vendor's files say. Read over SSH; nothing was
written to the arm, and Python ran with `-B` so not even a bytecode cache
landed there. Nothing below has been tried on the arm yet.*

The operator asked for the vendor's code to be combed for anything they do
that we had not thought of. This was prompted by the stop-short and gravity
results in `mycobot-teleop-investigation.md` (entries "leaned forward" and
"the stop-short cases").

**1. The servos have tuning registers, and Elephant ships tools that set
them.** `pymycobot` exposes `get_servo_data(joint, address)` and
`set_servo_data(joint, address, value)`. The addresses follow a common
serial-servo register layout: 21 P, 22 D, 23 I, 24 minimum startup force,
26 and 27 the clockwise and counter-clockwise dead zones. The factory test
tool's "servo parameter" check (`~/mycobottesttool/main.py`, around line
2825) reads 22 addresses per joint. Where they differ from the table in
`~/mycobottesttool/mycobot_data.xls`, it writes the table back. That table
is the factory's intended tuning:

| address | joint1 | joints 2-3 | joints 4-6 |
|---|---|---|---|
| 21 P | **15** | **32** | 25 |
| 22 D | 20 | 8 | 25 |
| 23 I | **0** | **0** | **0** |
| 24 min startup force | 0 | 0 | 0 |
| 26 / 27 dead zone | 3 / 3 | 3 / 3 | 3 / 3 |

It fits what was measured on 2026-10-02 better than anything else on the
box does:

- **I = 0 on every joint.** Nothing integrates a steady error away, so a
  gravity load leaves a standing error. That is the droop in "leaned
  forward".
- **The softer the joint, the bigger its wake threshold.** joint1 has the
  lowest P (15) and the largest measured threshold, about 1.15 deg. Joints 2
  and 3 have the highest P (32) and the smallest, 0.32-0.72 deg. A dead zone
  of 3 is probably 3 encoder steps, 0.26 deg (an inference). That is smaller
  than every measured threshold, so the rest is presumably friction a low P
  cannot overcome.

Elephant also ships presets that change them. In
`~/pymycobot/demo/change_pid.py`:

- **"high precision"** sets P 10, D 0, **I 1** on every joint.
- **"stabilize"** sets P 5 / D 15 on joints 1-3 and P 8 / D 24 on joints
  4-6, with I 0.

`pid_read_write.py` writes P 32, D 8, I 0. **So the stop-short and the
droop are a tuning choice, not a fixed fact of the hardware**, and the
vendor expects people to change it.

**What is NOT known:** this arm's actual register values. Reading them
needs the relay and moves nothing. Writing them changes the servos
persistently, so the arm would no longer behave as it did out of the box.
That makes any write the operator's decision, with an undo row in section
1 first. The undo is to write back the values just read, which should equal
the table above. The obvious experiment is I = 1 on one joint, then the
stop-short run again. Its risks are hunting, buzzing and heat.

**2. Per-joint speeds: `set_encoders_drag(encoders, speeds)`.** Elephant's
drag-teaching demo (`~/pymycobot/demo/drag_trial_teaching.py`) records
`get_encoders()` and `get_servo_speeds()` in a tight loop. It plays them
back with `set_encoders_drag`, which gives **each joint its own speed**, in
encoder steps per second. Teleop's `send_angles(angles, 20)` gives all six
one speed, which the servos turn into at least ~25 deg/s and then a stop:
the "servos cannot go slow" finding. Per-joint speeds in steps/s might let
a joint actually move slowly. 5 deg/s is about 57 steps/s.

Two unknowns stand in the way:

- Elephant's own source marks it `# TODO 22-5-19 need test`. No ROS node of
  theirs uses it; only the drag-teach demos do.
- It is opcode `0x3E` (pymycobot 4.0.7 has it, with both lists sent as
  int16), and **whether the board acknowledges it is unknown.** That
  matters: `scripts/jetson_relay.py` waits up to 0.5 s for a reply to
  every command. An unanswered opcode would cap streaming at 2 Hz until
  the relay learns not to wait for it.

A first test can be motionless: send the current encoders back and watch
the relay's log for an answer.

**3. Straight lines are done by the firmware, not streamed.**
`~/pymycobot/demo/myCobot_280_demo/280_draw_gcode.py` draws G-code shapes.
It sets refresh mode **0**, which its comment calls "interpolation mode".
It then sends each waypoint with `send_coords(point, 100, 1)`, mode 1
meaning a straight line in the firmware's own Cartesian interpolation, and
sleeps 3.5 s per point. That is a candidate for assisted mode's
move-to-part segments, beside streaming through `ros2_control`.

**Looked at and of no use here:**

- `pymycobot/close_loop.py` is the `CloseLoop` class for Elephant's other
  arm lines (force grippers, a three-finger hand, firmware drag-teach).
  Nothing for the 280 imports it.
- The ROS 1 package (`~/catkin_ws/src/mycobot_ros/mycobot_280`) does what
  the ROS 2 one above does: `send_angles(..., 25)` per joint-state message,
  refresh mode 1, reads at 30 Hz.


---

## 11. Running from the arm's own desktop, with no other computer

*EMPIRICAL where it says measured: read off the Jetson over SSH on 2026-10-02
(read-only), and from two runs of `scripts/mycobot_bench.py` on the arm's own
display, driven over SSH, logging to `/dev/shm` so the card was not written.
The field procedure at the end is FORWARD-LOOKING until it has been done.*

**Why this exists.** A field test of whether a magnet held next to a joint
disturbs it, somewhere the only equipment is the arm, a monitor, a keyboard and
a mouse. No station, no network, no ROS. The arm's computer has to be the whole
rig, and section 1 still applies: nothing gets copied onto it.

### What the arm's computer offers when nothing else is there

| | Measured 2026-10-02 |
|---|---|
| Desktop | GDM3 **logs in automatically as `er`** (`AutomaticLogin=er` in `/etc/gdm3/custom.conf`), so a monitor gets a desktop with no password. X display `:0`, which reported 1920x1080 |
| GUI toolkits | **tkinter 8.6 and curses are installed. pygame is NOT**, so `scripts/mycobot_jog.py` cannot run there, and installing pygame is a change to the vendor image |
| USB sticks | **exFAT cannot be read**: kernel 4.9 predates in-kernel exFAT (5.4), and neither `exfat-fuse` nor `exfat-utils` is installed. `vfat` is built in. **Use FAT32**, which a stick bought or formatted on Windows often is not |
| `/tmp` | on the SD card's root filesystem, and **wiped at every boot** (`D /tmp` in `/usr/lib/tmpfiles.d/tmp.conf`). Nothing can be staged there for another day, and writing there is a card write anyway |
| Vendor desktop icon | "myCobot 280 工具" runs `~/Desktop/mycobot_280_testtool/mycobot.sh`: **Elephant's factory test tool**, with aging tests, `esptool.py` and Atom firmware images (`boot_atom`). Not for use |
| Serial port | free with the station off: no process held `/dev/ttyTHS1` |

**`get_encoders()` answers on this firmware**, and it is the better number for
a magnet test, because it is the sensor's own reading rather than an angle
computed from it. Six counts, 0 to 4095, **2048 at zero**, so 4096 per turn and
about 0.088 degrees per count. Checked against `get_angles()` on three joints:

| Joint | Angle | Count | 2048 + angle x 4096/360 | So |
|---|---|---|---|---|
| joint1 | -1.31 | 2063 | 2048 - 15 | count runs **opposite** the angle |
| joint2 | -32.78 | 2421 | 2048 - 373 | **opposite** |
| joint3 | -92.72 | 993 | 2048 - 1055 | **same way** |

**At rest the counts do not move at all.** 243 samples over 12.9 s at 20
samples/s: every joint held one count, spread 0, energised, on the bench, no
magnet. A first run of ~6 s showed the same. So a change of even one count is
signal, not noise, *here*. Measure it again on the day before relying on that.

**Read cost over direct serial**: one sample (`get_angles` then `get_encoders`)
took 24.2 ms median, 33.8 ms p95, with **0 missed in 243**. The first sample
after startup took 384.5 ms; it came straight after `set_fresh_mode` and
`set_color`, which matches section 6: reads stall right after a command.

**`release_servo(j)` defaults to a damping mode.** pymycobot 4.0.4b5's
docstring: `mode=None` is "damping", `mode=1` cancels it. What damping does to
a joint carrying the arm's weight - sink slowly or drop - is **unmeasured**.

### The tool: `scripts/mycobot_bench.py`

A tkinter window, run on the arm's own desktop **from a FAT32 USB stick**, that
talks straight down `/dev/ttyTHS1`:

```bash
/usr/bin/python3 /media/er/ARMTEST/mycobot_bench.py
```

- all six joints live: angle, encoder count, change since a baseline, and
  peak-to-peak spread, coloured once a change passes 3 counts (amber) or 12
  (red), both ESTIMATED and set by `--warn` and `--alarm`
- the selected joint plotted over 20 s, with **M** (magnet on) and **N**
  (magnet off) drawn on the trace, so a phone video of the screen carries
  the timeline
- 1-6 picks a joint; holding LEFT/RIGHT jogs it at speed 20, 12 deg/s,
  clamped 5 degrees inside the firmware's limits; never reads while jogging
- **R R switches the selected joint OFF, H H back ON**, for any of the six
  (the operator's decision, 2026-10-02, with a hand ready to catch 2-5)
- B takes a new baseline; Q quits, and asks twice if a joint is still OFF
- a CSV beside the script, so on the stick: every sample, every key event,
  synced every 2 s. The file name uses the Jetson's clock, which has no NTP
  and is wrong, so it orders runs and does not date them

Its safety rules are tested headless in
`src/arm_teleop/test/test_mycobot_bench.py`, and each was checked by breaking
it on purpose and watching the test fail.

**The copy on the stick is a snapshot.** Change the script, copy it again.

### Not yet known - the rehearsal answers these

1. Whether the HDMI port on the arm puts out a picture. Never observed.
2. Whether a FAT32 stick automounts at `/media/er/<LABEL>`. If not,
   `udisksctl mount -b /dev/sda1` as `er`, no sudo.
3. **What `focus_servo` does to a joint that was moved by hand while OFF**:
   hold where it now is, or swing back to its old target. Try joint1 first,
   a few degrees, hands clear.
4. Whether joints 2-5 sink or drop when switched OFF in damping mode.

### Reading a magnet test

**An energised servo can move by itself.** It holds position using the same
sensor the magnet may fool. If it is fooled, it "corrects" an error that is
not there and the joint moves, inside the servo, where no script can stop it.
The power switch is the stop. Worse, it then reports a normal count, because
it moved until its disturbed reading matched its target. So the screen alone
cannot say what happened. A tape pointer on each joint and a phone filming
the arm and the screen together can.

| Joint torque | The joint itself | The count | Means |
|---|---|---|---|
| OFF | stays put | changes | the field disturbs the sensor |
| OFF | stays put | steady | no effect at that distance |
| ON | **moves** | steady, or jumps and returns | the servo was fooled and moved the joint; the count lied |
| ON | stays put | changes | the reading is disturbed, but the servo did not act on it |

Order, cheapest risk first: rest spread with no magnet for 30 s; then joint1
with torque OFF (it cannot slump); then joint1 ON; then the others. Weakest
magnet first, approach slowly from far, press M as it arrives and N as it
leaves, hands out of the swing. Shut the Jetson down from its menu before
pulling power, because a corrupted card is a reflash.

---

## 12. Why the arm jitters — findings, 2026-10-07

*EMPIRICAL. Measured on this arm through its servo bus and through the
station's own control stack. The day's working record, with every run, is
`docs/mycobot-teleop-investigation.md` (entries of 2026-10-07); this is what
survived.*

### The question, and what RViz is

The operator: the arm "can be jittery when it moves", and RViz captures its
movement well. **On the real arm RViz draws what `mycobot_bridge` sent**, not
encoder readings, because the bridge never reads while it drives. So RViz
jitter is command jitter, and the servos' own behaviour is invisible to it.
Both were measured.

### How it was measured

| Tool | What it shows |
|---|---|
| `scripts/teleop_stream_probe.py` | drives `/joy` as the panel does and records every stage of the command path, all six joints |
| `scripts/mycobot_bus_probe.py` | piped to the Jetson; moves one joint (or `--goto` a pose) and records every byte on `/dev/ttyTHS1` |
| `scripts/mycobot_bus_decode.py` | splits that into board frames and servo packets: goals written, positions polled |
| `scripts/jetson_relay.py --tap` | keeps the servo-bus bytes during a full station run, for the same decoder |

**The key enabler:** before every write the board polls all six servos'
positions on the same serial line the Jetson listens to. Keeping those bytes
gives an encoder trace of every move, with none of the `get_angles` reads that
stall during motion. Servos 4 and 5's packets arrive corrupt on the Jetson's
copy of the bus, so joints 1, 2, 3 and 6 are measured and 4 and 5 are not.

### Finding 1 — teleop's commanded speed jumped between step sizes. FIXED

`cartesian_teleop`'s IK ladder could take only 1, 1/2, 1/4 … 1/128 of a step,
picked afresh every 20 ms tick. Wherever one joint was near its per-tick speed
ceiling, the tool's speed flipped between two levels:

| Where | Before (tool step per tick, fraction of full) | After |
|---|---|---|
| mid-workspace, x− | `1.00 0.50 0.50 1.00 0.50 0.50 …` (~17 Hz) | `0.52 0.52 0.53 … 0.58`, rising with the pose |
| upright, y− | `0.98 0.52 0.25 … 0.02 0.01 0.98 …` (~4 Hz) | the 0.01 → 0.98 jump becomes `0.01 0.10 0.20 0.34` |
| from a ready pose, real arm | — | x+, y−, z−, z+ at exactly 1.00 every tick; x− a steady 0.42–0.60 |

The bridge's frames, which are what RViz draws, varied 32–76% in step size
before (real arm, from upright) and 6–33% after (from the ready pose), with no backward
steps on the big joints.

**The fix** (`679d9c0`): a step refused only for speed is retried at exactly
the scale that fits (`VELOCITY_RESCALE_MARGIN`), and after a forced slow-down
the step may grow by at most 0.1 of full per tick (`SCALE_RECOVERY_PER_TICK`).
A fresh press still starts at full speed.

### Finding 2 — the servos have a ~1.2° dead zone. MITIGATED

Streamed exactly like teleop, every readable joint follows smoothly but late:

| Joint | 1 | 2 | 3 | 6 |
|---|---|---|---|---|
| waits before moving | 208–369 ms | 208–285 ms | 210–213 ms | 168–291 ms |
| trails the path by | 1.27° | 0.76–1.00° | 0.67–0.87° | 0.88–0.96° |
| ends short by | 1.32–1.41° | 0.79–1.06° | 0.71–0.97° | 1.04–1.13° |

At 7 °/s that is lag, not jitter. **Slower, it is jitter:** at 1.5 °/s joint1
stood still at 66–81% of its position polls, lurching 0.35–0.7° every ~0.5 s, and
took 1.4 s to respond to a reversal. In a Cartesian move several joints creep
at 0.3–3 °/s at once, each slipping on its own rhythm — the "semirandom
shudder". It is the factory servo tuning (P 15–32, I = 0, section 10).

**Ruled out:** "sprint and wait" — the servos do not dash to each goal and
stop; they trail a moving goal smoothly. And the board's speed floor is not a
servo limit: the board itself writes 300 steps/s to every servo it is not
moving.

**The mitigation** (`4d64dbc`): `mycobot_bridge` aims each moving joint's goal
ahead of its path by about its lag (`LEAD_DEG` = 1.2, 0.9, 0.8, 0.6, 0.6, 0.9°;
joints 4 and 5 ESTIMATED), flips the lead only on a real reversal, and sends
the exact target once the joint stops. Same moves on the real arm through the
station stack, lead off then on:

| | Lead off | Lead on |
|---|---|---|
| share of a move a joint stands still | 39% | 19% |
| longest standstill mid-move | 187–922 ms, once 2.1 s | 12 of 14 under 125 ms |
| lag behind the path | 1.02° | 0.25° (mean size 0.44°) |
| joint1 ends short | 1.09–1.18° | ≤ 0.05° (once 1.05°) |

**The first lead chattered, and was replaced** (`3b70f80`). That A/B used
steady scripted holds. In the operator's own driving, recorded through the
relay's tap, slow joints in multi-joint moves crept at ~0.25 °/s — on the
first lead's per-write threshold — and it switched on, off or round **219
times in 121 s, a ~1° goal jump every 0.55 s**: lurches in exactly the moves
the operator called jerky. The lead now takes its direction from the path's
motion over 0.4 s and slides at most 0.3° a write. Replaying the recorded
drive through the bridge: uneven goal steps 154 → 35 (3 with no lead), the
largest one-write change of the lead 2.40° → 0.30°. Not yet driven on the arm.

**Why multi-joint moves are the jerky ones**, from that drive: in moves of 4–6
joints the joints ran at a median 4.7 °/s, many at 0.4–3 °/s, and stood still
a median 30% of the move, often for 1–5.8 s at a time; one joint at a time ran
at ~10 °/s and stood still 7%. A Cartesian or HEAD move makes some joints creep.

**Driven on the arm with the new lead** (2026-10-08, the operator in HEAD
mode, Normal then Fast, recorded the same way): lead-sized goal jumps fell
from one every 0.55 s to one every 1.5 s, and in 4–6-joint moves the median
standstill went 30% → 16% and the median longest standstill 399 → 201 ms.
Different moves from the first drive, so a direction, not a precise figure.
Slow joints still stuck: joint1 at 1.2–2.0 °/s stood still 59–85% of a
move, joint6 at 0.7–2.3 °/s 28–91%.

**The servos' I gain, tried on joint1 and put back** (section 1 row 7). Every
tuning register read as the factory table first (joint1 P 15, I 0, configured
dead zone 3 counts = 0.26°), so the ~1.2° the joints wait is a soft P with
no I against friction, not a dead-zone setting.

| joint1 | I = 0 | I = 1 |
|---|---|---|
| stops short, 30° at 5 °/s | 1.00 / 1.09° | 0.56 / 0.39° |
| error needed to move it | 1.00–1.34° | under 0.56 / 0.39–0.64° |
| aimed past, ends short | 0.65 / 0.92° | 0.03 / 0.04° |
| at 1.5 °/s: polls standing still | 48 / 55 of 68 | 42 / 49 of 68 |
| at 1.5 °/s: lag, out / back | 1.16 / 1.27° | 0.55 / 1.43° |

I = 1 halves the dead zone and the shortfall, and the joint settled every
time (the script reads only once it has been still 1.8 s; whether it hummed
was not asked), but it does **not** cure slow stick-slip, and the return leg lagged MORE —
integral wind-up, error stored on the way out unwinding before the reversal.
For teleop, which reverses constantly, that is a cost. Joint1 is back at
I = 0.

**Then P, 15 → 25** (row 8), same day, same tests, P = 15 re-measured first:

| joint1 | P = 15 | P = 25 |
|---|---|---|
| stops short, 30° at 5 °/s | 0.90 / 1.09° | 0.56 / 0.65° |
| error needed to move it | 0.90–1.34° | 0.56–0.90° |
| comes back short | 0.97 / 1.05° | 0.62 / 0.79° |
| at 1.5 °/s: delay before moving, out / back | 893 / 1849 ms | 653 / 1172 ms |
| at 1.5 °/s: longest standstill, out / back | 833 / 1806 ms | 602 / 1114 ms |
| at 1.5 °/s: lag, out / back | 1.17 / 1.32° | 0.80 / 0.85° |
| at 1.5 °/s: polls standing still | 45 / 57 | 45 / 48 |
| at 1.5 °/s: slip size, median (max) | 0.44° (0.62) | 0.35° (0.53), 16 slips not 11 |

Everything about 40% better, close to the 15/25 ratio — the dead zone is
friction over stiffness — and in BOTH directions, so no wind-up. It does not
remove slow stick-slip: the joint still stands still as often, and each slip
is about the size the I = 0 baseline's was (0.35° median); they just come
more often. Joint1 is back at P = 15. **The candidate if the operator wants a
persistent change:** P 25 on joint1, which only brings it to what joints 4-6
already run; nobody has driven teleop with it yet. **Then a sweep of 16 settings** (row 9, `mycobot_bus_probe.py --tune`),
because by eye the operator could not tell P 15 from P 25. Each setting:
joint1 4° out and back at 1.5 and 7 °/s, positions from the servo bus, the
two legs averaged. Factory measured first and last:

| joint1 setting | 1.5 °/s: still | longest still | slip | lag | ends short | 7 °/s: lag | ends short |
|---|---|---|---|---|---|---|---|
| factory P15 D20 | 76% / 79% | 1179 / 1339 ms | 0.50 / 0.35° | 0.92 / 0.82° | 1.07 / 1.21° | 1.16 / 1.20° | 0.99 / 0.98° |
| P 20 | 73% | 1018 ms | 0.39° | 0.78° | 0.82° | 1.19° | 0.73° |
| P 25 | 67% | 842 ms | 0.20° | 0.77° | 0.64° | 1.13° | 0.64° |
| P 32 | 70% | 758 ms | 0.35° | 0.65° | 0.55° | 1.04° | 0.50° |
| P 40 | 66% | 637 ms | 0.26° | 0.60° | 0.38° | 0.99° | 0.33° |
| P 25, D 8 / D 32 | 72% / 67% | 860 / 837 ms | 0.28 / 0.35° | 0.73° | 0.77 / 0.68° | 1.08 / 1.11° | 0.55 / 0.64° |
| P 25, I 1 | 70% | 818 ms | 0.39° | 0.76° | 0.42° | 1.19° | 0.73° |
| start force 5 / 10 / 20 | 74 / 67 / 67% | 1176 / 1024 / 758 ms | ~0.4° | 0.86 / 0.83 / 0.72° | 0.99 / 0.81 / 0.55° | ~1.17° | 0.86 / 0.81 / 0.50° |
| P 25, force 5 / 10 | 65 / 69% | 758 / 721 ms | 0.35° | 0.69 / 0.65° | 0.68 / 0.55° | 1.05° | 0.55 / 0.51° |
| P 25, dead zone 1 | 66% | 703 ms | 0.26° | 0.61° | 0.55° | 1.05° | 0.46° |
| P 32, force 10 | 62% | 637 ms | 0.24° | 0.58° | 0.46° | 0.96° | 0.38° |

The two factory rows differ by 10–20%, so that is the noise. Beyond it:
**P is the lever**, steadily better from 15 to 40 — longest standstill
halved, slips about halved, ending short cut by two thirds. D, I and the dead
zone do nothing measurable; startup force a little, mostly where P already
helps. **Nothing removes the stick-slip**: still 62–70% of polls at 1.5 °/s.
None hunted; the held wobble at P 40 matched factory (~0.27°). Joints 2 and
3 already run P 32 from the factory. **Joint1 has run P 32 since 2026-10-08,
kept on the operator's choice (undo row 10)**; everything else on it is
factory.

**What remains:** slow joints still stick-slip, now around the path instead
of a degree behind it, and joints 2 and 3 still end where gravity puts them,
±0.5–1.4°.

*(2026-10-08: the measure in this paragraph saturates below 2 °/s - a
perfect servo would score 30–75% there - so read its "~60%" as mostly
encoder rounding; Finding 5.)* **And in real driving none of it moved the number that matters.** Over three
recorded drives (old lead at P 15, new lead at P 15, new lead with joint1 at
P 32), counting only the moments a joint's command was moving: **commanded
below 2 °/s, the servo stalled ~60% of the time in every drive**, on joint1
and on the never-retuned joints 2 and 3 alike; above 5 °/s, 5–25%. The
operator could not see the tuning changes, and this is why. The lever left
is keeping joints out of the slow band — Fast as the default speed is the
cheapest test — or accepting it as these servos' limit.

### Finding 3 — the upright rest pose is the worst place to drive from. OPEN

Straight up, the arm is at two singularities at once (a straight elbow, and
joint5 ≈ 0 lining up joints 4 and 6), **and** link5 sits about 5 mm above the
enclosure's body ceiling (`body_bounds_max` z = 0.43 m) with the tool at
0.399 m against its own 0.40 m ceiling. From there, on the real arm, x−, y+
and z− crawled at 2–6% of the commanded speed, z+ barely moved, and x+ and y−
averaged 55% and 28% in uneven steps. Raising both ceilings by 2 cm in a
replay let x+ run at full speed nearly throughout, so the ceiling is a large
part of it; the singularities are the rest, and no ladder tuning removes
those.

Options, all the operator's: a ready pose the station moves to at startup
(the arm would move on its own when the icon opens), a ready pose for HOME, or
higher ceilings in `enclosure.yaml`. From joint2 −20°, joint3 −50°,
joint4 −20°, every direction ran smoothly on the real arm.

**Decided 2026-10-11, by the operator: "the ready pose should be the home
pose".** On the real arm HOME now goes to `[0, −20, −50, −20, 0, 0]` degrees,
from `arm_hardware/config/mycobot_teleop.yaml`, which `robot.launch.xml` loads
only when `hardware_plugin` selects the real arm; mock and Gazebo keep HOME as
their startup pose. Checked without the arm: `cartesian_teleop`, run alone with
that file, reports `home_positions` as the ready pose, and
`test_mycobot_kinematics.py` checks the pose against the joint stops, the body
guard and the tool's box. **Not yet driven on the arm.** Whether the station
moves there by itself when the arm powers on is part of section 13's plan.

### Finding 4 — the IK solver's stopping tolerance makes steps uneven. MEASURED ON THE ARM; 1e-10 the default since 2026-10-08

*Measured later on 2026-10-07, in-process, no arm.* Every IK rung in
`cartesian_teleop` is KDL's LMA at its default eps of 1e-5, with orientation
weighted 0.01, so a solve may stop with orientation about 1e-3 rad off.
Joint4 absorbs it, and its step is a **staircase** in step size, not a line:
jumps of about 2.2 mrad, half of Normal's per-tick ceiling, between
neighbouring step sizes. The ladder's speed rescale assumes a line, so where
joint4 sets the speed it lands below a stair, and near one it alternates
sides, a two-tick ripple in the commanded step.

| Normal, full stick, real arm geometry and enclosure | eps 1e-5 | eps 1e-10 |
|---|---|---|
| tool speed, 10 moves from the ready and mid poses | baseline | 3–9% faster |
| tick-to-tick ripple in the tool's step | 0.002–0.034 of a step | 0.001–0.007 |
| worst time for one tick | 1.5 ms | 10.7 ms, once |

From the tests' home pose, z+, the gap is larger (the ladder landing at 0.38
of the step against 0.53, ripple 0.047 against 0.001), and the head-mode tilt
reaches 47% of its command instead of 32%. **Not changed:** the eps is in
every rung and mode, it moves Normal's speed, and that 10.7 ms tick needs a
long timing run on the station before it is trusted. The working record is
`docs/mycobot-teleop-investigation.md`, entry "a staircase".

**On the arm, 2026-10-08** (`ik_eps:=1e-10` on `run_robot.sh`, added in
`743f57e`; ten station passes, factory gains, scripted x±/y±/z± holds from
the ready pose). How much each command step differs from the one before:

| | teleop's points, mean / worst | bridge's frames (RViz), mean / worst |
|---|---|---|
| 30% stick, as shipped (2 passes) | 29% / 151% | 7–9% / 70–77% |
| 30% stick, `ik_eps` 1e-10 (2 passes) | **0% / 3%** | **1% / 3%** |
| 60% stick, as shipped (2 passes) | 24–27% / 593–719%, 45–46 backward steps | 7–8% / 189–238% |
| 60% stick, `ik_eps` 1e-10 | **0% / 2%**, 1 backward | 3% / 217% |

Joints moving over 5 °/s followed their goals twice as evenly at 30% (spread
of goal minus position 0.083–0.089° against 0.166–0.179°), and no better at
60%. Teleop's 50 Hz held (worst interval 21.7 ms against 22.2 as shipped);
one controller-manager overrun of 10.6 ms in 1 of 3 tight passes, none in 7
others; all 570 arm_teleop tests pass with it as the default, in 81 s against
39 s. **It also lets Normal reach its designed per-joint speed**: as shipped,
joint3 hit its ceiling, dropped 18% in one write and sagged to 0.31° a write;
at 1e-10 it held 0.49. **The operator made it the default the same day**
("yes, make ik_eps 1e-10 the default so i can test"); `ik_eps:=1e-5` on
`run_robot.sh` gives the old behaviour.

### Finding 5 — many joints at once is not itself a cause; D helps the servos a little. 2026-10-08

*Measured with every servo at factory gains, PID tuning kept as a separate
track, on the operator's instruction.*

- **Each of joints 1–3 is as smooth moving with the others as alone**, at
  1.5, 3 and 7 °/s (roughness 0.075/0.080, 0.171/0.181, 0.088/0.088° at
  1.5 °/s). A multi-joint move is rough because it makes some joints slow:
  roughness is 0.075–0.18° at 1.5 °/s and at the encoder floor at 7.
- **Joint2 is the worst**, and lopsided: lowering, it stick-slips (0.22–0.28°,
  freezes to 0.6 s); lifting, it waits 0.4–0.6 s and then moves cleanly.
- **D, swept 8–64 on joints 1–3 (row 11), damps the slips by 9–43%** where
  repeated (joint1 1.5 °/s 0.086 → 0.057°; joint2 3 °/s lowering 0.115 →
  0.066°), not at all on joint2 lowering at 1.5 °/s, and not on joint3
  *within 8–64* - the afternoon found D 100 does help joint3 on the bench
  (below), so "not on joint3" was the edge of the range, not of the joint.
  Written for two station passes (row 12) it was inside the noise. P 40–50
  shortens start delays, and on joint1 overshoots ~0.5° because the lead is
  sized for P 15.
- **Dither** (±0.2–0.6° flipped every write or two) does not help, and above
  ±0.4° makes it worse. **Fast speed** does not help.
- **The old "stalls ~60% below 2 °/s" overstated it**: a perfect servo would
  score 30–75% there on that measure, from the 0.088° encoder step.
  `scripts/mycobot_bus_score.py` scores what does not saturate.
- **Untested:** the lead slides in at 0.3° a write, so a move's first writes
  run several times a slow joint's speed - a start-of-move lurch.

**Afternoon, 2026-10-08 (row 15):** D above 64 helps two joints on the bench.
Against the current setting, three runs each: joint3 D 100 vs factory D 8,
18-36% smoother at 1.5 and 3 °/s (every D 100 run better) but rougher at 7
(0.02 → 0.05°); joint1 D 100 vs D 64 (at P 40), 56% smoother out at 7 °/s and
21% back at 1.5, mixed elsewhere. Joint2 is best at D 64 (D 80-100 add
nothing; factory D 8 rougher, a fourth time). Joint6 is already at the encoder
floor at factory. Ten station passes, current against D 100 on joints 1 and 3:
inside the noise.

### Finding 6 — the bus probe walked the arm down. FIXED

Every probe run commanded all six joints at the pose it had just MEASURED.
A joint carrying gravity rests a little below its goal, so each run asked for
a little less: about 90 runs on 2026-10-08 took joint2 from −20° to −78° and
joint4 from −21° to −52°, 0.5–0.8° a run, until the operator saw the arm
nearly touching the table. Since `4e549ce` every run commands a fixed
`--pose` and refuses to start more than 3° from it.

### To repeat any of it

With the stack down and no relay, from `~/arm_ws` (`192.168.50.2` while the
arm keeps the address of section 2):

```bash
# one joint, streamed like teleop, every bus byte kept; --lead 1.2 to compare.
# --pose is the six angles every run commands as its base (Finding 6)
ssh er@192.168.50.2 '/usr/bin/python3 - --joint 1 --deg 6 --mode stream --degps 7 --pose 3,-20,-50,-20,5,102' < scripts/mycobot_bus_probe.py > bus.txt
# several at once, each at its own speed and lead
ssh er@192.168.50.2 '/usr/bin/python3 - --joint 1,2,3 --deg 4 --mode stream --degps 7,1.5,3 --lead 1.2,0.9,0.8 --pose 3,-20,-50,-20,5,102' < scripts/mycobot_bus_probe.py > multi.txt
python3 scripts/mycobot_bus_score.py multi.txt                 # per leg and joint
python3 scripts/mycobot_bus_score.py tap.log --moves --summary # a station run
# a whole station run, servo positions included
ssh er@192.168.50.2 '/usr/bin/python3 - --tap' < scripts/jetson_relay.py > tap.log
# then, with the stack up on the same domain:
python3 scripts/teleop_stream_probe.py --out stream.csv
python3 scripts/teleop_stream_probe.py --analyze stream.csv
```

`MYCOBOT_LEAD_DEG=0,0,0,0,0,0` in the stack's environment switches the lead
off for an A/B run.

**Recording the operator's own driving** (passive; the operator drives):

```bash
# 1. the relay, tapped - the station reuses a relay that is already up
ssh er@192.168.50.2 '/usr/bin/python3 - --tap' < scripts/jetson_relay.py > tap.log
# 2. AFTER the station is up, on its domain and DDS profile; publishes nothing
source scripts/station_env.sh && python3 scripts/teleop_stream_probe.py --listen 900 --out drive.csv
```

The recorder subscribes `/joy` best effort, as the panel publishes it; a
reliable subscription records every topic EXCEPT `/joy`, with no error. The
station's panel publishes `/joy` at 20 Hz even when idle, so `/joy` rows are
not evidence of driving — teleop's `traj` rows are. Score a drive by stalls
**while the command moved**, by commanded speed, not by per-move stillness,
which counts the operator's pauses.

**Sweeping a joint's servo tuning** (writes servo registers; undo row first):

```bash
ssh er@192.168.50.2 "/usr/bin/python3 - --joint 2 --deg 4 --speeds 1.5,3,7 --lead 0.9 --tune 'base;D=16;D=64;base' --pose 3,-20,-50,-20,5,102" < scripts/mycobot_bus_probe.py > sweep.txt
```

It sweeps joint 1, 2 or 3, refuses unless the joint reads factory, puts the found values back in a
`finally` that also runs on SIGHUP/SIGTERM, and abandons a setting that
hunts. Every setting starts from `--pose` (before 2026-10-08 each started where the last stopped, and joint1 crept about
0.65° a setting - the same walk as Finding 6). The board's frames for this: read
`fe fe 04 53 <servo> <register> fa` → `fe fe 03 53 <value> fa`; write
`fe fe 05 52 <servo> <register> <value> fa` → `fe fe 03 52 01 fa`.
`scripts/mycobot_servo_params.py` exits 2 whenever any register differs from
the factory table (address 81 always does), so its exit code is not a failure.
**Two more differ from the table, read 2026-10-28** (the full read before
rows 13-14 were undone): register 13 reads 80 on joints 4 and 5 (table 70),
and register 38 reads 200 on joints 4, 5 and 6 (table 1). Register 81 reads
10 on all six (table 1). Nobody here has written any of them; whether they
came that way or the table is wrong for these servos is not known. Left as
they are.

## 13. Power from a Matter plug, and what a cold boot does (2026-10-11)

> **Status: EMPIRICAL**, measured 2026-10-11 between 23:31 and 23:41, in a test
> the operator approved in writing: no joint commanded, at most two power cuts,
> the operator at the arm. Where a number is not measured it says ESTIMATED.

The arm's single power cord (Jetson and servos together) now goes into a
**Linkind Matter smart plug**, paired to the station host's `chip-tool` as
**node 2**, endpoint 1 (`192.168.0.231` by DHCP; found by mDNS each time). The
arm's own latching power button stays pushed in, so the plug is the switch.
The plug is set to **stay OFF after a power outage** (`start-up-on-off` = 0,
written and read back), the operator's choice: after an outage nothing about
the arm comes back until a person asks. Pairing and the plug's traps are in
`docs/remote-power.md` section 15, where the camera Pi's plug (node 1) is.

### What was measured

| Question | Answer |
|---|---|
| Can the station shut the Jetson down? | **Yes, with no change on it.** `ssh er@192.168.50.2 sudo -n shutdown -h now` works because `er` already has passwordless sudo (section 3). SSH exits 255, `Connection to 192.168.50.2 closed by remote host.`, which is normal for a shutdown |
| Ping stops after the shutdown command | **12.9 s and 12.3 s** (the camera Pi: 8.0 s) |
| Does the arm move when power is cut in its resting pose? | **No.** `[-2.81, -79.89, -73.47, -21.26, 94.92, 0.43]` before, and identical to 0.01° after each of two cuts. The operator saw nothing change at the shutdown or when the cord was moved. So this pose is a usable **parked pose** |
| Does the Jetson boot when the plug comes on? | **Yes, by itself**, with the button latched |
| Plug on to ping / SSH | 46.1 s / 49.2 s, then 40.7 s / 46.3 s |
| Plug on to a **usable serial port** | **88.9 s** on the second cycle; on the first, a read at 67 s failed and the port was fixed about 79 s in |
| Servo voltages after the first boot | `[12.2, 12.3, 12.2, 7.3, 7.0, 7.5]` V, as before it (not read after the second) |

### The serial port is not usable for the first ~80-90 s, and why

SSH works well before the arm does. A read 67 s after plug on said:

```
serial.serialutil.SerialException: [Errno 13] could not open port /dev/ttyTHS1: [Errno 13] Permission denied: '/dev/ttyTHS1'
```

Section 3's `crwxrwxrwx` for `/dev/ttyTHS1` is true, but **only after the
desktop has logged in**. Read-only, on the Jetson, during the boot:

1. NVIDIA's `nvgetty.service` runs `/etc/systemd/nvgetty.sh`, which on a Nano
   (`tegra210`) starts `getty -L 115200 ttyTHS1`: **a login prompt on the
   servo bus**, and a port `er` cannot open.
2. Elephant's desktop autostart, `~/.config/autostart/config-tty.desktop`
   (MATE, `X-MATE-Autostart-Delay=5`), runs `~/.local/bin/set-permissions`,
   which is two lines: `sudo chmod 777 /dev/ttyTHS1`, then
   `probe-ttyTHS.py`, which opens the port and calls `get_angles()`.
3. After that the port is `crwxrwxrwx` and the `getty` was gone. What stopped
   the `getty` was not established. **Established 2026-10-12: it exits by
   itself, some seconds after the chmod** (cycle 2 below waited 18 s longer
   than cycle 1 for it; `nvgetty.service: Succeeded.`;
   the unit is `Type=simple`, `Restart=no`, so once per boot), **and when
   it exits it hangs the terminal up: any other program holding the port
   gets EIO.** That open question became the first real-arm bug - "Run on
   the arm" below.

So **"the arm is up" means "the port opens", not "SSH answers".**
**Superseded in part 2026-10-12: it means the port opens AND `nvgetty` has
finished** (`! systemctl is-active --quiet nvgetty`, as `er`). Anything
that starts the relay after a power-on has to retry a read until it works, and
allow about 90 s from plug on; started at SSH time, the relay finds a port it
cannot open. And because the fix lives in the desktop's autostart, a Jetson
that boots without logging in to its desktop would never get a usable port.
Not tested; nothing here changes that, under section 1.

The `getty` sends a login prompt at 115200 baud onto a bus that runs at
1000000. Nothing moved during either boot, so it did no visible harm; that is
an observation from two boots, not a finding about the servos.

Two more things a cold boot showed:

- **The Jetson's clock restarts at about Jun 17 2024 16:29 on every boot**
  (no time source on this WAN-less segment). Its timestamps cannot order
  events across boots, as "Who touched it last" in section 3 already found.
- **Its journal is not kept across boots** (`/var/log/journal` does not
  exist), so a shutdown cannot be timed from the log afterwards the way the
  camera Pi's was. The wait before cutting power is the camera Pi's
  **ESTIMATED** 30 s, not a measurement for this board.

### Not measured yet

- **Whether the servos keep holding after the Jetson halts and before power
  is cut.** From a resting pose there is nothing to see. It decides whether an
  arm that is not parked sags during the 30 s wait. Since D-043 (2026-10-20)
  TURN ARM OFF does cut an arm that is not parked, so this now matters.
- **Whether an arm left standing keeps holding while the station flies the
  screen arm.** Since D-045 (2026-10-22) SWITCH TO SIMULATION leaves it
  switched on where it is, with its stack stopped, so nothing reads its
  joints for as long as the screen arm is flown. Nor is servo heat known for
  an outstretched arm held that long.
- **Whether power-on twitches a joint that is carrying load.** In the resting
  pose nothing moved; the servos "energise and hold wherever they are"
  (section 6), but that was not watched for a twitch.

### The plan for the station (agreed in outline 2026-10-11, NOT BUILT)

> **2026-10-12: the operator chose** the rehearsed parking move, the simulated
> arm while the real one is off, the arm left as it is when the icon opens
> (superseded the same day by D-026: the icon switches it on, at rest), and
> a visible button with a confirmation. **PARK is built** in `cartesian_teleop`
> (`/joy` button 18, key `p`): HOME, guarded as ever, then one straight
> joint-space line into `park_positions` at SLOW, the body guard off for that
> line only, and refused unless it starts exactly at HOME. `park_positions` is
> the resting pose above, in `arm_hardware/config/mycobot_teleop.yaml`.
> `test_park.py`; **not yet driven on the arm.**
>
> **2026-10-12, the rest is built** (D-024): `scripts/arm_stack.sh` (phase B),
> `arm_power` and `power/arm_sequence.py` (C), TURN ARM ON / OFF in the control
> panel (D). Tested against fakes and headless only; **none of it has run on
> the arm.** The real-arm steps wait on the operator: the PARK rehearsal, HOME
> from the resting pose, then OFF and ON from the icon.
>
> **Run on the arm later on 2026-10-12: two full off/on cycles from the icon.**
> The first found a bug, fixed in `06da8fe`; the second ran clean. "Run on the
> arm", below.

**Off:** park → read the angles back and stop unless parked → stop the bridge,
then the relay (D-021's order) → `sudo -n shutdown -h now` → ping quiet, then
30 s more, never cutting a Jetson that answers → plug off. A Jetson that
cannot be shut down is not cut automatically: that would drop an arm that may
not be parked.

> **Changed 2026-10-20 (D-043): Off no longer parks.** The operator chose to
> be able to switch off an arm standing upright, warned in the confirmation
> that it may fall, over the station parking it first. The rest of the order
> stands: a Jetson that answers is never cut, nor a silent one on a live plug.
> How the arm falls from anywhere but the resting pose is NOT MEASURED; the
> one data point is 130 degrees at the shoulder on 2026-10-01.

**On:** plug on → wait for the serial port, not SSH (about 90 s) → start the
relay and the bridge → read the pose → only if it is the parked pose, and only
after an operator confirmation that says the arm will move, go slowly to a
ready pose through `/joy`. Since 2026-10-11 the ready pose IS HOME (section
12, Finding 3), so that move is the existing HOME button.

**The large part is not the plug.** The station decides real arm or mock once,
when the icon starts (D-021). Turning the arm on and off under a running
station means bringing the arm side of the stack down and up live, and showing
"arm off" in between.

### Run on the arm, 2026-10-12

> **Status: EMPIRICAL.** Under the operator's pasted approval: the operator
> pressed every button, from the station started by its icon; Claude only read
> logs. Times are from `arm_power`'s log unless marked.

| Step | Cycle 1 | Cycle 2, with `06da8fe` |
|---|---|---|
| Go home from the resting pose | about 7 s (182 poses at the bridge's 25 Hz); within 0.83 deg of HOME on every joint | pressed, not timed |
| TURN ARM OFF: PARKING until the arm was seen parked | 16.0 s | 16.0 s |
| Stack to mock | 1.6 s | 1.5 s |
| Shutdown sent to plug off | 46.3 s | 46.4 s |
| TURN ARM ON: request to plug on | 4.8 s | 4.7 s |
| Plug on to CONNECTING (port ready, then the 5 s settle) | 78.2 s | **96.1 s** |
| Real stack started to ON_PARKED | 20.5 s | 20.0 s |
| The station's HOME press, to "reached the home pose" | - (the link was already dead) | 7.5 s (teleop's log) |

The operator reported the OFF as working right; no movement at the cut was
reported. The PARK rehearsal and the cuts are the first time this arm was
parked and switched off by the station rather than by hand.

**Cycle 1 failed after ON_PARKED.** Two seconds after `arm_power` reported
it, the bridge logged:

```
mycobot_bridge: 10 reads in a row returned nothing usable. Publishing nothing rather than a short message, which would throw std::out_of_range inside controller_manager's read.
```

and the relay's log ended with:

```
termios.error: (5, 'Input/output error')
```

The operator saw the arm view stay on the simulated arm, and could not drive
the arm. The station kept reporting ON. The Jetson's journal for that boot,
which is kept in RAM until the next one, timed it: the relay's SSH sessions
opened the port at 16:30:46-48, `nvgetty.service: Succeeded.` at
16:30:58.129, and the relay's first error at 16:30:58.147, **18 ms later**.
The port check had passed on `crwxrwxrwx` alone, with the `getty` still on
it; its exit hung the port up under the relay. Nothing was written to the arm
over the dead link: the bridge's own counters read 0 writes and 0 sent poses.

**Recovery was the icon:** closing the station stops the stack and the relay
by their recorded PIDs; reopening it started both fresh on a port with no
`getty` left. **Cycle 2** then ran clean. Its port wait is 18 s longer: the
`getty` finishing.

### Lessons (2026-10-12)

- **An open question in the doc was the bug.** The day before, this section
  said "What stopped the `getty` was not established", and the port check was
  then built on the steps that WERE established. A readiness check that rests
  on a boot sequence depends on every step of it, the unexplained one most.
- **The first real run passed on a warm Jetson.** It had been up for an hour,
  its `getty` long gone, so it never exercised the cold boot - the path the
  ON button exists for. Rehearse the state the feature produces, not the state
  the bench happens to be in.
- **ON was declared on a moment of health.** 20 fresh `/joint_states` and
  active controllers, then the link died 2 s later, and the station said ON
  for as long as anyone looked. A readiness check is a moment; a state the
  GUI shows has to be watched for as long as it is shown (still open, below).
- **"Not kept across boots" is not "no journal".** The current boot's
  journal is in RAM, with sub-second times, and it put the two events 18 ms
  apart. It is the first place to look after a failure on a booted Jetson.

### Still open (2026-10-12)

- **`arm_power`'s idle monitor reports ON from "real stack and ping"**, not
  from fresh `/joint_states`. A link that dies after connecting therefore
  shows as ON. It should report the dead link, so the button offers TURN ARM
  ON again and the log says so.
- The two items under "Not measured yet" above.
- **The resting pose rests ON the table (by FK, 2026-10-12).** The model
  puts the flange 6.8 mm below the base's underside in it: the folded wrist
  lies on the table, which is why the arm held through both power cuts.
  Anything fitted below the wrist therefore changes the park. With the
  flexible gripper it would go 73.5 mm into the table, so the gripper has its
  own pose, used when `ARM_END_EFFECTOR` says it is fitted - **not yet run on
  the arm**, and its wrist sits ~10 mm higher, so whether IT holds when power
  is cut is the open question (`docs/gripper-handoff.md`).

### A dead motor line looks like a slow boot (2026-10-20)

**Symptoms**, all on one morning, and none of them says "motor line":

```
[arm_power]: arm power: FAILED_BOOT
```

```
[mycobot_bridge-3] Connected to the arm but it did not answer 8 reads, so nothing was commanded. Two causes are known:
```

```
2024-06-17 17:18:21,422 - INFO - return datas: []
```

And at the arm: **limp with power on**, where it is normally stiff.

**What happened.** The station's icon switched the arm on. Both
`FAILED_BOOT`s (10:30 and 10:35) came exactly 180 s after STARTING: the
Jetson answered ping, and the port check (s13 above) never said READY,
because `nvgetty` was still `active`, its `getty -L 115200 ttyTHS1` on the
port 43 minutes after boot. The desktop's `chmod 777` had run as usual. With
the operator's pasted approval, `sudo systemctl stop nvgetty` was run by
hand, shortly before the operator's TURN ARM ON at 10:41:41. That change
lasts one boot, and later boots undid it. The port then read READY and TURN
ARM ON connected (ON, 10:42:11). But the bridge died on its first reads, and
every one of the 19 replies in the relay's log was empty. A clean halt over
SSH, the plug off (10:49), and TURN ARM ON again changed nothing:
`FAILED_BOOT` at 10:57:43, 226 s after STARTING, which is the boot and then
the full 180 s port wait. Unplugging the cord by hand changed nothing either.

**The cause, found by the operator: one wire of the flexible gripper's cable
was not plugged in.** The gripper's servo is on the same bus as the arm's
(s1, row 18). With the gripper's whole cable unplugged and the arm restarted,
the arm was stiff again. After "another few restarts" (the operator's words,
not timed), the station read the true pose and drove the arm normally. By
11:23 the relay had logged 3833 replies with data and none empty. As of that
morning **the gripper's cable is unplugged**: seat every wire, with the
arm's power OFF, before plugging it back.

**A pattern, not a mechanism.** On the first boot with the bus down,
`nvgetty` was read still active after 43 minutes. On the second, the port
check failed the same way: inferred from its timing, `nvgetty` not read. On
the boot with the bus up, `nvgetty.service: Succeeded.` came 21 s after the
`chmod`, as on 2026-10-12. The vendor's autostart
probe is `get_angles()` on that port (`~/.local/bin/probe-ttyTHS.py`).
Whether the `getty` leaves BECAUSE the board answers was not tested. Either
way, a `getty` still on the port minutes after boot is worth reading as
"the board may be silent", not only as "slow".

**Next time, cheapest first:** is the arm limp with the power on? If it is,
no restart will help. Power off, then check the gripper's cable and the
power cord, before anything on the Jetson. Reading `systemctl is-active
nvgetty` and the relay's log (`/tmp/arm_station_relay.log`) changes nothing.

**The station said ON with nothing connected,** at 10:58:13, 30 s after that
`FAILED_BOOT`: the idle monitor's "real stack and ping" (Still open
(2026-10-12), above), seen on the arm. Pressing TURN ARM ON again then
could not have helped, and the button would not have offered it.

**Still open:** the bridge's message names two causes; this is a third, and
the message does not mention it.

### What the station shows while it opens (2026-10-31)

*From `arm_power`'s logs of the 49 starts since D-039 that read the plug
(`grep -l "switching the arm on as the station opens" ~/.ros/log/*.log`). The
operator asked why ARM VIEW's buttons are sometimes missing at start-up.*

**Each item waits for something different:**

| In the ARM VIEW | Shown when |
|---|---|
| SWITCH TO REAL ARM / SIMULATION | `arm_power` says ON, ON_PARKED or ON_SCREEN. Hidden at UNKNOWN, STARTING and OFF |
| TOOL ("Gripper") | `arm_power` has said the tool, which it does as it starts. Greyed while it is busy, which STARTING is |
| ARM POSES, GO HOME | the controls are ready and teleop has said its mode |
| ARM POSES, GO TO REST POSE and the SETs | only while the real arm is connected, so never at the opening (D-039) |
| GO TO REST POSE, live | as above, and teleop has a rest pose for the tool fitted |

**How long each stage took:**

| Stage | Measured |
|---|---|
| Reading the plug (state UNKNOWN) | about 47 s in 34 of 49 starts (47.2-47.7), 3-5 s in 12, 23-24 s in 2, 179 s once (2026-10-20). Why so many land on 47 s was not looked into |
| Plug OFF, as SHUT DOWN leaves it: STARTING to ON_SCREEN | 111-126 s in 11 of 13 starts, 157 and 164 s in the others |
| Plug ON, port not yet ready: STARTING to ON_SCREEN | 48 s, one start |
| Plug ON, computer silent | OFF, 3 starts (2026-10-20, 10-28, 10-31) |

So "sometimes" is which of those a start takes, and an operator looking in the
first minutes after a cold start sees a greyed TOOL and no SWITCH.

**An arm that answered late read OFF for the rest of the session.** On
2026-10-31 the station opened with the arm unplugged from a plug that read ON.
Its computer was silent at 09:42:17, `wake` left it alone, and it booted at
09:43:31. The idle check said OFF until the station closed at 09:57, because
it says ON_SCREEN only if this node put the station there (`monitored_state`).
SWITCH never showed, and SHUT DOWN, which skips what is off, left the arm and
its plug on. Since `cc2fdd6` the idle check runs `arm_sequence.came_up` once
each time the arm comes up: the plug read and never switched, the port waited
for, then ON_SCREEN. A single missed ping had the same effect, and is covered
the same way. Fakes only so far: no log holds its line, `the arm answers on
the screen arm's stack`.

`uptime -s` on the arm is no help for a question like this: its clock resets
to 2024-06-17 (s2). `/proc/uptime` against the station's own clock gave the
09:43:31 above.

## 14. Noticing a collision: what the servos report (2026-10-13)

The operator's question: can the stack tell when the arm is pushing on
something - its position should be changing and is not - before anything is
damaged? It was worked through in one day: what the servos report, five
recordings, a detector built, wired in, rehearsed and run on the arm - and
switched off (D-036). The conclusions come first; the evidence follows in
the order it was found.

### Conclusions (2026-10-13)

- **Not on this arm, for a push the shoulder carries.** Contact detection
  needs each joint's own reading while the arm moves, and joint 2's cannot
  be had: its status replies arrive damaged on the Jetson's copy of the
  servo bus once the arm is warm (99.8% intact at 33 C, 1.6% at 46 C), and
  the board answers no read at all while the arm moves (0 of 20). A push
  down through the gripper loads joint 2 most, and the joints that can be
  read stayed inside normal driving. **Switched OFF, the operator's
  decision**; the enclosure's invisible walls stay.
- **It does work for a hit joint 1 or 3 carries.** The sideways desk hit
  was CONTACT from joint 1's current 0.55 s after contact, with no false
  alarm in 8 minutes of normal driving or in the probe runs. `contact_port`
  and the relay's `--bus-port` at 9001 turn it back on.
- **Current is the signal, not load or position.** Load is the motor's
  drive and moves with the gap (correlation -0.96 to -0.99); the gap rule
  fired 0.35 s after current at the desk hit.
- **Soft contact, and contact through the loosely mounted gripper, barely
  loads the readable joints** - by load, about what the arm uses moving
  freely. That is also why it is not where damage happens.
- **Nothing should act on one reading.** The servos send single-reading
  glitches: temperatures up to +70 C, joint 2 currents of 128-131.
- **Reusable beyond this:** the servo status layout and what checked it
  (below); counts to degrees, checked against 5673 commands
  (`servo_bus.counts_to_degrees`); that the board ignores get_servo_data's
  two-byte mode, and answers no read while the arm moves; the relay's bus
  port and `scripts/fake_mycobot_relay.py`'s replay of it;
  `scripts/contact_replay.py`; the recordings in `~/arm_captures/`, on the
  OptiPlex only.
- **Open, if it is ever revisited:** why joint 2 degrades - the cold/warm
  idle test of the clock-drift hypothesis - and whether the front bytes of
  its damaged replies are sound enough to use.

### Today, nothing would notice

- **The bridge reads nothing while it drives** (`SETTLE_S` in
  `mycobot_bridge.py`; section 6, "Reads collapse"), and its divergence
  guard is armed at startup only. So if a joint is blocked, teleop's goal keeps
  moving, the gap grows, the servo pushes harder with it, and nothing reports
  anything.
- **There is no vendor collision detection to switch on.** pymycobot 4.0.7's
  `MyCobot280` has no collision calls; `COLLISION_SWITCH`,
  `SET_COLLISION_THRESHOLD` and the rest are used only by the 320, Pro and
  other models' classes. `get_error_information()`'s docstring names codes
  16-19 "collision protection", but it has read 0 in every run on this arm,
  and that docstring may be shared across models.

### What the servo bus carries, and what was checked

Before every command the board polls all six servos with
`ff ff fe 0a 82 38 0f 01 02 03 04 05 06 ..`, a sync read of 15 bytes from
register 0x38. The replies reach the Jetson's serial port (section 12), the
relay's `--tap` keeps them, and they cost no read, so nothing stalls.
`scripts/mycobot_bus_decode.py --loads` and `--status N` now decode all 15
bytes (the STATUS comment in that file has the full layout). The offsets are
Feetech's STS layout, checked against the three get_angles captures of
2026-10-01 that `test_jetson_relay_framing.py` replays
(`test_mycobot_bus_decode.py`):

| bytes | field | servo 1 | servo 2 | servo 3 | servo 6 | checked against |
|---|---|---|---|---|---|---|
| 0-1 | position, counts | 1976 | 2502 | 1148 | 1591 | **CHECKED**: the board's own get_angles reply in the same capture, to half a step, as (counts - 2048) x 360/4096, sign -, -, +, - |
| 6 | voltage, 0.1 V | 12.2 | 12.3 | 12.2 | 7.6 | **CHECKED**: `get_servo_voltages()` read these four numbers on 2026-09-30 |
| 7 | temperature, C | 42 | 37 | 34 | 38 | nothing; plausible |
| 4-5 | load | 22, bit 10 set | 0 | 0 | 0 | - |
| 11-12 | a position, counts | 1985 | 2501 | 1148 | 1590 | - |
| 13-14 | current, if it is | 0 or 1 | 0 | 0 | 0 | - |

**Load is the motor's drive, not force.** Joints 2 and 3 hold the arm up and
read 0. Joint1, which gravity cannot turn, reads 22, and it is the only servo
outside its dead zone: 9 counts from bytes 11-12, where the others are 0-1.
So bytes 11-12 are presumably the position the servo is holding towards, and
load is what it is doing about the gap. **It follows the gap; it does not
lead it.** The first answer given to the operator said load would rise
"before a position gap has time to build"; these bytes falsify that.

No capture taken during motion was left on this machine: earlier sessions
kept their tap recordings in their own scratch folders, and those are gone
(searched 2026-10-13). Hence the drive below.

### A normal drive, recorded (2026-10-13)

The operator drove from the station icon, normally, with some raising and
lowering; the servo polls span 320 s. The relay was started with `--tap`
about 150 s after a cold power-on, once `nvgetty` had finished, and the
station reused it. This session sent the arm nothing. The recording is
**kept outside the repo, on the OptiPlex only**:
`~/arm_captures/2026-10-13_normal_drive_tap.log` (3.4 MB). Keep recordings
there, not in a scratch folder.

```
$ python3 scripts/mycobot_bus_decode.py ~/arm_captures/2026-10-13_normal_drive_tap.log --loads
servo  polls   |load| p50 p95 max  |current| max  volts       temp C   flags      |goal-pos| deg p95 max
                                                             p50/max
    1   6279     30  78 134              4  10.9-12.3   31/92    none       1.05 1.67
    2   6262    120 240 296             43  11.6-12.4   33/38    none       2.90 3.96
    3   6031     24 135 170             12  11.9-12.3   30/100   none       1.93 2.72
    6   6117      0  50  93              0  6.9-7.9     32/35    none       1.14 1.85
```

18.8-19.6 polls a second per servo. What it shows:

- **Load says nothing the gap does not.** While driving, load correlates
  -0.96 to -0.99 with the servo's own gap (bytes 11-12 minus position), at
  4.0-6.8 load units per encoder count. A detector can use either; it cannot
  use load as an early warning.
- **Bytes 11-12 are the goal.** They equal the board's last written goal in
  73-89% of polls, and are within 3 counts at p95.
- **Joint 2 runs a different baseline from the others.** It holds the arm up
  with no integral gain, so while driving it sits outside its dead zone:
  load median 120, gap up to 3.96 deg. At rest in the 2026-10-01 capture it
  read 0. Thresholds have to be per joint, and on joint 2 probably per pose.
- **Current rises with load,** and at equal load is a little higher when the
  servo is still than when it is moving. On joint 2: 9.2 against 6.3 at load
  120-159, 22.7 against 20.8 at 200-239. That fits back-EMF, so it is
  probably current, but the difference is small in normal driving. Joint 6
  reads 0 throughout, even at load 93. That fits its register 19 having no
  current bit (below), and means joint 6 has no current to watch.
- **The temperature byte spikes for single polls:** 31 to 62 to 31, and 31 to
  92 to 31. More than 11 C over the median: 16 polls on servo 1 and 46 on
  servo 3, of about 6000 each, none on 2 or 6, up to +61 and +70. Every one
  came under negative load (-40 to -88 on servo 1, -73 to -144 on servo 3),
  and all stood alone but one pair on servo 3. These are not damage on the
  Jetson's copy. Each spike packet's
  checksum covers the spiked byte, and in one, every other byte matched its
  neighbours but one count of load. The servo sent it. No status bit or
  error byte was set on any poll, though the spikes pass 70, the value in
  register 13 that reads as the servo's temperature limit.
  **So no single poll may trip anything**, and since two in a row have been
  seen, a detector needs at least three.
- **Joint 1's voltage dipped to 10.9 V**, against 12.2 at rest, including
  in polls where its own load was 0. Not looked into further.
- **Servos 4 and 5 were garbage, as expected.** 18 and 180 of their replies
  passed the 8-bit checksum by chance, reading up to 245 C. `--loads` now
  leaves them out.

### The joint-1 contact test (2026-10-13)

Approved by the operator, who was at the arm and held the object. Two runs
from the ready pose, with
`mycobot_bus_probe.py --joint 1 --deg 6 --mode stream --degps 3 --lead 1.2 --hold-ms 2000 --pose=-0.52,-21.44,-50.53,-21.70,0.52,-0.17`:
joint 1 streams 6 deg out and back, the bridge's lead and write rate,
joints 2-6 commanded where they stood. By FK the wrist block sits about
21 cm from joint 1's axis, so 6 deg moves it about 22 mm. **Run A** had no
object. **Run B** had a soft object held by hand about 1 cm from the side of
the wrist block that A moved towards. The recordings are
`~/arm_captures/2026-10-13_contact_A_dry.txt` and `..._contact_B_soft.txt`.

Joint 1 on the outward leg, mean over the polls in each window (max in
brackets):

| window | run | polls | gap, deg | load | current |
|---|---|---|---|---|---|
| 300-1200 ms | A | 23 | 0.70 (0.79) | 48.1 (68) | 0.91 (2) |
| 300-1200 ms | B | 23 | 0.70 (0.79) | 47.6 (68) | 0.91 (2) |
| 1200-2100 ms | A | 19 | 0.68 (0.79) | 45.3 (68) | 0.74 (1) |
| 1200-2100 ms | B | 20 | **0.90 (0.97)** | **70.9 (88)** | **2.00 (3)** |

After the 2 s hold joint 1 read 5.97 in A and 5.71 in B.

- **The contact is visible.** The runs match to 1.2 s, then B's gap is up
  0.22 deg, load 57% and current 2.7x, for 20 polls in a row.
- **A threshold set from normal driving would not see it.** Every B value is
  under joint 1's maxima from the drive (gap 1.67, load 134, current 4). The
  object gave way, so the servo never stalled: it kept moving, and ended
  0.26 deg short of where run A ended.
- **The other side of that: against something soft, the arm pushes about as
  hard as it does moving freely.** Load 71 on average and 88 at most, against
  30-68 moving freely and 128 at run A's reversal. Soft contact is not where
  the damage is.
- **Not tested: anything firm.** A rigid obstacle should stall the joint and
  let the gap grow until the goal stops advancing, well past the thresholds.
  That is expected, not measured.
- **Current is the most sensitive field** here (2.7x, against 1.6x for load),
  but only relative to the same move done freely. A detector that used it
  would need an expected current for each move, and joint 6 reports none.
- **Polls exist only while commands go out.** The probe's holds sent none, so
  they recorded none. Under teleop that is the case that matters anyway: an
  operator holding a key into an obstacle keeps the goal advancing, and
  every command brings a poll. Once the key is released the goal stops, and
  so does any growth of the push.

**A trap from the first attempt.** A pose that starts with a minus sign is
read as an option, and nothing runs:

```
-: error: argument --pose: expected one argument
```

Write `--pose=-0.52,...`. Nothing was sent to the arm: argparse stops before
the port is opened.

### Driven into things (2026-10-13)

Approved by the operator, who drove from the station at the slowest speed,
flexible gripper fitted. In their words: "i ran the tip of the end effector
into the table the arm is sitting on twice i think, then i ran the tip of the
end effector sideways into a nearby desk, and then i ran the tip of the end
effector into the edge of the table the arm is sitting on". The relay ran
with `--tap`; this session sent the arm nothing. The recording is
`~/arm_captures/2026-10-13_hits_tap.log`; the driving falls between 40 and
92 s into it.

Maxima over the whole recording, against the normal drive. Joint 2's
current glitches are dropped (below):

| joint | normal drive: gap / load / current | hits: gap / load / current |
|---|---|---|
| 1 | 1.67 deg / 134 / 4 | 2.02 deg / 200 / **20** |
| 2 | 3.96 deg / 296 / 43 | 3.25 deg / 240 / 28 |
| 3 | 2.72 deg / 170 / 12 | 2.64 deg / 193 / **18** |
| 6 | 1.85 deg / 93 / 0 | 2.11 deg / 128 / 0 |

**The desk hit is the one that stands out, on joint 1, and current saw it
first:**

- About 69.6 s: joint 1's speed drops to 0 while its goal keeps moving. The
  gap grows from 1.1 to 2.0 deg over about 1.2 s, and load from 100 to 200.
- 70.09 s: current passes the normal drive's 4 and stays above it, peaking
  at 20. "Above 4 for three polls in a row" fires at **70.17 s, about 0.55 s
  after contact**.
- 70.53 s: "gap above 1.67 deg for three polls in a row" fires, **about
  0.9 s after contact**.
- 71.2 s: the operator backs out, and current is 0 within about 0.15 s.

Joint 3's current also passed its normal 12 in that second, while joint 3
was still moving.

**The table hits do not stand out.** The moves between 45 and 58 s peak on
joint 2 at current 12-25 and gaps of 2.3-2.7 deg, and on joint 3 at current
8 and 1.8 deg, all inside the normal drive's limits; they look like
ordinary moves. Nor does the table edge: after 72 s no field on any joint
passes the normal drive's limits. Which moves were the hits cannot be told
from this data. Two possible reasons, neither checked: the
body guard keeps the tool 5 cm and every link 2 cm above the base plane, so
the goal cannot run far into the table; and the gripper's fingers are
flexible, so the tip may give like run B's soft object.

**Joint 2's current glitches.** Nine readings of 128-131 (1-3 with bit 7
of the low byte set), each alone between ordinary readings, five of them
while nothing moved. None in the normal drive. Three in a row rejects them.

**Joint 2 lost a third of its polls**: 1276, against 1859-1951 for the
others, from the idle start onwards; in the normal drive it lost almost
none. Not looked into.

### What a detector could use

One poll per command, about every 40 ms at the bridge's 25 Hz, for joints 1,
2, 3 and 6 only; 4 and 5 arrive corrupt.

- **A stall:** a large gap (the board's last goal minus position, both in the
  servo's own counts, so no zero or sign is needed) with speed near 0, for
  several polls in a row. The thresholds have to clear what this arm does
  anyway: it trails 0.7-1.3 deg, stops about 1 deg short, and stands still
  for 0.2-1.4 s at a reversal (section 12, Finding 2). The bridge's lead
  adds up to 1.2 deg on top of that. In the 2026-10-13 drive the largest gap
  was 1.67 deg on joint 1, 3.96 on joint 2, 2.72 on joint 3 and 1.85 on
  joint 6. Those are the floors, from one drive. Load is the same signal
  scaled (above), so it only cross-checks.
- **Current:** a pushing motor draws more than a free one at the same
  speed. It rose 2.7x in the soft contact above, but only against the same
  move done freely. Against the desk it passed anything normal driving
  reached, and did so 0.35 s before the gap did. On joints 1 and 3 a limit
  just over the normal drive's maximum, held for three polls, looks usable.
  On joint 2, gravity alone draws up to 43, so a fixed limit there missed
  everything; it would need an expected current from the arm model. Joint 6
  reports none.
- **What to do when it fires:** send the measured position as the goal, so
  the servo stops pushing, and latch a fault for the station to show. Never
  release the servos: joints 2-5 carry the arm (section 5).

ESTIMATED, arithmetic only: three polls plus the board's 22 ms is about
150 ms from contact to a hold. At 30 deg/s that is 4-5 deg of travel.

### The detector, stage 1: built and replayed, not yet wired in (2026-10-13)

What the operator asked for, the same day: any contact is a big red notice
in the log and the arm keeps going, because picking things up is meant to
touch them; a contact "large enough" stops the arm until STOP is pressed
again. **"Large enough" is 3x CONTACT's current**, the operator's choice
"for now", below. On the
gripper they added: it is not rigidly attached to the arm, so its give
probably makes contacts at its tip hard to detect at all.

Built, with no ROS in either, so recordings replay through them:

- `arm_hardware/servo_bus.py`: the status decode (moved here from
  `scripts/mycobot_bus_decode.py`, which now loads it by path) and a reader
  for the bus arriving in chunks, as the relay will pass it on.
- `arm_hardware/contact_detector.py`: per readable servo, its current and
  its gap (the board's goal minus its position) against a limit, three
  readings in a row. Levels `CONTACT` and `HARD`; back to `NONE` once every
  servo has been under CONTACT's limits for five readings.
- `scripts/contact_replay.py`: any recording through it.

CONTACT's limits sit just over the normal drive's highest readings: current
over 5 on servo 1, 45 on servo 2, 14 on servo 3 (6 has none); gap over 2.0,
4.3, 3.0 and 2.2 deg. Replayed:

| recording | changes |
|---|---|
| normal drive, 8 min | none |
| probe runs A (free) and B (soft) | none |
| hits | CONTACT 70.17 s, servo 1, current 8; NONE 71.57 s, after backing out |

`test_contact_detector.py` holds that, where the recordings are on the
machine, and checks the reader saw every reading the offline decoder finds
(6279, 6262, 6031 and 6117 in the drive). Negative control on a copy: with
one reading enough instead of three, 4 tests fail, including false alarms
in runs A and B.

**HARD, as each choice would have treated the desk hit:**

| HARD when servo 1's current is over | desk hit |
|---|---|
| 10 (2x CONTACT) | stops the arm at 70.29 s, 0.12 s after the warning |
| **15 (3x), chosen** | stops it at 70.69 s, 0.52 s after |
| 20 (4x) | warning only |

The other servos' HARD limits scale the same way; gaps at twice CONTACT's.
Nothing in the recordings comes near them.

**Stage 2 is done; see below.**

### The detector, stage 2: wired in and rehearsed (2026-10-13)

- `scripts/jetson_relay.py` passes the servo bus on at port 9001 (section 4).
- `arm_hardware/contact_watch.py` reads it on a thread of its own and feeds
  the detector; `mycobot_bridge` publishes each change on `/arm/contact`
  (`arm_interfaces/ArmContact`), latched, and logs CONTACT and HARD as
  errors. HARD carries the pose to hold: servos 1, 2, 3 and 6 as measured
  (`servo_bus.counts_to_degrees`, checked against 5673 commands), 4 and 5
  as last sent.
- `cartesian_teleop` on HARD commands that pose and latches the halt, not
  in PARK, and never a hold more than 10 deg from its command.
- The station's supervisor shows `ARM_TOUCHING` and `ARM_HIT_HARD`, both
  red (D-036).

**Rehearsed** against `scripts/fake_mycobot_relay.py`, which now replays a
recording on its own bus port: the real-arm stack built into a scratch
install, the supervisor, and a driver, on domain 93 over loopback. The desk
hit, 64-76 s of the hits recording:

| s after start | what happened |
|---|---|
| 3.9 | `/arm/contact` NONE: the stream is up |
| 35.0 | CONTACT, joint1, current 8; the station shows ARM_TOUCHING |
| 35.5 | HARD, current 17; teleop halts; the station shows ARM_HIT_HARD |
| 36.4 | NONE; the driver presses STOP again; the station shows ARM_READY |

Three runs; the table is the third. In the first nothing crossed between
processes - not even the launch's own spawner reached the controller
manager - because this shell inherits the station's Fast DDS profile,
which leaves out loopback (`station-gui-testing.md` s4); `env -u
FASTRTPS_DEFAULT_PROFILES_FILE` with `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`
fixed it. The second worked end to end, and showed teleop commanding a hold
pose 86 deg from the fake arm - the recording's - which the bridge then
slewed to. The 10 deg guard came from that, and the third run logged "its
hold pose is 86 deg from the command ... not commanded" and halted.

**Not yet run on the real arm.** The live test is approved like the others.

### The live test: it did not fire, and joint 2 had gone unreadable (2026-10-13)

Approved by the operator, who was at the arm. Built into `~/arm_ws/install`
and checked to import; relay with `--tap`, which served 9000 and 9001 - the
first time the new relay ran on the Jetson's own Python. The bridge logged
`servo-bus stream at 192.168.50.2:9001: contact detection is on`. The
operator drove, then pushed into something firm, and reported: **"it didnt
read contact"**. Neither did the replay of the recording
(`~/arm_captures/2026-10-13_detector_live_tap.log`): no change at all.

**Joint 2 could not be read.** Its replies began 1737 times and arrived
intact 27 times, and those 27 are chance checksum passes (current 31877, a
gap of 202 deg). Across the day:

| recording | joint 2 replies intact | joint 2 temperature |
|---|---|---|
| normal drive, 14:14 | 6262 of 6274, 99.8% | 33 C, median |
| hits, 14:44 | 1276 of 1891, 67% | 39 C |
| live test, 16:53 | 27 of 1737, 1.6% | 46 C |

What the station sent was the same all three times (send_angles,
get_angles, gripper reads). The damage has a shape: the first 15 bytes of a
damaged reply are sound - which is where those temperatures come from - and
the tail carries 80, 81, 84 where 00, 01, 04 belong, bit 7 set:

```
ff ff 02 11 00 f1 08 00 00 58 00 7a 2e 00 00 80 e3 84 82 80 82
```

**Hypothesis, NOT tested:** bit 7 is the last bit of each byte on the wire,
and errors there are the classic sign of a sender's clock off from the
receiver's. Joint 2's servo may drift as it warms, until the Jetson's copy
of the bus reads it wrong; joints 4 and 5, corrupt all day, may simply be
further off. The servo 2 "current" glitches of 128-131 in the hits
recording are 1-3 with bit 7 set, the same signature. The board itself
still hears joint 2: every bridge report in the session says 0 bad reads,
and get_angles carries joint 2's angle, which the board reads from the
servo. The test
that would settle it: joint 2's intact rate at idle, cold and then warm,
nothing else changed.

**What the readable joints saw of the pushes** stayed inside normal driving:
joint 3 rose in bursts at 104-109, 114-117 and 121-133 s to a current of 9
and a gap of 2.3 deg (CONTACT: over 14, or 3.0 deg); joint 1 barely moved.
A push down through the gripper loads joint 2 most, the one joint the
detector was blind to, and the operator said on 2026-10-13 that the gripper
is not rigidly attached, which softens what reaches the others. The
afternoon's table hits, with joint 2 two-thirds readable, did not stand
out either.

**Asking the board instead, at rest (2026-10-13, 17:30, arm up 3.3 h,
joint 2 at 44-46 C).** `mycobot_bus_probe.py --legs 0 --rest-reads 100`
with `--read` for joint 2's current, load, position and temperature, and
joints 1 and 3's current - reads only, nothing commanded: 600 of 600
answered, 2 ms median, 5 ms worst. Joint 2's current 2-4, load 80. Two
things learned on the way:

- **The board ignores get_servo_data's two-byte mode.** Its own request on
  the bus asks the servo for one byte (`ff ff 02 04 02 38 01 be`), the low
  one: position read 110, which is 0x6E, the low byte of 2414. Reading 56
  and 57 separately gave 0x6E and 0x09, 2414 counts, -32.17 deg, which is
  the board's own get_angles (-32.16). So a two-byte register is two reads.
- **Joint 2's short replies to these reads arrive intact on the Jetson's
  copy** (`ff ff 02 03 00 6e 8c`) while its 21-byte status replies do not.

So the board reads joint 2 when the Jetson's copy cannot, at rest.

**While the arm moves, the board answers no read at all (2026-10-13,
17:45).** Approved by the operator, who was at the arm. From HOME (the
first attempt refused, 56.6 deg off, nothing commanded - the arm had not
been moved there yet), once:
`--joint 1 --deg 6 --mode stream --degps 3 --lead 1.2 --hold-ms 2000
--pose=0,-20,-50,-20,0,0 --read 2:69:1 --read angles --read-every 5`.
Recording: `~/arm_captures/2026-10-13_regread_motion2.txt`.

| read, while joint 1 streamed | asked | answered | time |
|---|---|---|---|
| joint 2's current (`2:69:1`) | 10 | **0** | 700 ms each, the full wait |
| get_angles, the control | 10 | **0** | 700 ms each |
| get_angles at rest, at each leg's end | 4 | 4 | 7-8 ms |

No reply to any of them came later either: none to a register read in the
whole run, and every later get_angles reply belongs to a read made at rest.
Each 6 deg leg took 7.2 s instead of 2, the stream paused by every read.
The control did what it is known to do, so the method sees a stall; and it
stalled every time here, not the roughly even odds of 2026-10-01, which
presumably included reads that fell between moves.

**So joint 2 cannot be read while the arm moves once it is warm**: not from
the Jetson's copy of the bus, where its replies arrive damaged, and not
from the board, which answers nothing mid-motion. A collision carried by
joint 2 cannot be detected this way. The operator's conclusion, asked
before this test: "if knowing joint 2 is required to do collision
detection, and if joint two cant be read, then there is no point".

One untried possibility, recorded rather than pursued: in the damaged
joint 2 replies seen so far the damage is in the tail (from byte 10 on),
and position, speed and load in the first bytes look sound - but with no
checksum to vouch for them.

**So as built, D-036 catches a firm hit carried by joints 1 or 3, and says
nothing when joint 2 is the one pushing and has gone unreadable - which it
does not report.** Next, in order: the detector saying when a watched joint
has gone unreadable, so blindness is never silent; then the cold/warm idle
test of the hypothesis.

### The servos' own protection: inferred, not measured

The factory table (section 10; `scripts/mycobot_servo_params.py`) matches
Feetech's STS protection registers: 13 = 70 (top temperature, C); 14 = 125 and
90 and 15 = 40 (voltage limits in 0.1 V, either side of the 12.2 V and
7.0-7.6 V rails); 19 = 44 on joints 1-3 (cut out on temperature, current,
overload) and 38 on 4-6 (sensor, temperature, overload); 34 = 20 (torque
after a cut, %); 35 = 200 (protection time); 36 = 80 (overload torque, %).
Read that way, a servo held at 80% torque for 2 s (if the unit is 10 ms, as
in STS) drops to 20% torque. That protects the servo, not what it is pressing
on, and 2 s is a long time. Lowering it is a persistent register write
(section 1). Set too low, it would let joint2 give way while holding the arm
out.

**Asked 2026-10-20, "does the current arm have torque limiting?"** Not from
the station: `mycobot_bridge` sends positions and reads nothing while it
drives (above), and the URDF's effort ceilings are ESTIMATED and enforced
by neither Gazebo (`gazebo-physics.md`) nor the bridge. What there is: this
cut-out, and each servo's maximum torque, registers 16/17, which
`mycobot_servo_params.py` does not read, so joints 1-6's is unknown. The
gripper's reads 200 of 1000; who sets it, from Elephant's code and its
disassembled firmware, is in `gripper-handoff.md`,
"Who sets the gripper's torque cap".

### Next

1. ~~**A normal drive, tapped**~~ **DONE 2026-10-13**, above.
2. ~~**Joint 1 against something soft**~~ **DONE 2026-10-13**, above: seen,
   but under every threshold normal driving allows. Still open: the same
   against something firm, which is what a threshold would catch.
3. ~~**Driven into things**~~ **DONE 2026-10-13**, above: the desk hit seen
   on joint 1, current first; the table hits not told apart from normal moves.
4. ~~**Build it.**~~ Stage 1 and stage 2 **DONE 2026-10-13**, above.
5. ~~**Run it on the arm**~~ **DONE 2026-10-13**, above: it did not fire.
6. ~~**Say when a watched joint is unreadable**~~ Not done: **the operator
   switched contact detection OFF on 2026-10-13** after the motion test
   above - "lets keep collision detection off for now (or this kind
   anyway)" - keeping the enclosure's invisible walls. `mycobot_bridge`'s
   `contact_port` and the relay's `--bus-port` default to 0; 9001 for both
   turns it back on. If it is ever revisited: the cold/warm idle test of
   joint 2, and the front bytes of its damaged replies, are where to start.
   **Done 2026-11-10 (D-066)**, below, with contact detection back on.

### Back on, with a rest check (D-066, 2026-11-10)

The user: "lets reimplement the collision detection thing based on encoder
angle". D-036's gap rule already was that: the board's goal against each
servo's position, from the bus. What was missing was joint 2 while warm,
and any word that it was missing. Three changes, then the defaults back to
9001:

- **The rest check** (`contact_detector.RestCheck`, in `mycobot_bridge`'s
  reads at rest): each of the six joints read by `get_angles`, from
  `SETTLE_S` after the last command, against where it was sent. Over
  3 deg two reads in a row is CONTACT, over 6 deg HARD, `why` `rest`
  (ESTIMATED). What they have to clear: joint 1 comes to rest within
  0.05-0.2 deg with the lead (2026-10-07), and after a drive joint 2 has
  read 1.5 deg below where it was sent, joint 3 1 deg
  (`flashlight.md` s11, Lessons). Every 5 s the bridge logs the furthest
  any joint was, so a drive gives the real spread.
- **A joint said unreadable**, a warning in the bridge's log, once another
  joint has given 25 readings since its last; back after 10 with fewer
  than 3 of another's between each.
- **Readings no servo gives left out**: position over 4095, current over
  1000, or a gap over 90 deg.

**Replayed through the changed detector** (the recordings above, on the
OptiPlex):

| recording | readings, servos 1/2/3/6 | left out | unreadable notes | changes |
|---|---|---|---|---|
| normal drive | 6279 / 6262 / 6031 / 6117 (as before) | 0 | 0 | none |
| probe run A, free | 103 / 13 / 95 / 105 | 0 | 0 | none |
| probe run B, soft | 105 / 51 / 89 / 104 | 0 | 0 | none |
| hits | 1951 / 1276 / 1859 / 1945 (as before) | 0 | 0 | CONTACT 70.17 s, HARD 70.69, NONE 71.57, as before |
| live test | 2285 / 11 / 2207 / 2304 | joint 2: 16, joint 1: 2 | 1: joint 2, 2.5 s in, never back | none |

The live test's 27 joint 2 replies that passed the checksum by chance are
its 16 left out and 11 kept. The first version counted a joint lost by
time (a second with no reading while others came): it gave 11 notes in
each probe run, the first three at 4.0 s saying joints 2, 3 and 6 lost,
where the probe's holds sent nothing and so nothing was polled; and it
flapped on joint 2 in the hits (6 notes) and the live test (19). Not looked into:
joint 2's 13 and 51 readings in the probe runs, against joint 1's 103 and
105.

**Tests**, from `src/`, snap env stripped: `arm_hardware` 335 passed,
1 skipped, with its linters; `test_contact_detector.py` 28, 14 of them
new, `test_mycobot_bridge_contact.py` 10, 5 new. `arm_teleop`'s
`test_arm_contact.py` 9, 1 new (a rest hold 20 deg away is commanded),
with `test_jetson_relay_bus.py` and the linters, 19 passed; the whole
`arm_teleop` suite, 898 passed, 1 skipped. Five negative
controls in a scratch copy laid out as the workspace (the first copy,
without it, failed at collection: an error, not a catch), the unbroken
copies first (38 and 9 passed), each caught: the left-out filter removed;
one rest read enough; a command letting a rest HARD go; the bridge
publishing the latest watcher rather than the higher; teleop's 10 deg
guard applied to rest holds.

**`scripts/jetson_relay.py` is run from the tree** (`arm_stack.sh`), so
its new default was live on saving: the next relay started opens port
9001. The installed bridge, until `arm_hardware` was built, had
`contact_port` 0 and never connected to it.

**Built into `install/` 2026-11-11 00:03** (`arm_hardware arm_teleop`, with
D-067's build, at the user's word: `log/build_2026-11-11_00-03-02`); the installed bridge's default
is 9001. **Not done:** run on the arm. The live test: drive normally for a few minutes (the "rest check: furthest" lines
give the spread), then press the gripper down onto something firm and
stop (joint 2, the rest check), and drive sideways into something firm
(joint 1, the bus). Approved like the others; the operator drives.

### Lessons (D-066, 2026-11-10)

- **A pause in driving is silence on every joint, not a joint lost.** The
  bridge polls the board only when it writes, so a rule by time ("no
  reading for a second while others came") read each pause as loss: 11
  notes in each probe run, and flapping in the hits and the live test
  (above). Counted by what the other servos gave since this one's last,
  the probe runs give none, and the live test's joint 2 still shows. A
  "no reading for a while" rule is a rule about the traffic: count it
  against the readings that did come.
- **Four claims in the drafts were not what their sources said**, all
  caught on re-reading before the commit:
  - the detector's comment gave "the highest current any recording holds"
    as 131, two lines under its own example of 31877 from the live test;
    the tables above give 0-43, with single glitches of 128-131;
  - D-066's draft said the board answered joint 2 at rest while warm
    "600 of 600": those were register reads (joint 2's current, load,
    position and temperature, joints 1 and 3's current), not the
    `get_angles` the rest check uses. What bears on it is the bridge's
    0 bad reads through the live test;
  - the time-counted notes, drafted as "at 4.0 and 8.0 s in both probe
    runs" here and "every pause" in D-066, were 11 in each, the first
    three at 4.0 s, when recounted from the replay's output, and 6 in the
    hits, which the draft had left out.
- **The first negative-control copy failed at collection.**
  `arm_hardware` and `arm_teleop` were copied side by side with no `src/`,
  and `test_contact_detector.py` reads the live test's bytes from
  `src/arm_teleop/test/test_jetson_relay_framing.py` by its place in the
  workspace: `FileNotFoundError`, an error and not a catch. The unbroken
  copy, run first, said so. Laid out as the workspace (a `src/` and a
  `scripts` symlink), the unbroken copies passed (38 and 9) before any
  broken one ran.

### Joint 1's gap test off: false CONTACTs while it moves (2026-11-11)

The operator, after the first sessions with D-066 on the real arm:
"sometimes the system will say "collision detected" when no collision is
actually happening, the arm is just in motion".

**What the log says.** The 2026-11-11 morning session
(`~/.ros/log/2026-11-11-10-57-00-282145-orbitalreach-OptiPlex-5060-4970/launch.log`)
holds 39 CONTACTs from 10:57:49 to 11:09:39, and the 00:38 session one
more. Every one is joint 1 and every one says `over the gap limit`: gaps
2.02-3.08 deg, currents 0 (1 line), 1 (11), 2 (20) and 3 (7, and the 00:38
one). The bus watcher's, not the rest check's: the rest check's furthest
in that session was 2.54 deg (joint 4, 11:06:07), under its 3.

**Why, as far as the data goes.** Joint 1's limits, CONTACT 2.0 deg and HARD
4.0, were set on 2026-10-13 just over the normal drive's 1.67, with joint 1
at P 40 and D 64 (undo rows 13 and 14). On 2026-10-28 it went back to the
factory P 15 and D 20, and D-066 put D-036's limits back unchanged. In the
October recordings joint 1's gap is at most 1.67 deg even at its fastest
goal speeds (15-25 deg/s: p95 1.67, max 1.67, in the normal drive), and the
bridge's slew ceiling is 21 deg/s now, so speed alone does not explain
2-3 deg. A softer servo lagging further does, but **no bus recording on
factory gains exists**, so that is inferred, not measured.

**Changed:** joint 1 watches its current only, at both levels (`(5, None)`
and `(15, None)` in `contact_detector.py`). Replayed (`scripts/contact_replay.py`),
the four recordings give the same changes as before: the desk hit is
CONTACT at 70.17 s and HARD at 70.69 s, both on joint 1's current, and NONE
at 71.57; the normal drive, run B (soft) and the live test, none. Joint 1's
gap test never decided anything in them.

**What it costs:** a stall on joint 1 that does not draw more than 5 for
three readings. At the desk hit current led the gap by 0.35 s.

**Tests**, from `src/`, snap env stripped: `arm_hardware` 366 passed,
1 skipped, with its linters, including the new
`test_servo_1_lagging_with_no_current_is_not_contact`. Negative control:
with joint 1's old limits put back into the module the test is handed, it
fails.

**Not done:** built into `install/`; run on the arm. **Open:** the two HARD
stops at 11:09:25 (gap 4.31 deg, current 13, `gap`) and 11:09:42 (4.48,
current 16, `current+gap`): whether the arm touched anything. Under the new
limits the first reading is not HARD; whether the second's current was over
15 for three readings in a row the log cannot say, since it carries only the
deciding reading. Joint 2's D went from 64 to 8 on 2026-10-28 too, and its
gap limits were set at 64; it gave no CONTACT in this log. Joints 3 and 6
are on the gains they had in October. The rest check came within
0.46 deg of its 3 deg limit (joint 4, above) in ordinary driving; its
limits are still ESTIMATED.

**Lessons:**

- **A limit taken from how a servo moves belongs to its gains.** D-036's
  were measured on joint 1 at P 40 and brought back after it went to P 15,
  with nothing to say they had been. Anything set from motion is due for
  re-measurement when the gains change: a recording on the gains the arm
  runs, the 2026-10-13 normal drive's recipe, replayed.
- **A count from a pattern that also matched something else.** The first
  count of these CONTACTs was 41: `CONTACT - .*\(joint` matched the two
  `HARD CONTACT -` lines as well. Anchored on `\]: CONTACT - `, 39.
- **The bridge's own log line gave the cause.** Each CONTACT line names
  the joint, its current, its gap and the limit it passed (`over the gap
  limit`), so one grep of the launch log found it, and
  `scripts/contact_replay.py` on `~/arm_captures` showed in seconds what
  dropping the test would cost. What a line cannot give is the episode:
  it holds only the reading that decided, which is why the two 11:09
  HARDs stay open. The rest check logs its furthest every 5 s; the bus
  watcher has no such line, so how far joint 1 lags on factory gains is
  known only from the readings that tripped it.
- **Four more claims in the drafts, all caught on re-reading before the
  commit:** the code comment's "driven normally" (how the arm was driven
  nobody had said); the test docstring's softer servo as why joint 1
  lags, which this section calls inferred; "stays under 1.67 deg" over a
  table whose maximum is 1.67; and the rest check's furthest, drafted as
  1.49 deg until the 11:09 HOME and 2.10 after, from a grep cut with
  `| head -60` and one later `sed` window. Listed whole, it peaked at
  2.54 deg at 11:06:07.
- **The commit's guard stopped on someone else's staging.** The check
  that nothing was staged read 3 files, none of this session's, and
  nothing was committed; `git commit --only`, with the line counts
  checked in the same call, then committed this session's three alone.
  The message sent to the peer this session was writing to called them
  its files; they were a third session's, and that peer had staged
  nothing. The index does not say who staged a file.
- **The quoted-heredoc trap, once more** (CLAUDE.md, the edit-script
  traps): a check typed as `'### Joint 1\\'s gap test off'` in a quoted
  heredoc was a `SyntaxError`, and nothing was written.

### A HARD that never cleared (2026-11-11)

Found reading `~/imu_runs/run3` (`docs/flashlight.md` s12): the bridge's log
had a rest-check CONTACT at 23:37:32 (joint 2, 4.5 deg short) that the
recorder never received. `/arm/contact`, read latched after the recording,
still said HARD (joint 1, current 21) from the sideways push at 23:22:10. The log held
no `contact over` after it, through the recording's 110 s `drive` phase. The bridge
publishes the higher of its two watchers, so the rest check's CONTACT
changed nothing on the topic.

**Why:** the bus watcher lets a level go once every servo it has read has
been quiet for `CLEAR_POLLS` readings, and a servo that stops answering
never adds to its count. Joint 2 was unreadable from 22:42:25, a second
after that bridge started. Replayed in a few lines, joint 2 answering twice
and then silent, a HARD on joint 1 was still HARD after 50 quiet rounds of
joints 1, 3 and 6, joint 2's count frozen at 2. That joint 2 answered at
all before going silent, on the arm, is inferred: the log cannot say.

**Fixed:** a servo said to be unreadable is left out of the check. It costs
this: a push carried by a joint that then goes silent is let go when the
others are quiet, but that joint was already unseen by the bus, and the
rest check still reads it at rest.

**Tests**, from `src/`, snap env stripped: `arm_hardware` 367 passed,
1 skipped, with its linters, including the new
`test_a_servo_gone_unreadable_does_not_hold_a_level`. Negative control:
with the old condition put back into a copy of the module handed to the
test, it fails. **Not done:** built into `install/`; the running station
keeps its stuck HARD until it is restarted.

### Measured from where it usually rests (2026-11-11)

The user, with the stuck-HARD fix built: "the collision detection downward
still doesnt work... when it hits the gorund, i can see joints getting
forced to move to anglesthey were not commanded do", then "even when i run
the arm into something and release controls, it still doesnt register
collision".

- **The log**, the session from 23:55:26: no CONTACT; the rest check's
  furthest per 5 s, 2.11-2.28 deg, joint 2 each time; joint 2 unreadable
  on the bus from 23:55:31.
- **Why.** At rest joints 2, 3 and 4 hang below where they were sent,
  under the arm's weight. Over 97 rests with nothing touched, in the four
  IMU recordings (`~/imu_runs/run1`, `base1`, `run2`, `run3`,
  `docs/flashlight.md` s12), read minus sent: joint 2 -1.02 to -2.43 deg
  (median -1.85), joint 3 -0.19 to -1.58 (-1.04), joint 4 -1.23 to -2.19
  (-1.80). Resting pressed on a book, joint 2 read +0.91 to +4.53 deg
  above where it was sent, 9 rests: a press from below lifts the joint
  through its sag first, and the old test, the size of read minus sent
  over 3 deg, saw 3 of the 9.
- **Changed** (`contact_detector.REST_SAG_DEG`): each joint's gap is
  measured from where it usually rests, the medians of those 97 for all
  six joints; CONTACT over 2.0 deg, HARD over 6.0 as before. On each
  rest's first read, no ordinary rest was more than 1.49 deg off on any
  joint, and every press at least 2.76 on joint 2.
- **Replayed through `RestCheck`**, every read of every rest: the presses
  9 of 9 (7 CONTACT, 2 HARD); the old rule 3. One more rest fired: it
  began in `drive down` and ran 68 s into `push head`, where it fired on
  joint 4 (2.05-2.84 deg) with the head pressed by hand: a contact. None
  of the other 96. The first rest of each recording was left out: in three
  of the four the recorder started at rest, so there was no sent pose.
- **Tests**, from `src/`, snap env stripped: `arm_hardware` 368 passed,
  1 skipped, with its linters; the new `test_a_press_from_below_is_contact`
  (run3's held press at 23:38:35, +1.14 deg), and three tests rewritten to
  the new measure. Negative control: zero offsets and the old 3 deg put
  back into a copy of the module: the new test fails.
- **Limits.** Every rest measured had joint 2 sent between -18 and -89 deg,
  the arm leaning forward; leaning the other way, gravity turns joint 2
  the other way, not measured (a gravity model from the description's
  masses would cover it: the chain used here had none). The two hardest
  presses (6.31 and 6.38 deg from the usual rest) are HARD now, and teleop
  stops for them.

**Lesson: a threshold from zero ignored a baseline the code's own comment
named.** D-066's comment on `REST_LIMITS` said "joint 2 has been read 1.5
deg below where it was sent after a drive", and the limit was still the
size of the gap from zero. A push that lifts a joint against gravity has
to cancel that first. And a summary taken from each rest's first read
(1.49 deg at most) did not show what the replay of every read did; label
an event by when it fired, not by when its stretch began.

---

## 15. Replacing the arm: `scripts/new_arm_setup.py` (2026-12-01)

> **STATUS: FORWARD-LOOKING.** The script was written on the dev laptop and
> tested there against a fake arm (`src/arm_station/test/test_new_arm_setup.py`,
> 24 tests; nine breaks of a copy, each caught, the unbroken copy passing).
> **It has not been run against a real arm, old or new.** The first run should
> be `--check` on the old arm with the station closed: it changes nothing, and
> every line should pass. Then this banner gets that run's date.

The user, 2026-12-01: the arm's servos may wear out one day, and a new arm
would be bought and swapped in, by someone who may be inexperienced, with no
internet and only the trailer's network. So: one script on the station
computer that puts on a new arm what the station needs, and checks it. The
teachers' manual has the step by step ("Replace the arm", in Fix & maintain),
the cords ("The arm's cords") and the printed end ("The arm's printed end").

### What the station needs from an arm

A new myCobot 280 JN arrives with Elephant's image and nothing of ours. What
this arm had that a factory one does not:

| | Why the station needs it | Where it was recorded |
|---|---|---|
| the station's SSH key in `er`'s `authorized_keys` | every station program reaches the arm by ssh with `BatchMode=yes`, which never asks for a password | undo row 1 |
| `er` in `dialout` | the flashlight's board and the lidar's adapter are `/dev/ttyUSB*`, group `dialout` | undo row 21 |
| `192.168.50.2/24` on its wired port, in a saved manual profile | `MYCOBOT_HOST` in `ros.env`, and `arm_power`'s and Power Switches' defaults, name it; a factory arm takes what the router's DHCP gives | section 2, 2026-10-07: a group member's `laptop-direct` profile |
| `sudo -n shutdown -h now` | SHUT DOWN halts the Jetson before cutting its plug (D-024) | section 3: Elephant's image gives `er` passwordless sudo for everything |

And what Elephant's image provides, which the script checks but cannot
supply: `~/pymycobot/demo/Server_280.py` with `MycobotServer(host, port,
serial_num, baud)`, which `scripts/jetson_relay.py` imports (section 4);
`/usr/bin/python3` with pyserial; and the desktop's automatic login, whose
autostart unlocks `/dev/ttyTHS1` (section 13).

**On the station computer**, the arm's address keeps its old host key in
`~/.ssh/known_hosts`, and ssh then refuses the new arm outright (`Host key
verification failed`, under `BatchMode`). Every other computer that reaches
the arm by ssh (a laptop used for these notes, say) needs `ssh-keygen -R
192.168.50.2` and `ssh-copy-id er@192.168.50.2` by hand; the script fixes
only the computer it runs on.

### What the script does

Six steps, each item checked first and done only when missing, so a second
run after a failure picks up where the first stopped:

1. **This computer**: the station closed (`ps -C` on its programs' names), an
   SSH key (made with `ssh-keygen` if there is none), and an address on the
   arm's network (`192.168.50.220`, on the router's adapter since
   2026-11-30, `control-panel.md` s11).
2. **Find the arm.** If the station's key already opens an arm at
   `MYCOBOT_HOST`, that one, after a search of the same networks for a
   second arm: **an arm already set up plus another one stops the run**,
   because that is the old arm still connected, and moving the new one to
   its address would put two machines on it. Otherwise a search of every
   network on that interface no bigger than a /24 (the router's
   `192.168.0.0/24` and `192.168.50.0/24`): a host that answers ssh and
   has an NVIDIA MAC prefix (`00:04:4b`, `3c:6d:66`, `48:b0:2d`; this arm's
   is `3c:6d:66`), or answers VNC with an Ubuntu ssh banner (section 2's
   signals). `--address` skips the search.
3. **Log in** with `er`'s password, typed once (`getpass`; handed to ssh by
   an askpass helper, never logged), against a throwaway `known_hosts`.
   The station's key goes into `authorized_keys`, and a key login is tried
   before anything else.
4. **Set it up**: read its facts (one read-only bash script); `usermod -aG
   dialout er`; the sudoers line, only if `sudo -n -l shutdown -h now`
   fails, checked with `visudo -cf` before it is installed; then the
   address. The address change cuts the ssh session that asks for it, so
   it runs detached on the arm (`setsid nohup`, two seconds later), as
   `nmcli connection add type ethernet ifname <the wired device> con-name
   laptop-direct ipv4.method manual ipv4.addresses 192.168.50.2/24
   ipv6.method disabled connection.autoconnect yes
   connection.autoconnect-priority 100`, then `nmcli connection up`. The
   script then logs in at `192.168.50.2` with the host keys it read in the
   facts pinned, so the machine that answers there is proved to be the one
   it set up. Then the station's `known_hosts` (the path `ssh -G` gives)
   loses the address's old key (`ssh-keygen -R`) and gets the new ones.
   The priority 100 is the one difference from the old arm's profile: so
   that any saved profile on a new image loses to it at boot.
5. **Restart**, asked first: `shutdown -r now`, wait for ssh to go and come
   back, and require `/proc/uptime` shorter than the time since the
   command. This is the only proof the address survives a boot.
6. **Check**, read only: the relay's file and its constructor's arguments
   (imported with `python3 -B`, so no `.pyc` is left); the motor port ready
   (`nvgetty` finished and the port readable and writable, section 13,
   waiting up to 180 s); then a short Python 3.8 script straight down
   `/dev/ttyTHS1`, as `mycobot_probe.py` does on the arm, calling only
   `is_power_on`, `get_system_version`, `get_atom_version`,
   `get_error_information`, `get_angles` and `get_servo_voltages`. The
   versions are compared with this arm's (Ubuntu 20.04.6, Python 3.8.10,
   pyserial 3.4, pymycobot 4.0.4b5, firmware 7.3); a difference is a
   warning to tell the team, not a failure. Then the USB things: each
   `host: jetson` camera in `cameras.yaml` at its port path, with any
   camera found elsewhere named by its `by-id` product name and port; the
   flashlight's board as `flashlight.toml` names it; the lidar's CP2102N.

Every run writes a log to `~/.local/share/arm_station/new_arm_setup/`.
Exit 0 ready, 1 problems found, 2 stopped before the end.

**Nothing is commanded to move**: `test_the_motor_check_only_reads` holds
the motor script to getters, reached by name.

### What the script cannot carry over

These were measured on this arm, and a new one's servos may differ:

- **Zero positions.** Saved HOME and rest poses (`rest_poses.yaml`, the
  operator's saved HOMEs) and every PARK pose are joint angles. A new arm,
  calibrated at Elephant's factory, should put the same angles close to the
  same place; how close is not known. **Watch the first GO HOME and PARK
  with a hand near STOP**, and look at the plate against the arm and the
  table in PARK (`arm-end.md` s4 already finds it close).
- **The bridge's lead and dead-zone sizes** (section 12) and **joint 1's gap
  limits** (D-066), sized from this arm's servos at their factory gains.
- **The flexible gripper's calibration** (undo row 18) is in the gripper's
  own servo and moves with the gripper. A new gripper needs its own.

### Not known yet

- Whether a new arm from Elephant ships the same image. The tables in
  section 1 list three; a newer `pymycobot` or `Server_280.py` may change
  what `jetson_relay.py`'s replacement `read()` relies on. The script says
  which versions differ.
- Elephant's default password for `er` is not recorded in these notes.
- Which of the arm's USB sockets the strip goes into: the cameras' port
  paths say `usb-0:2.3`, the onboard hub's port 3, and which socket on the
  base that is was never written down. The script's camera lines are the
  test: move the strip until both cameras are found.
- **Noticed, not checked:** `jetson_relay.py` is started as `python3 -`,
  without `-B`, and imports `Server_280` from `~/pymycobot/demo`, so Python
  may have written `~/pymycobot/demo/__pycache__/Server_280.cpython-38.pyc`
  on the arm the first time, unless the directory was not writable or one
  was there already. Not looked at on the arm.
