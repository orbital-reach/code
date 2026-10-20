# myCobot teleop: why it lags, jerks and freezes

> **STATUS: EMPIRICAL, IN PROGRESS.** A running lab notebook, not a polished
> write-up. Every entry is dated and says what was tried, what was measured,
> and what it means. Dead ends stay in, marked as such - a hypothesis that was
> tested and failed is information the next session should not have to
> re-derive. Conclusions go in `docs/mycobot-hardware.md` once they are earned.

## The complaint, in the operator's words

On 2026-10-01, after the fixes in commits `c096ea6`, `20a503e` and `a9364e0`
were in place:

> "the arm teleop is still super laggy and still kinda freezes"

Earlier the same day: "very jerky", "a massive delay between my control input
and the arm moving", "super jerky".

The operator's instruction for this investigation, also worth keeping: RViz is
a good representation of the arm, so command the arm and measure how long RViz
takes to react; read Elephant's own code on the Jetson, because theirs likely
works; test, think, test again; never go near a limit; and remember the arm may
keep moving after a command stream stops, to catch up.

## What had already been tried before this notebook

All on 2026-10-01, all in `docs/mycobot-hardware.md` sections 6, 9 and 10:

| Change | Commit | What it fixed | What it did not |
|---|---|---|---|
| Slew limiter in the bridge, 21 deg/s | `82ef78b` | startup lunge became a ramp | lag, jerk |
| URDF `joint_velocity` 1.0 -> 0.37 rad/s | `c096ea6` | teleop no longer outran the arm, so no runtime latch | lag |
| Teleop speed scales x0.37 | `c096ea6` | halving jumps in the IK bisection | lag |
| Divergence guard made startup-only | `c096ea6` | the freeze a second into teleop | |
| Reads throttled to 2 Hz while writing | `20a503e` | writes 2-8 Hz -> 22 Hz on a J1 sweep | operator still reports lag |
| Command interface unseeded (NaN) | `a9364e0` | controller holding the URDF home at activation | |

**Note the weak spot in that table.** Every fix was validated by a counter or a
test, not by the operator's experience - and the operator's experience has not
improved enough. The counters may be measuring the wrong thing.

## Log

### 2026-10-01 - state at the start

- Station side: nothing running.
- Jetson: the relay started by an earlier session is still alive as an orphan,
  PID 8983, parent PID 1, up 2 h 38 min. It outlived its SSH session, which
  was killed by the tool's two-hour limit - see the reversibility note in
  `docs/mycobot-hardware.md`.
- It held a dead connection from the operator's last teleop session in
  CLOSE-WAIT with **586 bytes unread**. The relay is single threaded, so this
  looked like a candidate for "freezes".
- **Tested: it is not wedged.** A fresh client connected and read
  `get_angles` five times at 36, 24, 22, 19, 19 ms. Connecting made the relay
  drain the leftover bytes and close the dead socket. Arm pose then:
  `[-14.94, 15.29, -88.94, 11.51, 2.72, -6.06]`.
- **Unexplained: the connect itself took 1501 ms.** That is
  `MyCobot280Socket.__init__`, a one-time cost, but worth knowing.
  **Explained** in the next entry: a literal `time.sleep(1.5)` in that
  constructor.

### 2026-10-01 - the vendor relay and pymycobot's socket client, read in full

Earlier sessions read `Server_280.py` only for its serial defaults. Read
properly, two things in the vendor code bear directly on lag:

**The relay waits for a reply after EVERY command.** Its loop is:

```python
self.write(command)
# if command[3] in has_return:     <- commented out in the vendor's file
res = self.read(command)
conn.sendall(res)
```

`read()` pulls single bytes off the serial port at a 0.1 s timeout until a
whole frame arrives or `wait_time = 0.5` s expires. It discards any frame that
equals the command it just sent, so the serial line evidently echoes. One
thread, so nothing else is served while it waits. And `conn.recv(1024)` will
happily return several queued commands as one blob, which `read()` then
answers once.

**pymycobot's socket client retries by RE-SENDING.** `MyCobot280Socket._res`
(pymycobot 4.0.7): write, then `read()`, which for sockets is a single
unframed `sock.recv(1024)` with a **0.3 s** timeout. If the result is shorter
than 4 bytes, or byte 3 is not the expected opcode, it writes the command again
- up to three times, then returns -1. **`send_angles` defaults to
`_async=False, has_reply=True`**, so it goes through that loop too.

The constructor's 1.5 s is a literal `time.sleep(1.5)  # use to 280 AR`.

### 2026-10-01 - per-call timing through the relay, sending the arm its own pose

Sent `send_angles(current_pose, 20)` six times, each followed by `get_angles`.
Nothing should have moved.

```
send_angles   16.0 ms -> 1   |  get_angles   21.1 ms
send_angles   13.3 ms -> 1   |  get_angles   14.8 ms
send_angles   15.2 ms -> 1   |  get_angles   13.7 ms   J4 11.51 -> 11.42
send_angles   11.1 ms -> 1   |  get_angles   58.2 ms   J4 -> 11.25
send_angles   16.5 ms -> 1   |  get_angles   20.9 ms   J4 -> 10.89
send_angles   16.4 ms -> 1   |  get_angles  548.5 ms   J4 -> 10.63, J2 15.29 -> 15.2
```

- **The arm DOES acknowledge `send_angles`, in 11-16 ms.** The feared
  no-reply path - a 0.5 s relay wait and three client re-sends per command -
  is ruled out. Dead end, recorded so nobody re-derives it.
- **Re-sending the CURRENT pose made joint4 drift 0.9 degrees in six
  commands.** Each `send_angles` appears to re-engage the servos, and joint4,
  loaded at this pose, gives a little each time. The bridge sends all six
  joints on every write, so during teleop joint4 is re-targeted 22 times a
  second even when only joint1 is being driven. A candidate cause of drift and
  of "the arm does things I did not ask for".
- **One `get_angles` took 548 ms, once the arm was moving.** That is the
  relay's 0.5 s `wait_time` plus a client retry: the board did not answer one
  read within half a second, the relay gave up and sent nothing, the client's
  0.3 s timeout fired, and it re-sent.
- **`get_fresh_mode()` read 1.** The bridge was stopped with SIGTERM, which
  skips the `finally` that restores it. A reversibility leak in the bridge -
  to fix.

**The crux now:** is "reads are slow while the arm moves" the BOARD, or the
relay plus the client's retries? Only a test with no relay in the path can
separate them.

### 2026-10-01 - direct serial on the Jetson, no relay: the board itself

Stopped the orphaned relay (PID 8983, ours) to free `/dev/ttyTHS1`, and piped
`scripts/mycobot_serial_timing.py` into the Jetson over SSH - nothing written
there. Joint1 +10 degrees at speed 20 and back.

```
fresh_mode 1   start [-14.94, 15.2, -88.94, 10.63, 2.72, -6.06]
IDLE get_angles     n=195  min 7.7  p50  9.8  p90 13.3  max  17.2 ms  (97.2 Hz)
send_angles over serial: 8.4 ms -> 1
MOVING get_angles   n=205  min 7.6  p50  8.8  p90 11.7  max 600.7 ms
   joint1 trail: -5.97 at the FIRST successful read, and every read after
returning: send_angles 6.7 ms -> 1
RETURN get_angles   n=248  min 7.6  p50  9.7  p90 12.1  max  56.5 ms  (99.0 Hz)
end pose [-13.97, 15.2, -88.94, 9.75, 2.72, -6.06]
```

- **Over serial, idle reads are ~10 ms at 97 Hz and `send_angles` is acked in
  ~8 ms.** The link to the board is fast.
- **Outbound: one read took ~600 ms and the entire move happened inside it** -
  the first value returned was already the end position, -5.97 against a
  -4.94 target, i.e. the usual ~1 degree undershoot. So the board itself can
  sit on a `get_angles` while it executes a move. **Slow reads during motion
  are, at least partly, the BOARD - not only the relay.**
- **Return: no such block.** Max 56.5 ms, ~99 Hz throughout. So "reads block
  while moving" is not the whole story either. One difference: the outbound
  move followed 8 s of idle; the return followed 0.5 s. Unproven.
- joint4 sagged again, 10.63 -> 9.75, during a move of joint1 alone - the
  all-six-joints re-target effect, now seen over serial too.

Next: repeat with full per-read traces, several moves, and different idle
gaps before each, so one sample per direction stops being the evidence.

### 2026-10-01 - THE RESULT: streaming writes is flawless, mixing in reads is not

`scripts/mycobot_stream_timing.py`, direct serial on the Jetson, joint1 only.

**Part 2 - streams shaped like the bridge** (joint1 +10 deg over 1.2 s, 25 Hz
ticks, so about 8 deg/s - a realistic teleop speed):

| Stream | commands/s achieved | send_angles | get_angles | late ticks |
|---|---|---|---|---|
| writes only, NO reads | **25.6** | p50 9.3, max **10.8 ms** | - | **0 of 31** |
| a read every 5th tick | **4.9** | p90 **557 ms** | ~60 ms | 8 of 9, worst 966 ms |
| a read every tick | **2.4** | ~4 ms | p50 **544 ms** | 3 of 4, worst 1529 ms |

**This is the answer to "laggy and kinda freezes".** Streaming `send_angles`
on its own runs at the full rate with every command back in ~9 ms and the arm
settling within its usual 1 degree. The moment `get_angles` is mixed in while
the arm moves, things stall for ~550 ms - pymycobot's 0.5 s serial read
timeout firing. Note the middle row: it is the `send_angles` AFTER a read that
stalls, not the read, which suggests a reply lost or desynchronised rather
than a slow board.

The bridge as committed in `20a503e` still reads at 2 Hz while driving. Each of
those reads has roughly even odds of freezing the command stream for half a
second. That is what the operator is feeling.

**It is also exactly what Elephant does.** `slider_control.py` streams
`send_angles` at speed 25 and never reads back. Their code worked because of
the thing ours did not do.

**Part 1 - discrete 8 degree moves after idle gaps:**

```
gap 8.0s  +8  first read  56.7 ms | worst  56.7 | moved 0.19s | within 1.5 deg 0.43s
gap 0.3s  ret first read  20.1 ms | worst 583.1 |              | within 1.5 deg 0.61s
gap 1.0s  +8  first read  62.3 ms | worst  62.3 | moved 0.07s | within 1.5 deg 0.38s
gap 3.0s  ret first read  16.2 ms | worst  16.6 |              | within 1.5 deg 0.39s
gap 0.3s  +8  first read 540.6 ms | worst 540.6 | moved 0.55s | within 1.5 deg 0.55s
gap 8.0s  ret first read  21.1 ms | worst 579.0 |              | within 1.5 deg 0.61s
```

- **DEAD END: the idle gap does not predict the stall.** 3 of 6 moves stalled
  540-583 ms, and an 8 s gap appears on both sides. It looks like roughly a
  coin flip per read issued while the arm moves.
- Unstalled moves reach within 1.5 deg of an 8 deg target in 0.38-0.43 s,
  about 20 deg/s, matching the speed-20 measurement.
- joint4 sagged again, 9.75 -> 8.87, during joint1-only motion.

**What this implies for the bridge**: do not read while commanding. Stream
writes; read only once the arm has been still for a while.

### 2026-10-01 - the same streams THROUGH THE RELAY, the path the bridge uses

Relay started with `timeout 900` on the Jetson so it cannot outlive the test,
then `scripts/mycobot_stream_timing.py --host 192.168.0.184 --skip-discrete`
from the station.

| Stream through the relay | commands/s | send_angles | get_angles | late ticks |
|---|---|---|---|---|
| writes only | **25.3** | p50 25.1, max **30.7 ms** | - | **0 of 31** |
| read every 5th tick | 18.8 | ~24 ms | max **557.7 ms** | 18 of 23 |
| read every tick | 4.9 | ~13 ms | p90 **553.6 ms** | 6 of 7, worst 1134 ms |

- **Write-only through the relay is clean.** ~25 ms a command - the relay and
  network add ~16 ms to the 9 ms serial cost - and still inside a 40 ms tick.
- **Reads during motion stall ~550 ms through the relay exactly as over
  serial.** So the relay is not the cause, and it can stay: the fix belongs in
  the bridge.
- joint4 sagged another 0.9 deg, 8.87 -> 7.99, during joint1 motion.

### 2026-10-01 - decision: the bridge stops reading while it commands

The 2 Hz read throttle in `20a503e` was the right direction and the wrong
amount. Any read issued while the arm moves risks a ~550 ms freeze, so the
number to aim for is zero, not two. The redesign:

1. **No reads at all from the first write until the arm has had time to
   settle** after the last one. Unstalled 8 degree moves land within 1.5 deg in
   0.38-0.61 s, so the settle window starts at 0.6 s.
2. **While commanding, publish what was SENT as state**, so RViz and the
   controller still see the arm move. Once settled, reads resume and the
   measured pose replaces it. The jump is the arm's usual ~1 degree undershoot.
   The RViz-against-the-arm check for joint3 to joint5 still works, at rest.
   A real convention error would show as a large snap the moment motion stops.
3. **Restore refresh mode on SIGTERM too**, not just on Ctrl-C. Found leaking
   above.

### 2026-10-01 - write-only bridge, first end-to-end measurement of a held key

Bridge rebuilt with no reads while commanding (patch below, not yet
committed), full teleop stack up with `keyboard:=false`, and
`scripts/teleop_latency.py` standing in for the keyboard: +y held for 1.0 s.

**Startup verified the homing fix on the arm, properly this time.** The arm
stood 7-13 degrees from the URDF home on every joint. The bridge's 15 degree
guard cannot tell here (every gap is under 15), but the write counter can:
had the controller held the URDF home, the bridge would have had to move
there. It read `write 0.0 Hz` after activation - the controller held the arm's
real pose.

```
stage            first change   last change   msgs   moved by (deg)
trajectory            44 ms         +3 ms     50   +8.3 +5.8 -3.7 -2.0 -3.4 +7.6
commands              64 ms       +212 ms    331   +8.4 +5.9 -3.8 -2.0 -3.4 +7.6
joint_states          84 ms      +1682 ms   1387   +7.7 +5.3 -3.8 -2.9 -2.8 +7.0
measured            2677 ms      +1676 ms    171   +7.7 +5.3 -3.8 -2.9 -2.8 +7.0
```

- **Key to RViz is 84 ms.** cartesian_teleop 44 ms, controller and plugin
  64 ms. The ROS side is NOT the lag.
- **After release, RViz kept moving for 1.7 s.** The controller stopped
  changing its command 212 ms after release; the bridge was over a second
  behind its own input. This is the "laggy", and the "keeps moving to catch
  up" the operator warned about.
- **The bridge wrote only 12 times across the whole motion** - about 2 s, so
  ~6 commands/s against 25 asked. The write-only stream test managed 25 Hz
  through the same relay. The difference: that test moved joint1 alone, and a
  Cartesian move turns all six joints.
- Next: a timestamped trace inside the bridge, to see where its time goes.

### 2026-10-01 - the trace: the write-only bridge is clean, and I misread run 1

Added an optional CSV trace to the bridge (`trace_file` parameter, or the
`MYCOBOT_TRACE_FILE` environment variable) - one row per command received,
write attempted and read attempted, with monotonic timestamps and durations.
Then held -y for 1.0 s.

```
stage            first change   last change   moved by (deg)
trajectory            23 ms         +3 ms     -8.9 -6.6 +3.9 +1.0 +3.8 -8.2
commands              20 ms        +60 ms     -8.5 -6.2 +3.9 +1.6 +3.4 -7.8
joint_states          80 ms       +780 ms     -7.6 -5.6 +2.8 +1.1 +2.9 -6.8
measured            1773 ms       +772 ms     -7.6 -5.6 +2.8 +1.1 +2.9 -6.8
```

From the trace, every sent write:

```
t=   0 ms send  7.6 ms  j1 sent  -4.047 target  -4.047  next in 40 ms
t=  40 ms send 25.3 ms  j1 sent  -4.402 target  -4.402  next in 40 ms
...                     (every row: sent == target, next in 40 ms)
t=1000 ms send 24.0 ms  j1 sent -12.574 target -12.574
26 sent writes; commands received at 103 Hz; 25 reads skipped while driving
```

- **The bridge is clean once it stops reading.** 26 writes exactly 40 ms
  apart, each 7.6-30.5 ms, the sent pose equal to the target on every row - no
  lag inside the bridge, the slew limiter never binding - and the last write
  exactly when the key came up.
- **CORRECTION to the previous entry: "12 writes, about 6 a second" was my
  misreading.** `sent_published` in the report is a running total that never
  resets, while `write Hz` is per five-second window. The motion straddled a
  report boundary and I compared one window's partial count against the
  whole motion. The trace is what caught it. The lesson is the one this
  investigation exists for: a counter is not a timeline.
- **"+780 ms after release" in joint_states is NOT the arm still moving.** It
  is the 0.6 s settle window followed by RViz snapping from the commanded pose
  to the measured one, which differs by the arm's usual ~0.9 degree undershoot
  (joint1 commanded -8.5, measured -7.6).
- **What is left of "lag" is physical, and small.** Key to command out of
  the bridge is ~20-80 ms of ROS plus ~25 ms of relay; the arm's own dead time
  was measured at 19-78 ms, median 44. So roughly 90-150 ms key to motion,
  and the arm stops within about its dead time of release - not the seconds
  the operator was seeing.
- The operator's last test was on the 2 Hz-reads bridge. They have not yet
  tried this one.

### 2026-10-01 - realistic press sequence: no stalls anywhere

Held +y 0.8 s, paused 0.3 s, -y 0.8 s, paused 1.0 s, +x 0.5 s, paused 0.3 s,
-x 0.5 s, with the trace on.

```
sent writes 71; send_angles p50 26.4 max 33.8 ms
gaps between writes: 40 ms x 67; anything else: [280, 1000, 280]   <- the pauses
reads: none during motion; in the 1.0 s pause, reads resumed after the 0.6 s
       settle at 17-30 ms; after the sequence, the same
reads slower than 100 ms anywhere: 0
```

**This is the lag and the freezes, fixed at their cause, under the conditions
the operator actually drives in.** Short pauses (0.3 s) never let a read in;
the longer one let reads resume only once the arm had settled, and none
stalled.

**Still open, and only the operator can judge:**

- **Jerk.** Not measurable without reads during motion, which is the thing
  that cannot be done. The old jerk was dominated by half-second freezes,
  now gone. A smaller effect may remain: at speed 20 the servo covers a 0.34
  degree step in about 16 ms of a 40 ms tick, then waits - a 25 Hz
  micro-stutter. If it is felt, the lever is a send speed matched to the
  commanded rate, or a lower tick rate.
- **Slowness.** Teleop is capped at 60% of speed 20's measured ~21 deg/s,
  about 12.7 deg/s. Going faster properly means measuring a higher speed
  setting. Note that the speed table attempted earlier read the arm DURING
  motion to time it - so its non-monotonic, discarded results are very
  likely this same read-stall effect, not the arm.

### 2026-10-01 - cleanup, and the pkill trap a sixth time

Stopped the test stack, set `fresh_mode` back to the factory 0 (it had been
stuck at 1 since the SIGTERM leak), and confirmed the arm healthy at
`[-11.86, 14.32, -88.94, 5.97, 2.9, -5.97]`, error 0, all servos enabled.

Then stopping the time-limited relay on the Jetson killed my own SSH shell:
`pgrep -f "timeout 1800 /usr/bin/python3"` matched the remote `bash -c` whose
command line contained that exact string. The relay did die first - no
listener on 9000 afterwards, serial port free, nothing of ours running - so
the arm is back in its out-of-box state. But it is the self-matching trap from
CLAUDE.md, now hit six times, and this time with no bracket in the pattern at
all. The only reliable rule: get PIDs in one command, kill them in another
that contains no target names.

