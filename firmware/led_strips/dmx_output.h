#pragma once
// DMX512 transmitter for the LED strip decoders. led-strips.yaml calls
// begin() once at boot, set() from each strip colour's output, and
// frame_rate() for the "DMX frame rate" sensor on the web page.
//
// Wiring (firmware/led_strips/led-strips.yaml has the whole chain):
//   ESP32 TX2 (GPIO17) -> MAX485 DI;  MAX485 A/B -> decoder D+/D-.
//
// A DMX frame is: a BREAK (line held low, at least 88 us), a short MARK, then
// a start code (0 = dimmer data) and up to 512 one-byte channel values, at
// 250 kbaud, 8 data bits, no parity, 2 stop bits. The decoder at address 001
// reads channels 1-12: output 1 = 1,2,3 (R,G,B), output 2 = 4,5,6, and so on.
//
// Frames are sent by a FreeRTOS task of their own, not from ESPHome's loop.
// A write blocks for the ~23 ms a frame takes; in its own task that blocks
// only DMX, and the web page and the lights' fades keep running whatever the
// UART does. If the task ever stalls, "DMX frame rate" drops to 0.

#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>

#include "driver/uart.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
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
// Idle line after each break, before the next frame: the mark-after-break.
// With ~23 ms per frame this gives about 30 frames a second.
static const uint32_t GAP_MS = 10;

// levels[n] is channel n; levels[0] is the start code and stays 0. ESPHome's
// loop writes it through set(); the task copies it out under the same lock.
static uint8_t levels[1 + CHANNELS] = {};
static portMUX_TYPE levels_lock = portMUX_INITIALIZER_UNLOCKED;
static std::atomic<uint32_t> frames_sent{0};
static TaskHandle_t task_handle = nullptr;

// channel 1..512; level 0.0..1.0, as ESPHome hands it to a float output.
inline void set(int channel, float level) {
  if (channel < 1 || channel > CHANNELS)
    return;
  if (level < 0.0f)
    level = 0.0f;
  if (level > 1.0f)
    level = 1.0f;
  const uint8_t value = static_cast<uint8_t>(lroundf(level * 255.0f));
  portENTER_CRITICAL(&levels_lock);
  levels[channel] = value;
  portEXIT_CRITICAL(&levels_lock);
}

// Each pass sends the data, then a break. The break that ends one frame is
// the one that starts the next, and GAP_MS of idle line is its
// mark-after-break. The very first frame has no break in front of it, so the
// decoder ignores it; every frame after that is valid.
static void send_task(void *) {
  static uint8_t frame[1 + CHANNELS];
  for (;;) {
    portENTER_CRITICAL(&levels_lock);
    memcpy(frame, levels, sizeof(frame));
    portEXIT_CRITICAL(&levels_lock);
    // With no transmit buffer this returns only once the frame and its
    // break are on the wire.
    uart_write_bytes_with_break(PORT, reinterpret_cast<const char *>(frame), sizeof(frame), BREAK_BITS);
    frames_sent.fetch_add(1, std::memory_order_relaxed);
    vTaskDelay(pdMS_TO_TICKS(GAP_MS));
  }
}

inline void begin() {
  if (task_handle != nullptr)
    return;
  uart_config_t cfg{};
  cfg.baud_rate = 250000;
  cfg.data_bits = UART_DATA_8_BITS;
  cfg.parity = UART_PARITY_DISABLE;
  cfg.stop_bits = UART_STOP_BITS_2;
  cfg.flow_ctrl = UART_HW_FLOWCTRL_DISABLE;
  cfg.source_clk = UART_SCLK_DEFAULT;
  // No transmit buffer (0), so writes block their caller, which is only ever
  // send_task. The receive side is unused; 256 is the smallest size the
  // driver accepts that is above its 128-byte FIFO.
  esp_err_t err = uart_driver_install(PORT, 256, 0, 0, nullptr, 0);
  if (err == ESP_OK)
    err = uart_param_config(PORT, &cfg);
  if (err == ESP_OK)
    err = uart_set_pin(PORT, TX_PIN, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE);
  // At least 4 idle bit times (16 us) between transmissions: the standard's
  // 8 us mark-after-break even if GAP_MS were ever cut to nothing.
  if (err == ESP_OK)
    err = uart_set_tx_idle_num(PORT, 4);
  if (err != ESP_OK) {
    ESP_LOGE(TAG, "UART2 setup failed: %s. No DMX will be sent.", esp_err_to_name(err));
    return;
  }
  // Core 1, away from the Wi-Fi stack on core 0. Priority 5 is above
  // ESPHome's loop, so a busy loop cannot starve DMX; the task spends almost
  // all its time blocked on the UART or in vTaskDelay.
  if (xTaskCreatePinnedToCore(send_task, "dmx", 3072, nullptr, 5, &task_handle, 1) != pdPASS) {
    task_handle = nullptr;
    ESP_LOGE(TAG, "Could not start the DMX task. No DMX will be sent.");
    return;
  }
  ESP_LOGI(TAG, "DMX out on GPIO%d (UART2), 250 kbaud 8N2, %d channels, own task", TX_PIN, CHANNELS);
}

// Frames per second since the previous call: about 30 when healthy, 0 if the
// task has stalled. The first call has nothing to compare with, so NAN.
inline float frame_rate() {
  static uint32_t last_frames = 0;
  static int64_t last_us = 0;
  const uint32_t frames = frames_sent.load(std::memory_order_relaxed);
  const int64_t now_us = esp_timer_get_time();
  float rate = NAN;
  if (last_us != 0 && now_us > last_us)
    rate = static_cast<float>(frames - last_frames) * 1e6f / static_cast<float>(now_us - last_us);
  last_frames = frames;
  last_us = now_us;
  return rate;
}

}  // namespace dmx
