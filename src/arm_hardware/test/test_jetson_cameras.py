"""jetson_cameras (D-071): the overhead and wrist cameras, relayed from the arm's Jetson."""

import pathlib
import sys
import time

from arm_hardware import jetson_cameras as jc
import cv2
import numpy as np
import pytest
import yaml

WS = pathlib.Path(__file__).resolve().parents[3]
CAMERAS_DIR = WS / 'src' / 'arm_description' / 'config' / 'cameras'
REAL_REGISTRY = CAMERAS_DIR / 'cameras.yaml'
CALIBRATION_DIR = CAMERAS_DIR / 'calibration'


def test_the_module_under_test_is_the_source_trees():
    """An installed copy would pass these tests, or fail them, for nothing."""
    assert '/src/arm_hardware/' in jc.__file__, jc.__file__


# --- JPEGs to split -----------------------------------------------------------

def real_jpeg(seed):
    """Return a real JPEG, from OpenCV, of noise (so no two are alike)."""
    pixels = np.random.default_rng(seed).integers(0, 255, (48, 64, 3), dtype=np.uint8)
    ok, encoded = cv2.imencode('.jpg', pixels)
    assert ok
    return encoded.tobytes()


def segment(marker, payload):
    return bytes([0xFF, marker]) + (len(payload) + 2).to_bytes(2, 'big') + payload


def hand_jpeg(app_payload=b'JFIF\x00', scan=b'\x12\x34', fill=b''):
    """Return a JPEG's markers by hand: SOI, an APP0, SOS and its scan, EOI."""
    return (b'\xff\xd8' + fill + segment(0xE0, app_payload)
            + segment(0xDA, b'\x01\x01\x00\x00\x3f\x00') + scan + b'\xff\xd9')


def split(*chunks):
    """Feed take_frames the chunks in turn; return every frame, what is left, and drops."""
    buf = bytearray()
    frames, dropped = [], 0
    for chunk in chunks:
        buf += chunk
        got, lost = jc.take_frames(buf)
        frames += got
        dropped += lost
    return frames, bytes(buf), dropped


# --- splitting ----------------------------------------------------------------

def test_real_jpegs_back_to_back_come_out_whole():
    pictures = [real_jpeg(seed) for seed in range(3)]
    frames, rest, dropped = split(b''.join(pictures))
    assert frames == pictures
    assert (rest, dropped) == (b'', 0)


def test_real_jpegs_cut_into_small_reads_come_out_whole():
    """The stream comes from ssh in pieces that do not respect frames."""
    pictures = [real_jpeg(seed) for seed in range(3)]
    stream = b''.join(pictures)
    assert len(stream) > 3000, len(stream)
    chunks = [stream[i:i + 1000] for i in range(0, len(stream), 1000)]
    frames, rest, dropped = split(*chunks)
    assert frames == pictures
    assert (rest, dropped) == (b'', 0)


def test_a_frame_waits_for_its_end():
    picture = real_jpeg(0)
    frames, rest, _ = split(picture[:-5])
    assert frames == [] and rest == picture[:-5]
    frames, rest, _ = split(picture[:-5], picture[-5:])
    assert frames == [picture] and rest == b''


def test_bytes_before_a_frame_are_dropped():
    picture = real_jpeg(1)
    frames, rest, dropped = split(b'\x00\x01junk\xff', picture)
    assert frames == [picture]
    assert (rest, dropped) == (b'', 0)


def test_an_end_marker_inside_an_app_segment_does_not_end_the_frame():
    picture = hand_jpeg(app_payload=b'x\xff\xd9y')
    assert picture.index(b'\xff\xd9') < len(picture) - 2  # the trap is really in it
    frames, rest, _ = split(picture)
    assert frames == [picture] and rest == b''


def test_escaped_bytes_and_restart_markers_in_the_scan_are_not_the_end():
    picture = hand_jpeg(scan=b'\x01\xff\x00\x02\xff\xd0\x03\xff\xd7')
    frames, rest, _ = split(picture)
    assert frames == [picture] and rest == b''


def test_fill_bytes_before_a_marker_are_skipped():
    picture = hand_jpeg(fill=b'\xff\xff')
    frames, _, _ = split(picture)
    assert frames == [picture]


def test_a_start_with_no_marker_after_it_is_dropped_and_the_next_frame_kept():
    """
    FF 00 is no marker; reading a length after it would walk into the next frame.

    The bytes taken for a length here skip to just past the next frame's own
    start, so a splitter that reads them carries on through that frame's
    markers to its end, and hands over the two glued together.
    """
    good = real_jpeg(2)
    broken = b'\xff\xd8\xff\x00\x00\x08' + b'\x00' * 4
    assert 4 + int.from_bytes(broken[4:6], 'big') == len(broken) + 2  # lands past good's FF D8
    assert good[2:4] == b'\xff\xe0'  # where a marker is, so the walk would go on
    frames, rest, dropped = split(broken + good)
    assert frames == [good]
    assert (rest, dropped) == (b'', 1)


