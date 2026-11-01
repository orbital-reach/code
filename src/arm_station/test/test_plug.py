"""The Matter plug: a missed read is tried again, and every miss says why.

On 2026-10-12 the arm's plug missed two reads four minutes apart and answered
the next in 2.3 s. One miss had cancelled SHUT DOWN, and the log said only
"did not answer". A fake chip-tool here misses a set number of times, then
answers, and records how often it was run. Nothing reaches a real plug.
"""

import pytest

from arm_station.power import plug


class Log:
    def __init__(self):
        self.lines = []

    def info(self, text):
        self.lines.append(('info', text))

    def warn(self, text):
        self.lines.append(('warn', text))

    def error(self, text):
        self.lines.append(('error', text))


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    """The waits between read tries, recorded instead of slept."""
    slept = []
    monkeypatch.setattr(plug, '_wait', slept.append)
    return slept


@pytest.fixture
def chip_tool(tmp_path, monkeypatch):
    """A chip-tool that misses `misses` times (a timed-out session), then
    reads ON. Returns (make, runs) where runs() counts the times it ran."""
    count = tmp_path / 'count'
    count.write_text('0')
    fake = tmp_path / 'chip-tool'
    monkeypatch.setattr(plug, 'CHIP_TOOL', str(fake))
    monkeypatch.setattr(plug, 'CHIP_TOOL_LOCK', tmp_path / 'chip-tool.lock')

    def make(misses):
        fake.write_text(f"""#!/bin/bash
n=$(( $(cat {count}) + 1 )); echo $n > {count}
if [ $n -le {misses} ]; then
  echo "[DIS] OperationalSessionSetup: State change 2 --> 3"
  echo "[CTL] Error on session establishment: CHIP Error 0x00000032: Timeout"
  exit 1
fi
echo "[DMG] Data = true, "
""")
        fake.chmod(0o755)

    return make, lambda: int(count.read_text())


def test_a_plug_that_answers_is_read_once(chip_tool):
    make, runs = chip_tool
    make(0)
    log = Log()
    assert plug.MatterPlug(2, 1, log).is_on() is True
    assert runs() == 1
    assert not [line for line in log.lines if line[0] != 'info']


def test_one_try_is_one_run_and_no_wait(chip_tool, waits):
    """POWER SWITCHES' display read (D-055): a busy plug costs it one run."""
    make, runs = chip_tool
    make(plug.READ_TRIES + 5)
    log = Log()
    assert plug.MatterPlug(2, 1, log).is_on(tries=1) is None
    assert runs() == 1 and waits == []
    assert 'read 1 of 1' in log.lines[0][1]


def test_a_missed_read_is_tried_again(chip_tool):
    make, runs = chip_tool
    make(plug.READ_TRIES - 1)
    log = Log()
    assert plug.MatterPlug(2, 1, log).is_on() is True
    assert runs() == plug.READ_TRIES
    assert [level for level, _ in log.lines] == ['warn'] * (plug.READ_TRIES - 1) + ['info']


def test_a_plug_that_never_answers_is_none_after_every_try(chip_tool):
    make, runs = chip_tool
    make(plug.READ_TRIES + 5)
    log = Log()
    assert plug.MatterPlug(2, 1, log).is_on() is None
    assert runs() == plug.READ_TRIES
    assert log.lines[-1] == ('error', 'the plug (Matter node 2) did not answer')


def test_every_miss_says_why(chip_tool):
    """chip-tool's own last lines, uncoloured, so the next miss is diagnosable."""
    make, _ = chip_tool
    make(1)
    log = Log()
    plug.MatterPlug(2, 1, log).is_on()
    warned = [text for level, text in log.lines if level == 'warn']
    assert len(warned) == 1
    assert 'read 1 of' in warned[0] and 'CHIP Error 0x00000032: Timeout' in warned[0]


def test_the_tail_is_the_last_lines_without_colour():
    output = '\x1b[0;32mone\x1b[0m\n\ntwo\nthree\n'
    assert plug.tail(output, lines=2) == 'two | three'
    assert plug.tail('') == '(no output)'


# --- a busy plug (2026-10-13) --------------------------------------------------

def test_the_tries_wait_longer_each_time(chip_tool, waits):
    """A busy plug held its handshake >= 32 s; tries 0.4 s apart all hit it."""
    make, runs = chip_tool
    make(plug.READ_TRIES + 5)
    assert plug.MatterPlug(1, 1, Log()).is_on() is None
    assert waits == list(plug.READ_WAITS_S)
    assert sum(plug.READ_WAITS_S) >= 60


def test_an_answer_ends_the_waiting(chip_tool, waits):
    make, runs = chip_tool
    make(1)
    assert plug.MatterPlug(1, 1, Log()).is_on() is True
    assert waits == [plug.READ_WAITS_S[0]]


def test_a_busy_plug_says_it_was_busy(tmp_path, monkeypatch):
    fake = tmp_path / 'chip-tool'
    fake.write_text('#!/bin/bash\n'
                    'echo "[DL] System Layer shutdown"\n'
                    'echo "[TOO] Run command failure: src/protocols/secure_channel/'
                    'CASESession.cpp:2345: CHIP Error 0x000000DB: The Resource is busy '
                    'and cannot process the request"\nexit 1\n')
    fake.chmod(0o755)
    monkeypatch.setattr(plug, 'CHIP_TOOL', str(fake))
    monkeypatch.setattr(plug, 'CHIP_TOOL_LOCK', tmp_path / 'chip-tool.lock')
    log = Log()
    assert plug.MatterPlug(1, 1, log).is_on() is None
    assert all('0x000000DB' in text for level, text in log.lines if level == 'warn')

