# The exhibit's password list: a private repository on GitHub

> **STATUS: A TEMPLATE (2026-12-08).** Nothing below has been filled in, and
> the private repository does not exist yet. The user, 2026-12-08, on what
> teachers will need once the team has left the project: first a printed
> handover sheet (this file's first version, `15304f8`), then, the same day,
> "i dont want handover sheet. lets do private repo". The list is a private
> repository in the `orbital-reach` organization,
> `github.com/orbital-reach/passwords`, with every password, the kit's
> passphrase and where the kit is kept. The manual's pages say "the
> exhibit's password list" where they need one of these (manual `f4a2df4`),
> and its Lost Passwords page says how to get back in without it.

## How to make it

On GitHub's website, signed in as an owner of `orbital-reach`. Not yet
done: these are GitHub's own steps, not tried here.

1. **Close the organization's repositories to members first**: the
   organization's **Settings**, **Member privileges**, **Base
   permissions**: **No permission**. A member then sees only the
   repositories given to them; owners see every one. GitHub's page
   "Setting base permissions for an organization" says members get Read
   "by default", and that the setting covers "any of the organization's
   repositories": read what it says on the day before going on.
2. **Make the repository**: **New repository** in `orbital-reach`, named
   `passwords`, **Private**, with a README.
3. **Copy this page's two tables into its README** (its pencil button), and
   fill in each value there. Never type a value into this file, a commit
   of this repo, a chat or the manual: both repos are public.
4. **Give it to whoever looks after the exhibit**: the repository's
   **Settings**, **Collaborators and teams**. At least two people, so one
   lost account does not lose the list.
5. **Make a new station kit on the day** (`new_station_setup.py --kit`), so
   the list's passphrase and the kit match, and write where it is kept.

When anything in it changes (a new card, a new plug, a new kit), change the
list the same day.

## The list

| What | Used for | Value | Where else it can be found, if the list cannot be opened |
|---|---|---|---|
| Station computer, user `orbitalreach`: its password | the set-up programs (sudo) | | nowhere: reset from Ubuntu's recovery screen (the manual's Lost Passwords) |
| Station PIN | the PIN box on the station | | cleared with `rm ~/.config/arm_station/pin`; the next PIN button asks for a new one |
| Station kit: where it is kept | a new disk (Station Computer Replacement) | | a working station makes a new one at any time |
| Station kit: its passphrase | opening the kit | | none: make a new kit, with a new passphrase |
| Camera computer, user `orbitalreach`: its password | its set-up program (sudo) | | none: a new card sets a new one (Camera Computer Replacement, New Card) |
| Arm, user `er`: its password | Arm Replacement | | Elephant Robotics' instructions, in the arm's box |
| Control panel computer, user `pi`: its password | its set-up program | | a new card sets a new one (Control Panel Computer Replacement, New Card) |
| Router: its model | buying the same one | | the label underneath it |
| Router: its admin password | its settings page, `http://192.168.0.1` | | none: its reset button, then Router Replacement's settings |
| Wi-Fi: its name | the smart plugs and the lights board join it | `arm-wireless` | the router's settings page |
| Wi-Fi: its password | the same, and a new router | | on the station computer: `grep wifi_password ~/arm_ws/firmware/led_strips/secrets.yaml` |
| Smart plug, CAMERAS: its 11-digit pairing code | pairing it again | | printed on the plug and its box, beside its QR code; **with neither, it can never be paired again** (`remote-power.md` s15) |
| Smart plug, REAL ARM: its pairing code | the same | | the same |
| Smart plug, ROOM LIGHTS: its pairing code | the same | | the same |
| The lights board's web password | the station reads it by itself | | on the station computer, in the same `secrets.yaml` |

**Not in the list, and never needed by a teacher:** the boards' other
ESPHome keys (`ota_password`, `fallback_ap_password`) and the station's SSH
key. They are on the station computer, and in its kit.

## Router settings

The manual's Router Replacement sends a teacher here: a new router, or one
reset with its button, needs these. Addresses and names are in the list,
not the public manual, as the manual's hardware page says of them.

| Setting | Value |
|---|---|
| Its own address (LAN IP) | `192.168.0.1`, mask `255.255.255.0` |
| Internet (WAN) | none: leave its internet port empty, and skip any internet set-up |
| DHCP server | on; the pool as it comes, if it leaves out `.220` and `.246` (TP-Link's is usually `.100` to `.199`) |
| 2.4 GHz Wi-Fi | on, named `arm-wireless`, WPA2-PSK (AES), visible, with **the same password as before**: the smart plugs and the lights board keep the old one, and join nothing else |
| 5 GHz Wi-Fi, guest network | off |
| Address reservation | the lights board (named `led-strips` in the router's client list) at `192.168.0.180`, where the station looks for it (`lights.toml`) |
| Admin password | a new one, written in the list |

Nothing else needs a reservation: the station computer (`.220` and
`.50.220`, on its USB adapter), the camera computer (`.246`, D-086) and the
arm (`.50.2`) set their own addresses, and the smart plugs are found by
name, whatever address they get (`remote-power.md` s15). **But the camera
computer holds `.246` itself only once `new_camera_pi_setup.py` has run on
its card** (D-086); until then it takes it from a reservation on its
board's network card, `d8:3a:dd:40:01:08`, which a new router lacks.

## Where each comes from today

- The station computer's, camera computer's and arm's users and addresses:
  CLAUDE.md's host table; `camera-pi-runbook.md`; `mycobot-hardware.md` s2.
- The control panel computer: `control-panel.md` s15 ("Getting in").
- The router and the Wi-Fi: `remote-power.md` s5 and s9 (its 2.4 GHz
  network, `arm-wireless`, WPA2 AES, 5 GHz off, no guest network).
- The plugs' codes: `remote-power.md` s15 asked for each QR code to be
  photographed when it was paired; whether those photos exist is not
  recorded.
- The secrets files: `firmware/*/secrets.yaml`, git-ignored, mode 600, on the
  station computer and in its kit (D-087).