def test_a_second_start_inside_a_header_drops_the_first():
    good = real_jpeg(3)
    frames, _, dropped = split(b'\xff\xd8' + good)
    assert frames == [good] and dropped == 1


def test_a_frame_cut_short_by_the_next_is_dropped_and_the_next_kept():
    """Without this, the next frame's end would end the cut one, the two glued."""
    cut = hand_jpeg(scan=b'\x11' * 50)[:-2]  # no end marker
    good = real_jpeg(4)
    frames, rest, dropped = split(cut + good)
    assert frames == [good]
    assert dropped == 1 and rest == b''


def test_a_frame_that_never_ends_is_given_up_past_the_limit(monkeypatch):
    monkeypatch.setattr(jc, 'MAX_FRAME_BYTES', 1000)
    runaway = hand_jpeg(scan=b'\x11' * 2000)[:-2]  # no end marker, and nothing after it
    frames, rest, dropped = split(runaway)
    assert frames == [] and dropped == 1
    assert len(rest) <= 2
    good = real_jpeg(5)
    frames, rest, dropped = split(runaway, good)
    assert frames == [good] and dropped == 1 and rest == b''


def test_with_no_start_in_sight_only_two_bytes_are_kept():
    """Enough for a start cut between two reads, and no more."""
    frames, rest, _ = split(b'abcdef\xff\xd8')
    assert frames == [] and rest == b'\xff\xd8'


# --- which cameras --------------------------------------------------------------

def test_the_shipped_registry_puts_the_wrist_and_the_overhead_on_the_jetson():
    cameras, problems = jc.jetson_cameras(yaml.safe_load(REAL_REGISTRY.read_text('utf-8')))
    assert problems == []
    assert cameras == [
        {'id': 'wrist', 'port_path': 'platform-70090000.xusb-usb-0:2.3.2:1.0-video-index0',
         'width': 1600, 'height': 1200},
        {'id': 'overhead', 'port_path': 'platform-70090000.xusb-usb-0:2.3.3:1.0-video-index0',
         'width': 1920, 'height': 1080},
    ]


def test_only_usb_cameras_on_the_jetson_are_taken():
    data = {'cameras': [
        {'id': 'on_pi', 'source': 'usb', 'port_path': 'p1', 'image_width': 8, 'image_height': 6},
        {'id': 'on_pi_too', 'source': 'usb', 'host': 'pi', 'port_path': 'p2'},
        {'id': 'drawn', 'source': 'render', 'host': 'jetson'},
        {'id': 'there', 'source': 'usb', 'host': 'jetson', 'port_path': 'p3',
         'image_width': 8, 'image_height': 6},
    ]}
    cameras, problems = jc.jetson_cameras(data)
    assert [c['id'] for c in cameras] == ['there']
    assert problems == []


@pytest.mark.parametrize('entry, reason', [
    ({'port_path': ''}, 'no port_path'),
    ({'image_width': None}, 'needs its own image_width and image_height'),
    ({'image_height': '6'}, 'needs its own image_width and image_height'),
    ({'image_width': True}, 'needs its own image_width and image_height'),
])
def test_a_camera_on_the_jetson_that_cannot_be_relayed_is_skipped_with_a_reason(entry, reason):
    camera = {'id': 'cam', 'source': 'usb', 'host': 'jetson', 'port_path': 'p',
              'image_width': 8, 'image_height': 6}
    camera.update(entry)
    cameras, problems = jc.jetson_cameras({'cameras': [camera]})
    assert cameras == []
    assert problems == [f'cam: {reason}']


def test_an_empty_or_missing_list_has_no_cameras():
    assert jc.jetson_cameras({}) == ([], [])
    assert jc.jetson_cameras(None) == ([], [])


# --- what runs on the Jetson ------------------------------------------------------

def test_the_remote_command_reads_the_camera_and_writes_nothing():
    command = jc.remote_command('platform-70090000.xusb-usb-0:2.3.2:1.0-video-index0',
                                1600, 1200, 30)
    assert command.startswith('GST_REGISTRY_UPDATE=no exec gst-launch-1.0 -q ')
    assert 'device=/dev/v4l/by-path/platform-70090000.xusb-usb-0:2.3.2:1.0-video-index0' \
        in command
    assert 'image/jpeg,width=1600,height=1200,framerate=30/1' in command
    assert command.endswith('! fdsink fd=1')
    # Into ssh's stdout only: no redirect to a file, no tee, no filesink.
    assert '>' not in command and 'tee' not in command and 'filesink' not in command


def test_an_absolute_port_path_is_left_as_it_is():
    assert jc.device_path('/dev/v4l/by-path/x') == '/dev/v4l/by-path/x'
    assert jc.device_path('x') == '/dev/v4l/by-path/x'


