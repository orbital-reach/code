"""Songs: which files the station plays, and the song for between missions (D-033).

No Qt and no ROS. The mission editor and the Options menu use this to take a
teacher's file in; the sound node uses `playable` to refuse anything else.

    ${ARM_STATION_DATA:-$HOME/.local/share/arm_station}/music/   songs for between missions
    ~/.config/arm_station/idle_music                             which one plays, by file name
    ~/.config/arm_station/music_mute                             `muted`, or `on` (2026-11-18)

**A song is checked by its first bytes as well as its name.** A renamed PDF
or a phone's DRM file would be taken in happily on its name alone, and the
first anyone would hear of it is silence in front of the children. The
check is cheap and needs no decoder, so the GUI can make it without touching
GStreamer.

The choice is kept as a file NAME inside the music folder, never a path, so
it still holds if the data folder is moved or copied to another trailer.
"""

import os
from pathlib import Path
import shutil

from arm_station.missions import model
from arm_station.missions.store import data_root, MUSIC_DIR

# A song is copied, never shrunk: there is no re-encoding here. 50 MB is a
# five-minute WAV, or an hour of MP3; anything bigger is almost certainly not
# what a teacher meant to pick, and a mission has to fit on a USB stick.
MAX_SONG_BYTES = 50 * 1024 * 1024

FILE_FILTER = 'Music ({})'.format(' '.join(f'*{e}' for e in model.MUSIC_EXTENSIONS))

IDLE_FILE = 'idle_music'
# Options' "Mute the background music" (D-033, amended 2026-11-18): every
# song, in a mission, on its finished page and between missions. The
# objects' sounds and the voice have their own switches.
MUTE_FILE = 'music_mute'
MUTED = 'muted'


class SongError(ValueError):
    """A file the station will not take as a song. The message is for a teacher."""


def looks_like_music(head: bytes) -> bool:
    """Whether `head`, a file's first 12 bytes, starts like a song we play."""
    if head.startswith((b'ID3', b'OggS', b'fLaC')):
        return True
    if head[:4] == b'RIFF' and head[8:12] == b'WAVE':
        return True
    if head[4:8] == b'ftyp':                      # MP4 audio: .m4a
        return True
    # An MP3 with no ID3 tag starts straight on a frame: 11 sync bits.
    return len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0


def check_song(path, what='songs') -> None:
    """Raise SongError saying why `path` is not a song the station can play.

    `what` names them in the size limit's words: an object's sound (D-062)
    is checked here too.
    """
    path = Path(path)
    if path.suffix.lower() not in model.MUSIC_EXTENSIONS:
        raise SongError(f'{path.name} is not a kind of music file this station plays '
                        f'(use {", ".join(e[1:].upper() for e in model.MUSIC_EXTENSIONS)})')
    try:
        size = path.stat().st_size
        with path.open('rb') as handle:
            head = handle.read(12)
    except OSError as error:
        raise SongError(f'{path.name} could not be read ({error.strerror})')
    if size > MAX_SONG_BYTES:
        raise SongError(f'{path.name} is {size // (1024 * 1024)} MB; {what} can be up to '
                        f'{MAX_SONG_BYTES // (1024 * 1024)} MB (an MP3 is much smaller)')
    if not looks_like_music(head):
        raise SongError(f'{path.name} does not look like a music file inside, '
                        'whatever its name says')


def music_dir(root=None) -> Path:
    return Path(root or data_root()) / MUSIC_DIR


def songs(root=None) -> list[Path]:
    """The songs in the music folder, A to Z. Empty if there is no folder."""
    folder = music_dir(root)
    try:
        found = [p for p in folder.iterdir()
                 if p.is_file() and not p.name.startswith('.')
                 and p.suffix.lower() in model.MUSIC_EXTENSIONS]
    except OSError:
        return []
    return sorted(found, key=lambda p: p.name.lower())


def add_song(source, root=None) -> Path:
    """Copy `source` into the music folder, under a name not yet taken.

    Checked first, so a file that will not play never reaches the folder.
    """
    check_song(source)
    source = Path(source)
    folder = music_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    suffix = source.suffix.lower()
    stem = model.slugify(source.stem)[:48]
    target, number = folder / f'{stem}{suffix}', 2
    while target.exists():
        target = folder / f'{stem}_{number}{suffix}'
        number += 1
    temp = target.with_name(f'.{target.name}.part')
    shutil.copyfile(source, temp)
    os.replace(temp, target)
    return target


def idle_file(config_home=None) -> Path:
    base = config_home or os.environ.get('XDG_CONFIG_HOME') \
        or str(Path.home() / '.config')
    return Path(base) / 'arm_station' / IDLE_FILE


def read_idle_choice(config_home=None):
    """The chosen song's file name, or None for no music."""
    try:
        text = idle_file(config_home).read_text(encoding='utf-8')
    except OSError:
        return None
    name = text.strip().split('\n')[0].strip() if text.strip() else ''
    if not name or '/' in name or name.startswith('.'):
        return None
    return name if name.lower().endswith(model.MUSIC_EXTENSIONS) else None


def save_idle_choice(name, config_home=None) -> Path:
    """Save the choice (a file name in the music folder, or None), all at once."""
    if name is not None and ('/' in name or not name.lower().endswith(model.MUSIC_EXTENSIONS)):
        raise ValueError(f'{name!r} is not a song file name')
    path = idle_file(config_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text((name or '') + '\n', encoding='utf-8')
    os.replace(temp, path)
    return path


def mute_file(config_home=None) -> Path:
    base = config_home or os.environ.get('XDG_CONFIG_HOME') \
        or str(Path.home() / '.config')
    return Path(base) / 'arm_station' / MUTE_FILE


def read_music_muted(config_home=None) -> bool:
    """Whether Options has muted the music. No file, or one that makes no sense: not muted."""
    try:
        return mute_file(config_home).read_text(encoding='utf-8').split()[:1] == [MUTED]
    except (OSError, UnicodeDecodeError):
        return False


def save_music_muted(muted: bool, config_home=None) -> Path:
    """Keep the music's mute, written by rename so a reader never sees it half written."""
    path = mute_file(config_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text((MUTED if muted else 'on') + '\n', encoding='utf-8')
    os.replace(temp, path)
    return path


def idle_song(root=None, config_home=None):
    """The song for between missions, or None: none chosen, or it is gone."""
    name = read_idle_choice(config_home)
    if name is None:
        return None
    path = music_dir(root) / name
    return path if path.is_file() else None


def playable(path, root=None) -> bool:
    """Whether the sound node may play `path`: a song inside the data folder.

    The node takes paths from a topic, which anything on the ROS graph can
    publish. This keeps it to teacher content, as the store keeps a
    mission's pictures inside its own folder.
    """
    try:
        resolved = Path(path).resolve()
        inside = Path(root or data_root()).resolve()
    except (OSError, RuntimeError):
        return False
    return (resolved.is_relative_to(inside) and resolved.is_file()
            and resolved.suffix.lower() in model.MUSIC_EXTENSIONS)
