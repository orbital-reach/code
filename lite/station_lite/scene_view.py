"""
The twin's world as Station Lite draws it: what Gazebo's twin shows. D-069.

On the station the SIMULATION views are cameras in a second Gazebo, the twin
(arm_gazebo's twin_description.py and twin_scene.py). Its world is the
built `arm_world_twin.sdf`: a light grey background and floor, the enclosure's
walls and ceiling in see-through blue, a sun and a fill light. A mission's
scene adds its platforms, blocks and scenery (sim_scenes.model_sdf,
decor_sdf), and the goal's done light once the goal is met (beacon_sdf).
This module gives the same things as view3d Items, from the same sources:

    the walls         arm_description's enclosure.yaml, which the world's
                      walls are generated from (the `enclosure` section)
    the floor, background, lights
                      copied below from arm_world_twin.sdf, as built on
                      2026-11-22; lite/tests_against_real/test_scene.py
                      holds them against the built file
    the scene         sim_scenes' own Scene and SceneWorld, its shapes as
                      model_sdf turns them into SDF

What Gazebo shows and Lite does not: shadows, specular light, and a
glowing part's light on what is near it (Lite draws the glowing part itself
unshaded). The flashlight is not drawn.
"""

import numpy as np
import sim_scenes
import yaml

from station_lite import view3d

# arm_world_twin.sdf: <scene><background>, ground_plane's diffuse, <ambient>.
BACKGROUND = (0.7, 0.7, 0.7)
FLOOR_RGBA = (0.8, 0.8, 0.8, 1.0)
AMBIENT = (0.02, 0.02, 0.02)
FLOOR_SIZE = 4.0
FLOOR_TILES = 8
WALL_TILES = 4
GREEN = (0.2, 1.0, 0.35, 1.0)


def _shape(shape, size, tiles=1):
    if shape == 'box':
        return view3d.box(size, tiles=tiles)
    if shape == 'sphere':
        return view3d.sphere(size[0] / 2.0)
    return view3d.cylinder(size[0] / 2.0, size[2], sides=20)


def parts_items(parts, pose, layer=view3d.FRONT, clip=False):
    out = []
    for part in parts:
        where = pose @ sim_scenes.frame(sim_scenes._rpy(*part.rpy), part.xyz)
        out.append(view3d.Item(_shape(part.shape, part.size), where, tuple(part.rgba),
                               layer=layer, glow=part.glow, clip=clip))
    return out


def thing_items(thing, pose):
    """A platform or block at `pose` (its centre): its own shape, unless hidden, and its parts."""
    out = []
    if thing.visible:
        out.append(view3d.Item(_shape(thing.shape, thing.size), pose, tuple(thing.rgba)))
    return out + parts_items(thing.parts, pose)


def platform_pose(thing):
    x, y = thing.xy
    return sim_scenes.upright(x, y, thing.z + thing.height / 2.0, thing.yaw)


def decor_items(decor):
    """Scenery; the sky behind everything, then the ground sheet, each cut at the near plane."""
    layer = {sim_scenes.SKY_NAME: view3d.SKY,
             sim_scenes.GROUND_NAME: view3d.BACK}.get(decor.name, view3d.FRONT)
    x, y, z = decor.xyz
    return parts_items(decor.parts, sim_scenes.upright(x, y, z, decor.yaw),
                       layer=layer, clip=layer != view3d.FRONT)


def has_sky(world) -> bool:
    """Whether the scene `world` plays has a sky of its own."""
    return world is not None and any(d.name == sim_scenes.SKY_NAME for d in world.scene.decor)


def beacon_items(scene):
    """The goal's done lights, as beacon_sdf draws each: a glowing ring and a faint column."""
    out = []
    for _name, thing, lift in sim_scenes.beacons(scene):
        radius, height = thing.size[0] / 2.0, thing.height
        x, y = thing.xy
        centre = sim_scenes.upright(x, y, thing.z + height / 2.0, 0.0)
        ring_z = -height / 2.0 + lift + sim_scenes.BEACON_RING_HEIGHT / 2.0
        ring = centre @ sim_scenes.frame(position=(0.0, 0.0, ring_z))
        out.append(view3d.Item(view3d.cylinder(radius + 0.006, sim_scenes.BEACON_RING_HEIGHT,
                                               sides=24), ring, GREEN, glow=True))
        out.append(view3d.Item(view3d.cylinder(radius, height, sides=24), centre,
                               tuple(thing.rgba)))
    return out


