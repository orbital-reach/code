"""Where tagged objects live on disk (D-052), beside the missions.

    ${ARM_STATION_DATA:-$HOME/.local/share/arm_station}/
        objects/tag_<NNN>/object.json
        objects/tag_<NNN>/picture.<ext>    its card's picture, if it has one
        objects/tag_<NNN>/model.<stl|obj>  its 3D model, if it has one
        objects/tag_<NNN>/sound.<ext>      its sound, if it has one (D-062)
        objects/tag_<NNN>/tag.pdf          its tag, as SAVE TAG AS last wrote it
        trash/object-tag_<NNN>-<stamp>/    deleted objects, restorable by hand
        seeded_objects.txt                 seed objects already copied out (D-062)

The same rules as missions/store.py, for the same reasons: never under a
colcon tree, one folder per object so one bad file costs one object, and
every save built in a staging copy and swapped in with two renames.

**The folder is named by the tag, and a tag never changes.** Its number is
on paper stuck to something; renumbering the folder would orphan it.

**Seed objects are copied out once each**, as seed missions are
(missions/store.py): the station's own examples, the things the Sound Hunt
mission's scene hides (D-062, 497-499), and since 2026-12-01 the printed
parts in the teachers' manual (479-496). One whose number a teacher's object
already has, live or in the trash, is never copied over it.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import shutil

from arm_station.missions.store import data_root, inside_colcon_tree
from arm_station.objects import model, shape

OBJECTS_DIR = 'objects'
OBJECT_FILE = 'object.json'
TAG_PDF = 'tag.pdf'
PICTURE_STEM = 'picture'
MODEL_STEM = 'model'
SOUND_STEM = 'sound'
STAGING_PREFIX = '.staging-'
SEEDED_FILE = 'seeded_objects.txt'
SEED_DIR = Path(__file__).resolve().parent.parent / 'objects_seed'
OUTGOING_PREFIX = '.outgoing-'


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def folder_name(tag: int) -> str:
    return f'tag_{tag:03d}'


def objects_root() -> Path:
    return data_root() / OBJECTS_DIR


class TagsUsedUp(model.ObjectError):
    """Every teacher's tag number has an object, live or deleted."""

    def __init__(self, reusable):
        self.reusable = tuple(reusable)
        super().__init__([f'every tag number from {model.FIRST_TAG} to '
                          f'{model.LAST_TAG} belongs to an object'])


@dataclass(frozen=True)
class Problem:
    """A folder in objects/ that is not a usable object, and why."""

    folder: str
    problems: tuple


