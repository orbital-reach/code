# Station sound: music and LISTEN

> STATUS: EMPIRICAL for what is marked measured (2026-10-13, OptiPlex 5060).
> The tests and probes here are silent: songs into a fakesink or a silent
> song, the voice at volume -100. **Heard by the operator, 2026-10-13:** the
> three voice samples (ljspeech-high chosen), and LISTEN over a mission's
> music, twice reported as the voice dimming with the music (section 7: the
> second report found the real cause). **Not yet confirmed by ear:** that
> fix (771a60a), and headphones taking over from the speaker. Section 4 is
> the listening test. **Section 8, the panel's speakers (D-060), is
> FORWARD-LOOKING:** built and rehearsed on the OptiPlex 2026-11-05, never
> run on the panel's Pi. **Section 9, the tagged objects' sounds (D-062),
> is FORWARD-LOOKING too:** built and tested silently 2026-11-06, its levels
> measured into a fakesink; nobody has heard it, and it has not run end to
> end in the twin. **Section 10, the radar and the sound finder (D-064),
> likewise:** drawn and tested offscreen 2026-11-06, pictures looked at as
> PNGs, never seen on the station's screen. **The finished page's song
> (2026-11-11)** is built and tested silently, as section 1 says; nobody
> has heard it or seen its editor row on the station. **Section 11, the
> Volume slider (2026-11-11),** likewise: tested silently, never heard.
> **Section 12, muting the music (2026-11-18),** the same.

*Started 2026-10-13. The decision is D-033 in `station-decisions.md`; the
topics are in `station-contracts.md` section 3.*

## 1. What the operator gets

- **A song for each mission.** In the mission editor, "Background music":
  Choose music, Change music, Remove music, like the pictures. The song is
  copied into the mission's folder and plays over and over from the moment
  the mission opens until it closes. A mission with no song is silent.
- **A song for the finished page** (2026-11-11, D-033 amended). In the
  mission editor, under the background music: "Music for the finished
  page", with the same three buttons. From MISSION ACCOMPLISHED it takes
  over from the mission's song, over and over, until the mission closes
  (CHOOSE ANOTHER MISSION, or any other way back to the list or the
  welcome page). A mission without one keeps its own song playing to the end
  (it does not start over); a silent mission with one is silent until the
  finish. The operator chose the loop over playing it once.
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
- **The control panel's speakers too**, where `panel.toml` has a
  `[speaker]` table: a copy of that output goes to speakers on the panel's
  Pi. Muting this machine mutes only this machine (section 8).
- **Sounds on tagged objects** (D-062): a teacher may give an object in
  OBJECTS AND TAGS a sound. Faint once a camera has seen its tag, louder
  near the arm, in full when it is scanned (section 9).
- **A Volume slider in CONTROLS** (2026-11-11), beside the flashlight's:
  everything above turned down together, nothing else on the machine;
  remembered across restarts (section 11).
- **Options can mute the music alone** (2026-11-18): "Mute the background
  music", beside the objects' mute, behind the PIN. Every song goes quiet;
  the voice and the objects' sounds do not (section 12).
- Songs: MP3, M4A, OGG, Opus, FLAC or WAV, up to 50 MB.

## 2. Where things live

| What | Where |
|---|---|
| A mission's song | `$ARM_STATION_DATA/missions/<id>/music/<name>` (`mission.json`'s `music`, schema 3) |
| Its finished page's song | the same folder (`mission.json`'s `complete.music`, schema 7) |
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
| The panel's speakers: the station's half | `panel/speaker.py`, `ros2 run arm_station panel_speaker`, log `/tmp/arm_station_panel_speaker.log` (section 8) |
| The panel's speakers: the Pi's half | `scripts/panel_player.py`, piped to the Pi over SSH; its output in `/tmp/arm_station_panel_speaker_pi.log` |
| The Volume slider and its level | `ui/volume.py`, `sound/volume.py`; kept in `~/.config/arm_station/volume` (section 11) |
| Whether the music is muted | `~/.config/arm_station/music_mute`, `muted` or `on`; no file is on (section 12) |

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
| `desktop_volume` | 1.0 | the computer's own volume, on wpctl's scale, put there and unmuted once as the node starts (section 11, 2026-12-04). Below 0 leaves it alone |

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
   the desktop's volume. The Volume slider in CONTROLS (section 11) only
   turns the station down from there, so set the desktop with it at 100%.
   The music plays at half its recorded level on purpose, so that the voice
   is louder than it; set the desktop's volume with the music playing.
2. Open a mission and press LISTEN on its briefing. The voice reads the
   mission's name, then its words, and the music drops while it speaks.
   STOP stops it, and so does NEXT.
3. Plug headphones into the jack. Sound should move to them and the speaker
   should go quiet; unplugged, it should come back to the speaker. If it
   does not, open Settings, then Sound, and look at Output Device.
4. Edit a mission, Choose music, Save, open it: its song replaces the
   between-missions song, and BACK brings that one back. Then edit it
   again, Choose music under "Music for the finished page", Save, and fly
   it to the end: at MISSION ACCOMPLISHED that song takes over, and CHOOSE
   ANOTHER MISSION brings the between-missions song back.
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

## 8. The panel's speakers (D-060)

*Started 2026-11-05. Built and rehearsed on the OptiPlex; **never run on
the panel's Pi**, which was off the network that evening (`ssh: connect to
host 192.168.0.73 port 22: No route to host`).*

The music and the voice also come out of speakers plugged into the
control panel's Pi (a Raspberry Pi 1 B+, `control-panel.md` s9). Both play;
this machine can be muted alone.

```
sound node --> this machine's default output --> its speaker or headphones (muted or not)
                     |  monitor: a copy, taken before the mute
                     v
panel_speaker (gst-launch-1.0 pulsesrc @DEFAULT_MONITOR@) --TCP 9201, raw 48 kHz 16-bit stereo--> panel_player.py on the Pi --> aplay --> its speakers
```

Nothing in the `sound` node changed: it still plays to the default output
and owns nothing else. `panel_speaker` records only while the Pi is
connected, so with no Pi this machine records nothing.

### Switching it on

On the station host, in `~/.config/arm_station/panel.toml`, beside what is
there:

```toml
ssh_user = "pi"     # the station starts the Pi's half itself; needs this machine's SSH key on the Pi

