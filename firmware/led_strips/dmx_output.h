#pragma once
// DMX512 transmitter for the LED strip decoders. led-strips.yaml calls set()
// from each strip colour's output and send_frame() on a timer.
//
// Wiring (firmware/led_strips/led-strips.yaml has the whole chain):
//   ESP32 TX2 (GPIO17) -> MAX485 DI;  MAX485 A/B -> decoder D+/D-.
//
// A DMX frame is: a BREAK (line held low, at least 88 us), a short MARK, then
// a start code (0 = dimmer data) and up to 512 one-byte channel values, at
// 250 kbaud, 8 data bits, no parity, 2 stop bits. The decoder at address 001
// reads channels 1-12: output 1 = 1,2,3 (R,G,B), output 2 = 4,5,6, and so on.

#include <cmath>
#include <cstdint>

#include "driver/uart.h"
#include "esphome/core/log.h"

namespace dmx {

static const char *const TAG = "dmx";

// UART0 is the USB serial port (logger and flashing), so DMX uses UART2.
static const uart_port_t PORT = UART_NUM_2;
// Silkscreen "TX2" on the 30-pin DevKit V1 (docs/pinouts/).
static const int TX_PIN = 17;
static const int CHANNELS = 512;
// The break, in bit times at 250 kbaud (4 us each): 44 is 176 us, twice the
// standard's 88 us minimum and what most lighting consoles send.
static const int BREAK_BITS = 44;

// frame[0] is the start code; frame[n] is channel n.
static uint8_t frame[1 + CHANNELS] = {};
static bool ready = false;
static bool failed = false;

inline bool begin() {
  if (failed)
    return false;
  uart_config_t cfg{};
  cfg.baud_rate = 250000;
  cfg.data_bits = UART_DATA_8_BITS;
  cfg.parity = UART_PARITY_DISABLE;
  cfg.stop_bits = UART_STOP_BITS_2;
  cfg.flow_ctrl = UART_HW_FLOWCTRL_DISABLE;
  cfg.source_clk = UART_SCLK_DEFAULT;
  // The transmit buffer holds more than one frame, so send_frame() returns at
  // once and the UART interrupt clocks the frame out (about 23 ms) while
  // ESPHome's loop carries on. The receive side is unused; 256 is the
  // smallest size the driver accepts that is above its 128-byte FIFO.
  esp_err_t err = uart_driver_install(PORT, 256, 1024, 0, nullptr, 0);
  if (err == ESP_OK)
    err = uart_param_config(PORT, &cfg);
  if (err == ESP_OK)
    err = uart_set_pin(PORT, TX_PIN, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE);
  // At least 4 idle bit times (16 us) between transmissions, so the mark
  // after each break meets the standard's 8 us even if two frames queue.
  if (err == ESP_OK)
    err = uart_set_tx_idle_num(PORT, 4);
  if (err != ESP_OK) {
    ESP_LOGE(TAG, "UART2 setup failed: %s. No DMX will be sent.", esp_err_to_name(err));
    failed = true;
    return false;
  }
  ESP_LOGI(TAG, "DMX out on GPIO%d (UART2), 250 kbaud 8N2, %d channels", TX_PIN, CHANNELS);
  ready = true;
  return true;
}

// channel 1..512; level 0.0..1.0, as ESPHome hands it to a float output.
inline void set(int channel, float level) {
  if (channel < 1 || channel > CHANNELS)
    return;
  if (level < 0.0f)
    level = 0.0f;
  if (level > 1.0f)
    level = 1.0f;
  frame[channel] = static_cast<uint8_t>(lroundf(level * 255.0f));
}

// Sends one frame: the data, then a break. The break that ends this frame is
// the one that starts the next, and the idle line until the next call is its
// mark-after-break. The very first frame has no break in front of it, so the
// decoder ignores it; every frame after that is valid.
inline void send_frame() {
  if (!ready && !begin())
    return;
  uart_write_bytes_with_break(PORT, reinterpret_cast<const char *>(frame), sizeof(frame), BREAK_BITS);
}

}  // namespace dmx
