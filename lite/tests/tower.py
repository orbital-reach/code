"""
Build Block Tower Training's tower through Lite's scene player: a scripted child.

Each block in turn: open, over it, down to it, close, up, over the pad, down
to the top of the stack, open, up. The arm's joints are put where a small IK
says, in straight lines, the scene stepping at its own 30 Hz on a clock of
our own, so nothing depends on timing. The IK is for the TWIN's grasp point,
the one the scene's rules read (sim_scenes.Kinematics), with the tool
pointing down, and it tries several starting poses and keeps the closest.

Used by test_scene.py. Not how a child flies: that is teleop's (the drive in
lite_drive.py goes through the GUI).
"""

import numpy as np

ARM = [f'joint{i}' for i in range(1, 7)]
SEEDS = ([0.0, 0.43, -1.33, -0.08, -0.08, 0.1], [0.0, -0.35, -0.87, -0.35, 0.0, 0.0],
         [0.6, -0.3, -1.2, -0.1, 0.0, 0.0], [-0.6, -0.3, -1.2, -0.1, 0.0, 0.0],
         [1.2, -0.3, -1.2, -0.1, 0.0, 0.0])


class Builder:
    def __init__(self, player, limits, start):
        self.player = player
        self.lo = np.array([limits[j][0] for j in ARM])
        self.hi = np.array([limits[j][1] for j in ARM])
        self.q = np.array([start[j] for j in ARM])
        self.jaws = player.jaws
        self.now = 100.0
        player._now = lambda: self.now
        player.positions.update(start)

    def tcp(self, q, grip):
        positions = dict(zip(ARM, q))
        positions[self.jaws.joint] = grip
        return self.player.kinematics.link_pose('tcp', positions)

    def _error(self, q, target, grip):
        pose = self.tcp(q, grip)
        return np.concatenate([target - pose[:3, 3], 0.05 * np.cross(pose[:3, 2], [0, 0, -1])])

    def ik(self, target, grip):
        best = None
        for seed in [self.q] + [np.array(s) for s in SEEDS]:
            q = np.clip(np.array(seed, float), self.lo, self.hi)
            for _ in range(150):
                err = self._error(q, target, grip)
                if np.linalg.norm(err) < 1e-7:
                    break
                jac = np.zeros((6, 6))
                for k in range(6):
                    d = q.copy()
                    d[k] += 1e-6
                    jac[:, k] = (err - self._error(d, target, grip)) / 1e-6
                q = np.clip(q + np.linalg.solve(jac.T @ jac + 1e-4 * np.eye(6), jac.T @ err),
                            self.lo, self.hi)
            miss = float(np.linalg.norm(target - self.tcp(q, grip)[:3, 3]))
            if best is None or miss < best[1]:
                best = (q, miss)
            if miss < 1e-4:
                break
        return best

    def move(self, target, grip, seconds=0.6):
        """The grasp point to `target`, the jaws to `grip`; returns how far off it ended, m."""
        q, miss = self.ik(np.asarray(target, float), grip)
        start = self.q
        g0 = self.player.positions.get(self.jaws.joint, grip)
        steps = max(2, int(seconds * 30))
        for i in range(1, steps + 1):
            s = i / steps
            positions = dict(zip(ARM, start + (q - start) * s))
            positions[self.jaws.joint] = g0 + (grip - g0) * s
            self.player.positions.update(positions)
            self.wait(1)
        self.q = q
        return miss

    def wait(self, ticks):
        for _ in range(ticks):
            self.now += 1.0 / 30.0
            self.player.tick()

    def stack(self, block, pad, height):
        """Pick `block` up and drop it on `pad`'s stack, `height` m above the pad's top."""
        world = self.player.world
        centre = world.blocks[block].pose[:3, 3].copy()
        opened, closed = self.jaws.opened, self.jaws.closed
        misses = [self.move(centre + [0, 0, 0.07], opened),
                  self.move(centre, opened)]
        self.move(centre, closed, 0.5)
        held = world.held.thing.name if world.held is not None else None
        drop = np.array([pad.xy[0], pad.xy[1], pad.z + pad.height + height])
        misses += [self.move(centre + [0, 0, 0.07], closed),
                   self.move(drop + [0, 0, 0.06], closed),
                   self.move(drop, closed)]
        self.move(drop, opened, 0.5)
        self.wait(30)
        misses.append(self.move(drop + [0, 0, 0.07], opened))
        return held, max(misses)
