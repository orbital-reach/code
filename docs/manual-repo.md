# The teachers' manual: a second repo, and how to get it on another machine

> STATUS: MIXED, 2026-12-01. EMPIRICAL: the manual's repo is public, read
> with `git ls-remote https://github.com/orbital-reach/manual.git` from the
> dev laptop (`orbitalreach-latitude`) with no sign-in, which gave
> `9d7c00a`, the same commit as that laptop's `~/arm_manual`; that laptop's
> clone pushes over SSH (`git remote -v`), and an assistant's shell there
> can read over it (`ls-remote` under `BatchMode=yes`). Section 2's clone,
> venv and build were run on that laptop into a scratch folder the same
> day, from a ROS-sourced shell: clone with no sign-in, pip exit 0, build
> `No issues found`, `site/index.html` written. FORWARD-LOOKING: not yet run
> on another machine; `install-offline.sh` there and section 3's key setup
> are the manual's README and GitHub's usual steps, not tried here.

## 1. What it is

The teachers' manual (the website <https://orbital-reach.github.io/manual/>)
is **not in this repo**. It is its own repo,
**<https://github.com/orbital-reach/manual>**, public, and it lives at
**`~/arm_manual`**, beside `~/arm_ws`, never inside it. Both repos' docs and
scripts name those two paths, so keep them.

It is not a submodule: cloning `~/arm_ws` does not bring it, and nothing
here records which manual commit goes with which commit of this repo.

Two different GitHubs, two different sign-ins:

| Repo | Host | What gets you in |
|---|---|---|
| `~/arm_ws` | `github.gatech.edu` | the Georgia Tech account |
| `~/arm_manual` | `github.com` | a github.com account in the `orbital-reach` organization |

A key or login for one does nothing for the other.

## 2. Get it (any machine, reading only)

No sign-in needed, because the repo is public:

```bash
git clone https://github.com/orbital-reach/manual.git ~/arm_manual
cd ~/arm_manual
env -u PYTHONPATH python3 -m venv .venv
env -u PYTHONPATH .venv/bin/pip install zensical==0.1.2
```

`zensical` 0.1.2 is the version the website is built with
(`.github/workflows/docs.yml`). To check the clone builds:

```bash
cd ~/arm_manual && env -u PYTHONPATH .venv/bin/zensical build --clean
```

It ends `No issues found` and writes `site/index.html`. The
`env -u PYTHONPATH` is there because a ROS shell sets one and it leaks into
the venv's Python. Without it, the `pip install` in a ROS shell printed:

```
generate-parameter-library-py 0.7.6 requires setuptools, which is not installed.
```

harmless (pip exited 0 and the build passed), but clearing it gives a clean
install. The manual's `scripts/install-offline.sh` clears it for its build
for the same reason. To watch
pages while editing: `env -u PYTHONPATH .venv/bin/zensical serve`, then
<http://localhost:8000>; on a machine running the station, that port is
taken by `block_bridge`, so add `-a localhost:8001`.

**The station computer** (no internet in the trailer) also wants the
offline copy and its **Manual** desktop icon. There, instead of the venv
line above, run `~/arm_manual/scripts/install-offline.sh` once while it has
internet; it makes the venv, builds `site/` and installs the icon. To
update it later: `cd ~/arm_manual && git pull && scripts/install-offline.sh --build`.
Each build also fetches the manual's one-file PDF from the website, which
the copy's Offline Copy page opens; GitHub's build makes it (manual
`scripts/make_pdf.py`, since manual commit `b70b802`), and without
internet the build keeps the one it fetched last.

Keep `~/arm_manual` out of hidden folders (a name starting with a dot):
Firefox cannot open the offline copy there, and the install script refuses.

## 3. Push from that machine (the user only)

The HTTPS clone above can pull but not push. To push, give the machine a
github.com SSH key (once per machine):

```bash
ls ~/.ssh/id_ed25519.pub || ssh-keygen -t ed25519
cat ~/.ssh/id_ed25519.pub
```

Paste that line at <https://github.com/settings/keys> (**New SSH key**),
signed in as the github.com account that is in `orbital-reach`. Then:

```bash
ssh -T git@github.com          # says "Hi <account>! You've successfully authenticated"
git -C ~/arm_manual remote set-url origin git@github.com:orbital-reach/manual.git
```

The dev laptop's clone already uses that SSH address. A key that already
works for `github.gatech.edu` can be added to github.com the same way.

Pushing to `main` rebuilds the website by itself; the repo's Actions tab
shows each build.

