// MAG 3 firmware for ESP32-2432S028R.
// Core 0 receives packets, core 1 decodes and draws. See PROTOCOLO.md.
#include <Arduino.h>
#include <Preferences.h>
#include <esp_partition.h>
#include <rom/crc.h>
#include <rom/miniz.h>
#include "fastjpeg.h"
#include "panel.h"
#ifdef FAKE_DISPLAY
#include "emulated_serial.h"
#else
#include "line.h"
#endif

constexpr uint8_t kVersion = 4;
constexpr uint32_t kBootBaud = 921600;
constexpr size_t kSlotSize = 12288;
constexpr int kSlots = 4;
constexpr int kBacklight = 21;
constexpr int kLed[3] = {4, 16, 17};  // Red, green and blue, active low.
constexpr uint32_t kTableMagic = 0x3447414d;
constexpr size_t kBigSize = 32768;  // Largest single picture.
constexpr int kClips = 8;
constexpr size_t kEraseBlock = 65536;

struct Packet {
  uint8_t type;
  uint8_t seq;
  uint16_t size;
  uint8_t* data;
};

// A clip is a loop of JPEG pictures in flash: size (2 bytes), milliseconds on the screen (2), data.
struct __attribute__((packed)) Clip {
  uint32_t offset;
  uint32_t bytes;
  uint8_t rotation;
  uint8_t id[16];
};

struct ClipTable {
  uint32_t magic;
  Clip clips[kClips];  // Unused when bytes is zero.
};

enum IdleMode : uint8_t { kIdleKeep, kIdleOff, kIdleClip };

Panel panel;
FastJpeg* jpeg;
tinfl_decompressor* inflater;
QueueHandle_t freeSlots;
QueueHandle_t packets;
SemaphoreHandle_t txLock;
Preferences prefs;

const esp_partition_t* clipPartition;
const uint8_t* clipFlash;
ClipTable table{};
Clip incoming{}, clip{};
size_t clipWritten, clipErased, clipOffset, clipShown;
bool clipPlaying, clipByHost;
int64_t nextClipFrame;
uint16_t clipKept;  // First flash block of the clip to play without the PC, plus one.

uint8_t* bigFrame;
size_t bigFrameSize;
uint8_t bigFramePart;

volatile uint32_t currentBaud = kBootBaud;
volatile uint32_t lastPacketAt;
volatile uint32_t rxErrors;
uint32_t framesShown, decodeMicros, frameMicros;

// What the PC draws over a clip: palette indexes per pixel, 0 for nothing, in bands allocated as needed.
struct {
  uint8_t* bands[20];
  uint32_t color[256];  // Spread as 00000gggggg00000rrrrr000000bbbbb, ready for blending.
  uint16_t solid[256];
  uint8_t alpha[256];   // 0 to 32.
  bool visible, changed;
} overlay;
uint8_t brightness = 255, savedRotation = 1, inverted = 1, idleMode = kIdleKeep;
uint16_t idleSeconds = 10;
bool idle;
bool hostSeen;

void reply(char status, uint8_t seq, const void* data = nullptr, uint8_t size = 0) {
  uint8_t head[4] = {0xA7, static_cast<uint8_t>(status), seq, size};
  xSemaphoreTake(txLock, portMAX_DELAY);
  line.write(head, sizeof(head));
  if (size) line.write(static_cast<const uint8_t*>(data), size);
  xSemaphoreGive(txLock);
}

// ---------------------------------------------------------------- receiving

bool readExact(uint8_t* output, size_t size) {
  return line.readBytes(output, size) == size;
}

