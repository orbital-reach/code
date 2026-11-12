"""
The parts of PyKDL the station uses, in numpy and plain Python. D-069.

Station Lite runs the station's own teleop on a school laptop, and teleop is
written against PyKDL. PyKDL is a compiled library with no Windows build on
PyPI, so Lite carries this instead, under PyKDL's name (lite/standins/PyKDL.py
re-exports it). The station itself never loads this file.

WHAT IT MATCHES, AND HOW THAT IS KNOWN
--------------------------------------
Every class and method here is checked against the real PyKDL 1.5.1 on the
OptiPlex by lite/tests_against_real/test_kdl.py: the same calls with the same
numbers, results compared. That includes the real library's quirks, because
teleop was tuned on them:

- `Vector.Norm()` is 0 when x is the largest component and under 1e-6, and
  only then (a vector whose y or z is largest keeps its norm however small).
  `Normalize()` turns a vector whose norm comes back under 1e-6 into (1, 0, 0)
  and returns 0.
- `Rotation.GetRot()` calls a rotation the identity when its three
  off-diagonal differences are all under 1e-6, and calls it half a turn when
  they are and it is not the identity. So a turn of under about 5e-7 rad
  reads as none, and the IK below cannot see an orientation error that small.
- `ChainIkSolverPos_LMA.CartToJnt` is KDL's Levenberg-Marquardt loop, step
  for step, with its return codes.

What is NOT here: everything PyKDL has that the station does not call
(trees, dynamics, the velocity solvers, the other IK solvers, EulerZYZ, DH
frames). Asking for one raises AttributeError, which is the right failure:
loud, and at the line that needs it.

Vectors and rotations are plain Python floats, not numpy arrays: for three
numbers at a time numpy's call overhead costs more than the arithmetic. The
solvers use numpy, where the arrays are 6 wide.
"""

import enum
import math

import numpy as np

# KDL::epsilon, the default of every `eps` argument below.
EPSILON = 1e-6

# SolverI's return codes, and the two ChainIkSolverPos_LMA adds. PyKDL does
# not export the names, so callers compare numbers, and these must be them.
E_DEGRADED = 1
E_NOERROR = 0
E_NO_CONVERGE = -1
E_UNDEFINED = -2
E_NOT_UP_TO_DATE = -3
E_SIZE_MISMATCH = -4
E_MAX_ITERATIONS_EXCEEDED = -5
E_OUT_OF_RANGE = -6
E_NOT_IMPLEMENTED = -7
E_SVD_FAILED = -8
E_GRADIENT_JOINTS_TOO_SMALL = -100
E_INCREMENT_JOINTS_TOO_SMALL = -101

_ERROR_TEXT = {
    E_DEGRADED: 'Converged but degraded solution',
    E_NOERROR: 'No error',
    E_NO_CONVERGE: 'Failed to converge',
    E_UNDEFINED: 'Undefined value',
    E_NOT_UP_TO_DATE: 'Internal data structures not up to date with Chain',
    E_SIZE_MISMATCH: 'The size of the input does not match the internal state',
    E_MAX_ITERATIONS_EXCEEDED: 'The maximum number of iterations is exceeded',
    E_OUT_OF_RANGE: 'The requested index is out of range',
    E_NOT_IMPLEMENTED: 'The requested function is not yet implemented',
    E_SVD_FAILED: 'SVD failed',
    E_GRADIENT_JOINTS_TOO_SMALL: 'The gradient of E towards the joints is to small',
    E_INCREMENT_JOINTS_TOO_SMALL: 'The joint position increments are to small',
}


def _fmt(value) -> str:
    """One number as KDL's operator<< prints it: width 12, 6 significant."""
    return f'{value:12.6g}'