### 2026-10-01 - leftover teleop nodes blocked the operator's launch

The operator's first `scripts/run_robot.sh` after the fix refused to start:
two `cartesian_teleop` processes were already running - leftovers from my two
test stacks, ~10 and ~6 minutes old.

**Cause: a typo in a self-excluding kill pattern.** My cleanup used
`pgrep -f 'lib/arm_teleop/cartesian_telep[o]'`, which spells "tele-PO" - the
real word is "tele-OP". The bracket landed on the wrong letter and transposed
two characters, so the pattern **matched nothing**, the loop killed nothing,
and nothing complained. My check afterwards counted only the controller
manager and the bridge, so it could not see the miss.

They were not stubborn: `scripts/kill_sim.sh` stopped both with its first
SIGTERM. They simply never received one.

**The lesson is the silent failure, not the typo.** The bracket trick prevents
one failure (matching your own shell) by adding the risk of another (matching
nothing at all), and both are silent. Count matches BEFORE killing - zero when
you expected some means the pattern is wrong - and verify by process class
afterwards, not by a subset. Or use `scripts/kill_sim.sh`, which already
does both.

### 2026-10-01 - after the fix: "way more responsive", but still jerky

The operator, on the write-only bridge: *"that looks a lot better. input is way
more responsive. im still concerned about the jerkiness as it moves through its
motion, but is that just the nature of trying to do velocity control on servos
that only take position inputs?"*

**Lag and freezes are confirmed fixed by the person who reported them.** The
remaining complaint is judder THROUGHOUT a motion, not at its start or end.

**The working explanation.** Not the servos - the way we drive them. Teleop
emulates velocity control with a stream of `send_angles(target, speed 20)`, and
this firmware treats each as a fresh little move: speed up, travel, slow down,
stop. A 0.34 degree step at speed 20 (~21 deg/s) takes ~16 ms of a 40 ms tick,
then the arm waits for the next - a stop-start 25 times a second. At the tool,
~25 cm out, that is roughly 1.5 mm per stutter.

**The firmware has real velocity control**: `jog_angle(joint, dir, speed)` and
`jog_coord(axis, dir, speed)`, "keep moving until told to stop". Elephant never
calls them. Not tried yet, deliberately: pymycobot's 280 class has no
`jog_stop()`, only a raw `JOG_STOP` opcode and a generic `stop()`. A jog whose
stop is lost runs to the firmware limit, and the operator's rule is never near
a limit. It needs its stop proven first.

**The experiment instead**, `scripts/mycobot_smoothness.py`, bounded commands
only so nothing can run away. Joint 1, the same 10 degrees three ways:

- A: 30 small steps at speed 20 - what teleop sends now
- B: ONE command to the same target at a gentle speed
- C: 30 small steps at a slower speed

B smooth and A not would confirm re-planning per step as the cause. C
smoother than A would mean matching the speed fixes it without changing the
architecture. It needs the operator's eyes - this cannot be measured without
reading during motion.

### 2026-10-01 - "I thought I turned off the relay"

The operator stopped their relay with Ctrl-C and asked me to make sure it was
off. It was not: PID 15865, parent PID 1, up 12.5 minutes, still listening on
9000. **Ctrl-C ends the station's `ssh`; it does not stop the relay.** The
vendor server is blocked in `accept()`, never writes to its closed stdout, and
is silently re-parented to init. My own relays had orphaned twice earlier the
same way; I noted it and did not fix it, and it caught the operator.

Killed by PID (from `ss -tlnp`, never a pattern). Fixed in
`scripts/jetson_relay.py`: a watchdog thread notes the relay's parent at
start and `os._exit`s within 0.5 s of it changing - `os._exit` because the main
thread is inside the vendor's blocking `accept()` and would never see a raised
exception. `--stay` opts out.

**Verified on the arm, after one wrong test.** My first attempt sent SIGINT
to a backgrounded `ssh`, which ignores SIGINT by POSIX rule when job control
is off - so it proved nothing about Ctrl-C. Ending the station's `ssh` with
SIGTERM instead: nothing listening on 9000 two seconds later, no orphan,
serial port free.

### 2026-10-01 - "it's no longer responding to my key presses": the bridge crashed at startup

Both of the operator's launches (14:41 and 14:43) had the bridge die in its
constructor, right after connecting:

```
File "mycobot_bridge.py", line 293, in __init__
    self.sent_deg = list(measured)
TypeError: 'NoneType' object is not iterable
```

Everything else stayed up - teleop, controllers, RViz - so keys looked live,
but nothing could reach the arm. **The bug:** startup does `verify_readable()`
(up to 5 tries), then `read_limits()` (12 reads), then ONE more `read_pose()`
to seed itself, unguarded. That read returned None and killed the node.
`verify_readable` proved the arm CAN answer; the code assumed the next read
would.

**A worse latent bug next to it:** `read_limits()` does
`float(self.arm.get_joint_min_angle(j))` with no check, and pymycobot returns
**-1 on failure**. One failed read on joint1's minimum becomes a limit of +4
deg (-1 plus the 5 deg margin), and the bridge then silently refuses to move
joint1 below +4 - indistinguishable from "not responding", with no error
anywhere. Not observed yet; found by reading the code.

**Reproduced:** replaying the bridge's exact startup reads 10 times through the
relay - 4 of 10 seed reads failed, i.e. **a ~40% chance per launch of the
crash the operator hit.** `get_angles` returned -1 thirteen times;
`get_joint_min/max_angle` was fine 120 of 120.

**Raw bytes** (`fe fe 02 20 fa` sent straight to the relay socket, no
pymycobot): each `get_angles` either gets a clean 17-byte reply in ~25 ms or
**nothing at all for 0.6 s**, about 1 in 2 - **with the arm idle**. No stale
data, no wrong opcodes: after a miss the next request gets a fresh, correct
reply. The board simply does not answer roughly half of them.
**WRONG - see "the board answers every read", below.** These bytes went to the
relay's socket, so they still passed through the relay's parser, which was the
thing losing the replies. Raw means the wire, and this was not it.

**That contradicts this morning**, when idle reads were 100% reliable (5/5
through the relay, 195/195 over serial). Two things changed:

1. **refresh mode** - every reliable run was at mode 1; it was reset to 0
   before the operator's session. **TESTED, FALSIFIED:** 10/20, 10/20, 10/20,
   13/20 answered at modes 0, 1, 0, 1. Not the cause.
2. **the pose** - the operator left joint4 folded to 122.34 deg, 28 deg from its
   stop, at `[6.5, -39.9, -79.1, 122.34, -2.63, 40.25]`. A servo holding
   against gravity there may keep the board "busy", the way a moving arm does.
   **UNTESTED** - the next experiment: move joint4 to a relaxed angle under
   power and repeat the raw test. **Answered without moving anything**, in
   "the board answers every read" below: the pose matters through a checksum
   byte the servos report, not through load.

### 2026-10-01 - re-testing the startup fix: the bridge could not be stopped

The startup fix above passed its unit tests, so I launched the bridge ten times
against the arm to count clean starts. **1 started, 2 refused, 7 tracebacks.**
None of it was the fix. It was my harness, and behind the harness a real bug.

- **Launch 1 started cleanly and never stopped.** The harness signalled the PID
  of `ros2 run`, which is only a wrapper: it installs no signal handler and
  relies on the child receiving the same signal ("the subprocess will also
  receive the signal", `ros2run/api/__init__.py`). That is true of Ctrl-C in a
  terminal, which signals the whole process group, and false of a `kill` aimed
  at one PID. The wrapper died, the node was reparented to `systemd --user`,
  and it stayed connected to the single-client relay.
- **Launches 2 and 3** were let into the relay's queue and never served. They
  refused with the new message, naming SOMETHING ELSE IS ALREADY CONNECTED
  first. Correct.
- **Launches 4 to 10 were not crashes.** With the queue full, pymycobot's
  `connect()` hung; the tracebacks were the harness's SIGTERM arriving as a
  `KeyboardInterrupt` inside `sock.connect`.

**Then SIGTERM sent to the orphan's own PID did nothing**: still running and
logging 15 s later. The handler added in `bc71418` raised `KeyboardInterrupt`,
and pymycobot 4.0.7's socket read (`pymycobot/common.py` line 1298) is:

```python
try:
    self.sock.settimeout(wait_time)
    data = self.sock.recv(1024)
    ...
except:
    data = b""
```

A bare `except:` catches `KeyboardInterrupt`. The orphan was managing about one
read a second of the 15 it asked for, roughly half of them failing, and a
failing read waits inside that `try` - so nearly every signal landed there,
became a failed read, and the node carried on. **SIGINT did get it out, by a
side door:** rclpy's own SIGINT handler had shut the context down, so the next
`publish()` failed outside pymycobot. The `finally` ran and put refresh mode
back to 0, but the exit was a traceback and exit code 1, which a launch log
shows as a crash:

```
rclpy._rclpy_pybind11.RCLError: Failed to publish: publisher's context is invalid, at ./src/rcl/publisher.c:423
```

**Fixed in `c667965`.** SIGINT and SIGTERM now only set a flag, with rclpy's
own handlers switched off; `main()` spins one callback at a time and checks the
flag between them, so the `finally` that restores refresh mode always runs. The
startup loops check it too. And `connect()` is bounded at 5 s: pymycobot
connects with no timeout, so a relay with a full queue made the attempt hang
(ESTIMATED 127 s from this host's `tcp_syn_retries=6`, not timed) rather than
be refused. It is now an exit naming the likely cause.

**The tests reproduce the failure without the arm**, which is what makes them
worth having. A real bridge process, whose fake arm waits 0.3 s inside a bare
`except:` on every read, is sent each signal. Against the OLD code SIGTERM was
ignored for the test's full 5 s, and SIGINT exited with the same `RCLError` as
on the arm. A loopback socket with the relay's backlog and a full queue
reproduces the connect hang: the old `connect()` was still hung when killed at
25 s, and the new one exits at its timeout. 84 pass, 1 skipped.

**Verified on the arm**: ten sequential launches, each preceded by a check that
the relay had no client, each stopped by SIGTERM to the node's own PID after
3 s of reading. Reads only - nothing published commands, so nothing moved.

```
run  started in  stopped after SIGTERM  exit  refresh mode put back  relay clients after
  1  3.09 s      0.42 s                 0     yes                    0
  2  4.21 s      0.21 s                 0     yes                    0
  3  2.59 s      1.16 s                 0     yes                    0
  4  3.13 s      0.21 s                 0     yes                    0
  5  3.21 s      1.36 s                 0     yes                    0
  6  3.14 s      1.05 s                 0     yes                    0
  7  2.59 s      1.26 s                 0     yes                    0
  8  3.11 s      0.42 s                 0     yes                    0
  9  2.60 s      0.83 s                 0     yes                    0
 10  2.58 s      0.42 s                 0     yes                    0
```

No warnings and no limit fallbacks in any of the ten logs. "Started in"
includes pymycobot's fixed 1.5 s and the bridge's own 0.5 s.

**One more silent failure on the way, in my own shell.** A kill guard that
checked `/proc/<pid>/cmdline` with `grep -q` refused to send, because the Bash
tool's `grep` is ugrep and never matches input containing a NUL byte. It failed
safe, but it would have failed safe forever. Written up in
`docs/station-gui-testing.md` section 4.

### 2026-10-01 - the board does not ignore half its reads: it ignores two commands

Every command the relay logged today, each paired with the reply it got. There
were two relay sessions, so there are two independent samples:

```
                      this afternoon's relay        the reproduction relay
get_angles            1095 of 2123 unanswered 52%   72 of 139 unanswered 52%
set_fresh_mode(1)       22 of 32   unanswered 69%    6 of 6   unanswered 100%
get_joint_min_angle      0 of 66                     0 of 66
get_joint_max_angle      0 of 66                     0 of 66
get_fresh_mode           0 of 11                     0 of 11
set_fresh_mode(0)        0 of 12                     0 of 3
```

**So "about half" was never the board being busy, and probably not the pose.**
(**Overtaken** in the next entry: the pose does matter, but through one
checksum byte, not through how hard the servos work.)
Other commands on the same link, in the same seconds, are answered every time;
two particular commands are not. In the ten-launch run above,
`set_fresh_mode(1)` went unanswered on its first two tries in 9 of 10 launches,
and on all three in the other, while `set_fresh_mode(0)` was answered first
time in all ten. That is a pattern, not noise.

**A candidate that fits `set_fresh_mode` - UNTESTED when written,
CONFIRMED in the next entry.** The relay's `read()`
discards any frame equal to the command it just sent, because the serial line
echoes (entry above, "read in full"). The board acknowledges `set_fresh_mode`
with `fe fe 03 16 01 fa` - that is exactly what `set_fresh_mode(0)` got back in
the log. For `set_fresh_mode(1)` that acknowledgement is byte for byte the
command itself, so the relay would throw the real answer away as an echo and
return nothing. **The board does act on it regardless:** `get_fresh_mode()`
read 1 after a bridge was killed without restoring it (entry "per-call timing",
above). `get_angles` cannot fail this way - its 17-byte reply never equals its
5-byte command - so this explains one of the two at most. But it moves the
first suspect from the board to the relay's `read()`.

**Whatever the cause, two costs today:** every launch spends about a second on
the unanswered `set_fresh_mode(1)` tries (the relay waits 0.5 s for each); and
the bridge ignores that call's return value, so if the board ever did NOT take
refresh mode, a command stream would queue and fall behind with nothing saying
so. `get_fresh_mode()` is answered every time, so checking it afterwards is
cheap.

**The next test, read-only:** stop the relay and capture raw serial on the
Jetson. Send `fe fe 02 20 fa` a few hundred times and `fe fe 03 16 01 fa` a few
times, and record every byte that comes back, with its time. If the board
answers every request, the relay is losing the replies, and the fix belongs in
`scripts/jetson_relay.py` - a subclass there, with no vendor file touched - not
in the bridge.

### 2026-10-01 - the board answers every read; the vendor relay's parser loses them

**Raw serial, relay stopped** (`scripts/mycobot_raw_serial.py`, new in
`8774c23`; piped in, writes nothing). Frames written straight to
`/dev/ttyTHS1`, every byte back recorded with its time:

```
get_fresh_mode           20 of 20 answered   1.4-2.8 ms
get_joint_min_angle(1)   20 of 20 answered   1.4-2.9 ms
get_angles              200 of 200 answered  7.1-10.3 ms, p50 8.1
set_fresh_mode(1)         5 of 5 answered    with fe fe 03 16 01 fa, the command itself; board then reported mode 1
set_fresh_mode(0)         5 of 5 answered    with fe fe 03 16 01 fa; board then reported mode 0
```

**The board never failed to answer.** And the line does not echo: no copy of a
command came back in 245 requests where an echo could be told apart from the
answer. So the relay's echo filter, written for a line that echoes, discarded
the real acknowledgement of `set_fresh_mode(1)` every time - the candidate in
the last entry, confirmed.

**Every get_angles answer arrives behind about 140 bytes of servo-bus
traffic.** This port carries the servo bus as well. A hex dump (`--dump`) shows,
before each reply, the board pinging servo 7, a sync read of servos 1 to 6 from
register 0x38 (`ff ff fe 0a 82 38 0f 01 02 03 04 05 06 19`), the six servos'
status packets, and only then `fe fe 0e 20 ... fa`. The ends of three captures,
seconds apart:

```
capture 1:  ... 36 06 00 00 fd fe fe 0e 20 02 78 f0 6a ... fa
capture 2:  ... 36 06 00 00 fd fe fe 0e 20 02 78 f0 6a ... fa
capture 3:  ... 36 06 00 00 fe fe fe 0e 20 02 78 f0 6a ... fa
```

**That one byte is the whole bug.** It is servo 6's checksum. The relay's
`read()` (on the arm, `~/pymycobot/demo/Server_280.py`) starts a frame at two
consecutive `fe`, then reads the next byte as the length with
`struct.unpack("b")`, which is signed. In capture 3 that next byte is the
reply's own second `fe`: a length of -2, after which every remaining byte is
ignored until the 0.5 s wait runs out, and it returns nothing. Elephant fixed
this in pymycobot's own serial reader - 4.0.4b5 on the Jetson and 4.0.7 here
both throw away a length below 0 or above 30 and take the next byte - but not
in the demo relay.

**Why it depends on the pose.** Capture 3 differs from capture 1 in one data
byte of servo 6's packet, `4b` instead of `4c`, and that moves its checksum from
`fd` to `fe`. With the sync read starting at register 0x38, Feetech's register
map makes that byte servo 6's supply voltage: 7.5 V instead of 7.6 V. That is an
interpretation, but the positions decoded the same way match the arm - servo 1
at 1976 counts is 6.3 deg and servo 6 at 1591 is 40.2 deg, sign flipped. So
whether a read is lost depends on the bytes the servos happen to report, and
those depend on the pose: about half at this afternoon's pose, and presumably
rarely at this morning's, with joint6 at -6 deg rather than 40.

**Fixed in `7506e51`.** `scripts/jetson_relay.py` runs Elephant's class through
`with_strict_reads()`, whose `read()` tries every `fe fe`, reads the length
unsigned, requires the closing `fa` where the length puts it, and requires the
reply's opcode to match the command's; its `write()` drops stale input first.
Their file is still imported unmodified, and `--vendor-parser` brings their
`read()` back. `src/arm_teleop/test/test_jetson_relay_framing.py` feeds both
parsers the three captures byte for byte, and theirs loses capture 3 and the
refresh-mode acknowledgement exactly as it did on the arm.

**A/B on the arm**: same pose, minutes apart, reads only, three bridge
launches each - `--vendor-parser` first, then the default.

```
                              vendor read()        with_strict_reads()
get_angles unanswered         114 of 235 (49%)     0 of 906
set_fresh_mode(1)             5 of 8 lost          answered first try, every launch
bridge read rate (15 asked)   1.8-2.6 Hz           15.0 Hz, 0 bad reads
connect to bridging           1.55-3.31 s          0.64-0.66 s
stop after SIGTERM            0.42-1.57 s          0.21-0.32 s
```

The bridge's comments, and the cause it gives an operator when startup reads
fail, said the board ignores reads. They were corrected in `a36bca1`.

**What this does NOT explain: reads stalling while the arm moves.** Those were
measured over direct serial with the Jetson's pymycobot, whose reader already
recovers from `fe fe fe`, so they stand - and so does never reading while
commanding (`bc71418`). Whether reads during motion behave better through the
fixed relay is a separate question, and it needs the arm moving.

**Side observation, not pursued:** in all three captures, the Jetson's copy of
servos 4 and 5's status packets is corrupt - a bad checksum, or two to four
bytes missing - while servos 1, 2, 3 and 6 arrive intact every time. The
board's own reply still reports joints 4 and 5 correctly, so it evidently
receives them intact. The corruption is probably in the Jetson's copy of the
bus, not at the servos, but that is a guess. The new parser does not care
either way: it checks length, the closing byte and the opcode.

### 2026-10-01 - refresh mode is proved at startup, and -1 can no longer be restored

With the relay's answers fixed, item 2 of the handoff was cheap. Two hazards,
one method - `take_refresh_mode()`, in `044cc0a`:

- **The bridge set refresh mode and never checked it took.** In queue mode the
  arm works through every queued step, so it lags, and keeps moving after a key
  is released, with nothing saying so. It now reads the mode back, retries up
  to three times, and if it never takes, puts the old mode back and refuses to
  start.
- **It stored `get_fresh_mode()`'s return value, unchecked, as the mode to
  restore on exit.** One unanswered read would have stored -1 and sent
  `set_fresh_mode(-1)` on the way out - the same failure-code-as-data trap as
  the joint limits. It now falls back to the factory 0, with a warning.

On the arm, 3 of 3 launches through the fixed relay, every step answered first
try:

```
get_fresh_mode      -> fe fe 03 17 00 fa   mode 0
set_fresh_mode(1)   -> fe fe 03 16 01 fa   acknowledged - the answer the old relay threw away
get_fresh_mode      -> fe fe 03 17 01 fa   mode 1, proved
  ... 20 s of reads at 15 Hz ...
set_fresh_mode(0)   -> fe fe 03 16 01 fa   on exit
```

### 2026-10-01 - the operator drives it: "smoother than before and tracks better"; reads while moving still stall

This was the first teleop on the real arm with all of the day's fixes (`5732b5d`
to `044cc0a`). The operator's words: **"wow, its smoother than before and tracks
better."**

**"Tracks better" is the read fix.** At this pose the vendor relay lost about
half of all reads, and now it loses none.

**"Smoother" was not predicted**, because the bridge does not read while it
drives. Two explanations were checked against this afternoon's bridge trace
(14:16-14:22, at a different pose), and both FAILED:
- No write stalled: 97 sent, the longest 33.8 ms.
- No read blocked the write timer: 4071 reads, 0 bad, and no timer gap over
  200 ms.

What the data does show is that **every command got faster**:

```
inside the relay, get command -> return datas, successful get_angles
  vendor read()          p50 21 ms, p90 25 ms   (A/B phase A)
  with_strict_reads()    p50 11 ms, p90 13 ms   (A/B phase B, same pose, minutes later)
  send_angles, strict    p50  6 ms              (the motion re-test below)
```

The 10 ms difference is measured. Its cause is an inference: the vendor's
`read()` makes one `serial.read()` call per byte, which is about 160 calls
before each `get_angles` reply on the Jetson's CPU. Seen from the station, the
bridge-shaped write stream went from p50 25.1 ms a command (vendor relay,
earlier today) to 9.9 ms (below). Faster round trips leave the 25 Hz write timer
much more slack, which is a plausible reason the stream feels smoother. It is
plausible, not proved: the two stream runs were at different poses.

**Reads while moving were re-tested through the fixed relay, and they still
stall.** The script, the workload and refresh mode 1 are the same as the
earlier relay run, which printed `fresh_mode 1`. The script now sets 1 for the
test and puts the original back, because the arm is at 0 between sessions.
Joint1 moved from 3.51 deg to 13.51 deg and back, with the arm where the
operator had left it, `[3.51, -15.55, -110.83, 128.75, 4.57, 40.42]`:

| Stream through the relay | vendor read(), earlier | with_strict_reads(), now |
|---|---|---|
| writes only | 25.3/s; send p50 25.1 ms, max 30.7 | 25.4/s; send p50 9.9 ms, max 20.5 |
| read every 5th tick | 18.8/s; get max 557.7 ms; 18 of 23 late | 4.5/s; send p90 545.6 ms, get max 535.9 ms; 7 of 11 late |
| read every tick | 4.9/s; get p90 553.6 ms; 6 of 7 late | 2.8/s; get p50 526.9 ms; 4 of 5 late |

So the half-second stall on reads during motion is not the parser bug. It
happens through both parsers and over direct serial. **Never reading while
commanding (`bc71418`) stays.** It is still unknown whether the board answers
late while moving, or not at all. A raw capture during motion would say, but
that needs a motion command in `scripts/mycobot_raw_serial.py`, which today
refuses any.

Joint1 settled about 1 deg short of its command (12.48-12.56 against 13.51),
the usual undershoot, and finished 1.1 deg from where it started.

### 2026-10-01 - the judder demo: the operator cannot tell A, B and C apart

The operator ran `scripts/mycobot_smoothness.py` twice through the fixed relay.
It moves joint1 +10 deg and back three ways:
- **A**: the small-step stream teleop sends, 31 steps at speed 20.
- **B**: one command, at speed 10.
- **C**: the same steps as A, at speed 10.

The verdict: **"honestly, its hard to tell which is smoother."**

That answers the judder question as it was asked. If the step stream itself
caused visible judder, A would stand out against B, and it does not - on
joint1, at teleop speed, through the relay as it now is. The jerkiness reported
earlier in the day was felt before the relay fix, and the operator's first run
after it was "smoother than before". If it comes back, the suspects are the
joints that work against gravity (2 and 3) and speed, not the streaming scheme.

From the relay's log, the second run was 66 send_angles (31 at speed 20, 32 at
speed 10, and 3 returns at 15) with 0 replies lost. In both runs refresh mode
went to 1 and back to 0, and both changes were acknowledged.