class ObjectStore:

    def __init__(self, root, clock=utc_now):
        self.root = Path(root)
        if inside_colcon_tree(self.root):
            raise ValueError(f'{self.root} is inside a colcon install/build/log '
                             'tree, which colcon build wipes')
        self.objects_dir = self.root / OBJECTS_DIR
        self.trash_dir = self.root / 'trash'
        self._clock = clock
        self.objects_dir.mkdir(parents=True, exist_ok=True)
        self._recover()

    # --- paths ------------------------------------------------------------

    def folder(self, tag: int) -> Path:
        return self.objects_dir / folder_name(tag)

    def picture_file(self, obj) -> Path:
        """The card's picture, or None when it has none."""
        return self.folder(obj.tag) / obj.picture if obj.picture else None

    def model_file(self, obj) -> Path:
        """The 3D model, or None when it has none."""
        return self.folder(obj.tag) / obj.model_file if obj.model_file else None

    def sound_file(self, obj) -> Path:
        """Its sound (D-062), or None when it has none."""
        return self.folder(obj.tag) / obj.sound if obj.sound else None

    def tag_pdf(self, tag: int) -> Path:
        return self.folder(tag) / TAG_PDF

    # --- reading ----------------------------------------------------------

    def load(self, tag: int) -> model.ScanObject:
        path = self.folder(tag) / OBJECT_FILE
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            raise model.ObjectError([f'no {OBJECT_FILE} in this folder'])
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise model.ObjectError([f'{OBJECT_FILE} cannot be read: {error}'])
        obj = model.from_dict(data)
        if obj.tag != tag:
            raise model.ObjectError([f'its folder says tag {tag}, its file tag {obj.tag}'])
        return obj

    def load_all(self):
        """(objects by tag, problems): one bad folder costs one object."""
        objects, problems = [], []
        for folder in sorted(self.objects_dir.iterdir()):
            if not folder.is_dir() or folder.name.startswith('.'):
                continue
            try:
                tag = int(folder.name.removeprefix('tag_'))
            except ValueError:
                problems.append(Problem(folder.name, ('not a tag_<number> folder',)))
                continue
            try:
                objects.append(self.load(tag))
            except model.ObjectError as error:
                problems.append(Problem(folder.name, error.problems))
        return tuple(sorted(objects, key=lambda o: o.tag)), tuple(problems)

    def next_free_tag(self, reserved=()) -> int:
        """The lowest teacher's tag no folder (or trashed object) and no `reserved` has.

        Trashed objects count as taken: their tag may still be stuck to
        something, and a new object on the same number would answer for it.
        With none left, TagsUsedUp says which trashed numbers could be
        reused, oldest deleted first, for the editor to offer.
        """
        taken = set(reserved) | set(self._live_tags())
        taken |= {tag for tag, _name, _path in self.trashed()}
        for tag in range(model.FIRST_TAG, model.LAST_TAG + 1):
            if tag not in taken:
                return tag
        raise TagsUsedUp([t for t in self.trashed() if t[0] not in set(reserved)])

    def _live_tags(self) -> list:
        tags = []
        for folder in self.objects_dir.iterdir():
            digits = folder.name.split('tag_', 1)[-1].split('-', 1)[0]
            if digits.isdigit():
                tags.append(int(digits))
        return tags

    def trashed(self) -> list:
        """(tag, its name, its folder) for each deleted object whose tag no
        live object has, oldest deleted first."""
        if not self.trash_dir.is_dir():
            return []
        live = set(self._live_tags())
        found = {}
        for path in sorted(self.trash_dir.iterdir(), key=lambda p: p.name):
            if not path.name.startswith('object-tag_'):
                continue
            digits = path.name[len('object-tag_'):].split('-', 1)[0]
            if not digits.isdigit() or int(digits) in live:
                continue
            try:
                name = json.loads((path / OBJECT_FILE).read_text(encoding='utf-8')).get('name', '')
            except (OSError, ValueError, AttributeError):
                name = ''
            found.setdefault(int(digits), (int(digits), str(name), path))
        return sorted(found.values(), key=lambda t: t[2].name.split('-', 2)[-1])

    # --- writing ----------------------------------------------------------

    def save(self, obj: model.ScanObject, new_picture=None, *, new=False,
             remove_picture=False, new_model=None, remove_model=False,
             new_sound=None, remove_sound=False) -> model.ScanObject:
        """Write `obj`; `new_picture`, `new_model` and `new_sound` are files to copy in.

        A sound is checked as a song is (sound/library.py) before anything
        is written, so a file that will not play never reaches the folder.

        `new=True` refuses to replace an existing folder, so a new object can
        never take over one that already has its tag. The model's size is
        worked out here, from the file and its units, every save, so it
        cannot disagree with them.
        """
        now = self._clock()
        obj = replace(obj, created=obj.created or now, modified=now)
        if new_picture is not None:
            obj = replace(obj, picture=PICTURE_STEM + Path(new_picture).suffix.lower())
        elif remove_picture:
            obj = replace(obj, picture='')
        if new_model is not None:
            obj = replace(obj, model_file=MODEL_STEM + Path(new_model).suffix.lower())
        elif remove_model:
            obj = replace(obj, model_file='', model_size_mm=(), model_centre_mm=())
        if new_sound is not None:
            from arm_station.sound import library
            try:
                library.check_song(new_sound, what='sounds')
            except library.SongError as error:
                raise model.ObjectError([str(error)]) from error
            obj = replace(obj, sound=SOUND_STEM + Path(new_sound).suffix.lower())
        elif remove_sound:
            obj = replace(obj, sound='')
        model_source = (Path(new_model) if new_model is not None
                        else self.model_file(obj))
        if model_source is not None:
            try:
                obj = replace(obj, model_size_mm=shape.size_mm(model_source, obj.model_units),
                              model_centre_mm=shape.centre_mm(model_source, obj.model_units))
            except shape.ShapeError as error:
                raise model.ObjectError([str(error)]) from error
        problems = model.validate(obj)
        if problems:
            raise model.ObjectError(problems)
        final = self.folder(obj.tag)
        if new and final.exists():
            raise model.ObjectError([f'tag {obj.tag} already belongs to an object'])

        staging = self._scratch(STAGING_PREFIX, final.name)
        if final.exists():
            shutil.copytree(final, staging)
        else:
            staging.mkdir()
        try:
            for old in staging.glob(PICTURE_STEM + '.*'):
                if new_picture is not None or remove_picture:
                    old.unlink()
            if new_picture is not None:
                shutil.copyfile(new_picture, staging / obj.picture)
            for old in staging.glob(MODEL_STEM + '.*'):
                if new_model is not None or remove_model:
                    old.unlink()
            if new_model is not None:
                shutil.copyfile(new_model, staging / obj.model_file)
            for old in staging.glob(SOUND_STEM + '.*'):
                if new_sound is not None or remove_sound:
                    old.unlink()
            if new_sound is not None:
                shutil.copyfile(new_sound, staging / obj.sound)
            (staging / OBJECT_FILE).write_text(
                json.dumps(model.to_dict(obj), indent=2, ensure_ascii=False) + '\n',
                encoding='utf-8')
            self._swap_in(staging, final)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        return obj

    def ensure_seeded(self, seed_dir=SEED_DIR) -> list:
        """Copy out every seed object this data folder has never had; the tags copied.

        Once per seed, ever: SEEDED_FILE remembers them, so one a teacher
        deleted stays deleted. A seed whose tag is taken, by a live object
        or a deleted one, is passed over for good: the paper may say that
        number already.
        """
        record = self.root / SEEDED_FILE
        done = set(record.read_text(encoding='utf-8').split()) if record.exists() else set()
        seed_dir = Path(seed_dir)
        if not seed_dir.is_dir():
            return []
        taken = set(self._live_tags()) | {tag for tag, _n, _p in self.trashed()}
        copied = []
        for seed in sorted(seed_dir.iterdir()):
            if not (seed / OBJECT_FILE).is_file() or seed.name in done:
                continue
            done.add(seed.name)
            try:
                tag = int(seed.name.removeprefix('tag_'))
            except ValueError:
                continue
            if tag in taken or self.folder(tag).exists():
                continue
            staging = self._scratch(STAGING_PREFIX, seed.name)
            try:
                shutil.copytree(seed, staging,
                                ignore=shutil.ignore_patterns('.*', '__pycache__'))
                self._swap_in(staging, self.folder(tag))
            finally:
                shutil.rmtree(staging, ignore_errors=True)
            copied.append(tag)
        temp = record.with_name(record.name + '.tmp')
        temp.write_text(''.join(f'{name}\n' for name in sorted(done)), encoding='utf-8')
        os.replace(temp, record)
        return copied

    def write_tag_pdf(self, tag: int, pdf: bytes) -> Path:
        """Keep the printed tag beside its object, so it can be printed again."""
        path = self.tag_pdf(tag)
        tmp = path.with_name(f'.{TAG_PDF}.{secrets.token_hex(4)}')
        tmp.write_bytes(pdf)
        os.replace(tmp, path)
        return path

    def delete(self, tag: int) -> Path:
        """Move the object to the trash, where a grown-up can get it back."""
        folder = self.folder(tag)
        if not folder.exists():
            raise model.ObjectError([f'no object has tag {tag}'])
        self.trash_dir.mkdir(parents=True, exist_ok=True)
        stamp = self._clock().replace(':', '').replace('+', '_')
        target = self.trash_dir / f'object-{folder.name}-{stamp}'
        os.rename(folder, target)
        return target

    # --- the atomic swap, as missions/store.py ------------------------------

    def _scratch(self, prefix: str, name: str) -> Path:
        return self.objects_dir / f'{prefix}{name}-{secrets.token_hex(4)}'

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
        for folder in sorted(self.objects_dir.iterdir()):
            name = folder.name
            if name.startswith(OUTGOING_PREFIX):
                target = self.objects_dir / name[len(OUTGOING_PREFIX):].rsplit('-', 1)[0]
                if not target.exists():
                    os.rename(folder, target)
                else:
                    shutil.rmtree(folder, ignore_errors=True)
            elif name.startswith(STAGING_PREFIX):
                shutil.rmtree(folder, ignore_errors=True)
