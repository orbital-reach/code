#!/usr/bin/env python3
"""
Print what ROS's own message classes answer to message_probes.py, as JSON.

Run under a sourced ROS, which test_messages.py does for itself:

    source /opt/ros/jazzy/setup.bash && source install/setup.bash
    python3 lite/tests_against_real/dump_real_messages.py

Nothing here makes a node or opens a socket: `wire` is rclpy's serialize and
deserialize, which is what a message goes through between a publisher and a
subscriber, without either.
"""

import importlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import message_probes  # noqa: E402
from rclpy.serialization import deserialize_message, serialize_message  # noqa: E402


def wire(message):
    return deserialize_message(serialize_message(message), type(message))


def main() -> int:
    packages = sorted({package for package, _name, _constants in message_probes.catalog()})
    modules = {package: importlib.import_module(f'{package}.msg') for package in packages}
    for package, module in modules.items():
        if 'lite/standins' in module.__file__:
            raise SystemExit(f'{package}.msg is the stand-in: this must run on real ROS')
    json.dump(message_probes.answers(modules, wire), sys.stdout)
    return 0


if __name__ == '__main__':
    sys.exit(main())
