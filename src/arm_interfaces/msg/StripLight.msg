# One LED strip's lighting, as a teacher chose it.

string strip            # the strip's id in ~/.config/arm_station/lights.toml,
                        # e.g. "ceiling". An id this machine does not have is
                        # ignored, so a mission made elsewhere still loads.
uint8 red               # the colour as the teacher saw it on screen (sRGB)
uint8 green
uint8 blue
float32 brightness      # 0.0-1.0 as the eye sees it; 0 is off. The lights
                        # node maps it to DMX through lights.toml's curve.
Blink blink
