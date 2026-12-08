# Moving the repo off github.gatech.edu

> STATUS: MIXED, 2026-12-08. EMPIRICAL: section 1's inventory and section
> 4's list were read on the WSL dev machine that day, with gatech's `main`
> at `3576efb` (`git ls-remote`). `scripts/github_move.sh` was rehearsed
> there against local bare repos standing in for both GitHubs (section 5).
> FORWARD-LOOKING: it has never run against github.com, and the new repo's
> owner and name are not chosen yet: `NEW` below stands for its SSH
> address, `git@github.com:OWNER/REPO.git`.

This repo lives at `github.gatech.edu/bdavis382/mr_roboto-capstone-fall26`
and is moving to an account on github.com. The two are separate GitHubs,
so GitHub's own "Transfer ownership" cannot do it: the history is pushed
across, and each computer's clone is pointed at the new address.

## 1. What there is to move (read 2026-12-08)

- **gatech holds 3 branches**, `main`, `retry_teleop1` and
  `fix/station-teardown`, **and no tags**. A branch or tag that exists only
  on one computer is not on gatech, and moves only if that computer pushes it.
- **Size is no problem.** This clone packs to 29 MB. The largest file
  anywhere in its history is 17.7 MB
  (`additional cad/other other cad/STL files/enclosure/curiosity_sample_bay_rover.stl`);
  github.com refuses a file over 100 MB. No Git LFS.
- **No secrets were found committed.** A search for passwords, tokens,
  private keys and setup codes found the ESPHome firmware reading its
  passwords with `!secret`, the plug pairing reading the Wi-Fi password with
  `read -s`, and one written password, the Pi's factory default `raspberry`
  (`demo-laptop.md`). Public or private is the team's choice; section 4 says
  what it changes in the manual.
- **Every commit is authored `bdavis382@gatech.edu`** (all 915 in this
  clone). github.com credits a commit to an account only through a verified
  email on that account. Add the address to the new account (Settings,
  Emails) while gatech mail still arrives, or the history shows no account.
- **A push moves git and nothing else.** gatech's issues, pull requests,
  wiki, collaborators and settings stay behind. Look at those tabs on gatech
  before it closes; an assistant here cannot see them.

## 2. The order of work

**The copy does not need the OptiPlex.** It runs from any computer that can
read gatech and write the new repo, and the WSL dev machine does both: on
2026-12-08 its key read gatech (`git ls-remote`) and signed in to github.com
(`ssh -T git@github.com`). The OptiPlex's window then holds only its own
switch. The script refuses before pushing anything whenever a plain push
would not settle a difference, so a run in the wrong order stops rather than
overwrites (section 5).

**Before, on the WSL dev machine:**

1. Make the new repo on github.com **empty**: no README, no licence, no
   `.gitignore`. The script refuses a repo made with a README (`UNRELATED
   HISTORY`), and the fix is to delete it and make it again, empty.
2. Push this machine's `main` to gatech as usual, so the OptiPlex's next
   `git pull` brings this script:

   ```bash
   cd ~/arm_ws
   git push
   scripts/github_move.sh copy NEW      # ends COPIED
   scripts/github_move.sh switch NEW    # ends SWITCHED
   ```

3. On the new repo's page, check that the default branch is `main`
   (Settings, General). The script pushes `main` alone first for this, but
   GitHub's choice of default branch could not be rehearsed here.

**At the OptiPlex:**

```bash
ssh -T git@github.com               # "Hi <account>!": an account that can write the new repo. Else section 3
cd ~/arm_ws
git status                          # anything uncommitted: commit it first, or it stays local
git pull                            # from gatech, as usual; brings the script
scripts/github_move.sh copy NEW     # copies what gatech gained since the first copy; ends COPIED
scripts/github_move.sh switch NEW   # ends SWITCHED, and lists what is not on the new repo
git push                            # if it listed main
```

The pull is a deploy, as any pull is: the icon builds the new code at its
next start (D-081). If gatech is already closed to the OptiPlex, skip the
pull and the copy. The switch needs no gatech; without the script, it is:

```bash
git remote set-url origin NEW && git fetch --prune origin && git status
```

**Every other computer with a clone**, any time after the copy:

