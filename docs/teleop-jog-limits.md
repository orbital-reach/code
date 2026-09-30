# Why Cartesian jogging "hits a wall", and what was done about it

> STATUS: EMPIRICAL — measured on the WSL2 dev machine, September 2026.

*September 2026. Companion to `kinematics-fix.md` — that one was a bug in the
kinematic chain; this one is real geometry plus a control loop that handled it
badly.*

> ## ⚠ Which arm these numbers describe
>
> **Everything below was measured against `robot_model:=test_arm`** — the
> straight cylinder stack that was the only description when this was written.
> The project now defaults to `robot_model:=mycobot_280`, and the specifics do
> not carry over. The *mechanism* does; the joint and the numbers do not.
>
> | | test_arm | myCobot 280 |
> |---|---|---|
> | parallel pitch triple | joint2 + joint3 + **joint5** | joint2 + joint3 + **joint4** |
> | that joint's range | ±1.57 rad | **±2.62 rad** (was ±2.88 until 2026-09-30) |
> | summed jog, exact orientation | 1.883 m | 1.262 m |
> | summed jog, relaxation ladder on | 2.597 m | 1.829 m |
> | off-axis drift | < 0.8 mm | **< 0.01 mm** |
>
> Two differences worth internalising. **The wall is joint4, not joint5** — the
> myCobot's wrist is arranged differently, verified by
> `test_the_parallel_triple_is_joints_2_3_4` in
> `arm_teleop/test/test_mycobot_kinematics.py`. And with 140-165° of travel
> per joint instead of ±90°, the myCobot usually runs out of **reach** before
> it runs out of joint range. The ladder still earns its keep (+45%), but "9 of
> 12 directions wall up on one joint" is a statement about the test arm only.
>
> **Revised 2026-09-30, twice over.** The myCobot's joint limits are no longer
> a symmetric ±165°: they were read off the arm's own firmware and are now
> per-joint, with J2 at ±140°, J3/J4 at ±150° and J5 asymmetric at -155/+160°
> (`docs/mycobot-hardware.md` section 6). Measured either side of that change
> with `scripts/measure_jog_limits.py`, the summed six-direction range went
> **1.904 m → 1.894 m**: five directions bit-identical, and only `-z` moved,
> 0.4133 m → 0.4043 m. So the sentence above needs one correction — **`-z` now
> *does* end against a stop, on joint2**, which is the joint the firmware cuts
> hardest.
>
> Separately, **the 1.829 m in the table below is stale.** At `HEAD` before the
> limit change the same script measured 1.904 m, so the baseline had already
> moved ~75 mm for reasons unrelated to this work. Re-run the script rather
> than trusting the table; that is what it is for.
>
> **Do not re-derive these by hand.** Run
> `python3 scripts/measure_jog_limits.py [--model ...] [--no-relax]`, which
> replays the tick loop against whichever description is installed and takes
> its step ceiling from the URDF's own velocity limits. It reproduces the
> 2.597 m below exactly, which is what makes it trustworthy for the new arm.

## Symptom

Holding a jog key and having the EE stop dead, with no enclosure and nothing in
the way. Not a freeze — the node stays responsive and other directions still
work. Re-bending the arm makes the *same* direction work again, which made it
feel intermittent.

## It is not intermittent

It is a joint limit whose position depends on the arm's current wrist bend.

Two independent measurements agree:

1. Replaying `_tick`'s exact logic offline against the real `build_chain()` and
   URDF (chained target, 8-level bisection, `MAX_JOINT_STEP`, limit rejection).
2. A bounded least-squares solve on the KDL Jacobian that never touches the LMA
   IK, asking "what fraction of this commanded 2 mm can the arm deliver at all,
   inside its joint limits, with orientation held?"

`ee_bounds_min/max` default to ±10 m and never bind, so the enclosure clamp is
genuinely uninvolved.

## Mechanism

A translate command holds the EE's **full orientation** fixed —
`_candidate_target` only touches `cand.p`.

`joint2`, `joint3` and `joint5` all rotate about `y`, so

```
EE_pitch == joint2 + joint3 + joint5      (verified to 1e-9)
```

Holding pitch fixed pins `joint5 = EE_pitch − (joint2 + joint3)`. Reaching
anywhere changes `joint2 + joint3`, so **translating in any direction spends
joint5's ±1.57 range** until it hits the stop.

Holding one key from the home pose `[0, 0.1, 1.85, 0, 0.85, 0]` until motion stops:

| command | travel | wall |
|---|---|---|
| +x | 0.225 m | elbow singularity (joint3 → 0.004, cond ≈ 3947) |
| −x | 0.198 m | **joint3** at +2.5 (elbow folded) |
| +y / −y | 0.420 m | **joint5** at 1.57 |
| +z | 0.198 m | **joint5** at 1.57 |
| −z | 0.423 m | **joint2** at −1.57 (shoulder) |
| roll / pitch / yaw | 38–156° | **joint5** at 1.57 |

**joint5 is the wall in 9 of the 12 directions.**

There is no escape branch. A 4000-seed global IK search finds **exactly one**
in-limit solution for the home EE pose — `joint2 ±1.57` and `joint5 ±1.57`
together rule out both elbow-down and wrist-flip. The arm cannot unwind itself;
only the operator can.

## Why re-bending frees it

joint5's budget is `EE_pitch − (joint2+joint3)`, so changing EE orientation
changes the budget. Same start point, same `+z` command:

| first do this | joint5 after | then +z travels |
|---|---|---|
| pitch EE up 1.0 s | 1.406 | **0.048 m** |
| nothing | 0.850 | 0.198 m |
| pitch EE down 2.0 s | −0.485 | **0.418 m** — 8.7× further |