def test_a_port_path_cannot_reach_the_shell():
    command = jc.remote_command('x; rm -rf ~', 8, 6, 30)
    assert "device='/dev/v4l/by-path/x; rm -rf ~'" in command


def test_ssh_carries_the_command_as_one_argument_and_never_asks_for_a_password():
    argv = jc.ssh_argv('er', '192.168.50.2', 'REMOTE COMMAND', connect_timeout=5)
    assert argv[0] == 'ssh'
    assert argv[argv.index('BatchMode=yes') - 1] == '-o'
    assert 'ConnectTimeout=5' in argv
    assert 'ServerAliveInterval=2' in argv and 'ServerAliveCountMax=3' in argv
    assert argv[-2:] == ['er@192.168.50.2', 'REMOTE COMMAND']


@pytest.mark.parametrize('stderr, reason', [
    ('ssh: connect to host 192.168.50.2 port 22: No route to host',
     'the Jetson does not answer (is the arm on?)'),
    ('ssh: connect to host 192.168.50.2 port 22: Connection timed out',
     'the Jetson does not answer (is the arm on?)'),
    ('er@192.168.50.2: Permission denied (publickey,password).',
     'the Jetson refused the ssh key'),
    ('ERROR: from element /GstPipeline:pipeline0/GstV4l2Src:v4l2src0: Cannot identify '
     "device '/dev/v4l/by-path/x'.",
     'no camera at that port on the Jetson (unplugged, or moved?)'),
    ('ERROR: ... Device or resource busy', 'the camera is in use by something else on the Jetson'),
    ('ERROR: from element ... Failed to allocate required memory.\nBuffer pool activation failed',
     'the Jetson has no USB bandwidth left for it (docs/camera-pipeline.md s7, "What fits")'),
    ('streaming stopped, reason not-negotiated (-4)', 'the camera has no MJPEG mode at that size'),
])
def test_why_a_stream_ended_is_said_plainly(stderr, reason):
    assert jc.failure_reason(stderr, 1) == reason


def test_an_unknown_ending_says_its_exit_status_and_last_line():
    assert jc.failure_reason('first\nsomething odd\n', 3) == 'ended (exit 3): something odd'
    assert jc.failure_reason('', 0) == 'ended (exit 0)'


# --- camera_info ------------------------------------------------------------------

def test_the_wrist_gets_its_calibration_at_its_own_size():
    info, note = jc.camera_info_for('wrist', 1600, 1200, str(CALIBRATION_DIR))
    assert note == 'calibration wrist_1600x1200.yaml'
    assert (info.width, info.height) == (1600, 1200)
    assert info.header.frame_id == 'wrist_optical_frame'
    assert info.k[0] > 0 and info.k[4] > 0 and info.k[8] == 1.0
    assert len(info.d) > 0 and info.distortion_model


def test_a_size_with_no_calibration_gets_zeros():
    info, note = jc.camera_info_for('overhead', 1920, 1080, str(CALIBRATION_DIR))
    assert note == 'no calibration at 1920x1080 (K is zeros)'
    assert (info.width, info.height) == (1920, 1080)
    assert info.header.frame_id == 'overhead_optical_frame'
    assert list(info.k) == [0.0] * 9


def test_a_calibration_that_says_another_size_is_not_used(tmp_path):
    (tmp_path / 'cam_640x480.yaml').write_text(
        'image_width: 800\nimage_height: 600\ncamera_matrix: {data: [1,0,0,0,1,0,0,0,1]}\n')
    info, note = jc.camera_info_for('cam', 640, 480, str(tmp_path))
    assert note == 'cam_640x480.yaml says 800x600, not used'
    assert list(info.k) == [0.0] * 9


# --- a stream, run against a stand-in for ssh -------------------------------------

