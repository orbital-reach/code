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
