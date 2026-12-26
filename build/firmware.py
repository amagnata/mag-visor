"""Builds the firmware from the Arduino-ESP32 release files, without PlatformIO."""
import concurrent.futures as cf, os, re, subprocess, sys
from pathlib import Path
X = Path(os.environ.get("MAG_TOOLS", "/home/user/x")); FW = X / "esp32-2.0.17"; GCC = X / "gcc/bin/xtensa-esp32-elf-"
ROOT = Path(__file__).resolve().parent.parent; variant = sys.argv[1]
OUT = Path("/home/user/fw") / variant; OUT.mkdir(parents=True, exist_ok=True)
opts = {}
class Env(dict):
    def PioPlatform(s): return s
    def get_package_dir(s, n): return str(FW)
    def Append(s, **k):
        for a, b in k.items(): opts.setdefault(a, []).extend(b)
    def BoardConfig(s): return {"build.core": "esp32", "build.mcu": "esp32", "build.variant": "esp32", "name": "ESP32"}
    def __getattr__(s, n): return lambda *a, **k: None
src = (FW / "tools/platformio-build-esp32.py").read_text()
src = re.sub(r"^from SCons.*$", "", src, flags=re.M)
exec(src, {"DefaultEnvironment": lambda: Env()})
defs = []
for d in opts["CPPDEFINES"]:
    defs.append(f"-D{d}" if isinstance(d, str) else f"-D{d[0]}=" + str(d[1]).replace('\\"', '"'))
defs = [d for d in defs if "$" not in d] + ["-DF_CPU=240000000L"]
common = "-DUSER_SETUP_LOADED -DUSE_HSPI_PORT -DTFT_WIDTH=240 -DTFT_HEIGHT=320 -DTFT_MOSI=13 -DTFT_SCLK=14 -DTFT_MISO=-1 -DTFT_CS=15 -DTFT_DC=2 -DTFT_RST=12 -DSPI_FREQUENCY=40000000 -DLOAD_GLCD".split()
defs += common + {"ili9341": ["-DILI9341_2_DRIVER", "-DTFT_INVERSION_ON"], "st7789": ["-DST7789_DRIVER", "-DTFT_RGB_ORDER=TFT_BGR"],
                  "qemu": ["-DILI9341_2_DRIVER", "-DFAKE_DISPLAY"]}[variant]
inc = ["-I" + p for p in opts["CPPPATH"]] + [f"-I{FW}/variants/esp32", f"-I{FW}/libraries/SPI/src", f"-I{FW}/libraries/Preferences/src",
       f"-I{FW}/libraries/FS/src", f"-I{FW}/libraries/SPIFFS/src", f"-I{X}/tft"]
cc = [f for f in opts["CCFLAGS"] if f not in ("-Os", "-ggdb", "-MMD")] + ["-O2", "-w"]
files = list((FW / "cores/esp32").rglob("*.c")) + list((FW / "cores/esp32").rglob("*.cpp")) + list((FW / "cores/esp32").rglob("*.S")) + [
    FW / "libraries/SPI/src/SPI.cpp", FW / "libraries/Preferences/src/Preferences.cpp", ROOT / "firmware/src/main.cpp"]
if variant != "qemu": files += [X / "tft/TFT_eSPI.cpp"] + list((FW/"libraries/FS/src").glob("*.cpp"))
(OUT / "opts.rsp").write_text("\n".join('"' + a.replace("\\", "\\\\").replace('"', '\\"') + '"' for a in defs + inc + cc))
def one(f):
    o = OUT / (f.parent.name + "_" + f.name + ".o")
    if o.exists() and o.stat().st_mtime > max(p.stat().st_mtime for p in [f, *(ROOT/"firmware/src").iterdir()]) and "mag" not in str(f): return o
    flags = opts["CXXFLAGS"] if f.suffix == ".cpp" else opts["CFLAGS"] if f.suffix == ".c" else ["-x", "assembler-with-cpp"]
    r = subprocess.run([str(GCC) + ("g++" if f.suffix == ".cpp" else "gcc"), *flags, f"@{OUT}/opts.rsp", "-c", str(f), "-o", str(o)], capture_output=True, text=True)
    if r.returncode: raise SystemExit(r.stderr[:4000])
    return o
with cf.ThreadPoolExecutor(4) as ex: objs = list(ex.map(one, files))
elf = OUT / "fw.elf"
link = [f for f in opts["LINKFLAGS"] if "-Map" not in f]
r = subprocess.run([str(GCC) + "g++", "-o", str(elf), *map(str, objs), *link, *["-L" + p for p in opts["LIBPATH"]],
                    "-Wl,--start-group", *opts["LIBS"], "-Wl,--end-group"], capture_output=True, text=True)
if r.returncode: raise SystemExit(r.stderr[-3000:])
def run(*a): subprocess.run([sys.executable, *a], check=True, stdout=subprocess.DEVNULL)
run("-m", "esptool", "--chip", "esp32", "elf2image", "--flash_mode", "dio", "--flash_freq", "40m", "--flash_size", "4MB", "-o", str(OUT/"app.bin"), str(elf))
run(str(FW/"tools/gen_esp32part.py"), "-q", str(ROOT/"firmware/partitions.csv"), str(OUT/"part.bin"))
boot = OUT/"boot.bin"
bl = FW/"tools/sdk/esp32/bin/bootloader_dio_40m.elf"
run("-m", "esptool", "--chip", "esp32", "elf2image", "--flash_mode", "dio", "--flash_freq", "40m", "--flash_size", "4MB", "-o", str(boot), str(bl))
image = ROOT/"firmware/bin"/f"mag-{variant}.bin" if variant != "qemu" else OUT/"flash.bin"
image.parent.mkdir(exist_ok=True)
run("-m", "esptool", "--chip", "esp32", "merge_bin", "--flash_mode", "dio", "--flash_freq", "40m", "--flash_size", "4MB", *(["--fill-flash-size","4MB"] if variant=="qemu" else []), "-o", str(image),
    "0x1000", str(boot), "0x8000", str(OUT/"part.bin"), "0xe000", str(FW/"tools/partitions/boot_app0.bin"), "0x10000", str(OUT/"app.bin"))
print(image, image.stat().st_size)
