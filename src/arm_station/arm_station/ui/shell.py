"""Window assembly.

One set of views, two possible arrangements. A trailer with two monitors gets
two windows; a trailer with one gets both views side by side in a single
window. Because the views are plain widgets, that is a config flip rather than
a second implementation.
"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QMainWindow, QSplitter, QStackedWidget, QWidget

from arm_station.ui.splash import SplashScreen
from arm_station.ui.views import CamerasView, OpsView


class StationWindow(QMainWindow):
    """A window showing its splash until the stack reports ready."""

    def __init__(self, title: str, content: QWidget, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)

        self.splash = SplashScreen()
        self._stack = QStackedWidget()
        self._stack.addWidget(self.splash)
        self._stack.addWidget(content)
        self.setCentralWidget(self._stack)
        self.resize(1280, 800)

    def set_ready(self, ready: bool) -> None:
        self._stack.setCurrentIndex(1 if ready else 0)

    @property
    def showing_splash(self) -> bool:
        return self._stack.currentIndex() == 0


class ShellController:

    def __init__(self, layout: str = 'two_window', arm_view_side: str = 'left',
                 mission_store=None, contract=None, scheme=None,
                 cameras=()):
        self.layout = layout
        self.cameras_view = CamerasView(cameras)
        self.ops_view = OpsView(arm_view_side=arm_view_side,
                                mission_store=mission_store,
                                contract=contract, scheme=scheme)
        self.windows = self._build(layout)

    def _build(self, layout: str) -> list[StationWindow]:
        if layout == 'single_window':
            split = QSplitter(Qt.Horizontal)
            split.addWidget(self.cameras_view)
            split.addWidget(self.ops_view)
            split.setSizes([700, 900])
            return [StationWindow('Arm Station', split)]

        return [
            StationWindow('Arm Station - Cameras', self.cameras_view),
            StationWindow('Arm Station - Operations', self.ops_view),
        ]

    def set_ready(self, ready: bool) -> None:
        for window in self.windows:
            window.set_ready(ready)

    def apply_findings(self, findings) -> None:
        self.ops_view.apply_findings(findings)

    def show_all(self) -> None:
        for window in self.windows:
            window.show()
