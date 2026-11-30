#!/usr/bin/env python3
"""The twin: a render-only copy of the arm, for the station's SIMULATION views.

The exhibit runs the mock arm, and later the real one, and neither renders a
camera. The station's CAMERAS / SIMULATION switch still has to show the
enclosure's simulated views (D-019), so while it is on SIMULATION the station
starts a second, private Gazebo - this - that holds a copy of the arm and
nothing else to do. `twin_follower.py` copies `/joint_states` into it, and its
cameras publish the same `/cameras/sim_*` topics a full sim would.

**A twin, not a simulator.** Nothing in it is physics that anyone reads:

- **No collisions on the arm.** The twin's joints start at zero, and at zero
  this arm stands straight up through the 0.45 m ceiling - it reaches 0.478 m.
  With collisions it spawned wedged in the ceiling and every joint stopped
  short of its target (measured 2026-09-30); without them it tracks exactly.
  A mirror has nothing to bump into anyway: where the real arm is, is the
  answer, even if that is somewhere the sim would have refused.
- **No ros2_control.** gz_ros2_control would start a second controller_manager
  on the station's ROS graph, next to the real one. One
  JointPositionController per joint instead, fed over Gazebo's own transport,
  so the twin publishes nothing into ROS except its camera bridges.
- **No gravity, and a 10 ms step.** The controllers command velocity, so the
  arm goes where it is told within a step; gravity would only be something
  for them to fight, and the sim's 1 ms step buys accuracy a mirror does not
  need at ten times the cost.

Usage:
    twin_description.py urdf [--end-effector E] [--wrist-camera W]
                             [--camera-mount M] [--lidar-mount L]
                             [--magnet-mount G]
    twin_description.py world --from arm_world.sdf -o arm_world_twin.sdf

The launch file runs the first. CMake runs the second at build time: XML
launch cannot hand an SDF document to gz_server as a parameter (it goes
through yaml.safe_load and fails), which is why every world here is a built
file.
"""

import argparse
import os
import re
import sys
import xml.etree.ElementTree as ET

# Where the follower publishes each joint's target, and where the twin's
# controllers listen. Written here once; the follower imports it.
COMMAND_PREFIX = '/twin/'

# While a scene's block is held, twin_scene.py publishes here how far open
# the gripper's driven joint must at least stay - the block's width - so the
# twin's jaws stop on the block instead of closing through it (D-038). NaN
# when nothing is held. Both grippers drive HOLD_JOINT, closed at its lower
# limit, so "at least" is always "no further closed than".
HOLD_TOPIC = COMMAND_PREFIX + 'gripper_hold'
HOLD_JOINT = 'gripper_joint'

# JointPositionController in velocity mode: it commands the velocity that
# closes the error in one step, capped by the joint's own velocity limit -
# the same limit the real arm moves under, so the twin keeps up with it.
CONTROLLER = 'gz-sim-joint-position-controller-system'
CONTROLLER_NAME = 'gz::sim::systems::JointPositionController'
CONTROLLER_PARAMS = (('use_velocity_commands', 'true'),
                     ('p_gain', '20'), ('i_gain', '0'), ('d_gain', '0'),
                     ('cmd_max', '10'), ('cmd_min', '-10'))

TWIN_STEP_S = '0.01'

# The sim bracket's links, drawn on no arm the station flies: the twin kept
# the bracket only so the sim_wrist view had somewhere to sit (D-038), and
# the real arm has none. Undrawn, the twin's gripper looked like the real
# one, without a green board beside it (asked 2026-10-15). Since 2026-11-28
# the twin wears the real arm's printed plate instead (--wrist-camera), the
# same link names drawn from the operator's CAD: those are kept, and only
# the bracket's boxes are hidden, if a twin is asked for the bracket.
HIDDEN_LINKS = ('wrist_camera_mount_base', 'wrist_camera_link')
PRINTED_MESHES = '/meshes/arm_end/'


