"""The POWER SWITCHES window: each plug's state, and buttons to switch it (D-055).

    scripts/run_power_switches.sh       (what the POWER SWITCHES icon runs)
    ros2 run arm_station power_switches (the same, by hand)

Its own process and its own icon, so it works with the station closed,
force-quit or frozen: it needs no ROS graph and no station node. What it
does and the rules it keeps are in switches.py; this file draws them.

The plugs are read when the window opens, after every switch, and on
READ THE PLUGS AGAIN, never on a timer: each read holds the chip-tool lock for 2.3 s,
and a station that is still up uses the same lock for its own sequences.
The computers are pinged every few seconds, which touches no plug.

Everything here runs under QT_QPA_PLATFORM=offscreen (invariant 3): the tests
drive the window with fake plugs and a runner that runs each job at once,
and `grab()` draws it to a PNG. Widgets are styled from space.qss by
objectName, like the station's.
"""

import collections
from dataclasses import dataclass
import fcntl
import os
from pathlib import Path
import signal
import sys
import threading
import time
import traceback

from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout,
                             QLabel, QMessageBox, QPlainTextEdit, QPushButton,
                             QVBoxLayout, QWidget)

from arm_station.lights.settings import load_settings
from arm_station.power import switches as sw
from arm_station.ui.theme import load_stylesheet

WINDOW_TITLE = 'Power Switches'
WINDOW_SIZE = (820, 780)
# The .desktop file's name, so the dock shows the icon's picture (Wayland
# matches a window to its launcher by this).
DESKTOP_NAME = 'power-switches'

TITLE_TEXT = 'POWER SWITCHES'
SUBTITLE_TEXT = ("The station's smart plugs. For when the station is closed, "
                 'or will not respond.')
REFRESH_TEXT = 'READ THE PLUGS AGAIN'
ON_TEXT = 'TURN ON'
OFF_TEXT = 'TURN OFF'
FORCE_TEXT = 'CUT POWER NOW'
ALL_OFF_TEXT = 'TURN EVERYTHING OFF'
LOG_TITLE = 'WHAT HAPPENED'

NO_CHIP_TOOL = ('chip-tool is not installed on this machine, so no plug can be '
                'read or switched. docs/remote-power.md section 15 sets it up.')
NO_DEVICES = 'This machine has no plugs to switch.'
STATION_OPEN = ('The station is still open. Its own TURN ARM OFF and SHUT DOWN '
                'are the better way: they stop what is driving the arm first. '
                'Switching here works, but the station is not told.')
STATION_PARTS = ('Parts of the station are still running without its window: '
                 '{names}. They are not told what is switched here. '
                 'scripts/kill_sim.sh stops them.')
ALREADY_OPEN = 'Power Switches is already open.'

PLUG_WORDS = {
    'unread': 'PLUG: NOT READ YET',
    'waiting': 'PLUG: WAITING TO READ...',
    'reading': 'PLUG: READING...',
    'on': 'PLUG ON',
    'off': 'PLUG OFF',
    'none': 'PLUG: NO ANSWER',
}
COMPUTER_WORDS = {
    None: 'COMPUTER: CHECKING...',
    True: 'COMPUTER ANSWERS',
    False: 'COMPUTER SILENT',
}

# How often the computers are pinged and the station's processes looked for.
WATCH_S = 3.0
# How often a busy row's seconds count up.
TICK_MS = 1000
# Lines the log view keeps; the log file keeps them all.
LOG_LINES = 300

# --- the confirmations ------------------------------------------------------
# The arm's warning is the station's own (ui/control_panel.py ARM_OFF_CONFIRM,
# D-043): it switches off where it stands. The times are measured: shutdown
# sent to plug off took 46.3 and 46.4 s on the arm (docs/mycobot-hardware.md
# s13, 2026-10-12) and 42.5 s on the camera Pi (docs/remote-power.md s15).
ARM_FALLS = ('It switches off where it is. It does NOT move to its resting '
             'position first. With its power off it goes limp, so if it is '
             'not resting it may fall and damage itself. Keep hands clear of it.')