void receiver(void*) {
  // Starting the port here keeps its interrupt on core 0, away from the decoder.
  line.begin(kBootBaud);
  uint8_t* slot = nullptr;
  for (;;) {
    if (!slot) xQueueReceive(freeSlots, &slot, portMAX_DELAY);
    uint8_t byte;
    if (!line.available() && currentBaud != kBootBaud && millis() - lastPacketAt > 3000) {
      currentBaud = kBootBaud;
      line.updateBaudRate(kBootBaud);
      lastPacketAt = millis();
    }
    if (!readExact(&byte, 1) || byte != 0xA7) continue;
    if (!readExact(&byte, 1) || byte != 0x5A) continue;
    uint8_t head[4];
    uint32_t sent;
    if (!readExact(head, sizeof(head))) continue;
    uint16_t size = head[2] | head[3] << 8;
    if (size > kSlotSize) {
      rxErrors++;
      reply('N', head[1]);
      continue;
    }
    if (!readExact(slot, size) || !readExact(reinterpret_cast<uint8_t*>(&sent), 4) ||
        crc32_le(crc32_le(0, head, sizeof(head)), slot, size) != sent) {
      rxErrors++;
      reply('N', head[1]);
      continue;
    }
    lastPacketAt = millis();
    Packet packet{head[0], head[1], size, slot};
    xQueueSend(packets, &packet, portMAX_DELAY);
    slot = nullptr;
  }
}

// ----------------------------------------------------------------- drawing

uint16_t swapped(uint16_t value) { return value >> 8 | value << 8; }

void IRAM_ATTR blendOverlay(uint16_t* pixels, const uint8_t* index, int count) {
  for (int i = 0; i < count; i++) {
    uint8_t entry = index[i];
    if (!entry) continue;
    uint32_t alpha = overlay.alpha[entry];
    if (alpha == 32) {
      pixels[i] = overlay.solid[entry];
      continue;
    }
    uint32_t under = swapped(pixels[i]);
    under = (under | under << 16) & 0x07e0f81f;
    under = ((under * (32 - alpha) + overlay.color[entry] * alpha) >> 5) & 0x07e0f81f;
    pixels[i] = swapped(under | under >> 16);
  }
}

int bandsDrawn;

bool drawJpeg(const uint8_t* data, size_t size) {
  int64_t started = esp_timer_get_time();
  if (!jpeg->open(data, size) || jpeg->width != panel.width() || jpeg->height != panel.height()) return false;
  panel.takeWaitMicros();
  // The window opens with the first pixels, so decoding starts while the previous picture is still being sent.
  bandsDrawn = 0;
  static uint16_t* band;
  bool ok = jpeg->decode([] { return band = panel.band(); }, [](int pixels) {
    if (clipPlaying && overlay.visible && overlay.bands[bandsDrawn]) blendOverlay(band, overlay.bands[bandsDrawn], pixels);
    if (!bandsDrawn++) panel.window(0, 0, panel.width(), panel.height());
    panel.push(pixels);
  });
  frameMicros = esp_timer_get_time() - started;
  decodeMicros = frameMicros - panel.takeWaitMicros();
  if (ok) framesShown++;
  return ok;
}

// Pictures larger than one packet arrive in numbered parts.
bool addPart(const Packet& packet) {
  if (packet.size < 2) return false;
  if (packet.data[0] == 0) bigFramePart = bigFrameSize = 0;
  size_t bytes = packet.size - 1;
  if (packet.data[0] != bigFramePart || bigFrameSize + bytes > kBigSize) return false;
  memcpy(bigFrame + bigFrameSize, packet.data + 1, bytes);
  bigFrameSize += bytes;
  bigFramePart++;
  return true;
}

void clearOverlay() {
  for (auto& band : overlay.bands) {
    free(band);
    band = nullptr;
  }
  overlay.changed = true;
}

bool setPalette(const Packet& packet) {
  const uint8_t* data = packet.data;
  if (packet.size < 1 || (packet.size - 1) % 3 || data[0] + (packet.size - 1) / 3 > 256) return false;
  for (int i = data[0], at = 1; at < packet.size; i++, at += 3) {
    uint16_t color = data[at] | data[at + 1] << 8;
    overlay.solid[i] = swapped(color);
    overlay.color[i] = (color | color << 16) & 0x07e0f81f;
    overlay.alpha[i] = min<uint8_t>(data[at + 2], 32);
  }
  return true;
}