### 2026-10-01 - joint1's real speed: about 30 deg/s at speed 20, not 21

`scripts/mycobot_speed.py` is new. Each leg gets ONE position read, at a chosen
moment T after its command, and speed is the slope of distance against T across
legs (the method is in the script's docstring). It was validated first against
a simulated arm whose reads stall, and recovered 21.2, 26.5 and 31.8 deg/s
exactly. The runs here: joint1, 20 deg legs, both directions, through the fixed
relay. Refresh mode was 1 for each run and 0 was put back after; the error code
was 0 throughout. There were two runs, the second with denser sample times:

```
speed   run 1 (T = 0.25, 0.40, 0.55 s)   run 2 (T = 0.15 to 0.65 s)
  20     30.2 deg/s   0.527 rad/s          30.1 deg/s   0.526 rad/s   residuals within 0.27 deg
  25     36.3         0.634                37.0         0.646
  30     42.6         0.744                47.0         0.821         few samples: a 20 deg leg ends early
```

**Speed 20 is about 30 deg/s, not the 21.1-22.6 that the URDF, the bridge and
teleop are built on.** The two runs agree to 0.3%. Run 2's samples climb about
3.0 deg every 0.1 s - constant velocity, every point within 0.27 deg of the
line. The old figure came from the ramp fit of 2026-09-30, which detected
arrival by polling reads that stall, so it saw arrival late; that is the likely
reason it read low. Across speeds 20-30, joint1 does roughly 1.5 deg/s per unit
of speed. **Joints 2 and 3, which lift the arm against gravity, are not
measured.**

The line's x-intercept is 0.17-0.19 s at every speed. The joint had barely
moved at 0.15 s, below the fit's 10% band, so it accelerates for about 0.3 s
before it cruises. That is ESTIMATED from the intercept and the 44 ms median
dead time, not timed.

**A second finding, not looked for: none of the 72 reads stalled.** Each was a
single read, at least 0.15 s after the leg's one command, while the joint was
moving, and every one came back in 11-20 ms. The stream test, which reads right
after a command at 25 Hz, stalls about half its reads. So the stall looks tied
to reading soon after a command, not to motion itself. That is untested beyond
this, but it matters if the bridge is ever to read while driving.

**What it means, and what is NOT changed yet.** The stack's speed limits are
about 30% below what the arm does at speed 20. That is the safe direction, so
nothing is wrong today. But the bridge's slew ceiling of 21 deg/s (0.84 deg per
25 Hz command) asks the servo for less than it covers in a tick, so the servo
finishes each step early and waits. That is the "finish early and wait"
stutter the bridge's docstring warns about. Raising the limits is the
operator's decision (handoff).

**A cross-check on an earlier entry.** The servo voltages decoded from the
servo-bus capture in "the board answers every read" (12.2, 12.3 and 12.2 V for
servos 1-3; 7.1 and 7.6 V for 5 and 6) match the ones `get_servo_voltages()`
returned on 2026-09-30 (`docs/mycobot-hardware.md` section 0). That supports
reading the byte that flips servo 6's checksum as its voltage.

### 2026-10-01 - driven from the station GUI: clean exit, and jitter again

The station can now drive the arm (D-021 in `docs/station-decisions.md`). The
operator's first run from the desktop icon raised three questions.

**Did it exit properly? Yes.** Nothing was left running on the station or the
arm. The relay's log ends with the bridge's `set_fresh_mode(0)`, which the arm
acknowledged with `fe fe 03 16 01 fa`, and then the relay stopped. The bridge's
own `fresh mode put back to 0` line is missing from the stack log only because
`ros2 launch`, which relays its output, had already exited.

**Does it work with the arm unplugged? It did not, and now does** (`539c613`):
the station warns in its terminal and runs on mock.

**The arm was jittery driven from the panel**, where earlier it had been
"smoother than before" from the keyboard. Two findings from the session's log,
neither yet an explanation:

- The bridge wrote 14-22 commands a second in the 5 s windows spent driving,
  against 25 asked. That cannot be told apart from pauses in driving without a
  finer record.
- `controller_manager` logged `Command of at least one joint is out of limits`
  about once a second while driving (28 throttled lines; joints 1, 3 and 4).
  The clips are tiny - joint4 commanded 2.216992 rad and limited to 2.217618 -
  and the same message appears in 4 of 6 logs from earlier non-GUI sessions
  (scripted input, or controllers alone), so it is not new with the GUI.

**The suspect, UNTESTED.** The panel publishes `/joy` from a Qt timer on the
GUI's main thread (`station_app.py`), the thread that also draws the camera
views and the arm view, while `keyboard_teleop` publishes from its own process.
`cartesian_teleop` treats `/joy` older than `JOY_STALE_TIMEOUT` (0.2 s) as the
controls being released. A drawing stall longer than that would stop the arm,
and the next message would lurch it back into motion - jitter that only the GUI
path would have. `scripts/station_joy_timing.py` (`1977b61`) measures exactly
this, listening only. It was self-tested against fake publishers with one
injected 350 ms stall, and it reported that one gap, that one stall, and
matched them. The first live attempt recorded nothing, because the station was
not started during its six-minute window.

### 2026-10-02 - jitter from the GUI: the software path is clean, and the servos cannot go slow

**Driven from the real station GUI** (`scripts/station_drive_probe.py`,
`12b474e`): 18 gentle moves - left/right, forward/back and up/down at 30%
deflection, 1.5 s holds - with the GUI's own windows, cameras and arm view
running. The first attempt never started: `env -i` had dropped `XAUTHORITY`,
the trap already in `docs/station-gui-testing.md` section 4, re-hit. In the
runs that started:

- **The GUI thread is healthy.** `/joy` left every 50 ms (p99 56) and arrived
  1-4 ms old. Its longest gap while driving was 58 ms, against teleop's 200 ms
  stale timeout. That REFUTES the suspect in the previous entry.
- **The command path is prompt and smooth.** The bridge sent the first new
  pose 42-102 ms after each stick move. Joint1 ramped at about 7 deg/s and
  stopped within 0.1 s of release, with no catch-up motion, and the bridge
  wrote at its full 25 Hz during holds. The only errors were the limiter's
  hundredth-of-a-degree clips.
- `station_joy_timing.py` counted "18 stalls of ~0.7 s", but the bridge's own
  trace shows no frozen commands during holds. Probably the recorder's test
  for "driving" counts rest periods; to fix before it is trusted again.

**The operator watched the second run: "yeah, that looked jittery".** So the
judder is in how the arm executes smooth, prompt commands, not in getting them
there.

**The servo speed setting has a floor.** On joint1, 10 deg legs, fresh
single reads (method as in "joint1's real speed"):

```
speed    5      10     15     20     25     30
deg/s   25.0   26.6   25.7   ~30    ~37    43-47     (20-30 from the 20 deg runs)
```

Below speed 20 the setting barely slows the joint. So "send each step at a
speed matched to the motion" - the first fix in mind - cannot work: no setting
makes this servo move at the ~7 deg/s gentle driving asks for. Each small
step is a short sprint at 25 deg/s or more.

**Three explanations remain, and they predict different things:**
1. **Sprint and wait.** Each 25 Hz step finishes early and the servo stops. A
   higher write rate would help.
2. **Restart on every command.** If the servo re-plans its acceleration on
   each new target, it keeps restarting from slow. A higher write rate would
   make it worse.
3. **The loaded wrist shaking.** Every command re-sends all six joints, and
   joint4 - folded near 128 deg, carrying the wrist - was measured giving a
   little each time the same pose was re-sent (entry "per-call timing").
   That would shake the whole arm 25 times a second, and it fits the joint1-only
   A/B/C demo looking fine while Cartesian moves look jittery.

The operator's eyes can tell these apart better than reads can, because reads
are unreliable while the arm moves. Asked: what kind of jitter, and where?

### 2026-10-02 - the shudder, found: the arm controller sawed back and forth

The operator's description of the jitter, from before: "a semirandom
shudder". Regular sprint-and-wait would be a steady 25 Hz buzz, so the trace
of the GUI run was searched for something irregular.

**The bridge's timing was perfect, and its steps were not.** It wrote every
39.6-40.4 ms (10th to 90th percentile), but joint1's steps in a steady hold
ran 0.19, 0.27, 0.43, 0.25, 0.28, 0.27, 0.46, 0.24 deg - a spread of 24%. The
controller's own command, sampled at those instants, had the same spread, so
it came from upstream.

**The controller's raw command was a sawtooth.** Joint1, steady left hold,
milliseconds since the previous command / increment in degrees:

```
9/-0.054  15/+0.212  7/+0.003  9/+0.212  22/-0.141  1/+0.212  7/+0.069  10/+0.140  10/-0.032  12/+0.212
```

+0.212 deg per 10 ms cycle is exactly 0.37 rad/s, the URDF velocity limit,
applied by `enforce_command_limits`. The mechanism: `cartesian_teleop` streams
a one-point trajectory every 20 ms, and the JTC starts each new one from the
MEASURED state. On mock hardware that equals the command. On the real arm it
is what `mycobot_bridge` reports, stepped at 25 Hz and behind, so every new
point yanked the command back and the limiter clipped the rush forward. The
once-a-second "out of limits" errors were the visible tip of it.

**Fixed in `dd0c528`:** `interpolate_from_desired_state: true` on
`arm_trajectory_controller`, so each trajectory starts from the last command.
The JTC's documentation calls it necessary "if you have a reference trajectory
that you send over multiple messages", which is what teleop does. It requires
command interfaces that start as NaN, which they have since `a9364e0`, and a
test pins both. Measured from the station GUI, steady left/right holds:

```
                                  before          after
commands going backwards          225 of 596      0 of 396
spread of the steps sent          24%             14%
limiter "out of limits" lines     36              0
```

The remaining 14% spread is uneven increments in a command that only ever
moves forward: +0.046 to +0.145 deg per message. Whether it can be seen is for
the operator to say.

**The "after" run was cut short at 24 s**, by another session's message that
the operator was at the arm preparing a hand-guided rehearsal. This session
had announced its run without waiting for a reply. The arm made about 8 small,
slow moves while the operator was there. The rule that follows is in
CLAUDE.md: wait for a peer's reply before moving hardware.

### 2026-10-02 - one joint at a time: every joint stops 0.3-0.9 deg short, and nothing else is wrong

`scripts/mycobot_joint_check.py`, new. The real-arm stack ran WITHOUT teleop
(`joint_control.launch.xml rviz:=true`), and each joint got its own slow
trajectory: 6 deg out over 2 s, a 3 s hold, and back. Each move started from
the controller's current command, so no other joint was nudged. The arm was
nearly upright, `[-4.6, 1.1, -9.8, 8.8, 1.3, -0.1]` deg, with the operator
watching it beside RViz.

```
move              told  reached  error(cmd-arm)  creep  others  rviz-arm
joint2 out  +6    +6.00   +5.71    +0.29          +0.00   0.09    0.00
joint2 back -6    -5.71   -5.27    -0.44          +0.00   0.09    0.00
joint3 out  +6    +6.00   +5.45    +0.55          +0.00   0.09    0.00
joint3 back -6    -5.45   -5.01    -0.44          +0.00   0.09    0.00
joint4 out  +6    +6.35   +5.72    +0.63          +0.09   0.00    0.00
joint4 back -6    -5.37   -4.75    -0.62          +0.00   0.00    0.00
joint5 out  +6    +6.00   +5.45    +0.55          +0.00   0.00    0.00
joint5 back -6    -5.45   -4.74    -0.71          +0.00   0.00    0.00
joint1 out  +6    +6.00   +5.09    +0.91          +0.00   0.09    0.00
joint1 back -6    -5.09   -4.30    -0.79          -0.09   0.00    0.00
joint6 out  +6    +6.00   +5.35    +0.65          +0.00   0.00    0.00
joint6 back -6    -5.35   -4.57    -0.78          +0.00   0.00    0.00
```

("told" on a return is measured from where the outward move actually stopped,
which is why it is not exactly 6.) 0.09 deg is one encoder count (360/4096).

- **Every joint stops 0.3-0.9 deg short of its command, in the direction of
  travel, both ways.** Joint 2 is shortest at 0.3-0.4, joint 1 longest at
  0.8-0.9. The shortfall follows the direction of motion, so it is not gravity
  sag, which would pull one way. It does not accumulate either: each move
  lands about as short of its target as the last. The "~0.9 deg short" seen
  on joint1 on 2026-09-30 (`docs/mycobot-hardware.md` section 6) is now
  confirmed on all six joints.
- **No creep after stopping, and no disturbance to other joints**: at most one
  count each. At this upright pose, re-sending all six joints on every
  command does not make the others sag.
  **Superseded for bigger moves, same day:** at 20 deg, joint4 moved up to
  1.05 deg during the joint2 and joint3 moves, without being commanded. See
  "joint4 rides along".
- **RViz matches the encoders exactly at rest.** But for about 0.65 s after a
  move - until the bridge's settle window ends and reads resume - RViz shows
  the COMMANDED pose, then snaps by the shortfall. The controller goes on
  believing the commanded pose, so its picture of the arm is off by up to 0.9
  deg on each joint after each move.
- No stack errors at all, and without teleop the limiter never fired.

**Open, and not changed:** whether to compensate the shortfall. One option is
for the bridge to aim slightly past the target at the end of a move. Another
is to resend the target once the arm has settled short. Either is a change to
how the arm is commanded, and it is the operator's call. Also open: what the
operator saw - whether each joint moved the same way, and by the same amount,
on the arm as in RViz. That is the convention check for joints 3-5, which has
never been done.

**Indirect evidence, from the operator (2026-10-02):** they did not watch this
run, but Cartesian and head-mode moves go the right way on the real arm. A
planar move needs joints 2, 3 and 4 together, so a flipped one would send the
real tip somewhere it was not pushed. That is good evidence for joints 2-4.
Joint 5 is barely used by plain moves - mostly by the head's aim controls - so
it is weaker there. Joints 1 and 6 were verified by eye on 2026-10-01. Still
UNVERIFIED by a direct side-by-side check: joints 3-5, joint 5 most of all.

### 2026-10-02 - 20-30 deg moves, upright: the same shortfall, and joint4 rides along with joints 2 and 3

The operator asked for "bigger moves than 6 degrees, but go slow". So:
`mycobot_joint_check.py --joints 2 3 4 5 1 6 --joint-degrees 20 20 20 20 30 30 --rate 5`.
Each move took its size at 5 deg/s: 4 s for 20 deg and 6 s for 30. The path
was the same, controller -> plugin -> bridge -> relay, from
`[-3.77, 1.31, -9.31, 8.61, 2.02, 0.70]`.