[speaker]
port = 9201         # optional
device = ""         # optional: an output from `aplay -L` on the Pi; empty is its default
```

`ssh_user` is the panel's own setting (D-048): it also has `panel_driver`
start `panel_sender.py` when the panel does not answer. Without it, start
the Pi's half by hand:

```bash
ssh pi@192.168.0.73 'python3 -u - --port 9201' < scripts/panel_player.py
```

Then close the station and open it again. `scripts/run_station.sh --check`
says `panel speakers  : [speaker] in ...` (checked 2026-11-05, with a
scratch `panel.toml`); without the table it says `none`, and
`panel_speaker` is not started.

To hear only the panel: mute this machine's output, from the desktop's
sound menu or `wpctl set-mute @DEFAULT_AUDIO_SINK@ 1`.

### What the logs say

`/tmp/arm_station_panel_speaker.log`: connected, or not reachable (said
once until it changes), and every 60 s `sent 59.9 s of sound in 60.0 s`.
`/tmp/arm_station_panel_speaker_pi.log`, where the station started the Pi's
half: a status line from the Pi every 10 s:

```
STATUS client 127.0.0.1, 192 kB/s, queue 120 ms (90-100), 0 left out, 0 doubled, 0 cut, 0 gaps, 0 underruns, player playing
```

- **left out / doubled**: one sample (1/48000 s) each, the correction for
  the two clocks (below). Steady counts are normal.
- **cut**: more than 1 s was waiting (the network stalled, then caught up),
  and the queue was cut back to 120 ms. A jump in the sound.
- **gaps**: the sound stopped coming and the queue ran dry; it fills again
  before playing.
- **underruns**: aplay's own report of running out. A click or a gap heard.

### Two clocks

This machine's sound card sets the pace the sound is recorded at, and the
speaker's the pace it is played at. No two crystals agree exactly, so
`panel_player.py` holds about 120 ms waiting: over 180 ms, one sample is
left out of each 20 ms played; under 60 ms, one is played twice. That is up
to 50 a second, so it keeps up with clocks up to about 1000 parts per
million apart (50 / 48,000, arithmetic). How far apart these two run is
not measured.

### Measured, 2026-11-05 (the OptiPlex only)

- **The copy is taken before the mute.** The station's music playing, its
  output at `vol: 0.79 MUTED` as it was found, 3 s recorded
  from the monitor with `pw-record` (`stream.capture.sink=true`): RMS 3623,
  peak 14483 of 32767. Whether it is taken before the **volume** too was
  not measured: that needed the operator's volume changed. So whether the
  panel's planned volume pot (`control-panel.md` s3, Pot 1, which sets this
  machine's output) reaches the panel's speakers is not known.
- **The capture command**, `speaker.capture_command()`, read as it came:
  first bytes 0.09 s after starting, 4.92 s of sound in 5.00 s.
- **A 65 s rehearsal**, everything but the Pi: the real capture, the real
  `stream()`, `panel_player.py` on this machine, and a stand-in for aplay
  that reads at 192,000 bytes a second by the system clock.
  `sent 59.9 s of sound in 60.0 s`; six status lines, the last five
  `192 kB/s, queue 120 ms (90-100), 0 left out, 0 doubled, 0 cut, 0 gaps`.
  Zero corrections in a minute does not say the clocks agree: clocks under
  1000 ppm apart move the queue less than its 60 ms margin in 60 s.
  `panel_player.py` used 0.61 s of CPU in those 65 s, on this x86: it says
  nothing about the Pi 1.
- **Tests**, `test_panel_speaker.py`. Negative controls, each on a copy of
  `panel_player.py`, the unbroken copy run first: no clock correction
  (both drift tests failed), no refilling after a gap (the run-dry test
  failed), and taking part of a frame. The last passed every test at
  first; the split-frame test now ends its sound on half a frame, a client
  gone mid-frame, and catches it.

### Not known until it runs on the Pi

- **What plays the sound there.** Raspberry Pi OS 11 with the desktop;
  whether PulseAudio runs and owns the USB speakers was not checked.
  `aplay -L` on the Pi lists the outputs. A `device` that names the card
  directly (`plughw:...`) can fail as busy if PulseAudio holds it: then
  leave `device` empty.
- **The Pi 1's one core,** shared with `panel_sender.py`. Its own status
  line gives scans a second: compare with `panel_player.py` running and
  not, and read `panel_player.py`'s underruns and gaps.
- **The delay** from this machine's speaker to the panel's: 120 ms waiting,
  aplay's 100 ms, plus the capture and the network. ESTIMATED a quarter of
  a second or more; not measured. LISTEN turns back from STOP when this
  machine's copy ends, so the panel goes on speaking for that long.

### Bring-up on the Pi, step by step (not done yet)

For the day the Pi is on the network with the speakers plugged in. Each
step needs only the ones before it: stop at the first that fails. Someone
at the panel listens, told when each sound should start. Nothing is
installed on the Pi; Ctrl-C, or closing the station, ends it.

1. **Reach the Pi:** `ssh pi@192.168.0.73 true`. `No route to host` means
   it is off, or DHCP gave it another address (no reservation yet,
   `control-panel.md` s9).
2. **Look, changing nothing:**

   ```bash
   ssh pi@192.168.0.73 'aplay -l; aplay -L | head -40; ps -C pulseaudio,pipewire -o pid,comm,user; vcgencmd get_throttled; cat /proc/loadavg'
   ```

   `aplay -l` should list the speakers as a card. If `pulseaudio` runs,
   try `device` empty first: on a desktop with PulseAudio, aplay's default
   normally goes through it (not checked on this Pi). In `get_throttled`,
   `0x10000` set means the supply sagged since boot; whether a Pi 1 B+
   reports that there was not checked, and its red light is the other sign.
3. **A tone from the Pi alone,** no station and no network sound. One beep
   on each side; add `-D <an output from step 2>` to try another:

   ```bash
   ssh pi@192.168.0.73 'speaker-test -t sine -f 440 -c 2 -l 1'
   ```

   (`speaker-test` is in alsa-utils, aplay's package.) Silence here is the
   Pi's sound setup or the speakers' power, not D-060's code.
4. **The Pi's half by hand,** in a terminal left open. It says
   `panel_player: port 9201, queue 120 ms, player aplay ...`:

   ```bash
   ssh pi@192.168.0.73 'python3 -u - --port 9201' < ~/arm_ws/scripts/panel_player.py
   ```

5. **The station's half by hand, with the station closed:** an open
   station with `[speaker]` starts its own, and the Pi takes one sender,
   the newer winning. Add `[speaker]` to `panel.toml` (without `ssh_user`
   for now), then in a second terminal outside VS Code (its snap variables
   break Python here; the runs on 2026-11-05 had them removed):

   ```bash
   source /opt/ros/jazzy/setup.bash; source ~/arm_ws/install/setup.bash
   ros2 run arm_station panel_speaker --player-script ~/arm_ws/scripts/panel_player.py
   ```

   and make a sound on the OptiPlex:
   `pw-play ~/.local/share/arm_station_voice/samples/en_US-ljspeech-high.wav`.
   It should come out of both. The first terminal says
   `client <the OptiPlex's address> connected`, then `player started`.