bool setOverlayBand(const Packet& packet) {
  if (packet.size < 1) return false;
  overlay.visible = overlay.changed = true;
  if (packet.data[0] == 255) {
    clearOverlay();
    return true;
  }
  if (packet.data[0] >= panel.height() / 16) return false;
  uint8_t*& band = overlay.bands[packet.data[0]];
  if (packet.size == 1) {
    free(band);
    band = nullptr;
    return true;
  }
  if (!band) band = static_cast<uint8_t*>(calloc(kBandPixels, 1));
  if (!band) return false;
  size_t input = packet.size - 1, output = panel.width() * 16, wanted = output;
  tinfl_init(inflater);
  auto result = tinfl_decompress(inflater, packet.data + 1, &input, band, band, &output,
                                 TINFL_FLAG_PARSE_ZLIB_HEADER | TINFL_FLAG_USING_NON_WRAPPING_OUTPUT_BUF);
  return result == TINFL_STATUS_DONE && output == wanted;
}

bool drawBand(const Packet& packet) {
  uint16_t box[4];
  if (packet.size <= sizeof(box)) return false;
  memcpy(box, packet.data, sizeof(box));
  size_t bytes = box[2] * box[3] * 2;
  if (!bytes || bytes > kBandPixels * 2 || box[0] + box[2] > panel.width() || box[1] + box[3] > panel.height()) {
    return false;
  }
  uint16_t* band = panel.band();
  size_t input = packet.size - sizeof(box);
  if (packet.type == 'R') {
    if (input != bytes) return false;
    memcpy(band, packet.data + sizeof(box), bytes);
  } else {
    size_t output = bytes;
    tinfl_init(inflater);
    auto result = tinfl_decompress(inflater, packet.data + sizeof(box), &input, reinterpret_cast<uint8_t*>(band),
                                   reinterpret_cast<uint8_t*>(band), &output,
                                   TINFL_FLAG_PARSE_ZLIB_HEADER | TINFL_FLAG_USING_NON_WRAPPING_OUTPUT_BUF);
    if (result != TINFL_STATUS_DONE || output != bytes) return false;
  }
  panel.window(box[0], box[1], box[2], box[3]);
  panel.push(box[2] * box[3]);
  return true;
}

void setBacklight(uint8_t value) { ledcWrite(0, value); }

// -------------------------------------------------------------------- clip

void startClip(const Clip& wanted, bool byHost) {
  clip = wanted;
  // Upside down needs no other copy of the clip.
  uint8_t rotation = savedRotation % 2 == clip.rotation % 2 ? savedRotation : clip.rotation;
  if (panel.rotation() != rotation) panel.setRotation(rotation);
  clipOffset = clipShown = 0;
  nextClipFrame = esp_timer_get_time();
  clipPlaying = true;
  clipByHost = byHost;
}

const Clip* findClip(const uint8_t* id) {
  for (auto& entry : table.clips) {
    if (entry.bytes && !memcmp(entry.id, id, sizeof(entry.id))) return &entry;
  }
  return nullptr;
}

const Clip* keptClip() {
  for (auto& entry : table.clips) {
    if (entry.bytes && entry.offset / kEraseBlock + 1 == clipKept) return &entry;
  }
  return nullptr;
}

// Draws the picture at `offset` of the clip and returns the position of the next one, or 0 when the clip is damaged.
size_t drawClipFrame(size_t offset, uint16_t& milliseconds) {
  if (offset + 4 > clip.bytes) return 0;
  const uint8_t* at = clipFlash + clip.offset + offset;
  size_t size = at[0] | at[1] << 8;
  milliseconds = at[2] | at[3] << 8;
  if (!size || size > kBigSize || offset + 4 + size > clip.bytes) return 0;
  // A copy in RAM: the decoder reads byte by byte, which is slow through the flash cache.
  bigFramePart = bigFrameSize = 0;
  memcpy(bigFrame, at + 4, size);
  return drawJpeg(bigFrame, size) ? offset + 4 + size : 0;
}

void clipStep() {
  uint16_t milliseconds;
  overlay.changed = false;
  clipShown = clipOffset;
  clipOffset = drawClipFrame(clipOffset, milliseconds);
  if (!clipOffset) {
    clipPlaying = false;
    return;
  }
  nextClipFrame += milliseconds * 1000;
  int64_t now = esp_timer_get_time();
  // When drawing takes longer than the pictures last, some are left out, so the clip keeps its speed.
  for (int skipped = 0;; skipped++) {
    if (clipOffset + 4 > clip.bytes) clipOffset = 0;
    const uint8_t* at = clipFlash + clip.offset + clipOffset;
    int64_t lasts = (at[2] | at[3] << 8) * 1000;
    if (nextClipFrame + lasts > now || skipped == 8) break;
    nextClipFrame += lasts;
    clipOffset += 4 + (at[0] | at[1] << 8);
  }
  if (nextClipFrame < now - 100000) nextClipFrame = now;
}

