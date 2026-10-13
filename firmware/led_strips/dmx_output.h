#pragma once
// DMX512 transmitter for the LED strip decoders. led-strips.yaml calls
// begin() once at boot, set() from each strip colour's output, and
// frame_rate() for the "DMX frame rate" sensor on the web page. strip.yaml
// calls set_blink*() from each strip's blink settings.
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

// Blinking, per strip. Strip n is the decoder output on DMX channels 3n-2,
// 3n-1 and 3n: strips 1-4 on the first decoder, 5-8 on a second at address 013.
// The blink is applied to each frame on its way out, on top of whatever
// colour and brightness ESPHome's light has set; the light itself stays
// steady. Every strip reads the same clock, so strips with the same interval
// blink in step.
static const int MAX_STRIPS = 8;
// The fastest blink allowed: one on-and-off cycle per half second, two
// flashes a second. Flashing from about 3 to 30 times a second can trigger
// seizures in people with photosensitive epilepsy, and these light a whole
// room in front of children. strip.yaml's interval setting stops at the same
// value; this is the second guard.
static const float MIN_BLINK_INTERVAL_S = 0.5f;
// The fade's shape. The firmware is linear, so a pulse that rose and fell
// linearly in DMX would look to the eye as if it lingered bright and then
// dropped. Raising the envelope to this power evens it out. ESTIMATED, not
// tuned; it belongs with the brightness curve when that is tuned.
static const float FADE_GAMMA = 2.2f;

struct Blink {
  bool on = false;
  float interval_s = 1.0f;  // one full on-and-off cycle
  bool fade = false;        // false: hard on and off; true: a smooth pulse
  // New options (separate on and off times, a second colour) go here, each
  // with a default that keeps the behaviour above.
};
static Blink blinks[MAX_STRIPS];  // guarded by levels_lock, like levels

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

// strip 1..MAX_STRIPS. Out-of-range strips are ignored.
inline void set_blink(int strip, bool on) {
  if (strip < 1 || strip > MAX_STRIPS)
    return;
  portENTER_CRITICAL(&levels_lock);
  blinks[strip - 1].on = on;
  portEXIT_CRITICAL(&levels_lock);
}

inline void set_blink_interval(int strip, float seconds) {
  if (strip < 1 || strip > MAX_STRIPS || !(seconds > 0.0f))
    return;
  if (seconds < MIN_BLINK_INTERVAL_S)
    seconds = MIN_BLINK_INTERVAL_S;
  portENTER_CRITICAL(&levels_lock);
  blinks[strip - 1].interval_s = seconds;
  portEXIT_CRITICAL(&levels_lock);
}

inline void set_blink_fade(int strip, bool fade) {
  if (strip < 1 || strip > MAX_STRIPS)
    return;
  portENTER_CRITICAL(&levels_lock);
  blinks[strip - 1].fade = fade;
  portEXIT_CRITICAL(&levels_lock);
}

// How bright a strip is at time t_s, 0..1, as a share of its set brightness.
// Both kinds are centred on the middle of the cycle, so a fading strip and a
// hard-blinking one with the same interval peak together.
static float envelope(const Blink &b, double t_s) {
  if (!b.on)
    return 1.0f;
  const double phase = fmod(t_s, static_cast<double>(b.interval_s)) / b.interval_s;  // 0..1
  if (!b.fade)
    return (phase >= 0.25 && phase < 0.75) ? 1.0f : 0.0f;
  const float rise = 0.5f - 0.5f * cosf(6.2831853f * static_cast<float>(phase));  // 0, 1 at 0.5, 0
  return powf(rise, FADE_GAMMA);
}

// Each pass sends the data, then a break. The break that ends one frame is
// the one that starts the next, and GAP_MS of idle line is its
// mark-after-break. The very first frame has no break in front of it, so the
// decoder ignores it; every frame after that is valid.
static void send_task(void *) {
  static uint8_t frame[1 + CHANNELS];
  for (;;) {
    static Blink blink[MAX_STRIPS];
    portENTER_CRITICAL(&levels_lock);
    memcpy(frame, levels, sizeof(frame));
    memcpy(blink, blinks, sizeof(blink));
    portEXIT_CRITICAL(&levels_lock);
    const double now_s = static_cast<double>(esp_timer_get_time()) / 1e6;
    for (int s = 0; s < MAX_STRIPS; s++) {
      const float e = envelope(blink[s], now_s);
      if (e >= 1.0f)
        continue;
      for (int c = 3 * s + 1; c <= 3 * s + 3 && c <= CHANNELS; c++)
        frame[c] = static_cast<uint8_t>(lroundf(frame[c] * e));
    }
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
