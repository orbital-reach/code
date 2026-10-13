"""Headless Qt for the test suite.

GUI verification under WSLg is expensive and rationed, so nearly everything has
to be provable with no display at all. Setting the platform here, before any Qt
import, is what makes that true for the whole suite.
"""

import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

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
