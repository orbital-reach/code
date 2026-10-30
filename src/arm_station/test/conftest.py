"""Headless Qt for the test suite.

GUI verification under WSLg is expensive and rationed, so nearly everything has
to be provable with no display at all. Setting the platform here, before any Qt
import, is what makes that true for the whole suite.
"""

import os
from pathlib import Path
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

# arm_vision from this checkout, never the installed copy: arm_station's
# objects import it (objects/model.py), and it installs as a copy, so the
# first import would otherwise fix the installed one for the whole run
# (CLAUDE.md's trap table, the arm_station row).
VISION_SRC = Path(__file__).resolve().parents[2] / 'arm_vision'
if str(VISION_SRC) not in sys.path:
    sys.path.insert(0, str(VISION_SRC))

import pytest  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope='session')
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(autouse=True)
def pin_answered(monkeypatch):
    """Every test is let past the PIN (D-032), and none reads the real one.

    A protected action would otherwise open a dialog and wait for a person.
    test_pin.py tests the PIN itself, against a PIN file in tmp_path.
    """
    from arm_station.ui import pin_dialog
    monkeypatch.setattr(pin_dialog, 'require', lambda parent, what: True)
