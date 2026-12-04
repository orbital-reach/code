# The open mission's running time, for the control panel's mission display
# (docs/control-panel.md s3 and s24). The GUI publishes it on
# /station/mission_clock, latched, on every change (arm_station's
# panel/displays.py, MissionTimer): START MISSION starts it, MISSION
# ACCOMPLISHED or going back to the mission list stops it, and it keeps its
# last time until the next START MISSION. panel_driver draws it.

builtin_interfaces/Time stamp   # when `seconds` was the time, by the wall
                                # clock (Python's time.time()), not ROS time:
                                # the GUI and panel_driver share one computer
bool running                    # still counting: add the time since `stamp`
float64 seconds                 # the mission's time at `stamp`; 0 before any