```
move              told  reached  error(cmd-arm)  creep  others  rviz-arm  first read after
joint2 out  +20  +20.00  +19.78    +0.22          +0.00   0.70    0.00     0.68 s
joint2 back -20  -20.00  -19.34    -0.44          +0.00   1.05    0.00     0.67 s
joint3 out  +20  +20.00  +19.59    +0.41          +0.00   1.05    0.00     0.66 s
joint3 back -20  -20.00  -19.15    -0.44          +0.00   1.05    0.00     0.66 s
joint4 out  +20  +20.00  +20.04    +0.31          +0.00   0.00    0.00     0.71 s
joint4 back -20  -20.00  -19.16    -0.53          +0.00   0.00    0.00     0.64 s
joint5 out  +20  +20.00  +19.42    +0.58          +0.00   0.00    0.00     0.70 s
joint5 back -20  -20.00  -18.72    -0.70          +0.00   0.00    0.00     0.69 s
joint1 out  +30  +30.00  +29.17    +0.83          +0.00   0.09    0.00     0.68 s
joint1 back -30  -30.00  -28.30    -0.87          +0.00   0.00    0.00     0.67 s
joint6 out  +30  +30.00  +29.35    +0.65          +0.00   0.00    0.00     0.66 s
joint6 back -30  -30.00  -28.65    -0.70          +0.00   0.08    0.00     0.66 s
```

- **The shortfall does not grow with the move.** At 20-30 deg it was the same
  per-joint band as at 6 deg: joint2 0.2-0.4, joint3 0.4, joint4 0.3-0.5,
  joint5 0.6-0.7, joint6 0.65-0.7, joint1 0.85. That is a fixed band, not a
  scale error. No creep, RViz equal to the encoders at rest, and no limiter
  warnings in the stack log.
- **"others" was 0.70-1.05 deg during the joint2 and joint3 moves**, against
  one count at most for the other four joints. The script could not say
  which joint. The relay's log could: it holds every command and every
  reply, all six joints. A new script, `scripts/mycobot_relay_log.py`,
  decodes it:

  ```
  move         joint2   joint3   joint4    encoder change, deg
  joint2 +20   +19.78   +0.26    +0.70
  joint2 -20   -19.34   -0.17    -1.05
  joint3 +20    +0.09  +19.59    +1.05
  joint3 -20    -0.26  -19.15    -1.05
  ```

  **It was joint4.** joint4 was never commanded: it read 8.61 in every
  command of the run. Yet each time it moved WITH whichever joint was moving.
  It rested at only two values, **9.31 whenever the arm leaned back**
  (joint2 or joint3 at +20) and **8.26 upright**. Those are 12 encoder
  counts apart. Joints 2 and 3 also ride along with each other, by up to
  0.26.
- **It does not accumulate.** With its command held fixed, joint4 moved
  between the same two values and no further. On 2026-10-01 it walked
  10.63 -> 9.75 -> 8.87 -> 7.99 over three joint1-only moves (entries
  above). Those scripts, however, built each command from the measured pose,
  so each sag became the next target. That is the mechanism in
  `docs/mycobot-hardware.md`, "A trajectory seeded from measurement inherits
  the arm's error".
- **What it probably is. This is a HYPOTHESIS, not a finding.** joint4 can
  sit anywhere in a band about 1 deg wide around its command, and its servo
  does not correct it there: it stopped 0.70 off and stayed. Motion elsewhere
  in the arm shakes it loose, and gravity on the wrist picks the side. When
  the arm leans back, the wrist tips back and joint4 rests high. Gravity
  cannot be the whole story, though. On 2026-10-01, moving joint1 alone
  moved joint4 about 0.9 deg each time, and joint1 changes no load on
  joint4. **The test** is to lean the arm forward and move joint2 both ways.
  If joint4 rests on its LOW side whichever way joint2 moves, gravity picks
  the side. If it still follows the direction of motion, it is being
  dragged. The stop-short script's re-send and probe cases measure the other
  half: the smallest error joint4's servo acts on.
  **Tested the same day, and it held:** leaned forward, joint4 dropped to
  its low side and stayed there through every joint2 and joint3 move. See
  "leaned forward".
- **What the operator would see: probably nothing.** Computed from the URDF,
  bare flange, at this pose (not measured), joint4's 1.05 deg moves the
  flange 2.6 mm. Each joint's own shortfall moves it 1.5-2.4 mm, for example
  joint1's 0.85 deg moves it 2.1 mm.
- End pose `[-2.98, 1.58, -8.78, 9.05, 2.72, 1.40]`. At teardown the bridge
  put refresh mode back to 0, and the relay's log has the board
  acknowledging it.

### 2026-10-02 - the extended-pose run was declined, so it was rehearsed on a fake arm, which found a startup bug

The operator then asked for "some with the arm not being perfectly vertical
(slightly more extended)". The pose was chosen from FK on the real
description: joints 2 and 3 each 15 deg further forward. That puts the
flange 0.232 m out and 0.323 m up, against 0.140 and 0.414 upright. The
furthest single-joint move from there is joint2 a further 15 deg, which
reaches 0.273 m out at 0.258 m up. The run:

```bash
python3 scripts/mycobot_joint_check.py --joints 2 3 4 5 1 6 --joint-degrees -15 -15 20 20 20 30 --rate 5 --offsets 0 -15 -15 0 0 0
```

`--offsets` and signed sizes are new. The script moves to the offset pose
slowly, tests there, and comes back. **It did not run.** The permission
system would not let the assistant start a run that moves the arm, and
nothing moved. It is waiting on the operator, and the HANDOFF has the
command.

So the run was rehearsed instead, against `scripts/fake_mycobot_relay.py`,
which is new. It is a loopback stand-in for the arm and its relay:

- It answers every opcode the bridge uses with frames copied from the arm's
  own replies.
- It simulates the three measured behaviours: a joint stops short by its
  band, a re-send does nothing, and aiming past the target works.
- It moves at the measured speed and stalls a read for 0.5 s after a
  command.

`test_fake_mycobot_relay.py` pins all of that to the arm's bytes. The whole
real-arm stack ran against it on ROS domain 77 with discovery limited to
localhost, and the bridge connected to 127.0.0.1: bridge, controllers, the
script and the new options. Nothing on that path can reach the arm.

**The first rehearsal failed, and the failure was the finding:**

```
no data on cmd - is joint_control.launch.xml up?
```

The stack itself was fine. The bridge was connected, both controllers were
active, and the encoder topic and /joint_states were both flowing. But
`JointStateTopicSystem` publishes a command only while the command differs
from the state. In its write() that test is `trigger_joint_command_threshold`,
1e-5 rad summed over the joints (the parameter's name is in the installed
library). So a controller holding exactly the measured pose publishes
nothing. The joint check waited for a command before doing anything. **It
only ever started on the real arm because the encoders flicker by a count.**
On a perfectly still arm it would have given up after 60 s. Fixed: it now
waits for the controller's own state topic. When no command has been
published, it takes the command from /joint_states, because the silence
proves the two are equal.

**Silence on /mycobot/joint_commands means command == state. It does not
mean there is no controller.** Two other scripts read that topic,
`teleop_latency.py` and `station_joy_timing.py`. Both only time a stream
that is already flowing, and neither waits for it to start.

The second rehearsal ran end to end, exit 0. It moved to the offset pose,
made the twelve moves, and came back:

```
move              told  reached  error(cmd-arm)  creep  others  which       rviz-arm  first read after
joint2 out  -15  -15.00  -15.03    -0.47          +0.00   0.00  -            0.00     0.64 s
joint2 back +15  +15.00  +14.06    +0.47          +0.00   0.00  -            0.00     0.64 s
joint3 out  -15  -15.00  -14.94    -0.47          +0.00   0.00  -            0.00     0.63 s
joint3 back +15  +15.00  +14.06    +0.47          +0.00   0.00  -            0.00     0.63 s
joint4 out  +20  +20.00  +19.43    +0.57          +0.00   0.00  -            0.00     0.68 s
joint4 back -20  -20.00  -18.90    -0.53          +0.00   0.00  -            0.00     0.68 s
joint5 out  +20  +20.00  +19.34    +0.66          +0.00   0.00  -            0.00     0.68 s
joint5 back -20  -20.00  -18.64    -0.70          +0.00   0.00  -            0.00     0.67 s
joint1 out  +20  +20.00  +19.16    +0.84          +0.00   0.00  -            0.00     0.67 s
joint1 back -20  -20.00  -18.28    -0.88          +0.00   0.00  -            0.00     0.67 s
joint6 out  +30  +30.00  +29.18    +0.82          +0.00   0.00  -            0.00     0.66 s
joint6 back -30  -30.00  -28.47    -0.71          +0.00   0.00  -            0.00     0.66 s
```

The errors are the fake's bands, to within one encoder count. "reached"
falls short of "told" on each return because a reversal starts one band
past the target on the far side, which is what the arm does too. There were
no limiter warnings. This proves the script's logic and its use of the
stack, and **nothing about the arm**: the fake has no gravity, so no joint
rides along.

At teardown controller_manager printed the line below twice. It came after
the bridge had restored refresh mode, and only when the launch's process
group was sent SIGINT; `kill_sim.sh` teardowns have not shown it. Going by
its text, it is the statistics thread losing a race with shutdown:

```
[controller_manager.pal_statistics]: Exception in publisher thread: context cannot be slept with because it's invalid!. Aborting!
```

The rewritten `scripts/mycobot_shortfall.py` was rehearsed the same way,
since it talks to the relay directly with no stack. It needed `--port`. The
rehearsal also showed that its deadband column was an upper bound printed
as a value: the probe wakes the joint somewhere between two errors, and it
printed only the second. It now prints the bracket.

### 2026-10-02 - leaned forward: joint4 sits on its gravity side, and lifting joints stop a degree short

The operator said "you start it, im watching", and the assistant ran the
command from the previous entry. The operator watched the arm. RViz died at
startup (below), so there was no RViz beside it. Before anything moved, a
read-only check found the arm within 0.79 deg of the pose the run was
planned from, with error code 0. joint4 read 8.26, though the upright run
had left it at 9.05. Nothing of the assistant's commanded the arm in
between, and what moved it is not known.

```
move              told  reached  error(cmd-arm)  creep  others  which       rviz-arm  first read after
joint2 out  -15  -15.00  -15.47    +0.32          +0.00   0.17  j3 -0.17     0.00     0.68 s
joint2 back +15  +15.00  +14.24    +1.08          +0.00   0.00  -            0.00     0.67 s
joint3 out  -15  -15.00  -15.21    -0.11          +0.00   0.09  j2 +0.09     0.00     0.67 s
joint3 back +15  +15.00  +13.89    +1.00          +0.00   0.00  -            0.00     0.67 s
joint4 out  +20  +20.00  +20.04    +0.84          +0.00   0.00  -            0.00     0.66 s
joint4 back -20  -20.00  -19.95    +0.79          +0.00   0.00  -            0.00     0.66 s
joint5 out  +20  +20.00  +19.34    +0.66          +0.00   0.00  -            0.00     0.65 s
joint5 back -20  -20.00  -18.55    -0.79          +0.00   0.00  -            0.00     0.65 s
joint1 out  +20  +20.00  +19.06    +0.94          +0.00   0.09  j5 -0.09     0.00     0.64 s
joint1 back -20  -20.00  -18.10    -0.96          +0.00   0.00  -            0.00     0.64 s
joint6 out  +30  +30.00  +29.36    +0.64          +0.00   0.00  -            0.00     0.70 s
joint6 back -30  -30.00  -28.66    -0.70          +0.00   0.00  -            0.00     0.69 s
```

Below, joints 2, 3 and 4 after every move, decoded from the relay's log by
`scripts/mycobot_relay_log.py`, as command minus encoder. Leaned forward,
gravity pulls all three negative, so **a plus here means the joint sits on
its gravity side**:

```
move                          joint2   joint3   joint4
lean forward, 2 and 3 -15     -0.10    -0.44    +0.79    joint4 dropped 0.79, uncommanded
joint2 -15, with gravity      +0.37    -0.32    +0.88
joint2 +15, lifting           +1.08    -0.32    +0.88
joint3 -15, with gravity      +0.99    -0.11    +0.88
joint3 +15, lifting           +0.99    +1.00    +0.88
joint4 +20, lifting           +0.99    +1.00    +0.84
joint4 -20, with gravity      +0.99    +1.00    +0.79
back upright, 2 and 3 +15     +0.62    +0.63    +0.71
```

- **The joint4 hypothesis held.** Leaning forward dropped joint4 0.79, to
  its low side, and there it stayed. Through all four joint2 and joint3
  moves, both ways, it changed by one count at most. In the upright run the
  same moves had dragged it 0.70-1.05 each way, and if drag were the
  explanation it would have followed the motion here too. It did not. So
  joint4 rests on whichever side of a band, about 0.8 deg wide, gravity
  pulls it to. Motion elsewhere only lets it get there. On the way back
  upright, where gravity barely loads it, it stayed low.
- **Under load, a joint ends on its gravity side whichever way it moves.**
  Lifting against gravity, joint2 stopped 1.08 short and joint3 1.00 short,
  against 0.2-0.45 upright. Moving with gravity, joint2 went 0.37 PAST its
  target and joint3 stopped only 0.11 short. joint4 did both: 0.84 short
  lifting, 0.79 past lowering. Upright, the shortfall followed the direction
  of travel. Leaned out, gravity sets it.
- **What that means at the tip.** These figures are computed from the URDF
  for the bare flange, not measured.
  - At the extended pose after all its moves, the flange sat 12.0 mm from
    where it was commanded, 9.3 mm of that LOW.
  - After the joint3 lift alone it was 10.6 mm off, 9.6 mm low.
  - At the end of the upright run it was 4.8 mm off.

  Teleop hides this: the operator steers by eye, and RViz draws the
  encoders. A planned move in assisted mode would not hide it, because a
  centimetre is the size of a small part. Correcting it means closing the
  loop at the end of a move: read the encoders, then aim past the target by
  the error. That changes how the arm is commanded, so it is the operator's
  call, and it has not been done.
- **The joints gravity does not load behaved as before.** joint1 stopped
  0.89-0.96 short (0.83-0.87 upright), joint5 0.65-0.79 and joint6
  0.64-0.70. There was no creep and no limiter warning. /joint_states
  matched the encoders at rest, and the first read came 0.64-0.70 s after
  each move.
- **A run does not end where it began.** Back upright at the end, the arm
  was at `[-2.28, 0.96, -9.40, 7.55, 3.33, 2.10]`, 0.6-0.7 deg off its
  starting pose on every joint. That puts the flange 8.3 mm away (computed).
  The next run starts from wherever this one stopped.

**RViz died at startup**, exit code 127:

```
[rviz2-4] /opt/ros/jazzy/lib/rviz2/rviz2: symbol lookup error: /snap/core20/current/lib/x86_64-linux-gnu/libpthread.so.0: undefined symbol: __libc_pthread_init, version GLIBC_PRIVATE
```

This is the VS Code snap environment trap (`docs/station-gui-testing.md`
section 4), hit by RViz this time. The assistant's shell carries VS Code's
snap variables, and RViz loaded a snap library. The same script drew RViz
in the upright run earlier the same day. What differed between the two
shells is not known.

### 2026-10-02 - joints 2-5 beside RViz, upright; and the stop-short cases at 20-30 deg

The operator said "continue" to two offered runs, both of which move the
arm. The operator was at the arm for both.

**First, joints 2-5 with RViz working**: `mycobot_joint_check.py --joints 2 3 4 5 --joint-degrees 20 20 20 20 --rate 5`,
upright. RViz was launched through `env -i` this time and drew throughout.
Each joint went +20 and back while the operator compared RViz with the arm.
That is the direction check for joints 3-5, which had never been done
directly. **The operator's verdict is still to be recorded here.**

- What the encoders saw: the same pattern as the upright run. joint4,
  uncommanded, rode to 8.26 whenever the arm leaned back and to 7.03
  upright, a band of 1.23 deg (14 counts) around its 7.55 command. That is
  where gravity puts it, as in "leaned forward".
- /joint_states matched the encoders at rest. There were no limiter
  warnings, and the first read came 0.68-0.71 s after each move.

**Then the stop-short cases**: `mycobot_shortfall.py --joints 2 3 4 5 1 6 --joint-degrees 20 20 20 20 30 30 --rate 5`,
through the relay with no stack. It started from
`[-2.28, 1.23, -9.05, 8.08, 4.21, 2.10]`:

```
joint  move   short  resend  deadband    after-wake  back-short
  2   +20.0  +0.23  +0.23   0.23-0.48    -0.03       +0.26
  2   -20.0  +0.32  +0.32   0.32-0.57    +0.15       +0.53
  3   +20.0  +0.49  +0.49   0.49-0.74    +0.14       +0.36
  3   -20.0  +0.22  +0.22   0.47-0.72    -0.31       +0.44
  4   +20.0  +0.49  +0.49   0.49-0.74    +0.31       +0.44
  4   -20.0  -0.73  -0.73   -0.73--0.48   -1.00       +0.79
  5   +20.0  +0.57  +0.57   0.57-0.82    +0.31       +0.62
  5   -20.0  +1.02  +1.02   1.02-1.27    +0.76       +0.62
  1   +30.0  +0.92  +0.92   0.92-1.17    +0.57       +0.97
  1   -30.0  +0.64  +0.64   1.14-1.39    -0.15       +0.88
  6   +30.0  +0.64  +0.64   0.64-0.89    +0.38       +0.71
  6   -30.0  +0.74  +0.74   0.74-0.99    +0.48       +0.71
```

- **A re-send never moved a joint**, in 12 of 12 cases: every joint, both
  directions.
- **Each joint wakes at its own threshold.** Taking both directions
  together, with each end good to one count (0.09):

  | joint | wakes between |
  |-------|---------------|
  | joint2 | 0.32 and 0.48 |
  | joint3 | 0.49 and 0.72 |
  | joint4 | 0.49 and 0.74 |
  | joint6 | 0.74 and 0.89 |
  | joint1 | 1.14 and 1.17 |

  joint5 woke between 0.57 and 0.82 one way, but sat 1.02 off the other
  way without waking. Its threshold changes with load.
- **joint1 stops well inside its wake threshold.** It stops 0.64-0.92
  short but restarts only above about 1.15. Once it has stopped, any
  correction under about 1.1 deg does nothing, which is why re-sending
  never helped.
- **joint4 -20 went 0.73 PAST its target.** The wrist was leaning 20 deg
  forward there, so gravity carried it on. A further-past probe let it slip
  another 0.27 the same way. That row's "deadband" is meaningless. The
  script now prints `overshot` for such a case.
- **Aiming past once does not land on the target.** After waking, joints
  stopped 0.03-0.76 deg from it, because the wake move stops short of its
  own aim. Taken with "leaned forward", a fixed aim-past cannot correct the
  shortfall in general: its size, and even its sign, depend on the load. A
  correction would have to read the encoders and iterate. That is still the
  operator's call.
- **A pose walks across runs.** Each run starts from wherever the last one
  stopped, and its return stops short. Over today's five runs joint5 went
  2.02 -> 2.72 -> 2.63 -> 3.33 -> 4.21 -> 4.83. It is harmless for a few
  runs, but a long series should re-home now and then.
- The arm finished back at `[-2.19, 0.87, -9.22, 7.38, 4.83, 2.10]`. Refresh
  mode read back as 0, error code 0.

### 2026-10-07 - the arm was on another subnet, and nothing said so

The arm did not answer at `192.168.0.184`:

```
ssh: connect to host 192.168.0.184 port 22: No route to host
```