def wait_for(condition, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


def writer(pictures, stderr_line, code):
    """Return a python3 command that writes the pictures, a line to stderr, and exits."""
    script = ('import sys\n'
              f'sys.stdout.buffer.write({b"".join(pictures)!r})\n'
              'sys.stdout.buffer.flush()\n'
              f'sys.stderr.write({stderr_line!r} + "\\n")\n'
              f'sys.exit({code})\n')
    return [sys.executable, '-c', script]


def test_a_stream_hands_over_each_frame_and_says_when_it_starts_and_ends():
    pictures = [real_jpeg(seed) for seed in range(3)]
    frames, said = [], []
    stream = jc.Stream('cam', writer(pictures, 'the camera went away', 1),
                       on_frame=frames.append, say=said.append, retry_s=60.0)
    stream.start()
    try:
        assert wait_for(lambda: len(said) == 2), said
    finally:
        stream.request_stop()
        stream.join()
    assert frames == pictures
    assert said == ['streaming', 'ended (exit 1): the camera went away']
    assert stream.frames == 3 and stream.dropped == 0
    assert not stream.thread.is_alive()


def test_the_same_failure_is_said_once_however_often_it_is_retried():
    attempts = []
    said = []
    stream = jc.Stream('cam', writer([], 'ssh: connect to host h port 22: No route to host', 255),
                       on_frame=attempts.append, say=said.append,
                       retry_s=0.01, retry_max_s=0.02)
    stream.start()
    try:
        # Each try is a new python3; several go by in a second.
        assert wait_for(lambda: stream.proc is not None and stream.started_at is not None)
        first = stream.proc
        assert wait_for(lambda: stream.proc is not first, timeout=10.0)
    finally:
        stream.request_stop()
        stream.join()
    assert said == ['the Jetson does not answer (is the arm on?)']


def test_a_stream_that_sends_nothing_is_called_stalled_and_can_be_ended():
    stream = jc.Stream('cam', [sys.executable, '-c', 'import time; time.sleep(60)'],
                       on_frame=lambda frame: None, say=lambda text: None, retry_s=60.0)
    stream.start()
    try:
        assert wait_for(lambda: stream.proc is not None and stream.proc.poll() is None)
        now = time.monotonic()
        assert not stream.stalled(now, 10.0)
        assert stream.stalled(now + 11.0, 10.0)
        proc = stream.proc
        stream.end_process()
        assert proc.poll() is not None
    finally:
        stream.request_stop()
        stream.join()
    assert not stream.thread.is_alive()


def test_stopping_ends_a_command_that_is_still_running():
    stream = jc.Stream('cam', [sys.executable, '-c', 'import time; time.sleep(60)'],
                       on_frame=lambda frame: None, say=lambda text: None, retry_s=60.0)
    stream.start()
    assert wait_for(lambda: stream.proc is not None and stream.proc.poll() is None)
    proc = stream.proc
    started = time.monotonic()
    stream.request_stop()
    stream.join()
    assert proc.poll() is not None
    assert not stream.thread.is_alive()
    assert time.monotonic() - started < 6.0


# --- the publish gate (frames over max_publish_hz go before DDS) -------------

class FakeClock:
    """monotonic() reads a settable value."""

    def __init__(self, now=50.0):
        """Start at `now` seconds."""
        self.now = now

    def monotonic(self):
        """Return the set time."""
        return self.now


def test_frames_over_the_cap_are_not_published():
    """
    Two frames in the same instant: the second goes.

    The station and the tag detectors throttle anyway (module docstring),
    so it would have crossed DDS to be dropped there.
    """
    clock = FakeClock()
    gate = jc.PublishGate(15.0, monotonic=clock.monotonic)
    assert gate.allow()
    assert not gate.allow()
    clock.now += (1.0 / 15.0) * 0.9
    assert not gate.allow()
    clock.now += (1.0 / 15.0) * 0.2
    assert gate.allow()
    assert gate.passed == 2


def test_a_feed_under_the_cap_keeps_every_frame():
    """A camera already slower than the cap loses nothing."""
    clock = FakeClock()
    gate = jc.PublishGate(15.0, monotonic=clock.monotonic)
    for _ in range(5):
        assert gate.allow()
        clock.now += (1.0 / 15.0) * 1.5    # a 10 fps feed
    assert gate.passed == 5


def test_a_feed_a_little_over_the_cap_is_published_at_the_cap():
    """
    The wrist's 18.2 fps under the 15 Hz cap: about 15 a second, not 9.

    The gap rule published it at 9.1 and the overhead's 29.8 at 11.4
    (this relay's own report, 2026-11-20).
    """
    for fps in (18.2, 29.8):
        clock = FakeClock()
        gate = jc.PublishGate(15.0, monotonic=clock.monotonic)
        seconds = 4.0
        for _ in range(int(seconds * fps)):
            gate.allow()
            clock.now += 1.0 / fps
        rate = gate.passed / seconds
        assert 14.25 <= rate <= 15.5, (fps, rate)


def test_after_a_stall_the_cap_is_not_made_up_with_a_burst():
    """A frame after a long gap, and one right behind it: only the first."""
    clock = FakeClock()
    gate = jc.PublishGate(15.0, monotonic=clock.monotonic)
    assert gate.allow()
    clock.now += 10.0
    assert gate.allow()
    clock.now += 0.01
    assert not gate.allow()


def test_zero_passes_every_frame_whatever_the_clock_says():
    """
    The off value passes frames in the SAME instant.

    An off a feed's spacing could never trip would test nothing, so 0 must
    not read the clock's spacing at all.
    """
    clock = FakeClock()
    gate = jc.PublishGate(0.0, monotonic=clock.monotonic)
    for _ in range(4):
        assert gate.allow()
    assert gate.passed == 4
