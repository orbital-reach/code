# The demo laptop: the control panel and the screen arm, away from the trailer

> **STATUS: EMPIRICAL, from 2026-10-24 on the laptop** (the two dated
> entries below), except where a line says ESTIMATED. Written the same day
> on the OptiPlex as intent, before anything had been done on the laptop. What it relies on is built
> and tested on the OptiPlex: the panel's driver (D-047) and the station
> starting the panel's program over SSH (D-048, `c2aa30e`). Not yet tested
> anywhere: a direct cable, the Pi's fallback address, and the station
> starting the panel with a key installed. When a step here has been run,
> say so in this banner, with the date and what was seen.
>
> **2026-10-24, on the laptop (`orbitalreach-latitude`):** section 2 step
> 1 and section 3 steps 1, 2, 3 and 5 done. The checkout was already at
> `dc6988d`, level with origin. Step 1 as first written failed (`Failed to
> find ... arm_interfaces/share/arm_interfaces/package.sh`): the laptop's
> install dated from 2026-10-07, before `arm_interfaces` existed, so the
> whole workspace was rebuilt with `--symlink-install`, the mode found (10
> packages). The Ethernet port is a USB adapter, `enx00e05c0a2709`; Wi-Fi
> is on 192.168.1.x, so no clash. `--check` said `arm: mock`, `dds
> profile: none`, `control panel: .../panel.toml`.
>
> **Later the same day, with the Pi on the cable** (user approval pasted):
> section 2 step 2 and section 3 step 4 done, both over the Pi's IPv6
> link-local address, since before the change it had only `169.254.194.57`
> (section 5, last row). The Pi is Raspbian 11 (bullseye) and runs dhcpcd,
> not NetworkManager. Its `authorized_keys` held no key before this
> laptop's, so the OptiPlex has none there either. After a reboot on the
> cable the Pi took the fallback, from its own boot log
> (`journalctl -b -u dhcpcd`, seconds since its kernel started): carrier
> 39.3 s, `selected profile panel_fallback` 44.5 s, `using static address
> 192.168.0.73/24` 49.4 s. So dhcpcd waited about 5 s, not 30. Time from
> power-on is still not measured. **Found: `panel-direct` did not survive
> the Pi rebooting** (section 4); with the user's choice it now connects
> by itself, and through a second Pi reboot the adapter stayed on it and
> `.73` answered 76 s after `sudo systemctl reboot` (shutdown included).
> Then the station, started from its icon with the Pi already up:
> `panel_driver` found port 9200 not answering, started `panel_sender.py`
> over SSH with this laptop's key, and logged `connected` 4.0 s later; the
> Pi's log said `client 192.168.0.221 connected`, 50 lines a second.
> Switch 5 (`t5`, button 4 of `/station/panel/joy`) read 0 until the user
> flipped the switches again, then 1 (02:35:04 laptop time). The on-screen
> MISSION LOG said CONTROL PANEL ON, and the user drove the screen arm
> from the panel (both seen by the user, not the session). Not measured:
> power-on to CONTROL PANEL ON in one run.

**If you are a Claude session on the spare laptop, the user's request is
to set this laptop up for the demo below.** Read this whole file first,
then CLAUDE.md's rules on git and on the user's approval. Section 6 lists
the ones that matter here.

## 1. What the demo is

Children drive the arm on the screen from the physical control panel, the
prototype. The real arm, the cameras and the trailer stay behind. The
whole setup:

- **the spare laptop**: Ubuntu 24.04 and ROS 2 Jazzy, a checkout of this
  repo at `~/arm_ws`, running the station with a **mock** arm;
- **the panel's Raspberry Pi 1** (a teammate's, user `pi`, factory
  password `raspberry`), plugged into the laptop's Ethernet port with one
  cable. No router.

How the panel reaches the screen arm (`docs/control-panel.md` s9, D-047,
D-048):

```
panel Pi: panel_sender.py --TCP 9200--> panel_driver --/station/panel/joy--> station GUI --/joy--> screen arm
             ^-- piped in over SSH by panel_driver whenever port 9200 does not answer
```

So the order things are switched on does not matter. The station starts
the panel's program once both are up, and the log then says CONTROL
PANEL ON (with switch 5, the bottom one, on).

