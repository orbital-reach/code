# Replacing the station computer

> **STATUS: FORWARD-LOOKING (2026-12-08).** Two programs, rehearsed on the
> dev laptop against stand-ins only (`src/arm_station/test/test_new_station_setup.py`,
> a pretend station for NetworkManager, ssh, sudo and the installers, and a
> kit made and opened with the real `git` and `gpg`;
> `test_station_restore.py`, the restore script run from a real kit with
> stubs for sudo, apt, snap and systemctl). **Neither has run on the
> station computer.** The teachers' steps are the manual's "Station
> Computer Replacement". The decision is D-087.

The user, 2026-12-07, asked for a way to replace each computer in the
exhibit "with like a script and stuff ... including what to plug in
where"; for this one, offered a backup USB stick, on 2026-12-08: "instead
of backup usb stick, could we make a zip or something like an image or
something that can be downlaoded by teachers so we dont have to be there to
help them re set up?", with the new-disk path in the teachers' manual.

## 1. Two cases, three uses of one program

| What failed | What the teacher does | Programs |
|---|---|---|
| The computer, not its disk | the old disk into a new computer of the same kind, at the exhibit | `scripts/new_station_setup.py` |
| The disk (or both) | Ubuntu installed on a new disk, the kit downloaded and restored somewhere with internet, then the exhibit | the kit's `station_restore.sh`, then `new_station_setup.py` |

`new_station_setup.py` runs on the station computer itself, in a terminal
on its desktop:

- `--kit` (on the working station): the locked kit, onto a USB stick.
- no argument (at the exhibit, on the new or moved computer): set it up.
- `--check`: look only. It may run while the station is open; the set-up
  and `--kit` may not.

Its records go to `~/.local/share/arm_station/new_station_setup/`;
`station_restore.sh`'s to `~/.local/share/arm_station/station_restore/`.

## 2. The kit

One file, `station-kit-<date>-<time>.gpg`: a gzipped tar locked with
`gpg --symmetric --cipher-algo AES256`. Inside, under `station-kit/`:

| Item | Why |
|---|---|
| `arm_ws.bundle` | the code: `git bundle` of `HEAD` and the branch, as the camera computer's stick carries it (`camera-pi-runbook.md` s9). The station computer is the only copy at the exhibit, so a new disk has no other source |
| `home/.config/arm_station/` | every setting: `ros.env`, `fastdds.xml`, `panel.toml`, `lights.toml`, `flashlight.toml`, the PIN, the tool, rest poses, volumes, `chip-tool-backup/` |
| `home/.local/share/arm_station/` | missions, tagged objects, music, the lander's scores; not the three set-up programs' records, which describe the old computer |
| `home/arm_ws/firmware/*/secrets.yaml` (since 2026-12-08) | the boards' Wi-Fi and passwords. Git ignores them, so the code's bundle never had them: a kit made before 2026-12-08 restores a station with no lights password, and no Wi-Fi for `new_plug_setup.py` to pair with |
| `home/snap/chip-tool/common/chip_tool_*` and `paa-root-certs/` | the plugs' pairing (`remote-power.md` s15: "Whoever has them controls the plug. Lose them and the plug must be factory reset and paired again") and the certificates pairing needs |
| `home/.ssh/` `id_*`, `known_hosts`, `config`, `authorized_keys` | the key the arm and the camera computer already trust, and the host keys the station already trusts for them |
| `home/.config/monitors.xml` | the two screens' layout (`station-gui-testing.md` s4) |
| `settings.env`, `README.txt`, `station_restore.sh` | the commit, branch, origin, user, date, and the old built-in port's MAC |

**Each folder has its own entry, with its mode.** Without, `tar` made
`.ssh` (700 on the station) as 755 when the kit was unpacked; the restore
test's mode check caught it (2026-12-08), and `chip-tool-backup/` (700,
`remote-power.md` s15) would have gone the same way.

**The passphrase** is typed twice, 12 characters at least, or made by the
program (five groups of four, from 31 letters and digits that do not look
alike) and shown once, on the screen only: `ui.say` would also have kept
it in the record file, so that one line is a bare `print`. A test checks
neither the passphrase nor the private key reaches the record. The program
opens the kit again with the passphrase before keeping it, and compares
every file name; a kit that does not open is deleted.

gpg runs in a home of its own (`GNUPGHOME` in the temporary folder),
`--no-symkey-cache`, `--pinentry-mode loopback`, the passphrase on stdin:
nothing is left in `~/.gnupg`, and no agent remembers it.

**Kept off the public manual** (D-087, amended 2026-12-08): a release file
of the private `orbital-reach/passwords` repository, whose README holds its
passphrase (`password-list.md`). The manual's Station Kit, step 6, says how
to add one and delete the older; its restore steps download it from there.
The check that the first kit is made is in this repo's `manual-repo.md` s5. `--kit` refuses while the station is open, so no mission is
half saved (`missions/store.py` swaps a save in by two renames).

## 3. `station_restore.sh`, somewhere with internet

The manual's one paste, in `~/Downloads`:

```bash
cd ~/Downloads && gpg --decrypt "$(ls -t station-kit-*.gpg | head -n 1)" | tar -xz && bash station-kit/station_restore.sh
```

