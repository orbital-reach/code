# Station sound: music and LISTEN

> STATUS: EMPIRICAL for what is marked measured (2026-10-13, OptiPlex 5060).
> The tests and probes here are silent: songs into a fakesink or a silent
> song, the voice at volume -100. **Heard by the operator, 2026-10-13:** the
> three voice samples (ljspeech-high chosen), and LISTEN over a mission's
> music, twice reported as the voice dimming with the music (section 7: the
> second report found the real cause). **Not yet confirmed by ear:** that
> fix (771a60a), and headphones taking over from the speaker. Section 4 is
> the listening test.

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
  The voice is Piper's, close to a person's, where `scripts/install_voice.sh`
  has run (the OptiPlex, 2026-10-13); else espeak-ng's robotic one.
  The music plays at half its recorded level, below the voice, and drops to
  a tenth while the voice reads (section 7 has why).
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
| Voice | `sound/voice.py`: Piper through `sound/piper_helper.py`, else speech-dispatcher's espeak-ng |
| Piper and its voices | `~/.local/share/arm_station_voice/` (`venv/`, `voices/`), from `scripts/install_voice.sh` |
| Which voice | `~/.config/arm_station/voice`: a voice's name, or `espeak`; no file means `en_US-ljspeech-high` |
| Pages already spoken | `~/.cache/arm_station/speech/`, trimmed oldest first past 300 MB |
| A sample of each voice | `~/.local/share/arm_station_voice/samples/` (First Flight's briefing and step 1) |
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
| `voice` | `''` | a voice's name or `espeak`; empty means the `voice` file above |
| `piper_length_scale` | 1.1 | Piper's speed, above 1 slower. ESTIMATED: a little slow for young listeners |
| `piper_sentence_silence` | 0.25 | seconds of quiet after each sentence. ESTIMATED |
| `speech_rate` | -15 | espeak only: -100 to 100, 0 is its normal. ESTIMATED: a little slow for young readers |
| `speech_volume` | 100 | -100 to 100, both voices (Piper's 0 to 1 from it). -100 is silent: how the tests below ran |
| `speech_language` | `en-us` | espeak only |
| `music_volume` | 0.5 | the music's level, as a share of the song as recorded, when nothing is being read. From measured levels (section 7) |
| `duck_volume` | 0.1 | the music's level while the voice reads, the same way. From measured levels (section 7) |

`/station/sound/state` is `NO_VOICE`, `READY` or `SPEAKING`. SPEAKING ends
when the voice's last sentence has played (Piper) or speech-dispatcher says
the words ended, or after 10 s + 0.15 s per character if neither happens
(speechd's Python client can lose that word). The log's first line says
which voice it chose: `voice: Piper en_US-ljspeech-high, ...` or
`voice: speech-dispatcher, ...`.

The node plays only files inside `$ARM_STATION_DATA` with a song's ending; a
refused path is logged (`music: refused ...`) and stops the music.

## 4. How to check it

**Silently, as on 2026-10-13** (no one hears anything):

```bash
# Tests: no sound device touched. Run from src/arm_station.
python3 -m pytest -q test/test_sound.py test/test_sound_station.py test/test_sound_piper.py

# The node is playing: its streams show in PipeWire as "Arm station: music"
# and "Arm station: voice". Their volumes should read 1.0: the station's
# levels are inside its own pipelines (section 5), not on these.
wpctl status | sed -n '/Streams:/,/^$/p'
```

**By ear: the test nobody has done yet.** On the station, with the icon:

1. Options, then Music between missions, then Add a song from a file...;
   pick an MP3. It should start at once. If it is too loud or quiet, use
   the desktop's volume: the station has no volume control of its own.
   The music plays at half its recorded level on purpose, so that the voice
   is louder than it; set the desktop's volume with the music playing.
2. Open a mission and press LISTEN on its briefing. The voice reads the
   mission's name, then its words, and the music drops while it speaks.
   STOP stops it, and so does NEXT.
3. Plug headphones into the jack. Sound should move to them and the speaker
   should go quiet; unplugged, it should come back to the speaker. If it
   does not, open Settings, then Sound, and look at Output Device.
4. Edit a mission, Choose music, Save, open it: its song replaces the
   between-missions song, and BACK brings that one back.
5. The voice: play the three samples and pick one (section 6 says how to
   switch). Each reads First Flight's briefing and its first step, as LISTEN
   would:

   ```bash
   pw-play ~/.local/share/arm_station_voice/samples/en_US-ljspeech-high.wav     # chosen 2026-10-13
   pw-play ~/.local/share/arm_station_voice/samples/en_US-ljspeech-medium.wav
   pw-play ~/.local/share/arm_station_voice/samples/en_US-kristin-medium.wav
   ```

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

**WirePlumber gives a new stream the volume last set on any stream of its
name.** Heard as the voice dimming with the music, from the second page on:

```
the voice is quieter on every page after the first, as quiet as the ducked music
```

WirePlumber's `restore-stream` keys a stream by the first of `media.role`,
`application.id`, `application.name`, `media.name`, `node.name` that it has
(`/usr/share/wireplumber/scripts/restore-stream.lua`, `findSuitableKey`). It
saves every volume change on a stream under that key, one second later, and
sets the saved volume on each new stream with the same key. playbin's
`volume` property *is* the stream's volume (pulsesink takes it over), and the
voice's playbin makes a new stream for each page. Both players had the one
name, so each page's voice stream started at whatever the music was last set
to: 0.1 during a reading. **Rules that follow:** set levels on a `volume`
element inside the pipeline, never playbin's `volume`; and give each kind of
sound its own stream name (`station_sink` in `sound/music.py`).

Two things that looked like fixes and were not, both measured 2026-10-13:

- **`state.restore-props=false` on the stream does not opt out.** Set
  through pulsesink's `stream-properties`, it reached the node (pw-dump showed
  it), and WirePlumber still saved 0.3 and restored it on the next stream.
  The script compares the property with a Lua `false`, and a stream's
  properties arrive as text. Only WirePlumber's own config rules can set it.
- **Grepping the state file for the name finds nothing.** WirePlumber writes
  spaces as `\s`: `Arm\sstation\smusic`. Search for one word of the name.

**A script's `QTimer.singleShot` before the `QApplication` exists never
fires**; Qt prints this once per timer and carries on:

```
QObject::startTimer: Timers can only be used with threads started with QThread
```

It cost one run of the end-to-end script below. Start timers after
`station_app.main` has made the app. The script wraps `quit_on_signals`, the
first thing `main` calls after it.

## 6. The natural voice: Piper

Installed on the OptiPlex 2026-10-13 by `scripts/install_voice.sh`: piper-tts
1.8.0 from pip into its own venv (no apt package for Ubuntu 24.04, and a venv
keeps onnxruntime and its numpy away from ROS's), and three voices from
Hugging Face. No sudo; offline after. Re-running it is safe. The node uses
Piper wherever it finds the venv and the chosen voice, and espeak-ng
everywhere else.

**The voices, chosen by licence.** Only voices whose recordings are free to
use, and trained from scratch, read from each `MODEL_CARD` 2026-10-13:

| Voice | Recordings | Speed on the OptiPlex (measured) |
|---|---|---|
| `en_US-ljspeech-high`, **the default**: the operator's pick by ear, 2026-10-13 | LJ Speech, public domain | first sentence 0.24 s, a page 2.65 s; through the helper 0.14 s and 1.6 s |
| `en_US-ljspeech-medium`, the same voice, ~5x quicker to make | LJ Speech, public domain | first sentence 0.05 s, a page 0.52 s |
| `en_US-kristin-medium`, a different woman | LibriVox, public domain | first sentence 0.05 s, a page 0.52 s |

Left out: `lessac`, Piper's best-known voice, whose dataset is licensed only
to whoever registers for it; voices fine-tuned from lessac (`amy`, `joe`, and
others); and non-commercial ones (`ryan`, `hfc_female`, `hfc_male`). Another
voice is `scripts/install_voice.sh <name>`, after reading its `MODEL_CARD`.

**Switching:** put its name in `~/.config/arm_station/voice` and restart the
station. `espeak` brings the robotic voice back. A name not installed falls
back to espeak, and the log says so.

```bash
echo en_US-ljspeech-high > ~/.config/arm_station/voice
```

**How it runs.** Loading a voice takes about 2 s, so it is done once: the
node starts `piper_helper.py` with the venv's Python, and the helper keeps the
voice loaded and makes each page into a WAV per sentence, saying each one's
path as soon as it is made. The node plays them back to back as they arrive,
so speech starts after the first sentence is made, not the whole page. A page
spoken before comes from the cache. A newer page cuts off the one being made
(a child pressing NEXT then LISTEN never waits for the old page). If the
helper dies, the node reads with espeak from then on and logs it.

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

**2026-10-13, Piper**, each voice loaded and made First Flight's briefing
(173 characters) and its first step, a sentence at a time:

```
en_US-ljspeech-high      load 2.32 s | briefing first sentence 0.24 s, all 2.65 s for  10.7 s of speech
en_US-ljspeech-medium    load 2.09 s | briefing first sentence 0.05 s, all 0.52 s for  10.8 s of speech
en_US-kristin-medium     load 2.05 s | briefing first sentence 0.05 s, all 0.52 s for  11.5 s of speech
```

The helper, ljspeech-medium: ready 2.14 s after starting; the briefing's four
sentences out at 0.06, 0.11, 0.27 and 0.51 s; the same page again, all four at
once from the cache.

The installed `station_app.main` again, offscreen against the installed node,
now speaking with Piper at volume -100:

```
voice: Piper en_US-ljspeech-medium, speed 1.1, 0.25 s between sentences, volume -100
 5.51 s  SPEAKING   8.29 s  READY     "Quiet Mission. Nothing to hear.": 2.78 s, made and played
12.52 s  LISTEN then NEXT at once: SPEAKING, READY the same 0.01 s
after SIGINT: no sound node and no piper_helper left running
# test_sound_piper.py + test_sound.py + test_sound_station.py: 143 passed;
# arm_station suite: 1458 passed
# negative controls on a copy: a sentence arriving as the last one ends never
# started, an old page's sentences let through, no espeak fallback, playbin's
# auto-flush-bus off, a helper that a newer page cannot cut: each failed
# exactly its test; the unbroken copy passed
```

The tests' first draft had missed three of those five. The late sentence only
goes wrong in a 0.1 s window, a fake helper that answered at once never let an
old page's sentences arrive late, and the bus-flushing code they were meant to
hold up was redundant: playbin empties its bus on the way to NULL by itself
(`auto-flush-bus`, on by default), so that code was taken out and the test now
holds GStreamer's behaviour instead.

**2026-10-13, the operator: "when music is playing for a mission, and i click
the read icon, both the voice and the music dims, rather than just the
music, so it is hard to hear the speaker."** The duck was 0.25 of the music's
full level. **Superseded, the same day:** "nothing turned the voice down" was
written here, and was wrong from the second page on (next entry). A silent probe (the real node, music
player and PiperVoice, a silent song and a silent sentence, through the real
output) read PipeWire's volumes:

```
music alone              output device 0.40   music stream 1.0
music ducked, then LISTEN output device 0.40   music stream 0.25   voice stream 1.0
after                    output device 0.40   music stream 1.0    voice stream 1.0
```

The voice's stream was also made 2 s after the duck, in case the desktop
handed the new stream the music's remembered volume (both streams are called
"Arm station music"). It did not: 1.0 again. What the levels showed instead,
measured over 0.4 s windows while sounding:

```
arcade_1.mp3 (First Flight's song)     median -16.2 dBFS, 90th pct -12.0, peak -0.1
space_1.mp3 (between missions)         median -15.4 dBFS, 90th pct -13.1, peak -0.7
Piper en_US-ljspeech-high              median -19.3 dBFS, 90th pct -15.2, peak  0.0
Piper en_US-ljspeech-medium            median -18.9 dBFS
Piper en_US-kristin-medium             median -16.7 dBFS
```

The voice was about 3 dB quieter than the music at full level, and with its
peaks already at full scale it cannot be raised without distorting. Ducking
the music 12 dB therefore dropped the whole room and left a voice no louder
than the music had been: heard as both dimming. Fixed by playing the music
at 0.5 always (-6 dB: the songs at about -22, under the voice) and 0.1 while
the voice reads (-20 dB: about 17 dB under it), so LISTEN makes the room a
little louder, not quieter. The probe again: music 0.5, then 0.1 with the
voice at 1.0, then 0.5; output device 0.40 throughout.
`test_the_music_sits_under_the_voice_always_and_well_under_it_while_it_reads`
holds the levels to these numbers, and failed with the old ones (a copy). A
song mastered much louder than these two could still crowd the voice; the
fix for that would be measuring each song's loudness as it is added. Not yet
heard by the operator.

**2026-10-13, the operator again: "you fixed it on the mission start screen
for one mission, and none of the other mission start screens or steps
screens, even for that mission."** With the station still running, PipeWire
showed the voice turned down after all:

```
83 Arm station music | Playback Stream | running | channelVolumes [0.500001, 0.500001]   <- the music, stereo
84 Arm station music | Playback Stream | running | channelVolumes [0.099999]             <- the voice, mono, at the duck
```

And WirePlumber's state held a volume for the name both streams shared:

```
Output/Audio:application.name:Arm\sstation\smusic:channelVolumes=0.5000011920929;0.5000011920929;
```

Section 5 has the mechanism. The probe before had read one page; the first
voice stream of a session is made before anything is remembered under the
name, and came out at 1.0, which was taken to prove nothing dimmed the
voice. One case is not the case: the next page's stream would have shown
it. So the first report was most likely this too; the levels above are
kept, as the voice really is quieter than the songs.

Fixed by moving every level into the station's own pipelines (a `volume`
element on each player, set as playbin's audio filter) and giving the two
streams their own names, `Arm station: music` and `Arm station: voice`, which
WirePlumber had never seen. A silent probe then read three pages in a row:

```
music alone:          music gain 0.50, voice gain 1.00 | streams: music 1.0
page 1 being read:    music gain 0.10, voice gain 1.00 | streams: music 1.0, voice 1.0
after page 1:         music gain 0.50, voice gain 1.00 | streams: music 1.0, voice 1.0
page 2, page 3:       the same, each
WirePlumber saved:    Arm\sstation:\smusic 1.0, Arm\sstation:\svoice 1.0
```

Tests hold both players to a gain, never playbin's own volume, and the
names apart; each failed with the old behaviour put back (a copy). Not yet
heard by the operator.
