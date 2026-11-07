# A vibration sensor on the arm, as the flashlight's ESP32 sums it (D-065,
# docs/flashlight.md s11), on /station/vibration from flashlight_driver.
# The board reads the sensor every 0.5 ms and says each window's lowest,
# highest and mean reading, in mV at its pin. Each message holds the windows
# that arrived since the last one, oldest first; the three lists are the
# same length.

std_msgs/Header header        # stamp: when the driver took the newest window
float32 window_s              # each window's length (0.01)
float32[] low_mv
float32[] high_mv
float32[] mean_mv
