"""Saved settings and layouts."""
import copy
import json
import os
from pathlib import Path
import re
import zipfile

from .presets import ready
from .render import BACKGROUNDS, KINDS, STYLES, item, layout

FOLDER = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local/share"))) / "MAG"
FILE = FOLDER / "mag2.json"
OLD_FILE = FOLDER / "studio.json"
MEDIA = FOLDER / "midia"
LARGEST_IMPORT = 500 * 1024 * 1024  # Unpacked size of a layout file, which may come from someone else.
VIDEOS = (".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".m4v", ".mpg", ".mpeg", ".flv")

# Ready layouts of version 2.0, which also had video, and what took their places.
RENAMED = {"Vídeo com dados": "GIF com dados", "Só vídeo": "Só GIF", "Vertical com vídeo": "Vertical com GIF"}

DEFAULTS = dict(
    port="", rotation=1, invert=True, swap_colors=False, dark_tones=100, saturation=100, brightness=100, fps=30, active="Painel",
    night=False, night_from="23:00", night_to="07:00", night_brightness=15,
    carousel=False, carousel_seconds=20, carousel_names=["Painel", "Anéis", "Relógio e clima"],
    game=False, game_layout="Jogo", music=False, music_layout="Música",
    alert=True, led="alert", idle="keep", idle_seconds=10,
    city="", music_app="", start_with_windows=True, first_run=True, imported=False, auto_update=True, firmware_notice=0, cpu_notice=False,
)


class Settings(dict):
    def __init__(self):
        super().__init__(copy.deepcopy(DEFAULTS))
        self.layouts = ready()
        self.problem = ""
        try:
            saved = json.loads(FILE.read_text(encoding="utf-8"))
            self.update({k: v for k, v in saved["settings"].items() if type(v) is type(DEFAULTS.get(k))})
            loaded = {str(name): clean(value) for name, value in saved["layouts"].items()}
            loaded = self._renamed(loaded)
            self.layouts = loaded or self.layouts
        except FileNotFoundError:
            self._import_old()
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            # Keep the damaged file so nothing the person made is lost.
            self.problem = f"As configurações não abriram e voltaram ao padrão: {error}"
            try:
                FILE.replace(FILE.with_suffix(".danificado.json"))
            except OSError:
                pass
        if self["active"] not in self.layouts:
            self["active"] = next(iter(self.layouts))

    def save(self):
        FOLDER.mkdir(parents=True, exist_ok=True)
        temporary = FILE.with_suffix(".tmp")
        temporary.write_text(json.dumps({"settings": dict(self), "layouts": self.layouts}, ensure_ascii=False, indent=1),
                             encoding="utf-8")
        temporary.replace(FILE)

    def new_name(self, wanted):
        wanted = wanted.strip() or "Layout"
        name, number = wanted, 2
        while name in self.layouts:
            name, number = f"{wanted} {number}", number + 1
        return name

    def _renamed(self, layouts):
        new = {}
        for name, source in layouts.items():
            if name == "Espelho do monitor" and not source["items"]:
                continue
            wanted = RENAMED.get(name, name)
            if wanted != name and wanted not in layouts:
                if source["bg"]["type"] == "color" and not source["bg"]["paths"]:
                    source["bg"].update(type="gif", paths=list(self.layouts[wanted]["bg"]["paths"]))
                for key in ("active", "game_layout", "music_layout"):
                    self[key] = wanted if self[key] == name else self[key]
                self["carousel_names"] = [wanted if n == name else n for n in self["carousel_names"]]
                name = wanted
            new[name] = source
        return new

    def _import_old(self):
        """Brings the layouts and the port of the previous MAG. Its own file is only read."""
        try:
            old = json.loads(OLD_FILE.read_text(encoding="utf-8"))
            for name, profile in old["profiles"].items():
                self.layouts[self.new_name(f"{name} (MAG antigo)")] = from_old(profile)
            self["port"] = str(old.get("port", ""))
            self["invert"] = bool(old.get("invert", True))
            self["music_app"] = str(old.get("extra_app", ""))
            self["imported"] = True
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass


def from_old(profile):
    sensors = {"cpu": "cpu.load", "gpu": "gpu.load", "ram": "ram.load", "disk": "disk.load", "fps": "fps"}
    items = []
    for old in profile["items"]:
        kind = old["kind"]
        common = dict(fg=old["fg"], bg=old["bg"], accent=old["accent"], font=old["font"], radius=8)
        box = old["x"], old["y"], old["w"], old["h"]
        if kind in sensors:
            items.append(item("metric", *box, sensor=sensors[kind], label=old["label"], align="left",
                              style="bar" if old["bar"] else "card", **common))
        elif kind == "gif":
            items.append(item("gif", *box, path=old["path"], fit="contain", speed=old["speed"], music_only=True, **common))
        else:
            items.append(item(kind, *box, text=old["label"], align="left", size=old["size"], **common))
    return clean(layout(items, color=profile["bg"]))


def clean(source):
    """A layout with every field present and inside its limits. Raises ValueError when it is not a layout."""
    if not isinstance(source, dict) or not isinstance(source.get("items"), list):
        raise ValueError("o arquivo não é um layout do MAG")
    w, h = (240, 320) if source.get("w") == 240 else (320, 240)
    result = layout(w=w, h=h)
    for key, value in (source.get("bg") or {}).items():
        if type(value) is type(result["bg"].get(key)):
            result["bg"][key] = value
    result["bg"]["paths"] = [p for p in result["bg"]["paths"] if isinstance(p, str)]
    if result["bg"]["type"] == "video":  # Version 2.0 kept GIFs and videos together.
        result["bg"]["paths"] = [p for p in result["bg"]["paths"] if not p.lower().endswith(VIDEOS)]
        result["bg"]["type"] = "gif" if result["bg"]["paths"] else "color"
    result["bg"]["speed"] = max(10, min(400, result["bg"]["speed"]))
    if result["bg"]["type"] not in BACKGROUNDS:
        result["bg"]["type"] = "color"
    result["bg"]["dim"] = max(0, min(90, result["bg"]["dim"]))
    for old in source["items"][:60]:
        if old.get("kind") == "video":
            old = {**old, "kind": "gif"}
        if old.get("kind") not in KINDS or str(old.get("path", "")).lower().endswith(VIDEOS):
            continue
        new = item(old["kind"], 0, 0, 8, 8)
        new.update({k: v for k, v in old.items() if type(v) is type(new.get(k))})
        new["w"], new["h"] = max(8, min(w, new["w"])), max(8, min(h, new["h"]))
        new["x"], new["y"] = max(0, min(w - new["w"], new["x"])), max(0, min(h - new["h"], new["y"]))
        new["opacity"], new["speed"] = max(0, min(100, new["opacity"])), max(10, min(400, new["speed"]))
        new["size"], new["radius"] = max(0, min(200, new["size"])), max(0, min(120, new["radius"]))
        if new["style"] not in STYLES:
            new["style"] = "card"
        result["items"].append(new)
    return result


def export_layout(name, source, target):
    """One file with the layout and the pictures it uses."""
    packed = copy.deepcopy(source)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as archive:
        def add(path):
            if not path or path.startswith("demo:") or not Path(path).is_file():
                return path if path.startswith("demo:") else ""
            inner = f"midia/{len(archive.namelist())}{Path(path).suffix.lower()}"
            archive.write(path, inner)
            return inner
        packed["bg"]["paths"] = [p for p in map(add, packed["bg"]["paths"]) if p]
        for it in packed["items"]:
            it["path"] = add(it["path"])
        archive.writestr("layout.json", json.dumps({"name": name, "layout": packed}, ensure_ascii=False))


def import_layout(source):
    with zipfile.ZipFile(source) as archive:
        if sum(entry.file_size for entry in archive.infolist()) > LARGEST_IMPORT:
            raise ValueError("o arquivo é grande demais para ser um layout do MAG")
        document = json.loads(archive.read("layout.json"))
        result = clean(document["layout"])
        name = str(document.get("name") or Path(source).stem)
        inside = set(archive.namelist())
        MEDIA.mkdir(parents=True, exist_ok=True)
        prefix = re.sub(r"\W+", "_", name)[:30]

        def bring(path):
            if path.startswith("demo:"):
                return path
            if path not in inside or not re.fullmatch(r"midia/\d+\.\w{1,5}", path):
                return ""
            number = 0
            while (target := MEDIA / f"{prefix}_{number}_{Path(path).name}").exists():
                number += 1
            with archive.open(path) as data, open(target, "wb") as output:
                while block := data.read(1 << 20):
                    output.write(block)
            return str(target)

        result["bg"]["paths"] = [p for p in map(bring, result["bg"]["paths"]) if p]
        for it in result["items"]:
            it["path"] = bring(it["path"]) if it["path"] else ""
    return name, result