def _is_the_bracket(link) -> bool:
    """Return True for a HIDDEN_LINKS link drawn as the bracket, not the printed plate."""
    meshes = [m.get('filename', '') for m in link.iter('mesh')]
    return not any(PRINTED_MESHES in m for m in meshes)


def command_topic(joint: str) -> str:
    return f'{COMMAND_PREFIX}{joint}'


def movable_joints(root) -> list:
    """Every joint that moves, mimics included, in document order."""
    return [joint.get('name') for joint in root.findall('joint')
            if joint.get('type') not in ('fixed', None)]


def mimics(root) -> dict:
    """{follower joint: (leader joint, multiplier, offset)}."""
    found = {}
    for joint in root.findall('joint'):
        mimic = joint.find('mimic')
        if mimic is not None:
            found[joint.get('name')] = (mimic.get('joint'),
                                        float(mimic.get('multiplier', 1.0)),
                                        float(mimic.get('offset', 0.0)))
    return found


def twin_urdf(urdf: str) -> str:
    """Turn the sim's robot description into the twin's. See the docstring.

    Each mimic joint gets a controller of its own rather than being left to
    Gazebo's mimic constraint: the follower works out their targets from the
    URDF, which is simpler than depending on how a given gz release treats
    <mimic> with nothing driving the leader.
    """
    root = ET.fromstring(urdf)
    for block in root.findall('ros2_control'):
        root.remove(block)
    for gazebo in root.findall('gazebo'):
        for plugin in gazebo.findall('plugin'):
            if 'gz_ros2_control' in (plugin.get('filename') or ''):
                gazebo.remove(plugin)
    for link in root.findall('link'):
        for collision in link.findall('collision'):
            link.remove(collision)
        if link.get('name') in HIDDEN_LINKS and _is_the_bracket(link):
            for visual in link.findall('visual'):
                link.remove(visual)

    gazebo = ET.SubElement(root, 'gazebo')
    for joint in movable_joints(root):
        plugin = ET.SubElement(gazebo, 'plugin', filename=CONTROLLER,
                               name=CONTROLLER_NAME)
        ET.SubElement(plugin, 'joint_name').text = joint
        ET.SubElement(plugin, 'topic').text = command_topic(joint)
        for tag, value in CONTROLLER_PARAMS:
            ET.SubElement(plugin, tag).text = value
    return ET.tostring(root, encoding='unicode')


# The twin's lighting (D-050): almost no ambient light and a fill light
# opposite the sun, in place of Gazebo's default ambient of 0.4, so block
# code can make a night that is dark - the ambient light cannot be changed
# while Gazebo runs, the two lights can (sim_scenes.LIGHTS). Chosen by
# frames from a twin camera, 2026-10-28: the default world averaged 188 by
# day; ambient 0.02 with a 0.55 fill, 208 by day and 32 at night (0.4 ambient
# with the sun dimmed: still 99). 0.45 here, for a day nearer today's.
TWIN_AMBIENT = 0.02
FILL_LEVEL = 0.45
FILL_DIRECTION = (0.6, -0.3, -0.75)
TWIN_LIGHTING = f'''
    <scene>
      <ambient>{TWIN_AMBIENT} {TWIN_AMBIENT} {TWIN_AMBIENT} 1</ambient>
      <background>0.7 0.7 0.7 1</background>
    </scene>
    <light type="directional" name="fill">
      <cast_shadows>false</cast_shadows>
      <pose>0 0 10 0 0 0</pose>
      <diffuse>{FILL_LEVEL} {FILL_LEVEL} {FILL_LEVEL} 1</diffuse>
      <specular>0 0 0 1</specular>
      <direction>{' '.join(f'{v:g}' for v in FILL_DIRECTION)}</direction>
    </light>
'''