bool saveTable() {
  table.magic = kTableMagic;
  return esp_partition_erase_range(clipPartition, 0, 4096) == ESP_OK &&
         esp_partition_write(clipPartition, 0, &table, sizeof(table)) == ESP_OK;
}

// The PC chooses the place. Clips that were there are forgotten before anything is erased.
bool clipBegin(const Packet& packet) {
  if (packet.size != sizeof(Clip) || !clipFlash) return false;
  incoming = {};
  Clip wanted;
  memcpy(&wanted, packet.data, sizeof(wanted));
  if (!wanted.bytes || wanted.offset < kEraseBlock || wanted.offset % kEraseBlock || wanted.rotation > 3 ||
      wanted.offset > clipPartition->size || wanted.bytes > clipPartition->size - wanted.offset) {
    return false;
  }
  clipPlaying = false;
  for (auto& entry : table.clips) {
    if (entry.offset < wanted.offset + wanted.bytes && wanted.offset < entry.offset + entry.bytes) entry = {};
  }
  if (!saveTable()) return false;
  incoming = wanted;
  clipWritten = 0;
  clipErased = wanted.offset;
  return true;
}

bool clipWrite(const Packet& packet) {
  uint32_t position;
  if (!incoming.bytes || packet.size <= sizeof(position)) return false;
  memcpy(&position, packet.data, sizeof(position));
  size_t bytes = packet.size - sizeof(position);
  if (position + bytes == clipWritten) return true;  // Sent again because the answer was lost.
  if (position != clipWritten || clipWritten + bytes > incoming.bytes) return false;
  size_t at = incoming.offset + clipWritten;
  while (clipErased < at + bytes) {
    size_t step = min(kEraseBlock, clipPartition->size - clipErased);
    if (esp_partition_erase_range(clipPartition, clipErased, step) != ESP_OK) return false;
    clipErased += step;
  }
  if (esp_partition_write(clipPartition, at, packet.data + sizeof(position), bytes) != ESP_OK) return false;
  clipWritten += bytes;
  return true;
}

bool clipFinish() {
  if (!incoming.bytes || clipWritten != incoming.bytes) return false;
  for (auto& entry : table.clips) {
    if (entry.bytes) continue;
    entry = incoming;
    incoming = {};
    return saveTable();
  }
  return false;
}

// ---------------------------------------------------------------- commands

void sendInfo(uint8_t seq) {
  struct __attribute__((packed)) {
    char name[4];
    uint8_t version, driver, rotation, slots;
    uint16_t slotSize;
    uint32_t clipCapacity;
    uint8_t clipId[16];
  } info = {{'M', 'A', 'G', '3'}, kVersion,
#ifdef ST7789_DRIVER
            2,
#else
            1,
#endif
            static_cast<uint8_t>(panel.rotation()), kSlots - 1, kSlotSize,
            clipFlash ? static_cast<uint32_t>(clipPartition->size - kEraseBlock) : 0, {}};
  if (clipPlaying) memcpy(info.clipId, clip.id, sizeof(info.clipId));
  reply('I', seq, &info, sizeof(info));
}

void sendStats(uint8_t seq) {
  struct __attribute__((packed)) {
    uint32_t millisNow, frames, decode, frame, errors, freeHeap, crc;
    uint8_t playing;
  } stats = {static_cast<uint32_t>(millis()), framesShown, decodeMicros, frameMicros, rxErrors,
             static_cast<uint32_t>(ESP.getFreeHeap()), panel.crc(), clipPlaying};
  reply('I', seq, &stats, sizeof(stats));
}

void sendClips(uint8_t seq) {
  uint8_t list[kClips * sizeof(Clip)], size = 0;
  for (auto& entry : table.clips) {
    if (!entry.bytes) continue;
    memcpy(list + size, &entry, sizeof(entry));
    size += sizeof(entry);
  }
  reply('I', seq, list, size);
}

