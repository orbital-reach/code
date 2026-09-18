"""Entry point for the operator station.

    ros2 run arm_station station
    ros2 run arm_station station --layout single_window
    ros2 run arm_station station --no-ros      # UI only, no ROS connection
"""

import argparse
import sys

from PyQt5.QtWidgets import QApplication

from arm_station.config import ARM_VIEW_SIDES, LAYOUTS, load_config
from arm_station.ui.shell import ShellController
from arm_station.ui.theme import load_stylesheet


def _parse_args(argv):
    parser = argparse.ArgumentParser(prog='station', description='Arm operator station.')
    parser.add_argument('--layout', choices=LAYOUTS)
    parser.add_argument('--arm-view-side', choices=ARM_VIEW_SIDES)
    parser.add_argument('--no-ros', action='store_true',
                        help='run the interface without connecting to ROS')
    args, _ = parser.parse_known_args(argv)
    return args


def main(argv=None) -> int:
    args = _parse_args(list(sys.argv[1:] if argv is None else argv))

    config = load_config()
    if args.layout:
        config['layout'] = args.layout
    if args.arm_view_side:
        config['arm_view_side'] = args.arm_view_side

    # Only the program name: ros2 run appends --ros-args, which Qt would reject.
    app = QApplication([sys.argv[0]])
    app.setApplicationName('Arm Station')
    app.setStyleSheet(load_stylesheet())

    shell = ShellController(layout=config['layout'],
                            arm_view_side=config['arm_view_side'])
    shell.show_all()

    bridge = None
    if not args.no_ros:
        from arm_station.ros.bridge import StationBridge
        bridge = StationBridge()
        bridge.ready_changed.connect(shell.set_ready)
        bridge.start()

    try:
        return app.exec_()
    finally:
        if bridge is not None:
            bridge.stop()


if __name__ == '__main__':
    sys.exit(main())
