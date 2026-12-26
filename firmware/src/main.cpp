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

constexpr uint8_t kVersion = 3;
constexpr uint32_t kBootBaud = 921600;
constexpr size_t kSlotSize = 12288;
constexpr int kSlots = 4;
constexpr int kBacklight = 21;
constexpr int kLed[3] = {4, 16, 17};  // Red, green and blue, active low.
constexpr uint32_t kClipMagic = 0x3347414d;
constexpr size_t kClipStart = 4096;
constexpr size_t kEraseBlock = 65536;

struct Packet {
  uint8_t type;
  uint8_t seq;
  uint16_t size;
  uint8_t* data;
};

struct __attribute__((packed)) ClipHeader {
  uint32_t magic;
  uint32_t bytes;
  uint32_t intervalMicros;
  uint8_t rotation;
  uint8_t id[16];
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
ClipHeader clip{};
ClipHeader incoming{};
size_t clipWritten, clipErased, clipOffset;
uint8_t* clipFrame;
bool clipPlaying, clipByHost;
int64_t nextClipFrame;

volatile uint32_t currentBaud = kBootBaud;
volatile uint32_t lastPacketAt;
volatile uint32_t rxErrors;
uint32_t framesShown, decodeMicros, frameMicros;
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

bool drawJpeg(uint8_t* data, size_t size) {
  int64_t started = esp_timer_get_time();
  if (!jpeg->open(data, size) || jpeg->width != panel.width() || jpeg->height != panel.height()) return false;
  panel.takeWaitMicros();
  // The window opens with the first pixels, so decoding starts while the previous picture is still being sent.
  static bool opened;
  opened = false;
  bool ok = jpeg->decode([] { return panel.band(); }, [](int pixels) {
    if (!opened) panel.window(0, 0, panel.width(), panel.height());
    opened = true;
    panel.push(pixels);
  });
  frameMicros = esp_timer_get_time() - started;
  decodeMicros = frameMicros - panel.takeWaitMicros();
  if (ok) framesShown++;
  return ok;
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

bool clipReady() { return clip.magic == kClipMagic; }

void startClip(bool byHost) {
  if (!clipReady()) return;
  if (panel.rotation() != clip.rotation) panel.setRotation(clip.rotation);
  clipOffset = 0;
  nextClipFrame = esp_timer_get_time();
  clipPlaying = true;
  clipByHost = byHost;
}

void clipStep() {
  uint16_t size;
  if (esp_partition_read(clipPartition, kClipStart + clipOffset, &size, 2) != ESP_OK || !size || size > kSlotSize ||
      clipOffset + 2 + size > clip.bytes ||
      esp_partition_read(clipPartition, kClipStart + clipOffset + 2, clipFrame, size) != ESP_OK ||
      !drawJpeg(clipFrame, size)) {
    clipPlaying = false;
    return;
  }
  clipOffset += 2 + size;
  if (clipOffset >= clip.bytes) clipOffset = 0;
  nextClipFrame += clip.intervalMicros;
  int64_t now = esp_timer_get_time();
  if (nextClipFrame < now - 100000) nextClipFrame = now;
}

char clipBegin(const Packet& packet) {
  if (packet.size != sizeof(ClipHeader) || !clipPartition) return 'E';
  memcpy(&incoming, packet.data, sizeof(incoming));
  if (incoming.magic != kClipMagic || !incoming.bytes || incoming.bytes > clipPartition->size - kClipStart) return 'E';
  if (clipReady() && memcmp(&clip, &incoming, sizeof(clip)) == 0) return 'K';
  clipPlaying = false;
  clip = {};
  if (esp_partition_erase_range(clipPartition, 0, kClipStart) != ESP_OK) return 'E';
  clipWritten = 0;
  clipErased = kClipStart;
  return 'U';
}

bool clipWrite(const Packet& packet) {
  if (incoming.magic != kClipMagic || clipWritten + packet.size > incoming.bytes) return false;
  size_t end = kClipStart + clipWritten + packet.size;
  while (clipErased < end) {
    size_t step = min(kEraseBlock - clipErased % kEraseBlock, clipPartition->size - clipErased);
    if (esp_partition_erase_range(clipPartition, clipErased, step) != ESP_OK) return false;
    clipErased += step;
  }
  if (esp_partition_write(clipPartition, kClipStart + clipWritten, packet.data, packet.size) != ESP_OK) return false;
  clipWritten += packet.size;
  return true;
}

bool clipFinish() {
  if (incoming.magic != kClipMagic || clipWritten != incoming.bytes ||
      esp_partition_write(clipPartition, 0, &incoming, sizeof(incoming)) != ESP_OK) {
    return false;
  }
  clip = incoming;
  incoming = {};
  return true;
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
            clipPartition ? static_cast<uint32_t>(clipPartition->size - kClipStart) : 0, {}};
  if (clipReady()) memcpy(info.clipId, clip.id, sizeof(info.clipId));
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

void saveSettings() {
  auto keep = [](const char* key, uint16_t value) {
    if (prefs.getUShort(key, 0xffff) != value) prefs.putUShort(key, value);
  };
  keep("bright", brightness);
  keep("rotation", savedRotation);
  keep("invert", inverted);
  keep("idle", idleMode);
  keep("idleSec", idleSeconds);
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
    case 'R':
    case 'Z':
      clipPlaying = false;
      ok = drawBand(packet);
      break;
    case 'O':
      if ((ok = packet.size == 1 && data[0] < 4)) {
        clipPlaying = false;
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
      reply(clipBegin(packet), packet.seq);
      return;
    case 'W':
      ok = clipWrite(packet);
      break;
    case 'F':
      ok = clipFinish();
      break;
    case 'P':
      if (packet.size == 1 && data[0]) {
        if (!clipPlaying) startClip(true);
        ok = clipPlaying;
      } else {
        clipPlaying = false;
        if (panel.rotation() != savedRotation) panel.setRotation(savedRotation);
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
    if (idleMode == kIdleClip) startClip(false);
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
  clipFrame = static_cast<uint8_t*>(heap_caps_malloc(kSlotSize, MALLOC_CAP_8BIT));
  inflater = static_cast<tinfl_decompressor*>(malloc(sizeof(tinfl_decompressor)));
  jpeg = new FastJpeg();

  prefs.begin("mag");
  brightness = prefs.getUShort("bright", 255);
  savedRotation = prefs.getUShort("rotation", 1) & 3;
  inverted = prefs.getUShort("invert", 1);
  idleMode = prefs.getUShort("idle", kIdleKeep);
  idleSeconds = prefs.getUShort("idleSec", 10);

  clipPartition = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_ANY, "mag_clip");
  if (clipPartition && (esp_partition_read(clipPartition, 0, &clip, sizeof(clip)) != ESP_OK ||
                        clip.bytes > clipPartition->size - kClipStart || !clip.bytes)) {
    clip = {};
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
  } else if (clipPlaying) {
    clipStep();
  }
  updateIdle();
}
