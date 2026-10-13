"""Piper, kept loaded: words in on stdin, a WAV per sentence out (D-033).

Run by the sound node with the Python of Piper's own venv
(scripts/install_voice.sh), never imported by the station: Piper and
onnxruntime live in that venv, not beside ROS. So this file imports nothing
but the standard library and piper.

    <venv>/bin/python piper_helper.py --model <voice>.onnx --cache <dir>

One JSON object per line each way. This is a private pipe between two
processes, not a ROS topic, so invariant 2 does not reach it.

    in:   {"id": 7, "text": "Step 1 of 2.\\nReach out."}
    out:  {"ready": true}                          once, when the voice has loaded
          {"id": 7, "file": "<cache>/<key>/000.wav"}  each sentence, in order, as it is made
          {"id": 7, "done": true}
          {"id": 7, "error": "..."}

**A sentence goes out as soon as it is made**, so the node starts speaking
while the rest of the page is still being made: 0.05 s to the first sentence
on a medium voice, 0.24 s on a high one, measured on the OptiPlex 2026-10-13.

**A newer page wins.** Between sentences the helper looks for a request
waiting behind the one it is making, and if there is one it drops the old
page unfinished, as it skips a waiting request that already has a newer one
behind it: a child who presses NEXT then LISTEN must not wait for the last
page to be made first. The node ignores the old page's replies either way.

**Pages are cached** in <cache>/<key>/, the key being the voice, the
settings and the words, so a page read twice comes off the disk the second
time. Oldest pages go first once the cache passes CACHE_LIMIT_BYTES.
"""

import argparse
import hashlib
import json
from pathlib import Path
import queue
import shutil
import signal
import sys
import threading
import wave

# A few thousand pages of speech (ESTIMATED: a page is a few hundred kB).
CACHE_LIMIT_BYTES = 300 * 1024 * 1024
DONE_MARK = 'done'


def send(message) -> None:
    sys.stdout.write(json.dumps(message) + '\n')
    sys.stdout.flush()


def page_key(model: str, settings: str, text: str) -> str:
    return hashlib.sha256(f'{model}\n{settings}\n{text}'.encode()).hexdigest()[:32]


def trim_cache(cache: Path, limit: int = CACHE_LIMIT_BYTES) -> None:
    """Remove the oldest pages until the cache is under `limit` bytes."""
    pages = []
    for folder in cache.iterdir() if cache.is_dir() else ():
        if folder.is_dir():
            size = sum(f.stat().st_size for f in folder.iterdir() if f.is_file())
            pages.append((folder.stat().st_mtime, size, folder))
    total = sum(size for _, size, _ in pages)
    for _, size, folder in sorted(pages):
        if total <= limit:
            break
        shutil.rmtree(folder, ignore_errors=True)
        total -= size


def write_sentence(path: Path, chunk, silence_s: float) -> None:
    """One sentence as a WAV, with `silence_s` of quiet after it, all at once."""
    part = path.with_suffix('.part')
    with wave.open(str(part), 'wb') as wav:
        wav.setframerate(chunk.sample_rate)
        wav.setsampwidth(chunk.sample_width)
        wav.setnchannels(chunk.sample_channels)
        wav.writeframes(chunk.audio_int16_bytes)
        frames = int(silence_s * chunk.sample_rate)
        wav.writeframes(b'\x00' * frames * chunk.sample_width * chunk.sample_channels)
    part.rename(path)


def speak(voice, config, number, text, folder: Path, silence_s: float,
          newer=lambda: False) -> None:
    """Make `text` into `folder`, a file per sentence, unless `newer()` says
    another page is waiting: then stop, unfinished and with no `done`."""
    if (folder / DONE_MARK).exists():
        folder.touch()                 # recently used: last to be trimmed
        for path in sorted(folder.glob('*.wav')):
            send({'id': number, 'file': str(path)})
        send({'id': number, 'done': True})
        return
    shutil.rmtree(folder, ignore_errors=True)    # a page cut off half-made
    folder.mkdir(parents=True)
    for index, chunk in enumerate(voice.synthesize(text, syn_config=config)):
        path = folder / f'{index:03d}.wav'
        write_sentence(path, chunk, silence_s)
        send({'id': number, 'file': str(path)})
        if newer():
            return
    (folder / DONE_MARK).touch()
    send({'id': number, 'done': True})


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--model', required=True)
    parser.add_argument('--cache', required=True)
    parser.add_argument('--length-scale', type=float, default=1.0)
    parser.add_argument('--sentence-silence', type=float, default=0.0)
    args = parser.parse_args(argv)

    # Ctrl+C at the station's terminal reaches this process too, and would
    # print a traceback into the node's log. It ends instead when the node
    # closes its input, or dies (the pipe closes), or by kill_sim.sh's TERM.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    from piper import PiperVoice, SynthesisConfig
    voice = PiperVoice.load(args.model)
    config = SynthesisConfig(length_scale=args.length_scale)
    cache = Path(args.cache)
    cache.mkdir(parents=True, exist_ok=True)
    trim_cache(cache)
    settings = f'{args.length_scale} {args.sentence_silence}'
    send({'ready': True})

    # Read on a thread of its own, so a request waiting can be seen while
    # a page is being made.
    requests = queue.Queue()

    def read():
        for waiting in sys.stdin:
            requests.put(waiting)
        requests.put(None)
    threading.Thread(target=read, daemon=True).start()

    while True:
        line = requests.get()
        if line is None:
            break
        if not requests.empty():
            continue                    # a newer one is already waiting
        try:
            request = json.loads(line)
            number, text = int(request['id']), str(request['text'])
        except (ValueError, KeyError, TypeError):
            continue
        folder = cache / page_key(Path(args.model).name, settings, text)
        try:
            speak(voice, config, number, text, folder, args.sentence_silence,
                  newer=lambda: not requests.empty())
        except Exception as error:                 # noqa: BLE001 - said, never fatal
            send({'id': number, 'error': f'{type(error).__name__}: {error}'})
    return 0


if __name__ == '__main__':
    sys.exit(main())
