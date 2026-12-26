// Polled UART for the QEMU test build. The emulator loses the driver's receive interrupts.
#pragma once
#include <Arduino.h>
#include <driver/uart.h>
#include <soc/uart_reg.h>

struct EmulatedSerial {
  void setRxBufferSize(size_t) {}
  void begin(uint32_t baud) { Serial.begin(baud); uart_driver_delete(UART_NUM_0); }
  void setRxFIFOFull(int) {}
  void setTimeout(uint32_t ms) { timeout = ms; }
  void updateBaudRate(uint32_t) {}
  void flush() {}
  int available() { return REG_READ(UART_STATUS_REG(0)) & 0xff; }
  size_t readBytes(uint8_t* output, size_t size) {
    uint32_t last = millis();
    for (size_t i = 0; i < size;) {
      if (available()) {
        output[i++] = REG_READ(UART_FIFO_REG(0));
        last = millis();
      } else if (millis() - last > timeout) {
        return i;
      } else if (size > 1) {
        taskYIELD();
      } else {
        delay(1);
      }
    }
    return size;
  }
  void write(const uint8_t* data, size_t size) {
    while (size--) {
      while ((REG_READ(UART_STATUS_REG(0)) >> 16 & 0xff) > 100) {}
      REG_WRITE(UART_FIFO_AHB_REG(0), *data++);
    }
  }
  uint32_t timeout = 60;
} emulatedSerial;
#define Serial emulatedSerial
