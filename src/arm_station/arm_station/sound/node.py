"""The sound node: plays the station's music and reads mission pages aloud.

    ros2 run arm_station sound

The GUI never touches hardware (contracts invariant 5), so it publishes what
should be heard and this node owns the sound output. D-033 in
docs/station-decisions.md has the reasoning; docs/sound.md how to test it.
Everything plays to the machine's default output: the headphone jack when
something is plugged into it, the speaker when not.

**The music topic is latched, the speech topics are not.** "This song
should be playing" is state, like the lights' scene: it stays true until
replaced, and a restarted node must pick it up again. A page to read is a
request: replayed to a restarted node, it would read a page nobody asked
for, perhaps not the one on screen.

/station/sound/state is one code from sound/state.py. The music plays below
the voice's level all the time, and drops further (ducks) while it reads.

**The voice is Piper where it is installed** (scripts/install_voice.sh),
else espeak; voice.py says how one is chosen. If Piper's helper dies, the
node reads with espeak from then on rather than going quiet.

**And the objects' sounds (D-062).** A teacher's object may carry a sound;
this hears every camera's tags (/cameras/<id>/tags), where each object is
(/objects) and where the arm's tool is (tf, `tcp` in base_link), and plays
what sound/object_sounds.py's rules say: faint once seen, the nearest
louder and clearer, in full on its card. A thing /objects has not placed
takes its place from /objects/vicinity, where a corner or the overhead
camera has put it roughly (D-070): that pans its sound, but gives it no
distance (D-073). /objects comes first. The GUI says which card is open
(/station/sound/object_card, latched), whether Options has muted them
(/station/sound/objects_muted, latched), and when a mission opens or
closes (/station/sound/objects_reset), when nothing has been heard yet.
While a card's sound plays the music ducks, as under the voice.

What it has heard goes out on /station/sound/heard (`arm_interfaces/
HeardObjects`, five a second): every object seen, where, whether scanned,
and how it sounds now, for the radar and the sound finder (D-064) to draw.

**The station's volume (2026-11-11)** is the CONTROLS panel's Volume slider,
on /station/sound/volume (latched): its gain multiplies every level here,
the music's, the voice's and the objects', and nothing else changes with
it. sound/volume.py says how a position becomes a gain. The node starts at
the level kept in ~/.config/arm_station/volume, then follows the topic.
What /station/sound/heard says an object sounds like is before the volume,
so the radar draws the same at any setting.

**The computer's own volume goes to full as the node starts** (2026-12-04),
and unmuted, so the slider has the whole of its travel to work with: its
`desktop_volume` parameter, wpctl's scale, below 0 to leave the computer's
volume alone. Done once, from main(), never by a SoundNode the tests build.

**Options can mute the music (2026-11-18)**, every song and nothing else:
/station/sound/music_muted (latched). The song keeps playing at no level,
so unmuting brings it back where it has got to rather than from its start.
The node starts muted or not as ~/.config/arm_station/music_mute says, as
it starts at the kept volume, then follows the topic.
"""

import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import (DurabilityPolicy, qos_profile_sensor_data, QoSProfile,
                       ReliabilityPolicy)
from rclpy.time import Time
from std_msgs.msg import Bool, Empty, Float32, Int32, String

from arm_interfaces.msg import SceneObjects, TagDetections
from arm_station.missions.store import data_root
from arm_station.sound import library, object_sounds, state, volume
from arm_station.sound.voice import (DEFAULT_LANGUAGE, DEFAULT_LENGTH_SCALE,
                                    DEFAULT_PIPER_VOICE, DEFAULT_RATE,
                                    DEFAULT_SENTENCE_SILENCE_S, DEFAULT_VOLUME, ESPEAK,
                                    piper_files, read_voice_choice, speechd_volume)

# Softly, as twin_scene takes the newer messages: the GUI's bridge imports
# this file's topics, and an arm_station built before arm_interfaces must
# still open the station. Without them nothing is published for the radar.
try:
    from arm_interfaces.msg import HeardObject, HeardObjects
except ImportError:
    HeardObject = HeardObjects = None

LATCHED = QoSProfile(depth=1,
                     durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)

# Requests are volatile, never latched: see the module docstring.
REQUEST = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE)