OFF_ASK = {
    sw.ARM: ('Turn the real arm off?',
             'Its computer is shut down first, then its plug is switched off. '
             'This takes about 45 seconds.\n\n' + ARM_FALLS),
    sw.CAMERAS: ('Turn the cameras off?',
                 'The camera computer is shut down first, then its plug is '
                 'switched off. This takes about 45 seconds.'),
}
# ESTIMATED from the measured parts above: 46 s, 45 s, a few plug reads at
# 2.3 s each, and the lights' switch.
ALL_OFF_ASK = ('Turn everything off?',
               'The real arm, then the camera computer, then the room lights. '
               'Each computer is shut down first, then its plug is switched '
               'off. This takes about two minutes. If one cannot be switched '
               'off, the ones after it are left on.')
# Up to a minute and a half: the ssh's 30 s, then up to 30 s to go quiet and
# the 30 s settle (switches.force_off; the station's FORCE_WHAT says the same).
FORCE_ASK = ('Cut power now?',
             '{title}: its computer is asked to shut down once more, for up to a '
             'minute and a half. Then its plug is switched off whether it has '
             'finished or not, which can damage its memory card.')
STATION_OPEN_ASK = ('The station is still open: its own buttons are the better '
                    'way, as they stop what is driving the arm first.')
CLOSE_ASK = ('Close Power Switches?',
             '{what} is still being switched. Closing stops it where it is: a '
             'computer may be left shut down with its plug still on.')

READ = 'read'
ACTION = 'action'


@dataclass
class Job:
    kind: str           # READ or ACTION
    keys: tuple         # the devices it touches
    run: object         # a callable; its return value is ignored


class Bridge(QObject):
    """Signals from the worker threads, delivered in the window's thread."""

    state = pyqtSignal(str, str)            # device key, switches state code
    plug = pyqtSignal(str, str)             # device key, PLUG_WORDS key
    computer = pyqtSignal(str, bool)        # device key, answers ping
    station = pyqtSignal(object)            # the station processes running
    line = pyqtSignal(str, str)             # level, text, for the log view
    finished = pyqtSignal(str, object, str)  # job kind, keys, error ('' if none)


class Log:
    """What MatterPlug and ssh_shutdown log into: stdout (the log file, by
    run_power_switches.sh) always, and the window's log too for warnings."""

    def __init__(self, bridge):
        self._bridge = bridge

    @staticmethod
    def write(level, text):
        print(f'{time.strftime("%H:%M:%S")} [{level}] {text}', flush=True)

    def info(self, text):
        self.write('INFO', text)

    def warn(self, text):
        self.write('WARN', text)
        self._bridge.line.emit(sw.WARN, text)

    warning = warn

    def error(self, text):
        self.write('ERROR', text)
        self._bridge.line.emit(sw.ERROR, text)


class Runner:
    """One worker thread, one job at a time, in the order asked.

    An action drops the reads still waiting for its devices: it reads the
    plug itself. `stop()` ends the job running at its next wait.
    """

    def __init__(self, bridge):
        self._bridge = bridge
        self._jobs = collections.deque()
        self._cv = threading.Condition()
        self.stop_event = threading.Event()
        self._thread = threading.Thread(target=self._loop, name='power_switches',
                                        daemon=True)
        self._thread.start()

    def submit(self, job):
        dropped = []
        with self._cv:
            if job.kind == ACTION:
                dropped = [j for j in self._jobs
                           if j.kind == READ and set(j.keys) & set(job.keys)]
                for j in dropped:
                    self._jobs.remove(j)
            self._jobs.append(job)
            self._cv.notify()
        for j in dropped:
            self._bridge.finished.emit(j.kind, j.keys, '')

    def stop(self):
        with self._cv:
            self._jobs.clear()
            self.stop_event.set()
            self._cv.notify()

    def _loop(self):
        while True:
            with self._cv:
                while not self._jobs and not self.stop_event.is_set():
                    self._cv.wait()
                if self.stop_event.is_set():
                    return
                job = self._jobs.popleft()
            run_job(job, self._bridge)


class SyncRunner:
    """A Runner that runs each job as it is submitted: for the tests."""

    def __init__(self, bridge):
        self._bridge = bridge
        self.stop_event = threading.Event()

    def submit(self, job):
        run_job(job, self._bridge)

    def stop(self):
        self.stop_event.set()


