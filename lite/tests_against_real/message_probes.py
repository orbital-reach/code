"""
The same questions put to ROS's message classes and to Station Lite's.

Run in two worlds. dump_real_messages.py runs it under a sourced ROS and
prints what the real classes answer; test_messages.py runs it on the
stand-ins and compares. So this file imports nothing from either: it is
handed the classes, and a `wire` function that does to a message what
publishing it does.
"""

import array
import math
from pathlib import Path
import re

import numpy

DEFINITIONS = Path(__file__).resolve().parents[1] / 'data' / 'interfaces'
_CONSTANT = re.compile(r'^\s*\S+\s+([A-Z][A-Z0-9_]*)\s*=')

# Each is one Python expression. `<package>.<Name>` is a message class;
# `wire(m)` is `m` as a subscriber would get it. An exception is an answer
# too: its type's name is what is compared.
PROBES = (
    # what a field holds once set
    'sensor_msgs.Joy(axes=[0.1, 0.5], buttons=[0, 1])',
    'sensor_msgs.Joy(axes=(0.25, -1.0)).axes',
    'std_msgs.Float32(data=0.1).data',
    'sensor_msgs.JointState(name=["a", "b"], position=[0.1, 0.2])',
    'sensor_msgs.JointState(position=array.array("d", [1.0])).position',
    'sensor_msgs.CameraInfo(k=[0.5] * 9).k',
    'sensor_msgs.CameraInfo(k=numpy.zeros(9)).k',
    'trajectory_msgs.JointTrajectoryPoint(positions=[0.1, 0.2]).positions',
    'std_msgs.Int32(data=True).data',
    'diagnostic_msgs.DiagnosticStatus(level=b"\\x01").level',
    'visualization_msgs.Marker(type=visualization_msgs.Marker.CUBE).type',
    'std_msgs.Header(stamp=builtin_interfaces.Time(sec=1, nanosec=2))',
    'visualization_msgs.MarkerArray(markers=[visualization_msgs.Marker()])',
    'std_msgs.Float32(data=float("inf")).data',
    'std_msgs.Float64(data=1e300).data',
    # what is refused
    'std_msgs.Float32(data=1)',
    'std_msgs.Float32(data=1e39)',
    'std_msgs.Float64(data=1)',
    'std_msgs.Int32(data=1.0)',
    'std_msgs.Int32(data=2 ** 31)',
    'std_msgs.Int32(data=-2 ** 31).data',
    'std_msgs.Bool(data=1)',
    'std_msgs.String(data=5)',
    'sensor_msgs.Joy(axes=[1])',
    'setattr(sensor_msgs.Joy(), "axes", [1])',
    'setattr(sensor_msgs.Joy(), "buttons", [1.0])',
    'setattr(sensor_msgs.JointState(), "position", array.array("f", [1.0]))',
    'sensor_msgs.Joy(buttons=[1.0])',
    'sensor_msgs.Joy(buttons=[2 ** 31])',
    'sensor_msgs.Joy(nope=1)',
    'sensor_msgs.Joy(axes="12")',
    'sensor_msgs.JointState(name="x")',
    'sensor_msgs.JointState(name=[1])',
    'sensor_msgs.JointState(position=numpy.array([1.0]))',
    'sensor_msgs.JointState(position=array.array("f", [1.0]))',
    'sensor_msgs.CameraInfo(k=[0.0] * 8)',
    'sensor_msgs.CameraInfo(k=numpy.zeros(9, dtype=numpy.float32))',
    'diagnostic_msgs.DiagnosticStatus(level=1)',
    'visualization_msgs.MarkerArray(markers=[1])',
    'std_msgs.Header(stamp=5)',
    'setattr(sensor_msgs.Joy(), "other", 1)',
    # equality and names
    'sensor_msgs.Joy() == sensor_msgs.Joy()',
    'sensor_msgs.Joy(axes=[1.0]) == sensor_msgs.Joy(axes=[1.0])',
    'sensor_msgs.Joy(axes=[1.0]) == sensor_msgs.Joy(axes=[2.0])',
    'sensor_msgs.CameraInfo() == sensor_msgs.CameraInfo()',
    'std_msgs.Bool() == std_msgs.Empty()',
    'repr(std_msgs.Bool(data=True))',
    'repr(std_msgs.Float32(data=0.5))',
    'sensor_msgs.Joy.get_fields_and_field_types()',
    'visualization_msgs.Marker.get_fields_and_field_types()',
    'sensor_msgs.CameraInfo.get_fields_and_field_types()',
    # what crosses the wire
    'wire(std_msgs.Float32(data=0.1)).data',
    'wire(std_msgs.Float64(data=0.1)).data',
    'wire(sensor_msgs.Joy(axes=[0.1, 0.5], buttons=[0, 1]))',
    'wire(sensor_msgs.JointState(name=["a"], position=[0.1], velocity=[0.2]))',
    'wire(sensor_msgs.CameraInfo(k=[0.5] * 9, d=[0.1, 0.2]))',
    'wire(geometry_msgs.Vector3(x=0.1, y=0.2, z=0.3))',
    'wire(std_msgs.ColorRGBA(r=0.1, g=0.2, b=0.3, a=1.0))',
    'wire(visualization_msgs.MarkerArray(markers=[visualization_msgs.Marker('
    'scale=geometry_msgs.Vector3(x=0.1), color=std_msgs.ColorRGBA(r=0.3),'
    ' points=[geometry_msgs.Point(x=0.1)], text="hi")]))',
    'wire(diagnostic_msgs.DiagnosticArray(status=[diagnostic_msgs.DiagnosticStatus('
    'level=b"\\x02", name="n", values=[diagnostic_msgs.KeyValue(key="k", value="v")])]))',
    'wire(trajectory_msgs.JointTrajectory(joint_names=["j"], points=['
    'trajectory_msgs.JointTrajectoryPoint(positions=[0.1],'
    ' time_from_start=builtin_interfaces.Duration(sec=1, nanosec=5))]))',
    'wire(std_msgs.String(data="words")).data',
    'wire(std_msgs.Bool(data=True)).data',
)