void saveSettings() {
  auto keep = [](const char* key, uint16_t value) {
    if (prefs.getUShort(key, 0xffff) != value) prefs.putUShort(key, value);
  };
  keep("bright", brightness);
  keep("rotation", savedRotation);
  keep("invert", inverted);
  keep("idle", idleMode);
  keep("idleSec", idleSeconds);
  keep("gif", clipKept);
}

void handle(const Packet& packet) {
  const uint8_t* data = packet.data;
  bool ok = true;
  switch (packet.type) {
    case 'H':
      hostSeen = true;
      clipPlaying = false;
      if (panel.rotation() != savedRotation) panel.setRotation(savedRotation);
      sendInfo(packet.seq);
      return;
    case '?':
      sendStats(packet.seq);
      return;
    case 'J':
      clipPlaying = false;
      ok = drawJpeg(packet.data, packet.size);
      break;
    case 'j':
      ok = addPart(packet);
      break;
    case 'M':
      clipPlaying = false;
      ok = addPart(packet) && drawJpeg(bigFrame, bigFrameSize);
      break;
    case 'V':
      ok = setPalette(packet);
      break;
    case 'Q':
      ok = setOverlayBand(packet);
      break;
    case 'G':
      sendClips(packet.seq);
      return;
    case 'R':
    case 'Z':
      clipPlaying = false;
      ok = drawBand(packet);
      break;
    case 'O':
      if ((ok = packet.size == 1 && data[0] < 4)) {
        clipPlaying = false;
        clearOverlay();
        savedRotation = data[0];
        panel.setRotation(savedRotation);
        panel.clear();
      }
      break;
    case 'I':
      if ((ok = packet.size == 1)) panel.setInverted(inverted = data[0] != 0);
      break;
    case 'L':
      if ((ok = packet.size == 1)) setBacklight(brightness = data[0]);
      break;
    case 'C':
      if ((ok = packet.size == 3)) for (int i = 0; i < 3; i++) ledcWrite(i + 2, 255 - data[i]);
      break;
    case 'D':
      if ((ok = packet.size == 3 && data[0] <= kIdleClip)) {
        idleMode = data[0];
        idleSeconds = data[1] | data[2] << 8;
      }
      break;
    case 'S':
      saveSettings();
      break;
    case 'N': {
      uint32_t baud;
      if (packet.size != 4) { ok = false; break; }
      memcpy(&baud, data, 4);
      if (baud < 115200 || baud > 3000000) { ok = false; break; }
      reply('K', packet.seq);
      line.flush();
      currentBaud = baud;
      lastPacketAt = millis();
      line.updateBaudRate(baud);
      return;
    }
    case 'B':
      ok = clipBegin(packet);
      break;
    case 'W':
      ok = clipWrite(packet);
      break;
    case 'F':
      ok = clipFinish();
      break;
    case 'P':
      clipPlaying = false;
      if (packet.size == sizeof(clip.id)) {
        const Clip* wanted = findClip(data);
        if ((ok = wanted != nullptr)) {
          clipKept = wanted->offset / kEraseBlock + 1;
          overlay.visible = true;
          startClip(*wanted, true);
        }
      } else if (panel.rotation() != savedRotation) {
        panel.setRotation(savedRotation);
      }
      break;
#ifdef FAKE_DISPLAY
    case 'X': {  // Decoder benchmark: time for the picture and for ten million known instructions.
      uint32_t result[2];
      int64_t started = esp_timer_get_time();
      ok = jpeg->open(packet.data, packet.size) && jpeg->decode([] { return panel.band(); }, [](int) {});
      result[0] = esp_timer_get_time() - started;
      started = esp_timer_get_time();
      uint32_t left = 2500000;
      asm volatile("1: addi %0, %0, -1\n nop\n nop\n bnez %0, 1b\n" : "+r"(left));
      result[1] = esp_timer_get_time() - started;
      reply(ok ? 'I' : 'E', packet.seq, result, sizeof(result));
      return;
    }
#endif
    default:
      ok = false;
  }
  reply(ok ? 'K' : 'E', packet.seq);
}

