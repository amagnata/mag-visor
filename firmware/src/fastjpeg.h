// Baseline 4:2:0 JPEG decoder for full-screen frames, written straight to big-endian RGB565 bands.
// It handles what the MAG app encodes: 8-bit, three components, no progressive, no restart markers.
#pragma once
#include <stdint.h>
#include <string.h>

#ifndef IRAM_ATTR
#define IRAM_ATTR
#endif

class FastJpeg {
 public:
  using NextBand = uint16_t* (*)();
  using BandReady = void (*)(int pixels);

  FastJpeg() {
    for (int i = 0; i < kRange; i++) {
      int value = i - kBias;
      value = value < 0 ? 0 : value > 255 ? 255 : value;
      red_[i] = swap((value & 0xf8) << 8);
      green_[i] = swap((value & 0xfc) << 3);
      blue_[i] = swap(value >> 3);
    }
    for (int i = 0; i < 256; i++) {
      int c = i - 128;
      crRed_[i] = (91881 * c + 32768) >> 16;
      cbBlue_[i] = (116130 * c + 32768) >> 16;
      crGreen_[i] = -46802 * c + 32768;
      cbGreen_[i] = -22554 * c;
    }
  }

  // Reads the headers. False when the picture is not one this decoder accepts.
  bool open(const uint8_t* data, size_t size) {
    end_ = data + size;
    const uint8_t* at = data;
    if (size < 4 || at[0] != 0xff || at[1] != 0xd8) return false;
    at += 2;
    width = height = 0;
    while (at + 4 <= end_) {
      if (*at != 0xff) return false;
      uint8_t marker = at[1];
      int length = at[2] << 8 | at[3];
      const uint8_t* body = at + 4;
      const uint8_t* next = at + 2 + length;
      if (length < 2 || next > end_) return false;
      if (marker == 0xdb) {
        if (!readQuant(body, next)) return false;
      } else if (marker == 0xc4) {
        if (!readHuffman(body, next)) return false;
      } else if (marker == 0xc0) {
        if (length < 17 || body[0] != 8 || body[5] != 3 || body[7] != 0x22 || body[10] != 0x11 || body[13] != 0x11) {
          return false;
        }
        height = body[1] << 8 | body[2];
        width = body[3] << 8 | body[4];
        for (int i = 0; i < 3; i++) quantOf_[i] = body[8 + i * 3] & 3;
      } else if (marker > 0xc0 && marker < 0xd0) {
        return false;
      } else if (marker == 0xdd) {
        return false;
      } else if (marker == 0xda) {
        if (length < 12 || body[0] != 3) return false;
        for (int i = 0; i < 3; i++) tablesOf_[i] = body[2 + i * 2];
        input_ = next;
        return width && height && width <= 320 && width % 16 == 0 && height % 16 == 0;
      }
      at = next;
    }
    return false;
  }

  bool IRAM_ATTR decode(NextBand nextBand, BandReady ready) {
    bits_ = 0;
    count_ = 0;
    overrun_ = 0;
    int dc[3] = {0, 0, 0};
    const Huffman& dcY = dc_[tablesOf_[0] >> 4 & 1];
    const Huffman& acY = ac_[tablesOf_[0] & 1];
    for (int y = 0; y < height; y += 16) {
      uint16_t* band = nextBand();
      for (int x = 0; x < width; x += 16) {
        for (int i = 0; i < 4; i++) {
          if (!block(dcY, acY, quant_[quantOf_[0]], dc[0], luma_ + (i >> 1) * 128 + (i & 1) * 8, 16)) return false;
        }
        for (int i = 1; i < 3; i++) {
          if (!block(dc_[tablesOf_[i] >> 4 & 1], ac_[tablesOf_[i] & 1], quant_[quantOf_[i]], dc[i],
                     i == 1 ? cb_ : cr_, 8)) {
            return false;
          }
        }
        paint(band + x);
      }
      ready(width * 16);
    }
    return true;
  }

  int width = 0, height = 0;

 private:
  static constexpr int kLook = 9;
  static constexpr int kBias = 256;
  static constexpr int kRange = 768;

  struct Huffman {
    uint16_t look[1 << kLook];  // Length in the high byte, symbol in the low byte.
    int32_t maxCode[18];
    int32_t offset[17];
    uint8_t symbols[256];
  };

  static uint16_t swap(int value) { return value >> 8 | (value & 0xff) << 8; }

  bool readQuant(const uint8_t* at, const uint8_t* end) {
    // AAN scale factors, 14 fractional bits split over rows and columns.
    static const uint16_t scale[8] = {16384, 22725, 21407, 19266, 16384, 12873, 8867, 4520};
    while (at < end) {
      if (*at >> 4 || (*at & 15) > 3 || at + 65 > end) return false;
      int16_t* table = quant_[*at++ & 3];
      for (int i = 0; i < 64; i++) {
        int natural = kZigzag[i];
        uint32_t both = (static_cast<uint32_t>(scale[natural >> 3]) * scale[natural & 7] + 8192) >> 14;
        uint32_t value = (at[i] * both + 2048) >> 12;  // Leaves two fractional bits.
        table[natural] = value > 32767 ? 32767 : value;
      }
      at += 64;
    }
    return true;
  }

