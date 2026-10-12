"""Turning a 2 Hz diagnostics stream into something a child can read.

The supervisor publishes every half second whether or not anything changed.
Rendering that as it arrives would scroll a wall of identical lines past a
seven-year-old, so the model keeps a line only when a subsystem's code
actually CHANGES. What is on screen is then a history of events rather than a
history of ticks.

Alongside that history of states it keeps a history of EVENTS - a camera
coming on, a mission reaching step 2 - which the station sees happen rather
than the supervisor judging. `note()` adds those. They never change the
summary line, which stays "what is wrong right now".

Every entry is stamped with the wall-clock time it was logged, and
`clock_text` is the one way that time is shown.

No Qt in here. The widget renders what this decides; it decides nothing.
"""

import time
from dataclasses import dataclass

from arm_station.health import codes
from arm_station.power import arm_sequence as arm_power
from arm_station.power import sequence as power

# Worst-first ordering for "what is wrong right now". STALE outranks WARN: a
# subsystem that has gone silent is a bigger deal than one reporting a state
# it chose, like the stop button being on.
SEVERITY = {codes.OK: 0, codes.WARN: 1, codes.STALE: 2, codes.ERROR: 3}

MAX_ENTRIES = 50

# Mission names are written by teachers and can be a sentence long; the log
# line is not. Cut, with an ellipsis, rather than letting the row clip.
MAX_NAME_CHARS = 20

# What each camera Pi power state adds to the log, or nothing. Only the first
# state of a restart is logged, and the one where it starts booting: STOPPING
# and WAKING are seconds apart and mean nothing to a child.
POWER_EVENTS = {
    power.UP: (codes.CAMERA_COMPUTER_ON, codes.OK),
    power.OFF: (codes.CAMERA_COMPUTER_OFF, codes.WARN),
    power.CHECKING: (codes.CAMERA_COMPUTER_RESTARTING, codes.WARN),
    power.BOOTING: (codes.CAMERA_COMPUTER_STARTING, codes.WARN),
    power.FAILED_NO_WAKER: (codes.CAMERA_POWER_FAILED, codes.ERROR),
    power.FAILED_SHUTDOWN: (codes.CAMERA_POWER_FAILED, codes.ERROR),
    power.FAILED_BOOT: (codes.CAMERA_POWER_FAILED, codes.ERROR),
}


# What each arm power state adds to the log, or nothing. CHECKING, CONNECTING
# and TO_SCREEN are steps a child does not need; ON and ON_PARKED are the
# same news, and LogModel.note_arm_power says it once. PARKING has its own
# line because it is not always on the way to OFF: the screen arm parks the
# real one too (D-028). An arm already parked skips it and goes straight to
# STOPPING.
ARM_POWER_EVENTS = {
    arm_power.ON: (codes.ARM_POWER_ON, codes.OK),
    arm_power.ON_PARKED: (codes.ARM_POWER_ON, codes.OK),
    arm_power.OFF: (codes.ARM_POWER_OFF, codes.WARN),
    arm_power.STARTING: (codes.ARM_POWER_STARTING, codes.WARN),
    arm_power.PARKING: (codes.ARM_PARKING, codes.WARN),
    arm_power.STOPPING: (codes.ARM_POWER_STOPPING, codes.WARN),
    arm_power.ON_SCREEN: (codes.ARM_ON_SCREEN, codes.OK),
    **{state: (codes.ARM_POWER_FAILED, codes.ERROR)
       for state in arm_power.FAILED},
    arm_power.FAILED_SCREEN: (codes.ARM_SCREEN_FAILED, codes.ERROR),
}


def clock_text(at: float) -> str:
    """`2:05 PM`: the time a child reads off a wall clock.

    No seconds and no date. The history is newest-first, so order already says
    which came first, and an exhibit does not run past midnight.
    """
    t = time.localtime(at)
    return f'{t.tm_hour % 12 or 12}:{t.tm_min:02d} {"AM" if t.tm_hour < 12 else "PM"}'


