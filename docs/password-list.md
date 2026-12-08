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
3. **Paste the [README template](#the-readme-template) below as its
   README** (its pencil button), and fill in each `FILL IN` there. Never
   type a value into this file, a commit of this repo, a chat or the
   manual: both repos are public.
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

## The README template

The same rows as the two tables above, written for a teacher: each
says what it is for, and links the manual's page for when it is lost.
Paste it whole; the values go only into the copy on GitHub. Its
rendering was checked with Python-Markdown (2026-12-08): 15 `FILL IN`
values as code, the router table's 7 rows, 12 links. GitHub's own
rendering, and its `[!CAUTION]` box, not yet seen.

```markdown
# Exhibit Passwords

The passwords and settings of the Orbital Reach robot arm exhibit. The
teachers' manual, <https://orbital-reach.github.io/manual/>, sends you here
whenever one of its pages needs one of them.

> [!CAUTION]
> **This page is private. Keep it that way.** Never copy anything from it
> into the manual, the code, an email or a chat: the manual and the code are
> public.

## Changing a Line

1. Press the **pencil** button at the top right of this page's text.
2. Change only the words between the two backtick marks (`` ` ``), and keep
   the marks: they make GitHub show the value exactly as you type it.
3. Press **Commit changes...**, then **Commit changes** in the box that
   opens.

Change it the **same day** anything changes: a new password, a new card, a
new smart plug, a new station kit. A line still saying `FILL IN` has never
been filled in.

**Who can see this page:** the owners of the `orbital-reach` organization,
and the people given it under this repository's **Settings**,
**Collaborators and teams**. Keep at least two people on it, so that one lost
account does not lose this page.

If this page cannot be opened, every value on it can be got back or
replaced: the manual's
[Lost Passwords](https://orbital-reach.github.io/manual/fix/lost-passwords.html).

## Station Computer

- **Its password** (user `orbitalreach`): `FILL IN`  
  For the set-up programs; the station itself never asks for it. If lost:
  [Station Computer Password](https://orbital-reach.github.io/manual/fix/lost-passwords.html#station-computer-password).
- **The station PIN:** `FILL IN`  
  For the station's PIN-protected buttons. Keep it out of the students'
  sight. If lost: [Lost PIN](https://orbital-reach.github.io/manual/operate/the-pin.html#lost-pin).
- **Where the station kit is kept:** `FILL IN`  
  Needed only to set up a new disk. If lost: make a new kit from the working
  station: [Station Kit](https://orbital-reach.github.io/manual/maintain/replace-the-station-computer.html#station-kit).
- **The station kit's passphrase:** `FILL IN`  
  Opens the kit. Whoever has the kit and its passphrase can switch the
  exhibit's smart plugs and log in to its arm. If lost: make a new kit, with a new
  passphrase, as above.

## Other Computers

- **The camera computer's password** (user `orbitalreach`): `FILL IN`  
  For its set-up program. If lost: a new card, with a new password:
  [New Card](https://orbital-reach.github.io/manual/maintain/replace-the-camera-computer.html#new-card).
- **The control panel computer's password** (user `pi`): `FILL IN`  
  For its set-up program. If lost: a new card, with a new password:
  [New Card](https://orbital-reach.github.io/manual/maintain/replace-the-panel-computer.html#new-card).
- **The arm's password** (user `er`): `FILL IN`  
  For [Arm Replacement](https://orbital-reach.github.io/manual/maintain/replace-the-arm.html).
  If lost: Elephant Robotics' instructions, in the arm's box.

## Network

- **The router's model:** `FILL IN`  
  For buying the same one. If lost: the label underneath the router.
- **The router's admin password:** `FILL IN`  
  For its settings page, `http://192.168.0.1`. If lost: its reset button,
  then [Router Replacement](https://orbital-reach.github.io/manual/maintain/replace-the-router.html)
  with the settings below.
- **The Wi-Fi's name:** `arm-wireless`  
  The smart plugs and the lights board join it.
- **The Wi-Fi's password:** `FILL IN`  
  For the same, and for a new router. If lost: the station computer keeps it:
  [Wi-Fi Password](https://orbital-reach.github.io/manual/fix/lost-passwords.html#wi-fi-password).

## Smart Plugs

Each plug's pairing code is 11 digits, printed on the plug and on its box,
beside its QR code. It is needed to pair the plug again. **With neither the
code here nor the one on the plug or its box, that plug can never be paired
again**: buy a new one
([Smart Plug Replacement](https://orbital-reach.github.io/manual/maintain/replace-a-smart-plug.html)).

- **CAMERAS:** `FILL IN`
- **REAL ARM:** `FILL IN`
- **ROOM LIGHTS:** `FILL IN`

## Lights Board

- **Its web password:** `FILL IN`  
  The station uses it by itself. If lost: the station computer keeps it, in
  the same file as the Wi-Fi password.

## Router Settings

A new router, or the old one reset with its button, is set up with these:
[Router Replacement](https://orbital-reach.github.io/manual/maintain/replace-the-router.html).

| Setting | Value |
|---|---|
| Its own address (LAN IP) | `192.168.0.1`, mask `255.255.255.0` |
| Internet (WAN) | none: leave its internet socket empty, and skip any internet set-up |
| DHCP server | on; the address pool as it comes, if it leaves out `.220` and `.246` (TP-Link's is usually `.100` to `.199`) |
| 2.4 GHz Wi-Fi | on, named `arm-wireless`, WPA2-PSK (AES), visible, with **the same password as before** (in Network, above): the smart plugs and the lights board remember the old one, and join nothing else |
| 5 GHz Wi-Fi, guest network | off |
| Address reservation | the lights board (named `led-strips` in the router's client list) at `192.168.0.180` |
| Admin password | a new one, written in Network, above |

Nothing else needs a reservation: the station computer, the camera computer
and the arm set their own addresses, and the smart plugs are found by name.
If the camera computer does not come back at `192.168.0.246`, reserve that
address for its network card, `d8:3a:dd:40:01:08`.

**Not on this page, and never needed by a teacher:** the boards' other
keys and the station's SSH key. They are on the station computer, and in
its kit.
```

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