def run_job(job, bridge):
    error = ''
    try:
        job.run()
    except sw.Stopped:
        error = 'stopped'
    except Exception as exc:                              # noqa: BLE001
        error = f'{type(exc).__name__}: {exc}'
        Log.write('ERROR', traceback.format_exc().rstrip())
    bridge.finished.emit(job.kind, job.keys, error)


class Watcher:
    """Pings each computer and looks for the station, every WATCH_S."""

    def __init__(self, bridge, devices, stop_event):
        self._bridge = bridge
        self._devices = [d for d in devices if d.has_computer]
        self._stop = stop_event
        self._thread = threading.Thread(target=self._loop, name='power_switches_watch',
                                        daemon=True)

    def start(self):
        self._thread.start()

    def _loop(self):
        while not self._stop.is_set():
            for device in self._devices:
                self._bridge.computer.emit(device.key, sw.ping(device.host))
            self._bridge.station.emit(sw.station_processes())
            self._stop.wait(WATCH_S)


def _restyle(widget, name, value):
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class DeviceRow(QFrame):
    """One plug: its name, its state, its computer, and its buttons."""

    def __init__(self, device, parent=None):
        super().__init__(parent)
        self.device = device
        self.setObjectName('switchesDevice')
        self.state = None
        self.state_since = None
        self.busy = False

        grid = QGridLayout(self)
        grid.setContentsMargins(16, 12, 16, 12)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(4)

        self.name = QLabel(device.title)
        self.name.setObjectName('switchesName')
        self.plug = QLabel()
        self.plug.setObjectName('switchesPlug')
        self.plug.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.detail = QLabel()
        self.detail.setObjectName('switchesDetail')
        self.computer = QLabel()
        self.computer.setObjectName('switchesComputer')
        self.computer.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.computer.setVisible(device.has_computer)
        self.line = QLabel()
        self.line.setObjectName('switchesLine')
        self.line.setWordWrap(True)
        self.line.setVisible(False)

        self.force_button = QPushButton(FORCE_TEXT)
        self.force_button.setObjectName('switchesForce')
        self.force_button.setVisible(False)
        self.on_button = QPushButton(ON_TEXT)
        self.on_button.setObjectName('switchesOn')
        self.off_button = QPushButton(OFF_TEXT)
        self.off_button.setObjectName('switchesOff')
        for button in (self.force_button, self.on_button, self.off_button):
            button.setCursor(Qt.PointingHandCursor)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        buttons.addWidget(self.force_button)
        buttons.addWidget(self.on_button)
        buttons.addWidget(self.off_button)

        grid.addWidget(self.name, 0, 0)
        grid.addWidget(self.plug, 0, 1)
        grid.addWidget(self.detail, 1, 0)
        grid.addWidget(self.computer, 1, 1)
        grid.addWidget(self.line, 2, 0, 1, 2)
        grid.addLayout(buttons, 3, 0, 1, 2)
        grid.setColumnStretch(0, 1)

        self._read_at = None
        self.show_plug('unread')
        self.show_computer(None)

    def show_plug(self, code, at=None):
        self.plug.setText(PLUG_WORDS[code])
        _restyle(self.plug, 'plug', code)
        if at is not None:
            self._read_at = at
        self._show_detail()

    def _show_detail(self):
        parts = [self.device.detail, f'plug {self.device.plug_node}']
        if self.device.has_computer:
            parts.append(self.device.host)
        if self._read_at is not None:
            parts.append(f'plug last heard {time.strftime("%H:%M:%S", time.localtime(self._read_at))}')
        self.detail.setText('  ·  '.join(parts))

    def show_computer(self, answers):
        self.computer.setText(COMPUTER_WORDS[answers])
        _restyle(self.computer, 'answers', {None: 'unknown', True: 'yes', False: 'no'}[answers])

    def show_state(self, state, now):
        if state != self.state:
            self.state_since = now
        self.state = state
        self.offer_force(state in sw.FORCEABLE and self.device.has_computer)
        self.tick(now)

    def show_error(self, text):
        self.state = None
        self.line.setText(text)
        _restyle(self.line, 'level', sw.ERROR)
        self.line.setVisible(True)

    def tick(self, now):
        if self.state is None:
            return
        text = sw.words(self.device, self.state)
        if self.state in sw.BUSY and self.state_since is not None:
            text += f'  {int(now - self.state_since)} s'
        self.line.setText(text)
        _restyle(self.line, 'level', sw.LEVEL.get(self.state, sw.WORKING))
        self.line.setVisible(True)

    def offer_force(self, offered):
        self.force_button.setVisible(offered)

    def set_enabled(self, enabled):
        for button in (self.force_button, self.on_button, self.off_button):
            button.setEnabled(enabled)