  bool readHuffman(const uint8_t* at, const uint8_t* end) {
    while (at + 17 <= end) {
      if ((at[0] & 15) > 1 || at[0] >> 4 > 1) return false;
      Huffman& table = (at[0] >> 4 ? ac_ : dc_)[at[0] & 15];
      const uint8_t* counts = at + 1;
      at += 17;
      memset(table.look, 0, sizeof(table.look));
      int code = 0, index = 0;
      for (int length = 1; length <= 16; length++) {
        table.offset[length] = index - code;
        for (int i = 0; i < counts[length - 1]; i++, index++, code++) {
          if (index > 255 || at + index >= end || code >> length) return false;
          table.symbols[index] = at[index];
          if (length <= kLook) {
            int first = code << (kLook - length);
            for (int fill = 0; fill < 1 << (kLook - length); fill++) {
              table.look[first + fill] = length << 8 | at[index];
            }
          }
        }
        table.maxCode[length] = counts[length - 1] ? code - 1 : -1;
        code <<= 1;
      }
      at += index;
    }
    return at == end;
  }

  inline __attribute__((always_inline)) void refill() {
    while (count_ <= 24) {
      uint32_t value = 0;
      if (input_ < end_) {
        value = *input_++;
        if (value == 0xff) {
          if (input_ < end_ && *input_ == 0) {
            input_++;
          } else {
            input_ = end_;
            value = 0;
          }
        }
      } else {
        overrun_++;
      }
      bits_ |= value << (24 - count_);
      count_ += 8;
    }
  }

  inline __attribute__((always_inline)) int symbol(const Huffman& table) {
    refill();
    unsigned entry = table.look[bits_ >> (32 - kLook)];
    if (entry) {
      int length = entry >> 8;
      bits_ <<= length;
      count_ -= length;
      return entry & 0xff;
    }
    for (int length = kLook + 1; length <= 16; length++) {
      int code = bits_ >> (32 - length);
      if (table.maxCode[length] >= 0 && code <= table.maxCode[length] && code + table.offset[length] >= 0) {
        bits_ <<= length;
        count_ -= length;
        return table.symbols[(code + table.offset[length]) & 255];
      }
    }
    return -1;
  }

  inline __attribute__((always_inline)) int extend(int size) {
    refill();
    int value = bits_ >> (32 - size);
    bits_ <<= size;
    count_ -= size;
    return value < 1 << (size - 1) ? value - (1 << size) + 1 : value;
  }

  static inline __attribute__((always_inline)) uint8_t clamp(int value) {
    return value & ~255 ? (value < 0 ? 0 : 255) : value;
  }

  bool IRAM_ATTR block(const Huffman& dcTable, const Huffman& acTable, const int16_t* quant, int& dc, uint8_t* out,
                       int stride) {
    int size = symbol(dcTable);
    if (size < 0 || size > 11 || overrun_ > 8) return false;
    if (size) dc += extend(size);
    int first = dc * quant[0];
    int k = 1;
    uint32_t columns = 0;  // One bit for each column holding a coefficient below its first row.
    bool any = false;
    int32_t* c = work_;
    while (k < 64) {
      int code = symbol(acTable);
      if (code < 0) return false;
      int bits = code & 15;
      if (!bits) {
        if (code != 0xf0) break;
        k += 16;
        continue;
      }
      k += code >> 4;
      if (k > 63) return false;
      if (!any) {
        memset(c, 0, sizeof(work_));
        any = true;
      }
      int natural = kZigzag[k++];
      c[natural] = extend(bits) * quant[natural];
      if (natural > 7) columns |= 1 << (natural & 7);
    }
    if (!any) {
      uint32_t value = clamp(((first + 16) >> 5) + 128) * 0x01010101u;
      for (int row = 0; row < 8; row++, out += stride) {
        reinterpret_cast<uint32_t*>(out)[0] = value;
        reinterpret_cast<uint32_t*>(out)[1] = value;
      }
      return true;
    }
    c[0] = first + (128 << 5) + 16;
    transform(columns, out, stride);
    return true;
  }

  static inline __attribute__((always_inline)) int scaled(int value, int factor) { return (value * factor) >> 8; }