| Computer | What to do |
|---|---|
| Dev laptop (`orbitalreach-latitude`) | as the OptiPlex, from `git pull` on |
| Camera Pi (the second, `orbitalreach-pi3`, retired 2026-12-08) | from the OptiPlex: `ssh orbitalreach@192.168.0.246 'git -C ~/arm_ws remote set-url origin https://github.com/orbital-reach/code.git'`. HTTPS: the repo is public and the Pi only pulls, so it needs no key. With no internet on the Pi, it takes commits as a bundle from the OptiPlex whatever its origin (`camera-pi-runbook.md` s5) |
| Control panel Pi, the myCobot's Jetson | nothing: no clone of this repo |
| Demo laptop | not set up yet: clone it from `NEW` when it is |

## 3. A key on the new account

`ssh -T git@github.com` answering `Permission denied (publickey)` means
the computer has no key there. `manual-repo.md` s3 has the steps (make a
key if there is none, then paste `~/.ssh/id_ed25519.pub` at
<https://github.com/settings/keys>). A key already on a github.com account
for `~/arm_manual` works here too, if that account can write the new repo.

For the station computer, which teachers use, a deploy key reaches this
one repo only: the new repo's Settings, Deploy keys, with **Allow write
access**. GitHub refuses a key there that is already on an account.

## 4. After the move: what still names gatech

```bash
grep -rn "github.gatech" ~/arm_ws/README.md ~/arm_ws/CLAUDE.md ~/arm_ws/docs ~/arm_manual/docs
```

On 2026-12-08 that found:

- **The teachers' manual**, `~/arm_manual/docs/software/index.md`: Fresh
  Computer Setup's step 3 (`git clone https://github.gatech.edu/...`) and
  the Code Repository link. Teachers follow step 3. A private repo needs a
  GitHub account with access to clone, and over HTTPS a token in place of
  a password; a public one needs neither, and step 3's "If it asks for a
  username" can go.
- `docs/raspberry-pi.md`: its `git clone` line.
- `docs/manual-repo.md`: section 1's table of the two GitHubs, and
  section 3's "A key that already works for `github.gatech.edu`".
- `CLAUDE.md`: "The teachers' manual is a second repo" names this repo's
  `github.gatech.edu` key. Its "An assistant here cannot fetch" quotes a
  2026-09-29 error: history, leave it, as `camera-pi-runbook.md` s5's
  `ssh -T git@github.gatech.edu`.

The grep does not find these:

- **A kit or USB stick made before the switch** gives the new computer
  gatech as its origin: `new_station_setup.py --kit` and
  `new_camera_pi_setup.py --stick` both write `ORIGIN_URL`, read with
  `git remote get-url origin` when they are made. Make them again after
  the switch.
- `bdavis382@gatech.edu` as maintainer in each package's `package.xml` and
  `setup.py`, and in `arm_moveit_config/.setup_assistant`: not GitHub.
  Change it only if that address is going away.

When every computer has switched, archive the gatech repo (its Settings,
Archive this repository) so nothing is pushed there by mistake, and on each
computer `git remote remove gatech`.

## 5. The rehearsal (2026-12-08)

On the WSL dev machine, against local bare repos: one stood for gatech,
holding gatech's three branches (fetched from that clone's own
`origin/*`), and three tags to exercise the tag path. Its path contained
`github.gatech.edu`, as the script's test for a gatech address needs. 15
cases, each as intended:

- **copy into an empty repo**: all 3 branches and 3 tags copied, `main`
  first, and the two repos' refs then identical (1.4 s locally). **Again,
  unchanged**: nothing pushed, `COPIED`.
- **gatech gained a commit on `main` and the new repo one on
  `retry_teleop1`**: `main` fast-forwarded, `retry_teleop1` left as it was,
  `COPIED`.
- **Refused, and the new repo's refs unchanged after**: `main` with a commit
  on each side (`DIFFERS`); a new repo made with a README (`UNRELATED
  HISTORY`) holding a tag of the same name on another commit (`DIFFERS`).
- **switch** with one unpushed commit on `main` and a local-only branch:
  origin moved, gatech kept as `gatech`, `main`'s upstream still
  `origin/main`, both branches listed. Run again: "already". A copy after
  it found gatech as the remote `gatech`. Run from a worktree, it moved the
  main clone's origin too.
- **Refused, nothing changed**: switch to a repo with no `main`; switch
  with origin neither gatech nor the new repo; copy to gatech's own
  address; copy to a repo that does not exist. And with `OLD_URL` given
  from a clone whose origin was not gatech: `COPIED`. With no arguments,
  its usage.

Not rehearsed: GitHub's sign-in, and which branch GitHub opens on. A local
bare repo's `HEAD` names `master`, so `HEAD` was left out of the
comparison: section 2's step 3 checks it on GitHub.
