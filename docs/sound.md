# Station sound: music and LISTEN

> STATUS: EMPIRICAL for what is marked measured (2026-10-13, OptiPlex 5060,
> all of it silent: songs into a fakesink or a silent song, the voice at
> volume -100). **NOT YET HEARD:** nobody has listened to the music or the
> voice through the speaker or headphones, and headphones taking over from
> the speaker has not been tried. Section 4 is that listening test.
> Section 6 (a natural voice) is FORWARD-LOOKING INTENT.

*Started 2026-10-13. The decision is D-033 in `station-decisions.md`; the
topics are in `station-contracts.md` section 3.*

## 1. What the operator gets

- **A song for each mission.** In the mission editor, "Background music":
  Choose music, Change music, Remove music, like the pictures. The song is
  copied into the mission's folder and plays over and over from the moment
  the mission opens until it closes. A mission with no song is silent.
- **A song between missions.** Options, then "Music between missions": No
  music, the songs in the music folder A to Z (the playing one ticked), "Add a
  song from a file...", and a greyed line saying where the folder is. Asks
  for the PIN (D-032). A new choice plays at once unless a mission is open.
- **LISTEN on every mission page** (the briefing, each step, the finish),
  left of BACK. It reads the page's heading and words aloud, and becomes STOP
  while it reads. NEXT, BACK or any other page change stops the reading.
  While the voice reads, the music drops to a quarter and comes back after.
  LISTEN is not shown when there is no voice.
- **Headphones or the speaker:** everything plays to the machine's default
  output. PipeWire's WirePlumber moves it to the headphone jack when
  something is plugged in. Nothing in the station chooses.
- Songs: MP3, M4A, OGG, Opus, FLAC or WAV, up to 50 MB.

## 2. Where things live

| What | Where |
|---|---|
| A mission's song | `$ARM_STATION_DATA/missions/<id>/music/<name>` (`mission.json`'s `music`, schema 3) |
| Songs for between missions | `$ARM_STATION_DATA/music/` (default `~/.local/share/arm_station/music/`) |
| Which one plays between missions | `~/.config/arm_station/idle_music`, a file name or empty |
| The node | `arm_station/sound/node.py`, `ros2 run arm_station sound`, log `/tmp/arm_station_sound.log` |
| Music player | `sound/music.py` (GStreamer playbin) |
| Voice | `sound/voice.py` (speech-dispatcher, espeak-ng) |
| Which song when, and what a page reads | `sound/director.py` |
| File checks, the music folder, the choice | `sound/library.py` |

A teacher can also copy songs into the music folder with the file manager.
The menu is refilled each time it opens, so no restart is needed. `~/.local`
is hidden in the file manager (Ctrl+H shows it).

## 3. The sound node