def short_name(name: str) -> str:
    name = ' '.join(str(name).split()).upper()
    if len(name) <= MAX_NAME_CHARS:
        return name
    return name[:MAX_NAME_CHARS - 1].rstrip() + '\u2026'


@dataclass(frozen=True)
class LogEntry:
    subsystem: str
    code: str
    level: str
    title: str
    detail: str
    manual_page: int | None
    # time.time() when it was logged. 0 for an entry built outside a model.
    at: float = 0.0


class LogModel:

    def __init__(self, catalog=None, max_entries: int = MAX_ENTRIES,
                 clock=time.time):
        self._catalog = codes.load_catalog() if catalog is None else catalog
        self._max_entries = max_entries
        self._clock = clock
        self._last_code: dict[str, str] = {}
        self._current: list[LogEntry] = []
        self.entries: list[LogEntry] = []
        # The last arm power event logged, so ON then ON_PARKED is one line.
        self._last_arm_power = None

    def update(self, findings) -> list[LogEntry]:
        """Fold in one diagnostics message. Returns only what is NEW."""
        self._current = [self.entry_for(f) for f in findings]

        now = self._clock()
        new = []
        for entry in self._current:
            if self._last_code.get(entry.subsystem) == entry.code:
                continue
            self._last_code[entry.subsystem] = entry.code
            new.append(self._entry(entry.subsystem, entry.code, entry.level,
                                   {}, now))

        self._keep(new)
        return new

    def note(self, subsystem: str, code: str, level: str = codes.OK,
             **values) -> LogEntry:
        """Log one event, always. Returns the entry.

        No de-duplication, unlike update(): starting the same mission twice is
        two things that happened. The caller logs transitions, not ticks.
        """
        entry = self._entry(subsystem, code, level, values, self._clock())
        self._keep([entry])
        return entry

    def note_power(self, state: str) -> LogEntry | None:
        """Log a camera Pi power state, if it is one worth a line."""
        event = POWER_EVENTS.get(state)
        if event is None:
            return None
        return self.note(codes.SUBSYSTEM_CAMERA_COMPUTER, *event)

    def note_arm_power(self, state: str) -> LogEntry | None:
        """Log an arm power state, if it is worth a line and is news."""
        event = ARM_POWER_EVENTS.get(state)
        if event is None or event == self._last_arm_power:
            return None
        self._last_arm_power = event
        return self.note(codes.SUBSYSTEM_ARM_POWER, *event)

    def _keep(self, entries) -> None:
        self.entries.extend(entries)
        # Keep the tail. An exhibit left running all day must not grow a list
        # widget until the Pi runs out of memory.
        del self.entries[:-self._max_entries]

    def entry_for(self, finding) -> LogEntry:
        """Look the words up locally. contracts section 3 - a code is never
        rendered raw unless the catalog has nothing to say about it, which
        means a node newer than this build is publishing."""
        return self._entry(finding.subsystem, finding.code, finding.level, {})

    def _entry(self, subsystem, code, level, values, at=0.0) -> LogEntry:
        text = self._catalog.get(code) or {}
        title = text.get('title') or code
        if values:
            try:
                title = title.format(**values)
            except (KeyError, IndexError, ValueError):
                pass    # a catalog edit that names a value nobody passes
        return LogEntry(
            subsystem=subsystem,
            code=code,
            level=level,
            title=title,
            detail=text.get('detail') or '',
            manual_page=text.get('manual_page'),
            at=at,
        )

    def worst(self) -> LogEntry | None:
        """The single line the strip shows when it is not expanded.

        max() keeps the first of equals, and assess() reports controllers
        before arm before input, so a tie surfaces the most fundamental
        subsystem rather than an arbitrary one.
        """
        if not self._current:
            return None
        return max(self._current, key=lambda e: SEVERITY.get(e.level, 0))

    @property
    def current(self) -> list[LogEntry]:
        return list(self._current)