def twin_world(world: str) -> str:
    """The sim's world - walls and all - without gravity or contact reports,
    lit for block code's day and night (TWIN_LIGHTING)."""
    world, gravity = re.subn(r'<gravity>[^<]*</gravity>',
                             '<gravity>0 0 0</gravity>', world)
    world, step = re.subn(r'<max_step_size>[^<]*</max_step_size>',
                          f'<max_step_size>{TWIN_STEP_S}</max_step_size>', world)
    if gravity != 1 or step != 1:
        # A world that no longer says either would give a twin that falls
        # over, or costs ten times what it should - quietly.
        raise ValueError(f'arm_world changed shape: {gravity} gravity and '
                         f'{step} max_step_size elements, expected one each')
    # Either order: xacro writes the attributes sorted, the source does not.
    world, suns = re.subn(r'(\s*<light (?:name="sun" type="directional"|'
                          r'type="directional" name="sun")>)',
                          lambda m: TWIN_LIGHTING + m.group(1), world)
    if suns != 1 or '<scene>' in world.replace(TWIN_LIGHTING, ''):
        raise ValueError(f'arm_world changed shape: {suns} suns, expected one, '
                         'and no <scene> of its own')
    return re.sub(r'\s*<plugin filename="gz-sim-contact-system"[^>]*?(/>|>.*?</plugin>)',
                  '', world, flags=re.S)


ENCLOSURE_MODEL = 'enclosure'


def enclosure_sdf(world: str) -> str:
    """The world's enclosure as an SDF document of its own (D-050), for
    twin_scene to put back after block code took the walls away. '' if the
    world has none."""
    match = re.search(r'<model name="%s">.*?</model>' % ENCLOSURE_MODEL, world, re.S)
    version = re.search(r'<sdf version="([^"]+)"', world)
    if match is None:
        return ''
    return (f'<?xml version="1.0"?><sdf version="{version.group(1) if version else "1.9"}">'
            f'{match.group(0)}</sdf>')


def _share(package: str) -> str:
    from ament_index_python.packages import get_package_share_directory
    return get_package_share_directory(package)


def build_urdf(end_effector: str, camera_mount: str,
               lidar_mount: str = 'none', magnet_mount: str = 'none',
               wrist_camera: str = 'none') -> str:
    import xacro
    doc = xacro.process_file(
        os.path.join(_share('arm_description'), 'urdf', 'arm.urdf.xacro'),
        mappings={'hardware_plugin': 'gz_ros2_control/GazeboSimSystem',
                  'end_effector': end_effector,
                  'camera_mount': camera_mount,
                  'wrist_camera': wrist_camera,
                  'lidar_mount': lidar_mount,
                  'magnet_mount': magnet_mount,
                  'sim_cameras': 'enclosure'})
    return twin_urdf(doc.toxml())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='twin_description.py')
    parser.add_argument('what', choices=('urdf', 'world'))
    parser.add_argument('--end-effector', default='adaptive_gripper')
    # The real arm's plate, and no sim bracket: as the station's arm
    # (scripts/arm_stack.sh). The bracket is still there to ask for.
    parser.add_argument('--wrist-camera', default='arducam_flange')
    parser.add_argument('--camera-mount', default='none')
    parser.add_argument('--lidar-mount', default='none')
    parser.add_argument('--magnet-mount', default='none')
    parser.add_argument('--from', dest='source', help='world: the sim world to derive from')
    parser.add_argument('-o', dest='output', help='world: where to write the twin world')
    args = parser.parse_args(argv)
    if args.what == 'urdf':
        sys.stdout.write(build_urdf(args.end_effector, args.camera_mount,
                                    args.lidar_mount, args.magnet_mount,
                                    args.wrist_camera))
        return 0
    if not args.source or not args.output:
        parser.error('world needs --from and -o')
    with open(args.source, encoding='utf-8') as source:
        world = twin_world(source.read())
    with open(args.output, 'w', encoding='utf-8') as output:
        output.write(world)
    return 0


if __name__ == '__main__':
    sys.exit(main())
