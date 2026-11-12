# A BNO055 motion sensor on the arm, as the flashlight's ESP32 reads it
# (D-067, docs/flashlight.md s12), on /station/imu from flashlight_driver.
# The chip runs its own fusion in its IMU mode (accelerometer and gyroscope,
# no magnetometer), and the board reads it every 10 ms. Each message holds
# the samples that arrived since the last one, oldest first; the six lists
# are the same length. The axes are the chip's own: where on the arm it sits,
# and so how they line up with the arm's, is not known yet.

std_msgs/Header header          # stamp: when the driver took the newest sample
float32 sample_s                # the board's step between samples (0.01)
float32[] accel_x               # acceleration with gravity taken out by the chip, m/s^2
float32[] accel_y
float32[] accel_z
float32[] turn_x                # turn rate, rad/s
float32[] turn_y
float32[] turn_z
bool has_orientation            # false until the chip's first orientation came
geometry_msgs/Quaternion orientation  # its latest; heading from where it started, not north
uint8 calibration_system        # the chip's own, 0 (none) to 3 (calibrated)
uint8 calibration_gyro
uint8 calibration_accel