def enclosure_items(enclosure_file):
    """The walls and ceiling, as the twin world's enclosure model has them."""
    data = yaml.safe_load(open(enclosure_file, encoding='utf-8'))['enclosure']['ros__parameters']
    lo, hi = np.array(data['interior_min'], float), np.array(data['interior_max'], float)
    t = float(data['wall_thickness'])
    rgba = tuple(float(v) for v in data['visual_rgba'])
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    height, cx, cy = z1 - z0, (x0 + x1) / 2.0, (y0 + y1) / 2.0
    across_y, across_x = (y1 - y0) + 2 * t, (x1 - x0) + 2 * t
    boxes = [((t, across_y, height), (x0 - t / 2.0, cy, z0 + height / 2.0)),
             ((t, across_y, height), (x1 + t / 2.0, cy, z0 + height / 2.0)),
             ((across_x, t, height), (cx, y0 - t / 2.0, z0 + height / 2.0)),
             ((across_x, t, height), (cx, y1 + t / 2.0, z0 + height / 2.0))]
    if data.get('include_ceiling', True):
        boxes.append(((across_x, across_y, t), (cx, cy, z1 + t / 2.0)))
    return [view3d.Item(view3d.box(size, tiles=WALL_TILES),
                        sim_scenes.frame(position=centre), rgba) for size, centre in boxes]


def floor_items():
    return [view3d.Item(view3d.box((FLOOR_SIZE, FLOOR_SIZE, 0.002), tiles=FLOOR_TILES),
                        sim_scenes.frame(position=(0.0, 0.0, -0.001)), FLOOR_RGBA,
                        layer=view3d.FLOOR)]


def lights(scene):
    """The twin's sun and fill, at the scene's levels (sim_scenes.light_levels)."""
    sun, fill = sim_scenes.light_levels(scene) if scene is not None else sim_scenes.LIGHTS['day']
    return [(sim_scenes.SUN_DIRECTION, sun), (sim_scenes.FILL_DIRECTION, fill)]


def world_items(world, walls):
    """Everything a scene adds, as it stands now: `world` a SceneWorld, or None."""
    if world is None:
        return list(walls)
    return still_items(world, walls) + moving_items(world)


def still_items(world, walls):
    """What of a scene never moves while it is open: its walls, scenery and platforms."""
    scene = world.scene
    out = list(walls) if scene.walls else []
    for decor in scene.decor:
        out += decor_items(decor)
    for platform in scene.platforms:
        out += thing_items(platform, platform_pose(platform))
    return out


def moving_items(world):
    """What of a scene moves, or comes and goes: its blocks, and the goal's done light."""
    out = []
    for block in list(world.blocks.values()):
        out += thing_items(block.thing, block.pose)
    if world.goal_met:
        out += beacon_items(world.scene)
    return out


def merged(items):
    """Items that look alike made one each, their triangles placed in the world.

    Drawing sorts triangle by triangle (view3d.draw), so this changes the
    picture in nothing; it saves the work done once an item, which a scene's
    many small parts (each star, each rock) make the most of a picture's time.
    """
    groups = {}
    for item in items:
        key = (tuple(item.rgba), item.layer, item.glow, item.two_sided, item.clip)
        placed = item.mesh.vertices @ item.pose[:3, :3].T + item.pose[:3, 3]
        groups.setdefault(key, []).append((placed, np.asarray(item.mesh.faces)))
    out = []
    for (rgba, layer, glow, two_sided, clip), meshes in groups.items():
        starts = np.cumsum([0] + [len(v) for v, _f in meshes[:-1]])
        mesh = view3d.Mesh(np.concatenate([v for v, _f in meshes]),
                           np.concatenate([f + s for (_v, f), s in zip(meshes, starts)]))
        out.append(view3d.Item(mesh, np.eye(4), rgba, layer=layer, glow=glow,
                               two_sided=two_sided, clip=clip))
    return out


class SceneItems:
    """world_items for a view drawn many times a second: what never moves made once a scene."""

    def __init__(self, walls=()):
        self.walls = list(walls)
        self._world, self._still = None, []

    def items(self, world):
        if world is None:
            return list(self.walls)
        # A world a scene (the scene player makes one), and made again after
        # each of block code's changes to it (scene_player.edit, lite_edits).
        key = (world, getattr(world, 'lite_edits', 0))
        if key != self._world:
            self._world, self._still = key, merged(still_items(world, self.walls))
        return self._still + moving_items(world)


def arm_view_light(world):
    """(light rgb, ambient rgb) for the ARM VIEW's one light from the eye, at the scene's level.

    The ARM VIEW is lit as RViz lights it (view3d's AMBIENT, the rest from
    the eye) in daylight; a scene's light (block code's "set the light")
    scales both, channel by channel, as its sun and fill compare with the
    day's. None with no scene: view3d's own.
    """
    if world is None:
        return None
    sun, fill = sim_scenes.light_levels(world.scene)
    day_sun, day_fill = sim_scenes.LIGHTS['day']
    scale = [min(1.0, (s + f) / (ds + df)) for s, f, ds, df in zip(sun, fill, day_sun, day_fill)]
    return (tuple(c * (1.0 - view3d.AMBIENT) for c in scale),
            tuple(c * view3d.AMBIENT for c in scale))