## 2. Before starting: two things that must already be true

1. **This laptop has the work.** It was committed on the OptiPlex, and
   only the user can push: an assistant may commit, never push (CLAUDE.md,
   "Git across the two machines"). Check after `git pull`:
   ```bash
   cd ~/arm_ws && git pull && git log --oneline -1 -- src/arm_station/arm_station/panel/starter.py
   ```
   No output means the push has not happened: ask the user to push from
   the OptiPlex. **Never copy files over instead.**
2. **The Pi has a fallback address.** On a direct cable nothing hands out
   addresses, so the Pi needs one to use when no DHCP server answers:
   192.168.0.73, the one the trailer's router gives it. Check on the Pi:
   ```bash
   ssh pi@192.168.0.73 'grep -n panel_fallback /etc/dhcpcd.conf'
   ```
   Done 2026-10-24 from the laptop, and seen working (the banner above).
   If it is missing, it is a change to the teammate's Pi (the teammate
   agreed). Ask the user for approval as pasted text before making it
   (section 6). The change, its backup and its undo:
   ```bash
   sudo cp /etc/dhcpcd.conf /etc/dhcpcd.conf.bak-2026-10-24
   sudo tee -a /etc/dhcpcd.conf <<'EOF'

   # arm_ws D-048: with no DHCP server (a cable straight to a laptop), take
   # the address the trailer's router gives. Undo: restore
   # /etc/dhcpcd.conf.bak-2026-10-24, or delete these lines, and reboot.
   profile panel_fallback
   static ip_address=192.168.0.73/24

   interface eth0
   fallback panel_fallback
   EOF
   ```
   It only applies when no DHCP server answers, so the Pi behaves the same
   in the trailer. To check this change, plug in the direct cable, reboot
   the Pi, and ping it.

## 3. Setting up the laptop, once

1. **Build** the station package, in the mode it was built in before.
   *Since D-081 (2026-11-30) the icon does this at its first start, and
   after every `git pull` that changes `src/`: the whole workspace, always
   with `--symlink-install`, so a laptop whose `arm_station` was a copy
   becomes symlinked then. The step below still works, and is the way to
   see a build's errors before the demo rather than at it.*
   ```bash
   cd ~/arm_ws && source /opt/ros/jazzy/setup.bash && colcon build --packages-select arm_station
   ```
   If it fails with `Failed to find the following files:` naming another
   package, the laptop's install predates that package: build the whole
   workspace instead, `colcon build --symlink-install` (2026-10-24). Check
   the mode first: an `arm-station.egg-link` under
   `install/arm_station/lib/` means symlink.
2. **An Ethernet connection for the direct cable.** Find the port's name
   with `nmcli device` (something like `enp0s31f6` or `eno1`), then:
   ```bash
   nmcli connection add type ethernet ifname <port> con-name panel-direct \
     ipv4.method manual ipv4.addresses 192.168.0.221/24 ipv4.never-default yes \
     ipv6.method link-local connection.autoconnect yes \
     connection.autoconnect-priority 10
   ```
   It comes up by itself whenever that port has a link, ahead of
   NetworkManager's own `Wired connection 1` (priority -999), so a Pi
   reboot cannot knock it off (section 4, the trap). The cost, chosen by
   the user on 2026-10-24: that port no longer asks for DHCP anywhere, so
   on an ordinary wired network run `nmcli connection up 'Wired connection
   1'`. On this laptop the port is a USB adapter, kept for the panel. Wi-Fi
   keeps the internet. `.221`, not the
   OptiPlex's `.220`, so it cannot clash if this laptop is ever on the
   trailer's router. Undo: `nmcli connection delete panel-direct`.
   **A different USB adapter gets no address** (2026-11-21): `panel-direct`
   is tied to its adapter by name (`enx00e05c0a2709`). Another adapter
   (`enx00e04c6871d6`) fell to `Wired connection 1`, which asked the cable
   for DHCP for its 45 s, gave up, and left the port with no address at
   all, IPv6 link-local included. A copy for the second adapter:
   `nmcli connection clone panel-direct panel-direct-2`, then
   `nmcli connection modify panel-direct-2 connection.interface-name <its name>`
   and `nmcli connection up panel-direct-2`. It came back by itself after
   every Pi power cycle that evening. Undo: `nmcli connection delete
   panel-direct-2`.
