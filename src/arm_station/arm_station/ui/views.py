"""The two top-level views.

P0 ships their layout skeleton with placeholder panels; later phases fill the
panels in. Neither view knows anything about the window containing it, which is
what lets the same widgets serve both the two-monitor and one-monitor layouts.
"""

from PyQt5.QtCore import pyqtSignal, Qt
from PyQt5.QtWidgets import QPushButton, QSplitter, QVBoxLayout, QWidget

from arm_station.health import codes
from arm_station.health.log_model import short_name
from arm_station.ui.arm_view import ArmViewDrawer
from arm_station.ui.camera_view import DEFAULT_GRID_SLOTS, CamerasPanel
from arm_station.ui.control_panel import ControlPanel
from arm_station.ui.log_strip import LogStrip
from arm_station.ui.mission_panel import MissionPanel
from arm_station.ui.rviz_view import EmbeddedRvizView
from arm_station.ui.shutdown_page import ShutdownButton


class CamerasView(QWidget):

    def __init__(self, cameras=(), grid_slots=None, parent=None):
        super().__init__(parent)
        self.setObjectName('camerasView')

        # P4. The panel owns both the grid and the strip, because a tile
        # moves between them and splitting that across two widgets would put
        # the ownership question in the window.
        self.panel = CamerasPanel(
            cameras, grid_slots if grid_slots is not None else DEFAULT_GRID_SLOTS)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.panel, 1)

    def set_frame(self, camera_id, image) -> None:
        self.panel.set_frame(camera_id, image)

    def apply_liveness(self, liveness) -> None:
        self.panel.apply_liveness(liveness)

    def set_camera_pi_power(self, state) -> None:
        self.panel.set_camera_pi_power(state)


# The lidar's point cloud is in the ARM VIEW (docs/lidar.md section 10), so
# the button that starts it over is too.
LIDAR_CLEAR_TEXT = 'CLEAR SCAN'
LIDAR_CLEAR_TOOLTIP = 'Forget the lidar\'s points and start a new scan'


class OpsView(QWidget):

    # Asks the lidar's cloud_builder to start over. Only asks: the cloud in
    # the ARM VIEW emptying is the answer.
    lidar_clear_requested = pyqtSignal()

    def __init__(self, arm_view_side='left', mission_store=None,
                 contract=None, scheme=None, arm_body=None, parent=None):
        super().__init__(parent)
        self.setObjectName('opsView')
        self.arm_view_side = arm_view_side

        # The real rviz2, adopted into the panel (D-018). It starts nothing
        # until station_app calls start() on the first ready, and under a
        # non-X11 platform - every test - it only says it needs X11.
        # Injectable so a test can hand the drawer something lighter.
        self.arm_body = arm_body if arm_body is not None else EmbeddedRvizView()
        self.arm_panel = ArmViewDrawer(self.arm_body, side=arm_view_side)
        # Shown only while a lidar cloud exists: with no lidar it would be a
        # button that does nothing, which is worse than no button.
        self.lidar_clear_button = QPushButton(LIDAR_CLEAR_TEXT)
        self.lidar_clear_button.setObjectName('lidarClear')
        self.lidar_clear_button.setToolTip(LIDAR_CLEAR_TOOLTIP)
        self.lidar_clear_button.setVisible(False)
        self.lidar_clear_button.clicked.connect(self.lidar_clear_requested)
        self.arm_panel.add_header_widget(self.lidar_clear_button)
        # P2. Takes the store rather than opening one itself, so a test can
        # hand it a tmp_path and station_app can decide what happens when the
        # real data directory is unusable.
        self.mission_panel = MissionPanel(mission_store)
        # SHUT DOWN (D-025): the window's top-right corner, which is the
        # mission pane's while the arm view is on the left.
        self.shutdown_button = ShutdownButton()
        self.mission_panel.set_corner(self.shutdown_button)
        # P3. Added as its own row rather than taking the ARM VIEW slot,
        # which is where the RViz embed lives (D-018).
        self.control_panel = ControlPanel(contract, scheme)
        self.log_panel = LogStrip()
        # Where a mission is, in the log, so the history reads as a story:
        # which mission, which step, and when it was finished.
        self.mission_panel.mission_started.connect(
            lambda mission: self.log_panel.note(
                codes.SUBSYSTEM_MISSION, codes.MISSION_STARTED,
                mission=short_name(mission.name)))
        self.mission_panel.step_changed.connect(self._log_step)
        self.mission_panel.mission_completed.connect(
            lambda _mission: self.log_panel.note(
                codes.SUBSYSTEM_MISSION, codes.MISSION_COMPLETE))

        self.split = QSplitter(Qt.Horizontal)
        if arm_view_side == 'left':
            self.split.addWidget(self.arm_panel)
            self.split.addWidget(self.mission_panel)
        else:
            self.split.addWidget(self.mission_panel)
            self.split.addWidget(self.arm_panel)
        self.split.setSizes([500, 500])
        # A retracted drawer must not be dragged back open by the splitter,
        # and must not be stretched when the window grows.
        self.split.setCollapsible(0, False)
        self.split.setCollapsible(1, False)
        self.arm_panel.retracted_changed.connect(self._on_arm_view_retracted)

        # A splitter rather than fixed heights so an operator can decide how
        # much of the screen the controls get. The views are the same widgets
        # in either window layout, so this cannot be a window-level choice.
        self.rows = QSplitter(Qt.Vertical)
        self.rows.addWidget(self.split)
        self.rows.addWidget(self.control_panel)
        self.rows.setSizes([330, 350])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)
        layout.addWidget(self.rows, 1)
        layout.addWidget(self.log_panel)

    def set_lidar_available(self, available: bool) -> None:
        """Show CLEAR SCAN while something publishes the lidar's cloud."""
        self.lidar_clear_button.setVisible(bool(available))

    def _on_arm_view_retracted(self, retracted: bool) -> None:
        """Give the freed width to the mission panel, and take it back.

        A splitter keeps its old sizes when a child shrinks, which would
        leave a blank column where the arm view used to be. Restoring puts
        the panels back at even width rather than at whatever the operator
        last dragged them to - remembering that is a preference, and
        preferences live in config.py, not here.
        """
        arm_at = 0 if self.arm_view_side == 'left' else 1
        total = sum(self.split.sizes()) or 1000
        if retracted:
            sizes = [0, 0]
            sizes[arm_at] = self.arm_panel.width()
            sizes[1 - arm_at] = max(total - self.arm_panel.width(), 1)
        else:
            sizes = [total // 2, total // 2]
        self.split.setSizes(sizes)

    def _log_step(self, index: int) -> None:
        mission = self.mission_panel.mission
        if mission is None:
            return
        self.log_panel.note(codes.SUBSYSTEM_MISSION, codes.MISSION_STEP,
                            step=index + 1, steps=len(mission.steps))

    def apply_findings(self, findings) -> None:
        self.log_panel.apply_findings(findings)
