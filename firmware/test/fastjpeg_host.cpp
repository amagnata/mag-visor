// Decodes a JPEG on the PC and writes raw big-endian RGB565, to compare with a reference decoder.
#include <cstdio>
#include <vector>
#include "../src/fastjpeg.h"
static std::vector<uint16_t> out;
static uint16_t band[320 * 16];
int main(int, char** argv) {
  std::vector<uint8_t> in(1 << 20);
  FILE* f = fopen(argv[1], "rb");
  in.resize(fread(in.data(), 1, in.size(), f));
  static FastJpeg jpeg;
  if (!jpeg.open(in.data(), in.size())) return 2;
  if (!jpeg.decode([] { return band; }, [](int n) { out.insert(out.end(), band, band + n); })) return 3;
  fwrite(out.data(), 2, out.size(), stdout);
}