MUSIC_TOPIC = '/station/sound/music'
SAY_TOPIC = '/station/sound/say'
STOP_TOPIC = '/station/sound/stop'
STATE_TOPIC = '/station/sound/state'
# The objects' sounds (D-062). The card and the mute are state, latched;
# a reset is a request.
OBJECT_CARD_TOPIC = '/station/sound/object_card'
OBJECTS_MUTED_TOPIC = '/station/sound/objects_muted'
OBJECTS_RESET_TOPIC = '/station/sound/objects_reset'
OBJECTS_TOPIC = '/objects'
# Every thing at its best-known place, however rough: a fixed camera's
# things are here and not on /objects (arm_vision's tag_objects, D-070).
VICINITY_TOPIC = '/objects/vicinity'
HEARD_TOPIC = '/station/sound/heard'
# The CONTROLS panel's Volume slider, latched (sound/volume.py).
VOLUME_TOPIC = volume.TOPIC
# Options' "Mute the background music", latched: true is muted.
MUSIC_MUTED_TOPIC = '/station/sound/music_muted'
# Every other tick: five a second, enough for a radar's blips.
HEARD_EVERY_TICKS = 2
NO_CARD = -1
# The camera groups whose tags are heard, lenses only (heard_cameras): a
# drawing sees no tag. The lidar's group is all drawings, and the radar's
# views (D-064) are drawings in both of these.
HEARD_GROUPS = ('cameras', 'simulation')
ARM_FRAME, TOOL_FRAME = 'base_link', 'tcp'
# How often the objects' folder is read again for sounds a teacher added.
SOUNDS_REREAD_S = 5.0

# The music's level, as a share of the song as recorded: always, and while
# the voice reads. From levels measured 2026-10-13 (docs/sound.md section
# 7), median over 0.4 s while sounding: the operator's two songs at -16.2
# and -15.4 dBFS, Piper's speech at -19.3, which cannot be raised (its
# peaks are at full scale). With the music at full level, ducking it left
# a voice quieter than the music had been, and the operator heard both
# dim. At half (-6 dB) the songs sit under the voice; at a tenth (-20 dB)
# about 17 dB under it while it reads, a usual gap under narration.
# Parameters music_volume and duck_volume; test_sound.py holds the
# relation to the measurements.
MUSIC_VOLUME = 0.5
DUCK_VOLUME = 0.1

# How often the music's errors and the voice's end are looked for.
TICK_S = 0.1

# SPEAKING ends on the voice's own word, or after this long at the latest:
# speechd can lose that word (voice.py). 10 s plus 0.15 s a character is
# slower than any voice reads (ESTIMATED), so it never cuts one short.
SPEECH_LIMIT_S = 10.0
SPEECH_LIMIT_PER_CHAR_S = 0.15

# A slider dragged sends dozens of levels a second: the log says the one it
# was left at, once it has been still this long.
VOLUME_LOG_AFTER_S = 1.0


def heard_cameras(cameras) -> list:
    """The ids of the registry's `cameras` whose tags are heard: the lenses in HEARD_GROUPS."""
    from arm_station.cameras import registry
    return [c.id for c in cameras
            if c.group in HEARD_GROUPS and c.source != registry.SOURCE_RENDER]