## What the control loop got wrong

- **The bisection ladder cannot help against a limit wall.** It shrinks the step,
  not the direction. Worse, LMA's returned joints scatter ~1e-3 rad between
  solves while the remaining headroom was 4.2e-4 rad, so *all 8 levels were
  rejected on solver noise* — the smallest (a 0.0156 mm step) by 9.75e-5 rad.
  The arm stopped ~0.02° short of the real limit.
- **All-or-nothing rejection.** One out-of-range joint discarded the whole
  solution. A diagonal `+x`&`+z` died at tick 75, abandoning the `+x` component
  that alone had 47 ticks left.
- **No diagnosis.** A throttled warning naming neither the joint nor the escape.

`MAX_JOINT_STEP` never fired in any run — it was not implicated.

## The fix

`cartesian_teleop._tick` now runs two nested ladders. The inner one is the
existing step-size bisection. The outer one, `ORIENTATION_RELAXATION`, retries
with progressively looser orientation weights **only after the exact solve has
failed at every step size** — trading wrist angle for continued motion along the
commanded line. Plus `LIMIT_CLAMP_TOL`, which clamps rather than rejects inside
LMA's own convergence scatter.

Two details that matter:

- **Per-tick slip cap** (`MAX_ORIENTATION_SLIP`). Without it a relaxed solve
  dumps tens of degrees of wrist angle into one 20 ms tick.
- **Orientation resync on relaxed steps.** Carrying the missed orientation
  forward leaves a debt the next exact solve must repay, which fails, which
  relaxes again. Measured: 25.65° of orientation leaking into an ordinary
  mid-workspace jog. Resyncing holds that to 0.56°.

Summed straight-line jog range from home: **1.883 m → 2.597 m**, off-axis drift
under 1 mm, mid-workspace tracking unchanged. Verified live on the stack: a 14 s
`+z` hold travels **0.442 m** against 0.198 m before, with **0.00 mm** of
off-axis drift (offline asymptote is 0.512 m — it is still creeping at 14 s).

## The price: orientation drift is one-way

Giving up wrist angle is not undone by jogging back. Measured, `+z` to the wall
then `-z` for the same duration:

| | reached | returned to | EE orientation vs home |
|---|---|---|---|
| exact only (before) | z = 0.390 | z = −0.231 | **0.3°** |
| with the ladder | z = 0.531 | z = −0.204 | **28.2°** |

So the arm goes further but comes back pointing somewhere else, and nothing pulls
the orientation back on its own. That is inherent to trading orientation for
reach; the operator re-aims with the rotation keys. If this becomes annoying in
practice the fix is a "restore commanded orientation when there is slack"
behaviour, not a smaller ladder.

**It is not a trap.** Jogging `+z` to the wall and then `-z` parks the arm in a
corner with `joint2` and `joint5` both at +1.57. From there 8 of the 12
directions still move — `+x`, `+y`, `-y`, `+z`, roll (30.8° in 2 s) and yaw
(13.7°); only `-x`, `-z` and pitch are blocked. The advice in the hold message
("rotate the end effector") does work there.

## Alternatives measured and rejected

| approach | summed range | why not |
|---|---|---|
| widen joint5 to ±2.6 | 2.626 m | +1% once the ladder exists; promises servo travel the hardware may not have |
| slide along the limit | 3.102 m | +65% but drifts up to **313 mm** off the commanded line — bad jogging feel |
| pin pitch (`GROUND_PARALLEL`) | 1.966 m | pinning only *moves* the wall |
| pin pitch (`GROUND_PERP`) | 1.624 m | **worse than doing nothing** |
| **relaxation ladder** | **2.597 m** | shipped: biggest gain that keeps the line straight |

That `GROUND_*` row is worth keeping in mind for the orientation-lock work in
`CLAUDE.md`: those modes are an ergonomics feature, not a workspace feature.

## Corrections to earlier claims

**The whole document is now scoped to `test_arm`** — see the banner at the top.
It was written when that was the only arm, so it says "this arm" throughout and
means the cylinder stack. `MAX_JOINT_STEP`, referenced below as a flat 0.04 rad
constant, no longer exists either: the per-tick step ceiling is now derived per
joint from the URDF's `<limit velocity=...>`, because the two arms have
different velocity limits (2.0 vs 1.0 rad/s) and a module constant silently
became wrong for one of them.


`arm.urdf.xacro` stated the summed six-direction jog range was 1.786 m at both
`joint5 ±1.57` and `±2.6`, concluding the widening "bought nothing". The
conclusion stands; the numbers did not. Re-measured: 1.883 m and 1.992 m before
the fix, 2.597 m and 2.626 m after. Corrected in place.

## Regression guard

`arm_teleop/test/test_kinematics.py`:

- `test_ee_pitch_is_the_sum_of_the_three_pitch_joints` — the identity the whole
  diagnosis rests on. If a future wrist breaks it, the reasoning in
  `ORIENTATION_RELAXATION` no longer describes the arm.
- `test_holding_orientation_exactly_walls_up_on_joint5` — the wall is real.
- `test_relaxation_ladder_gets_past_the_wall_without_leaving_the_line` — the fix
  works *and* still tracks the commanded line, which is what separates it from
  the sliding approach.

```bash
colcon test --packages-select arm_teleop && colcon test-result --verbose
```

## Quick diagnostic for next time

The node now tells you directly:

```
holding: joint5 is at its upper limit (+1.57 rad). Rotate the end effector
(u/o, i/k, j/l) to free it - this arm has a single IK branch, so it cannot
unwind itself.
```

If instead you see `giving up wrist angle to keep moving`, the arm is past the
exact-pose wall and deliberately trading orientation for reach.
