#!/usr/bin/env python3
"""
Write the boxes teleop's self check uses for the myCobot's own links.

Two boxes around each mesh in arm_description/meshes/mycobot_280/, in the
mesh's own frame (arm_teleop.mesh_boxes), a round part of a mesh in
mesh_boxes.STARS as a star of turned boxes, keyed by the mesh's package URI as
the description names it, into src/arm_teleop/config/self_collision_boxes.yaml.
Teleop places them by the link's <visual> origin, so they follow the mesh
wherever the description puts it.

  scripts/self_collision_boxes.py           write the file
  scripts/self_collision_boxes.py --check   say whether the file is current

Reads the meshes only. Moves nothing and talks to nothing.
"""
import argparse
import os
import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'src' / 'arm_teleop'))

from arm_teleop import mesh_boxes  # noqa: E402
assert str(REPO / 'src' / 'arm_teleop') in mesh_boxes.__file__, mesh_boxes.__file__
import yaml  # noqa: E402

MESHES = REPO / 'src' / 'arm_description' / 'meshes' / 'mycobot_280'
OUT = REPO / 'src' / 'arm_teleop' / 'config' / 'self_collision_boxes.yaml'
HEADER = """\
# The boxes teleop's self check (cartesian_teleop.LinkHull.check_self) uses
# for the myCobot's own links, in place of their collision boxes, which are
# not where the meshes are (docs/arm-end.md s7). Two boxes around each mesh,
# in the mesh's own frame, metres, rounded outward to 0.1 mm; teleop places
# them by the link's <visual> origin. A box with an rpy is turned by it (the
# points p with R(rpy)^T p between min and max): a star of them holds a round
# part, link4's joint-5 housing (mesh_boxes.STARS, 2026-12-04). The walls
# guard does not read this file.
#
# WRITTEN BY scripts/self_collision_boxes.py from the meshes: run it again
# after a mesh changes, never edit by hand. test_self_collision.py checks
# every vertex of every mesh is inside one of its boxes.
"""


def boxes():
    out = {}
    for path in sorted(MESHES.glob('*.dae')):
        uri = f'package://arm_description/meshes/mycobot_280/{path.name}'
        out[uri] = [dict({'min': [round(float(v), 4) for v in lo],
                          'max': [round(float(v), 4) for v in hi]},
                         **({'rpy': [round(float(v), 12) for v in rpy]} if any(rpy) else {}))
                    for lo, hi, rpy in mesh_boxes.boxes_for(path)]
    return {'self_collision_boxes': out}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--check', action='store_true',
                        help='exit 1 if the file differs from the meshes')
    args = parser.parse_args()
    text = HEADER + yaml.safe_dump(boxes(), sort_keys=True, default_flow_style=None)
    if args.check:
        current = OUT.read_text(encoding='utf-8') if OUT.exists() else ''
        print('current' if current == text else f'{OUT} is not what the meshes give')
        return 0 if current == text else 1
    tmp = OUT.with_name(OUT.name + '.tmp')
    tmp.write_text(text, encoding='utf-8')
    os.replace(tmp, OUT)
    print(f'wrote {OUT}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
