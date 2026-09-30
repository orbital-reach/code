"""Which joints the arm has, and which color each one is. No Qt, no rclpy.

The "Pick a joint" buttons need two things the station does not own:

- **the joint list**, read from `/robot_description` - the URDF that
  `robot_state_publisher` latches and RViz already draws from - rather than
  typed into a scheme, so a 5-DOF or 7-DOF arm grows or loses buttons with no
  edit here;
- **the colors**, read from `arm_teleop/config/joint_colors.yaml`, the same
  file `arm_teleop/joint_highlight.py` tints the arm with in RViz. A child
  matching the orange button to the orange link is the entire feature, so
  there is exactly one copy of the palette.

**Both are by position in the chain.** `arm_joints` walks `BASE_LINK` ->
`TIP_LINK` keeping the revolute and continuous joints, which is the walk
`cartesian_teleop` and `joint_highlight` make with the same filter. Color `i`
is joint `i`. If the two walks disagreed, a button would light one color and
the arm another, silently - so `test_joint_picker.py` runs both on the real
URDF, and holds `TIP_LINK` against the launch files' `tip_link` default.

The URDF arriving as XML in a `std_msgs/String` is ROS's own convention for
`/robot_description`, not structure this repo chose to encode - invariant 2
is about what the station *publishes*.
"""

import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

# The chain the teleop nodes are launched with. robot.launch.xml and
# sim_teleop.launch.xml pass tip_link:=tcp; test_joint_picker.py asserts
# that stays true.
BASE_LINK = 'base_link'
TIP_LINK = 'tcp'
MOVABLE = ('revolute', 'continuous')

PALETTE_PACKAGE = 'arm_teleop'
PALETTE_RELATIVE = Path('config') / 'joint_colors.yaml'


class JointsError(ValueError):
    """A description or palette this build cannot read."""


def arm_joints(urdf_xml: str, base: str = BASE_LINK, tip: str = TIP_LINK) -> list:
    """The chain's movable joint names, base first.

    Walks tip -> base through each link's one parent joint, which is
    unambiguous where walking down from the base is not - the gripper
    branches. Same direction `cartesian_teleop.chain_joints` walks.
    """
    try:
        root = ET.fromstring(urdf_xml)
    except ET.ParseError as error:
        raise JointsError(f'the robot description is not XML: {error}') from error

    parent_joint = {}
    for joint in root.findall('joint'):
        child, parent = joint.find('child'), joint.find('parent')
        if child is None or parent is None:
            continue
        parent_joint[child.get('link')] = (joint.get('name'), joint.get('type'),
                                           parent.get('link'))

    names, link = [], tip
    while link != base:
        if link not in parent_joint:
            raise JointsError(
                f"no path from '{tip}' up to '{base}': link '{link}' has no "
                'parent joint')
        name, kind, link = parent_joint[link]
        if kind in MOVABLE:
            names.append(name)
    names.reverse()
    return names


def palette_path(share_dir=None) -> Path:
    """Locate `joint_colors.yaml`, the way `contract.contract_path` does."""
    if share_dir is not None:
        return Path(share_dir) / PALETTE_RELATIVE
    try:
        from ament_index_python.packages import get_package_share_directory
        share = get_package_share_directory(PALETTE_PACKAGE)
    except Exception as error:                       # noqa: BLE001
        raise JointsError(
            f'cannot find the {PALETTE_PACKAGE} package: {error}') from error
    return Path(share) / PALETTE_RELATIVE


def load_palette(share_dir=None) -> list:
    """The palette as '#RRGGBB' strings, in chain order. Never empty."""
    path = palette_path(share_dir)
    try:
        data = yaml.safe_load(path.read_text(encoding='utf-8')) or {}
    except (OSError, yaml.YAMLError) as error:
        raise JointsError(f'{path} cannot be read: {error}') from error
    colors = []
    for raw in data.get('colors') or []:
        text = str(raw).strip()
        if (len(text) != 7 or not text.startswith('#')
                or any(c not in '0123456789abcdefABCDEF' for c in text[1:])):
            raise JointsError(f'{path}: {text!r} is not a #RRGGBB color')
        colors.append(text.upper())
    if not colors:
        raise JointsError(f'{path} names no colors')
    return colors


def color_for(index: int, palette) -> str:
    """Joint `index`'s color. Wraps, exactly as joint_highlight does."""
    return palette[index % len(palette)]
