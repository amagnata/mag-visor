"""`MAG.exe --autoteste resultado.txt` checks each part on this PC without opening the board or changing settings."""
import importlib
import sys
import time


def run(target):
    lines = []

    def step(name, action):
        started = time.perf_counter()
        try:
            result = action()
            lines.append(f"OK     {name}: {result if result is not None else ''} ({time.perf_counter() - started:.2f} s)")
        except BaseException as error:  # Every failure belongs in the report.
            lines.append(f"FALHA  {name}: {type(error).__name__}: {error}")
        with open(target, "w", encoding="utf-8") as output:
            output.write("\n".join(lines) + "\n")

    for name in ("numpy", "PIL.Image", "psutil", "serial", "soundcard", "esptool", "esptool.targets.esp32",
                 "winrt.windows.media.control", "winrt.windows.storage.streams", "PySide6.QtWidgets", "PySide6.QtNetwork"):
        step("biblioteca " + name, lambda name=name: importlib.import_module(name) and None)

    def screens():
        from .presets import ready
        from .render import Context, Renderer
        for source in ready().values():
            if source["bg"]["type"] == "color" or source["bg"]["type"] == "gradient":
                painter = Renderer(source, Context())
                painter.render(0)
                painter.close()
        return f"{len(ready())} layouts"

    def gif():
        from PIL import Image
        from .gif import make_clip
        plan = dict(paths=["demo:neon"], fit="fill", speed=100, box=(0, 0, 320, 240), under=Image.new("RGB", (320, 240)), over=None, dim=0)
        clip = make_clip(plan, 2_949_120)
        return f"{clip.count} imagens, {clip.fps:.1f} por segundo, qualidade {clip.quality}, {len(clip.body) // 1024} KB"

    def sensors():
        from .sensors import CATALOG, Sensors
        from .ui import ROOT
        reader = Sensors(ROOT / "sensores" / "MagSensores.exe")
        reader.start()
        end = time.time() + 25
        while time.time() < end and not reader.raw:
            time.sleep(0.5)
        time.sleep(2)
        reader.stop()
        if not reader.raw:
            raise OSError(f"o leitor de temperaturas não respondeu: {reader.status}")
        shown = ", ".join(f"{CATALOG[k][0]} {v:.1f}" for k, v in reader.values.items() if k in CATALOG)
        return f"{reader.status}; administrador: {reader.full_access}; {len(reader.raw)} leituras; {shown}"

    def music():
        from .sensors import Media
        media = Media()
        media.start()
        time.sleep(2)
        if "indisponível" in media.status:
            raise OSError(media.status)
        return media.status

    def ports():
        from .link import comports
        return ", ".join(f"{p.device} {p.vid or 0:04X}" for p in comports()) or "nenhuma"

    def window():
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication(sys.argv[:1])
        return QApplication.platformName()

    for name, action in (("layouts", screens), ("GIF", gif), ("portas", ports), ("janela", window),
                         ("música", music), ("sensores", sensors)):
        step(name, action)
    lines.append("FIM")
    with open(target, "w", encoding="utf-8") as output:
        output.write("\n".join(lines) + "\n")
    return 0