## 4. For an assistant working on the manual

- **Commit there; never push**, the same rule as this repo. The manual's
  `scripts/parts.py publish` pushes, so the user runs it, not an
  assistant. `add` and `refresh` commit nothing.
- **Pull first** (`git -C ~/arm_manual pull`): another machine, or the
  pencil button on each page of the website (GitHub's editor), may have
  changed it since. Over HTTPS this needs no credentials.
- **Its own guides** are `~/arm_manual/README.md` and
  `~/arm_manual/HOW-TO-EDIT.md`. It has no `CLAUDE.md`. A new page goes
  into `nav` in `zensical.toml`, or it is not in the menu.
- **Commit each repo's changes in that repo.** A change that touches both
  is two commits, one in each, and neither can see the other.

What in each repo names the other, and has to change with it:

| In this repo | Names in the manual |
|---|---|
| `src/arm_station/arm_station/resources/student_logs.yaml` (`manual:`) and `src/arm_station/test/test_student_logs.py` (`MANUAL_PAGES`) | page titles from the manual's `zensical.toml` `nav`. Rename a page there, rename it in both files here |
| `scripts/arm_end_drawings.py` | writes its drawings into `~/arm_manual/docs/hardware/images/arm-end` (`docs/arm-end.md`) |
| `src/arm_station/arm_station/manual.py` (OPTIONS, "Open the teachers' manual...") | opens `~/arm_manual/site/index.html`, the copy `install-offline.sh` builds, else the website's address |
| `src/arm_station/arm_station/objects_seed/tag_479` to `tag_496` | one seed object per part on the Parts page, named as its page is (not linked: below) |

| In the manual | Names in this repo |
|---|---|
| `docs/maintain/replace-the-arm.md`, `docs/hardware/arm-cords.md` | `~/arm_ws/scripts/new_arm_setup.py` and its `--check` |
| `docs/maintain/replace-the-camera-computer.md` | `~/arm_ws/scripts/new_camera_pi_setup.py`, its `--stick` and `--check`, and the stick's `arm-setup/camera_pi_prepare.sh` (`scripts/camera_pi_prepare.sh`); the messages in both are quoted in its tables |
| `docs/maintain/replace-the-station-computer.md` | `~/arm_ws/scripts/new_station_setup.py`, its `--kit` and `--check`, and the kit's `station_restore.sh` (`scripts/station_restore.sh`) and its one paste; the messages in both are quoted in its tables |
| `docs/maintain/replace-the-panel-computer.md` | `~/arm_ws/scripts/new_panel_pi_setup.py` and its `--check`; its messages are quoted in its tables |
| `docs/software/index.md` | `~/arm_ws` and its packages |
| `scripts/install-offline.sh` | cites `docs/station-gui-testing.md` here |
| `docs/reproduce/parts/*/index.md`, "Its tag on the station" | each part's seed object's tag number (`src/arm_station/arm_station/objects_seed/`) |
| `docs/operate/run-a-mission.md`, Options | the OPTIONS lines, `MANUAL_TEXT` among them (`ui/mission_view.py`) |

**Part files** (STL, STEP, SolidWorks for printed parts) live in the
manual, one folder per part under `docs/reproduce/parts/`, added with its
`scripts/parts.py add`. They are kept apart from the station's tagged
objects and from the simulation's things: do not link them. Since
2026-12-01 most parts have a seed object in the station too, a copy of
its name and words with its own picture and tag, and no file shared: a
part renamed here is renamed there by hand, if at all.

**The STEP and SolidWorks files are still owed (2026-12-01).** Only
the STLs are in the manual. The team's OneDrive download came as three
zips (still in the user's Windows `Downloads`): the STLs, 169 MB, and
`OneDrive_2026-12-01.zip` (142 bytes) and `OneDrive_2026-12-01 (1).zip`
(138 bytes), each holding one EMPTY folder, `.SLDPRT files/` and
`.STEP files/`. The user checked: the folders are empty on OneDrive
too, and has asked the group member who made them. When they come,
`scripts/parts.py sort --dry-run <unzipped folder>` in the manual, then
without `--dry-run`, files each one beside the part's STL of the same
name (`add-a-part.md` there, "STEP and SolidWorks files for parts
already here"); then tick its "Still to come" box.

Both were written from the team's 3D Model Catalog (2026-11-16), kept
here at `additional cad/3D_Model_Catalog.docx`: each part's size,
material, source and pictures, and the Moon floor's laying steps.
