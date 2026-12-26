// Serial line on the chip's own driver.
// Arduino's Serial holds one lock for reading and writing: a read that waits for data kept every answer waiting too,
// for up to its 60 ms timeout, and the video fell to about 13 pictures per second.
#pragma once
#include <Arduino.h>
#include <driver/uart.h>

struct Line {
  void begin(uint32_t baud) {
    Serial.setRxBufferSize(16384);
    Serial.begin(baud);
    uart_set_rx_full_threshold(UART_NUM_0, 32);  // Leaves 96 bytes of slack for a late interrupt.
  }
  void updateBaudRate(uint32_t baud) { Serial.updateBaudRate(baud); }
  void flush() { uart_wait_tx_done(UART_NUM_0, pdMS_TO_TICKS(100)); }
  int available() {
    size_t size = 0;
    uart_get_buffered_data_len(UART_NUM_0, &size);
    return size;
  }
  size_t readBytes(uint8_t* output, size_t size) {
    int got = uart_read_bytes(UART_NUM_0, output, size, pdMS_TO_TICKS(60));
    return got < 0 ? 0 : got;
  }
  void write(const uint8_t* data, size_t size) { uart_write_bytes(UART_NUM_0, data, size); }
} line;
