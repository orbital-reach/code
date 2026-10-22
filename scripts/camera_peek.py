#!/usr/bin/env python3
"""See one camera's picture on the camera Pi's own monitor, with no station.

A FIELD TEST, NOT PART OF THE CAMERA SYSTEM. It is for carrying the Pi, a
camera, a monitor and a keyboard to the enclosure, and checking what the
lens can see from where it is mounted. It publishes no ROS topics, and it
leaves the station's own camera path (arm-cameras.service,
docs/camera-pi-runbook.md) alone, apart from stopping it if you say so.

At the Pi, log in on its own screen and run:

    ~/arm_ws/scripts/camera_peek.py                  # first camera found
    ~/arm_ws/scripts/camera_peek.py --test-pattern   # the monitor, no camera
    ~/arm_ws/scripts/camera_peek.py --check          # what it would use; safe over SSH

Keys while it runs:  s save the picture   n next camera   r next size   q quit
Saved pictures go to ~/camera_peek/, exactly as the camera sent them.

Why it is built this way (docs/camera-pi-runbook.md section 7):

- THE PI HAS NO DESKTOP. It boots to a text console (multi-user.target) on
  purpose, so there is no window to open. The picture is written straight
  into the Linux framebuffer, /dev/fb0, which needs nothing installed.
  kmssink, the usual way, is in gstreamer1.0-plugins-bad, which neither
  the OptiPlex nor the Pi has (checked 2026-10-22). If a desktop IS
  running, it opens a window instead.
- DECODING COSTS POWER, AND THIS BOARD'S SUPPLY HAS NO MARGIN. The Pi has
  hard-crashed while decoding camera JPEGs (camera-pipeline.md section 6a);
  the station never decodes on the Pi. This has to, so it decodes at most
  --fps frames a second (fewer for big sizes), and drops the rest BEFORE
  decoding them.
- 4:3 SIZES ONLY, unless asked. This sensor's 16:9 modes are crops with a
  narrower view (camera-pipeline.md section 7), so they would mislead a
  field-of-view check. The default, 640x480, is camera.launch.xml's
  default, which arm-cameras.service runs. r steps through the camera's
  other 4:3 sizes, so you can see whether they frame the same.
- THE STATION'S CAMERA SERVICE MAY HOLD THE CAMERA. It offers to stop it
  until the next boot, and says how to start it again.
"""

import argparse
import collections
import ctypes
import fcntl
import grp
import mmap
import os
import pwd
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import threading
import time
import tty
import types
from datetime import datetime
from pathlib import Path

SERVICE = 'arm-cameras.service'
DEFAULT_SIZE = (640, 480)
DEFAULT_FPS = 15
STATUS_ROWS = 2            # text rows kept under the picture for the status
MAX_PICTURE_WIDTH = 1920   # a 4K monitor would otherwise cost 4x the scaling
SAVE_DIR = Path.home() / 'camera_peek'
BY_PATH = Path('/dev/v4l/by-path')
ELEMENTS = ('v4l2src', 'videorate', 'tee', 'queue', 'multifilesink',
            'jpegdec', 'videoconvert', 'videoscale', 'fdsink')


# ---------------------------------------------------------------- cameras

class Camera:
    def __init__(self, device, label, slug, modes):
        self.device = device   # /dev/videoN, or None for the test pattern
        self.label = label     # what the status line calls it
        self.slug = slug       # what saved file names call it
        self.modes = modes     # {(w, h): [fps, ...]}, MJPEG modes only