3. **Where the panel is:** `~/.config/arm_station/panel.toml`:
   ```toml
   host = "192.168.0.73"
   port = 9200
   ssh_user = "pi"
   ```
   `ssh_user` is what lets the station start the panel's program itself.
4. **This laptop's SSH key on the Pi**, with the cable in, the connection
   up and the Pi on:
   ```bash
   ssh-copy-id pi@192.168.0.73        # the password is raspberry
   ```
   It installs a key on the teammate's Pi, so the user runs it, or
   approves it as pasted text (section 6). Without it, the station's log
   says `Permission denied (publickey,password)` and the panel stays off.
   Check: `ssh -o BatchMode=yes pi@192.168.0.73 true && echo KEY OK`.
5. **The station's own check**, which starts nothing:
   ```bash
   ~/arm_ws/scripts/run_station.sh --check
   ```
   It must say:
   - **the `arm` line: `mock`.** The real arm must never be configured on
     this laptop.
   - **the `control panel` line: the `panel.toml` above.**

   The `dds profile` line should say none. Even a copy of the OptiPlex's
   would do no harm: `station_env.sh` uses a profile only while every
   address it names is up on this machine, and the OptiPlex's `.220` never
   is here.

## 4. On the day

1. Plug the cable between the Pi and the laptop.
2. Check `nmcli device`: the adapter's line says `panel-direct` (it
   connects by itself; if not, `nmcli connection up panel-direct`).
3. Power the Pi, and start the station from its icon, in either order.

   **Trap, 2026-10-24:** `panel-direct` goes down whenever the cable's link
   drops, and the Pi powering on or rebooting drops it. When the link
   comes back, NetworkManager brings up its own `Wired connection 1`
   (DHCP, stuck at `connecting (getting IP configuration)`) instead, and
   the laptop no longer has `.221`. Seen: a Pi reboot after step 2, then
   ten minutes of no answer from `.73`, until
   `nmcli connection up panel-direct` again. Fixed the same day by letting
   `panel-direct` connect by itself at a higher priority (section 3, step
   2). If it ever happens again, `nmcli device` shows it.
4. Switch 5 on. The MISSION LOG then says **CONTROL PANEL ON**. How long
   after the Pi gets power: within about a minute and a half, ESTIMATED.
   Measured on 2026-10-24 in pieces only: a Pi reboot to `.73` answering,
   76 s; the Pi's own boot log, the fallback address 50-55 s after its
   kernel started (dhcpcd waited 5 and 11 s for a DHCP server, two boots);
   the station starting the panel's program to `connected`, 4.0 s.

What each control does: `docs/control-panel.md` s9, "What each control
does".

Afterwards nothing needs undoing. To use the adapter on another wired
network: `nmcli connection up 'Wired connection 1'`.

## 5. When the panel does nothing

Work down this list:

| Check | What it says |
|---|---|
| `ping 192.168.0.73` | No answer: the Pi is off or still booting, the cable is out, `panel-direct` is not up, or the Pi has no fallback address (section 2) |
| `tail /tmp/arm_station_panel.log` | The driver. `Permission denied`: no key (section 3, step 4). `No route to host`: as for ping. `connected`: the link is fine, so check switch 5 |
| `ros2 topic echo --once /station/panel/joy`, after `source scripts/station_env.sh` and `source install/setup.bash` | `buttons` index 4 is switch 5 (`t5`, `resources/gamepads/panel.yaml`): 0 is off, and the panel does nothing. On 2026-10-24 it read 0 with indices 0-3 at 1, until the user flipped the switches again |
| `tail /tmp/arm_station_panel_pi.log` | What the Pi's program printed, if the station started it. `port 9200 is taken`: another copy is already running there (harmless) |
| `ps -C panel_driver` | Nothing: there is no `panel.toml`, or the station is not running |
| `ping -6 -c3 ff02::1%<port>`, then `ip -6 neigh show dev <port>` | Finds the Pi with no IPv4 address at all: every Linux host answers this. A `b8:27:eb:...` MAC is a Pi; `ssh pi@<fe80 address>%<port>` reaches it. Needs `ipv6.method link-local` on `panel-direct` (section 3, step 2). How the fallback was installed, 2026-10-24 |