  // The AAN inverse transform: 5 multiplications for each line, as in the classic fast integer version.
  void IRAM_ATTR transform(uint32_t columns, uint8_t* out, int stride) {
    int32_t* c = work_;
    for (int i = 0; i < 8; i++, c++) {
      if (!(columns >> i & 1)) {
        int32_t value = c[0];
        if (value) c[8] = c[16] = c[24] = c[32] = c[40] = c[48] = c[56] = value;
        continue;
      }
      int t10 = c[0] + c[32], t11 = c[0] - c[32];
      int t13 = c[16] + c[48], t12 = scaled(c[16] - c[48], 362) - t13;
      int t0 = t10 + t13, t3 = t10 - t13, t1 = t11 + t12, t2 = t11 - t12;
      int z13 = c[40] + c[24], z10 = c[40] - c[24], z11 = c[8] + c[56], z12 = c[8] - c[56];
      int t7 = z11 + z13, z5 = scaled(z10 + z12, 473);
      int t6 = z5 - scaled(z10, 669) - t7;
      int t5 = scaled(z11 - z13, 362) - t6;
      int t4 = z5 - scaled(z12, 277) - t5;
      c[0] = t0 + t7; c[56] = t0 - t7;
      c[8] = t1 + t6; c[48] = t1 - t6;
      c[16] = t2 + t5; c[40] = t2 - t5;
      c[24] = t3 + t4; c[32] = t3 - t4;
    }
    c = work_;
    for (int i = 0; i < 8; i++, c += 8, out += stride) {
      if (!(c[1] | c[2] | c[3] | c[4] | c[5] | c[6] | c[7])) {
        uint32_t value = clamp(c[0] >> 5) * 0x01010101u;
        reinterpret_cast<uint32_t*>(out)[0] = value;
        reinterpret_cast<uint32_t*>(out)[1] = value;
        continue;
      }
      int t10 = c[0] + c[4], t11 = c[0] - c[4];
      int t13 = c[2] + c[6], t12 = scaled(c[2] - c[6], 362) - t13;
      int t0 = t10 + t13, t3 = t10 - t13, t1 = t11 + t12, t2 = t11 - t12;
      int z13 = c[5] + c[3], z10 = c[5] - c[3], z11 = c[1] + c[7], z12 = c[1] - c[7];
      int t7 = z11 + z13, z5 = scaled(z10 + z12, 473);
      int t6 = z5 - scaled(z10, 669) - t7;
      int t5 = scaled(z11 - z13, 362) - t6;
      int t4 = z5 - scaled(z12, 277) - t5;
      out[0] = clamp((t0 + t7) >> 5); out[7] = clamp((t0 - t7) >> 5);
      out[1] = clamp((t1 + t6) >> 5); out[6] = clamp((t1 - t6) >> 5);
      out[2] = clamp((t2 + t5) >> 5); out[5] = clamp((t2 - t5) >> 5);
      out[3] = clamp((t3 + t4) >> 5); out[4] = clamp((t3 - t4) >> 5);
    }
  }

  void IRAM_ATTR paint(uint16_t* out) {
    const uint8_t* y = luma_;
    const uint8_t* cb = cb_;
    const uint8_t* cr = cr_;
    int width = this->width;
    for (int row = 0; row < 8; row++, y += 32, out += width * 2) {
      const uint8_t* y0 = y;
      uint16_t* o = out;
      for (int column = 0; column < 8; column++, y0 += 2, o += 2) {
        int u = *cb++, v = *cr++;
        const uint16_t* r = red_ + kBias + crRed_[v];
        const uint16_t* g = green_ + kBias + ((crGreen_[v] + cbGreen_[u]) >> 16);
        const uint16_t* b = blue_ + kBias + cbBlue_[u];
        int a = y0[0];
        o[0] = r[a] | g[a] | b[a];
        a = y0[1];
        o[1] = r[a] | g[a] | b[a];
        a = y0[16];
        o[width] = r[a] | g[a] | b[a];
        a = y0[17];
        o[width + 1] = r[a] | g[a] | b[a];
      }
    }
  }

  static const uint8_t kZigzag[64];

  const uint8_t* input_ = nullptr;
  const uint8_t* end_ = nullptr;
  uint32_t bits_ = 0;
  int count_ = 0;
  int overrun_ = 0;
  uint8_t quantOf_[3], tablesOf_[3];
  Huffman dc_[2], ac_[2];
  int16_t quant_[4][64];
  int32_t work_[64];
  alignas(4) uint8_t luma_[256];
  alignas(4) uint8_t cb_[64], cr_[64];
  uint16_t red_[kRange], green_[kRange], blue_[kRange];
  int16_t crRed_[256], cbBlue_[256];
  int32_t crGreen_[256], cbGreen_[256];
};

const uint8_t FastJpeg::kZigzag[64] = {
    0,  1,  8,  16, 9,  2,  3,  10, 17, 24, 32, 25, 18, 11, 4,  5,  12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6,
    7,  14, 21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46,
    53, 60, 61, 54, 47, 55, 62, 63};