6. **The station starts both halves.** Stop both terminals. Put
   `ssh_user = "pi"` in `panel.toml` as well. The station's ssh never asks
   for a password, so first `ssh -o BatchMode=yes pi@192.168.0.73 true`
   must work; if it does not, this machine's key is not on the Pi
   (`ssh-copy-id` puts it there, on the teammate's Pi: ask them). Open the
   station; its logs are `/tmp/arm_station_panel_speaker.log` and
   `/tmp/arm_station_panel_speaker_pi.log`.
7. **Measure what is not known,** each a line of D-060's "What would
   overturn it":
   - **The two clocks:** ten minutes of a mission's music, then add up
     `doubled` minus `left out` over the Pi's status lines. Divided by the
     seconds and by 48,000, that is how far apart the clocks run, in parts
     per million. Steady `underruns` or `gaps` are heard as clicks.
   - **The Pi's core:** `panel_sender.py`'s STATUS scans a second
     (`/tmp/arm_station_panel_pi.log`) with `panel_player.py` running and
     not, and `ssh pi@192.168.0.73 'top -bn1 | head -15'`.
   - **The volume:** change this machine's volume while listening at the
     panel. Whether the panel's level follows says whether Pot 1 can
     reach it.
   - **The power:** `vcgencmd get_throttled` again after some minutes of
     loud music, and the Pi's red light.
   - **The delay:** by ear, LISTEN with both speakers on.
8. **Write it here**, dated, and tick the roadmap's boxes.

To switch it off, take `[speaker]` out of `panel.toml` and reopen the
station.

### Power: speakers on the Pi's USB

The user's speakers draw about 1 A (5 W at most; 5 W at 5 V is 1 A). From
the Raspberry Pi documentation, not measured on this Pi: a Pi 1 B+'s four
USB ports share 600 mA unless `max_usb_current=1` is in its
`/boot/config.txt`, which raises it to 1.2 A and wants a 2 A supply into
the Pi; and the B+'s red power light goes out or flickers when its supply
sags. A sag can restart the Pi, and the panel's controls with it. Better:
a **powered USB hub** between the Pi and the speakers, or speakers with
their own power plug. `config.txt` is the teammate's Pi: theirs to change.
If the speakers' USB plug is power only and the sound goes in through a
3.5 mm plug, the Pi's own headphone jack or a USB sound adapter plays it,
named by `device`.

### Lessons (2026-11-05)

- **A capture nobody reads stops at 64 KB.** `gst-launch-1.0 ... fdsink
  fd=1` into a pipe that was read only after a 2 s sleep gave this, which
  looks like a broken capture:

  ```
  bytes 59520 = 0.31 s; stderr: none ; exit -15
  ```

  The pipe was full and GStreamer was waiting. Read as it comes.
- **`run_station.sh` was running** (the operator's station was open), so it
  was written by rename: `station-gui-testing.md` s4, 2026-11-05, has why.

## 9. Sounds on tagged objects (D-062)

A teammate's idea, the user's rules (2026-11-06): an object with a printed
tag may carry a sound. Before a scan it should never be loud: "they will
only ever be truly loud when you click on the code, and sort of loud when
really close (so they cant all be sort of loud at the same time - the rest
are just faint)". Simulation first.

### What a student hears

- **Nothing, until a camera has seen the object's tag.** "Otherwise, the
  program has no idea where the sound starts from." Seen once, it is heard
  from then on, wherever the cameras look, until a mission opens or closes.
- **Far off: faint, muffled, under a little static.**
- **The nearest one, as the arm's tool comes near it, gets louder and
  clearer**, from 0.50 m off (0.30 until 2026-11-10), until at 0.06 m it is loud and as
  recorded, with no static. Every other one stays faint, so no two are ever
  loud together.
- **A scan plays it in full**, once, from its start, as the card comes up,
  and every other object goes quiet while a card is open. LISTEN on the
  card reads over it, the sound turned down under the voice; the music
  ducks under the sound as it does under the voice.
- **Closed, it stays quiet until it is scanned again**, when it plays in
  full once more. Another scan replacing its card counts as closing it.
- **An object whose "heard before it is scanned" box is unticked** is
  silent until scanned, and plays only on its card.
- **Options can mute them all**: "Mute the objects' sounds", behind the
  PIN, off unless ticked, and kept across restarts.
- **Left or right by where it is** (D-064): one on the arm's left plays
  more from the left speaker, one ahead or behind from both, as the arm
  faces over the table (section 10). A card's sound plays from both.
- **Seen only by a corner or the overhead camera** (the real arm, D-073):
  its sound pans by the rough place that camera gives it
  (`/objects/vicinity`, up to about half a metre out), and stays faint,
  never the nearest, until the arm camera places it. A rough place says
  which side, not how near.

### How to try it on the screen arm

Once built (with the station closed: `colcon build --packages-select
arm_interfaces arm_gazebo arm_station`), open the station from the icon and
choose **Sound Hunt** in the mission list's Simulation missions. Three
machines stand on dark ground: a gold satellite (tag 497), a silver pulsar
probe with a cyan ring (498) and a white moon rover (499). Each is a seed
object (`objects_seed/`), copied into the station's objects once, unless a
teacher's object already has its number, when that object's card and sound
answer for it. They show in OBJECTS AND TAGS like any other, to change or
delete. Listen for the three faint sounds, fly toward one, then tap its
green box in a SIMULATION tile.

**All three start faint at once in the twin.** The four corner views and
the top-down view read every one of them as soon as the scene is up
(measured 2026-11-06 with the shipped scene, the arm at zero: 13 to 30 px
across in 320 px pictures, against the 8 px the views need); the arm's own
view, at the arm's zero pose, read none. That is the rule as given:
seen by any camera is seen. To leave the finding to the arm's camera, the
sound node takes `object_cameras:='sim_wrist wrist'`.

### Giving an object a sound

OBJECTS AND TAGS (Options, PIN), the object, **Sound**: Choose a sound (any
kind a mission's song may be, up to 50 MB, checked by its first bytes as a
song is), the box "Heard before it is scanned too" (ticked unless
unticked), SAVE. Kept as `sound.<ext>` in the object's folder; Remove sound
takes it away on SAVE. The sound node reads the folder again every 5 s, so
no restart. On the real arm a printed tag is heard once any real camera's
`tag_detector` sees it; how near the arm is needs `tag_objects` to have
placed it, which only a calibrated camera can (fiducial-tags.md s2). One
seen only by a corner camera, uncalibrated since 2026-11-05, stays faint.

### Where it lives

| What | Where |
|---|---|
| The rules, the mute's file, which objects have a sound | `sound/object_sounds.py` (no ROS, no GStreamer) |
| The playing: one playbin each, filter and level, and the static | `sound/object_player.py` |
| Hearing the tags, the places, the tool; playing the mix | `sound/node.py` (`_start_objects`, `_tick_objects`) |
| The object's sound | `objects/model.py` (`sound`, `sound_near`), `objects/store.py`, `ui/objects_editor.py` |
| The card's open and closed | `ui/object_card.py` (`shown`, `closed`) |
| The mute | `ui/mission_view.py` (`objects_mute_action`), `~/.config/arm_station/object_sounds` |
| A scene thing's tag | `arm_gazebo`: `sim_scenes.py` (`tag:`), `twin_scene.py` (`SceneState.tags`), `sim_objects.py` (`tag_id`), `sim_view_objects.py` (`/cameras/<sim id>/tags`) |
| The seed objects and Sound Hunt | `objects_seed/tag_497`-`499`, `missions_seed/sound_hunt/`, `arm_gazebo/config/sim_scenes/sound_hunt.yaml` |
| The seed sounds | `scripts/make_seed_object_sounds.py`: sine waves and noise, ours to ship |

The node's log, `/tmp/arm_station_sound.log`, says each step:

```
object sounds: hearing the tags of 12 cameras
object sounds: tag 497 seen first by sim_overhead
object sounds: tag 497 scanned, its card open
object sounds: tag 497 quiet until it is scanned again
object sounds: a mission opened or closed; nothing heard yet
```

(The words of each line, from the code; 12 is what `cameras.yaml` lists in
its cameras and simulation groups on 2026-11-06, six real and six sim.)

### The levels

Every level is a gain on the file as recorded, as the music's are, and
**every one is ESTIMATED**: chosen before anyone listened, for the user to
tune by ear. Faint 0.15, near 0.9 (0.06 and 0.3 until 2026-11-10), full 1.0, full under the voice 0.25,
static 0.025, the faint ones and the static at 0.3 of themselves while a
page is read. Muffled is a 2-pole low-pass at 800 Hz; clear is 30 kHz, past
any file's Nyquist frequency, where the filter changes nothing.

**The first tuning by ear, 2026-11-10.** The operator, on the station:

```
the sound coming from objects is too faint to be heard over the backgorund music until basically right next to the object
```

At 0.06 and 0.3 against the music's 0.5, every object sound sat under the
music, the nearest included. Faint became 0.15 and near 0.9, far_m 0.50
(the box had grown to +-0.381 m that day), and the music now dips under
them: `object_sounds.music_under`, from its 0.5 down to the duck's 0.1 as
the loudest object sound playing reaches near's level. Still ESTIMATED:
chosen from the report, not yet heard.

**Superseded the same day by panning (D-064), below.** What those produced
before it, mono, **measured** 2026-11-06 on the OptiPlex with
GStreamer's `level` element over a whole loop of each seed sound, through
the player's own filter and gain, RMS dBFS:

| | faint | halfway (0.18, 4.9 kHz) | near | full |
|---|---|---|---|---|
| satellite (497) | -44.6 | -32.8 | -28.5 | -18.0 |
| pulsar probe (498) | -44.2 | -34.5 | -30.1 | -19.6 |
| moon rover (499) | -43.2 | -32.9 | -28.5 | -18.0 |

The static, the player's pink noise at 0.025: -49.8 dBFS. Against the
music (section 7): the operator's songs measured -16.2 and -15.4 dBFS as
recorded, so about -22 at 0.5 and -36 ducked (worked out, not measured). A
faint sound is then 21 to 22 dB under the music, a near one 7 to 8 under
it, and a card's 2 to 4 over the music's usual level, with the music ducked
to about -36 under it. How loud any of it is in the trailer depends on the speakers and
the desktop's volume as well: not measured.

**With panning (D-064)** every sound is mixed to mono, panned, and raised
so its two channels together keep the mono's power (section 10). Centred,
each channel then carries 3 dB under the mono figures. **Measured**
2026-11-06 through the player's own filter string, per channel, centred:

| | faint | near | full |
|---|---|---|---|
| satellite (497) | -47.6 | -31.5 | -21.0 |
| pulsar probe (498) | -47.2 | -33.1 | -22.6 |
| moon rover (499) | -46.2 | -31.5 | -21.0 |

Against the music's about -22 a channel at 0.5 (worked out, as above): a
faint sound 24 to 26 dB under it, a near one 10 to 11 under, and a card's
at about the music's usual level, with the music ducked to about -36 under
it.

The node's parameters, all with these defaults: `object_faint_volume`,
`object_near_volume`, `object_full_volume`, `object_full_under_voice`,
`object_static_volume`, `object_voice_duck`, `object_far_m`,
`object_near_m`, `object_pan_width` (0 for no panning; D-064), and
`object_cameras` (ids split by spaces; empty is every camera). `run_station.sh` starts the node with none set: to try one, add
`--ros-args -p object_faint_volume:=0.1` to its `ros2 run arm_station
sound` line.

### Not known, or not done

- **Nobody has heard it.** Every test plays into a fakesink.
- **Not run end to end in the twin.** Each piece is tested on its own: the
  views' tag sightings on the twin's own description by geometry, the rules
  and the node with stand-ins, the player on real files. Whether a
  SIMULATION tile's green box turns up where the thing is drawn, and the
  first scan's sound, are the listening test.
- **The real arm**: untried. The pieces it uses (`tag_detector`,
  `tag_objects`, tf's `tcp`) are the screen arm's, but no tag has been held
  up to a camera with a sound on it.
- **Sound from where the object is**: left and right only, since D-064
  (section 10). The user's speakers are a stereo pair (Amazon Basics
  Stereo 2.0: USB for power, a 3.5 mm plug for the sound), plugged into
  the OptiPlex on 2026-11-06, where `wpctl status` shows its default
  output as "Built-in Audio Analog Stereo", FL and FR. Whether they stay
  there or go to the panel's Pi is not decided; the copy to the Pi
  (section 8) is stereo, so the pan would carry. Front and behind cannot
  be told apart on two speakers side by side. Not heard.
- The radar and the sound finder: section 10.
- The panel's speakers (section 8), when switched on, play all of this too:
  they copy the whole output.

### Lessons (2026-11-06)

- **A muffle can be silence.** The first filter, 4 poles at 500 Hz, took
  the satellite's 990-1320 Hz beeps to -72.4 dBFS at the faint gain: 28 dB
  under the -44.3 first measured for the static meant to sit beneath it.
  The pulsar and the rover, all low notes, read -44.1 and -43.3, so a check
  on either of them would have passed. A
  teacher's bird call would have vanished the same way. Measured on all
  three, 2 poles at 800 Hz kept each within 2.2 dB of unfiltered. Measure
  a filter on every kind of sound it will get, with the real files.
- **A source has its own volume.** The static was worked out from pink
  noise measured with `audiotestsrc volume=1.0`, -16.8 dBFS, as -48.4 at
  0.025; the player leaves the source at its default, 0.8, and measured
  -49.8. Measure the chain as built.
- **The station was open**, with the screen arm's twin, while
  `SceneState` grew a field. Building `arm_interfaces` into the install
  then would have handed new processes a type the running ones did not
  have. The tests ran against a scratch overlay instead:
  `colcon build --packages-select arm_interfaces --build-base <scratch>/build
  --install-base <scratch>/install`, then `source <scratch>/install/local_setup.bash`
  after the workspace's own. `install/` was not touched. And the twin's
  scripts are symlinks, live at once, so every new line checks for the
  field first (`TAG_FIELD`, `getattr(state, 'tags', ())`). The tests'
  "older twin" cases hold that for `sim_objects` and `sim_view_objects`;
  `twin_scene`'s check was not run against the old message.

## 10. The radar and the sound finder (D-064)

The user's aside to D-062 (2026-11-06): "every object seen by the camera
becomes added to a radar like screen where blips represent each seen
object. maybe the scanned ones are labeled with their actual label while
the unscanned ones are labeled unknown", at their last-seen places; and
"another camera view that shows like sound intensity. if you are facing
directly a noisy object, the sound spike will be in the middle of this
'view' and as you rotate this view scrolls to follow the sound. as you get
closer, the intensity of the 'spike' grows somehow."

Two pictures, drawn by `object_radar` and published as cameras, as the
lidar's are: tiles in the cameras window, no new window. Both are drawn
from what the sound node hears (`/station/sound/heard`), so they show what
the speakers play, and both turn with the arm: **up on the radar, and the
middle of the finder, is the way the arm faces over the table**, the tool
point's bearing from the arm's base. The same bearing pans the sounds.

### Where to see them

- **CAMERAS side: Radar and Sound finder**, `radar` and `sound_finder` in
  `cameras.yaml`, there since 2026-11-06.
- **SIMULATION side: Radar and Sound finder again**, `sim_radar` and
  `sim_sound_finder`, the same two pictures beside the views being flown on
  the screen arm. In `cameras.yaml` since 2026-11-06, after the build that
  installed an `arm_station` allowing a drawing in the simulation group
  (`log/build_2026-11-06_22-21-25`), and not before, on purpose: the file is
  symlink-installed, so an entry is read at once by the copy-installed
  `arm_station`, and the older registry refuses the whole file for one such
  entry (the trap table's "goes live before what it needs is built" row).
  Checked on the new file before it was put in place: the installed
  registry took all 22 entries, and `registry.py` as it was before D-064
  refused it:

  ```
  sim_radar: a 'simulation' camera must be source sim, not 'render'; sim_sound_finder: a 'simulation' camera must be source sim, not 'render'
  ```

  The twin neither renders nor bridges them: `object_radar` is their one
  publisher (`test_twin.py`).
- **Live only while something says where things are**: `camera_info`,
  which a tile's liveness is judged from, goes out only while `/objects`
  arrives (the twin's `sim_objects`, or `tag_objects` on the real arm). With
  neither, the tiles read STANDBY, and a SIMULATION side with no twin still
  says it is starting the simulation. A picture is drawn only while a tile
  subscribes to it, once for both of its ids.

### Reading them

- **The radar**: the arm's base in the middle, rings every 10 cm, the
  enclosure's walls (read from `enclosure.yaml` at start: 0.381 m each way
  since 2026-11-10, 0.30 before), the tool point as a blue cross, and
  a blip for every object seen since the mission began or the tile's RESET
  (2026-11-10: it forgets them all, as a mission does, and anything a
  camera still sees comes straight back), at its last-seen
  place: **green with its name once scanned, amber "Unknown" before**, pale
  gold while its card is open, with rings going out from it while its
  sound plays, wider the louder. **Since 2026-11-10, grey with "(last
  seen)" after its label once no camera has seen its tag for a second**
  (`HeardObject.in_view`, `object_sounds.IN_VIEW_S`), at the place it was
  last seen; the operator asked for one look for seen now and another for
  seen before. One seen but never placed (a corner camera,
  uncalibrated) is listed along the bottom. The sweep is for the look of a
  radar: nothing is measured by it. **Its distances are from the arm's
  base; a card's are from the camera's lens.** On 2026-11-10 a tag the
  operator's card put 10 cm off showed past 30 cm on the radar, and
  `tag_objects`' log had it 0.28 m from the base. It reaches 2 cm past the farthest wall; anything
  farther is drawn hollow at the edge, in its direction, with its real
  distance by its name. Before that day it was drawn off the picture: a
  tag `tag_objects` placed 0.65 m out was simply missing.
- **The sound finder**: every direction round the arm, ahead in the
  middle, its left to the left, behind at both ends. Each sound playing is
  a spike at its object's direction: taller the louder, in decibels (faint
  about three fifths of the way up, near nearly all the way, a card all the
  way, with the levels of 2026-11-10),
  wide while muffled and narrow once clear, labelled "?" until scanned;
  the line hisses with the static. Turn the arm and the spikes slide.

### Left and right

The pan is -0.8 x sin(the object's bearing from the arm's facing): all the
way left would be -1, and 0.8 keeps every sound in both speakers
(`object_pan_width`, ESTIMATED). GStreamer's `audiopanorama`
(psychoacoustic) splits a mono sound (1 - p) / 2 left and (1 + p) / 2 right,
**measured** 2026-11-06 with a 440 Hz sine at -4.9 dBFS:

```
panorama -1.0: L -4.9, R silent    -0.5: L -7.4, R -17.0    0: L -11.0, R -11.0
```

So a centred sound would be 3 dB quieter than one at a side; the level is
raised by sqrt(2 / (1 + p^2)) to keep the power, and never above the mono's
peak. **Measured** through the player's own chain, the rover near: -28.5 /
-47.6 dBFS at -0.8, -31.5 / -31.5 centred, -47.6 / -28.5 at +0.8, -28.5
together each time. A stereo file is mixed to mono first, so it pans as a
mono one does.

### Where it lives

| What | Where |
|---|---|
| The pictures, from numbers | `radar/draw.py` (no ROS) |
| The node, four cameras, live while `/objects` arrives | `radar/node.py`, `ros2 run arm_station object_radar`, log `/tmp/arm_station_object_radar.log` |
| What it draws from | `/station/sound/heard`, `arm_interfaces/HeardObjects`, five a second from `sound` |
| The pan | `sound/object_sounds.py` (`heading`, `pan_for`, `pan_gain`), `sound/object_player.py` |
| Started, and taken down | `run_station.sh` (only where installed), `lib_sim_procs.sh` |
| The cameras | `cameras.yaml`: `radar`, `sound_finder`, `sim_radar`, `sim_sound_finder`; the registry lets a drawing stand in the simulation group; the sound node hears only lenses (`heard_cameras` in `sound/node.py`) |

### Not known, or not done

- **Not seen on the station's screen.** The pictures were drawn offscreen
  and looked at as PNGs (the Sound Hunt layout, a card open, nothing seen,
  muted); the tiles have not shown them.
- **Not run against a live sound node**: the tests drive each node's
  callbacks with stand-in messages.

### Lessons (2026-11-06)

- **A Node subclass must not keep anything in `self._clock`**: rclpy keeps
  its own clock there, and `create_timer` then fails:

  ```
  AttributeError: 'Clock' object has no attribute 'handle'
  ```

  `object_radar` stored its time function there; the test's stand-in clock
  showed it, and in the real node `time.monotonic` would have broken the
  timer the same way. Checked after: no other attribute either node sets
  is one a bare `Node` has.
- **A message field may not be named for a C keyword.** `float32 static`
  in `HeardObjects.msg` failed the C generator (it is `static_volume`):

  ```
  heard_objects__struct.h:42:9: error: expected identifier or ‘(’ before ‘static’
  ```

- **A stub written into a file a peer is about to commit whole goes out
  under the peer's message.** D-064's stub was appended to
  `docs/station-decisions.md` while the D-063 session's own entry was half
  written there; a minute later its commit, `bba246e`, took the whole file.
  The stub's own commit, staged from HEAD, stopped on its check that HEAD
  had not moved. Nothing was lost; the claim stands in `bba246e`. CLAUDE.md's
  trap table has the row (`git commit --only <path>` carries a peer's
  edits).
- **Letting a group hold a new kind of camera reaches every reader that
  took the group for one kind.** D-064 let a drawing stand in the
  simulation group, and the registry's own tests passed. Three other
  readers took `group: simulation` to mean Gazebo's lenses. `test_twin.py`
  would have wanted a sensor and a bridge for each drawing: HEAD's copy of
  it, run in a scratch copy against the new `cameras.yaml`, failed two
  tests,

  ```
  AssertionError: the twin cannot show {'sim_sound_finder', 'sim_radar'}
  ```

  `test_camera_registry.py` listed the simulation group as the six views,
  and the sound node subscribed to every camera's `tags` in its two groups,
  drawings included, as it had to `radar`'s and `sound_finder`'s since
  `ef5c843` (harmless: nothing publishes there). The twin's tests and the
  sound node were found before the entries went in, by grepping for every
  reader of `cameras.yaml`. The registry test was found by the suite: that
  grep's output for its file had been cut with `| head -12`, above the
  test's line (the trap table's `| head` row, re-hit). Now `test_twin.py`
  takes `source: sim` as its views, the registry test the six lenses and the
  two drawings apart, and `heard_cameras` leaves out every `source: render`.