## 6. Rules that matter on this laptop (from CLAUDE.md)

- **Commit, never push.** The user pushes. Never copy source files between
  machines: git only.
- **Changes to the teammate's Pi need the user's approval as text they
  paste,** not a menu click: write out exactly what will change, end the
  turn, and wait. Installing a key or editing `/etc/dhcpcd.conf` counts.
  The OptiPlex session's attempt at the key was refused by the permission
  check until then.
- **No real arm here.** `--check`'s `arm` line says `mock`, always.
- **The Pi still has its factory password.** That is fine on a direct
  cable, but it must change before the Pi joins any network with other
  people on it.
- **Write down what happened.** The first rehearsal is the evidence that
  D-048 (`docs/station-decisions.md`) and `docs/control-panel.md` s9 are
  waiting for: whether the Pi took its fallback address, how long until
  CONTROL PANEL ON, and anything that went wrong, dated. Update this
  file's STATUS banner too. Commit on the laptop; the user pushes.

## 7. Lessons (2026-10-24, the first setup)

What went wrong, or nearly did, setting the laptop up and the Pi on its
cable. None of it reached the teammate's Pi beyond the two approved
changes.

- **"The Pi does not answer" was the laptop.** After the Pi's first
  reboot a timing loop pinged `.73` for ten minutes and got nothing. The
  Pi had taken `.73` 49 s into its boot (its own log); the laptop had lost `.221`, because
  the reboot dropped the link and NetworkManager brought up its own
  profile instead of `panel-direct`. `nmcli device` showed it:

  ```
  enx00e05c0a2709  ethernet  connecting (getting IP configuration)  Wired connection 1
  ```

  A connection set not to come up by itself also does not come BACK by
  itself, and the far end restarting is enough to drop it. Check your own
  end of the cable before the other one. Fixed with autoconnect at a
  higher priority (section 3, step 2).
- **A machine with no address can still be found, and named before it
  is sent a password.** The Pi had only `169.254.194.57` before its
  fallback was installed, and the laptop had no `avahi-resolve`.
  `ping -6 ff02::1%<port>` (every Linux host answers) found its
  link-local address, and `ip -6 neigh` gave its MAC, `b8:27:eb:...`, the
  Raspberry Pi Foundation's prefix. Both changes were then made over that
  address (section 5, last row).
- **`ssh-copy-id` with no terminal to type the password into.** An
  assistant's shell has none, and there was no `sshpass`. OpenSSH 8.4 and
  later take it from a helper: a two-line script that echoes the password,
  kept in the session's scratchpad (mode 700) and deleted straight after:

  ```bash
  SSH_ASKPASS=<helper> SSH_ASKPASS_REQUIRE=force DISPLAY=:0 ssh-copy-id -o StrictHostKeyChecking=accept-new pi@<address> </dev/null
  ```

  Then prove it with `ssh -o BatchMode=yes`, which refuses to ask for a
  password, and read `authorized_keys` to see what went in.
- **The Pi's clock is wrong on a direct cable.** It said 2022-01-28 on
  2026-10-24: no clock battery, and no time server to reach. Its log's
  dates mean nothing; `journalctl -b -u dhcpcd -o short-monotonic` gives
  seconds since its kernel started, which is where this file's boot times
  come from. Those are not times from power-on.
- **A wait bounded by a count measured nothing.** After the second reboot
  a loop of 200 pings, meant to time the Pi's return, ran out in about 20
  s, because the Pi was still shutting down and every ping answered at
  once. Bound a wait by the clock, and wait for the target to go before
  timing its return.
- **"Switch 5 on" was not on.** Told it was done, the topic said `t5` was
  0 with switches 1-4 at 1; after the user flipped the switches again it
  was 1. Read `buttons[4]` (section 5) rather than asking, and say which
  way is on before asking again. The panel's own lessons have the same
  shape: `docs/control-panel.md` s9, "A silent button".
- **The doc's own estimates were checked, not trusted.** Section 4 had
  dhcpcd waiting about 30 s, ESTIMATED; it waited 5 and 11 s. That the
  line said ESTIMATED is why nothing depended on it.
