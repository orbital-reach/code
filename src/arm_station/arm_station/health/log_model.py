"""Turning a 2 Hz diagnostics stream into something a child can read.

The supervisor publishes every half second whether or not anything changed.
Rendering that as it arrives would scroll a wall of identical lines past a
seven-year-old, so the model keeps a line only when a subsystem's code
actually CHANGES. What is on screen is then a history of events rather than a
history of ticks.

No Qt in here. The widget renders what this decides; it decides nothing.
"""

from dataclasses import dataclass

from arm_station.health import codes

# Worst-first ordering for "what is wrong right now". STALE outranks WARN: a
# subsystem that has gone silent is a bigger deal than one reporting a state
# it chose, like the stop button being on.
SEVERITY = {codes.OK: 0, codes.WARN: 1, codes.STALE: 2, codes.ERROR: 3}

MAX_ENTRIES = 50


@dataclass(frozen=True)
class LogEntry:
    subsystem: str
    code: str
    level: str
    title: str
    detail: str
    manual_page: int | None


class LogModel:

    def __init__(self, catalog=None, max_entries: int = MAX_ENTRIES):
        self._catalog = codes.load_catalog() if catalog is None else catalog
        self._max_entries = max_entries
        self._last_code: dict[str, str] = {}
        self._current: list[LogEntry] = []
        self.entries: list[LogEntry] = []

    def update(self, findings) -> list[LogEntry]:
        """Fold in one diagnostics message. Returns only what is NEW."""
        self._current = [self.entry_for(f) for f in findings]

        new = []
        for entry in self._current:
            if self._last_code.get(entry.subsystem) == entry.code:
                continue
            self._last_code[entry.subsystem] = entry.code
            new.append(entry)

        self.entries.extend(new)
        # Keep the tail. An exhibit left running all day must not grow a list
        # widget until the Pi runs out of memory.
        del self.entries[:-self._max_entries]
        return new

    def entry_for(self, finding) -> LogEntry:
        """Look the words up locally. contracts section 3 - a code is never
        rendered raw unless the catalog has nothing to say about it, which
        means a node newer than this build is publishing."""
        text = self._catalog.get(finding.code) or {}
        return LogEntry(
            subsystem=finding.subsystem,
            code=finding.code,
            level=finding.level,
            title=text.get('title') or finding.code,
            detail=text.get('detail') or '',
            manual_page=text.get('manual_page'),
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