Nine steps: checks (x86_64, `noble`, the kit's user, 40 GB free,
ESTIMATED as ROS with Gazebo and the build with room to spare, not
measured; internet); sudo, kept alive; Ubuntu's updates, with `unattended-upgrade`
stopped first (`camera-pi-runbook.md` s8 step 3); `git`, `python3-venv`
(`install_voice.sh` and the manual's `install-offline.sh` both make a venv,
which a fresh Ubuntu cannot: `remote-power.md` s13, "Fix: `sudo apt install python3-venv`")
and `snap install chip-tool`; the code from the bundle; the station's own
files by `rsync -a --backup --suffix=.before-restore`, so a second run
changes nothing and a file the kit would change is kept beside it;
`bootstrap.sh`; then `install_voice.sh`, the manual cloned from
`github.com/orbital-reach/manual` and its offline copy built, and ROS in
`~/.bashrc`; and since 2026-12-08 a ninth step, the `dialout` group and
`install_board_tools.sh` (the ESP32 boards' tools, with both programs built
once so a new board can be flashed at the exhibit with no internet).

**`rsync -a` from the kit's `home/` sets the home folder's own mode** to
that folder's, 755 as unpacked, where Ubuntu 24.04 makes it 750. The script
gives the kit's folder `$HOME`'s mode first; the restore test starts from a
750 home and checks it after.

On DONE it deletes the unlocked folder, which holds the keys in the clear,
but only a folder named `station-kit` that holds a kit: never the code's
own `scripts/` if someone runs it from there (a test runs it from a copy
named otherwise). The locked `.gpg` stays.

It does not touch the network ports: the cable there may be that place's
internet. The icons and the automatic login are left to
`new_station_setup.py`, so that code lives in one place.

## 4. `new_station_setup.py`, at the exhibit

Six steps, each changing only what is missing:

1. **This computer**: the station closed (except `--check`), the code
   built, `ros.env` with a domain.
2. **Its network ports** (`control-panel.md`, "The panel's cable"): the
   router's cable on the USB adapter (`enx*`), profile `Wired connection 1`,
   `192.168.0.220/24` and `192.168.50.220/24`, manual, never-default, no
   DNS; the panel's on the built-in port, `panel-direct`,
   `192.168.0.221/32`, route `192.168.0.73/32`, IPv6 link-local,
   Wake-on-LAN magic. `archer_on_eno1.sh` names both profiles, so the names
   stay. Both get autoconnect priority 10 or more: NetworkManager's own
   DHCP `Wired connection N` profiles are at -999 (`demo-laptop.md` s3),
   and must not win a port at the next start. No adapter, or more than one: FAIL.
3. **The control panel's wake-up call**: the panel's Pi wakes the station
   computer by its built-in port's MAC, named in `panel-sender.service` on
   the Pi (`--wake-mac`). A new computer has a new MAC, so the program reads
   the Pi's unit over ssh, and with a yes rewrites the address (`sudo -n
   sed`, `daemon-reload`, restart) and reads it back. The Pi refuses the
   station's key (CLAUDE.md, the panel Pi's row), so it asks for the Pi's
   password; `--check` asks for none. The code's own copy,
   `scripts/panel-sender.service`, keeps the OptiPlex's MAC: the program
   says so, for the team, and does not edit the repo.
4. **Icons and login**: `run_station.sh --install-launcher`,
   `run_power_switches.sh --install-launcher`, `run_panel_keeper.sh
   --install-autostart`, each only if its file is missing; and GDM's
   automatic login (`control-panel.md` s14: woken by the Pi, the OptiPlex
   otherwise stops at the login screen), written as a new `custom.conf` and
   put in place with `sudo install`, which asks for the password on the
   terminal.
5. **The smart plugs**, read with the station's own code
   (`power/switches.py` `devices()`, `plug.py` `MatterPlug.is_on(tries=1)`),
   so each is read as Power Switches reads it. A plug that does not answer
   is a FAIL: without the kit, the plugs must be paired again
   (`remote-power.md` s15, which needs a Bluetooth adapter, each plug's
   11-digit code and a factory reset).
6. **The other computers**: ssh with the station's login to the camera
   computer and the arm, unless its plug is off, then `run_station.sh
   --check`, whose `MISSING`, `UNDER` and `its address is not up` lines
   become warnings.

## 5. What no program does

- **The BIOS.** Wake-on-LAN from off needs the BIOS's own setting; on Dell
  OptiPlex models that is usually *Wake on LAN* on and *Deep Sleep Control*
  off (ESTIMATED: not read on this one, and `control-panel.md` s14 says the
  OptiPlex waking to the Pi's packet "has not been tried"). The manual's
  page gives them, says they are unread there, and says to press the
  computer's own button if switch 1 does not start it; the check is in
  `manual-repo.md` s5.
- **A plug that was never paired with this computer**: without the kit,
  `remote-power.md` s15's pairing recipe, by the team.
- **The camera computer's and the arm's trust of a new key**: without the
  kit, `new_camera_pi_setup.py` and `new_arm_setup.py` put the station's
  key on them with their passwords.
- **The router's reservation for `.220`**, still on the OptiPlex's `eno1`
  MAC (`control-panel.md`, "The panel's cable"): harmless, since the
  adapter holds `.220` itself.

## 6. Not known

- `nmcli -g`'s exact output for `ipv4.routes` and `ipv4.addresses`: the
  dev laptop has no NetworkManager. The program takes every `a.b.c.d/n` in
  the value, which fits either layout.
- Whether the station there now passes `--check` as it is. Its router
  profile's autoconnect priority has never been read: if it is below 10,
  the first run without `--check` raises it.
- Whether `sudo -n` works for `pi` on the panel's Pi 3 B+ (the program
  needs it to rewrite the unit); and the Pi's password, which the manual
  asks to be kept with the others.
- The kit's size on the real station (music and pictures), and how long the
  restore takes there (ESTIMATED in the manual as one to two hours).
- Ubuntu Desktop's installer screens, and the GNOME passphrase box `gpg
  --decrypt` should show on a fresh install: not seen in this work.
