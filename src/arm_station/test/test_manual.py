"""
The teachers' manual, opened from the mission list's OPTIONS (2026-12-01).

manual.py opens the copy that the manual's install-offline.sh builds on this
computer, as its desktop icon does, and the website where there is none.
The OPTIONS line asks for the PIN first: a browser is a way off the station.
"""
import subprocess

import pytest

from arm_station import manual
from arm_station.missions.store import MissionStore


class FakePopen:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def __call__(self, command, **kwargs):
        if self.fail:
            raise OSError('no such file')
        self.calls.append((command, kwargs))


def built(tmp_path):
    index = tmp_path / 'arm_manual' / 'site' / 'index.html'
    index.parent.mkdir(parents=True)
    index.write_text('<html></html>')
    return tmp_path / 'arm_manual'


def test_the_copy_built_here_is_opened_where_there_is_one(tmp_path):
    folder = built(tmp_path)
    popen = FakePopen()
    where = manual.open_manual(folder, popen=popen, which=lambda name: '/usr/bin/' + name)
    assert where == manual.OFFLINE
    ((command, kwargs),) = popen.calls
    assert command == ['/usr/bin/xdg-open', (folder / 'site' / 'index.html').as_uri()]
    # Its own session: the browser is the teacher's, and outlives the station.
    assert kwargs['start_new_session'] is True
    assert kwargs['stdout'] == kwargs['stderr'] == subprocess.DEVNULL


def test_the_website_is_opened_where_no_copy_was_built(tmp_path):
    popen = FakePopen()
    where = manual.open_manual(tmp_path / 'arm_manual', popen=popen,
                               which=lambda name: '/usr/bin/' + name)
    assert where == manual.ONLINE
    assert popen.calls[0][0] == ['/usr/bin/xdg-open', manual.WEBSITE]


def test_a_manual_folder_without_its_build_is_not_a_copy(tmp_path):
    (tmp_path / 'arm_manual' / 'docs').mkdir(parents=True)
    assert manual.manual_address(tmp_path / 'arm_manual') == (manual.WEBSITE, manual.ONLINE)


def test_nothing_to_open_it_with_is_said_not_raised(tmp_path):
    folder = built(tmp_path)
    assert manual.open_manual(folder, popen=FakePopen(), which=lambda name: None) is None
    assert manual.open_manual(folder, popen=FakePopen(fail=True),
                              which=lambda name: '/usr/bin/' + name) is None


def test_the_default_place_is_beside_arm_ws():
    """docs/manual-repo.md: ~/arm_manual, the path both repos name."""
    from pathlib import Path
    assert manual.MANUAL_DIR == Path.home() / 'arm_manual'


# --- the OPTIONS line ---------------------------------------------------------------

@pytest.fixture
def view(tmp_path, qapp):
    from arm_station.ui.mission_view import MissionView
    return MissionView(MissionStore(tmp_path / 'missions', seed_dir=tmp_path / 'no_seeds'))


@pytest.mark.parametrize('where, text', [
    (manual.OFFLINE, 'MANUAL_OPENED_TEXT'),
    (manual.ONLINE, 'MANUAL_ONLINE_TEXT'),
    (None, 'MANUAL_FAILED_TEXT')])
def test_options_opens_it_and_says_which(view, monkeypatch, where, text):
    from arm_station.ui import mission_view as mv
    action = view.manual_action
    assert action in view.options_menu.actions() and action.text() == mv.MANUAL_TEXT
    opened = []
    monkeypatch.setattr(mv.manual, 'open_manual', lambda: opened.append(1) or where)
    action.trigger()
    assert opened == [1]
    assert not view.undo_strip.isHidden() and view.undo_label.text() == getattr(mv, text)
    assert view.undo_button.isHidden()


def test_without_the_pin_nothing_opens(view, monkeypatch):
    from arm_station.ui import mission_view as mv
    asked, opened = [], []
    monkeypatch.setattr(mv.pin_dialog, 'require',
                        lambda parent, what: asked.append(what) or False)
    monkeypatch.setattr(mv.manual, 'open_manual', lambda: opened.append(1) or manual.OFFLINE)
    view.manual_action.trigger()
    assert asked == ["open the teachers' manual"] and opened == []
    assert view.undo_strip.isHidden()
