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


def parts_items(parts, pose, layer=view3d.FRONT):
    out = []
    for part in parts:
        where = pose @ sim_scenes.frame(sim_scenes._rpy(*part.rpy), part.xyz)
        out.append(view3d.Item(_shape(part.shape, part.size), where, tuple(part.rgba),
                               layer=layer, glow=part.glow))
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
    """Scenery; the ground sheet and the sky are drawn behind everything."""
    behind = decor.name in (sim_scenes.GROUND_NAME, sim_scenes.SKY_NAME)
    x, y, z = decor.xyz
    return parts_items(decor.parts, sim_scenes.upright(x, y, z, decor.yaw),
                       layer=view3d.BACK if behind else view3d.FRONT)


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
    scene = world.scene
    out = list(walls) if scene.walls else []
    for decor in scene.decor:
        out += decor_items(decor)
    for platform in scene.platforms:
        out += thing_items(platform, platform_pose(platform))
    for block in world.blocks.values():
        out += thing_items(block.thing, block.pose)
    if world.goal_met:
        out += beacon_items(scene)
    return out