The operator saw "connected to ethernet
(laptop-direct)" on the arm's desktop, and `ip -4 addr` there showed
`192.168.50.2/24`. The arm's own logs show a group member's change, not a
fault: details and the undo options are in `docs/mycobot-hardware.md` section 2.
This session reached it over the same cable by giving the OptiPlex a runtime-only
second address (`nmcli device modify eno1 +ipv4.addresses 192.168.50.220/24`,
gone on reboot or `nmcli device reapply eno1`) and `MYCOBOT_HOST=192.168.50.2`
per command. `ros.env` was not changed, so **the desktop icon cannot reach the
arm until one side is changed back.** Latency over it: ping 0.57-1.10 ms.

Someone also used the arm between 2026-10-02 and today: refresh mode was 1
(the last session left 0) and joint6 was at 102.39 deg (left at 2.10).

### 2026-10-07 - RViz draws the commands, so the commands were measured: teleop's speed sawtooth

**What RViz shows on the real arm is what the bridge SENT** (`publish_sent`),
not encoder readings - the bridge never reads while driving. The operator's
premise for this session, "RViz well captures the movement of the arm", makes
any unevenness in RViz unevenness in the command stream.
`scripts/teleop_stream_probe.py` (new) drives `/joy` exactly as the panel does
(20 Hz, 30% stick, one axis held 2.5 s, 1.5 s rest) and records every stage,
all six joints: teleop's points, the controller's output, what the bridge
sent, and `/joint_states`.

**On the real arm, from its upright rest pose, the tool's commanded speed was a
sawtooth.** Per-tick tool travel as a fraction of the full step, computed by FK
from teleop's own points:

```
y-   0.98 0.52 0.25 0.25 0.25 0.25 0.25 0.25 0.25 0.13 0.13 0.13 0.13 0.02 0.01 0.98 0.51 0.25 ...  (~4 Hz)
z+   0.97 0.52 0.02 0.97 0.52 0.02 0.97 0.53 0.02 ...                                               (~17 Hz)
x-, y+, z-   0.02-0.06 of full: a crawl
```

The bridge's stream (what RViz draws) kept most of it: frame-to-frame step size
varied 32-76% (coefficient of variation) on the moving joints, and joint5
reversed 7 times in 46 frames on y-. A steady stick should give steady steps.

**Reproduced exactly in-process**, by replaying the same holds through
`cartesian_teleop`'s own node from the arm's measured pose and logging every
ladder attempt. Three causes, named by the ladder's own failure reasons:

1. The ladder could only go 1, 1/2, 1/4 ... 1/128 of the step, chosen afresh
   each tick. A pose that needed 0.6 got 1 and 1/2 alternately. **This one is
   everywhere, not just upright:** mid-workspace, from `0,-20,-50,-20,0,0` and
   `30,-30,-60,0,0,0` deg, x- ran `1.00 0.50 0.50 1.00 0.50 0.50 ...` and
   `0.50 0.25 0.50 0.25 ...` - a 2:1 speed ripple at ~17 Hz.
2. Upright, "IK did not converge (near-singular pose)" and "joint1/joint2 would
   exceed its velocity limit". Straight up is two singularities at once: a
   straight elbow (joint3 ~ 0) and joint5 ~ 0, which lines joints 4 and 6 up.
   The exact solve decays tick by tick until a relaxed-orientation rung fits
   the FULL step - the 0.01 -> 0.98 jumps.
3. Upright, "link5 would go 5.4 mm through the ceiling". **The arm's own rest
   pose has link5 about 5 mm above `body_bounds_max` z = 0.43 m**, and the tool
   at 0.399 m against `ee_bounds_max` z = 0.40 m. The guard rightly refuses
   anything that raises link5, so x+, x-, y+ and z- crawl.

**Fixed in `cartesian_teleop`, 1 and 2:** a step refused only for speed is
retried at exactly the scale that puts the worst joint under its ceiling
(`VELOCITY_RESCALE_MARGIN`), not at half; and after a forced slow-down the
accepted step may grow by at most 0.1 of the full step per tick
(`SCALE_RECOVERY_PER_TICK`), applied to the result so a fresh press still
starts at full speed. Replayed: mid-workspace x- went from the 2:1 ripple to
`0.52 0.52 0.53 ... 0.58`, rising with the pose; upright y- lost its 0.01 ->
0.98 jumps (`... 0.02 0.01 0.10 0.20 0.34 ...`). Upright stays slow and still
uneven - that is the geometry, and the answer is not to drive from there (see
the handoff). Raising the two ceilings by 2 cm in the replay made upright x+
run at full speed, which confirms cause 3, but that is a decision about the
enclosure, not made here.

`test_running_out_of_reach_is_not_the_wall` failed with the fix, and its
premise turned out to be false: from HOME on +y the arm never ran out of reach
30 mm short of the wall. Given unlimited ticks the OLD ladder reached the wall
and fired blocked too; it had only crawled slowly enough for the tick budget
to end first. The test now puts the walls out of reach (the arm stops at y =
0.288 m, past the shipped wall) and keeps its point: running out of arm is not
reported as the wall.

### 2026-10-07 - the servo bus during motion: what each servo is told, and where it is

`scripts/mycobot_bus_probe.py` (new, piped to the Jetson like the relay,
writes nothing there) moves one joint and records every byte on
`/dev/ttyTHS1`; `scripts/mycobot_bus_decode.py` (new) splits it into the
board's frames and the servo bus's Feetech packets. **Because the board polls
the servos' positions before it writes them, every command yields an encoder
reading of every servo, taken with no get_angles - so no stall.**

**What one send_angles does** (speed 20): the board acks in 2.3 ms, pings
servo 7, sync-reads servos 1-6 from register 0x38 (present position, speed,
load, voltage, temperature, moving flag, goal) - twice, in the first capture -
and only then sync-writes all six from register 0x29: acceleration 50, goal,
time 0, speed. **About 22 ms from command to servos.** The joint being moved
gets speed 340 steps/s = 29.9 deg/s, which is the 30 deg/s measured on
2026-10-01; **every other servo gets 300 = 26.4 deg/s, which is the "cannot go
slower" floor** measured on 2026-10-02 - the board's own minimum. Every command
re-sends all six goals.

**Streamed like teleop (6 deg at 7 deg/s, one command per 40 ms), every joint
the bus can see behaves the same way:**

```
joint                       1          2          3          6
waits before moving    208-369    208-285    210-213    168-291   ms
then tracks behind        1.27  0.76-1.00  0.67-0.87  0.88-0.96   deg
and ends short       1.32-1.41  0.79-1.06  0.71-0.97  1.04-1.13   deg
```

Joints 4 and 5: their status packets arrive corrupt on the Jetson's copy of the
bus (the side observation of 2026-10-01), so no positions.

So a smooth stream is followed smoothly, about a degree behind - **sprint and
wait (explanation 1 of 2026-10-02) is refuted at 7 deg/s.** The defect is the
dead zone: no joint moves until its goal is ~1.1-1.4 deg away. **At 1.5 deg/s
it becomes stick-slip:** joint1 stood still for 45 of 68 polls, lurching
0.35-0.7 deg every ~0.5 s, and a reversal took **1.4 s** of command before it
moved. In a Cartesian move several joints creep at 0.3-3 deg/s at once, each
slipping on its own rhythm - a semirandom shudder. It is the factory tuning
(P 15-32, I = 0, `docs/mycobot-hardware.md` section 10).

### 2026-10-07 - a stiction lead: aim each moving joint ahead by its lag

If a joint trails its goal by ~1 deg, aim the goal ~1 deg ahead of where the
joint should be while it moves, and send the exact target once it stops.
`--lead` on the bus probe, joint1, lead 1.2 deg:

```
                         7 deg/s            7 deg/s, lead     1.5 deg/s          1.5 deg/s, lead
first motion (out/back)  208 / 369 ms       134 / 125 ms      771 / 1373 ms      130 / 164 ms
lag behind the path      1.27 (max 1.50)    0.05-0.14 (0.45)  1.0 (1.28)         -0.2 (0.47)
ends short               1.32-1.41          0.15-0.24         1.10-1.25          0.03-0.07
longest standstill       325 ms             84 ms             1321 ms            400 ms
```

At 1.5 deg/s it still stick-slips, but around the path instead of a degree
behind it. **Added to `mycobot_bridge` as `LEAD_DEG`** (1.2, 0.9, 0.8, 0.6,
0.6, 0.9; joints 4 and 5 ESTIMATED), with direction hysteresis so IK's tiny
back-steps cannot flip it, release after 8 still writes, never past the
limits, and the path - not the led goal - published as state. The parameter
`lead_deg` or `MYCOBOT_LEAD_DEG=0,0,0,0,0,0` switches it off.

**A/B through the real pipeline** - station stack, panel-style `/joy`, the
relay run with the new `--tap` so the board's position polls were kept - from
a ready pose (joint2 -20, joint3 -50, joint4 -20; reached and left with
`mycobot_bus_probe.py --goto` at 7 deg/s, stack down). Both runs had the
teleop fix; only the lead differs. Per joint and move, joints 1, 2, 3 and 6:

```
                               A: lead off                   B: lead on
share of a move standing still  39% (joint1 46-51%)           19% (joint1 21-26%)
longest standstill mid-move     187-922 ms, once 2.1 s        12 of 14 under 125 ms; 321 and 520 once each
mean lag behind the path        1.02 deg (to 2.3)             0.25 deg, mean |lag| 0.44 (to ~1.4)
joint1 ends short               1.09-1.18                     <= 0.05, once 1.05
```

B started 1-2 deg from A's start, because A's moves stop short. Joints 2 and 3
still end where gravity puts them, +-0.5-1.4 deg, as on 2026-10-02.

The command side of the same runs: from the ready pose the tool moved at 1.00
of the full step on every tick for x+, y-, z- and z+; x- was held by joint3's
ceiling to a steady 0.42-0.60. The bridge's frames varied 6-33% in size, against
32-76% from upright before the fix, with no backward steps on the big joints.

### 2026-10-07 - every joint timed at speed 20, and a speed option for the station

The operator asked for "an option in the gui to control the speed of the
robot, from slow to slightly faster (obviously "fast" should still be safe
for the arm to move at)".

**Today's speed is already set by the joint ceiling, not by the stick.**
Before building anything, full-stick holds were replayed through
`cartesian_teleop` (bare flange, the shipped enclosure) from the ready pose
and from `30,-30,-60,0,0,0`. At Normal the fastest joint ran at 12.4-12.7
deg/s, the ceiling (0.6 x 0.37 rad/s), in 10 of 12 moves, and 1.5x or 2x the
stick scales changed the tool's speed in only the other two. So a Fast that
scales the stick does nothing; the ceiling has to rise, and the rule written
in three places (`docs/station-roadmap.md`, the xacro, the bridge) was to
time joints 2 and 3 before raising it.

**The run.** The operator confirmed the arm was free and watched; the
approval was pasted as text (see the lesson in `CLAUDE.md`). In order:
`scripts/mycobot_bus_probe.py --goto 2=-20,3=-50,4=-20 --degps 7` from
upright `[-11.68, -6.50, -0.70, -2.81, 13.97, 102.74]`; the relay; then
`scripts/mycobot_speed.py`, extended today to every joint with the two
directions fitted apart, one joint per command, 20 legs of +20 deg each at
speed 20 (`--at 0.25 0.35 0.45 0.55 0.65 --reps 2`); then the relay stopped
and a `--goto` back to the upright pose. The script was rehearsed first on
`scripts/fake_mycobot_relay.py` from the same pose, and recovered its 30
deg/s on every joint and both directions.

```
deg/s at speed 20, ready pose     joint1  joint2  joint3  joint4  joint5  joint6
plus  (lifts joints 2-4 here)       28.8    31.2    30.2    30.1    29.1    29.3
minus                               29.5    30.7    30.5    30.0    30.3    30.5
dead time (intercept), s      0.17-0.18    0.12    0.12   0.08-0.13  0.09-0.11  0.10-0.12
```

Every one of the 120 mid-leg reads was fresh (12-21 ms), error code 0
throughout. **Gravity costs joints 2-4 nothing measurable at this pose**, and
joint1 at 28.8-29.5 agrees with its 30.1 upright on 2026-10-01, which is the
control. Joint4 crept 0.8 deg further onto its gravity side with each joint's
run (-20.83 to -25.57 over six), the known ride-along from re-sent goals,
and the closing `--goto` put it back. The arm ended 0.5-0.9 deg short of the
upright targets on the gravity side, as every move does. Refresh mode was 1
before and after.

**What changed.** `joint_velocity` is now the measured 0.50 rad/s (the
slowest, rounded down). `cartesian_teleop` has three levels as shares of the
ceiling (`SPEED_SHARES`): Fast is the whole ceiling, 0.30 rad/s or 17.2
deg/s, 40% under the slowest joint and under the bridge's 21 deg/s slew;
Normal is 0.74 of it, which is exactly the old 0.222 rad/s with the old
scales; Slow is half of Normal. Each level scales both the inputs and the
ceiling, so HOME, lock acquisition and ring drags change speed too. The
station draws a Speed row (D-022). The same replay through the
implementation, full stick:

```
                      tool speed vs Normal    fastest joint, deg/s
Slow                  0.33-0.55x              4.5-6.3   (ceiling 6.4)
Normal                1                       10.4-12.7 (ceiling 12.7, identical to before)
Fast                  1.1-1.5x                13.9-17.2 (ceiling 17.2)
```

**Found on the way, not fixed: the ladder loses more at a smaller ceiling.**
From the tests' home pose, z+ at Normal settled at 0.33 of the full step
with joint4 at its ceiling, while Fast settled at 0.52 with the same joint
binding. ~~The speed rescale assumes joint motion scales with the step, and
joint4's orientation-holding share of the motion does not.~~ **That
explanation was written without being tested, and it was wrong; see the next
entry, where it was measured.** The end of the Normal trace also showed a
two-tick ripple (0.36-0.49 of the step), the same family as the sawtooth fixed
this morning. Normal's numbers are bit-identical to before today's change, so
both predate it. It is why Slow under-delivers (0.33x in the worst direction,
not 0.5x) and Fast sometimes over-delivers in tool speed, never in joint
speed.

**Not yet seen:** nobody has driven Slow or Fast on the arm. Slow is the one
to watch, because more of its joint motion sits near the ~2 deg/s where the
servos stick-slip.

### 2026-10-07 - the IK solver's stopping tolerance makes joint4's step a staircase

The entry above gave the ladder's low landing an explanation nobody had
tested: joint motion containing a part that does not scale with the step.
Measured, in-process and with no arm (`cartesian_teleop` from the tests' home
pose `0, 0.11, -2.02, 1.00, -0.10, -0.10` rad, bare flange, z+ held). After 10
ticks, each candidate step fraction s was solved with the ceiling lifted, and
joint4's step written as a share of its ceiling:

```
s                    0.1    0.2    0.3    0.4    0.5    0.6    0.7    0.8    0.9    1.0
Normal (4.44 mrad)  0.183  0.498  0.598  1.093  1.252  1.411  1.570  1.729  1.888  2.046
Fast   (6.00 mrad)  0.011  0.300  0.400  0.786  0.943  1.100  1.258  1.415  1.572  1.729
```

**Not a line, and not a line plus an offset: a staircase.** About 0.16 of a
ceiling per 0.1 of s, then a jump of half a ceiling between neighbouring
steps (0.3 to 0.4 here; 0.5 to 0.6 at tick 37). The jump is the same SIZE at
both speeds, 2.2 mrad at Normal and 2.3 at Fast, so it eats more of Normal's
smaller ceiling. That is why Normal lands lower. The ladder's speed rescale
assumes joint motion is linear in s, lands below a stair, and near one it
alternates sides: the two-tick ripple.

**A fixed-size jump pointed at the solver's stopping tolerance.** Every IK
rung is `ChainIkSolverPos_LMA` at KDL's default eps of 1e-5, with orientation
weighted 0.01. LMA stops wherever the weighted error falls under eps, so
orientation can be left about 1e-3 rad off, and joint4, which mostly sets
orientation here, absorbs it. Tested by swapping the exact rung for the same
solver at eps 1e-10 and changing nothing else:

```
z+ from the tests' home pose, 50 ticks   mean s   tick-to-tick change in s   ms/tick
eps 1e-5,  Normal                          0.377      0.047                     1.0
eps 1e-5,  Fast                            0.541      0.001                     0.7
eps 1e-10, Normal                          0.528      0.001                     0.6
eps 1e-10, Fast                            0.535      0.001                     0.6
```

**Confirmed: at eps 1e-10 the staircase and the ripple go, and Normal lands
where Fast does.** From the arm's real driving poses (ready and
`30,-30,-60,0,0,0`, tcp, the shipped enclosure, Normal, full stick, 2 s) the
effect is smaller:

```
            eps 1e-5               eps 1e-10
            tool mm/s  ripple      tool mm/s  ripple      (ripple: mean tick-to-tick
ready x+       9.2     0.013         10.0     0.002        change in the tool's step,
ready x-      17.3     0.019         18.4     0.003        as a share of a full step)
ready y-      21.8     0.025         23.8     0.007
ready z+       8.7     0.013          9.4     0.002
mid   x-      14.9     0.027         15.8     0.002
mid   z-      21.8     0.034         22.9     0.001
```

These are the six moves with the most ripple at 1e-5. The other four had
less (0.002-0.012) and went the same way. y+ from the ready pose and y- from
mid, where no joint reached its ceiling, were unchanged (37.0 mm/s, no
ripple). So from where the arm is actually driven, the tight tolerance gives
3-9% more tool speed and a ripple of 0.007 or less instead of up to 0.034.
**The cost to watch is time:** one tick at eps 1e-10 took 10.7 ms (mid, x-)
against a worst of 1.5 ms at 1e-5, and the loop has 20 ms.

**It also explains part of an old open question.** `test_head_mode.py`'s
tilt test records that tilt "DOES NOT SCALE with the others", and names this
same eps and weight as a suspect. HEAD-mode tilt from the same home pose, 25
ticks: 1.69 deg of the 5.30 commanded at eps 1e-5 (32%), 2.50 deg at 1e-10
(47%). Part of it, then; not all.

**Not changed.** The eps is in every IK rung and every mode, and changing it
makes Normal 3-9% faster from the driving poses, which is the operator's
speed. It needs the full test suite, a worst-tick timing over a long run on
the station, and the operator watching it on the arm. HANDOFF item 6.

### 2026-10-07 - the operator drives: many joints at once is jerky, and the lead was chattering

The operator, after adding the Speed row: "it seemed jerky, and only smooth
when i controlled one joint at a time", and after driving again while it was
recorded: "it was the ones that control a lot of the joints at once that look
jerkey (so aim on move the head)".

**Recorded:** the relay ran with `--tap` (the station reuses a relay that is
already up, so nothing in the station changed), and
`scripts/teleop_stream_probe.py --listen` recorded the station's topics,
publishing nothing. About 2 minutes of driving, all at Normal, in JOINT_EDIT,
CARTESIAN and HEAD. The first recording caught no `/joy`: the panel publishes
it best effort and the recorder subscribed reliable, which never match
(`e2ee801` fixed it; the second recording has every input).

**Per move, from the servos' own positions** (joints 1, 2, 3, 6):

```
moves where...             joint speed (median)   still (median)   longest still (median)
one joint moves  (10)       10.4 deg/s              7%              122 ms
4-6 joints move  (19)        4.7 deg/s, many 0.4-3  30%              399 ms, often 1-5.8 s
```

A multi-joint move makes some joints creep, and creeping is what these
servos cannot do (entry "the servo bus during motion"): joint1 at 0.8-2 deg/s
stood still for 86-97% of a move, up to 5.8 s, then jumped; joint6 at 0.4-1
deg/s the same. One joint at a time runs at ~10 deg/s, which they follow.