Started by `run_station.sh` on every machine, after the lights. Stopped by
`kill_sim.sh` (its name is in `lib_sim_procs.sh`'s list).

| Parameter | Default | |
|---|---|---|
| `speech_rate` | -15 | -100 to 100, 0 is espeak's normal. ESTIMATED: a little slow for young readers |
| `speech_volume` | 100 | -100 to 100. -100 is silent: how the tests below ran |
| `speech_language` | `en-us` | |
| `duck_volume` | 0.25 | the music's share of its own volume while the voice reads. ESTIMATED |

`/station/sound/state` is `NO_VOICE`, `READY` or `SPEAKING`. SPEAKING ends
when speech-dispatcher says the words ended, or after 10 s + 0.15 s per
character if it never does (its Python client can lose that word).

The node plays only files inside `$ARM_STATION_DATA` with a song's ending; a
refused path is logged (`music: refused ...`) and stops the music.

## 4. How to check it

**Silently, as on 2026-10-13** (no one hears anything):

```bash
# Tests: no sound device touched. Run from src/arm_station.
python3 -m pytest -q test/test_sound.py test/test_sound_station.py

# The node is playing: its stream shows in PipeWire as "Arm station music".
wpctl status | sed -n '/Streams:/,/^$/p'
```

**By ear: the test nobody has done yet.** On the station, with the icon:

1. Options, then Music between missions, then Add a song from a file...;
   pick an MP3. It should start at once. If it is too loud or quiet, use
   the desktop's volume: the station has no volume control of its own.
2. Open a mission and press LISTEN on its briefing. The voice reads the
   mission's name, then its words, and the music drops while it speaks.
   STOP stops it, and so does NEXT.
3. Plug headphones into the jack. Sound should move to them and the speaker
   should go quiet; unplugged, it should come back to the speaker. If it
   does not, open Settings, then Sound, and look at Output Device.
4. Edit a mission, Choose music, Save, open it: its song replaces the
   between-missions song, and BACK brings that one back.

What was known on 2026-10-13: the card is the OptiPlex's `ALC3234 Analog`,
with ports `Speakers` (active, availability "unknown"), `Headphones`
("not available" with nothing plugged in) and `Line Out`. The sink was at
40 % volume.

## 5. Traps

**Starting GStreamer before ROS's first node aborts the process.**
`libgstreamer-1.0.so.0` links `libunwind.so.8`. GObject loads it into the
global symbol scope, and its `_Unwind_*` functions then handle C++ exceptions
for every library that has not unwound one yet. Fast DDS throws and catches
exceptions while it sets up a participant, and through libunwind's version
they cannot be caught:

```
terminate called after throwing an instance of 'boost::interprocess::interprocess_exception'
```

```
Fatal Python error: Aborted
```

pytest shows the second, at `rclpy/node.py", line 188 in __init__`. gdb shows
`__libunwind_Unwind_Resume () at /lib/x86_64-linux-gnu/libunwind.so.8` under
`eprosima::fastdds::rtps::SharedMemTransport::CreateInputChannelResource`.
Measured 2026-10-13: `import rclpy`, then `Gst.init`, then the first `Node`
aborted 3 runs of 3. GStreamer imported *before* `import rclpy` did not abort,
and neither did a Node made before GStreamer (one run each). **The fix is in `sound/music.py`**:
`ctypes.CDLL('libgcc_s.so.1', mode=ctypes.RTLD_GLOBAL)` before `import gi`,
which puts the C++ runtime's own unwinder ahead of libunwind's: 3 runs of 3
fine. `test_gstreamer_first_does_not_break_ros_in_the_same_process` holds it,
in a child process. It failed with the line removed (a broken copy, not the
tree), but only once its imports were in the aborting order: with GStreamer
imported first it passed with or without the fix. Anything else that loads
GStreamer through `gi` into a ROS process needs the same line first.

**A script's `QTimer.singleShot` before the `QApplication` exists never
fires**; Qt prints this once per timer and carries on:

```
QObject::startTimer: Timers can only be used with threads started with QThread
```

It cost one run of the end-to-end script below. Start timers after
`station_app.main` has made the app. The script wraps `quit_on_signals`, the
first thing `main` calls after it.

## 6. A natural voice (FORWARD-LOOKING)

espeak-ng is what the desktop has: offline, nothing to download, and it starts
speaking in 0.05 s (measured). It also sounds robotic. Piper is a free,
offline neural voice that sounds close to a person. It needs a one-time
download of its program (pip, into a venv: there is no apt package for
Ubuntu 24.04) and of a voice (tens of MB, ESTIMATED). It would be a second
class in `voice.py` with the same `say`, `stop` and `busy`, writing a WAV that
the node plays through GStreamer, with each page cached by its words so a
second LISTEN starts at once. Nothing of it is built or installed.

## 7. Evidence

**2026-10-13, OptiPlex, formats.** A 0.9 s tone encoded by GStreamer into
each format, then decoded to its end by `playbin` into a fakesink: MP3, M4A
(AAC, through `gstreamer1.0-libav`'s `avdec_aac`), OGG, Opus, FLAC and WAV all
decoded. Looping in `MusicPlayer` with a real-time fakesink: each started over
3 times in 3 s, no errors.

**2026-10-13, the installed node alone,** on ROS domain 194, a silent MP3:

```
state (latched): READY
while the silent song played:  "Arm station music"  output_FL/FR > ALC3234 Analog [active]
a song outside the data folder: music: refused ...: not a song in .../data   (stream gone)
SIGINT: stopped, no SIGTERM needed
```

**2026-10-13, speech-dispatcher**, volume -100, rate -15: module `espeak-ng`,
BEGIN 0.05 s after the request, END at 3.69 s for "Step one of two. Reach out
and grab the panel."

**2026-10-13, the installed `station_app.main`, offscreen,** on domain 194
against the installed node (voice at -100), a mission with its own silent song,
the between-missions song chosen in a scratch `XDG_CONFIG_HOME`:

```
 3.04 s  sound state READY; LISTEN shown: True; music: Arm station music
 3.51 s  opened quiet_mission                    node: music: .../missions/quiet_mission/music/mission_song.mp3
 5.50 s  LISTEN pressed on the briefing
 6.20 s  state SPEAKING, button 'STOP'
         READY 2.87 s after SPEAKING (the voice's own END)
12.51 s  LISTEN then NEXT at once: SPEAKING, then READY 0.01 s later
14.02 s  BACK to the list                        node: music: .../music/quiet_song.mp3
# test_sound.py + test_sound_station.py: 113 passed; arm_station suite: 1427 passed
# negative controls on a copy: no unwinder fix, NEXT without its stop, and a
# node that plays any path each failed exactly its test; the unbroken copy passed
```