class SwitchesWindow(QWidget):

    def __init__(self, devices, links=None, runner=Runner, chip_tool=True,
                 parent=None):
        super().__init__(parent)
        self.setObjectName('switchesWindow')
        self.setWindowTitle(WINDOW_TITLE)
        self.resize(*WINDOW_SIZE)
        self.devices = {d.key: d for d in devices}
        self.bridge = Bridge(self)
        self.log = Log(self.bridge)
        self._runner = runner(self.bridge)
        self._watcher = None
        self.links = links if links is not None else {
            d.key: sw.Link(d, self.log, self._runner.stop_event) for d in devices}
        self.chip_tool = chip_tool
        self.station = []
        self._busy = collections.Counter()     # actions queued or running, by key
        self._reads = collections.Counter()    # reads queued or running, by key

        self.bridge.state.connect(self._on_state)
        self.bridge.plug.connect(self._on_plug)
        self.bridge.computer.connect(self._on_computer)
        self.bridge.station.connect(self._on_station)
        self.bridge.line.connect(self._on_line)
        self.bridge.finished.connect(self._on_finished)

        page = QVBoxLayout(self)
        page.setContentsMargins(20, 18, 20, 18)
        page.setSpacing(10)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel(TITLE_TEXT)
        title.setObjectName('switchesTitle')
        subtitle = QLabel(SUBTITLE_TEXT)
        subtitle.setObjectName('switchesNote')
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles, 1)
        self.refresh_button = QPushButton(REFRESH_TEXT)
        self.refresh_button.setObjectName('switchesRefresh')
        self.refresh_button.setCursor(Qt.PointingHandCursor)
        self.refresh_button.clicked.connect(self.refresh)
        header.addWidget(self.refresh_button, 0, Qt.AlignTop)
        page.addLayout(header)

        self.notice = QLabel()
        self.notice.setObjectName('switchesWarning')
        self.notice.setWordWrap(True)
        self.notice.setVisible(False)
        page.addWidget(self.notice)
        self.station_notice = QLabel()
        self.station_notice.setObjectName('switchesWarning')
        self.station_notice.setWordWrap(True)
        self.station_notice.setVisible(False)
        page.addWidget(self.station_notice)

        self.rows = {}
        for device in devices:
            row = DeviceRow(device, self)
            row.on_button.clicked.connect(lambda _=False, k=device.key: self.request_on(k))
            row.off_button.clicked.connect(lambda _=False, k=device.key: self.request_off(k))
            row.force_button.clicked.connect(lambda _=False, k=device.key: self.request_force(k))
            self.rows[device.key] = row
            page.addWidget(row)

        self.all_off_button = QPushButton(ALL_OFF_TEXT)
        self.all_off_button.setObjectName('switchesAllOff')
        self.all_off_button.setCursor(Qt.PointingHandCursor)
        self.all_off_button.clicked.connect(self.request_all_off)
        page.addWidget(self.all_off_button)

        log_title = QLabel(LOG_TITLE)
        log_title.setObjectName('switchesLogTitle')
        page.addWidget(log_title)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName('switchesLog')
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(LOG_LINES)
        page.addWidget(self.log_view, 1)

        if not chip_tool:
            self._show_notice(NO_CHIP_TOOL)
        elif not devices:
            self._show_notice(NO_DEVICES)

        self._ticker = QTimer(self)
        self._ticker.setInterval(TICK_MS)
        self._ticker.timeout.connect(self._tick)
        self._ticker.start()
        self._update_buttons()

    # --- starting --------------------------------------------------------------

    def start(self, watch=True):
        """Read every plug, and start pinging the computers."""
        self.refresh()
        if watch:
            self._watcher = Watcher(self.bridge, self.devices.values(),
                                    self._runner.stop_event)
            self._watcher.start()

    def refresh(self):
        if not self.chip_tool:
            return
        for key in self.devices:
            if self._reads[key] or self._busy[key]:
                continue
            self._submit(Job(READ, (key,), self._read_job(key)))

    # --- the buttons -----------------------------------------------------------

    def request_on(self, key):
        if self._busy[key] or not self.chip_tool:
            return
        device = self.devices[key]
        self._say(sw.OK, f'{device.title}: switching on.')
        self._submit(Job(ACTION, (key,), self._device_job(key, sw.turn_on)))

    def request_off(self, key):
        if self._busy[key] or not self.chip_tool:
            return
        device = self.devices[key]
        if key in OFF_ASK:
            title, text = OFF_ASK[key]
            if not self.confirm(title, self._with_station(text)):
                return
            # The box ran the event loop: anything may have changed (SHUT
            # DOWN's lesson, station-gui-testing.md s4).
            if self._busy[key]:
                return
        self._say(sw.OK, f'{device.title}: switching off.')
        self._submit(Job(ACTION, (key,), self._device_job(key, sw.turn_off)))

    def request_force(self, key):
        if self._busy[key] or not self.chip_tool:
            return
        device = self.devices[key]
        title, text = FORCE_ASK
        text = text.format(title=device.title)
        if key == sw.ARM:
            text += '\n\n' + ARM_FALLS
        if not self.confirm(title, self._with_station(text)) or self._busy[key]:
            return
        self._say(sw.WARN, f'{device.title}: cutting power now.')
        self._submit(Job(ACTION, (key,), self._device_job(key, sw.force_off)))

    def request_all_off(self):
        if any(self._busy.values()) or not self.chip_tool or not self.devices:
            return
        title, text = ALL_OFF_ASK
        if sw.ARM in self.devices:
            text += '\n\n' + ARM_FALLS
        if not self.confirm(title, self._with_station(text)) or any(self._busy.values()):
            return
        keys = tuple(self.devices)
        self._say(sw.OK, 'Switching everything off, in turn.')
        self._submit(Job(ACTION, keys, self._all_off_job()))

    def confirm(self, title, text) -> bool:
        """Yes or no, in Qt's own box on this window; the tests replace it."""
        box = QMessageBox(QMessageBox.Warning, title, text,
                          QMessageBox.Yes | QMessageBox.No, self)
        box.setDefaultButton(QMessageBox.No)
        return box.exec_() == QMessageBox.Yes

    def _with_station(self, text):
        return text + '\n\n' + STATION_OPEN_ASK if sw.STATION_GUI in self.station else text

    # --- the jobs ----------------------------------------------------------------

    def _submit(self, job):
        counter = self._busy if job.kind == ACTION else self._reads
        for key in job.keys:
            counter[key] += 1
            if job.kind == READ:
                self.rows[key].show_plug('waiting')
        self._update_buttons()
        self._runner.submit(job)

    def _reporter(self, key):
        return lambda state: self.bridge.state.emit(key, state)

    def _device_job(self, key, sequence):
        device, link = self.devices[key], self.links[key]
        return lambda: sequence(device, link, self._reporter(key))

    def _all_off_job(self):
        def run_off(device):
            return sw.turn_off(device, self.links[device.key], self._reporter(device.key))
        return lambda: sw.turn_all_off(list(self.devices.values()), run_off)

    def _read_job(self, key):
        link = self.links[key]

        def run():
            self.bridge.plug.emit(key, 'reading')
            state = link.read_once()
            self.bridge.plug.emit(key, {True: 'on', False: 'off', None: 'none'}[state])
        return run

    # --- what the threads say ---------------------------------------------------

    def _on_state(self, key, state):
        row, device = self.rows[key], self.devices[key]
        now = time.time()
        row.show_state(state, time.monotonic())
        if state == sw.OFF:
            row.show_plug('off', now)
        elif state == sw.ON:
            row.show_plug('on', now)
        elif state == sw.FAILED_READ:
            row.show_plug('none')
        self._say(sw.LEVEL.get(state, sw.WORKING), f'{device.title}: {sw.words(device, state)}')

    def _on_plug(self, key, code):
        self.rows[key].show_plug(code, time.time() if code in ('on', 'off') else None)
        if code in ('on', 'off', 'none'):
            self._say(sw.OK if code != 'none' else sw.WARN,
                      f'{self.devices[key].title}: {PLUG_WORDS[code].lower()}.')

    def _on_computer(self, key, answers):
        if key in self.rows:
            self.rows[key].show_computer(answers)

    def _on_station(self, names):
        names = list(names)
        if names == self.station:
            return
        self.station = names
        if sw.STATION_GUI in names:
            text = STATION_OPEN
        elif names:
            text = STATION_PARTS.format(names=', '.join(names))
        else:
            text = ''
        self.station_notice.setText(text)
        self.station_notice.setVisible(bool(text))

    def _on_line(self, level, text):
        self._append(level, text)

    def _on_finished(self, kind, keys, error):
        counter = self._busy if kind == ACTION else self._reads
        for key in keys:
            counter[key] = max(0, counter[key] - 1)
            if kind == READ and self.rows[key].plug.text() == PLUG_WORDS['waiting']:
                self.rows[key].show_plug('unread')
        if error and error != 'stopped':
            for key in keys:
                self.rows[key].show_error(f'Something went wrong: {error}')
            self._say(sw.ERROR, f'Something went wrong: {error}')
        self._update_buttons()

    # --- drawing -----------------------------------------------------------------

    def _say(self, level, text):
        Log.write(level.upper(), text)
        self._append(level, text)

    def _append(self, level, text):
        mark = {sw.ERROR: '!! ', sw.WARN: '!  '}.get(level, '   ')
        self.log_view.appendPlainText(f'{time.strftime("%H:%M:%S")} {mark}{text}')

    def _show_notice(self, text):
        self.notice.setText(text)
        self.notice.setVisible(True)

    def _tick(self):
        now = time.monotonic()
        for row in self.rows.values():
            if row.state in sw.BUSY:
                row.tick(now)

    def _update_buttons(self):
        usable = self.chip_tool
        for key, row in self.rows.items():
            row.set_enabled(usable and not self._busy[key])
        self.all_off_button.setEnabled(usable and bool(self.rows)
                                       and not any(self._busy.values()))
        self.refresh_button.setEnabled(usable and bool(self.rows)
                                       and not any(self._reads.values()))

    # --- closing -----------------------------------------------------------------

    def busy_titles(self):
        return [self.devices[k].title for k, n in self._busy.items() if n]

    def closeEvent(self, event):
        busy = self.busy_titles()
        if busy:
            title, text = CLOSE_ASK
            what = ' and '.join(t.capitalize() for t in busy)
            if not self.confirm(title, text.format(what=what)):
                event.ignore()
                return
            self._say(sw.WARN, f'Closed while switching {what}.')
        self._runner.stop()
        event.accept()


