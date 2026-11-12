"""
PyKDL's name, for Station Lite: the numpy stand-in in station_lite/kdl.py.

This folder goes first on Lite's sys.path, so teleop's `import PyKDL as kdl`
finds this file and never a compiled PyKDL. The station does not have this
folder on its path. D-069, docs/station-lite.md.
"""

from station_lite.kdl import *  # noqa: F401,F403
from station_lite.kdl import __all__  # noqa: F401
