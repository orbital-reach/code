# Routing playbook: what to do when a routing run ends

For the session (or person) running Freerouting on the panel board. Every
run is watched by `watch_route.sh`, whose last line names a section
below. Follow it, then start the next run and its watcher, without waiting
to be asked. The history of every run, and why each setting is what it is,
is in `docs/control-panel-pcb.md`, "Layout traps" and "Routing runs":
read those first, and never repeat a run already in that table.

## Starting a run

```bash
cd <layout dir>      # 2026-10-26: the session scratchpad's layout/ folder
timeout -k 30 2700 java -Djava.awt.headless=true -jar <freerouting jar> \
  --gui.enabled=false -de <bottom-only .dsn> -do <out>.ses > <log> 2>&1; echo "EXIT $?" >> <log>
```

in the background (Bash `run_in_background`), then arm the watcher with
the Monitor tool, timeout 30 minutes, and re-arm it if it expires first:

```bash
pcb/tools/watch_route.sh <log> <out>.ses <tag> 15
```

`timeout -k` matters: one Freerouting build ignored SIGTERM and sat hung
for 10 hours. **Before every run, check the `.dsn` carries this board's
rules**: `grep -m1 '(via "' <dsn>` must say `Via[0-1]_2000:1000_um`, and
`grep '(class Power' <dsn>` must find the Power class. A board loaded
under any name but `pcb.kicad_pcb` gets KiCad's defaults unless a
`<name>.kicad_pro` copy sits beside it (runs 7 and 11 were wasted so). Freerouting 2.1.0's settings live in
`/tmp/freerouting/freerouting.json`; check `disable_analytics` is still
`true` before each run.

## Done

The routes file exists. Freerouting saying "0 unrouted" proves nothing:
run 5 said it and its file was missing pieces of 15 nets.

1. `finish_board.py <placed board> <out>.ses <routed board>`: imports the
   routes, sets every plated pad to remove unconnected layers, labels,
   pours.
2. `kicad-cli pcb drc --severity-all --schematic-parity --format json` on a
   copy beside the project file. Count `unconnected_items`, and the
   `shorting_items` and `clearance` violations.
3. **All three 0:** run `cleanup.py` with that report until it removes
   nothing, DRC again, render a picture, back up `pcb/pcb.kicad_pcb` and
   install the new one, commit, show the user.
   `evaluate.sh <placed board> <out>.ses <tag>` does steps 1 and 2 and
   prints the counts.
4. **Unconnected items:** first a repair run, `repair.sh <placed board>
   <out>.ses <tag>`, then `evaluate.sh <placed board> repair<tag>.ses
   <tag>r`: it keeps every wire and routes only what is missing, in
   seconds, and finished runs 16 (1 of 3) and 18 (its 1). If some are
   still left, check one broken net in the `.ses` itself (as on
   2026-10-26: a net in pieces, a via leading nowhere). If the file has the
   gap, the router wrote it broken: next attempt from the ladder, or the
   same placement changed a little (runs 17 and 18: which connections
   1.9.0 leaves moves with small changes). If the file is whole, the
   import lost it: that is new, so stop and report.

## Stalled, or No routes

The run will never finish (2.1.0 writes nothing until every connection is
routed). Stop it (TaskStop on the run's task) and look at the trend in the
watcher's line:

- **Fell fast, then flat at a handful:** a few connections cannot get
  through. More room, or a different router, not more time.
- **Still falling slowly when it stalled:** give the same run longer (a
  25-minute stall limit) once, then treat it as flat.
- **Never fell below about 20:** the setup is wrong (keepouts too large,
  as in run 2): check the `.dsn` before trying anything else.

Then the next attempt from the ladder.

## The ladder

In order; skip any already tried; record each in "Routing runs" from its
log, not from memory.

1. **Freerouting 1.9.0**, same `.dsn`. Both faults seen so far (missing
   wires, ignored pass limits) were in 2.x, and 1.9.0 is the version
   KiCad's own Freerouting plugin used for years. It runs on Java 17 and
   up (its classes are version 61):

   ```bash
   env -i HOME="$HOME" USER="$USER" PATH=/usr/local/bin:/usr/bin:/bin \
     XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0 XDG_SESSION_TYPE=wayland DISPLAY=:0 \
     XAUTHORITY="$(systemctl --user show-environment | sed -n 's/^XAUTHORITY=//p')" \
     timeout -k 30 2700 java -jar freerouting-1.9.0.jar -de <bottom-only .dsn> \
     -do <out>.ses -mp 100 -mt 0 -da -dct 0 > <log> 2>&1; echo "EXIT $?" >> <log>
   ```

   No headless flag: 1.9.0 is a window program at heart, and its window
   opens on the desktop. Hence `env -i`: from a VS Code shell a window
   program dies with `symbol lookup error ... __libc_pthread_init`
   (`docs/station-gui-testing.md` s4). It still checks online for a newer
   version; `-da` stops only its analytics. `-mt 0` turns its optimizer off, `-da` its
   analytics, `-dct 0` stops dialogs waiting. Its README does not say it
   exits after saving, so the watcher also counts a routes file unchanged
   for 2 minutes as done.

   Why, from Freerouting's issue tracker (2026-10-26): on 2.1.0 a board
   that "routes 100%" came out "littered with stubs of tracks that KiCad
   DRC throws errors about" (#523, closed unfixed); the command-line route
   returned a routes file missing a trace while the window app routed the
   same board fully (#433); `-mp` ignored in command-line mode (#376); and
   on one 2.x build (commit 4a0ae4b, not 2.1.0) the multi-threaded
   optimizer's output was "byte-identical to running no optimizer at all"
   (#811), which, if 2.1.0 is the same, argues against the optimizer as
   the cause of the missing wires.
2. **More room**: the board 175 mm tall to about 195 (the Hive's sheet
   allows about 200 on that side): more space inside the input groups and
   the 595/ULN2803 groups, where run 1 crossed holes most. Re-place with
   `make_board.py`, re-export, bottom-only, route with whichever router did
   best.
3. **Repair**: take a complete run whose file had gaps, keep its whole nets,
   and route only the broken ones (run 7 tried this on the 175 mm board and
   stalled at 5).
4. **Stop and report** after three new attempts without a clean board:
   what was tried and what each did, and the two manual ways on: the
   Freerouting window app (it can save at any point; load the bottom-only
   `.dsn`, never KiCad's own export), or the last few nets by hand in
   KiCad's router.