# --- starting it ---------------------------------------------------------------

def instance_lock(path=None):
    """The open lock file if this is the only window, else None."""
    path = Path(path or Path.home() / '.cache' / 'arm_station' / 'power_switches.lock')
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, 'a')                                   # noqa: SIM115
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def main(argv=None):
    # Ctrl+C in a terminal closes it, as for the other windows.
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = QApplication.instance() or QApplication(list(sys.argv if argv is None else argv))
    app.setApplicationName(WINDOW_TITLE)
    app.setDesktopFileName(DESKTOP_NAME)
    app.setStyleSheet(load_stylesheet())

    lock = instance_lock()
    if lock is None:
        Log.write('INFO', ALREADY_OPEN)
        QMessageBox.information(None, WINDOW_TITLE, ALREADY_OPEN)
        return 0

    lights, problems = load_settings()
    for problem in problems:
        Log.write('WARN', f'lights.toml: {problem}')
    found = sw.devices(os.environ, lights)
    Log.write('INFO', 'started; plugs: ' + (', '.join(
        f'{d.title} (node {d.plug_node})' for d in found) or 'none'))
    window = SwitchesWindow(found, chip_tool=sw.chip_tool_present())
    window.show()
    window.start()
    code = app.exec_()
    lock.close()
    return code


if __name__ == '__main__':
    sys.exit(main())