## 11. The Volume slider (2026-11-11)

> STATUS: built and tested silently 2026-11-11; nobody has heard it, and it
> is not yet seen from the icon. The computer's volume put at full as the
> station starts (2026-12-04, below): built and tested silently, not heard.

The user: "can we add a slider in the controls gui that controls volume of
the gui?" (D-033, amended the same day).

### What the operator gets

- **Volume, in CONTROLS, beside the Flashlight slider**, in light blue. It
  stays where it is left, like the flashlight's, and is never on `/joy`.
  It reads a percentage, or OFF at the far left.
- **It turns down everything the station plays, and nothing else:** the
  music (and its dip under the voice), LISTEN's voice, the objects' sounds
  and their static. Piper's voice follows at once, mid-sentence;
  espeak's from its next page.
- **100% is the station as it sounded before the slider**, and where it
  starts on a machine that has never moved it. It cannot go louder than
  that. Since 2026-12-04 the computer's own volume is put at full as the
  station starts (below), so the slider has the whole range and the
  speakers' own knob is the ceiling.
- **It is remembered**, in `~/.config/arm_station/volume`, half a second
  after it stops moving, and is where it was left at the next start.
- **The panel's speakers (D-060) should follow it**: they play a copy of
  this machine's output, and the slider's gain is applied before the sound
  leaves the node. By construction; not listened to.