**And the lead was making it worse.** Joint1's command against its position
through one stretch shows the lead (`4d64dbc`) switching itself: off at 1.20 s
(the command dropped 1.19 deg), on at 3.06 s (+1.21, and the joint lurched
0.44), off at 4.06, then on BACKWARDS at 5.26 s (-1.22) after a tiny back-step.
A joint creeping at ~0.25 deg/s sits on the first version's 0.01 deg a write
threshold, and with the lead off any motion set its direction at once. Across
the drive: **219 lead switches in 121 s, a ~1 deg goal jump on some joint
every 0.55 s.** The A/B of the morning used steady scripted holds, where it
rarely switched, and it looked like a clean win.

**Reproduced offline:** the recording holds the controller's commands to the
bridge, so the drive can be replayed through the bridge's real write path.
The committed version gave 154 lead jumps over the recorded part; with no
lead at all, 3 uneven steps.

**Fixed in `3b70f80`:** direction from the path's motion over the last 10
writes (0.4 s) - at least 0.15 deg to take or reverse the lead, at most 0.04
to drop it, no change in between - and the lead slides at most 0.3 deg a
write. Same replay:

```
                                         lead off   first lead   windowed, slid
uneven goal steps                            3          154            35
largest one-write change of the lead         -          2.40 deg       0.30 deg
dropped and retaken within 1 s               -           42            23
```

The 35 that remain are 0.3 deg slides, a quarter of the servos' dead zone.
A new test drives a staircase path at 0.25 deg/s: the first version switched
59 times, this one not at all. **Not yet driven on the arm.**

**What this does not fix:** slow joints still stick-slip with no lead at all.
The lever left for that is the servos' own tuning (HANDOFF item 4). And the
IK's tolerance staircase (entry "a staircase") is what makes slow joints creep
in steps, which is what tripped the first lead.

### 2026-10-08 - the second drive, with the new lead; and joint1's I gain, tried and put back

**The second drive** (`3b70f80` live; recorded as before - relay `--tap`
first, `teleop_stream_probe.py --listen`, then the icon). About 81 s of
input, all in HEAD mode: 6 moves at Normal, then 7 at Fast. Lined up against
the recording by matching move lengths (a 7.5 s clock offset, every move
within 0.1 s):

```
                                  first drive (old lead)   second drive (new lead)
lead-sized goal jumps             219 in 121 s (0.55 s)     27 in 41 s (1.5 s)
4-6 joint moves: still, median    30%                       16%
             longest still, med   399 ms                    201 ms
             lurches per joint    0.73                      0.49
```

The first drive mixed JOINT_EDIT, CARTESIAN and HEAD, the second was HEAD
only and partly at Fast, so this is a direction, not a precise effect. What
did not change: slow joints. Joint1 at 1.2-2.0 deg/s stood still 59-85% of a
move, joint6 at 0.7-2.3 deg/s 28-91%. Normal against Fast inside this drive:
median standstill 11% (4 moves) and 23% (7 moves) - different moves, so no
evidence either way that Fast helps.

**The I-gain trial** (`docs/mycobot-hardware.md` section 1 row 7), on the
operator's pasted go-ahead. Read first: every tuning register on every joint
matched the factory table - joint1 P 15, I 0, minimum startup force 0, dead
zone 3 counts (0.26 deg). So the ~1.2 deg the joints wait is not a dead-zone
setting; it is a soft P with no I against friction. Eleven non-tuning
registers differ from the table (13 on joints 4-5, 38 on joints 4-6, 81 on
all six), noted, untouched.

```
joint1                              I = 0             I = 1
stops short, 30 deg at 5 deg/s      1.00 / 1.09       0.56 / 0.39
a re-send helps                     no                0.56 -> 0.38
error needed to move it             1.00-1.34         under 0.56 / 0.39-0.64
aimed past, then ends short         0.65 / 0.92       0.03 / 0.04
comes back short                    1.14 / 0.97       0.70 / 0.70
1.5 deg/s: first motion out/back    894 / 1645 ms     607 / 1452 ms
1.5 deg/s: polls standing still     48 / 55 of 68     42 / 49 of 68
1.5 deg/s: lag out/back             1.16 / 1.27       0.55 / 1.43
```

I = 1 halves the shortfall and the error needed to move, and the joint
settled every time (the script reads only once it has been still 1.8 s;
whether it hummed was not asked). It does not cure stick-slip at 1.5 deg/s, and the return leg
lagged more than before: integral wind-up, the error stored on the way out
unwinding before the reversal. Teleop reverses constantly, so that matters.
**Put back:** written 0, read back 0, and a full read of joint1 afterwards
matched the read from before the trial in every register.

### 2026-10-08 - joint1's P gain, 15 to 25 and back

Since I = 1 lagged on reversals, P next: joint1's 15 is the softest on the
arm, and joints 4-6 run 25. Undo row 8 was written and committed (`8026eaa`)
before the write. P = 15 re-measured first, then P = 25, same tests:

```
joint1                                P = 15            P = 25
stops short, 30 deg at 5 deg/s        0.90 / 1.09       0.56 / 0.65
error needed to move it               0.90-1.34         0.56-0.90
aimed past, then ends short           0.73 / 0.83       0.38 / 0.47
comes back short                      0.97 / 1.05       0.62 / 0.79
1.5 deg/s: first motion out/back      893 / 1849 ms     653 / 1172 ms
1.5 deg/s: longest still out/back     833 / 1806 ms     602 / 1114 ms
1.5 deg/s: lag out/back               1.17 / 1.32       0.80 / 0.85
1.5 deg/s: polls standing still       45 / 57 of 68     45 / 48 of 68
1.5 deg/s: slips, median size (max)   11, 0.44 (0.62)   16, 0.35 (0.53)
```

About 40% better on every lag and shortfall, near the 15/25 ratio - the dead
zone behaves like friction over stiffness - and, unlike I, in both directions.
Slow stick-slip stays: the joint stands still as often, and its slips are the
size the I = 0 baseline's were (0.35 deg median), only more frequent. A guess
that stiffer P would shrink each slip was tested and is not supported.
**Put back:** written 15, read back 15, and joint1's full register read matched
the one before in every register. (`mycobot_servo_params.py` exits 2 whenever
any register differs from the factory table - here address 81, as it did
before any trial - so its exit code is not a failure signal.)

### 2026-10-08 - joint1's tuning, swept: P is the lever, and nothing removes the stick-slip

The operator, after the I and P trials: "it's really hard for me to tell the
difference... could you not try a bunch of different ones and see what looks
best?" So the measurements stand in for the eye. `mycobot_bus_probe.py
--tune` (`1b6c727`, rehearsed against a fake board for hunting, interruption
and a SIGHUP mid-sweep first) ran 16 settings of joint1 in one session, 3.2
minutes, factory first and last; undo row 9 written first (`0117fb6`). The
table is in `docs/mycobot-hardware.md` section 12, Finding 2. In short:

- the two factory runs differ by 10-20% - the noise floor;
- P 15 -> 40 improves every number steadily: longest standstill at 1.5
  deg/s 1.2 s -> 0.64 s, slips 0.50 -> ~0.25 deg, lag 0.92 -> 0.60 deg,
  ending short 1.07 -> 0.38 deg;
- D, I and the dead zone change nothing beyond the noise; startup force a
  little;
- joint1 is still stuck at 62-70% of its polls at 1.5 deg/s whatever the
  setting (76-79% at factory);
- none hunted; the script wrote the factory values back and read them back.

A side effect worth knowing: each setting starts where the last stopped, and
every return leg stops short, so joint1 crept 41.7 -> 52.1 deg over the
sweep. Nothing else moved.

### 2026-10-08 - the third drive, joint1 at P 32: measured fairly, the slow-joint stall rate did not move

Joint1's P was set to 32 and kept (undo row 10), and the operator drove
again. **The ROS recording missed it**: its 15-minute window was started
when the operator was told to drive, and the station only opened about 12.5
minutes later, so the window closed with idle panel input and no motion. The
relay's `--tap` kept running - the station was using it - and caught the
drive's 1,227 commands and the servos' positions, without inputs, mode or
speed. (It was stopped once the station had closed.)

**The per-move stillness used for drives 1 and 2 turned out to be unfair.**
In free driving the commands inside one "move" pause, wobble by hundredths of
a degree and reverse, so "the joint stood still" counted the operator's own
pauses: joints 2 and 3 came out "still half the time" at an average 13
deg/s. A measure that only counts poll intervals where the COMMAND moved,
by commanded speed, compares the three drives fairly:

```
servo stalled while its command moved      <2 deg/s    2-5 deg/s    >5 deg/s
joint1  drive 1 (old lead, P 15)              60%          12%          10%
joint1  drive 2 (new lead, P 15)              59%          19%          23%
joint1  drive 3 (new lead, P 32)              59%          25%          18%
joints 2, 3 (never retuned), drives 1-3     53-73%       16-33%        5-11%
```

**Commanded below 2 deg/s, a joint stalls about 60% of the time in real
driving, whatever the lead or joint1's P** *(2026-10-08: this measure
saturates there - a perfect servo would show no change on 30-75% of its
polls below 2 deg/s, from the 0.088 deg encoder step alone - so the 60% is
largely rounding; see the entry "a fourth session")* - which is why the operator saw no
difference. The controlled sweep's gains (shorter standstills, smaller slips)
are real but do not change how often a slowly commanded joint sticks. What
does is the commanded speed itself: ~60% below 2 deg/s, 5-25% above 5. The
lever left is keeping joints out of the slow band. The 2-5 and >5 columns
differ between drives for the untouched joints too, so they reflect how each
drive was driven (and the second lead's slides, which count as command motion
here), not the tuning.

### 2026-10-08 - a fourth session on the arm: many joints are not the cause, the IK tolerance is, D helps the servos a little

The operator asked for "a ton of testing on the physical robot", to treat
RViz and the joint states that feed it as an accurate picture, to consider D
gain "which is meant to dampen oscillation", and to remember that "a lot of
jerkyness happens when trying to control multiple joints at once". Midway they
added a rule that shaped everything after it: **"pid tuning of servos should be
separate from trying to solve other potential causes of jitter/error ... go
back to the original pid gains that came with the arm so you have a good
baseline."** Joint1 was put back from P 32 to the factory 15 (row 10 undone,
read back 15; a full read of joints 1-3 differed in that register only), and
every non-PID test below ran on factory gains.

**On "RViz is accurate".** On the real arm `/joint_states`, and so RViz, is
what `mycobot_bridge` SENT. So both were measured: the command stream (what
RViz draws) and the servos' own positions from the bus.

#### First, the old stall measure saturates below 2 deg/s

The third drive's "a joint commanded below 2 deg/s stalls ~60% of the time,
whatever the tuning" counted polls with no change in position. A servo reports
0.088 deg steps, polled every ~40 ms, so a PERFECT joint at 1.5 deg/s moves 0.68
of a step per poll and shows no change on about a third of its polls; at 0.5
deg/s, three in four. Pooled over 0-2 deg/s, much of that 60% is rounding, which
is one reason no tuning moved it. `scripts/mycobot_bus_score.py` (new) scores by
measures that do not saturate - roughness (RMS from a fitted line, or from a
0.48 s moving average for curved teleop moves), the longest freeze, slip size,
and for station runs the spread of goal minus position - each beside what a
perfect servo would show. The rounding floor for roughness is 0.025 deg.

#### Several joints at once does not make any joint worse

`mycobot_bus_probe.py --joint 1,2,3` (new) streams several joints together.
Each of joints 1, 2 and 3 was moved 4 deg out and back alone, then all three
together at the same per-joint speed, at 1.5, 3 and 7 deg/s, twice, factory
gains, lead on as the bridge leads. Steady roughness (deg) and longest freeze
(ms), means of 2 runs x 2 legs:

```
             1.5 deg/s                3 deg/s                  7 deg/s
           alone      together      alone      together      alone      together
joint1   0.075/230   0.080/230    0.078/103   0.064/ 90    0.013/46   0.012/47
joint2   0.171/421   0.181/440    0.099/167   0.115/158    0.039/47   0.036/47
joint3   0.088/233   0.088/260    0.081/121   0.089/140    0.046/44   0.055/64
```

**No joint is rougher for having company.** Joint2 at 1.5 deg/s while joint1
ran at 7: 0.154, against 0.171 alone. Speed is what decides it: 0.075-0.18 at
1.5 deg/s, near the rounding floor at 7. So multi-joint moves look jerky
because they make some joints go slowly, not because the joints interfere.
Joint2 is the worst: lifting it waits ~0.4-0.6 s to start and then moves
cleanly; lowering it starts at once and stick-slips (roughness 0.22-0.28,
freezes to 0.6 s) - gravity.

A run of the same block with joint1 still at P 32, before the baseline rule,
showed joint1 overshooting ~0.5 deg both ways: the lead (1.2 deg) is sized for
P 15's lag, and at P 32 the lag is about half that.

#### Dither does not help

`--dither A` adds +-A to every moving joint's goal, flipping every write. Joint1
at 1.5 deg/s: none 0.065-0.093, +-0.2 0.068-0.070, +-0.4 0.099-0.102, +-0.6
0.15-0.29 with a 632 ms freeze; flipping every second write, 0.082-0.095.
Joint2: no better, slightly worse. At 25 Hz writes the servos do not follow the
dither fast enough to leave static friction. Not built into the bridge.

#### A ratchet in my own test procedure, and the operator caught it

**The operator: "can you straighten the arm some. it is close to touching the
table".** It read joint2 -77.9 (the ready pose is -20), joint3 -70.5 (-50),
joint4 -35.7 (-20). Every probe run started from the pose it MEASURED and
commanded all six joints there; a gravity-loaded joint rests a little below its
goal, so each run asked for a little less. About 90 runs took joint2 down
0.5 deg and joint4 0.8 deg at a time, from the first run onwards. The arm was
lifted back at 7 deg/s, and `4e549ce` makes every probe run command a fixed
`--pose` and refuse if the arm stands more than 3 deg from it. The A1 and
dither runs above were taken during the drift, but each comparison is between
neighbouring runs a degree or two apart; the gain sweeps were thrown away and
re-run at the ready pose.

#### PID, as its own track: D helps a little; it does not show in teleop

Each sweep, from factory, 4 deg out and back at 1.5, 3, 7 deg/s, factory
values first and last (docs/mycobot-hardware.md s1 row 11). None hunted; each
joint was put back and read back. At the ready pose, with the fixed probe:

- **joint2** (factory P 32 D 8): D 64 the smoothest lowering, the others in
  between and noisy; P 50 D 40 cut the lifting start delay 642 -> 242 ms.
- **joint3** (P 32 D 8): nothing beyond the two factory runs' spread.
- **joint1** (P 15 D 20): D 40-64 a little smoother at 1.5 deg/s; P 40 D 40
  the smoothest but ~0.5 deg overshoot - the lead again.

D 64 against factory, alternated three times each (rough, deg):

```
                        factory (3 runs)       D 64 (3 runs)          change
joint1 1.5 out          0.084 0.077 0.096      0.058 0.058 0.055      -34%
joint1 1.5 back         0.086 0.085 0.094      0.072 0.079 0.090       -9%
joint1 3   out/back     0.071 / 0.090          0.054 / 0.065          -24/-28%
joint2 1.5 lifting      0.100 0.102 0.095      0.090 0.089 0.091       -9%
joint2 1.5 lowering     0.136 0.128 0.099      0.144 0.094 0.119       none
joint2 3   lowering     0.111 0.118 0.117      0.076 0.065 0.057      -43%
```

**So D does damp the slips, as the operator expected - by 9-43%, where every
D 64 run beats every factory run - but not the worst case (joint2 lowering at
1.5 deg/s), and everything stays well above the 0.025 floor.** Written onto
joints 1 and 2 for two station passes (row 12, put back after each), its
effect was inside the noise of the factory passes. The registers match
Feetech's STS layout (21 P, 22 D), so D is real; it is small at these speeds.

#### The station stack: the IK tolerance is the command-stream jitter

Ten passes of the real-arm stack (`run_robot.sh`, no GUI, relay `--tap`),
`teleop_stream_probe.py` holding x+, x-, y+, y-, z+, z- for 2.5 s each from the
ready pose, enclosure on, factory gains unless named. The command stream - the
bridge's frames, which RViz draws - by how much each step differs from the
one before:

```
                       teleop's points            bridge's frames (RViz)
                       mean   worst   backward    mean   worst
30% as shipped (x2)    29%    151%      0          7-9%   70-77%
30% Fast               28%    155%      0          11%    151%
30% D 64 (x2)          29%    149%      0          8%     74%
30% ik_eps 1e-10 (x2)   0%      3%      0          1%      3%
60% as shipped (x2)    24-27% 593-719%  45-46      7-8%   189-238%
60% ik_eps 1e-10        0%      2%      1          3%     217%
```

**`ik_eps:=1e-10` (the switch added in `743f57e`) removes the staircase of
Finding 4 on the real arm, reproducibly.** At 60% the bridge's worst jump stays
~200% either way - moves stopping at the enclosure, by the look of it, not
checked. On the servos, the spread of goal minus position for joints moving
over 5 deg/s halved at 30% (0.083 and 0.089 against 0.166 and 0.179) and did not
change at 60% (0.125 against 0.113-0.115). Slow joints stick-slip the same
either way - that is the servos.

It also changes speed. Joint3's goal steps on x+, per 40 ms write:

```
as shipped  0.42 0.43 ... 0.50 0.51 0.50 | 0.46 0.41 0.43 ... 0.38 ... 0.33 0.31
1e-10       0.43 0.44 ... 0.50 0.49 0.50 0.49 0.49 ... 0.49 0.49 0.49
```

As shipped, joint3 reaches its Normal ceiling (~0.51 deg a write, 12.7 deg/s),
then drops 18% in one write and sags - joint4's staircase forcing the ladder
to slow the move. At 1e-10 it holds the ceiling. So Normal reaches the speed it
was designed for, up to ~30% faster in the second half of that move: a change
the operator would notice.

Cost: teleop's points stayed at 20.0 ms (p99 20.9, worst 21.7) against 20.0
(p99 21.1-21.3, worst 21.8-22.2) as shipped. One controller-manager overrun
(10.6 ms of a 10 ms cycle, a second after startup) in 1 of 3 tight passes, none
in the other 7. With 1e-10 as the default, all 570 arm_teleop tests pass, in
81 s instead of 39 s.

**Fast speed does not help** (30%: 11% mean step change, worst 151%; servo
spread 0.229 against 0.166-0.179).

**One more thing the traces show, not yet tested:** a move's first three
writes run ~70% fast (0.72 against 0.43 deg), the stiction lead sliding in at
0.3 deg a write. For a joint commanded at 1.5 deg/s that is several times its
speed for 160 ms - a start-of-move lurch on every slow joint.

#### Where the arm and servos were left

The arm went back to its starting pose (`7.64 -13.88 -10.19 -23.55 5.27
101.42` against `8.61 -12.74 -9.49 -22.76 5.09 102.12`). **Every servo register
is factory, joint1's P included** - row 10 is undone, and whether 32 goes back
on is the operator's call. Refresh mode 1. No relay, no stack running.

### 2026-10-08, afternoon - gains again: D 100 helps joints 1 and 3 on the bench, not measurably in teleop

The operator, after driving joint1 P 40 and D 64 on joints 1 and 2: "i dont
think it would be a bad idea to keep testing gains, especially since the d
ajustment saw improvment". Approved: sweeps of P 15-50 and D 8-100 on joints
1, 2, 3 and 6 (hardware row 15), repeats of the best, up to 10 station passes.

**The arm was where the operator's drive left it** - joint4 at +112 deg - so
the ready pose took three moves (joints 2 and 3, then joint4 in two), checked
first by forward kinematics: the tool never went below the ready pose's 0.15 m.
All runs used the fixed `--pose` (11.77, -20, -50, -20, -13.53, 100.54). Each
sweep: 4 deg out and back at 1.5, 3, 7 deg/s, its current values first and
last. None hunted; every joint was put back and read back.

- **joint2** (now P 32 D 64): D 80 and 100 add nothing over 64; factory D 8 is
  rougher again (1.5 deg/s lifting 0.102 against 0.088-0.092; 3 deg/s 0.086
  against 0.043-0.062) - D 64 confirmed a fourth time. P 40 D 100: smoother
  lifting, rougher lowering.
- **joint1** (now P 40 D 64): ~40% smoother at 1.5 deg/s than factory P 15
  D 20 (0.051-0.066 against 0.088-0.096). D 100 the best; P 50 D 80 rougher
  at 7 deg/s.
- **joint3** (factory P 32 D 8): nothing up to D 64 this morning, but D 100
  helps.
- **joint6** (factory P 25 D 25): already at the encoder floor (0.025-0.036 at
  1.5 deg/s); nothing better. Leave it.

D 100 against the current setting, alternated three times each (rough, deg):

```
                     1.5 deg/s out/back        3 deg/s out/back          7 deg/s out/back
