// Panel access. TFT_eSPI starts the controller; full-speed pixels go through a queued DMA device.
#pragma once
#include <Arduino.h>
#include <esp_heap_caps.h>

constexpr int kBandRows = 16;
constexpr int kBandPixels = 320 * kBandRows;
constexpr int kBands = 4;

#ifndef FAKE_DISPLAY
#include <TFT_eSPI.h>
#include <driver/spi_master.h>
#endif

class Panel {
 public:
  void begin() {
    for (auto& band : bands_) {
      band = static_cast<uint16_t*>(heap_caps_malloc(kBandPixels * 2, MALLOC_CAP_DMA));
    }
#ifndef FAKE_DISPLAY
    tft_.init();
    spi_bus_config_t bus = {};
    bus.mosi_io_num = TFT_MOSI;
    bus.miso_io_num = -1;
    bus.sclk_io_num = TFT_SCLK;
    bus.quadwp_io_num = -1;
    bus.quadhd_io_num = -1;
    bus.max_transfer_sz = kBandPixels * 2 + 8;
    ESP_ERROR_CHECK(spi_bus_initialize(HSPI_HOST, &bus, 1));
    spi_device_interface_config_t device = {};
    device.clock_speed_hz = SPI_FREQUENCY;
    device.spics_io_num = -1;
    device.flags = SPI_DEVICE_NO_DUMMY;
    device.queue_size = kBands;
    ESP_ERROR_CHECK(spi_bus_add_device(HSPI_HOST, &device, &device_));
#endif
  }

  int width() const { return rotation_ & 1 ? 320 : 240; }
  int height() const { return rotation_ & 1 ? 240 : 320; }
  int rotation() const { return rotation_; }

  void setRotation(int rotation) {
    finish();
    rotation_ = rotation & 3;
#ifndef FAKE_DISPLAY
    tft_.setRotation(rotation_);
#endif
  }

  void setInverted(bool inverted) {
    finish();
#ifndef FAKE_DISPLAY
    tft_.invertDisplay(inverted);
#endif
  }

  void clear() {
    finish();
#ifndef FAKE_DISPLAY
    tft_.fillScreen(TFT_BLACK);
#endif
  }

  void message(const char* text) {
    finish();
#ifndef FAKE_DISPLAY
    tft_.setTextColor(TFT_WHITE, TFT_BLACK);
    tft_.drawString(text, 12, 12, 2);
#endif
  }

  void window(int x, int y, int w, int h) {
    finish();
#ifndef FAKE_DISPLAY
    tft_.startWrite();
    tft_.setAddrWindow(x, y, w, h);
    open_ = true;
#endif
  }

  // A buffer that is not being transferred. It stays valid until push().
  uint16_t* band() {
    while (pending_ >= kBands - 1) reclaim();
    return bands_[next_];
  }

  void push(int pixels) {
#ifndef FAKE_DISPLAY
    auto& job = jobs_[next_];
    job = {};
    job.tx_buffer = bands_[next_];
    job.length = pixels * 16;
    ESP_ERROR_CHECK(spi_device_queue_trans(device_, &job, portMAX_DELAY));
#else
    crc_ = crc32_le(crc_, reinterpret_cast<uint8_t*>(bands_[next_]), pixels * 2);
    int64_t now = esp_timer_get_time();
    busyUntil_ = max(now, busyUntil_) + pixels * 16 / 40 + 15;
    ends_[(head_ + pending_) % kBands] = busyUntil_;
#endif
    next_ = (next_ + 1) % kBands;
    pending_++;
  }

  void finish() {
    while (pending_) reclaim();
#ifndef FAKE_DISPLAY
    if (open_) tft_.endWrite();
    open_ = false;
#endif
  }

  uint32_t crc() const { return crc_; }
  uint32_t takeWaitMicros() { uint32_t value = waited_; waited_ = 0; return value; }

 private:
  void reclaim() {
    int64_t started = esp_timer_get_time();
#ifndef FAKE_DISPLAY
    spi_transaction_t* done;
    ESP_ERROR_CHECK(spi_device_get_trans_result(device_, &done, portMAX_DELAY));
#else
    while (esp_timer_get_time() < ends_[head_]) {}
    head_ = (head_ + 1) % kBands;
#endif
    pending_--;
    waited_ += esp_timer_get_time() - started;
  }

  uint16_t* bands_[kBands] = {};
  int next_ = 0;
  int pending_ = 0;
  int rotation_ = 1;
  uint32_t waited_ = 0;
  uint32_t crc_ = 0;
#ifndef FAKE_DISPLAY
  TFT_eSPI tft_;
  spi_device_handle_t device_ = nullptr;
  spi_transaction_t jobs_[kBands] = {};
  bool open_ = false;
#else
  int head_ = 0;
  int64_t busyUntil_ = 0;
  int64_t ends_[kBands] = {};
#endif
};
