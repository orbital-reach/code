# The next visit to the station computer (December 2026)

> **STATUS: FORWARD-LOOKING (2026-12-08).** A plan; steps 2, 3 and 4 done
> the same day, 1 and 6 by 2026-12-09 (their notes say how), the rest not
> yet. Each step points at the section that holds its detail, and those are
> as trusted as their own banners say: `github-move.md` s2 was rehearsed
> only against local repos, and `new_station_setup.py --kit` first ran on
> the station on 2026-12-08 (step 6).

The user, 2026-12-08: "it seems like right now i have to find passwords, do
kit, and switch repo. can you write steps up for me". The prompt for a
session to walk them through it:

> walk me through docs/optiplex-visit-2026-12.md

**For the session walking the user through:** one step at a time, and wait.
Read each step's linked section before giving it, not from memory. **Never
ask for a password or repeat one**: values go only into the private list on
GitHub (`docs/password-list.md`). Tick each step here in a commit when the
user says it is done. Nothing here moves the arm except where a step says
so, and then only as written there.

**Bring:** a phone (for photos of the smart plugs' labels), a USB stick (for
the kit), the router password the user already has, and internet on the
OptiPlex (the pull and the push need it).

## Why this order

The **kit** records the computer's repository address when it is made
(`new_station_setup.py`, `ORIGIN_URL`, from `git remote get-url origin`),
and copies the PIN and the boards' passwords. So it comes **after** the
repository switch and the password checks, or it restores a station that
points at `github.gatech.edu`, or holds a PIN that was then changed.
`github_move.sh` does not make a kit: it only copies the branches and
points the computer at the new repository.

## Steps

- [x] **1. Before going, on the dev laptop: push.** Both repos had commits
  the other computers need on 2026-12-08: this page, the password checks,
  the manual's changes.

  ```bash
  cd ~/arm_ws && git push
  cd ~/arm_manual && git push
  ```

  `git status -sb` in each then says nothing about "ahead". The manual's
  push rebuilds its website.
  **Done by 2026-12-09**: `git ls-remote origin main` on the dev laptop
  gave each repository's local `main` (arm_ws `806a5e0`, manual
  `efd8330`), and `git status -sb` said nothing about "ahead" in either.

- [x] **2. At the OptiPlex: switch its code to the new repository.**
  `github-move.md` s2, "At the OptiPlex", with
  `NEW=git@github.com:orbital-reach/code.git`. Close the station first: the
  pull changes the code it runs. In short: `ssh -T git@github.com` (a
  `Permission denied (publickey)` means s3, a key), `git status` (commit
  anything uncommitted first), `git pull` (from gatech: brings the script),
  `scripts/github_move.sh copy $NEW` (ends `COPIED`),
  `scripts/github_move.sh switch $NEW` (ends `SWITCHED`, and lists what the
  new repository lacks). Then `git pull` again, now from the new
  repository, which brings step 1's commits; and `git push` only if the
  switch listed `main`. The next start of the icon builds what came in
  (D-081).

  **Done 2026-12-08**, by the assistant at the OptiPlex, the station
  closed. There was nothing to copy: gatech's `main` was the OptiPlex's
  own (`0276186`), and all three of gatech's branches were on the new
  repository already, its `main` 4 commits further on. The OptiPlex's key
  is on no github.com account (`ssh -T git@github.com`: `Permission
  denied (publickey)`), so the switch was given the HTTPS address, which
  the public repository answers with no key: `origin` fetches from
  `https://github.com/orbital-reach/code.git` and pushes to
  `git@github.com:orbital-reach/code.git` (`git remote set-url --push`),
  and gatech is the remote `gatech`. The switch listed no `main`, and
  `main` fast-forwarded to `523a2d4`. **Still to do:** the OptiPlex's key
  on github.com (`github-move.md` s3) before anything is pushed from it.
  A kit made now records the fetch address (`git remote get-url origin`),
  so a station restored from it pulls with no key but needs a push
  address set before it can push.

- [x] **3. The camera Pi, from the OptiPlex.** The camera computer on:

  ```bash
  ssh orbitalreach@192.168.0.246 'git -C ~/arm_ws remote set-url origin https://github.com/orbital-reach/code.git && git -C ~/arm_ws remote get-url origin'
  ```

  It prints `https://github.com/orbital-reach/code.git`. It changes where
  the Pi looks for updates, not the code it runs (`github-move.md` s2's
  table). The second camera Pi is retired: nothing to do there.

  **Done before it was asked** (checked 2026-12-08 from the OptiPlex, the
  Pi `arm-cameras.service` running): its `origin` already fetched and
  pushed `https://github.com/orbital-reach/code.git`, its `.git/config`
  last changed 2026-11-14. Nothing was changed. Its code is `94d0632`
  (2026-11-16); since then `run_cameras.sh` gained only `--print-service`
  and the second Pi's host filter, which one Pi does not need.

- [x] **4. The manual's offline copy on the OptiPlex.** `manual-repo.md`
  s2:

  ```bash
  cd ~/arm_manual && git pull && scripts/install-offline.sh --build
  ```

  **Done 2026-12-08**, by the assistant at the OptiPlex, after the user
  found OPTIONS' "Open the teachers' manual..." opening the website.
  `~/arm_manual` had been cloned that afternoon and never built, so
  `manual.py` fell back to the website. The clone was GitHub's `main`
  (`efd8330`, after a fetch), so there was nothing to pull; the script
  was run without `--build`, the first time on this computer, which also
  installed the build tool and the desktop's Manual icon (`manual-repo.md`
  STATUS has what it printed). The station needs no restart: it looks
  for the copy at each click. **Again after any `git pull` of the manual**,
  with `--build`, while the OptiPlex has internet.

- [ ] **5. The password checks.** `password-list.md`, "Checks at the
  exhibit", checks 0 to 8: the list ready, then each password, and the
  plugs' pairing codes off their labels. Check 8's arm plug needs the
  station open (TURN ARM OFF parks the arm first); the rest do not care.

- [x] **6. The station kit.** `password-list.md` check 9, last: the station
  closed, the USB stick, `~/arm_ws/scripts/new_station_setup.py --kit`.
  Then, on any computer with internet, the kit goes into the passwords
  repository's Releases (the manual's Station Kit, step 6) and its
  passphrase into the list.

  **Kit made 2026-12-08 17:22**, by the user, before step 5's checks:
  `station-kit-2026-12-08-1722.gpg` on the ARMTEST stick, 84,513,906
  bytes. Its record
  (`~/.local/share/arm_station/new_station_setup/2026-12-08_172148.log`)
  ends `[ OK ]`: code `499e424`, 306 files, the plugs' pairing and the SSH
  key in it, and it made its own passphrase.
  **Done 2026-12-09**, the user: "the passwords readme is filled in and
  the kit is uploaded". `git ls-remote` on the passwords repository lists
  the tag `station-kit-2026-12-08-1722`; the release's file and its size
  were not read from the dev laptop (it has no GitHub CLI). If step 5
  changes anything the kit holds (a new PIN in check 2), make the kit
  again after it, and replace this release (the manual's Station Kit,
  step 6).

- [ ] **7. Afterwards, at the dev laptop: what changed goes back in.** Tell
  a session which steps were done; it ticks them here and in
  `password-list.md`, with no values. When
  every computer has switched, the gatech repository can be archived and
  `git remote remove gatech` run on each (`github-move.md` s4, the end):
  the user's decision when.
