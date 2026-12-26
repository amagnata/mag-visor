"""Layouts that come with the program."""
from .render import item, layout


def metric(sensor, x, y, w, h, label="", style="card", **more):
    return item("metric", x, y, w, h, sensor=sensor, label=label, style=style, **more)


def ready():
    glass = dict(bg="#0b1326", opacity=62)
    card = dict(bg="#141d33")
    return {
        "Painel": layout([
            item("text", 10, 6, 150, 24, text="MEU PC", align="left", font="Orbitron", accent="#35d6ff"),
            item("clock", 200, 6, 110, 24, align="right", font="Orbitron"),
            metric("cpu.load", 10, 38, 146, 62, "CPU", "bar", **card),
            metric("gpu.load", 164, 38, 146, 62, "GPU", "bar", accent="#b07cff", **card),
            metric("cpu.temp", 10, 106, 70, 58, "CPU", accent="#ff9d4d", warn=85, **card),
            metric("gpu.temp", 86, 106, 70, 58, "GPU", accent="#ff9d4d", warn=83, **card),
            metric("disk.temp", 164, 106, 70, 58, "Disco", accent="#ff9d4d", warn=65, **card),
            metric("board.temp", 240, 106, 70, 58, "Placa", accent="#ff9d4d", warn=75, **card),
            metric("ram.load", 10, 170, 146, 62, "Memória", "bar", accent="#4ce2b6", **card),
            metric("fps", 164, 170, 146, 62, "Jogo", accent="#ffe14d", **card),
        ], type="gradient", color="#070b16", color2="#122042"),
        "Anéis": layout([
            metric("cpu.load", 8, 10, 148, 148, "CPU", "ring"),
            metric("gpu.load", 164, 10, 148, 148, "GPU", "ring", accent="#ff4fa3"),
            metric("cpu.temp", 8, 170, 72, 62, "CPU", accent="#ffb14d", warn=85, bg="#17172a"),
            metric("gpu.temp", 86, 170, 72, 62, "GPU", accent="#ffb14d", warn=83, bg="#17172a"),
            metric("ram.load", 164, 170, 72, 62, "RAM", accent="#5dffb0", bg="#17172a"),
            metric("fps", 242, 170, 70, 62, "Jogo", accent="#ffe14d", bg="#17172a"),
        ], color="#0b0b14"),
        "Temperaturas": layout([
            metric("cpu.temp", 6, 6, 150, 150, "CPU", "gauge", accent="#ff7a3d", warn=85),
            metric("gpu.temp", 164, 6, 150, 150, "GPU", "gauge", accent="#ffd23d", warn=83),
            metric("disk.temp", 8, 166, 97, 66, "Disco", "bar", accent="#3dd9ff", warn=65, bg="#1a1414"),
            metric("board.temp", 111, 166, 97, 66, "Placa-mãe", "bar", accent="#3dd9ff", warn=75, bg="#1a1414"),
            metric("ram.temp", 214, 166, 98, 66, "Memória", "bar", accent="#3dd9ff", warn=80, bg="#1a1414"),
        ], type="gradient", color="#120c0c", color2="#2a1210"),
        "Gráficos": layout([
            metric("cpu.load", 6, 6, 308, 72, "CPU", "graph", align="left", bg="#0f1a1a", accent="#2fe6a8"),
            metric("gpu.load", 6, 84, 308, 72, "GPU", "graph", align="left", bg="#0f1a1a", accent="#3da5ff"),
            metric("net.down", 6, 162, 151, 72, "Download", "graph", align="left", bg="#0f1a1a", accent="#ffb84d"),
            metric("net.up", 163, 162, 151, 72, "Upload", "graph", align="left", bg="#0f1a1a", accent="#ff6b8b"),
        ], color="#070d0d"),
        "GIF com dados": layout([
            metric("cpu.temp", 8, 178, 72, 54, "CPU", warn=85, **glass),
            metric("gpu.temp", 86, 178, 72, 54, "GPU", accent="#b07cff", warn=83, **glass),
            metric("ram.load", 164, 178, 72, 54, "RAM", accent="#4ce2b6", **glass),
            metric("fps", 242, 178, 70, 54, "Jogo", accent="#ffe14d", **glass),
            item("clock", 236, 8, 76, 30, **glass),
        ], type="gif", color="#101a33", paths=["demo:neon"]),
        "Só GIF": layout([], type="gif", color="#000000", paths=["demo:tunel"]),
        "Plasma e relógio": layout([
            item("clock", 40, 70, 240, 84, font="Bebas Neue"),
            item("date", 60, 154, 200, 24),
            metric("cpu.temp", 84, 188, 72, 46, "CPU", warn=85, **glass),
            metric("gpu.temp", 164, 188, 72, 46, "GPU", accent="#b07cff", warn=83, **glass),
        ], type="gif", color="#101a33", paths=["demo:plasma"], dim=25),
        "Cyberpunk": layout([
            item("box", 0, 0, 320, 34, bg="#f7e018", radius=0),
            item("text", 8, 4, 190, 26, text="SISTEMA ATIVO", fg="#0a0a0a", align="left", font="Orbitron"),
            item("clock", 222, 4, 92, 26, fg="#0a0a0a", align="right", font="Orbitron"),
            metric("cpu.temp", 8, 42, 150, 90, "NÚCLEO CPU", "blocks", fg="#f7e018", accent="#ff2a5f", font="Orbitron", bg="#1c1020", radius=0, warn=85),
            metric("gpu.temp", 162, 42, 150, 90, "NÚCLEO GPU", "blocks", fg="#f7e018", accent="#00e5ff", font="Orbitron", bg="#1c1020", radius=0, warn=83),
            metric("cpu.load", 8, 138, 98, 94, "CPU", "blocks", fg="#ffffff", accent="#ff2a5f", font="Orbitron", bg="#1c1020", radius=0),
            metric("gpu.load", 111, 138, 98, 94, "GPU", "blocks", fg="#ffffff", accent="#00e5ff", font="Orbitron", bg="#1c1020", radius=0),
            metric("fps", 214, 138, 98, 94, "FPS", fg="#ffffff", accent="#f7e018", font="Orbitron", bg="#1c1020", radius=0),
        ], color="#0c0710"),
        "Jogo": layout([
            metric("fps", 8, 8, 192, 148, "", "card", font="Bebas Neue", accent="#7dff5a"),
            metric("gpu.temp", 208, 8, 104, 70, "GPU", accent="#ff9d4d", warn=83, bg="#10180f"),
            metric("cpu.temp", 208, 84, 104, 72, "CPU", accent="#ff9d4d", warn=85, bg="#10180f"),
            metric("gpu.load", 8, 164, 97, 68, "GPU", "bar", accent="#7dff5a", bg="#10180f"),
            metric("cpu.load", 111, 164, 97, 68, "CPU", "bar", accent="#7dff5a", bg="#10180f"),
            metric("gpu.mem", 214, 164, 98, 68, "VRAM", "bar", accent="#7dff5a", bg="#10180f"),
        ], color="#060a06"),
        "Música": layout([
            item("cover", 12, 14, 112, 112, radius=12, bg="#26163d"),
            item("music", 130, 24, 182, 60, align="left", accent="#ff8ad1"),
            item("clock", 130, 88, 182, 36, align="left", fg="#cdb9ff"),
            item("spectrum", 12, 138, 296, 90, accent="#b46bff"),
        ], type="gradient", color="#140a26", color2="#3a0f45"),
        "Relógio analógico": layout([
            item("analog", 10, 10, 220, 220, accent="#ff4d4d", seconds=True),
            item("date", 236, 14, 78, 24),
            metric("cpu.temp", 238, 46, 74, 58, "CPU", accent="#ff9d4d", warn=85, bg="#1b1b20"),
            metric("gpu.temp", 238, 110, 74, 58, "GPU", accent="#ff9d4d", warn=83, bg="#1b1b20"),
            metric("ram.load", 238, 174, 74, 58, "RAM", accent="#4db8ff", bg="#1b1b20"),
        ], color="#0b0b0e"),
        "Relógio e clima": layout([
            item("clock", 10, 6, 300, 104, font="Bebas Neue"),
            item("date", 10, 108, 300, 26, fg="#9fc4ff"),
            item("weather", 10, 138, 190, 96, bg="#12264a"),
            metric("cpu.temp", 208, 138, 102, 45, "", accent="#ff9d4d", warn=85, bg="#12264a"),
            metric("gpu.temp", 208, 189, 102, 45, "", accent="#ff9d4d", warn=83, bg="#12264a"),
        ], type="gradient", color="#081428", color2="#143a6b"),
        "Minimalista": layout([
            metric("cpu.temp", 0, 44, 160, 90, "", font="Inter fina", accent="#8a8a8a", warn=85),
            metric("gpu.temp", 160, 44, 160, 90, "", font="Inter fina", accent="#8a8a8a", warn=83),
            item("text", 0, 138, 160, 22, text="processador", font="Inter fina", fg="#8a8a8a"),
            item("text", 160, 138, 160, 22, text="placa de vídeo", font="Inter fina", fg="#8a8a8a"),
            item("clock", 100, 196, 120, 28, font="Inter fina", fg="#d0d0d0"),
        ], color="#000000"),
        "Terminal": layout([
            item("text", 8, 6, 304, 22, text="> mag --monitor", font="JetBrains Mono", fg="#35ff6b", align="left"),
            *[metric(key, 8 + 154 * (i % 2), 34 + 51 * (i // 2), 150, 47, name, font="JetBrains Mono", fg="#35ff6b",
                     accent="#17a83f", align="left", bg="#06180b", radius=2, warn=limit)
              for i, (key, name, limit) in enumerate((("cpu.load", "cpu", 0), ("cpu.temp", "cpu temp", 85), ("gpu.load", "gpu", 0),
                                                      ("gpu.temp", "gpu temp", 83), ("ram.used", "ram", 0), ("disk.temp", "disco temp", 65),
                                                      ("net.down", "download", 0), ("fps", "jogo", 0)))],
        ], color="#010501"),
        "Vertical": layout([
            item("clock", 10, 8, 220, 50, font="Orbitron"),
            metric("cpu.temp", 6, 66, 112, 112, "CPU", "ring", accent="#35d6ff", warn=85),
            metric("gpu.temp", 122, 66, 112, 112, "GPU", "ring", accent="#b07cff", warn=83),
            metric("cpu.load", 8, 188, 109, 60, "CPU", "bar", **card),
            metric("gpu.load", 123, 188, 109, 60, "GPU", "bar", accent="#b07cff", **card),
            metric("ram.load", 8, 254, 109, 58, "RAM", "bar", accent="#4ce2b6", **card),
            metric("fps", 123, 254, 109, 58, "Jogo", accent="#ffe14d", **card),
        ], w=240, h=320, type="gradient", color="#070b16", color2="#1a1440"),
        "Vertical com GIF": layout([
            item("clock", 60, 8, 120, 40, **glass),
            metric("cpu.temp", 8, 252, 72, 60, "CPU", warn=85, **glass),
            metric("gpu.temp", 84, 252, 72, 60, "GPU", accent="#b07cff", warn=83, **glass),
            metric("ram.load", 160, 252, 72, 60, "RAM", accent="#4ce2b6", **glass),
        ], w=240, h=320, type="gif", color="#101a33", paths=["demo:neon"]),
    }