joint1 (vs D 64)     -7% / -21% (separated)    -11% / +9%                -56% (separated) / -28%
joint3 (vs D 8)      -22% / -30% (separated)   -18% / -36% (separated)   worse: 0.020 -> 0.051, 0.026 -> 0.033
```

"Separated": every D 100 run beat every run of the other. Joint3 at 7 deg/s
gets rougher, but 0.05 deg is twice the encoder floor, where the slow band is
four times it.

**Ten station passes** (ik_eps 1e-10, factory-default everything else),
current gains against D 100 on joints 1 and 3, alternated, at 30% Normal, 30%
Slow (both twice) and 60% Normal (once): **no difference beyond the noise.**
Joint6, never changed, moved between the two groups by up to 0.07 deg in
tracking spread, which is larger than any change on joints 1 and 3. As with
D 64 in the morning: clear on the bench, invisible in scripted teleop. The
operator's eye is the remaining judge.

Small drifts to know about: joint5 crept 0.7 deg over the probe runs although
every run commands it at the reference, and joint1 about 0.5 deg per station
pass from the moves themselves; the runner re-homed joints 2-4 between
passes. The arm was returned to where the operator had left it (within
0.7 deg), and a full register read matched the one after the morning's D 64
write, register for register: **joint1 P 40 D 64, joint2 P 32 D 64, all else
factory.**

## HANDOFF - where this stands, 2026-10-08 (updated after the fourth session)

**Why it jitters, in the order it matters:**

1. **teleop's commanded speed jumped between tick sizes 1, 1/2, 1/4 ...**,
   everywhere a joint was near its per-tick ceiling, and in cycles near the
   upright pose. RViz showed it because RViz draws the commands. **Fixed in
   `cartesian_teleop`** (entry "teleop's speed sawtooth").
2. **The servos' dead zone**: every joint waits for ~1.2 deg of error, trails
   by about that, stalls 0.2-1.4 s at each start and reversal, and stick-slips
   below ~2 deg/s. **Mitigated by the stiction lead in `mycobot_bridge`**:
   standstill share 39% -> 19%, lag 1.0 -> 0.25 deg on the real arm. Slow
   stick-slip remains. **The first lead chattered on slow joints in the
   operator's own driving - a ~1 deg goal jump every 0.55 s - and is replaced
   by a windowed, slid one in `3b70f80`, replayed but not yet driven**
   (entry "the operator drives"). This is why multi-joint moves look jerky
   and single joints do not: a multi-joint move makes some joints creep.
   **Measured over three drives (entry "the third drive"): commanded below
   2 deg/s, a joint stalls ~60% of the time whatever the lead or tuning;
   above 5 deg/s, 5-25%.** No software or servo setting tried changes the
   first number.
3. **The upright rest pose** is doubly singular and sits 5 mm through the
   enclosure's body ceiling, so from there most directions crawl. Not fixed.
4. **Measured 2026-10-08: the IK solver's stopping tolerance is the jitter in
   the COMMAND stream** - what RViz draws. With `ik_eps:=1e-10` teleop's
   points go from a 29% mean (151% worst) step-to-step change to 0% (3%),
   the bridge's frames from 7-9% (77%) to 1% (3%), and fast joints follow
   their goals twice as evenly. Switch added, default unchanged (entry "a
   fourth session").
5. **Several joints at once is not itself a cause** (2026-10-08): each joint
   is as smooth with company as alone at the same speed. Multi-joint moves
   are rough because they make some joints slow, and slow is where the
   servos stick-slip. D 64 damps that by 9-43% on the probe, too little to
   show in teleop; dither and Fast do not help.

**Waiting on the operator (2026-10-08), first:**

- ~~**Make `ik_eps` 1e-10 the default?**~~ **Done 2026-10-08, on the
  operator's word**, so they can drive it. It removes the command-stream
  staircase on the arm, holds teleop's 50 Hz and passes every test; it also
  lets Normal reach its designed per-joint speed (up to ~30% faster in parts
  of a move), and doubles the test suite's time. One controller overrun in 3
  tight passes against none in 7 is worth watching. `ik_eps:=1e-5` on
  `run_robot.sh` gives the old behaviour.
- ~~**Joint1's P: back to 32, or stay factory?**~~ **Joint1 runs P 40 since
  2026-10-08** (hardware undo row 13), the best P on joint1 in both sweeps,
  at the operator's request to drive it; joints 2 and 3 stay at factory 32.
  Expect joint1 to stop ~0.5 deg past its goal: its lead was sized for P 15.
- **Joints 1 and 2 run D 64 since 2026-10-08** (hardware undo row 14), the
  setting that damped slow slips 9-43% on them in the repeats; joint3 stays
  at factory D 8.
- ~~**To ask: how do the IK default, joint1 P 40 and D 64 feel when
  driven?**~~ **Answered 2026-10-08, the operator driving the station:**
  "wow, i think that is actually smoother. and i am confirming that faster
  speeds seem even smoother than slower speeds." The second half is what
  the bus measured (entry "a fourth session"): roughness is set by each
  joint's speed, near the encoder floor at 7 deg/s and worst below 2. Not
  recorded, so no numbers for this drive; and one scripted Fast pass, taken
  BEFORE the IK default changed, did not score better, so the eye and that
  pass disagree on Fast - a recorded drive at each speed level would settle
  it.
- **Afternoon gain tests done** (entry "gains again"): D 100 helps joints 1
  and 3 on the bench (joint3 -18 to -36% at slow speeds), joint6 needs
  nothing, joint2 is best at D 64; none of it measurable in scripted teleop.
  ~~**To offer: D 100 on joints 1 and 3 for the operator to drive**~~
  **Done 2026-10-08** (hardware row 16), on the operator's go-ahead.
  ~~**To ask: how it feels driven**~~ **The operator, driving it: "its hard
  to tell, but i dont think i likw it as much"** - than joint1 D 64, joint3
  D 8. The third time today a bench gain improvement did not carry into
  teleop (D 64 and D 100 in scripted passes, now D 100 by eye). **Undone
  on the operator's go-ahead**: joint1 back to D 64, joint3 to D 8, proved
  by a full read. One explanation, NOT tested: the bench moves one joint in
  a smooth line, while driving starts, stops and reverses constantly, where
  heavy damping may read as sluggish. A blind comparison (settings switched
  without telling the operator which) would separate taste from effect.
  **Then remade (row 17)**, the operator: "could you put it the way you
  just had it so i can test it again. its hard to tell". Second drive: **"honestly,
  they are super similar. but i think i like the one before this one every
  so slightly better"** - joint1 D 64 / joint3 D 8. That agrees with the ten
  scripted passes, which could not tell them apart either. With no
  difference to choose on, the setting nearer factory wins. **Row 17
  undone** on the operator's go-ahead, proved by a full read.
- **Next, if wanted:** keep rows 13-14 as the arm's standing settings (the
  operator's call; they are recorded as made, not kept); look at Slow, which
  puts the most joints in the slow band; shrink joint1's lead to its lag at
  P 40.
- **Next to test:** the lead sliding in at 0.3 deg a write makes every move's
  start a lurch for slow joints (entry "a fourth session", last part).

**Waiting on the operator, from 2026-10-07, in order:**

1. ~~**Look at it.**~~ **Answered by the operator's own driving:** jerky
   when many joints move (Cartesian, HEAD), smooth one joint at a time.
   **Driven again with the new lead on 2026-10-08**: lead jumps 0.55 s ->
   1.5 s apart, multi-joint standstill 30% -> 16% (entry "the second
   drive"). **Still to ask: how the second drive looked to the operator.**
2. **Where should driving start?** Options: the station moves the arm to a
   ready pose at startup (it would move on its own when the icon is opened -
   a decision, not a detail), or the operator presses HOME after setting a
   ready home, or the enclosure's ceilings are raised so upright is not
   against them. Each is the operator's call. **Decided 2026-10-11: HOME is
   the ready pose on the real arm** (`docs/mycobot-hardware.md` section 12,
   Finding 3). Moving there by itself is tied to turning the arm on from the
   GUI (section 13 there), not to opening the icon.
3. ~~**The arm's address.**~~ **Done later the same day, on the station's
   side** (`docs/mycobot-hardware.md` section 2, option 2). The arm stays on
   `192.168.50.2`, its group member's `laptop-direct` profile untouched; the
   OptiPlex's wired profile now also carries `192.168.50.220`, and `ros.env`
   points the icon at `.50.2`. Not yet launched from the icon.
4. ~~**Servo tuning for the slow stick-slip**~~ **The joint1 I-gain trial
   is done and undone** (2026-10-08): I = 1 halves the dead zone and the
   shortfall but not the stick-slip, and winds up on reversals. **P 15 -> 25
   was tried next and undone too**: about 40% less lag and shortfall in both
   directions, but slow stick-slip unchanged. Joint1 is back at P 15, I 0.
   **Then a 16-setting sweep** (entry "joint1's tuning, swept"): P is the
   only lever, steadily better up to 40; nothing removes slow stick-slip.
   **Joint1 now runs P 32, kept on the operator's choice (undo row 10)**;
   driven once, no measurable change in the slow-joint stall rate.
5. **Try the Speed row** (later the same day, entry "every joint timed").
   Slow and Fast have only been replayed. Slow is the one to watch for
   stick-slip; if it is jerky, its share in `SPEED_SHARES` goes up.
6. **A candidate smoothness fix, not made: tighten the IK solver's stopping
   tolerance** (entry "a staircase"). The exact rung's LMA eps 1e-5 to 1e-10
   took the ladder's ripple from up to 0.034 to 0.007 of a step, and gave 3-9%
   more tool speed, from the driving poses. It changes Normal and every mode,
   and one tick took 10.7 ms of the 20 ms budget, so it needs a long timing
   run on the station and the operator's eyes on the arm first.
7. **What is left to try, all the operator's call:** keep joints out of the
   slow band - Fast as the default speed, which raises every joint's speed
   by 1.35x, is the cheapest test, and a fair one now exists (the stall-rate
   table above); or accept slow-joint stick-slip as these servos' limit.
   Next recorded drive: start the recorder when the station is UP, not when
   the operator is told to start (entry "the third drive").

**State at this update** (2026-10-08, after the fourth session): the arm is
back at the pose it started that session in, nearly upright. **Every servo
register on every joint is factory except joint1 P 40 D 64 and joint2
D 64** (rows 13 and 14; rows 10, 16 and 17 undone; rows 11 and 12 made and undone, each proved by a read).
`ik_eps` defaults to 1e-10. Refresh mode 1. No relay, no stack running.

~~**State at this update** (2026-10-08, after the third drive): the arm is
where the operator left it. **Joint1 runs P 32 (undo row 10); every other
servo register on every joint is factory** - rows 7, 8 and 9 were made and
undone, each proved by a full read. Refresh mode 1. No relay, no recorder,
nothing of these sessions running. The OptiPlex's `192.168.50.220` on `eno1`
is saved in its wired profile.~~ Superseded by the paragraph above.

~~(after the speed run): the arm is upright at
`[-10.81, -7.20, -1.23, -3.51, 14.58, 103.44]`, refresh mode 1, no relay
running.~~ Superseded by the line above.

## Earlier HANDOFF - 2026-10-02 (updated after the stop-short run; see the one above first)

**Fixed, committed, and verified on the arm:**

| What | Commit | Evidence |
|---|---|---|
| Lag and freezes: never read while commanding | `bc71418` | 25 Hz writes, 0 stalls in a mixed sequence; operator: "way more responsive" |
| Startup homing (unseeded command interface) | `a9364e0` | write 0.0 Hz at activation with the arm 7-13 deg from home |
| Teleop outrunning the arm (velocity 0.37, scales x0.37) | `c096ea6` | no runtime latch |
| Ctrl-C now stops the relay on the arm | `e9a0c29` | nothing on 9000 two seconds after the station's ssh ends |
| Startup crash: seed from the read that proved the arm answers; -1 is never a limit | `5732b5d` | 10 of 10 launches seeded, no limit fallbacks |
| A stop signal always stops the bridge and restores refresh mode; connect bounded at 5 s | `c667965` | 10 of 10 stopped 0.2-1.4 s after SIGTERM, exit 0, refresh mode 0, relay free |
| The relay no longer loses the board's replies | `7506e51` | at one pose: get_angles unanswered 49% -> 0 of 906; bridge reads 2 Hz -> 15.0 Hz; startup 1.6-3.3 s -> 0.65 s; send_angles round trip p50 25.1 -> 9.9 ms; operator: "smoother than before and tracks better" |
| Refresh mode proved at startup; -1 never restored as a mode | `044cc0a` | 3 of 3 launches: mode read back as 1 first try, 0 restored on exit |

**Answered since the last update, no change needed:**
- **Reads during motion** still stall about 530 ms through the fixed relay,
  the same as over direct serial - when they come right after a command. A
  single read 0.15 s or more after one command never stalled, in 72 tries
  (entry "joint1's real speed"). Never reading while commanding (`bc71418`)
  stays. Whether the board answers late or not at all while moving is still
  unknown, and a raw capture during motion would need a motion command added
  to `scripts/mycobot_raw_serial.py`.
- **Judder:** the operator could not tell teleop's step stream from a single
  command (entry "the judder demo").
- **Speed: measured, and the operator keeps today's.** Joint1 does about 30
  deg/s at speed 20, not 21 (entry "joint1's real speed"). The operator: "i like
  the speed now". Nothing was raised. The comments that called 21 deg/s
  measured were corrected in `259e327`, with every value unchanged. **An
  adjustable speed is planned for later** - `docs/station-roadmap.md`, P5 - and
  that item lists what it will need. The base was confirmed bolted down
  (2026-10-01), so joints 2 and 3 can be measured when it is built.

**Open, in order:**

1. **The extended-pose run is DONE** (entry "leaned forward"). joint4 rests
   on its gravity side, and leaned out, the flange sits about 1 cm low
   (computed). **Open from it:** whether to close the loop at the end of a
   move, which matters for assisted mode and not for teleop. That is the
   operator's call.

   **The stop-short cases are DONE too** (entry "joints 2-5 beside RViz").
   A re-send never moves a joint. The joints wake at 0.3-1.2 deg depending
   on the joint, and gravity decides how far short each one stops.
   **Waiting on the operator:** what they saw in RViz against the arm for
   joints 2-5, the direction check that entry records.

2. **Leads from Elephant's own code** (`docs/mycobot-hardware.md` section 10,
   "three more things"). Each is a step for the operator to approve. In
   order of risk:
   - **Read the servo registers.** Read-only. The factory sets I = 0 and P
     15-32, which fits the stop-short and droop findings.
   - **Check whether the board acknowledges `set_encoders_drag`.**
     Motionless: send the current encoders back. Its per-joint speeds might
     get past the ~25 deg/s floor.
   - **Only then, any servo tuning change.** It is persistent, so it needs
     an undo row first. The row is `docs/mycobot-hardware.md` section 1,
     row 7, which is written but not made.

   The operator said "do all of the above" (2026-10-02). The permission
   system refused the assistant's first step even so, the read-only
   settings read. So these are run by the operator, or by the assistant
   once the operator has said, in words, that it may run these specific
   commands. With the relay up (`ssh er@192.168.0.184 '/usr/bin/python3 -' < scripts/jetson_relay.py`),
   from `~/arm_ws`:

   ```bash
   ~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py --save servo_params.json   # reads only
   ~/.venvs/mycobot/bin/python scripts/mycobot_drag_probe.py                            # nothing should move
   # the trial, one joint, and it puts the value back:
   ~/.venvs/mycobot/bin/python scripts/mycobot_shortfall.py --joints 1 --joint-degrees 30 --rate 5
   ~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py --set 1 23 1
   ~/.venvs/mycobot/bin/python scripts/mycobot_shortfall.py --joints 1 --joint-degrees 30 --rate 5
   ~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py --set 1 23 0
   ~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py --joints 1
   ```

   The first stop-short line is the same-session baseline. If I = 1 works,
   joint1's "short" should fall from 0.64-0.92 toward the 0.26 deg dead
   zone. Watch joint1 for hunting or buzzing while I = 1 is set.

3. **The shudder: fixed in `dd0c528`, and the operator has not yet judged it
   by eye.** The arm controller had been sawing back and forth (entry "the
   shudder, found"). The run that measured the fix was cut short, so the next
   step is a full GUI run with the operator watching. Check first that no other
   session is using the arm; CLAUDE.md says to wait for a reply. The earlier
   measurement command, kept for reference:

   ```bash
   source /opt/ros/jazzy/setup.bash && cd ~/arm_ws && source scripts/station_env.sh && python3 scripts/station_joy_timing.py --seconds 120
   ```

   Drive from the panel during the window, including long steady holds. If
   stalls line up with `/joy` gaps over 200 ms, the fix is in the station -
   send `/joy` from somewhere the drawing cannot stall - and NOT in
   `JOY_STALE_TIMEOUT`, which is a safety timeout.
4. **Servos 4 and 5's packets arrive corrupt at the Jetson** (side
   observation in "the board answers every read"). Probably the Jetson's copy
   of the bus rather than the servos; not pursued.

**For whoever tests next: stop a bridge by its own PID, and check the relay
before relaunching.** `ros2 run` does not pass SIGTERM on, and one orphaned
bridge makes every later launch fail in a different-looking way. Start the
relay exactly as before - the fixed parser is the default, and
`--vendor-parser` exists only for comparison.

```bash
ssh er@192.168.0.184 "ss -tnH state established '( sport = :9000 )'"   # empty = free
```

**State of the arm at this update (after the stop-short run):** the pose
was `[-2.19, 0.87, -9.22, 7.38, 4.83, 2.10]`, nearly upright. Refresh mode
0, read back from the arm by the script, and error code 0 at its last read.
The relay is stopped, and the Jetson's own `ss` shows nothing on 9000.
`ARM_HARDWARE=mycobot` is still set in this station's `ros.env`, so the
desktop icon drives the arm.

## Lessons from this investigation

1. **A counter is not a timeline.** "write 2.4 Hz" plus a running total led
   to "the bridge only manages 6 writes a second", which was false; a per-event
   trace showed every write on time. Trace before concluding.
2. **Measure what the operator feels, end to end.** Four fixes were each
   "verified" by a counter or a test while the operator still felt lag.
   `scripts/teleop_latency.py` - key down to RViz, key up to stillness - is
   the measurement that matched their experience.
3. **Read the vendor's code before designing around the vendor's hardware.**
   Elephant's relay has its reply check commented out, so it waits up to 0.5 s
   after every command; pymycobot's socket client re-sends on a 0.3 s timeout;
   and Elephant's own teleop never reads the arm while it moves. All three
   were sitting on the Jetson, and the operator had to suggest looking.
4. **Isolate the layer before blaming it.** Direct serial vs the relay
   (`scripts/mycobot_stream_timing.py`) showed the read stalls were the BOARD,
   not the relay - and that write-only streaming is flawless on both.
5. **A starting position that coincides with the value under test voids the
   test.** Three times today: the arm at the URDF home made "holds the home"
   and "holds the real pose" identical, twice, and the hand-straightened
   power cycle made a re-zero and a true read identical.
6. **Kill by PID; never by a pattern in a line that contains it; and count
   matches first.** The pattern `cartesian_telep[o]` spelled the wrong word,
   matched nothing, killed nothing, and two leftover nodes blocked the
   operator's launch. Separately, three self-matching kills hit my own shell.
7. **A passing check is not a guarantee about the next call.**
   `verify_readable()` passed; the read after it failed and crashed the node.
   On hardware that answers half its requests, every read needs its own
   failure path.
8. **Failure codes that look like data are poison.** pymycobot returns -1
   for a failed read, and -1 is a perfectly plausible-looking joint limit.
   Validate against what the hardware is known to be.
9. **Ctrl-C on a local ssh does not stop a blocked remote process.** It ends
   the session; the vendor server never notices. The relay now watches its own
   parent.
10. **The operator is part of the apparatus.** "What did you do to it?" is the
    cheapest question in the room and was asked last, once. Asked first since,
    it saved a wrong theory every time.
11. **A signal handler that raises is only as good as every `except:` between
    it and `main()`.** pymycobot's bare `except:` caught the
    `KeyboardInterrupt`, and the bridge ignored SIGTERM. Set a flag, and let the
    main loop read it.
12. **Kill the process that holds the resource, not the one you started.**
    `ros2 run` is a wrapper that does not pass SIGTERM on. Signalling it
    orphaned a bridge that then held the single-client relay, and nine
    relaunches failed behind it in three different-looking ways. Before the
    next launch, prove the old PID is gone and the relay has no client.
13. **Count by command before believing a rate.** "The board ignores half its
    reads" was true of `get_angles` and false of every other read on the same
    link. One aggregate number hid that the failures were specific.
14. **Raw means the wire.** "The board does not answer half its reads" came
    from bytes sent to the relay's socket, which still went through the relay's
    parser. The same frames written to the serial port, with nothing in
    between, were answered every time. A middleman you did not write is part
    of the device under test until you take it out.
15. **When the operator reports an improvement you did not aim at, test the
    explanation before repeating it.** "Smoother", after a fix to the read
    path, had two plausible stories: lost write acks, and failed reads
    blocking the write timer. Both failed against the 14:16 trace. The one
    that held was measured: every command got faster, 21 ms to 11 ms inside
    the relay.
16. **When a control disagrees, check the reference's method as well as the
    new one.** Speed 20 was the new speed method's control, expected at
    21 deg/s. It came out 30, twice, within 0.3%. The new method had been
    validated on a simulated arm first, and its samples sat within 0.27 deg of
    a line. The 21 came from a ramp fit that timed arrival through stalling
    reads. The reference was the thing that was wrong.
17. **When a measurement is superseded, fix every comment that quotes it,
    even when no value changes.** Three files called 21 deg/s "measured" after
    it was known to be 30. The operator kept the values, so only the comments
    were false - which is exactly how comments come to lie.
18. **Design the measurement before describing it to the operator.** The
    speed test was first offered as "read only after the arm has stopped",
    and that cannot time anything: it tells you where a move ended, not when.
    It was caught and corrected before anything ran, but only after the
    operator had agreed to it.
19. **Rehearse on a fake that is cleaner than the hardware.** The joint
    check had already run on the arm, more than once, before a perfectly still fake
    showed it could only start because the encoders flicker by a count. A
    fake as noisy as the arm would have hidden that. Code that depends on
    the hardware's noise works until the day the hardware is quiet.
20. **When a summary cannot say which, read the fullest record.** "others
    1.05" was true and could not say which joint. The relay's log had held
    every joint's every reading all along. Decoding it took one script and
    named joint4. That was cheaper than another run on the arm, and another
    run would only have produced the same summary again.
21. **A test that passes on a tick budget may be measuring speed.**
    `test_running_out_of_reach_is_not_the_wall` said the arm ran out of reach
    30 mm short of the wall. Run without a budget, it reached the wall - it had
    only been slow. Making teleop faster is what exposed it. Before trusting a
    "stops short of X" assertion, run it long enough to see whether it stops.
22. **The wire already carried the measurement.** Reads stall during motion,
    so for two days the arm's motion was inferred from the commands. The board
    polls every servo's position before every write, on the same serial line,
    and the relay had been throwing those bytes away. Keeping them gave an
    encoder trace of every move for free.
23. **Say what a display shows before trusting it as a sensor.** "RViz well
    captures the arm" was true only because RViz draws the commands, which made
    it the right place to look for command jitter - and the wrong one for servo
    stick-slip, which RViz cannot show at all.
24. **A fix validated on scripted input is validated on scripted input.** The
    stiction lead won its A/B on steady single-direction holds, and chattered
    in the operator's first real drive, where slow joints creep, pause and
    wobble. Recording the operator's own driving cost one passive recorder
    and found it in minutes; replaying that recording through the real code
    then made the fix testable without the arm. Record real use before
    calling a fix done.
25. **When the operator cannot see a difference, measure what the eye would,
    and then sweep.** "It's really hard for me to tell the difference" turned
    two hand-run trials into a 16-setting sweep scored from the servo bus in
    three minutes. It found the one lever (P), and the drive afterwards
    explained why the eye saw nothing: the thing it changes is not the thing
    that jerks.
26. **An average over someone's driving measures their driving too.** Per-move
    stillness counted the operator's pauses as servo stalls and made a drive
    look worse when it was only driven differently. Condition on the input:
    count a stall only where the command moved.
27. **A recording window started before the activity can end before it.** The
    third drive's recorder ran its 15 minutes while the station was still
    closed. Start recording when the thing to be recorded is up, or end it on
    the operator's word, not on a clock.
28. **Rehearse anything that writes to hardware against a fake that can be
    interrupted.** The tuning sweep's rehearsal showed a dropped ssh session
    would kill it before its `finally` - leaving a swept value on a servo. A
    SIGHUP handler fixed it, and a SIGHUP sent mid-rehearsal proved it, before
    the arm ever ran it.
29. **A test that starts from where the arm IS walks the arm.** Every probe
    run commanded all six joints at the pose it had just measured. Under
    gravity a joint rests a little below its goal, so 90 runs took joint2
    58 deg toward the table, half a degree at a time, and every run looked
    fine on its own. The operator saw it; no number did. Command a fixed
    reference, and refuse to start from anywhere else (2026-10-08).
30. **Check what a metric reads for a perfect device before trusting its
    floor.** "Stalls ~60% below 2 deg/s whatever the tuning" was measured
    with a still-poll count that a perfect servo would score 30-75% on,
    from encoder rounding alone. That is why nothing moved it.
31. **A test the operator asked to keep separate stays separate.** PID
    tuning and every other cause were measured apart, each other cause on
    factory gains. Joint1 at P 32 had been making the lead overshoot ~0.5
    deg, which a mixed test would have blamed on whatever else changed.
32. **Fit the measure to the motion.** A straight-line fit scored a teleop
    move's normal slow-down as 1 deg of "roughness", the commands' included.
    When the command itself scores rough, suspect the measure first.
33. **A background job started without job control ignores SIGINT, and
    cannot trap it.** The stack sat through `kill -INT` for 20 s; `kill
    -TERM` stopped it at once. Stop backgrounded launches with TERM.
    **Re-hit 2026-10-12, and TERM is not the whole answer for a launch.**
    `kill -TERM` to a backgrounded `ros2 launch` ended the launch itself
    (exit 143) and passed nothing on: its node ran on, re-parented,
    holding its port (`lidar.md` section 6). The rclpy node, backgrounded
    the same way on the Pi, DID catch `kill -INT` (exit 0, cleaned up):
    rclpy installs its own handler. Signal the node's own PID.
34. **Describe the arm's pose from its kinematics, not from joint angles
    added in your head.** "The tool points roughly upward" came from joints
    2-4 summing to ~0 and was given to the operator as a reason to stop an
    approved session. The operator: "seems close to level to me". FK said
    1° from level - the flange sits at a right angle past joint5. The same
    FK, run along the path, then answered the real question (the tool never
    dips below the ready pose's 0.15 m) in one command (2026-10-08).
35. **Read the pose before every planned move; the operator's driving
    leaves the arm anywhere.** The plan said "move to the ready pose" with
    the morning's start pose in mind; after the operator drove, joint4 was
    at +112° and the move needed 132°. Reading first caught it, and the
    probe's 90° cap would have refused it anyway.
36. **When a scripted test and the operator's eye disagree, record the
    operator.** One scripted Fast pass scored no smoother; the operator,
    driving after the IK change, found faster "even smoother". The two were
    not taken under the same settings, and only a recorded drive can say
    which holds.
37. **The tuning the lead was sized for is part of the lead.** LEAD_DEG
    was measured at factory P; at P 32-40 joint1's lag halves and the lead
    overshoots ~0.5 deg. Change a servo's P and the bridge's lead for that
    joint is stale.
38. **A bench win is a candidate, not a result; the drive decides.** Three
    times on 2026-10-08 a gain clearly better on the single-joint bench
    (every run beating every baseline run) was invisible in scripted
    teleop, and twice the operator could not feel it or liked it slightly
    less. The bench moves one joint in a smooth line; driving starts,
    stops, reverses and moves several at once. Use the bench to shortlist,
    and let the station passes and the operator choose.
39. **"No effect" is only as wide as the range tested.** "D does nothing on
    joint3" was true for 8-64 and false at 100. Write the range into the
    finding, and when the best value sits at the edge of a sweep, the sweep
    has not finished.
40. **Leave something unchanged in every comparison, and read it as the
    noise.** In the station passes joint6, never touched, moved between the
    two groups by more than the joints whose gains changed. That one number
    showed the comparison could not resolve the effect, without a single
    extra run.
41. **When two settings drive the same, keep the one nearer factory.** The
    operator, asked twice: "super similar", then a slight preference for
    the smaller change. Equal by measurement and by eye is a reason to
    change less, not more - fewer rows in the undo table, and nothing to
    explain to the next person who reads the servos.
42. **Restore what you found, not what you expect.** The station-pass runner
    put gains back from values typed into it; they were right only because
    the arm had not changed since. Once it had, its old `d64` option would
    have "restored" joint1 to 20 over the operator's 64. The bus probe reads
    the registers first and writes those back, and refuses if they are not
    what it was told to expect - that is the pattern for anything that
    writes a servo.
43. **Name every loaded joint in a move, even the ones that should not
    move.** `--goto` keeps unnamed joints at their measured angle, so each
    call is one step of the gravity ratchet (Finding 6): joint2 sagged
    1.3 deg over two calls on 2026-10-08 until the third named it. The
    fixed `--pose` cured the test runs; the goto still needs this by hand.
44. **The undo-row routine works; keep it boring.** Six servo writes on
    2026-10-08 (rows 13, 14, 16, 17 and their undos) each went: row written
    and committed, relay up, full read, write, read back, full read
    compared with the one before, relay down by PID. Every one ended with
    "identical, register for register" or exactly the registers intended,
    and every undo was one command already written down.
45. **A reply you cannot read is not no reply** (2026-10-12, the flexible
    gripper). The bridge's first gripper read was answered in ~9 ms - the
    relay log shows `fe fe 03 65 04 fa` out, `fe fe 03 65 fb fa` back - and
    pymycobot passed the 251 through as an int; it answered 255 on a later
    boot. The bridge counted anything outside 0-100 as "did not answer", so it
    never commanded the gripper and drew it open: the operator's "on screen
    does not match" and "unresponsive". Only pymycobot's -1 is no answer, and
    that one costs ~900 ms per call (measured against the fake relay), which a
    single-threaded bridge must never stream. Read the raw frames in the relay
    log before deciding the device is silent.
46. **The relay log's clock is wrong, so anchor it on an event you also
    logged with the station's clock.** The Jetson says 2024. The bridge logs
    its startup gripper read in station time, and that read is the last
    `0x65` frame in the relay log; one subtraction then puts every frame on
    the station's clock. With it, each release of the gripper control
    (`gripper_teleop`'s "stopped at N% open") was followed by the last command
    at the arm within ~250 ms, and the arm acknowledged each in ~4 ms - so
    the delay the operator saw is inside the arm, not the station
    (**superseded 2026-10-13**: the gripper itself was then timed starting
    within 0.04 s and stroking in 1.1-1.2 s, so neither side explains it -
    `docs/gripper-handoff.md`). The
    first anchor tried, the relay's first frame, belonged to an earlier
    connection: a relay can outlive a station restart.
47. **"HOME stopped working" was HOME with nothing to do** (2026-10-12).
    Every press after fitting the gripper logged `HEAD -> HOME`, then
    "reached the home pose" in the same second; the relay log's reads showed
    joints 1-5 within 1-2 deg of HOME since the last real HOME. A button that
    "does nothing" may be a button whose goal is already met: read teleop's
    log and the arm's own reads before suspecting the button.
48. **The resting pose rests ON the table.** In the proven park pose the
    model puts the flange 6.8 mm below the base's underside (the base's
    collision box starts at z 0): the folded wrist lies on the table, which
    is why it does not move when power is cut. So anything fitted below the
    wrist changes the park: the flexible gripper would go 73.5 mm into the
    table there, and has a pose of its own (`docs/gripper-handoff.md`).
49. **An out-of-range answer may be a signed byte** (2026-10-13, completing
    45). The flexible gripper's 251 and 255 were -5 and -1: held shut by
    hand past the firmware's closed, it read 250 (-6). pymycobot passes the
    one reply byte through unsigned. Before calling a number "not a
    position", move the thing past the end of its range and read again.
50. **`set_encoder` on the gripper servo releases it.** `set_encoder(7,
    1448, 20)`, below the firmware's closed, was acknowledged, moved
    nothing, and switched the servo's torque off (register 40 read 0); the
    jaws went loose and the board ignored reads for ~2 s. A normal
    `set_gripper_value` brings the torque back. The firmware's own
    calibration call, not a raw encoder target, is what moved "closed"
    (`docs/mycobot-hardware.md` s1, row 18).
51. **Two ways a relay outlived the session that started it** (2026-10-13).
    `ssh ... &` then `echo $!` inside a backgrounded tool call recorded a
    wrapper's PID: killing it left the `ssh`, and the relay, running. Use
    `echo $$ > pidfile; exec ssh ...`, so the recorded PID IS the ssh, and
    check `ps -o args -p <pid>` before trusting it. And do not test the
    relay's port with `echo > /dev/tcp/192.168.50.2/9000`: that sends a
    newline, which the vendor server logs as a broken frame:

    ```
    IndexError: list index out of range
    ```

    from `Server_280.py`, line 112, `if command[3] == 170:`. Harmless, but
    it lands in the relay log as an error. Ask the arm instead, as
    `scripts/arm_stack.sh` does: `ssh er@192.168.50.2 "ss -tlnH | grep ':9000 '"`.
52. **A status flag is not the motion** (2026-10-13). `is_gripper_moving()`
    said 1 within 0.04 s of every command; read while they moved, the jaws
    did not start for 0.13-0.2 s. "The gripper does not lag" went into a doc
    and a commit on the flag's word. CLAUDE.md's table of guesses has it.
53. **Read a write back during the NEXT command, not only after it.** The
    gripper servo's acceleration (servo 7, register 41) read back 50 right
    after it was written; the next `set_gripper_value` put 20 back before the
    jaws moved. Elephant's firmware writes it with every gripper command. A
    register write is proven only by a read taken while the thing it governs
    happens (`docs/gripper-handoff.md`; undo rows 19 and 20 in
    `docs/mycobot-hardware.md` s1).
54. **The board ignores a request that follows a gripper command too
    closely.** Requests 3, 5 and 7 ms after a `set_gripper_value` reply got
    no answer, 0.5 s lost each, which in the single-threaded bridge freezes
    the arm too; nothing 20 ms or later ever went unanswered (77 of 77).
    Twice in 136 station-path commands it was the bridge's own `get_angles`.
    Anything talking to the relay leaves 20 ms after a gripper command
    (`GRIPPER_QUIET_S`, `124961b`). What it looks like in the relay log:

    ```
    return datas: []
    ```

55. **A two-byte register read in two calls can tear.** Servo 7's position,
    low byte then high byte, once read 1786 between 1490 and 1561: the jaws
    crossed 1536 (0x600) between the two reads. `get_servo_data(7, 56, 1)`,
    the two-byte mode, returned only the low byte on this arm;
    `get_encoder(7)` gives the whole number in one call.
56. **An A/B is only as good as its baseline.** The first station-path A/B
    switched the send gap and the ramp speed live, but the same commit also
    sent the release at once, which nothing could switch off: "old" was not
    the old code, and the table understated the change. Make every part of a
    change switchable before the run, or say which part the baseline has.
57. **Never pipe a script that moves hardware into `head`.**
    `... | tee out.txt | head -60` ended a five-move gripper run after the
    second move: when `head` exited, the script died at its next print, and
    the move in progress went unrecorded. Harmless that time; a script whose
    restore step is not in a `finally` would have skipped it. Write to a
    file, then read the file.
58. **A rehearsal beside a live station: launch it yourself, stop it by its
    domain.** The station's own start stopped a rehearsal stack started with
    `run_robot.sh` on another ROS domain, and `run_robot.sh` refuses to start
    beside the station's. `ros2 launch` run directly on a private domain did
    neither; to stop it, signal only the launch's children whose
    `/proc/<pid>/environ` holds that `ROS_DOMAIN_ID`, then the launch.
    `ros2 param set` on the fresh domain said `Node not found` until given
    `--no-daemon --spin-time 3`.
59. **Slow is not unanswered** (2026-10-16, the flexible gripper). The
    bridge switched the gripper off for the run after any command slower
    than 0.5 s, a line set between the two cases measured: answered in
    ~9 ms, never answered in ~900 ms. The third case was never measured:
    pymycobot sends a call up to three times, so a dropped first try and an
    answered second took 0.53 s and returned 1. Twice in one morning the
    operator's gripper "randomly stopped responding". Judge a call by what
    it answered; a time limit between two measured cases says nothing about
    the cases between them. And the drop itself: a gripper command 3 ms
    after an ARM command's reply, the mirror of lesson 54
    (`docs/gripper-handoff.md`, `scripts/relay_log_drops.py`).
60. **Feel the arm before reading its computer** (2026-10-20). A morning
    of `FAILED_BOOT`, a stuck `nvgetty` and `return datas: []` was one
    wire of the gripper's cable out of its socket: the servo bus was down,
    and the arm was limp with the power on. Two power cycles and a getty
    stopped by hand changed nothing. The operator found it by looking.
    Limp with power on is the cheapest test there is
    (`docs/mycobot-hardware.md` s13, "A dead motor line looks like a slow
    boot").