class SoundNode(Node):

    def __init__(self, music=None, voice=None, root=None, objects=None,
                 cameras=None, arm=None, level=None, music_muted=None):
        """`music`, `voice` and `objects` replace the real players and voice;
        the tests' record instead of making a sound. `root` is the data
        folder; `cameras`, camera ids whose tags are heard (the camera list's
        when None); `arm`, a function giving the tool's (x, y, z) or None
        (tf when None); `level`, the Volume slider's level to start at (the
        one kept in ~/.config/arm_station/volume when None); `music_muted`,
        whether the music starts muted (~/.config/arm_station/music_mute's
        word when None)."""
        super().__init__('sound')
        self._music_muted = (library.read_music_muted() if music_muted is None
                             else bool(music_muted))
        self._master_level = volume.clamp(volume.read_level() if level is None else level)
        self._master = volume.gain(self._master_level)
        self._master_moved = None       # when the slider last moved, for the log
        # Which voice: '' means ~/.config/arm_station/voice, else the default.
        self._voice_name = str(self.declare_parameter('voice', '').value)
        self._language = self.declare_parameter('speech_language', DEFAULT_LANGUAGE).value
        self._rate = int(self.declare_parameter('speech_rate', DEFAULT_RATE).value)
        self._volume = int(self.declare_parameter('speech_volume', DEFAULT_VOLUME).value)
        self._length_scale = float(
            self.declare_parameter('piper_length_scale', DEFAULT_LENGTH_SCALE).value)
        self._sentence_silence = float(
            self.declare_parameter('piper_sentence_silence', DEFAULT_SENTENCE_SILENCE_S).value)
        self._level = float(self.declare_parameter('music_volume', MUSIC_VOLUME).value)
        self._duck = float(self.declare_parameter('duck_volume', DUCK_VOLUME).value)
        self.declare_parameter('desktop_volume', volume.DESKTOP_VOLUME)
        self._root = root or data_root()
        self._pub = self.create_publisher(String, STATE_TOPIC, LATCHED)
        self._state = None
        self._deadline = None

        self._music = music if music is not None else self._open_music()
        self._loudest = 0.0     # the loudest object sound playing, for the music's dip
        if self._music is not None:
            self._music.set_volume(
                0.0 if self._music_muted else round(self._level * self._master, 4))
        self._voice = voice if voice is not None else self._open_voice()
        self._report(state.READY if self._voice is not None else state.NO_VOICE)

        self.create_subscription(String, MUSIC_TOPIC, self._on_music, LATCHED)
        self.create_subscription(String, SAY_TOPIC, self._on_say, REQUEST)
        self.create_subscription(Empty, STOP_TOPIC, self._on_stop, REQUEST)
        self.create_subscription(Float32, VOLUME_TOPIC, self._on_volume, LATCHED)
        self.create_subscription(Bool, MUSIC_MUTED_TOPIC, self._on_music_muted, LATCHED)
        self.get_logger().info(f'volume: {self._volume_text()}')
        if self._music_muted:
            self.get_logger().info('music: muted in Options')
        self._start_objects(objects, cameras, arm)
        self.create_timer(TICK_S, self._tick)

    # --- the objects' sounds (D-062) -----------------------------------------

    def _start_objects(self, objects, cameras, arm) -> None:
        def number(name, default):
            return float(self.declare_parameter(name, default).value)
        self._rules = object_sounds.ObjectSoundRules(
            faint=number('object_faint_volume', object_sounds.FAINT_VOLUME),
            near=number('object_near_volume', object_sounds.NEAR_VOLUME),
            full=number('object_full_volume', object_sounds.FULL_VOLUME),
            full_under_voice=number('object_full_under_voice',
                                    object_sounds.FULL_UNDER_VOICE),
            static=number('object_static_volume', object_sounds.STATIC_VOLUME),
            voice_duck=number('object_voice_duck', object_sounds.VOICE_DUCK),
            far_m=number('object_far_m', object_sounds.FAR_M),
            near_m=number('object_near_m', object_sounds.NEAR_M),
            pan_width=number('object_pan_width', object_sounds.PAN_WIDTH))
        # Volatile: a radar started later has the next one within 0.2 s.
        self._heard_pub = (self.create_publisher(HeardObjects, HEARD_TOPIC, QoSProfile(depth=1))
                           if HeardObjects is not None else None)
        self._ticks = 0
        self._objects = objects if objects is not None else self._open_objects()
        self._sounds = {}
        self._sounds_read = None
        self._positions = {}
        self._on_objects_now = set()    # the tags on the last /objects
        self._rough = set()             # the tags placed by /objects/vicinity alone
        self._object_problems = set()
        self._arm = arm if arm is not None else self._open_tf()
        if cameras is None:
            cameras = self._camera_ids()
        for camera in cameras:
            self.create_subscription(
                TagDetections, f'/cameras/{camera}/tags',
                lambda msg, cid=camera: self._on_tags(cid, msg), qos_profile_sensor_data)
        self.create_subscription(SceneObjects, OBJECTS_TOPIC, self._on_objects,
                                 QoSProfile(depth=1))
        self.create_subscription(SceneObjects, VICINITY_TOPIC, self._on_vicinity,
                                 QoSProfile(depth=1))
        self.create_subscription(Int32, OBJECT_CARD_TOPIC, self._on_card, LATCHED)
        self.create_subscription(Bool, OBJECTS_MUTED_TOPIC, self._on_muted, LATCHED)
        self.create_subscription(Empty, OBJECTS_RESET_TOPIC, self._on_reset, REQUEST)
        self.get_logger().info(
            f'object sounds: hearing the tags of {len(cameras)} cameras'
            + ('' if self._objects is not None else ', but nothing can play them'))

    def _open_objects(self):
        try:
            from arm_station.sound.object_player import ObjectSoundPlayer
            return ObjectSoundPlayer()
        except (ImportError, ValueError, RuntimeError) as error:
            self.get_logger().warning(f'no object sounds: GStreamer could not start ({error})')
            return None

    def _open_tf(self):
        from tf2_ros import TransformException
        from tf2_ros.buffer import Buffer
        from tf2_ros.transform_listener import TransformListener
        buffer = Buffer()
        self._tf_listener = TransformListener(buffer, self)

        def tool():
            try:
                t = buffer.lookup_transform(ARM_FRAME, TOOL_FRAME, Time())
            except TransformException:
                return None
            p = t.transform.translation
            return (p.x, p.y, p.z)
        return tool

    def _camera_ids(self) -> list:
        """Whose tags are heard: `object_cameras`, ids split by spaces, or every lens.

        Every camera with a lens by default, the user's rule: seen is seen. In the twin
        the corner and top-down views read every thing of a scene at once
        (sim_view_objects), so all start faint together; `sim_wrist wrist`
        would leave them to the arm's own camera to find.
        """
        chosen = str(self.declare_parameter('object_cameras', '').value).split()
        if chosen:
            return chosen
        from arm_station.cameras import registry
        try:
            return heard_cameras(registry.load())
        except registry.RegistryError as error:
            self.get_logger().warning(f'object sounds: no camera list ({error})')
            return []

    def _on_tags(self, camera, msg) -> None:
        for tag in self._rules.saw([int(d.id) for d in msg.tags], time.monotonic()):
            self.get_logger().info(f'object sounds: tag {tag} seen first by {camera}')

    def _on_objects(self, msg) -> None:
        self._on_objects_now = set()
        for o in msg.objects:
            if o.tag_id >= 0:
                tag, p = int(o.tag_id), o.pose.position
                self._positions[tag] = (p.x, p.y, p.z)
                self._on_objects_now.add(tag)
                self._rough.discard(tag)

    def _on_vicinity(self, msg) -> None:
        """A rough place for what the last /objects did not have (D-073)."""
        for o in msg.objects:
            tag = int(o.tag_id)
            if tag >= 0 and tag not in self._on_objects_now:
                p = o.pose.position
                self._positions[tag] = (p.x, p.y, p.z)
                self._rough.add(tag)

    def _on_card(self, msg) -> None:
        tag = int(msg.data)
        if tag == NO_CARD:
            if self._rules.card is not None:
                self.get_logger().info(f'object sounds: tag {self._rules.card} quiet '
                                       'until it is scanned again')
            self._rules.close_card()
        else:
            self._rules.show_card(tag)
            self.get_logger().info(f'object sounds: tag {tag} scanned, its card open')

    def _on_muted(self, msg) -> None:
        self._rules.muted = bool(msg.data)
        self.get_logger().info('object sounds: ' + ('muted' if msg.data else 'on'))

    def _on_reset(self, _msg) -> None:
        self._rules.forget()
        self._positions.clear()
        self._on_objects_now.clear()
        self._rough.clear()
        self.get_logger().info('object sounds: a mission opened or closed; nothing heard yet')

    def _tick_objects(self) -> None:
        now = time.monotonic()
        if self._sounds_read is None or now - self._sounds_read > SOUNDS_REREAD_S:
            self._sounds = object_sounds.read_sounds(self._root)
            self._sounds_read = now
        arm = self._arm()
        mix = self._rules.mix(self._sounds, self._positions, arm,
                              speaking=self._state == state.SPEAKING, rough=self._rough)
        self._loudest = max((level.volume for level in mix.sounds.values()), default=0.0)
        self._ticks += 1
        if self._heard_pub is not None and self._ticks % HEARD_EVERY_TICKS == 0:
            self._heard_pub.publish(self._heard(mix, arm))
        if self._objects is None:
            return
        problems = self._objects.apply(mix, self._sounds, self._master) + self._objects.poll()
        for problem in problems:
            if problem not in self._object_problems:
                self._object_problems.add(problem)
                self.get_logger().warning(f'object sounds: {problem}')
        self._level_music()

    def _heard(self, mix, arm) -> HeardObjects:
        now = time.monotonic()
        msg = HeardObjects()
        msg.header.frame_id = ARM_FRAME
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.static_volume = float(mix.static)
        msg.muted = bool(self._rules.muted)
        msg.card = int(self._rules.card) if self._rules.card is not None else NO_CARD
        msg.facing_known = self._rules.facing is not None
        msg.facing = float(self._rules.facing or 0.0)
        msg.tool_known = arm is not None
        if arm is not None:
            msg.tool.x, msg.tool.y, msg.tool.z = (float(v) for v in arm)
        for heard in self._rules.heard(self._sounds, self._positions, mix):
            item = HeardObject(tag=int(heard.tag), placed=heard.position is not None,
                               scanned=bool(heard.scanned), has_sound=bool(heard.has_sound),
                               volume=float(heard.volume), clarity=float(heard.clarity),
                               pan=float(heard.pan),
                               in_view=self._rules.in_view(heard.tag, now))
            if heard.position is not None:
                item.position.x, item.position.y, item.position.z = (
                    float(v) for v in heard.position)
            msg.objects.append(item)
        return msg

    def _level_music(self) -> None:
        """The music under the voice and under a card's sound; else its own level."""
        if self._music is None:
            return
        card = self._objects is not None and self._objects.card_sounding
        if self._state == state.SPEAKING or card:
            wanted = self._duck
        else:
            # Under a near object's sound too, by how loud it plays (2026-11-10).
            wanted = round(object_sounds.music_under(
                self._level, self._duck, self._loudest, self._rules.near), 3)
        # The station's volume on top (sound/volume.py), and Options' mute.
        wanted = 0.0 if self._music_muted else round(wanted * self._master, 4)
        if wanted != self._music.volume:
            self._music.set_volume(wanted)

    def _open_music(self):
        try:
            from arm_station.sound.music import MusicPlayer
            return MusicPlayer()
        except (ImportError, ValueError, RuntimeError) as error:
            self.get_logger().warning(f'no music: GStreamer could not start ({error})')
            return None

    def _open_voice(self):
        """Piper if it is chosen (or nothing is) and installed; else espeak."""
        chosen = self._voice_name or read_voice_choice()
        name = chosen or DEFAULT_PIPER_VOICE
        if name == ESPEAK:
            return self._open_system_voice()
        files = piper_files(name)
        if files is None:
            say = self.get_logger().warning if chosen else self.get_logger().info
            say(f'voice {name} is not installed (scripts/install_voice.sh); using espeak')
            return self._open_system_voice()
        try:
            from arm_station.sound.voice import PiperVoice
            voice = PiperVoice(*files, length_scale=self._length_scale,
                               sentence_silence_s=self._sentence_silence,
                               volume=self._voice_share())
        except Exception as error:                    # noqa: BLE001 - espeak is the fallback
            self.get_logger().warning(f'voice {name} could not start ({error}); using espeak')
            return self._open_system_voice()
        self.get_logger().info(
            f'voice: Piper {name}, speed {self._length_scale}, '
            f'{self._sentence_silence} s between sentences, volume {self._volume}')
        return voice

    def _open_system_voice(self):
        try:
            from arm_station.sound.voice import SystemVoice
            voice = SystemVoice(language=self._language, rate=self._rate,
                                volume=speechd_volume(self._voice_share()))
        except Exception as error:                    # noqa: BLE001 - any failure means no voice
            self.get_logger().warning(f'no voice: speech-dispatcher did not answer ({error})')
            return None
        self.get_logger().info(f'voice: speech-dispatcher, {self._language}, '
                               f'rate {self._rate}, volume {self._volume}')
        return voice

    def _voice_share(self) -> float:
        """The voice's level, 0 to 1: speech_volume, under the station's volume."""
        return (self._volume + 100) / 200 * self._master

    # --- the station's volume ------------------------------------------------

    def take_desktop_volume(self, run=None) -> None:
        """Put the computer's own volume at desktop_volume, unmuted, and log it.

        Below 0 leaves it alone. `run` stands in for subprocess.run in the
        tests; main() calls this with none, once, as the station starts.
        """
        wanted = float(self.get_parameter('desktop_volume').value)
        if wanted < 0:
            line = 'desktop volume: left alone (desktop_volume below 0)'
        elif run is None:
            line = volume.set_desktop_volume(wanted)
        else:
            line = volume.set_desktop_volume(wanted, run=run)
        self.get_logger().info(line)

    def _volume_text(self) -> str:
        return f'{round(self._master_level * 100)}% (gain {self._master:.3f})'

    def _on_volume(self, msg) -> None:
        level = volume.clamp(msg.data)
        if level == self._master_level:
            return
        self._master_level, self._master = level, volume.gain(level)
        self._master_moved = time.monotonic()
        if self._voice is not None:
            self._voice.set_gain(self._voice_share())
        self._level_music()
        # The objects' sounds take it on the next tick, a tenth of a second.

    def _on_music_muted(self, msg) -> None:
        """Options muted the music, or let it play: the song carries on either way."""
        self._music_muted = bool(msg.data)
        self.get_logger().info('music: ' + ('muted in Options' if msg.data else 'unmuted'))
        self._level_music()

    # --- requests ----------------------------------------------------------

    def _on_music(self, msg) -> None:
        path = msg.data.strip()
        if self._music is None:
            return
        if not path:
            self.get_logger().info('music: none')
            self._music.play(None)
        elif not library.playable(path, self._root):
            self.get_logger().warning(f'music: refused {path}: not a song in {self._root}')
            self._music.play(None)
        else:
            if path != self._music.path:
                self.get_logger().info(f'music: {path}')
            self._music.play(path)

    def _on_say(self, msg) -> None:
        text = msg.data.strip()
        if not text or self._voice is None:
            return
        try:
            self._voice.say(text)
        except Exception as error:                    # noqa: BLE001 - a voice that fails is silence
            self.get_logger().warning(f'voice: could not speak ({error})')
            self._quiet()
            return
        self._deadline = time.monotonic() + SPEECH_LIMIT_S + SPEECH_LIMIT_PER_CHAR_S * len(text)
        self._report(state.SPEAKING)
        self._level_music()

    def _on_stop(self, _msg) -> None:
        if self._voice is not None:
            self._voice.stop()
            self._quiet()

    # --- the clock -----------------------------------------------------------

    def _tick(self) -> None:
        if (self._master_moved is not None
                and time.monotonic() - self._master_moved > VOLUME_LOG_AFTER_S):
            self._master_moved = None
            self.get_logger().info(f'volume: {self._volume_text()}')
        if self._music is not None:
            for problem in self._music.poll():
                self.get_logger().warning(f'music: {problem}')
        if self._voice is not None:
            for problem in self._voice.poll():
                self.get_logger().warning(problem)
            if self._voice.dead:
                self.get_logger().warning('voice: Piper stopped; reading with espeak from now on')
                self._voice.close()
                self._voice = self._open_system_voice()
                self._quiet()
        self._tick_objects()
        if self._state != state.SPEAKING:
            return
        if not self._voice.busy:
            self._quiet()
        elif time.monotonic() > self._deadline:
            self.get_logger().warning('voice: no word that it finished; stopping it')
            self._voice.stop()
            self._quiet()

    def _quiet(self) -> None:
        """The voice is done: music back up, buttons back to READY."""
        self._deadline = None
        self._report(state.READY if self._voice is not None else state.NO_VOICE)
        self._level_music()

    def _report(self, code: str) -> None:
        if code == self._state:
            return
        self._state = code
        self._pub.publish(String(data=code))

    def stop(self) -> None:
        if self._objects is not None:
            self._objects.close()
        if self._voice is not None:
            self._voice.close()
        if self._music is not None:
            self._music.close()


def main():
    rclpy.init()
    node = SoundNode()
    node.take_desktop_volume()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.stop()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
