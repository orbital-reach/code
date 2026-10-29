"""Where tagged objects live on disk (D-052), beside the missions.

    ${ARM_STATION_DATA:-$HOME/.local/share/arm_station}/
        objects/tag_<NNN>/object.json
        objects/tag_<NNN>/picture.<ext>    its card's picture, if it has one
        objects/tag_<NNN>/tag.pdf          its printed tag, from PRINT TAG
        trash/object-tag_<NNN>-<stamp>/    deleted objects, restorable by hand

The same rules as missions/store.py, for the same reasons: never under a
colcon tree, one folder per object so one bad file costs one object, and
every save built in a staging copy and swapped in with two renames.

**The folder is named by the tag, and a tag never changes.** Its number is
on paper stuck to something; renumbering the folder would orphan it.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import shutil

from arm_station.missions.store import data_root, inside_colcon_tree
from arm_station.objects import model

OBJECTS_DIR = 'objects'
OBJECT_FILE = 'object.json'
TAG_PDF = 'tag.pdf'
PICTURE_STEM = 'picture'
STAGING_PREFIX = '.staging-'
OUTGOING_PREFIX = '.outgoing-'


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def folder_name(tag: int) -> str:
    return f'tag_{tag:03d}'


def objects_root() -> Path:
    return data_root() / OBJECTS_DIR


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
        """
        taken = set(reserved)
        for folder in list(self.objects_dir.iterdir()) + self._trashed():
            digits = folder.name.split('tag_', 1)[-1].split('-', 1)[0]
            if digits.isdigit():
                taken.add(int(digits))
        for tag in range(model.FIRST_TAG, model.LAST_TAG + 1):
            if tag not in taken:
                return tag
        raise model.ObjectError(['every tag number from 1 to 499 is taken'])

    def _trashed(self) -> list:
        if not self.trash_dir.is_dir():
            return []
        return [p for p in self.trash_dir.iterdir() if p.name.startswith('object-')]

    # --- writing ----------------------------------------------------------

    def save(self, obj: model.ScanObject, new_picture=None, *, new=False,
             remove_picture=False) -> model.ScanObject:
        """Write `obj`; `new_picture` is a file to copy in as its picture.

        `new=True` refuses to replace an existing folder, so a new object can
        never take over one that already has its tag.
        """
        now = self._clock()
        obj = replace(obj, created=obj.created or now, modified=now)
        if new_picture is not None:
            obj = replace(obj, picture=PICTURE_STEM + Path(new_picture).suffix.lower())
        elif remove_picture:
            obj = replace(obj, picture='')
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
            (staging / OBJECT_FILE).write_text(
                json.dumps(model.to_dict(obj), indent=2, ensure_ascii=False) + '\n',
                encoding='utf-8')
            self._swap_in(staging, final)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        return obj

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