def catalog():
    """List (package, name, constant names) for every definition Lite carries."""
    out = []
    for path in sorted(DEFINITIONS.glob('*/msg/*.msg')):
        constants = [found[1] for found in
                     (_CONSTANT.match(line.split('#')[0])
                      for line in path.read_text(encoding='utf-8').splitlines()) if found]
        out.append((path.parts[-3], path.stem, constants))
    return out


def normal(value):
    """Turn an answer into plain JSON that says its type as well as its value."""
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return {'float': repr(value)}
        return value
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, (bytes, bytearray)):
        return {'bytes': list(value)}
    if isinstance(value, array.array):
        return {'array': value.typecode, 'values': [normal(v) for v in value]}
    if isinstance(value, numpy.ndarray):
        return {'ndarray': value.dtype.name, 'values': [normal(v.item()) for v in value]}
    if isinstance(value, (list, tuple)):
        return [normal(v) for v in value]
    if isinstance(value, dict):
        return {str(k): normal(v) for k, v in value.items()}
    if hasattr(value, 'get_fields_and_field_types'):
        package = type(value).__module__.split('.')[0]
        return {'message': f'{package}/{type(value).__name__}',
                'fields': {name: normal(getattr(value, name))
                           for name in value.get_fields_and_field_types()}}
    raise TypeError(f'no plain form for a {type(value).__name__}')


def answers(modules, wire):
    """
    Put every question: {'probes': {...}, 'catalog': {...}}.

    `modules` maps a package's name to its `.msg` module.
    """
    scope = dict(modules, array=array, numpy=numpy, wire=wire)
    probes = {}
    for probe in PROBES:
        try:
            probes[probe] = normal(eval(probe, {'__builtins__': __builtins__}, scope))
        except Exception as error:   # noqa: BLE001 - the kind of refusal is the answer
            probes[probe] = {'raises': type(error).__name__}
    listed = {}
    for package, name, constants in catalog():
        cls = getattr(modules[package], name)
        listed[f'{package}/{name}'] = {
            'default': normal(cls()),
            'wired': normal(wire(cls())),
            'types': cls.get_fields_and_field_types(),
            'constants': {c: normal(getattr(cls, c)) for c in constants},
        }
    return {'probes': probes, 'catalog': listed}