### Where it lives

| What | Where |
|---|---|
| The slider | `ui/volume.py` (`VolumeControl`), placed by `ui/control_panel.py` |
| The level's rules: topic, curve, file | `sound/volume.py` |
| What the node does with it | `sound/node.py`: `_on_volume`, `_level_music`, `_voice_share` |
| The topic | `/station/sound/volume`, `std_msgs/Float32`, 0 to 1, latched, from the GUI |
| The kept level | `~/.config/arm_station/volume`, one number, written by rename |
| Tests | `test/test_volume.py` |

**The slider's position is not its gain: the gain is the position cubed**,
the curve of the desktop's own volume. Read on this OptiPlex 2026-11-11,
nothing changed: `wpctl get-volume @DEFAULT_AUDIO_SINK@` said
`Volume: 0.23 [MUTED]`, and `pw-dump` gave the same sink
`channelVolumes [0.012425, 0.012425]`, which is 0.2316 cubed. So half way
is -18 dB, a quarter -36 dB. A straight line would put half way at -6 dB
and leave most of the slider loud. How each setting sounds: not listened
to.

The node logs `volume: 40% (gain 0.064)` as it starts and once the slider
has been still for a second, in `/tmp/arm_station_sound.log`.

### By ear (not done yet)

1. Rebuild and restart the station, open a mission with a song, and press
   LISTEN. Drag Volume left: the music and the voice both get quieter,
   the voice still above the music.