class Vector:
    """Three numbers. `a * b` between two of them is the CROSS product."""

    __slots__ = ('_d',)

    def __init__(self, *args):
        if not args:
            self._d = [0.0, 0.0, 0.0]
        elif len(args) == 3:
            self._d = [float(args[0]), float(args[1]), float(args[2])]
        elif len(args) == 1 and isinstance(args[0], Vector):
            self._d = list(args[0]._d)
        else:
            raise TypeError('Vector(), Vector(x, y, z) or Vector(Vector)')

    @staticmethod
    def Zero():
        return Vector()

    def x(self, *value):
        return self._component(0, value)

    def y(self, *value):
        return self._component(1, value)

    def z(self, *value):
        return self._component(2, value)

    def _component(self, i, value):
        if not value:
            return self._d[i]
        (number,) = value
        self._d[i] = float(number)
        return None

    def __getitem__(self, i):
        if not isinstance(i, (int, np.integer)) or i < 0 or i > 2:
            raise IndexError('Vector index out of range')
        return self._d[i]

    def __setitem__(self, i, value):
        if not isinstance(i, (int, np.integer)) or i < 0 or i > 2:
            raise IndexError('Vector index out of range')
        self._d[i] = float(value)

    def Norm(self, eps=EPSILON):
        """Return the length, as KDL works it out, quirk and all (the module docstring)."""
        x, y, z = self._d
        ax, ay = abs(x), abs(y)
        if ax >= ay:
            az = abs(z)
            if ax >= az:
                if ax < eps:
                    return 0.0
                return ax * math.sqrt(1 + (y / x) ** 2 + (z / x) ** 2)
            return az * math.sqrt(1 + (x / z) ** 2 + (y / z) ** 2)
        az = abs(z)
        if ay > az:
            return ay * math.sqrt(1 + (x / y) ** 2 + (z / y) ** 2)
        return az * math.sqrt(1 + (x / z) ** 2 + (y / z) ** 2)

    def Normalize(self, eps=EPSILON):
        """Make it one long, in place, and return the length it had."""
        length = self.Norm(eps)
        if length < eps:
            self._d = [1.0, 0.0, 0.0]
            return 0.0
        x, y, z = self._d
        self._d = [x / length, y / length, z / length]
        return length

    def ReverseSign(self):
        x, y, z = self._d
        self._d = [-x, -y, -z]

    def __neg__(self):
        x, y, z = self._d
        return Vector(-x, -y, -z)

    def __add__(self, other):
        if not isinstance(other, Vector):
            return NotImplemented
        a, b = self._d, other._d
        return Vector(a[0] + b[0], a[1] + b[1], a[2] + b[2])

    def __sub__(self, other):
        if not isinstance(other, Vector):
            return NotImplemented
        a, b = self._d, other._d
        return Vector(a[0] - b[0], a[1] - b[1], a[2] - b[2])

    def __iadd__(self, other):
        if not isinstance(other, Vector):
            return NotImplemented
        a, b = self._d, other._d
        self._d = [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
        return self

    def __isub__(self, other):
        if not isinstance(other, Vector):
            return NotImplemented
        a, b = self._d, other._d
        self._d = [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
        return self

    def __mul__(self, other):
        a = self._d
        if isinstance(other, Vector):
            b = other._d
            return Vector(a[1] * b[2] - a[2] * b[1],
                          a[2] * b[0] - a[0] * b[2],
                          a[0] * b[1] - a[1] * b[0])
        if isinstance(other, (int, float, np.floating, np.integer)):
            return Vector(a[0] * other, a[1] * other, a[2] * other)
        return NotImplemented

    def __rmul__(self, other):
        if isinstance(other, (int, float, np.floating, np.integer)):
            a = self._d
            return Vector(a[0] * other, a[1] * other, a[2] * other)
        return NotImplemented

    def __truediv__(self, other):
        if isinstance(other, (int, float, np.floating, np.integer)):
            a = self._d
            return Vector(a[0] / other, a[1] / other, a[2] / other)
        return NotImplemented

    def __eq__(self, other):
        if not isinstance(other, Vector):
            return NotImplemented
        return _close(self._d, other._d, EPSILON)

    def __ne__(self, other):
        if not isinstance(other, Vector):
            return NotImplemented
        return not _close(self._d, other._d, EPSILON)

    __hash__ = None

    def __repr__(self):
        return '[' + ','.join(_fmt(v) for v in self._d) + ']'

    def __copy__(self):
        return Vector(self)

    def __deepcopy__(self, memo):
        return Vector(self)

    def __reduce__(self):
        return (Vector, tuple(self._d))


def _close(a, b, eps):
    """Compare two lists of floats as KDL's Equal does: each pair within `eps`."""
    for x, y in zip(a, b):
        gap = x - y
        if not (eps > gap and -eps < gap):
            return False
    return True


def Equal(a, b, eps=EPSILON):
    """
    Whether two values are within `eps` of each other, part by part.

    This is what `==` means on every class here, as in PyKDL: two vectors a
    millionth apart ARE equal. Compare the numbers themselves for exactness.
    """
    if isinstance(a, Vector) and isinstance(b, Vector):
        return _close(a._d, b._d, eps)
    if isinstance(a, Rotation) and isinstance(b, Rotation):
        return _close(a._d, b._d, eps)
    if isinstance(a, Frame) and isinstance(b, Frame):
        return _close(a._p._d, b._p._d, eps) and _close(a._M._d, b._M._d, eps)
    if isinstance(a, Twist) and isinstance(b, Twist):
        return _close(a.vel._d, b.vel._d, eps) and _close(a.rot._d, b.rot._d, eps)
    if isinstance(a, JntArray) and isinstance(b, JntArray):
        return (len(a._q) == len(b._q)
                and bool(np.all(np.abs(a._q - b._q) <= eps)))
    raise TypeError('Equal() takes two of the same kind')


def dot(a, b):
    """Return the dot product of two Vectors."""
    return a._d[0] * b._d[0] + a._d[1] * b._d[1] + a._d[2] * b._d[2]


class Rotation:
    """
    A 3x3 rotation matrix, kept row by row as KDL keeps it.

    `Rotation(xx, yx, zx, xy, yy, zy, xz, yz, zz)` takes the nine numbers in
    that order, which is the matrix read along its rows; `Rotation(x, y, z)`
    takes its three columns as Vectors.
    """

    __slots__ = ('_d',)

    def __init__(self, *args):
        if not args:
            self._d = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
        elif len(args) == 9:
            self._d = [float(v) for v in args]
        elif len(args) == 3 and all(isinstance(a, Vector) for a in args):
            x, y, z = (a._d for a in args)
            self._d = [x[0], y[0], z[0], x[1], y[1], z[1], x[2], y[2], z[2]]
        elif len(args) == 1 and isinstance(args[0], Rotation):
            self._d = list(args[0]._d)
        else:
            raise TypeError('Rotation(), Rotation(9 numbers), '
                            'Rotation(x, y, z) or Rotation(Rotation)')

    @staticmethod
    def Identity():
        return Rotation()

    @staticmethod
    def RotX(angle):
        c, s = math.cos(angle), math.sin(angle)
        return Rotation(1, 0, 0, 0, c, -s, 0, s, c)

    @staticmethod
    def RotY(angle):
        c, s = math.cos(angle), math.sin(angle)
        return Rotation(c, 0, s, 0, 1, 0, -s, 0, c)

    @staticmethod
    def RotZ(angle):
        c, s = math.cos(angle), math.sin(angle)
        return Rotation(c, -s, 0, s, c, 0, 0, 0, 1)

    @staticmethod
    def Rot(axis, angle):
        """Return a turn of `angle` about `axis`, whatever the axis's length."""
        unit = Vector(axis)
        unit.Normalize()
        return Rotation.Rot2(unit, angle)

    @staticmethod
    def Rot2(axis, angle):
        """Return a turn of `angle` about `axis`, which must already be one long."""
        x, y, z = axis._d
        ct, st = math.cos(angle), math.sin(angle)
        vt = 1 - ct
        vx, vy, vz = vt * x, vt * y, vt * z
        sx, sy, sz = x * st, y * st, z * st
        vxy, vxz, vyz = vx * y, vx * z, vy * z
        return Rotation(ct + vx * x, -sz + vxy, sy + vxz,
                        sz + vxy, ct + vy * y, -sx + vyz,
                        -sy + vxz, sx + vyz, ct + vz * z)

    @staticmethod
    def RPY(roll, pitch, yaw):
        ca1, sa1 = math.cos(yaw), math.sin(yaw)
        cb1, sb1 = math.cos(pitch), math.sin(pitch)
        cc1, sc1 = math.cos(roll), math.sin(roll)
        return Rotation(ca1 * cb1, ca1 * sb1 * sc1 - sa1 * cc1, ca1 * sb1 * cc1 + sa1 * sc1,
                        sa1 * cb1, sa1 * sb1 * sc1 + ca1 * cc1, sa1 * sb1 * cc1 - ca1 * sc1,
                        -sb1, cb1 * sc1, cb1 * cc1)

    @staticmethod
    def EulerZYX(alfa, beta, gamma):
        return Rotation.RPY(gamma, beta, alfa)

    @staticmethod
    def Quaternion(x, y, z, w):
        x2, y2, z2, w2 = x * x, y * y, z * z, w * w
        return Rotation(w2 + x2 - y2 - z2, 2 * x * y - 2 * w * z, 2 * x * z + 2 * w * y,
                        2 * x * y + 2 * w * z, w2 - x2 + y2 - z2, 2 * y * z - 2 * w * x,
                        2 * x * z - 2 * w * y, 2 * y * z + 2 * w * x, w2 - x2 - y2 + z2)

    def GetRPY(self):
        d = self._d
        pitch = math.atan2(-d[6], math.sqrt(d[0] * d[0] + d[3] * d[3]))
        if abs(pitch) > (math.pi / 2 - 1e-12):
            return (0.0, pitch, math.atan2(-d[1], d[4]))
        return (math.atan2(d[7], d[8]), pitch, math.atan2(d[3], d[0]))

    def GetEulerZYX(self):
        roll, pitch, yaw = self.GetRPY()
        return (yaw, pitch, roll)

    def GetQuaternion(self):
        """(x, y, z, w)."""
        d = self._d
        trace = d[0] + d[4] + d[8]
        if trace > 1e-12:
            s = 0.5 / math.sqrt(trace + 1.0)
            return ((d[7] - d[5]) * s, (d[2] - d[6]) * s, (d[3] - d[1]) * s, 0.25 / s)
        if d[0] > d[4] and d[0] > d[8]:
            s = 2.0 * math.sqrt(1.0 + d[0] - d[4] - d[8])
            return (0.25 * s, (d[1] + d[3]) / s, (d[2] + d[6]) / s, (d[7] - d[5]) / s)
        if d[4] > d[8]:
            s = 2.0 * math.sqrt(1.0 + d[4] - d[0] - d[8])
            return ((d[1] + d[3]) / s, 0.25 * s, (d[5] + d[7]) / s, (d[2] - d[6]) / s)
        s = 2.0 * math.sqrt(1.0 + d[8] - d[0] - d[4])
        return ((d[2] + d[6]) / s, (d[5] + d[7]) / s, 0.25 * s, (d[3] - d[1]) / s)

    def GetRotAngle(self, eps=EPSILON):
        """(angle, axis): the one turn this rotation is. See the module docstring."""
        d = self._d
        eps2 = eps * 10
        if (abs(d[1] - d[3]) < eps and abs(d[2] - d[6]) < eps
                and abs(d[5] - d[7]) < eps):
            if (abs(d[1] + d[3]) < eps2 and abs(d[2] + d[6]) < eps2
                    and abs(d[5] + d[7]) < eps2
                    and abs(d[0] + d[4] + d[8] - 3) < eps2):
                return (0.0, Vector(0, 0, 1))
            xx, yy, zz = (d[0] + 1) / 2, (d[4] + 1) / 2, (d[8] + 1) / 2
            xy, xz, yz = (d[1] + d[3]) / 4, (d[2] + d[6]) / 4, (d[5] + d[7]) / 4
            if xx > yy and xx > zz:
                x = math.sqrt(xx)
                y, z = xy / x, xz / x
            elif yy > zz:
                y = math.sqrt(yy)
                x, z = xy / y, yz / y
            else:
                z = math.sqrt(zz)
                x, y = xz / z, yz / z
            return (math.pi, Vector(x, y, z))
        f = (d[0] + d[4] + d[8] - 1) / 2
        axis = Vector(d[7] - d[5], d[2] - d[6], d[3] - d[1])
        angle = math.atan2(axis.Norm() / 2, f)
        axis.Normalize()
        return (angle, axis)

    def GetRot(self):
        """Return the turn as one Vector: along its axis, as long as its angle."""
        angle, axis = self.GetRotAngle()
        return axis * angle

    def UnitX(self, *value):
        return self._column(0, value)

    def UnitY(self, *value):
        return self._column(1, value)

    def UnitZ(self, *value):
        return self._column(2, value)

    def _column(self, j, value):
        d = self._d
        if not value:
            return Vector(d[j], d[3 + j], d[6 + j])
        (vector,) = value
        d[j], d[3 + j], d[6 + j] = vector._d
        return None

    def Inverse(self, *value):
        d = self._d
        inverse = Rotation(d[0], d[3], d[6], d[1], d[4], d[7], d[2], d[5], d[8])
        if value:
            (vector,) = value
            return inverse * vector
        return inverse

    def SetInverse(self):
        d = self._d
        self._d = [d[0], d[3], d[6], d[1], d[4], d[7], d[2], d[5], d[8]]

    def DoRotX(self, angle):
        self._d = (self * Rotation.RotX(angle))._d

    def DoRotY(self, angle):
        self._d = (self * Rotation.RotY(angle))._d

    def DoRotZ(self, angle):
        self._d = (self * Rotation.RotZ(angle))._d

    def __mul__(self, other):
        a = self._d
        if isinstance(other, Rotation):
            b = other._d
            return Rotation(
                a[0] * b[0] + a[1] * b[3] + a[2] * b[6],
                a[0] * b[1] + a[1] * b[4] + a[2] * b[7],
                a[0] * b[2] + a[1] * b[5] + a[2] * b[8],
                a[3] * b[0] + a[4] * b[3] + a[5] * b[6],
                a[3] * b[1] + a[4] * b[4] + a[5] * b[7],
                a[3] * b[2] + a[4] * b[5] + a[5] * b[8],
                a[6] * b[0] + a[7] * b[3] + a[8] * b[6],
                a[6] * b[1] + a[7] * b[4] + a[8] * b[7],
                a[6] * b[2] + a[7] * b[5] + a[8] * b[8])
        if isinstance(other, Vector):
            v = other._d
            return Vector(a[0] * v[0] + a[1] * v[1] + a[2] * v[2],
                          a[3] * v[0] + a[4] * v[1] + a[5] * v[2],
                          a[6] * v[0] + a[7] * v[1] + a[8] * v[2])
        if isinstance(other, Twist):
            return Twist(self * other.vel, self * other.rot)
        return NotImplemented

    def __getitem__(self, index):
        i, j = index
        if not (0 <= i <= 2 and 0 <= j <= 2):
            raise IndexError('Rotation index out of range')
        return self._d[3 * i + j]

    def __setitem__(self, index, value):
        i, j = index
        if not (0 <= i <= 2 and 0 <= j <= 2):
            raise IndexError('Rotation index out of range')
        self._d[3 * i + j] = float(value)

    def __eq__(self, other):
        if not isinstance(other, Rotation):
            return NotImplemented
        return _close(self._d, other._d, EPSILON)

    def __ne__(self, other):
        if not isinstance(other, Rotation):
            return NotImplemented
        return not _close(self._d, other._d, EPSILON)

    __hash__ = None

    def __repr__(self):
        d = self._d
        rows = [','.join(_fmt(v) for v in d[3 * i:3 * i + 3]) for i in range(3)]
        return '[' + ';\n '.join(rows) + ']'

    def __copy__(self):
        return Rotation(self)

    def __deepcopy__(self, memo):
        return Rotation(self)

    def __reduce__(self):
        return (Rotation, tuple(self._d))

    def _array(self):
        return np.array(self._d).reshape(3, 3)


class Frame:
    """
    A rotation `M` and a position `p`.

    `f.M` and `f.p` hand out the frame's own Rotation and Vector, so changing
    one in place (`f.p[2] = 0.1`) changes the frame, as in PyKDL. Assigning
    to them, and every constructor, copies.
    """

    __slots__ = ('_M', '_p')

    def __init__(self, *args):
        if not args:
            self._M, self._p = Rotation(), Vector()
        elif (len(args) == 2 and isinstance(args[0], Rotation)
              and isinstance(args[1], Vector)):
            self._M, self._p = Rotation(args[0]), Vector(args[1])
        elif len(args) == 1 and isinstance(args[0], Vector):
            self._M, self._p = Rotation(), Vector(args[0])
        elif len(args) == 1 and isinstance(args[0], Rotation):
            self._M, self._p = Rotation(args[0]), Vector()
        elif len(args) == 1 and isinstance(args[0], Frame):
            self._M, self._p = Rotation(args[0]._M), Vector(args[0]._p)
        else:
            raise TypeError('Frame(), Frame(Rotation, Vector), Frame(Vector), '
                            'Frame(Rotation) or Frame(Frame)')

    @staticmethod
    def Identity():
        return Frame()

    @property
    def M(self):
        return self._M

    @M.setter
    def M(self, rotation):
        if not isinstance(rotation, Rotation):
            raise TypeError('Frame.M takes a Rotation')
        self._M._d = list(rotation._d)

    @property
    def p(self):
        return self._p

    @p.setter
    def p(self, vector):
        if not isinstance(vector, Vector):
            raise TypeError('Frame.p takes a Vector')
        self._p._d = list(vector._d)

    def Inverse(self, *value):
        inverse_m = self._M.Inverse()
        inverse = Frame(inverse_m, -(inverse_m * self._p))
        if value:
            (vector,) = value
            return inverse * vector
        return inverse

    def __mul__(self, other):
        if isinstance(other, Frame):
            return Frame(self._M * other._M, self._M * other._p + self._p)
        if isinstance(other, Vector):
            return self._M * other + self._p
        return NotImplemented

    def __getitem__(self, index):
        i, j = index
        if not (0 <= i <= 2 and 0 <= j <= 3):
            raise IndexError('Frame index out of range')
        return self._p._d[i] if j == 3 else self._M._d[3 * i + j]

    def __setitem__(self, index, value):
        i, j = index
        if not (0 <= i <= 2 and 0 <= j <= 3):
            raise IndexError('Frame index out of range')
        if j == 3:
            self._p._d[i] = float(value)
        else:
            self._M._d[3 * i + j] = float(value)

    def __eq__(self, other):
        if not isinstance(other, Frame):
            return NotImplemented
        return Equal(self, other)

    def __ne__(self, other):
        if not isinstance(other, Frame):
            return NotImplemented
        return not Equal(self, other)

    __hash__ = None

    def __repr__(self):
        return f'[{self._M!r}\n{self._p!r}]'

    def __copy__(self):
        return Frame(self)

    def __deepcopy__(self, memo):
        return Frame(self)

    def __reduce__(self):
        return (Frame, (Rotation(self._M), Vector(self._p)))

    def _set(self, rotation, position):
        """Take a 3x3 array and a 3-array, in place: how a solver hands back a pose."""
        self._M._d = [float(v) for v in np.asarray(rotation).reshape(9)]
        self._p._d = [float(v) for v in position]


class Twist:
    """A velocity `vel` and a turning rate `rot`, both Vectors."""

    __slots__ = ('vel', 'rot')

    def __init__(self, *args):
        if not args:
            self.vel, self.rot = Vector(), Vector()
        elif len(args) == 2:
            self.vel, self.rot = Vector(args[0]), Vector(args[1])
        elif len(args) == 1 and isinstance(args[0], Twist):
            self.vel, self.rot = Vector(args[0].vel), Vector(args[0].rot)
        else:
            raise TypeError('Twist(), Twist(vel, rot) or Twist(Twist)')

    @staticmethod
    def Zero():
        return Twist()

    def RefPoint(self, offset):
        """Return the same motion, described at a point `offset` away."""
        return Twist(self.vel + self.rot * offset, self.rot)

    def ReverseSign(self):
        self.vel.ReverseSign()
        self.rot.ReverseSign()

    def __getitem__(self, i):
        if not isinstance(i, (int, np.integer)) or i < 0 or i > 5:
            raise IndexError('Twist index out of range')
        return self.vel._d[i] if i < 3 else self.rot._d[i - 3]

    def __repr__(self):
        return '[' + ','.join(_fmt(self[i]) for i in range(6)) + ']'


def diff(a, b, dt=1.0):
    """Return what takes `a` to `b` in time `dt`: Vectors, Rotations or Frames."""
    if isinstance(a, Vector) and isinstance(b, Vector):
        return (b - a) / dt
    if isinstance(a, Rotation) and isinstance(b, Rotation):
        return a * (a.Inverse() * b).GetRot() / dt
    if isinstance(a, Frame) and isinstance(b, Frame):
        return Twist(diff(a.p, b.p, dt), diff(a.M, b.M, dt))
    raise TypeError('diff() takes two Vectors, two Rotations or two Frames')


class JntArray:
    """Joint values, one float each."""

    __slots__ = ('_q',)

    def __init__(self, arg=0):
        if isinstance(arg, JntArray):
            self._q = arg._q.copy()
        else:
            self._q = np.zeros(int(arg))

    def rows(self):
        return len(self._q)

    def columns(self):
        return 1

    def resize(self, size):
        self._q = np.zeros(int(size))

    def __getitem__(self, i):
        if not isinstance(i, (int, np.integer)) or i < 0 or i >= len(self._q):
            raise IndexError('JntArray index out of range')
        return float(self._q[i])

    def __setitem__(self, i, value):
        if not isinstance(i, (int, np.integer)) or i < 0 or i >= len(self._q):
            raise IndexError('JntArray index out of range')
        self._q[i] = float(value)

    def __eq__(self, other):
        if not isinstance(other, JntArray):
            return NotImplemented
        return Equal(self, other)

    __hash__ = None

    def __repr__(self):
        return '[' + ''.join(_fmt(v) for v in self._q) + ']'


class Jacobian:
    """6 rows, one column a joint: how the tip moves as each joint turns."""

    __slots__ = ('_j',)

    def __init__(self, arg=0):
        if isinstance(arg, Jacobian):
            self._j = arg._j.copy()
        else:
            self._j = np.zeros((6, int(arg)))

    def rows(self):
        return 6

    def columns(self):
        return self._j.shape[1]

    def resize(self, columns):
        self._j = np.zeros((6, int(columns)))

    def getColumn(self, j):
        return Twist(Vector(*self._j[0:3, j]), Vector(*self._j[3:6, j]))

    def __getitem__(self, index):
        i, j = index
        if not (0 <= i < 6 and 0 <= j < self._j.shape[1]):
            raise IndexError('Jacobian index out of range')
        return float(self._j[i, j])

    def __setitem__(self, index, value):
        i, j = index
        if not (0 <= i < 6 and 0 <= j < self._j.shape[1]):
            raise IndexError('Jacobian index out of range')
        self._j[i, j] = float(value)


class JointType(enum.IntEnum):
    """Joint.JointType, with PyKDL's own numbers."""

    RotAxis = 0
    RotX = 1
    RotY = 2
    RotZ = 3
    TransAxis = 4
    TransX = 5
    TransY = 6
    TransZ = 7
    Fixed = 8


_UNIT_AXES = {
    JointType.RotX: (1, 0, 0), JointType.RotY: (0, 1, 0), JointType.RotZ: (0, 0, 1),
    JointType.TransX: (1, 0, 0), JointType.TransY: (0, 1, 0), JointType.TransZ: (0, 0, 1),
}
_TURNING = (JointType.RotAxis, JointType.RotX, JointType.RotY, JointType.RotZ)
_SLIDING = (JointType.TransAxis, JointType.TransX, JointType.TransY, JointType.TransZ)


class Joint:
    """
    One joint: fixed, turning about an axis, or sliding along one.

    `Joint(name, origin, axis, type)` turns about (or slides along) the line
    through `origin` along `axis`, both in the frame the joint hangs from.
    `Joint(name, type)` is a fixed joint, or one about a coordinate axis.
    """

    JointType = JointType
    RotAxis = JointType.RotAxis
    RotX = JointType.RotX
    RotY = JointType.RotY
    RotZ = JointType.RotZ
    TransAxis = JointType.TransAxis
    TransX = JointType.TransX
    TransY = JointType.TransY
    TransZ = JointType.TransZ
    Fixed = JointType.Fixed

    def __init__(self, *args, scale=1.0, offset=0.0, **_ignored):
        args = list(args)
        if len(args) == 1 and isinstance(args[0], Joint):
            other = args[0]
            self._name, self._type = other._name, other._type
            self._origin, self._axis = Vector(other._origin), Vector(other._axis)
            self._scale, self._offset = other._scale, other._offset
            return
        self._name = args.pop(0) if args and isinstance(args[0], str) else 'NoName'
        self._scale, self._offset = float(scale), float(offset)
        if args and isinstance(args[0], Vector):
            if len(args) < 3:
                raise TypeError('Joint(name, origin, axis, type)')
            origin, axis, kind = args[0], args[1], JointType(args[2])
            if kind not in (JointType.RotAxis, JointType.TransAxis):
                raise TypeError('a Joint given an axis is RotAxis or TransAxis')
            self._type = kind
            self._origin = Vector(origin)
            self._axis = axis / axis.Norm()
        else:
            self._type = JointType(args[0]) if args else JointType.Fixed
            if self._type in (JointType.RotAxis, JointType.TransAxis):
                raise TypeError('RotAxis and TransAxis need an origin and an axis')
            self._origin = Vector()
            self._axis = Vector(*_UNIT_AXES.get(self._type, (0, 0, 0)))

    def getName(self):
        return self._name

    def getType(self):
        return self._type

    def getTypeName(self):
        return self._type.name

    def JointAxis(self):
        return Vector(self._axis)

    def JointOrigin(self):
        return Vector(self._origin)

    def pose(self, q):
        value = self._scale * q + self._offset
        if self._type in _TURNING:
            return Frame(Rotation.Rot2(self._axis, value), self._origin)
        if self._type in _SLIDING:
            return Frame(self._origin + self._axis * value)
        return Frame()

    def twist(self, qdot):
        rate = self._scale * qdot
        if self._type in _TURNING:
            return Twist(Vector(), self._axis * rate)
        if self._type in _SLIDING:
            return Twist(self._axis * rate, Vector())
        return Twist()


class Segment:
    """A joint and the fixed frame from it to the next joint."""

    def __init__(self, *args):
        args = list(args)
        if len(args) == 1 and isinstance(args[0], Segment):
            other = args[0]
            self._name, self._joint = other._name, Joint(other._joint)
            self._tip = Frame(other._tip)
            return
        self._name = args.pop(0) if args and isinstance(args[0], str) else 'NoName'
        self._joint = Joint(args[0]) if args else Joint()
        tip = args[1] if len(args) > 1 else Frame()
        # KDL keeps the tip frame as seen from the joint at zero, so that
        # pose(q) is the joint's pose times it.
        self._tip = self._joint.pose(0).Inverse() * tip

    def getName(self):
        return self._name

    def getJoint(self):
        return self._joint

    def getFrameToTip(self):
        return self._joint.pose(0) * self._tip

    def pose(self, q):
        return self._joint.pose(q) * self._tip

    def twist(self, q, qdot):
        return self._joint.twist(qdot).RefPoint(self._joint.pose(q).M * self._tip.p)


class Chain:
    """Segments end to end, base first."""

    def __init__(self, other=None):
        self._segments = []
        self._joints = 0
        self._compiled = None
        if other is not None:
            self.addChain(other)

    def addSegment(self, segment):
        self._segments.append(Segment(segment))
        if segment.getJoint().getType() != JointType.Fixed:
            self._joints += 1
        self._compiled = None

    def addChain(self, chain):
        for segment in list(chain._segments):
            self.addSegment(segment)

    def getNrOfJoints(self):
        return self._joints

    def getNrOfSegments(self):
        return len(self._segments)

    def getSegment(self, i):
        return self._segments[i]

    def _compile(self):
        """Return the chain as arrays, for the solvers: worked out once, until it grows."""
        if self._compiled is None:
            self._compiled = _Compiled(self._segments)
        return self._compiled


def _homogeneous(frame):
    """Return a Frame as a 4x4 array."""
    out = np.eye(4)
    out[:3, :3] = frame._M._array()
    out[:3, 3] = frame._p._d
    return out


class _Compiled:
    """
    A chain worked out ahead, so that a solver's inner loop is a few array calls.

    A solver asks the same thing hundreds of times a second: where is the tip,
    and where is each joint's axis, for these joint values. Done segment by
    segment with a numpy call for each small product, that was 6 ms an IK
    solve (measured 2026-11-12); this form is what brought it down.

    Everything that does not depend on the joint values is multiplied out
    here. With `H_k(q)` joint k's own turn, the tip is

        F0 . H_0(q0) . E_1 . H_1(q1) . E_2 ... H_n-1(qn-1) . E_n

    where `F0` holds every fixed segment before the first joint and that
    joint's origin, each `E_k` holds what lies between two joints, and the
    last holds everything after the last one. A turn about a fixed axis `a`
    is `a.aT + cos(q)(I - a.aT) + sin(q)[a]x`, so `H_k(q) . E_k+1` is
    `k0 + cos(q) k1 + sin(q) k2` for three constant matrices: no rotation is
    ever built in the loop. A sliding joint adds `q k3` instead.

    The product up to, and not including, joint k's turn is a frame whose
    position is a point on that joint's axis and whose rotation carries the
    axis into the base frame: exactly what a Jacobian column needs.

    `segments` keeps the plain per-segment form too, for the rare question
    about part of a chain.
    """

    def __init__(self, segments):
        self.segments = []
        for segment in segments:
            joint = segment._joint
            kind = (1 if joint._type in _TURNING
                    else 2 if joint._type in _SLIDING else 0)
            self.segments.append((kind, np.array(joint._origin._d),
                                  np.array(joint._axis._d),
                                  segment._tip._M._array(),
                                  np.array(segment._tip._p._d),
                                  joint._scale, joint._offset))

        movable = [s for s in segments if s._joint._type != JointType.Fixed]
        n = self.n = len(movable)
        # between[k]: every fixed thing from joint k-1's turn to joint k's.
        between = [np.eye(4) for _ in range(n + 1)]
        k = 0
        for segment in segments:
            joint = segment._joint
            if joint._type != JointType.Fixed:
                origin = np.eye(4)
                origin[:3, 3] = joint._origin._d
                between[k] = between[k] @ origin
                k += 1
            between[k] = between[k] @ _homogeneous(segment._tip)
        self.f0 = between[0]
        self.k0 = np.zeros((n, 4, 4))
        self.k1 = np.zeros((n, 4, 4))
        self.k2 = np.zeros((n, 4, 4))
        k3 = np.zeros((n, 4, 4))
        self.axes = np.zeros((n, 3))
        self.sliding = np.zeros(n, dtype=bool)
        self.scale = np.ones(n)
        self.offset = np.zeros(n)
        for k, segment in enumerate(movable):
            joint = segment._joint
            a = np.array(joint._axis._d)
            after = between[k + 1]
            self.axes[k] = a
            self.scale[k], self.offset[k] = joint._scale, joint._offset
            if joint._type in _TURNING:
                along = np.zeros((4, 4))
                along[:3, :3] = np.outer(a, a)
                along[3, 3] = 1.0
                across = np.zeros((4, 4))
                across[:3, :3] = np.eye(3) - np.outer(a, a)
                cross = np.zeros((4, 4))
                cross[:3, :3] = [[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]]
                self.k0[k] = along @ after
                self.k1[k] = across @ after
                self.k2[k] = cross @ after
            else:
                self.sliding[k] = True
                self.k0[k] = after
                k3[k, :3, 3] = a
        self.k3 = k3 if self.sliding.any() else None
        self.plain = bool(np.all(self.scale == 1.0) and np.all(self.offset == 0.0))
        self.axes_t = np.ascontiguousarray(self.axes.T)

    def frames(self, q):
        """(each joint's frame as (n, 4, 4), the tip's 4x4), for joint values `q`."""
        value = q if self.plain else self.scale * q + self.offset
        step = (self.k0 + np.cos(value)[:, None, None] * self.k1
                + np.sin(value)[:, None, None] * self.k2)
        if self.k3 is not None:
            step = step + value[:, None, None] * self.k3
        frames = np.empty((self.n, 4, 4))
        frame = self.f0
        for k in range(self.n):
            frames[k] = frame
            frame = frame @ step[k]
        return frames, frame

    def jacobian(self, frames, tip):
        """Return the tip's velocity and turning rate per unit of each joint, base frame."""
        axes = np.einsum('kij,kj->ik', frames[:, :3, :3], self.axes)
        arm = tip[:3, 3][:, None] - frames[:, :3, 3].T
        jac = np.empty((6, self.n))
        jac[0] = axes[1] * arm[2] - axes[2] * arm[1]
        jac[1] = axes[2] * arm[0] - axes[0] * arm[2]
        jac[2] = axes[0] * arm[1] - axes[1] * arm[0]
        jac[3:6] = axes
        if self.k3 is not None:
            jac[0:3, self.sliding] = axes[:, self.sliding]
            jac[3:6, self.sliding] = 0.0
        return jac


def _turn(axis, angle):
    """Rotation.Rot2 as a 3x3 array."""
    x, y, z = axis
    ct, st = math.cos(angle), math.sin(angle)
    vt = 1 - ct
    return np.array([
        [ct + vt * x * x, -z * st + vt * x * y, y * st + vt * x * z],
        [z * st + vt * x * y, ct + vt * y * y, -x * st + vt * y * z],
        [-y * st + vt * x * z, x * st + vt * y * z, ct + vt * z * z]])


def _forward(segments, q, count):
    """Return the pose after the first `count` segments, one at a time: (3x3, 3)."""
    rotation = np.eye(3)
    position = np.zeros(3)
    j = 0
    for kind, origin, axis, tip_m, tip_p, scale, offset in segments[:count]:
        if kind == 0:
            position = position + rotation @ tip_p
            rotation = rotation @ tip_m
            continue
        value = scale * q[j] + offset
        j += 1
        if kind == 1:
            turn = _turn(axis, value)
            position = position + rotation @ (origin + turn @ tip_p)
            rotation = rotation @ turn @ tip_m
        else:
            position = position + rotation @ (origin + axis * value + tip_p)
            rotation = rotation @ tip_m
    return rotation, position


class _Solver:
    """What every KDL solver answers about its last call."""

    def __init__(self, chain):
        self._chain = chain
        self._error = E_NOERROR

    def getError(self):
        return self._error

    def strError(self, error):
        return _ERROR_TEXT.get(error, 'UNKNOWN ERROR')

    def updateInternalDataStructures(self):
        pass


class ChainFkSolverPos_recursive(_Solver):
    """Where a chain's tip is, for given joint values."""

    def JntToCart(self, q_in, p_out, segmentNr=-1):
        """
        Fill the Frame `p_out` with the pose after `segmentNr` segments. 0 when it worked.

        PyKDL also takes a list of Frames here, and fills none of them
        (measured 2026-11-12: it returns 0 and leaves each the identity), so
        that form is not offered.
        """
        chain = self._chain
        compiled = chain._compile()
        total = chain.getNrOfSegments()
        count = total if segmentNr < 0 else segmentNr
        if not isinstance(p_out, Frame):
            raise TypeError('JntToCart fills one Frame')
        if q_in.rows() != chain.getNrOfJoints():
            self._error = E_SIZE_MISMATCH
        elif count > total:
            self._error = E_OUT_OF_RANGE
        else:
            if count == total:
                tip = compiled.frames(q_in._q)[1]
                p_out._set(tip[:3, :3], tip[:3, 3])
            else:
                p_out._set(*_forward(compiled.segments, q_in._q, count))
            self._error = E_NOERROR
        return self._error


class ChainJntToJacSolver(_Solver):
    """A chain's Jacobian at given joint values: tip motion in the base frame."""

    def JntToJac(self, q_in, jac, seg_nr=-1):
        chain = self._chain
        total = chain.getNrOfSegments()
        count = total if seg_nr < 0 else seg_nr
        if count > total:
            self._error = E_OUT_OF_RANGE
        elif (q_in.rows() != chain.getNrOfJoints()
              or jac.columns() != chain.getNrOfJoints()):
            self._error = E_SIZE_MISMATCH
        else:
            # Part of a chain is a chain: the joints past it move nothing.
            compiled = (chain._compile() if count == total
                        else _Compiled(chain._segments[:count]))
            frames, tip = compiled.frames(q_in._q[:compiled.n])
            jac._j[:] = 0.0
            jac._j[:, :compiled.n] = compiled.jacobian(frames, tip)
            self._error = E_NOERROR
        return self._error


def _get_rot(d):
    """Rotation.GetRot on nine floats, as three: the IK's inner loop's copy."""
    eps, eps2 = EPSILON, EPSILON * 10
    if (abs(d[1] - d[3]) < eps and abs(d[2] - d[6]) < eps
            and abs(d[5] - d[7]) < eps):
        if (abs(d[1] + d[3]) < eps2 and abs(d[2] + d[6]) < eps2
                and abs(d[5] + d[7]) < eps2
                and abs(d[0] + d[4] + d[8] - 3) < eps2):
            return (0.0, 0.0, 0.0)
        xx, yy, zz = (d[0] + 1) / 2, (d[4] + 1) / 2, (d[8] + 1) / 2
        xy, xz, yz = (d[1] + d[3]) / 4, (d[2] + d[6]) / 4, (d[5] + d[7]) / 4
        if xx > yy and xx > zz:
            x = math.sqrt(xx)
            y, z = xy / x, xz / x
        elif yy > zz:
            y = math.sqrt(yy)
            x, z = xy / y, yz / y
        else:
            z = math.sqrt(zz)
            x, y = xz / z, yz / z
        return (math.pi * x, math.pi * y, math.pi * z)
    axis = Vector(d[7] - d[5], d[2] - d[6], d[3] - d[1])
    angle = math.atan2(axis.Norm() / 2, (d[0] + d[4] + d[8] - 1) / 2)
    axis.Normalize()
    x, y, z = axis._d
    return (x * angle, y * angle, z * angle)


def _pose_error(tip, goal_m, goal_p, weights):
    """Return KDL's diff(tip, goal), weighed: the step in position, then the turn."""
    rotation = tip[:3, :3]
    out = np.empty(6)
    out[0:3] = goal_p - tip[:3, 3]
    out[3:6] = rotation @ _get_rot((rotation.T @ goal_m).ravel().tolist())
    out *= weights
    return out


class ChainIkSolverPos_LMA(_Solver):
    """
    Joint values that put a chain's tip on a pose: KDL's Levenberg-Marquardt.

    `L` weighs the six parts of the error, position x y z then turn x y z;
    without one it is (1, 1, 1, 0.01, 0.01, 0.01). `eps` is how small the
    weighted error must get, `maxiter` how many steps it may take, and
    `eps_joints` the joint step under which it gives up.

    The loop is chainiksolverpos_lma.cpp's, statement for statement: the
    same damping, the same order of tests, the same return codes. That is on
    purpose. Teleop's behaviour near the arm's limits and in its locks was
    tuned on what this loop does when it cannot get there, not only on what
    it answers when it can.
    """

    def __init__(self, chain, *args, **kwargs):
        super().__init__(chain)
        args = list(args)
        if args and not isinstance(args[0], (int, float, np.floating, np.integer)):
            weights = np.asarray(args.pop(0), dtype=float).reshape(-1)
        elif 'L' in kwargs:
            weights = np.asarray(kwargs.pop('L'), dtype=float).reshape(-1)
        else:
            weights = np.array([1.0, 1.0, 1.0, 0.01, 0.01, 0.01])
        if weights.shape != (6,):
            raise TypeError('L is six numbers')
        names = ('eps', 'maxiter', 'eps_joints')
        values = dict(zip(names, args))
        if len(args) > len(names) or set(values) & set(kwargs) or set(kwargs) - set(names):
            raise TypeError('ChainIkSolverPos_LMA(chain, [L], eps, maxiter, eps_joints)')
        values.update(kwargs)
        self._weights = weights
        self._eps = float(values.get('eps', 1e-5))
        self._maxiter = int(values.get('maxiter', 500))
        self._eps_joints = float(values.get('eps_joints', 1e-15))
        self._joints = chain.getNrOfJoints()
        self.lastNrOfIter = 0
        self.lastDifference = 0.0

    def updateInternalDataStructures(self):
        self._joints = self._chain.getNrOfJoints()

    def _done(self, error, q, q_out, iterations, difference):
        q_out._q[:] = q
        self.lastNrOfIter = iterations
        self.lastDifference = difference
        self._error = error
        return error

    def CartToJnt(self, q_init, p_in, q_out):
        """Fill `q_out`, starting the search from `q_init`. 0 when it got there."""
        chain = self._chain
        n = self._joints
        if n != chain.getNrOfJoints():
            self._error = E_NOT_UP_TO_DATE
            return self._error
        if n != q_init.rows() or n != q_out.rows():
            self._error = E_SIZE_MISMATCH
            return self._error
        compiled = chain._compile()
        weights = self._weights
        column_weights = weights[:, None]
        eps, eps_joints = self._eps, self._eps_joints
        eps_joints_squared = eps_joints * eps_joints
        goal_m = p_in._M._array()
        goal_p = np.array(p_in._p._d)
        sqrt, svd = math.sqrt, np.linalg.svd

        v = 2.0
        lam = 10.0
        q = q_init._q.astype(float)
        frames, tip = compiled.frames(q)
        delta = _pose_error(tip, goal_m, goal_p, weights)
        delta_norm = sqrt(delta @ delta)
        if delta_norm < eps:
            return self._done(E_NOERROR, q, q_out, 0, delta_norm)
        jac = column_weights * compiled.jacobian(frames, tip)

        for i in range(self._maxiter):
            u, s, vt = svd(jac, full_matrices=False)
            diffq = (s / (s * s + lam) * (delta @ u)) @ vt
            grad = delta @ jac
            if np.abs(diffq).max() < eps_joints:
                return self._done(E_INCREMENT_JOINTS_TOO_SMALL, q, q_out, i, delta_norm)
            if grad @ grad < eps_joints_squared:
                return self._done(E_GRADIENT_JOINTS_TOO_SMALL, q, q_out, i, delta_norm)
            q_new = q + diffq
            frames, tip = compiled.frames(q_new)
            delta_new = _pose_error(tip, goal_m, goal_p, weights)
            delta_new_norm = sqrt(delta_new @ delta_new)
            rho = delta_norm * delta_norm - delta_new_norm * delta_new_norm
            rho /= diffq @ (lam * diffq + grad)
            if rho > 0:
                q = q_new
                delta = delta_new
                delta_norm = delta_new_norm
                if delta_norm < eps:
                    return self._done(E_NOERROR, q, q_out, i, delta_norm)
                jac = column_weights * compiled.jacobian(frames, tip)
                tmp = 2 * rho - 1
                lam = lam * max(1 / 3.0, 1 - tmp * tmp * tmp)
                v = 2.0
            else:
                lam = lam * v
                v = 2 * v
        return self._done(E_MAX_ITERATIONS_EXCEEDED, q, q_out, self._maxiter, delta_norm)


__all__ = [
    'Chain', 'ChainFkSolverPos_recursive', 'ChainIkSolverPos_LMA',
    'ChainJntToJacSolver', 'Equal', 'Frame', 'Jacobian', 'JntArray', 'Joint', 'Rotation',
    'Segment', 'Twist', 'Vector', 'diff', 'dot',
]
