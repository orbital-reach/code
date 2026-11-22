# What the control panel's lights show (D-072). The station's GUI works
# them out (arm_station's panel/startup.py) and publishes them on
# /station/panel/lights, latched; panel_driver sends them to the panel's
# Pi, which does the blinking, so a busy station never makes one stutter.
# docs/control-panel.md section 11 has what each light means.

uint8 OFF=0
uint8 ON=1
uint8 SLOW=2            # a slow blink: 2.0 s a cycle
uint8 BLINK=3           # 1.0 s a cycle
uint8 FAST=4            # 0.4 s a cycle; never faster (panel/startup.py says why)

string[] name           # a light: A-J, help, or a button's or a knob's own,
                        # by its name in panel.yaml
uint8[] pattern         # one of the above, for the name at the same index