2. At OFF, nothing from the station; the desktop's own sounds still play.
3. Close and reopen the station: the slider is where it was left.
4. With the panel's speakers on (section 8), the same on them.

**Found 2026-11-11: this machine's output was at 23% and MUTED** (the
reading above; it was 0.79 and muted on 2026-11-05, section 8). With it
muted the slider at 100% plays nothing here, while the panel's copy, taken
before the mute, still plays.

### Evidence, 2026-11-11

```bash
# snap env stripped, ROS isolated on domain 211, from src/arm_station
python3 -m pytest -q test/   # 2834 passed
```

`test_volume.py` holds 45 of them. Seven breaks in a scratch copy of the
package (the unbroken copy first, 45 passed, and again after), each caught:
the music not under the volume (2 failed), the objects and the static not
under it (1), the node not reading the kept level as it starts (1), the
espeak fallback opened at full (1), a straight-line curve (8), the station
setting the kept level after it connects the save (1), and every step of a
drag kept rather than the last (2).

A picture of CONTROLS at 1260x350 in the station's theme, rendered
offscreen (`QWidget.grab`), showed the two sliders side by side under the
sticks, no scroll bar. Not yet seen on the station's screen.

### Not known

- How loud each setting sounds, to anyone.
- Whether the panel's speakers follow it (by construction they should).
- espeak's loudness at each step: speech-dispatcher's -100 to 100 is
  taken as a straight line, as the node already took it.

