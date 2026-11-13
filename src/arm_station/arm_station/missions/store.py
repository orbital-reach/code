"""Where missions live on disk, and how a change to one stays atomic.

    ${ARM_STATION_DATA:-$HOME/.local/share/arm_station}/
        missions/<id>/mission.json
        missions/<id>/images/...
        missions/<id>/music/...      its background music, one file (D-033)
        trash/<id>-<stamp>/          deleted missions, restorable by hand
        seeded.txt                   seed ids already copied out, one per line
        music/                       songs for between missions (sound/library.py)

Never under install/ - colcon build wipes it (station-contracts.md invariant
1, decision D-007). The constructor refuses any root inside a colcon
install, build or log tree rather than trusting that nobody points
ARM_STATION_DATA there.

EVERY change to a mission - its words, its visibility, its pictures - is built
in a staging copy of the whole directory and swapped in with two renames. A
power cut mid-save therefore leaves either the old mission or the new one,
never a mission.json that names a picture not yet copied. If it lands between
the two renames, the old directory is sitting under an `.outgoing-` name, and
the next MissionStore puts it back. Missions are a handful of pictures each,
so copying one per save costs nothing a teacher would notice.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import shutil

from arm_station.missions import model

ENV_VAR = 'ARM_STATION_DATA'
MISSION_FILE = 'mission.json'
IMAGES_DIR = 'images'
MUSIC_DIR = 'music'
SEEDED_FILE = 'seeded.txt'
SEED_DIR = Path(__file__).resolve().parent.parent / 'missions_seed'

# The store's own scratch directories inside missions/. Dot-prefixed, so
# load_all can never mistake one for a mission.
STAGING_PREFIX = '.staging-'
OUTGOING_PREFIX = '.outgoing-'


def data_root() -> Path:
    """`${ARM_STATION_DATA:-$HOME/.local/share/arm_station}`, exactly as contracted."""
    value = os.environ.get(ENV_VAR)
    return Path(value) if value else Path.home() / '.local' / 'share' / 'arm_station'


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def inside_colcon_tree(path) -> bool:
    """Whether `path` is inside a colcon install/, build/ or log/ directory.

    colcon drops a COLCON_IGNORE into each of the three, so that marker in
    `path` or any parent is the test. Checked on the resolved path, so a
    symlink into install/ is caught too.
    """
    resolved = Path(path).resolve()
    return any((folder / 'COLCON_IGNORE').exists()
               for folder in (resolved, *resolved.parents))


@dataclass(frozen=True)
class Problem:
    """A directory in missions/ that is not a usable mission, and why."""

    mission_id: str
    problems: tuple[str, ...]


@dataclass(frozen=True)
class Library:
    missions: tuple
    problems: tuple


class MissionStore:

    def __init__(self, root, seed_dir=SEED_DIR, clock=utc_now):
        self.root = Path(root)
        if inside_colcon_tree(self.root):
            raise ValueError(
                f'{self.root} is inside a colcon install/build/log tree, which '
                f'colcon build wipes. Point {ENV_VAR} somewhere else.')
        self.missions_dir = self.root / 'missions'
        self.trash_dir = self.root / 'trash'
        self.seed_dir = Path(seed_dir)
        self._clock = clock
        self.missions_dir.mkdir(parents=True, exist_ok=True)
        self._recover()

    # --- paths ------------------------------------------------------------

    def mission_dir(self, mission_id: str) -> Path:
        return self.missions_dir / mission_id

    def image_file(self, mission, relative: str) -> Path:
        return self.mission_dir(mission.id) / relative

    def music_file(self, mission) -> Path | None:
        """The mission's song, or None when it has none."""
        return self.mission_dir(mission.id) / mission.music if mission.music else None

    def complete_music_file(self, mission) -> Path | None:
        """The finished page's song, or None when the mission has none."""
        if not mission.complete_music:
            return None
        return self.mission_dir(mission.id) / mission.complete_music

    # --- reading ----------------------------------------------------------

    def load(self, mission_id: str) -> model.Mission:
        path = self.mission_dir(mission_id) / MISSION_FILE
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            raise model.MissionError([f'no {MISSION_FILE} in this folder'])
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise model.MissionError([f'{MISSION_FILE} cannot be read: {error}'])
        return model.from_dict(data, mission_id)

    def load_all(self) -> Library:
        """Every mission that parses, and a Problem for every one that does not.

        One bad directory costs exactly one mission. That is half the point of
        a directory per mission (D-007): a teacher's typo, or a half-copied USB
        stick, must not empty a child's mission list.
        """
        missions, problems = [], []
        for folder in sorted(self.missions_dir.iterdir()):
            if not folder.is_dir() or folder.name.startswith('.'):
                continue
            try:
                missions.append(self.load(folder.name))
            except model.MissionError as error:
                problems.append(Problem(folder.name, error.problems))
        return Library(tuple(missions), tuple(problems))

    def premade(self) -> frozenset:
        """
        Name every mission that comes with the station, as (id, created).

        Read from the seeds themselves, which a copied-out mission keeps both
        of (`save` never changes `created`). What the mission list's custom
        tab leaves out (`search.in_group`). Empty when the seeds cannot be
        read: then every mission counts as a grown-up's.
        """
        found = set()
        if not self.seed_dir.is_dir():
            return frozenset()
        for seed in self.seed_dir.iterdir():
            try:
                data = json.loads((seed / MISSION_FILE).read_text(encoding='utf-8'))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                continue
            if isinstance(data, dict):
                found.add((seed.name, data.get('created', '')))
        return frozenset(found)

    def unique_id(self, name: str) -> str:
        """An id for a new mission called `name`, not yet taken in missions/."""
        base = model.slugify(name)
        candidate, number = base, 2
        while self.mission_dir(candidate).exists():
            candidate = f'{base}_{number}'
            number += 1
        return candidate

    def new_image_path(self, mission_id: str, original_name: str, taken=()) -> str:
        """A fresh `images/<name>.<ext>` for a picture about to be added.

        Named after the file the teacher picked, not after whatever temporary
        file the editor scaled it into, so a grown-up browsing the folder can
        tell the pictures apart.
        """
        return self._new_path(mission_id, IMAGES_DIR, original_name, taken)

    def new_music_path(self, mission_id: str, original_name: str, taken=()) -> str:
        """A fresh `music/<name>.<ext>` for a song about to be added."""
        return self._new_path(mission_id, MUSIC_DIR, original_name, taken)

    def _new_path(self, mission_id, subdir, original_name, taken) -> str:
        source = Path(original_name)
        suffix = source.suffix.lower()
        stem = model.slugify(source.stem)[:32]
        folder = self.mission_dir(mission_id) / subdir
        existing = set(taken)
        if folder.is_dir():
            existing |= {f'{subdir}/{p.name}' for p in folder.iterdir()}
        candidate, number = f'{subdir}/{stem}{suffix}', 2
        while candidate in existing:
            candidate = f'{subdir}/{stem}_{number}{suffix}'
            number += 1
        return candidate

    # --- writing ----------------------------------------------------------

    def save(self, mission: model.Mission, new_images=None, *, new=False,
             new_music=None) -> model.Mission:
        """Write `mission`, copying in `new_images` and `new_music`
        ({relative path: file}).

        Returns the mission as written, with `created`/`modified` stamped.
        `new=True` refuses to replace an existing directory, so a fresh
        mission can never overwrite one that happens to share its id.
        Pictures under images/ and songs under music/ that the mission no
        longer mentions are removed in the same swap, so a picture or a song
        a teacher replaced does not linger in the folder forever.
        """
        if mission.read_only:
            raise model.MissionError([
                'this mission was made by a newer station, and saving it '
                'here would lose whatever that version added'])
        new_images = dict(new_images or {})
        new_music = dict(new_music or {})
        now = self._clock()
        mission = replace(mission, created=mission.created or now, modified=now,
                          schema_version=model.SCHEMA_VERSION)

        problems = model.validate(mission)
        problems += [f'picture {rel!r} is not a path inside the mission folder'
                     for rel in new_images if not model.is_safe_image_path(rel)]
        problems += [f'music {rel!r} is not a path inside the mission folder'
                     for rel in new_music if not model.is_safe_music_path(rel)]
        if problems:
            raise model.MissionError(problems)

        final = self.mission_dir(mission.id)
        if new and final.exists():
            raise model.MissionError([f'a mission called {mission.id!r} already exists'])

        staging = self._scratch(STAGING_PREFIX, mission.id)
        try:
            if final.exists():
                shutil.copytree(final, staging)
            else:
                staging.mkdir()
            for relative, source in {**new_images, **new_music}.items():
                destination = staging / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)
            self._prune(staging, IMAGES_DIR, mission.images())
            self._prune(staging, MUSIC_DIR, mission.songs())
            self._write_json(staging / MISSION_FILE, model.to_dict(mission))
            self._swap_in(staging, final)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return mission

    def set_visible(self, mission_id: str, visible: bool) -> model.Mission:
        return self.save(replace(self.load(mission_id), visible=bool(visible)))

    def delete(self, mission_id: str) -> Path:
        """Move a mission to trash/. Returns where it went.

        A rename, not a delete: the station is used by children and has a
        delete button (contracts section 6), so every delete has to be
        undoable by a grown-up with a file manager.
        """
        source = self.mission_dir(mission_id)
        if not source.is_dir():
            raise model.MissionError([f'no mission called {mission_id!r}'])
        self.trash_dir.mkdir(parents=True, exist_ok=True)
        stamp = ''.join(ch for ch in self._clock()[:19] if ch.isdigit() or ch == 'T')
        target, number = self.trash_dir / f'{mission_id}-{stamp}', 2
        while target.exists():
            target = self.trash_dir / f'{mission_id}-{stamp}_{number}'
            number += 1
        os.rename(source, target)
        return target

    def restore(self, trash_path) -> model.Mission:
        """Put a mission back from trash/. Returns it, loaded.

        The other half of `delete`. A delete a child can undo is worth more
        than a confirmation box a child will click through anyway, and the
        station has no modal dialogs by design - so the GUI deletes at once
        and offers UNDO, which is this.

        Refuses if a mission of that id exists again, rather than silently
        replacing it: between the delete and the undo a teacher may have made
        a new mission with the same name.
        """
        source = Path(trash_path)
        if not (source / MISSION_FILE).is_file():
            raise model.MissionError([f'{source.name} is not a mission in the trash'])
        mission_id = source.name.rsplit('-', 1)[0]
        if not model.ID_PATTERN.match(mission_id):
            raise model.MissionError([f'cannot tell which mission {source.name} was'])
        final = self.mission_dir(mission_id)
        if final.exists():
            raise model.MissionError(
                [f'a mission called {mission_id!r} exists again, so this one '
                 f'cannot go back'])
        os.rename(source, final)
        return self.load(mission_id)

    def ensure_seeded(self) -> list[str]:
        """Copy out every seed mission this data directory has never had.

        Once per seed, ever. seeded.txt remembers which have been copied, so
        a seed a teacher deleted stays deleted, while a seed added in a later
        build still arrives on an existing station. Seeds are never read in
        place (contracts section 6): under a normal install they live in
        install/, which the next colcon build replaces.
        """
        record = self.root / SEEDED_FILE
        done = set(record.read_text(encoding='utf-8').split()) if record.exists() else set()
        if not self.seed_dir.is_dir():
            return []

        copied = []
        for seed in sorted(self.seed_dir.iterdir()):
            if not (seed / MISSION_FILE).is_file() or seed.name in done:
                continue
            if not self.mission_dir(seed.name).exists():
                staging = self._scratch(STAGING_PREFIX, seed.name)
                try:
                    shutil.copytree(seed, staging,
                                    ignore=shutil.ignore_patterns('.*', '__pycache__'))
                    self._swap_in(staging, self.mission_dir(seed.name))
                finally:
                    shutil.rmtree(staging, ignore_errors=True)
                copied.append(seed.name)
            done.add(seed.name)

        temp = record.with_suffix('.tmp')
        temp.write_text(''.join(f'{name}\n' for name in sorted(done)), encoding='utf-8')
        os.replace(temp, record)
        return copied

    # --- the atomic swap ---------------------------------------------------

    def _scratch(self, prefix: str, mission_id: str) -> Path:
        return self.missions_dir / f'{prefix}{mission_id}-{secrets.token_hex(4)}'

    def _swap_in(self, staging: Path, final: Path) -> None:
        if not final.exists():
            os.rename(staging, final)
            return
        outgoing = self._scratch(OUTGOING_PREFIX, final.name)
        os.rename(final, outgoing)
        try:
            os.rename(staging, final)
        except OSError:
            os.rename(outgoing, final)
            raise
        shutil.rmtree(outgoing, ignore_errors=True)

    def _recover(self) -> None:
        """Finish or undo whatever a crash interrupted.

        An `.outgoing-<id>-*` with no `<id>` beside it is a swap cut off
        between its two renames: that is the last good copy, so it goes back.
        With `<id>` present the swap finished and only the cleanup did not.
        A leftover `.staging-*` never got swapped in; the mission it would
        have replaced is still intact, so it is simply removed.
        """
        for folder in sorted(self.missions_dir.iterdir()):
            name = folder.name
            if name.startswith(OUTGOING_PREFIX):
                mission_id = name[len(OUTGOING_PREFIX):].rsplit('-', 1)[0]
                target = self.mission_dir(mission_id)
                if model.ID_PATTERN.match(mission_id) and not target.exists():
                    os.rename(folder, target)
                else:
                    shutil.rmtree(folder, ignore_errors=True)
            elif name.startswith(STAGING_PREFIX):
                shutil.rmtree(folder, ignore_errors=True)

    @staticmethod
    def _prune(folder: Path, subdir: str, relatives) -> None:
        """Remove every file under `folder/subdir` that `relatives` does not name."""
        files = folder / subdir
        if not files.is_dir():
            return
        wanted = {folder / p for p in relatives}
        for path in sorted(files.rglob('*'), reverse=True):
            if path.is_file() and path not in wanted:
                path.unlink()
            elif path.is_dir() and not any(path.iterdir()):
                path.rmdir()

    @staticmethod
    def _write_json(path: Path, data: dict) -> None:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n',
                        encoding='utf-8')
