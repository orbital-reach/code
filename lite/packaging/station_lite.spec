# -*- mode: python -*-
"""
Station Lite as one folder, by PyInstaller. D-069, docs/station-lite.md s7 step 4.

    cd lite/packaging
    pyinstaller --noconfirm station_lite.spec           # dist/StationLite, which git ignores
    STATION_LITE_SELFTEST=30 dist/StationLite/StationLite

The second line runs the package's selftest (station_lite/app.py): Lite
starts, Q is held for a second, and one line says how it went, on stdout
and in selftest.json in Lite's own folder.

PyInstaller builds for the system it runs on: run on Windows, this makes
Windows' StationLite folder (the installer, step 5, wraps it); run here, a
Linux one, which is how it was first tried (2026-11-22). The Python that
runs PyInstaller is the one packaged: 3.11 or newer (the station reads its
files with tomllib), with PyQt5, numpy, pygame and PyYAML, the four
packages a running Lite loads besides its own and Python's (2026-11-23,
Block Tower Training open). Here: `python3 -m venv --system-site-packages`
and `pip install pyinstaller` in it (6.22.3). Built from a shell with ROS
sourced, the folder held the same 991 files as from one without, once
Gazebo's transport was left out (below).

Before it, on the station host: lite/tools/make_voice.py (the voice) and
the two --check tools (lite/tools/expand_urdf.py with ROS sourced,
reduce_meshes.py).

What goes in, and where, so that each file is where its code looks:

    Lite's code and its stand-ins (rclpy, PyKDL, the message packages),
    found first, so the package carries no ROS at all (app.check_path
    refuses to start on anything else)
    arm_station, arm_teleop, arm_vision, and arm_gazebo's scripts (the
    twin's rules): the station's own code, unchanged
    data/              lite/data: the expanded descriptions, the reduced
                       meshes, the message definitions, the voice
    arm_station/...    arm_station's resources, missions_seed and
                       objects_seed, beside its code, where it reads them
    packages/<name>/   each package Lite carries (station_lite/paths.py,
                       CARRIED, and arm_gazebo's scenes): its config/ and
                       rviz/, what Lite reads through the package finder;
                       not arm_description's own meshes, which Lite does not
                       draw (it draws data/meshes)

Python's UTF-8 mode is set in the program (run_lite.utf8_mode says why).
"""

from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_submodules

WS = Path(SPECPATH).resolve().parents[1]
LITE, SRC = WS / 'lite', WS / 'src'
PATHS = [LITE / 'standins', LITE, SRC / 'arm_station', SRC / 'arm_teleop', SRC / 'arm_vision',
         SRC / 'arm_gazebo' / 'scripts']
CARRIED = ('arm_bringup', 'arm_description', 'arm_hardware', 'arm_station', 'arm_teleop',
           'arm_vision', 'arm_gazebo')
# First, as run_lite.set_path puts them: collect_submodules below and the
# analysis find Lite's stand-ins before anything of ROS a shell may have.
sys.path[:0] = [str(p) for p in PATHS]

datas = [(str(LITE / 'data'), 'data')]
for sub in ('resources', 'missions_seed', 'objects_seed'):
    datas.append((str(SRC / 'arm_station' / 'arm_station' / sub), f'arm_station/{sub}'))
for package in CARRIED:
    for sub in ('config', 'rviz'):
        if (SRC / package / sub).is_dir():
            datas.append((str(SRC / package / sub), f'packages/{package}/{sub}'))

standins = [p.stem if p.is_file() else p.name for p in (LITE / 'standins').iterdir()
            if p.name != '__pycache__' and (p.is_dir() or p.suffix == '.py')]
hidden = []
for name in standins + ['station_lite', 'arm_station', 'arm_teleop', 'arm_vision']:
    hidden += collect_submodules(name)
hidden += ['sim_scenes', 'twin_scene', 'twin_description', 'sim_objects', 'sim_view_objects']

a = Analysis([str(LITE / 'run_lite.py')], pathex=[str(p) for p in PATHS], datas=datas,
             hiddenimports=hidden,
             # Never loaded by Lite: GTK's bindings, Tk; OpenCV, which only the
             # station's camera programs use (tag detection, the radar and
             # shake views) and SAVE TAG AS (objects/printing.py, which says
             # so to the teacher: Lite has no camera to read a tag); and
             # Gazebo's transport, which twin_scene.py imports to drive a
             # Gazebo, where Lite draws the twin itself. A shell with ROS
             # sourced has gz on its path, and it went in (2026-11-23).
             excludes=['gi', 'tkinter', 'cv2', 'gz'])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [('X utf8_mode=1', None, 'OPTION')], exclude_binaries=True,
          name='StationLite', console=False)
coll = COLLECT(exe, a.binaries, a.datas, name='StationLite')
