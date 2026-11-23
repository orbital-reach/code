#!/usr/bin/env python3
"""
Speak every seed mission's pages ahead, for Station Lite's voice. D-069.

A school laptop runs nothing about speech (docs/station-lite.md s3): Lite
plays pages Piper spoke here, on the station host, where
scripts/install_voice.sh put Piper and its voices. This writes them into
lite/data/voice, a folder a page, filed as the station's own Piper helper
files them (arm_station's sound/piper_helper.py, `page_key`), so that what
Lite's voice (station_lite/sound.py, CachedVoice) looks for is what was
spoken:

    python3 lite/tools/make_voice.py            # speaks what is missing
    python3 lite/tools/make_voice.py --check    # says what is missing; exit 1 if any

The words of each page are the station's own: its MissionPanel, offscreen,
is put through every seed mission, briefing, steps and the last page, and
each page's `words()` is what LISTEN would send. They are spoken by the
station's helper itself, run with Piper's own Python, the station's voice
and its settings (sound/voice.py: the voice the node starts with, length
scale and the quiet between sentences), one page at a time: the helper
drops a page when a newer one is waiting.

lite/data/voice is not kept in git (lite/.gitignore): it is made here, and
by the packaging.
"""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

LITE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LITE))
import run_lite  # noqa: E402,I100

run_lite.set_path()
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


def mission_pages() -> list:
    """Every seed mission's pages, as LISTEN would read each: [(mission, words)]."""
    from PyQt5.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])   # noqa: F841 - widgets need one
    from arm_station.missions.store import MissionStore
    from arm_station.ui import mission_panel as mp
    store = MissionStore(Path(tempfile.mkdtemp()))
    store.ensure_seeded()
    panel = mp.MissionPanel(store)
    out = []
    for mission in store.load_all().missions:
        panel.start_mission(mission)
        while True:
            out.append((mission.id, panel.stack.currentWidget().words()))
            if panel.page == mp.PAGE_COMPLETE:
                break
            panel.next_step()
    return out


def speak(texts, folder: Path) -> list:
    """Speak `texts` into `folder` with the station's helper; return any errors."""
    from arm_station.sound.voice import (DEFAULT_LENGTH_SCALE, DEFAULT_PIPER_VOICE,
                                         DEFAULT_SENTENCE_SILENCE_S, HELPER, piper_files)
    files = piper_files(DEFAULT_PIPER_VOICE)
    if files is None:
        raise SystemExit(f'Piper voice {DEFAULT_PIPER_VOICE} is not installed here '
                         '(scripts/install_voice.sh)')
    python, model = files
    helper = subprocess.Popen(
        [str(python), str(HELPER), '--model', str(model), '--cache', str(folder),
         '--length-scale', str(DEFAULT_LENGTH_SCALE),
         '--sentence-silence', str(DEFAULT_SENTENCE_SILENCE_S)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    errors = []
    assert json.loads(helper.stdout.readline()).get('ready')
    for number, text in enumerate(texts):
        helper.stdin.write(json.dumps({'id': number, 'text': text}) + '\n')
        helper.stdin.flush()
        while True:
            answer = json.loads(helper.stdout.readline())
            if answer.get('id') != number:
                continue
            if 'error' in answer:
                errors.append(f'{text[:50]!r}: {answer["error"]}')
                break
            if answer.get('done'):
                break
    helper.stdin.close()
    helper.wait(timeout=60)
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--check', action='store_true',
                        help='speak nothing; exit 1 if a page is missing')
    args = parser.parse_args()
    from arm_station.sound.voice import (DEFAULT_LENGTH_SCALE, DEFAULT_PIPER_VOICE,
                                         DEFAULT_SENTENCE_SILENCE_S)
    from station_lite.sound import CachedVoice, VOICE_DIR
    voice = CachedVoice(DEFAULT_PIPER_VOICE, DEFAULT_LENGTH_SCALE, DEFAULT_SENTENCE_SILENCE_S)
    pages = mission_pages()
    texts = sorted({words for _mission, words in pages})
    missing = [t for t in texts if voice.page(t) is None]
    print(f'{len(pages)} pages in {len({m for m, _ in pages})} seed missions, '
          f'{len(texts)} different; {len(missing)} not spoken yet')
    if args.check:
        return 1 if missing else 0
    errors = speak(missing, VOICE_DIR) if missing else []
    for error in errors:
        print('error:', error)
    still = [t for t in texts if voice.page(t) is None]
    size = sum(f.stat().st_size for f in VOICE_DIR.rglob('*') if f.is_file())
    print(f'{len(texts) - len(still)} of {len(texts)} spoken, {size / 1e6:.1f} MB')
    return 1 if still or errors else 0


if __name__ == '__main__':
    sys.exit(main())