### Lessons (2026-11-11)

- **CONTROLS at the station's size has no spare row.** The slider first
  went under the flashlight's, and `test_control_panel.py`'s
  `test_at_the_stations_size_nothing_needs_scrolling_to` failed in all
  four modes. Measured offscreen in the station's theme, as built: the
  row of two needs 635 px, 775 with the flashlight's "on the screen only",
  in a left zone 876 wide, so one row fits. (First written from a sum,
  637 and 777, against 862, the left zone's width while the stacked
  layout's scroll bar showed; re-measured before the commit.) Anything
  else added under the sticks needs the same check.
- **Three count gates fired, all on the expectation, and nothing was
  written any time.** `self._master` counted 17 for 7, inside
  `self._master_level` and `self._master_moved` (a name inside a longer
  name, CLAUDE.md's rename section); counted with
  `re.findall(r'self\._master(?!\w)', t)`, 7. `self.sliders_row`
  expected 5 where the edit wrote 6, and `/station/sound/volume` 3 in the
  contracts where the new text names it twice: plain miscounts.

### The computer's volume at full (2026-12-04)

The user: "theres like a wierd issue with the souund. like, its reading
the soundslider, but it does not well map to actual speaker volume", and
then: "computer vulume and panel volume control are separeate. can you make
computer volume default to max that way panel control gets full range".

**What was read first**, with the station open on the real arm:

- The node had every level the slider sent, each with its gain:
  `volume: 50% (gain 0.128)` at 17:17:51, `69% (gain 0.330)` at 17:18:16,
  `100%` at 17:18:38, `0%` at 17:19:51 (`/tmp/arm_station_sound.log`).
- `wpctl get-volume @DEFAULT_AUDIO_SINK@` said `Volume: 0.13`. The
  computer's volume comes after the slider, and wpctl's scale is cubed
  too: 0.13 is a gain of 0.0022, -53 dB, so the station at 100% was
  already 53 dB under the output's full, and the slider's lower part lower
  still. Worked out, not measured at the speaker; how it sounded is the
  user's report.
- At the next read, `Volume: 1.00`. WirePlumber had saved the headphone
  output at 1.0 at 17:23:56 (`~/.local/state/wireplumber/default-routes`),
  before this change existed: set at the desktop.

**What it does now.** As the sound node starts (its `main()`, so once each
station start), it puts the default output at its `desktop_volume`
parameter, 1.0, and unmutes it, with `wpctl`, and logs one line:
`desktop volume: 0.13 -> 1.00` (`0.13 muted -> 1.00` if it was muted), or
why it left it alone (no wpctl, no sound server), or what it reads if the
change did not take. Below 0 leaves the computer's volume alone. Turned
down at the desktop while the station runs, it stays down until the next
start. The slider is unchanged: a gain inside the station's own sound,
cubed.

**The speakers' own knob is now the ceiling**: the slider at 100% is the
output at its full. Set the knob so that 100% is the loudest anyone should
hear.

**The panel's speakers (section 8)**: whether their copy is taken before
this machine's volume is still not measured. If after, they get louder by
the same step.

| What | Where |
|---|---|
| The call | `sound/volume.py`: `set_desktop_volume`, `read_desktop_volume` |
| Who calls it | `sound/node.py`: `main()`, through `SoundNode.take_desktop_volume`; never a node the tests build |
| Tests | `test/test_volume.py`, "the computer's own volume": `wpctl` faked, so no test moves this machine's |

### Lessons (2026-12-04)

- **A default argument holds the function from before any patch.** The
  test that no node the tests build touches the computer's volume first
  patched `subprocess.run`, and could not fail: `set_desktop_volume`'s
  `run=subprocess.run` was bound at import. Caught on reading the test,
  before it ran; it watches `volume.set_desktop_volume` itself.
- **A break that puts a device call where the tests build nodes runs it
  for real.** The negative control that moved the call into the
  constructor ran the real `wpctl` from every node the other tests built,
  and set this machine to 1.00, unmuted. It was already that (WirePlumber's
  file unchanged since 17:23:56), so nothing moved. Fake the device in the
  break too, or run it where the device is nobody's.
- **A count gate fired on the expectation**, nothing written:
  `desktop_volume` expected 4 in this section's edit and there 7, inside
  `set_desktop_volume` and `read_desktop_volume` (a name inside a longer
  name, CLAUDE.md's rename section).

## 12. Muting the music (2026-11-18)

> STATUS: built and tested silently 2026-11-18; nobody has heard it, and it
> is not yet seen from the icon.

The user: "like we have a toggle in the gui that lets us mute just object sounds, can we also have a toggle that mutes just background music?" (D-033, amended the same day).

### What the operator gets

- **Options, "Mute the background music"**, the line above "Mute the
  objects' sounds" and a switch like it: off until a grown-up ticks it,
  behind the PIN, and remembered across restarts.
- **Every song goes quiet**: a mission's, its finished page's and the one
  between missions. LISTEN's voice and the objects' sounds play as before,
  and the Volume slider still turns them down. Options' "Music between
  missions: No music" is still there for quiet between missions only.
- **The song keeps going underneath.** Unticking brings it back where it
  has got to, not from its start.
- **The panel's speakers (section 8) should go quiet too**: they play a
  copy of this machine's output. By construction; not listened to.

### Where it lives

| What | Where |
|---|---|
| The tick | `ui/mission_view.py` (`music_mute_action`, `set_music_muted`) |
| The kept tick | `~/.config/arm_station/music_mute`, `muted` or `on`, written by rename; no file, or one that makes no sense, is on. `sound/library.py` (`read_music_muted`, `save_music_muted`) |
| The topic | `/station/sound/music_muted`, `std_msgs/Bool`, true is muted, latched, from the GUI at its start and on each change |
| What the node does with it | `sound/node.py`: `_on_music_muted`, `_level_music` (the music's level 0 while muted, whatever the voice or the slider ask); it reads the kept tick as it starts, as it does the volume |
| Tests | `test/test_music_mute.py` |

The node logs `music: muted in Options` or `music: unmuted`, in
`/tmp/arm_station_sound.log`.

### By ear (not done yet)

1. Rebuild `arm_station` and restart the station. Open a mission with a
   song.
2. Options, tick "Mute the background music", and give the PIN: the song
   goes quiet. Press LISTEN: the voice reads.
3. Untick it: the song comes back part way through, not from its start.
4. Tick it, close the station and open it again: no song is heard, from
   the first second, and the tick is still there.

### Evidence, 2026-11-18

```bash
# snap env stripped, ROS isolated on domain 213, from src/arm_station
python3 -m pytest -q test/   # 3195 passed, 1 skipped
```

`test_music_mute.py` held 23 of them. That run had a peer's uncommitted
`object_sounds.py` in the tree, and came before a line split in
`test_mission_view.py` and two docstring rewords in `test_music_mute.py`
for the linters; those two files were run again after, 76 passed. Six
breaks in a scratch copy of the package, the sibling packages linked
beside it (the unbroken copy first, 202 passed, and again after), each
caught: the node ignoring the mute (5 failed), starting unmuted whatever
the file says (1), stopping the song when muted (1), Options not showing
the kept tick (1), the station not sending it at its start (1), and the
bridge's publisher not latched (1). Committed as `e426948`.

### Not known

- How it sounds: nobody has heard it.
- Whether a song playing at no level costs the station host anything worth
  having back: it is decoded all the same. Not measured.

### Lessons (2026-11-18)

- **Two count gates fired, both on the expectation, and nothing was
  written either time.** `self._music_muted` expected 6 in `node.py` and
  there 5; and this section's own edit expected the mute file's path 3
  times in this doc, where it names it twice (the s1 bullet does not).
  Plain miscounts; `git diff --stat` came back without these files both
  times.
- **An Edit whose old text ended part way along a line joined two
  lines.** The old text stopped at `mv.CONTACT_STOP_OFF_TEXT: 'switch',`,
  and the rest of that line, `mv.CODE_TYPING_TEXT: 'switch',`, ran on
  after the new text to 112 characters. The tests passed throughout;
  `ament_flake8` counted against HEAD's copy (one E501 more) found it. End
  an old text at a line's end.
- **Four SoundNodes in the older tests would have read the real
  `~/.config`'s tick.** On a station whose music is muted, their
  music-level assertions would then read 0 (reasoned from the code, not
  run). They pass `music_muted=False` beside their level, as they pass a
  level so as never to read the real volume.