void updateIdle() {
  bool silent = millis() - lastPacketAt > max<uint32_t>(idleSeconds, 3) * 1000;
  if (silent == idle) return;
  idle = silent;
  if (idle) {
    if (idleMode == kIdleOff && hostSeen) setBacklight(0);
    if (idleMode == kIdleClip) {
      overlay.visible = false;  // Old temperatures would mislead.
      if (const Clip* kept = keptClip()) startClip(*kept, false);
    }
  } else {
    setBacklight(brightness);
    if (clipPlaying && !clipByHost) clipPlaying = false;
    if (panel.rotation() != savedRotation && !clipPlaying) panel.setRotation(savedRotation);
  }
}

void setup() {
  txLock = xSemaphoreCreateMutex();
  freeSlots = xQueueCreate(kSlots, sizeof(uint8_t*));
  packets = xQueueCreate(kSlots, sizeof(Packet));
  for (int i = 0; i < kSlots; i++) {
    auto slot = static_cast<uint8_t*>(heap_caps_malloc(kSlotSize, MALLOC_CAP_8BIT));
    xQueueSend(freeSlots, &slot, 0);
  }
  bigFrame = static_cast<uint8_t*>(heap_caps_malloc(kBigSize, MALLOC_CAP_8BIT));
  inflater = static_cast<tinfl_decompressor*>(malloc(sizeof(tinfl_decompressor)));
  jpeg = new FastJpeg();

  prefs.begin("mag");
  brightness = prefs.getUShort("bright", 255);
  savedRotation = prefs.getUShort("rotation", 1) & 3;
  inverted = prefs.getUShort("invert", 1);
  idleMode = prefs.getUShort("idle", kIdleKeep);
  idleSeconds = prefs.getUShort("idleSec", 10);
  clipKept = prefs.getUShort("gif", 0);

  clipPartition = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_ANY, "mag_clip");
  spi_flash_mmap_handle_t mapped;
  const void* start = nullptr;
  if (clipPartition && esp_partition_mmap(clipPartition, 0, clipPartition->size, SPI_FLASH_MMAP_DATA, &start, &mapped) == ESP_OK) {
    clipFlash = static_cast<const uint8_t*>(start);
    memcpy(&table, clipFlash, sizeof(table));
  }
  if (table.magic != kTableMagic) table = {};
  for (auto& entry : table.clips) {
    if (entry.offset > clipPartition->size || entry.bytes > clipPartition->size - entry.offset || entry.rotation > 3) entry = {};
  }

  panel.begin();
  panel.setRotation(savedRotation);
  panel.setInverted(inverted);
  panel.clear();
  panel.message("MAG - aguardando o PC");
  ledcSetup(0, 5000, 8);
  ledcAttachPin(kBacklight, 0);
  for (int i = 0; i < 3; i++) {
    ledcSetup(i + 2, 5000, 8);
    ledcAttachPin(kLed[i], i + 2);
    ledcWrite(i + 2, 255);
  }
  setBacklight(brightness);
  lastPacketAt = millis();
  xTaskCreatePinnedToCore(receiver, "rx", 4096, nullptr, 5, nullptr, 0);
}

void loop() {
  TickType_t wait = pdMS_TO_TICKS(20);
  if (clipPlaying) {
    int64_t left = nextClipFrame - esp_timer_get_time();
    wait = left > 0 ? pdMS_TO_TICKS(left / 1000) : 0;
  }
  Packet packet;
  if (xQueueReceive(packets, &packet, wait) == pdTRUE) {
    handle(packet);
    xQueueSend(freeSlots, &packet.data, portMAX_DELAY);
  }
  if (clipPlaying && esp_timer_get_time() >= nextClipFrame - 1000) {
    clipStep();
  } else if (clipPlaying && overlay.changed && !uxQueueMessagesWaiting(packets) && nextClipFrame - esp_timer_get_time() > 60000) {
    // On a picture that stays long, new values must not wait for the next one.
    uint16_t milliseconds;
    overlay.changed = false;
    drawClipFrame(clipShown, milliseconds);
    framesShown--;
  }
  updateIdle();
}