def v4l2_ctl(device, *args):
    try:
        return subprocess.run(['v4l2-ctl', '-d', device, *args],
                              capture_output=True, text=True,
                              timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ''


def parse_mjpeg_modes(text):
    """{(w, h): [fps, ...]} for the MJPEG modes in v4l2-ctl --list-formats-ext."""
    modes, fourcc, size = {}, None, None
    for line in text.splitlines():
        m = re.match(r"\s*\[\d+\]: '(\w+)'", line)
        if m:
            fourcc, size = m.group(1), None
            continue
        if fourcc != 'MJPG':
            continue
        m = re.search(r'Size: Discrete (\d+)x(\d+)', line)
        if m:
            size = (int(m.group(1)), int(m.group(2)))
            modes.setdefault(size, [])
            continue
        m = re.search(r'\(([\d.]+) fps\)', line)
        if m and size:
            modes[size].append(float(m.group(1)))
    return modes


def camera_at(device, port=None):
    modes = parse_mjpeg_modes(v4l2_ctl(device, '--list-formats-ext'))
    if not modes:
        return None
    card = re.search(r'Card type\s*:\s*(.+)', v4l2_ctl(device, '--info'))
    name = card.group(1).strip() if card else 'camera'
    where = f'USB port {port}' if port else device
    slug = f'port-{port}' if port else Path(device).name
    return Camera(device, f'{where} ({name})', slug, modes)


def find_cameras():
    """Every USB camera that offers MJPEG, in port order.

    By port path, as cameras.yaml does: these modules all report the same
    serial number (camera-pipeline.md section 6a). Each camera also has a
    metadata node, index1, which cannot capture, so only index0 is asked.
    """
    found = []
    if BY_PATH.is_dir():
        for link in sorted(BY_PATH.glob('*-usb-*-video-index0')):
            port = re.search(r'-usb-\d+:([\d.]+):', link.name)
            found.append((os.path.realpath(link),
                          port.group(1) if port else None))
    if not found:
        nodes = sorted(Path('/dev').glob('video[0-9]*'),
                       key=lambda p: int(p.name[5:]))
        found = [(str(p), None) for p in nodes]
    cameras = [camera_at(device, port) for device, port in found]
    return [c for c in cameras if c]


def test_camera():
    return Camera(None, 'test pattern (no camera)', 'test-pattern',
                  {(640, 480): [30.0], (800, 600): [30.0],
                   (1600, 1200): [30.0]})


def area(size):
    return size[0] * size[1]


DECODE_BUDGET = 800 * 600   # a frame this big or smaller gets the full --fps


def decode_fps(size, fps):
    """Frames a second to decode and show at this size.

    Decoding is the load that has crashed this Pi, and it grows with the
    picture's area, so frames bigger than 800x600 get proportionally fewer:
    1600x1200 gets 3 of 15, and 2592x1944 and the full 3264x2448 sensor get
    1. A field-of-view check does not need more. The budget is a CHOICE, not
    a measurement of what the Pi can take.
    """
    return max(1, min(fps, fps * DECODE_BUDGET // area(size)))


def four_by_three(camera):
    return sorted((s for s in camera.modes if s[0] * 3 == s[1] * 4), key=area)


def pick_size(camera, wanted):
    if wanted in camera.modes:
        return wanted
    sizes = four_by_three(camera) or sorted(camera.modes, key=area)
    return min(sizes, key=lambda s: abs(area(s) - area(wanted)))


def next_size(camera, current):
    sizes = four_by_three(camera)
    if current not in sizes:
        sizes = sorted(sizes + [current], key=area)
    return sizes[(sizes.index(current) + 1) % len(sizes)]


# ---------------------------------------------------------------- pipeline

def source_pipeline(camera, size, test_fps=15):
    w, h = size
    if camera.device is None:
        # only as many as are shown: jpegenc runs before videorate can drop any
        return (f'videotestsrc is-live=true pattern=smpte horizontal-speed=2 '
                f'! video/x-raw,width={w},height={h},framerate={test_fps}/1 '
                f'! jpegenc')
    caps = f'image/jpeg,width={w},height={h}'
    rate = max(camera.modes.get(size, []), default=0)
    if rate and abs(rate - round(rate)) < 0.01:
        caps += f',framerate={round(rate)}/1'
    return f'v4l2src device={camera.device} do-timestamp=true ! {caps}'


def picture_pipeline(camera, size, fps, shot_dir, sink):
    """Camera -> drop to fps -> (every kept JPEG to shot_dir) + (decode -> sink).

    Frames are dropped before jpegdec, so decoding costs fps frames a second
    whatever the camera sends. The leaky queues drop rather than queue when
    the Pi falls behind, so the picture stays current. shot_dir keeps the
    last few JPEGs, undecoded, for s to save.
    """
    return (f'{source_pipeline(camera, size, fps)} '
            f'! videorate drop-only=true max-rate={fps} ! tee name=t '
            f't. ! queue leaky=downstream max-size-buffers=1 '
            f'! multifilesink location={shot_dir}/f%06d.jpg max-files=4 '
            f'sync=false async=false '
            f't. ! queue leaky=downstream max-size-buffers=1 '
            f'! jpegdec ! videoconvert ! {sink}')


def framebuffer_sink(fmt, rect):
    return (f'videoscale ! video/x-raw,format={fmt},width={rect.w},'
            f'height={rect.h},pixel-aspect-ratio=1/1 ! fdsink fd=1 sync=false')


WINDOW_SINK = 'autovideosink sync=false'


def gst_command(pipeline):
    return ['gst-launch-1.0', '-q', *shlex.split(pipeline)]


def gst_has(element):
    try:
        return subprocess.run(['gst-inspect-1.0', element],
                              capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


# ---------------------------------------------------------------- framebuffer

class _Bitfield(ctypes.Structure):
    _fields_ = [('offset', ctypes.c_uint32), ('length', ctypes.c_uint32),
                ('msb_right', ctypes.c_uint32)]


class _VarScreeninfo(ctypes.Structure):   # struct fb_var_screeninfo
    _fields_ = (
        [(n, ctypes.c_uint32) for n in (
            'xres', 'yres', 'xres_virtual', 'yres_virtual', 'xoffset',
            'yoffset', 'bits_per_pixel', 'grayscale')]
        + [(n, _Bitfield) for n in ('red', 'green', 'blue', 'transp')]
        + [(n, ctypes.c_uint32) for n in (
            'nonstd', 'activate', 'height', 'width', 'accel_flags',
            'pixclock', 'left_margin', 'right_margin', 'upper_margin',
            'lower_margin', 'hsync_len', 'vsync_len', 'sync', 'vmode',
            'rotate', 'colorspace')]
        + [('reserved', ctypes.c_uint32 * 4)])


class _FixScreeninfo(ctypes.Structure):   # struct fb_fix_screeninfo
    _fields_ = [('id', ctypes.c_char * 16), ('smem_start', ctypes.c_ulong),
                ('smem_len', ctypes.c_uint32), ('type', ctypes.c_uint32),
                ('type_aux', ctypes.c_uint32), ('visual', ctypes.c_uint32),
                ('xpanstep', ctypes.c_uint16), ('ypanstep', ctypes.c_uint16),
                ('ywrapstep', ctypes.c_uint16),
                ('line_length', ctypes.c_uint32),
                ('mmio_start', ctypes.c_ulong), ('mmio_len', ctypes.c_uint32),
                ('accel', ctypes.c_uint32), ('capabilities', ctypes.c_uint16),
                ('reserved', ctypes.c_uint16 * 2)]


FBIOGET_VSCREENINFO = 0x4600
FBIOGET_FSCREENINFO = 0x4602

# (bits per pixel, red's bit offset) -> the GStreamer format with that layout
FB_FORMATS = {(16, 11): 'RGB16', (16, 0): 'BGR16', (24, 16): 'BGR',
              (24, 0): 'RGB', (32, 16): 'BGRx', (32, 0): 'RGBx',
              (32, 8): 'xRGB', (32, 24): 'xBGR'}

Rect = collections.namedtuple('Rect', 'x y w h')


def fb_geometry(path):
    """(xres, yres, bits, line_length, gst format, xoffset, yoffset)."""
    fd = os.open(path, os.O_RDONLY)
    try:
        var, fix = _VarScreeninfo(), _FixScreeninfo()
        fcntl.ioctl(fd, FBIOGET_VSCREENINFO, var)
        fcntl.ioctl(fd, FBIOGET_FSCREENINFO, fix)
    finally:
        os.close(fd)
    fmt = FB_FORMATS.get((var.bits_per_pixel, var.red.offset))
    if fmt is None:
        raise OSError(f'{path} is {var.bits_per_pixel} bits a pixel with red '
                      f'at bit {var.red.offset}, a layout this does not know')
    return (var.xres, var.yres, var.bits_per_pixel, fix.line_length, fmt,
            var.xoffset, var.yoffset)


class FrameBuffer:
    def __init__(self, path, xres, yres, bits, line_length, fmt,
                 xoffset=0, yoffset=0):
        self.xres, self.yres, self.fmt = xres, yres, fmt
        self.bytes_pp = bits // 8
        self.line_length = line_length
        self.xoffset, self.yoffset = xoffset, yoffset
        self.fd = os.open(path, os.O_RDWR)
        try:
            self.mm = mmap.mmap(self.fd, line_length * (yoffset + yres))
        except (OSError, ValueError):
            self.mm = None    # pwrite instead: slower, but works on any fb

    @classmethod
    def open(cls, path):
        return cls(path, *fb_geometry(path))

    def _write(self, offset, data):
        if self.mm is not None:
            self.mm[offset:offset + len(data)] = data
        else:
            os.pwrite(self.fd, data, offset)

    def blit(self, frame, rect):
        row = rect.w * self.bytes_pp
        base = ((self.yoffset + rect.y) * self.line_length
                + (self.xoffset + rect.x) * self.bytes_pp)
        if row == self.line_length:
            self._write(base, frame)
        else:
            for r in range(rect.h):
                self._write(base + r * self.line_length,
                            frame[r * row:(r + 1) * row])

    def close(self):
        if self.mm is not None:
            self.mm.close()
        os.close(self.fd)


def picture_rect(fb, text_rows):
    """Where the picture goes: full width, above the status rows.

    The status is ordinary console text in the bottom STATUS_ROWS rows. The
    picture never covers them, so the two never fight over pixels.
    """
    if text_rows and text_rows > STATUS_ROWS:
        h = (text_rows - STATUS_ROWS) * (fb.yres // text_rows)
    else:
        h = fb.yres - STATUS_ROWS * 16
    w = fb.xres
    if w > MAX_PICTURE_WIDTH:
        h = h * MAX_PICTURE_WIDTH // w
        w = MAX_PICTURE_WIDTH
    w -= w % 2
    h -= h % 2
    return Rect((fb.xres - w) // 2, 0, w, h)


class Pump(threading.Thread):
    """Copies whole frames from the pipeline's stdout into the framebuffer."""

    def __init__(self, stream, fb, rect):
        super().__init__(daemon=True)
        self.stream, self.fb, self.rect = stream, fb, rect
        self.frames = 0

    def run(self):
        size = self.rect.w * self.rect.h * self.fb.bytes_pp
        view = memoryview(bytearray(size))
        while True:
            got = 0
            while got < size:
                n = self.stream.readinto(view[got:])
                if not n:
                    return
                got += n
            self.fb.blit(view, self.rect)
            self.frames += 1


# ---------------------------------------------------------------- the keyboard and text

class Screen:
    """Keys from the terminal; in console mode, the text under the picture."""

    def __init__(self, console_mode):
        self.fd = sys.stdin.fileno()
        self.is_tty = os.isatty(self.fd)
        self.saved = termios.tcgetattr(self.fd) if self.is_tty else None
        # Only the Pi's own text console shows its text in the framebuffer.
        self.vt = (console_mode and self.is_tty
                   and os.environ.get('TERM') == 'linux')
        self.eof = False
        try:
            self.cols, self.rows = os.get_terminal_size(sys.stdout.fileno())
        except OSError:
            self.cols, self.rows = 80, None

    def __enter__(self):
        if self.is_tty:
            tty.setcbreak(self.fd)
        if self.vt:
            # hide the cursor, never blank, clear
            self.write('\033[?25l\033[9;0]\033[2J')
        return self

    def __exit__(self, *exc):
        if self.saved is not None:
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.saved)
        if self.vt:
            self.write('\033[2J\033[H\033[?25h')

    def write(self, text):
        sys.stdout.write(text)
        sys.stdout.flush()

    def key(self, timeout):
        if self.eof:
            time.sleep(timeout)
            return None
        ready, _, _ = select.select([self.fd], [], [], timeout)
        if not ready:
            return None
        data = os.read(self.fd, 32)
        if not data:
            self.eof = True
            return None
        if data.startswith(b'\x1b'):     # arrow keys and the like
            return None
        return data[:1].decode(errors='ignore').lower()

    def status(self, lines):
        """Redraw the bottom rows (console), or print (anywhere else)."""
        if self.vt and self.rows:
            first = self.rows - len(lines) + 1
            self.write(''.join(f'\033[{first + i};1H\033[2K{line[:self.cols - 1]}'
                               for i, line in enumerate(lines)))
        else:
            self.write(''.join(f'{line}\n' for line in lines))

    def page(self, lines):
        """A full page of text, for when there is no picture to show."""
        if self.vt:
            self.write('\033[2J\033[H' + ''.join(f'{line}\n' for line in lines))
        else:
            self.write(''.join(f'{line}\n' for line in lines))

    def clear(self):
        if self.vt:
            self.write('\033[2J')


# ---------------------------------------------------------------- the station's service, and power

def service_state():
    try:
        return subprocess.run(['systemctl', 'is-active', SERVICE],
                              capture_output=True, text=True,
                              timeout=10).stdout.strip() or 'unknown'
    except (OSError, subprocess.TimeoutExpired):
        return 'unknown'


def offer_to_stop_service():
    """True if it stopped arm-cameras.service, so the summary can say so."""
    if service_state() not in ('active', 'activating', 'reloading'):
        return False
    print(f"The station's camera service ({SERVICE}) is running, and it can "
          'hold the cameras.')
    try:
        answer = input('Stop it until the next reboot? [Y/n] ').strip().lower()
    except EOFError:
        answer = 'n'
    if answer not in ('', 'y', 'yes'):
        print('Leaving it running. If the camera reads as busy, quit and '
              'run this again.')
        return False
    subprocess.run(['sudo', 'systemctl', 'stop', SERVICE])
    if service_state() in ('active', 'activating'):
        print('It is still running; carrying on anyway.')
        return False
    return True


def offer_screen_access(path):
    """True once path is writable, after offering to make it so.

    /dev/fb0 is root:video 0660 and, unlike the cameras, logging in at the
    screen does NOT open it to you: Ubuntu 24.04's 70-uaccess.rules tags
    video4linux and drm devices for whoever holds the seat, not the
    framebuffer (read on the OptiPlex 2026-10-22; the Pi has the same
    release). So it takes the video group. The Pi's user is in it (2026-10-22),
    so this is for another board or user.
    """
    if os.access(path, os.W_OK):
        return True
    user = pwd.getpwuid(os.getuid()).pw_name
    print(f'Drawing on the screen needs the video group, and {user} is not '
          'in it.')
    try:
        answer = input('Allow it until the next reboot? (sudo asks for your '
                       'password) [Y/n] ').strip().lower()
    except EOFError:
        answer = 'n'
    if answer in ('', 'y', 'yes') and shutil.which('setfacl'):
        subprocess.run(['sudo', 'setfacl', '-m', f'u:{user}:rw', path])
    if os.access(path, os.W_OK):
        return True
    print('To fix it for good:  sudo usermod -aG video $USER   then log out '
          'and back in.')
    return False


def undervoltage_alarm():
    """The Pi's own under-voltage flag (runbook section 5), or None."""
    for d in Path('/sys/class/hwmon').glob('hwmon*'):
        try:
            if (d / 'name').read_text().strip() == 'rpi_volt':
                return d / 'in0_lcrit_alarm'
        except OSError:
            pass
    return None


def power_note(alarm):
    if alarm is None:
        return ''
    try:
        low = alarm.read_text().strip() != '0'
    except OSError:
        return ''
    return '   POWER LOW: under-voltage' if low else '   power ok'


def usb_products():
    names = []
    for d in sorted(Path('/sys/bus/usb/devices').glob('*')):
        try:
            names.append((d / 'product').read_text().strip())
        except OSError:
            pass
    return names


# ---------------------------------------------------------------- saving

def save_picture(shot_dir, save_dir, camera, size):
    """Copy the newest COMPLETE frame out of shot_dir, or return None.

    The newest file may still be being written, and multifilesink deletes
    the oldest as it goes, so the second-newest is the safe one.
    """
    files = sorted(Path(shot_dir).glob('f*.jpg'))
    for f in reversed(files[:-1]):
        try:
            data = f.read_bytes()
        except FileNotFoundError:
            continue
        if data.startswith(b'\xff\xd8') and \
                data.rstrip(b'\x00').endswith(b'\xff\xd9'):
            save_dir.mkdir(parents=True, exist_ok=True)
            stem = (f'{datetime.now():%Y-%m-%d_%H-%M-%S}_{camera.slug}'
                    f'_{size[0]}x{size[1]}')
            path, n = save_dir / f'{stem}.jpg', 1
            while path.exists():
                n += 1
                path = save_dir / f'{stem}_{n}.jpg'
            path.write_bytes(data)
            return path
    return None


def short(path):
    home = str(Path.home())
    return '~' + str(path)[len(home):] if str(path).startswith(home) else str(path)


# ---------------------------------------------------------------- the viewer

KEYS = 's save picture   n next camera   r next size   q quit'


def collect_lines(stream, lines):
    for raw in stream:
        lines.append(raw.decode(errors='replace').rstrip())


def explain_failure(err_lines):
    text = ' '.join(err_lines).lower()
    if 'busy' in text:
        return ['Something else has this camera open: usually the station\'s '
                'camera service.',
                f'Quit (q) and run:  sudo systemctl stop {SERVICE}']
    if 'permission denied' in text:
        return ['Not allowed to open the camera. Log in at the Pi\'s own '
                'screen, or run:',
                '  sudo usermod -aG video $USER    then log out and back in']
    if 'no such file' in text or 'cannot identify device' in text:
        return ['The camera has gone. Is its cable in, and if it is on the '
                'hub, is its switch on?']
    return []


class Viewer:
    def __init__(self, cameras, size, fps, mode, fb, screen, shot_dir,
                 save_dir):
        self.cameras, self.fps, self.mode = cameras, fps, mode
        self.fb, self.screen = fb, screen
        self.shot_dir, self.save_dir = shot_dir, save_dir
        self.index = 0
        self.size = pick_size(cameras[0], size)
        self.saved = []
        self.alarm = undervoltage_alarm()

    def run(self):
        while True:
            action = self.show()
            if action == 'quit':
                return
            if action == 'next':
                self.index = (self.index + 1) % len(self.cameras)
                self.size = pick_size(self.cameras[self.index], self.size)
            elif action == 'size':
                self.size = next_size(self.cameras[self.index], self.size)

    def start(self):
        for f in Path(self.shot_dir).glob('f*.jpg'):
            f.unlink(missing_ok=True)
        camera = self.cameras[self.index]
        if self.mode == 'console':
            self.rect = picture_rect(self.fb, self.screen.rows)
            sink = framebuffer_sink(self.fb.fmt, self.rect)
        else:
            sink = WINDOW_SINK
        cmd = gst_command(picture_pipeline(camera, self.size,
                                           decode_fps(self.size, self.fps),
                                           self.shot_dir, sink))
        proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE,
            stdout=subprocess.PIPE if self.mode == 'console' else subprocess.DEVNULL,
            bufsize=0)
        errors = collections.deque(maxlen=12)
        reader = threading.Thread(target=collect_lines,
                                  args=(proc.stderr, errors), daemon=True)
        reader.start()
        pump = None
        if self.mode == 'console':
            pump = Pump(proc.stdout, self.fb, self.rect)
            pump.start()
        return proc, pump, reader, errors

    @staticmethod
    def stop(proc, pump, reader):
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        for thread in (pump, reader):
            if thread is not None:
                thread.join(timeout=2)

    def show(self):
        camera = self.cameras[self.index]
        w, h = self.size
        where = (f'Camera {self.index + 1} of {len(self.cameras)}: '
                 f'{camera.label}   {w}x{h}')
        self.screen.clear()
        if not self.screen.vt:
            hint = ('   (keys go to this terminal: click it first)'
                    if self.mode == 'window' else '')
            self.screen.status([where, KEYS + hint])
        proc, pump, reader, errors = self.start()
        message, failed, redraw = '', False, True
        frames, counted_at, rate = 0, time.monotonic(), 0.0
        try:
            while True:
                key = self.screen.key(0.25)
                note = None
                if key == 'q':
                    return 'quit'
                if key == 'n':
                    if len(self.cameras) > 1:
                        return 'next'
                    note = 'Only one camera is plugged in.'
                elif key == 'r':
                    if next_size(camera, self.size) != self.size:
                        return 'size'
                    note = 'This camera has no other 4:3 size.'
                elif key == 's':
                    path = save_picture(self.shot_dir, self.save_dir,
                                        camera, self.size)
                    if path:
                        self.saved.append(path)
                        note = f'Saved {short(path)} ({len(self.saved)} so far)'
                    else:
                        note = 'Nothing to save yet.'
                if note:
                    message = note
                    if failed or not self.screen.vt:
                        self.screen.write(note + '\n')
                    redraw = True
                if proc.poll() is not None and not failed:
                    failed = True
                    reader.join(timeout=2)
                    lines = list(errors) or ['(it said nothing)']
                    self.screen.page(
                        [f'{where}: the picture stopped.', ''] + lines + ['']
                        + explain_failure(lines) + ['', KEYS])
                now = time.monotonic()
                if pump is not None and now - counted_at >= 1.0:
                    rate = (pump.frames - frames) / (now - counted_at)
                    frames, counted_at = pump.frames, now
                    redraw = True
                if redraw and self.screen.vt and not failed:
                    self.screen.status([
                        f'{where}   {rate:.1f} fps on screen (at most '
                        f'{decode_fps(self.size, self.fps)} at this size)'
                        f'{power_note(self.alarm)}',
                        KEYS + (f'      {message}' if message else '')])
                    redraw = False
        finally:
            self.stop(proc, pump, reader)


# ---------------------------------------------------------------- --check

def check(args):
    """Everything the viewer needs, without taking the screen. Safe over SSH."""
    problems = 0

    def line(good, what, detail='', warn_only=False):
        """ok, NO (a problem), or -- (worth knowing, but not a problem)."""
        nonlocal problems
        mark = 'ok' if good else '--' if warn_only else 'NO'
        problems += mark == 'NO'
        print(f"  {mark}  {what}{': ' + detail if detail else ''}")

    print('Tools')
    for tool in ('gst-launch-1.0', 'gst-inspect-1.0', 'v4l2-ctl'):
        line(bool(shutil.which(tool)), tool, shutil.which(tool) or 'not installed')
    print('GStreamer elements')
    for element in ELEMENTS:
        line(gst_has(element), element)

    print('Screen')
    geometry = None
    # With a desktop it opens a window, so the framebuffer does not matter.
    desktop = bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY'))
    if desktop:
        line(gst_has('autovideosink'), 'a desktop is running, so it opens a '
             'window (autovideosink)')
    try:
        geometry = fb_geometry(args.fb)
        xres, yres, bits, line_length, fmt = geometry[:5]
        line(True, args.fb, f'{xres}x{yres}, {bits} bits a pixel ({fmt}), '
             f'{line_length} bytes a row')
    except FileNotFoundError:
        line(False, args.fb, 'missing. Plug the monitor in before switching '
             'the Pi on.', warn_only=desktop)
    except PermissionError:
        line(False, args.fb, 'not allowed: you are not in the video group. '
             'The viewer offers to allow it until the next reboot.',
             warn_only=True)
    except OSError as e:
        line(False, args.fb, str(e), warn_only=desktop)
    try:
        member = grp.getgrnam('video').gr_gid in os.getgroups()
        line(member, 'video group', 'you are in it' if member else
             'you are not in it. For good: sudo usermod -aG video $USER, '
             'then log in again', warn_only=True)
    except KeyError:
        pass
    print(f'  the station camera service is {service_state()}')
    alarm = undervoltage_alarm()
    if alarm is not None:
        print(f'  power:{power_note(alarm) or " unreadable"}')

    print('Cameras')
    cameras = [test_camera()] if args.test_pattern else (
        [c for c in [camera_at(os.path.realpath(args.device))] if c]
        if args.device
        else find_cameras())
    if not cameras:
        line(False, 'no camera offering MJPEG was found')
        print('  USB devices seen: ' + (', '.join(usb_products()) or 'none'))
    grabbed = None
    with tempfile.TemporaryDirectory(prefix='camera_peek_') as tmp:
        for camera in cameras:
            size = pick_size(camera, args.size)
            sizes = ', '.join(f'{w}x{h}' for w, h in four_by_three(camera))
            print(f'  {camera.label}  {camera.device or ""}')
            print(f'      4:3 sizes: {sizes or "none"}')
            others = sorted(set(camera.modes) - set(four_by_three(camera)), key=area)
            if others:
                print('      other sizes (not 4:3, so cropped): '
                      + ', '.join(f'{w}x{h}' for w, h in others))
            pipeline = (f'{source_pipeline(camera, size)} ! multifilesink '
                        f'location={tmp}/{camera.slug}_%02d.jpg')
            if camera.device is not None:
                pipeline = pipeline.replace('do-timestamp=true',
                                            'do-timestamp=true num-buffers=8', 1)
            else:
                pipeline = pipeline.replace('is-live=true',
                                            'is-live=true num-buffers=8', 1)
            try:
                run = subprocess.run(gst_command(pipeline), capture_output=True,
                                     text=True, timeout=20)
                err = run.stderr
            except subprocess.TimeoutExpired:
                run, err = None, 'no picture within 20 s'
            shots = sorted(Path(tmp).glob(f'{camera.slug}_*.jpg'))
            if run is not None and run.returncode == 0 and shots:
                args.save_dir.mkdir(parents=True, exist_ok=True)
                dest = args.save_dir / f'check_{camera.slug}_{size[0]}x{size[1]}.jpg'
                shutil.copyfile(shots[-1], dest)
                line(True, f'picture at {size[0]}x{size[1]}', short(dest))
                grabbed = grabbed or (camera, size)
            elif 'busy' in err.lower():
                print('  --  busy: the station\'s camera service has it. '
                      'The viewer offers to stop that.')
            else:
                line(False, f'picture at {size[0]}x{size[1]}',
                     (err.strip().splitlines() or ['no output'])[0])

    if grabbed:
        measure_cost(grabbed, args, geometry)
    print()
    print('Ready.' if not problems else f'{problems} problem(s) above.')
    return 1 if problems else 0


def measure_cost(grabbed, args, geometry):
    """CPU the console picture would cost: the full pipeline, into /dev/null."""
    camera, size = grabbed
    if geometry:
        xres, yres, bits, _, fmt = geometry[:5]
        note = 'this screen'
    else:
        xres, yres, bits, fmt = 1920, 1080, 16, 'RGB16'
        note = 'an assumed 1920x1080 screen'

    # picture_rect only needs the size; 16 px is the usual console font
    rect = picture_rect(types.SimpleNamespace(xres=xres, yres=yres), yres // 16)
    with tempfile.TemporaryDirectory(prefix='camera_peek_') as tmp:
        fps = decode_fps(size, args.fps)
        cmd = gst_command(picture_pipeline(camera, size, fps, tmp,
                                           framebuffer_sink(fmt, rect)))
        frame = rect.w * rect.h * bits // 8
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, bufsize=0)
        start, total, seconds = time.monotonic(), 0, 6.0
        while time.monotonic() - start < seconds:
            ready, _, _ = select.select([proc.stdout], [], [], 0.5)
            if ready:
                chunk = proc.stdout.read(1 << 20)
                if not chunk:
                    break
                total += len(chunk)
        wall = time.monotonic() - start
        # Close the pipe first: a gst-launch blocked writing into it cannot
        # act on SIGINT, and would hang the wait below.
        proc.stdout.close()
        proc.send_signal(signal.SIGINT)
        deadline = time.monotonic() + 3
        while True:
            pid, _, usage = os.wait4(proc.pid, os.WNOHANG)
            if pid:
                break
            if time.monotonic() > deadline:
                proc.kill()
                _, _, usage = os.wait4(proc.pid, 0)
                break
            time.sleep(0.1)
        proc.returncode = 0   # reaped by wait4, so Popen must not wait again
    cpu = 100 * (usage.ru_utime + usage.ru_stime) / wall
    print(f'Cost of the picture at {size[0]}x{size[1]}, drawn {rect.w}x{rect.h} '
          f'on {note}: {cpu:.0f}% of one core, {total / frame / wall:.1f} fps '
          f'(measured {wall:.0f} s, up to {fps} fps)')


# ---------------------------------------------------------------- main

def parse_size(text):
    m = re.fullmatch(r'(\d+)[xX](\d+)', text.strip())
    if not m:
        raise argparse.ArgumentTypeError(
            f'expected WIDTHxHEIGHT, like 1600x1200, not {text!r}')
    return int(m.group(1)), int(m.group(2))


def parse_args(argv):
    p = argparse.ArgumentParser(
        description="See one camera's picture on the camera Pi's own monitor.",
        epilog='Keys: ' + KEYS,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--check', action='store_true',
                   help='check everything and save one picture per camera; '
                        'does not take the screen, so it is safe over SSH')
    p.add_argument('--test-pattern', action='store_true',
                   help='a moving test pattern instead of a camera')
    p.add_argument('--device', help='a camera device, e.g. /dev/video0 '
                                    '(default: every USB camera, by port)')
    p.add_argument('--size', type=parse_size, default=DEFAULT_SIZE,
                   help='starting size, default 640x480, the station\'s')
    p.add_argument('--fps', type=int, default=DEFAULT_FPS,
                   help='most pictures a second to decode and show, at '
                        '800x600 or smaller; bigger sizes get proportionally '
                        'fewer (default %(default)s)')
    p.add_argument('--display', choices=('auto', 'console', 'window'),
                   default='auto',
                   help='console draws on the Pi\'s screen with no desktop; '
                        'window needs a desktop (default: window if a '
                        'desktop is running)')
    p.add_argument('--fb', default='/dev/fb0', help=argparse.SUPPRESS)
    p.add_argument('--save-dir', type=Path, default=SAVE_DIR,
                   help='where s saves pictures (default %(default)s)')
    return p.parse_args(argv)


def main(argv=None, open_framebuffer=FrameBuffer.open):
    args = parse_args(argv)
    if args.check:
        return check(args)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    signal.signal(signal.SIGHUP, lambda *_: sys.exit(1))

    if args.test_pattern:
        cameras = [test_camera()]
    elif args.device:
        cameras = [c for c in [camera_at(os.path.realpath(args.device))] if c]
    else:
        cameras = find_cameras()
    if not cameras:
        print('No camera found that offers MJPEG.')
        print('USB devices seen: ' + (', '.join(usb_products()) or 'none'))
        print('If the camera is on the hub: is the hub plugged into the wall, '
              "and is that camera's switch on the hub on? "
              '(docs/camera-pi-runbook.md section 5)')
        return 1

    mode = args.display
    if mode == 'auto':
        mode = ('window' if os.environ.get('DISPLAY')
                or os.environ.get('WAYLAND_DISPLAY') else 'console')
    fb = None
    if mode == 'console':
        if not os.path.exists(args.fb):
            print(f'No screen at {args.fb}. Plug the monitor into the Pi '
                  '(the micro-HDMI port next to the power socket) and switch '
                  'the Pi off and on again.')
            return 1
        if not offer_screen_access(args.fb):
            return 1
        try:
            fb = open_framebuffer(args.fb)
        except OSError as e:
            print(f'Cannot use {args.fb}: {e}')
            return 1
        if os.environ.get('SSH_CONNECTION'):
            print('Note: the picture goes to the monitor on the Pi, not here.')

    stopped = False if args.test_pattern else offer_to_stop_service()
    shm = '/dev/shm' if os.path.isdir('/dev/shm') else None
    shot_dir = tempfile.mkdtemp(prefix='camera_peek_', dir=shm)
    viewer = None
    try:
        with Screen(mode == 'console') as screen:
            viewer = Viewer(cameras, args.size, args.fps, mode, fb, screen,
                            shot_dir, args.save_dir)
            viewer.run()
    except KeyboardInterrupt:
        pass
    finally:
        shutil.rmtree(shot_dir, ignore_errors=True)
        if fb is not None:
            fb.close()
        if viewer and viewer.saved:
            print(f'Saved {len(viewer.saved)} picture(s):')
            for path in viewer.saved:
                print(f'  {short(path)}')
        if stopped:
            print("The station's camera service was stopped for this test. It "
                  'starts again at the next boot, or now with:')
            print(f'  sudo systemctl start {SERVICE}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
