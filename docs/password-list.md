# The exhibit's password list: a private repository on GitHub

> **STATUS: A TEMPLATE (2026-12-08).** No value is written in this file,
> ever. The private list's README was filled in by 2026-12-09 (the user:
> "the passwords readme is filled in"); each check below says whether it
> was run.
> The private repository exists (the user made it that day); what is still
> to find out at the exhibit is "Checks at the exhibit", below, which a
> session walks the user through. The user, 2026-12-08, on what
> teachers will need once the team has left the project: first a printed
> handover sheet (this file's first version, `15304f8`), then, the same day,
> "i dont want handover sheet. lets do private repo". The list is a private
> repository in the `orbital-reach` organization,
> `github.com/orbital-reach/passwords`, with every password and the kit's
> passphrase, and the kit itself under its Releases (the user, the same
> day: "if the kit if a set of files or whatever, maybe we put it in the
> private passwords repo???"; D-087, amended). The manual's pages say "the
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
   **Settings**, **Collaborators & teams** (GitHub's name for it, read
   2026-12-08; the manual's GitHub Access page). At least two people, so
   one lost account does not lose the list.
5. **Make a new station kit on the day** (`new_station_setup.py --kit`), so
   the list's passphrase and the kit match, and add the kit to the
   repository's Releases (the manual's Station Kit, step 6).

When anything in it changes (a new card, a new plug, a new kit), change the
list the same day.

## Checks at the exhibit (open, 2026-12-08)

The user, 2026-12-08: "document these as password related questions i can
solve when i get to the physical system so i can send a simple prompt and
you can walk me through what i need". The prompt:

> walk me through the password checks in docs/password-list.md

**For the session walking the user through:** one check at a time, in
this order: say what to type and what each result means, then wait. **Never
ask for a value, and never repeat one**: the user types values only into the
private list on GitHub. Ask "did it match?", "did it log in?". Each command
runs in a terminal on the OptiPlex (**Ctrl+Alt+T**) unless the step says
otherwise, and none of them moves the arm. When a check is done, tick it
here in a commit, with no value. Where a step says a decision is the user's,
ask; do not choose.

- [x] **0. The list is ready for values.** The repository exists: the user
  made `orbital-reach/passwords` on 2026-12-08 (private: a read with no
  sign-in is refused, and an owner's key lists its `main`). Still to check,
  on GitHub's website: the organization's **Settings**, **Member
  privileges**, **Base permissions** says **No permission** (How to make
  it, step 1: what GitHub's default covers was not confirmed); its README
  is the template below (step 3); and who it is given to, under its
  **Settings**, **Collaborators & teams** (step 4: at least two people).
  No value goes in before the first of these.
  **Done 2026-12-08**: the user, at the OptiPlex, "its all good", to the
  three asked for here (base permission No permission, the README the
  template with its red Caution box, at least two people besides the
  owner).

- [ ] **1. The station computer's password** (user `orbitalreach`). The
  station logs in by itself, so this may be forgotten.

  ```bash
  sudo -k; sudo true
  ```

  It asks `[sudo] password for orbitalreach:`. Back to the prompt with no
  `Sorry, try again.`: it is right; into the list. If nobody knows it: the
  manual's Lost Passwords, Station Computer Password (Ubuntu's recovery
  screen) sets a new one. That restarts the station computer: the station
  closed first, and the user's decision when.

- [ ] **2. The station PIN.** Kept only as a hash (`pin.py`,
  `pbkdf2_sha256`): nothing can read it back. If someone knows it, try it
  in the station's PIN box, then into the list. If not: the manual's Lost
  PIN (the PIN file deleted; the next PIN button asks for a new one), and
  the new one into the list.

- [ ] **3. The router: which password the user has, and its model.** The
  user has "a password that goes with the router" and does not know which
  it is. The router has two: the **admin** password, for its settings page,
  made the first time that page was opened (2026-09-28: the Archer ships
  with none, `camera-pipeline.md`, "Setting the Archer up"); and the
  **Wi-Fi** password of `arm-wireless`. The router came as `TP-Link_B3C8`
  with its Wi-Fi password on the label underneath; whether that password
  was changed when the network was renamed is not recorded.

  a. The Wi-Fi password the station keeps. This names the file
     (normally `~/arm_ws/firmware/led_strips/secrets.yaml`):

     ```bash
     grep -h secrets ~/.config/arm_station/lights.toml
     ```

     then `grep wifi_password <that file>`. The same as the user's: it is
     the **Wi-Fi** password.
  b. Firefox on the OptiPlex, `http://192.168.0.1`, the user's password:
     if it logs in, it is the **admin** password.
  c. The label underneath the router: its **model** (into the list), and
     its factory Wi-Fi password. The same as the user's: the factory one,
     still in use.

  It can be both. Into the list: the model, the Wi-Fi password (from a),
  and the admin password if (b) let the user in. If the admin password is
  still unknown, leave it unknown: only the router's reset button gets
  back in, and a reset clears the Wi-Fi too, so the plugs and the lights
  board join nothing until it is set back exactly (the manual's Router
  Replacement). Resetting it is the user's decision, not part of these
  checks.

- [ ] **4. The lights board's web password.** `grep web_password <the
  file from 3a>`, into the list. Nobody types it: the station reads it
  from that file. It guards the board's own page,
  `http://led-strips.local/` (user `admin`), and was set when the firmware
  was made (`eb3cc53`, 2026-10-12).

- [ ] **5. The arm's password** (user `er`). Not recorded
  (`mycobot-hardware.md`, "Not known yet"). Elephant's myCobot 280 JN
  guide gives `Elephant` as the default; their troubleshooting page also
  lists `elephant` and `aibot1234`, and says that if none works it was
  changed. Someone logged in by password on 2026-10-07
  (`mycobot-hardware.md`: a laptop cabled to the arm, and VNC). The arm on
  (its plug on, booted). This logs in and out, and moves nothing:

  ```bash
  ssh -o PreferredAuthentications=password -o PubkeyAuthentication=no er@192.168.50.2 true
  ```

  Right: back to the prompt with no message. Wrong: `Permission denied,
  please try again.` (three tries per run). Into the list, with a note in
  `mycobot-hardware.md`'s "Not known yet" that it is known (not the value).
  If none works, write that in the list: the station does not need it (it
  logs in with its key), and a replacement arm comes with its own default.

- [ ] **6. The camera computer's password** (user `orbitalreach`). The
  camera computer on:

  ```bash
  ssh -o PreferredAuthentications=password -o PubkeyAuthentication=no orbitalreach@192.168.0.246 true
  ```

  Read as in 5. If nobody knows it, write that in the list: the station
  logs in with its key, and a new card sets a new one (the manual's Camera
  Computer Replacement, New Card).

- [ ] **7. The control panel computer's password** (user `pi`). The
  factory default, `raspberry`, is written in this public repo already
  (`control-panel.md` s15, "Getting in"; `demo-laptop.md`), and
  `new_station_setup.py` and `new_panel_pi_setup.py` ask for it. Check it
  the same way:

  ```bash
  ssh -o PreferredAuthentications=password -o PubkeyAuthentication=no pi@192.168.0.73 true
  ```

  Into the list. Whether to change it from a default the public repo
  names is the user's decision, after checking what else logs in with it.

- [ ] **8. The three smart plugs' pairing codes**: CAMERAS (node 1), REAL
  ARM (node 2), ROOM LIGHTS (node 3). **Written down nowhere**: on
  2026-12-08 every commit on every branch, and this WSL machine's
  assistant transcripts, held no code but the test's stand-in, and the
  plugs were paired with the code typed into a hidden prompt
  (`remote-power.md` s15), so the OptiPlex's shell history has none
  either. Each is printed on its plug and on its box, 11 digits beside the
  QR code, and nowhere else: without it, a plug can never be paired again
  after a factory reset. The plugs are on the surge protector inside the
  enclosure (`enclosure.md`, "The three smart plugs").
  - Read each label where the plug is. **Never press the button on a
    plug's side**: it switches that plug's power.
  - If a label can only be read with the plug out, switch that plug off
    first, safely. The arm's: the station's **TURN ARM OFF**, which parks
    the arm before cutting its power (D-024). **Not** Power Switches,
    which switches the arm off where it stands (D-055), and an arm that is
    not parked drops (`mycobot-hardware.md` s13). The cameras' and the
    lights': Power Switches' **TURN OFF**, with the station closed; it
    shuts the camera computer down before cutting its plug (D-055).
  - Photograph each label, QR code and digits. Type the digits into the
    list; the photo can go into the private repository too (**Add file**,
    **Upload files**). The boxes, if kept, carry the same code.
  - A plug with neither label nor box: write "none" in the list.

- [x] **9. The station kit.** One was made on 2026-12-08 at 17:22, before
  checks 0-8 (`optiplex-visit-2026-12.md` step 6 has its record).
  **Done 2026-12-09**: its passphrase in the list and the kit in the
  private repository's Releases (the user; step 6 there has what was
  checked). If check 2 sets a new PIN, the kit is made again after it.
  Making one: the manual's Station
  Kit (the station closed, a USB stick, `~/arm_ws/scripts/new_station_setup.py
  --kit`; at the passphrase prompt, **Enter** makes one and shows it once).
  The passphrase goes into the list, and the kit into the private
  repository's Releases, from any computer with internet (the manual's
  Station Kit, step 6; D-087, amended 2026-12-08). Its size is not known
  until one is made: on the dev laptop, 2026-12-08, the bundle `--kit`
  makes measured 63 MB and `~/.local/share/arm_station` 8.7 MB. A release
  file may be up to 2 GiB; a file added in the browser stops at 25 MiB.
  Then check that the release lists the file, at the stick copy's size.

## The list

| What | Used for | Value | Where else it can be found, if the list cannot be opened |
|---|---|---|---|
| Station computer, user `orbitalreach`: its password | the set-up programs (sudo) | | nowhere: reset from Ubuntu's recovery screen (the manual's Lost Passwords) |
| Station PIN | the PIN box on the station | | cleared with `rm ~/.config/arm_station/pin`; the next PIN button asks for a new one |
| Station kit: the file itself, under the repository's Releases, not in its README | a new disk (Station Computer Replacement) | | a working station makes a new one at any time |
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
| GitHub: the organization's own account, its username, password and 16 recovery codes | whoever looks after the exhibit signs in with it (the manual's GitHub Access, The Organization's Own Account) | | its password: GitHub's **Forgot password?**, to the email below |
| GitHub: whose phone gets that account's two-factor codes, in Duo Mobile (a name, not a number) | signing in as it | | none: ask whoever has them |
| Email: the Gmail account that account was made with, its address and password | that account's password resets | | Google's **Forgot password?**, to its recovery phone |
| Email: whose phone is its recovery phone (a name, not a number) | the same | | none |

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
rendering was checked with Python-Markdown (2026-12-08): 14 `FILL IN`
values as code, the router table's 7 rows, 13 links. And again on
2026-12-09, with GitHub and Email added: 21, 7 and 17, then 18 links
with its Installing Duo Mobile link. GitHub's own
rendering, and its `[!CAUTION]` box, not yet seen. **GitHub and Email**
went to the user in chat the same day with `\` line ends in place of
the two spaces, which GitHub reads alike.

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
**Collaborators & teams**. Keep at least two people on it, so that one lost
account does not lose this page. How:
[GitHub Access](https://orbital-reach.github.io/manual/maintain/github-access.html).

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
- **The station kit:** under this repository's **Releases** (on the right
  of its main page), the newest one. Needed only to set up a new disk.
  Making and adding a new one, and if it is lost:
  [Station Kit](https://orbital-reach.github.io/manual/maintain/replace-the-station-computer.html#station-kit).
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

## GitHub and Email

The exhibit's own GitHub account, an owner of `orbital-reach`, and the
email account it was made with. Whoever looks after the exhibit signs in
with it, and needs no GitHub account of their own:
[The Organization's Own Account](https://orbital-reach.github.io/manual/maintain/github-access.html#organization-account).

- **GitHub username:** `FILL IN`
- **GitHub password:** `FILL IN`  
  If lost: **Forgot password?** at <https://github.com/login> sends a link
  to the email address below.
- **GitHub's two-factor codes go to:** `FILL IN`  
  The name of the person whose phone has them, in Duo Mobile. To sign in
  as the organization, ask them for the code it shows, or use a recovery
  code below. Before they leave the exhibit, move the codes to someone
  who stays, who installs Duo Mobile first:
  [Installing Duo Mobile](https://orbital-reach.github.io/manual/maintain/github-access.html#install-duo),
  then
  [Moving Its Codes to Your Phone](https://orbital-reach.github.io/manual/maintain/github-access.html#organization-codes).
- **GitHub's recovery codes:** `FILL IN`  
  Each one signs in once, without that phone: at sign-in, **More
  options**, then **2FA recovery code**. Delete each one from here once it
  is used.
- **Email address:** `FILL IN`
- **Email password:** `FILL IN`  
  If lost: **Forgot password?** on Google's sign-in page, which asks for
  the recovery phone below.
- **The email's recovery phone belongs to:** `FILL IN`  
  The name of the person, not the number. Before they leave the exhibit,
  change it to someone who stays:
  [Its Gmail Account](https://orbital-reach.github.io/manual/maintain/github-access.html#organization-gmail).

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
- The organization's own GitHub account and its Gmail: the user, 2026-12-09,
  "password for orbital reach github, which i created from orbital reach
  gmail account", and its codes in Duo Mobile ("tell teachers how to use
  duo mobile to get the two factor authentication on their phones"). It is
  an owner of `orbital-reach` (the user, the same day: "yes, it is owner").
  The manual's steps for it are GitHub Access, from manual `71b5062`.
