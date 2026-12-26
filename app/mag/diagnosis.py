"""Colour bars, the text for problem reports, and `MAG.exe --testar-placa resultado.txt`."""
import time

from PIL import Image, ImageDraw

from . import VERSION
from .render import font

BARS = (("VERMELHO", (255, 0, 0)), ("VERDE", (0, 255, 0)), ("AZUL", (0, 0, 255)), ("AMARELO", (255, 255, 0)),
        ("BRANCO", (255, 255, 255)), ("PRETO", (0, 0, 0)))


def color_bars(size):
    image = Image.new("RGB", size)
    pen = ImageDraw.Draw(image)
    height = size[1] // (len(BARS) + 1)
    for index, (name, fill) in enumerate(BARS):
        pen.rectangle((0, index * height, size[0], (index + 1) * height - 1), fill=fill)
        ink = (0, 0, 0) if sum(fill) > 300 or fill[1] == 255 else (255, 255, 255)
        pen.text((size[0] // 2, index * height + height // 2), name, fill=ink, font=font("Inter", 18), anchor="mm")
    for step in range(16):
        left = size[0] * step // 16
        pen.rectangle((left, len(BARS) * height, size[0], size[1]), fill=(step * 17,) * 3)
    return image


def report(engine):
    link, sensors, stats = engine.link, engine.sensors, engine.link.board_stats
    info = link.info or {}
    temperatures = ", ".join(f"{k} {v:.0f}" for k, v in sensors.values.items() if k.endswith(".temp")) or "nenhuma"
    return "\n".join((
        f"MAG {VERSION}: {link.status}",
        f"Firmware {info.get('version')}, tela {info.get('driver')}, USB {link.baud}",
        f"Exibidos {link.real_fps:.1f} por segundo, desenhados {engine.drawn_fps:.1f}",
        f"Placa: {stats.get('frame', 0) / 1000:.1f} ms por quadro, decodificação {stats.get('decode', 0) / 1000:.1f} ms, "
        f"{stats.get('errors', 0)} erros",
        f"GIF: {link.gif or 'nenhum na placa'}",
        f"Envio: qualidade {link.sending.get('quality')}, {link.sending.get('bytes')} bytes",
        f"Sensores: {sensors.status}; administrador: {sensors.full_access}; {len(sensors.raw)} leituras; temperaturas: {temperatures}",
        f"Problema: {engine.problem or 'nenhum'}"))


def measure(target, seconds=15):
    """Shows ready layouts on the board and writes what it measured. Saves no settings on the PC."""
    from .engine import Engine
    from .settings import Settings
    from .ui import ROOT
    engine = Engine(Settings(), ROOT / "sensores" / "MagSensores.exe")
    engine.settings.update(carousel=False, game=False, music=False)
    lines = []
    engine.begin()
    try:
        limit = time.monotonic() + 40
        while engine.link.state != "connected" and time.monotonic() < limit:
            time.sleep(0.2)
        for name in ("Só GIF", "GIF com dados", "Painel"):
            if name not in engine.settings.layouts or engine.link.state != "connected":
                continue
            engine.settings["active"] = name
            engine.refresh()
            limit = time.monotonic() + 90  # The first time, the GIF has to be made and stored.
            time.sleep(4)
            while engine.moving and engine.link.state == "connected" and time.monotonic() < limit and not engine.link.gif.startswith("Tocando"):
                time.sleep(0.5)
            rates = []
            for _ in range(seconds):
                time.sleep(1)
                rates.append(engine.link.real_fps)
            lines.append(f"== {name}: média {sum(rates) / len(rates):.1f}, mínimo {min(rates):.1f}\n{report(engine)}")
        if not lines:
            lines.append(report(engine))
    finally:
        engine.stop()
        with open(target, "w", encoding="utf-8") as output:
            output.write("\n\n".join(lines + ["FIM"]) + "\n")
    return 0
