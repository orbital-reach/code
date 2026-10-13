# How one LED strip blinks. docs/led-strips/README.md has what the firmware
# does with it; the lights node passes it through.
#
# More options (separate on and off times, a second colour) can be added
# here later. Each must default to the behaviour below when left at zero.

bool enabled            # false: steady. Not "on": YAML reads on as true,
                        # so `ros2 topic pub` could not set a field of that name.
float32 interval_s      # one full on-and-off cycle, seconds. Never under 0.5:
                        # faster flashing can trigger seizures. The node and
                        # the ESP32 both refuse it.
bool fade               # false: a hard on and off; true: a smooth pulse
