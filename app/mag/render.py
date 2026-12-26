"""Layouts and the drawing of each element."""
import copy
from functools import lru_cache
import math
from pathlib import Path

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageEnhance, ImageFont

from .gif import Player, fit_box
from .sensors import describe, today

FONT_DIR = Path(__file__).resolve().parent.parent / "fonts"
# Name: (file, variation weight or None)
FONTS = {
    "Rajdhani": ("Rajdhani-Bold.ttf", None), "Bebas Neue": ("BebasNeue-Regular.ttf", None),
    "Orbitron": ("Orbitron.ttf", 700), "Inter": ("Inter.ttf", 700), "Inter fina": ("Inter.ttf", 400),
    "JetBrains Mono": ("JetBrainsMono.ttf", 700), "Segoe UI": ("segoeuib.ttf", None),
    "Consolas": ("consolab.ttf", None), "Arial": ("arialbd.ttf", None), "Impact": ("impact.ttf", None),
}
KINDS = {
    "metric": "Sensor", "clock": "Relógio digital", "analog": "Relógio analógico", "date": "Data", "text": "Texto",
    "gif": "GIF", "image": "Imagem", "spectrum": "Barras de áudio", "music": "Música tocando",
    "cover": "Capa do álbum", "weather": "Clima", "box": "Caixa",
}
STYLES = {"card": "Número", "bar": "Barra", "ring": "Anel", "gauge": "Ponteiro", "graph": "Gráfico", "blocks": "Blocos"}
FITS = {"fill": "Preencher", "contain": "Inteiro", "stretch": "Esticar"}
BACKGROUNDS = {"color": "Cor", "gradient": "Degradê", "image": "Imagem", "gif": "GIF"}
SMOOTH = 3
FIXED = ("image", "box", "text")  # Kinds whose picture never changes by itself.


def item(kind, x, y, w, h, **values):
    base = dict(kind=kind, x=x, y=y, w=w, h=h, sensor="cpu.temp", style="card", label="", size=0, fg="#f2f6ff",
                bg="", accent="#35d6ff", font="Rajdhani", radius=10, opacity=100, align="center", path="",
                fit="fill", speed=100, music_only=False, warn=0, text="Texto", seconds=False)
    base.update(values)
    return base


def layout(items=(), w=320, h=240, **background):
    base = dict(type="color", color="#0a0f1c", color2="#16264a", paths=[], fit="fill", dim=0, speed=100)
    base.update(background)
    return {"w": w, "h": h, "bg": base, "items": list(items)}


def overlap(a, b):
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]


def adapted(source, width, height):
    """The same layout stretched to the other orientation."""
    if (source["w"], source["h"]) == (width, height):
        return source
    result = copy.deepcopy(source)
    fx, fy = width / source["w"], height / source["h"]
    for it in result["items"]:
        x, y, right, bottom = it["x"] * fx, it["y"] * fy, (it["x"] + it["w"]) * fx, (it["y"] + it["h"]) * fy
        it.update(x=round(x), y=round(y), w=max(8, round(right) - round(x)), h=max(8, round(bottom) - round(y)))
        if it["size"]:
            it["size"] = max(8, round(it["size"] * min(fx, 1)))
    result.update(w=width, h=height)
    return result


@lru_cache(maxsize=256)
def font(name, size):
    file, weight = FONTS.get(name, FONTS["Rajdhani"])
    size = max(6, int(size))
    for source in (FONT_DIR / file, file, FONT_DIR / "Inter.ttf"):
        try:
            face = ImageFont.truetype(str(source), size)
        except OSError:
            continue
        if weight:
            try:
                axes = face.get_variation_axes()
                face.set_variation_by_axes([weight if b"eight" in axis["name"] else axis["default"] for axis in axes])
            except (OSError, KeyError):
                pass
        return face
    return ImageFont.load_default(size)


def fitting(name, text, width, height, limit=400):
    """The largest font that keeps the text inside the box."""
    size = min(limit, height * 1.25)
    for _ in range(12):
        left, top, right, bottom = font(name, size).getbbox(text or "0")
        ratio = min(width / max(1, right - left), height / max(1, bottom - top))
        if ratio >= 1:
            break
        size = max(6, min(size - 1, size * ratio))
    return font(name, size)


def color(value, alpha=255):
    try:
        return ImageColor.getrgb(value)[:3] + (alpha,)
    except ValueError:
        return (255, 255, 255, alpha)


def write(draw, box, text, face, fill, align="center"):
    """Centers by the height of digits, so numbers do not jump as they change."""
    left, _, right, _ = face.getbbox(text)
    _, top, _, bottom = face.getbbox("0")
    x0, y0, x1, y1 = box
    x = {"left": x0, "right": x1 - (right - left)}.get(align, (x0 + x1 - (right - left)) / 2) - left
    draw.text((x, (y0 + y1 - bottom - top) / 2), text, font=face, fill=fill)


def short(face, text, width):
    if face.getlength(text) <= width:
        return text
    while text and face.getlength(text + "...") > width:
        text = text[:-1]
    return text.rstrip() + "..."


class Context:
    """The live data that the elements read."""

    def __init__(self, sensors=None, media=None, spectrum=None, weather=None):
        self.sensors, self.media, self.spectrum, self.weather = sensors, media, spectrum, weather


class Renderer:
    """Draws one layout. Moving sources live as long as the renderer."""

    def __init__(self, source, context):
        self.layout, self.context = source, context
        self.size = source["w"], source["h"]
        self.players = {}
        self.tiles = {}
        self.background = None
        self.last_key = self.last_image = None
        self.warning = False
        self._over = self._plan = (None, None)

    def close(self):
        for player in self.players.values():
            player.close()
        self.players = {}

    def errors(self):
        return [p.error for p in self.players.values() if p.error]

    @property
    def moving(self):
        """True while a GIF is on the screen."""
        return bool(self.players)

    def _player(self, key, make):
        if key not in self.players:
            self.players[key] = make()
        return self.players[key]

    def render(self, now):
        used = set()
        layers = []
        self.showing = set()  # Items drawn from a tile in this picture.
        bg = self.layout["bg"]
        moving = None
        if bg["type"] == "gif" and bg["paths"]:
            key = ("bg", tuple(bg["paths"]), bg["fit"], bg["speed"])
            used.add(key)
            moving = self._player(key, lambda: Player(bg["paths"], self.size, bg["fit"], bg["speed"] / 100)).frame(now)
        self.warning = False
        for index, it in enumerate(self.layout["items"]):
            box = it["x"], it["y"]
            if it["kind"] == "gif":
                media = self.context.media
                if not it["path"] or it["music_only"] and not (media and media.playing):
                    continue
                key = (index, it["path"], it["w"], it["h"], it["fit"], it["speed"])
                used.add(key)
                picture = self._player(key, lambda it=it: Player([it["path"]], (it["w"], it["h"]), it["fit"],
                                                                 max(10, it["speed"]) / 100)).frame(now)
                if picture:
                    layers.append((id(picture), picture, (box[0] + (it["w"] - picture.width) // 2,
                                                          box[1] + (it["h"] - picture.height) // 2)))
                continue
            state = self._state(it)
            if state is None:
                continue
            signature = (index, state, tuple(sorted((k, v) for k, v in it.items() if k not in ("x", "y"))))
            tile = self.tiles.get(index)
            if tile is None or tile[0] != signature:
                tile = self.tiles[index] = (signature, self._draw(it, state))
            layers.append((id(tile[1]), tile[1], box))
            self.showing.add(index)
        for key in [k for k in self.players if k not in used]:
            self.players.pop(key).close()
        still = tuple(str(v) for v in bg.values())
        key = (still, id(moving), tuple((name, position) for name, _, position in layers))
        if key == self.last_key:
            return self.last_image
        if moving is None:
            if self.background is None or self.background[0] != still:
                self.background = still, self._still(bg)
            image = self.background[1].copy()
        else:
            if moving.size == self.size and moving.mode == "RGB":
                image = moving.copy()
            else:
                image = Image.new("RGB", self.size, color(bg["color"])[:3])
                place = (self.size[0] - moving.width) // 2, (self.size[1] - moving.height) // 2
                image.paste(moving, place, moving if moving.mode == "RGBA" else None)
            if bg["dim"]:
                image = image.point(self._dim_table(bg["dim"]))
        for _, picture, position in layers:
            image.paste(picture, position, picture if picture.mode == "RGBA" else None)
        # Holding the layers keeps their ids from being reused by new pictures.
        self.held = moving, layers
        self.last_key, self.last_image = key, image
        return image

    # What the board can play by itself: one GIF, with the rest of the layout drawn over it.
    def _gif(self):
        """Position of the only moving picture in the layout (-1 for the background), or None."""
        bg, media = self.layout["bg"], self.context.media
        found = []
        if bg["type"] == "gif" and bg["paths"]:
            found.append(-1)
        found += [i for i, it in enumerate(self.layout["items"]) if it["kind"] == "gif" and it["path"] and
                  (not it["music_only"] or media and media.playing)]
        return found[0] if len(found) == 1 else None

    def _baked(self, gif):
        """Items that become part of the GIF's own pictures: what is under it, and photos over it."""
        items, baked = self.layout["items"], set()
        for index, it in enumerate(items):
            if index == gif or it["kind"] not in FIXED or index > gif and it["kind"] != "image":
                continue
            if index < gif and not overlap(it, items[gif]):
                continue
            if not any(overlap(it, items[i]) for i in range(index) if i not in baked and i != gif):
                baked.add(index)
        return baked

    def plan(self):
        """How to make the clip for this layout, or None when it has to be sent picture by picture. Call after render."""
        gif = self._gif()
        if gif is None:
            return None
        bg, items = self.layout["bg"], self.layout["items"]
        baked = self._baked(gif)
        look = bg, gif, [(i, items[i]) for i in sorted(baked | {gif} - {-1})]
        key = repr(look)
        if self._plan[0] != key:
            under, over = (self._still(bg) if gif >= 0 else Image.new("RGB", self.size, color(bg["color"])[:3])), None
            for index in sorted(baked):
                it = items[index]
                tile = self._draw(it, self._state(it))
                if index < gif:
                    under.paste(tile, (it["x"], it["y"]), tile)
                else:
                    over = over or Image.new("RGBA", self.size)
                    over.alpha_composite(tile, (it["x"], it["y"]))
            source = items[gif] if gif >= 0 else None
            self._plan = key, dict(
                paths=[source["path"]] if source else list(bg["paths"]), fit=(source or bg)["fit"], speed=max(10, (source or bg)["speed"]),
                box=(source["x"], source["y"], source["w"], source["h"]) if source else (0, 0, *self.size),
                under=under, over=over, dim=0 if source else bg["dim"], skip=baked, gif=gif)
        return self._plan[1]

    def overlay(self, plan):
        """What goes over the clip, as a transparent picture. The same object comes back while nothing changes."""
        items = self.layout["items"]
        parts = [(i, self.tiles[i][1]) for i in sorted(self.tiles) if i in self.showing and i not in plan["skip"]]
        key = plan["gif"], tuple((i, id(tile), items[i]["x"], items[i]["y"]) for i, tile in parts), repr(plan["box"])
        if self._over[0] != key:
            whole = Image.new("RGBA", self.size)
            for i, tile in parts:
                whole.alpha_composite(tile.convert("RGBA"), (items[i]["x"], items[i]["y"]))
                if i < plan["gif"]:
                    x, y, w, h = plan["box"]
                    whole.paste((0, 0, 0, 0), (x, y, x + w, y + h))
            self._over = key, whole, parts
        return self._over[1]

    @staticmethod
    @lru_cache(maxsize=8)
    def _dim_table(percent):
        return [round(v * (100 - percent) / 100) for v in range(256)] * 3

    def _still(self, bg):
        base = Image.new("RGB", self.size, color(bg["color"])[:3])
        if bg["type"] == "gradient":
            mask = Image.linear_gradient("L").resize(self.size, Image.Resampling.BILINEAR)
            base.paste(Image.new("RGB", self.size, color(bg["color2"])[:3]), mask=mask)
        elif bg["type"] == "image" and bg["paths"]:
            picture = open_picture(bg["paths"][0], self.size, bg["fit"])
            if picture:
                base.paste(picture, ((base.width - picture.width) // 2, (base.height - picture.height) // 2), picture)
            if bg["dim"]:
                base = ImageEnhance.Brightness(base).enhance(1 - bg["dim"] / 100)
        return base

    # State: what the picture of an element depends on, besides its own settings.
    def _state(self, it):
        kind, live = it["kind"], self.context
        if kind == "metric":
            value = live.sensors.values.get(it["sensor"]) if live.sensors else None
            decimals = describe(it["sensor"])[3]
            shown = None if value is None else round(value, decimals)
            history = ()
            if it["style"] == "graph" and live.sensors:
                history = tuple(round(v, 1) for v in tuple(live.sensors.history.get(it["sensor"], ()))[-60:])
            hot = bool(it["warn"] and value is not None and value >= it["warn"])
            self.warning |= hot
            return shown, history, hot
        if kind in ("clock", "analog"):
            now = today()[0]
            return now.strftime("%H:%M:%S" if it["seconds"] or kind == "analog" else "%H:%M")
        if kind == "date":
            return today()[1]
        if kind == "spectrum":
            levels = live.spectrum.want() if live.spectrum else [0] * 24
            return tuple(round(float(v) * it["h"]) for v in levels)
        if kind in ("music", "cover"):
            media = live.media
            if not media or not media.playing:
                return None
            return (media.title, media.artist) if kind == "music" else (media.title, id(media.cover))
        if kind == "weather":
            now = live.weather.now if live.weather else None
            return tuple(now.values()) if now else ("wait",)
        return ()

    def _draw(self, it, state):
        if it["kind"] in ("image", "cover"):
            return self._picture(it)
        w, h = it["w"], it["h"]
        big = Image.new("RGBA", (w * SMOOTH, h * SMOOTH))
        pen = ImageDraw.Draw(big)
        if it["bg"]:
            alpha = round(it["opacity"] * 2.55)
            pen.rounded_rectangle((0, 0, w * SMOOTH - 1, h * SMOOTH - 1), it["radius"] * SMOOTH, fill=color(it["bg"], alpha))
        getattr(self, "_" + it["kind"])(it, state, big, pen)
        return big.resize((w, h), Image.Resampling.BOX)

    def _metric(self, it, state, big, pen):
        value, history, hot = state
        s = SMOOTH
        w, h = big.size
        name, unit, full, decimals = describe(it["sensor"])
        label = it["label"] or ""
        text = "--" if value is None else f"{value:.{decimals}f}"
        accent = color("#ff4b4b" if hot else it["accent"])
        fg, faint = color(it["fg"]), color(it["fg"], 40)
        part = 0 if value is None or not full else max(0.0, min(1.0, value / full))
        style, face = it["style"], it["font"]
        limit = it["size"] * s if it["size"] else 400
        pad = max(4 * s, h // 14)
        if style in ("ring", "gauge"):
            side = min(w, h) - 2 * s
            line = max(3 * s, side // 11)
            cx, cy = w / 2, h / 2
            box = (cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2)
            pen.arc(box, 135, 405, fill=faint, width=line)
            if part:
                pen.arc(box, 135, 135 + 270 * part, fill=accent, width=line)
            inner = side * 0.6
            if style == "gauge":
                angle = math.radians(135 + 270 * part)
                tip = side / 2 - line * 1.4
                pen.line((cx, cy, cx + tip * math.cos(angle), cy + tip * math.sin(angle)), fill=accent, width=max(2 * s, line // 3))
                pen.ellipse((cx - line / 2, cy - line / 2, cx + line / 2, cy + line / 2), fill=fg)
                write(pen, (cx - inner / 2, cy + side * .2, cx + inner / 2, cy + side * .38), text + unit,
                      fitting(face, text + unit, inner * .8, side * .16, limit), fg)
                if label:
                    write(pen, (cx - inner / 2, cy + side * .38, cx + inner / 2, cy + side / 2), label,
                          fitting(face, label, inner * .7, side * .1), color(it["fg"], 180))
            else:
                write(pen, (cx - inner / 2, cy - side * .2, cx + inner / 2, cy + side * .12), text,
                      fitting(face, text, inner * .92, side * .3, limit), fg)
                write(pen, (cx - inner / 2, cy + side * .15, cx + inner / 2, cy + side * .27), unit or " ",
                      fitting(face, unit or "0", inner * .6, side * .1), color(it["fg"], 170))
                if label:
                    write(pen, (cx - side * .3, cy + side * .33, cx + side * .3, cy + side * .49), label,
                          fitting(face, label, side * .5, side * .13), accent)
            return
        top = pad
        if label:
            size = max(9 * s, min(15 * s, h // 4))
            small = font(face, size)
            pen.text((pad, pad - size * .15), short(small, label, w - 2 * pad), font=small, fill=color(it["fg"], 185))
            top = pad + size
        bottom = h - pad
        if style in ("bar", "blocks"):
            thick = max(4 * s, h // 9)
            line = (pad, h - pad - thick, w - pad, h - pad)
            bottom = line[1] - pad // 2
            if style == "bar":
                pen.rounded_rectangle(line, thick / 2, fill=faint)
                if part:
                    pen.rounded_rectangle((line[0], line[1], line[0] + max(thick, (line[2] - line[0]) * part), line[3]),
                                          thick / 2, fill=accent)
            else:
                count = max(6, (w - 2 * pad) // (9 * s))
                step = (w - 2 * pad) / count
                for i in range(count):
                    pen.rectangle((pad + i * step, line[1], pad + (i + 1) * step - 2 * s, line[3]),
                                  fill=accent if part and i < round(part * count) else faint)
        elif style == "graph":
            area = (0, top + (h - top) * .38, w, h)
            bottom = area[1]
            if len(history) > 1:
                peak = max(full or 0, max(history)) if full in (100,) else max(max(history) * 1.15, 0.1)
                points = [(area[0] + (60 - len(history) + i) * (area[2] - area[0]) / 59,
                           area[3] - 3 * s - (area[3] - area[1] - 5 * s) * min(1, max(0, v) / peak)) for i, v in enumerate(history)]
                fill = Image.new("RGBA", big.size)
                ImageDraw.Draw(fill).polygon([(points[0][0], h)] + points + [(points[-1][0], h)], fill=accent[:3] + (70,))
                ImageDraw.Draw(fill).line(points, fill=accent, width=2 * s, joint="curve")
                if it["bg"]:
                    edge = Image.new("L", big.size)
                    ImageDraw.Draw(edge).rounded_rectangle((0, 0, w - 1, h - 1), it["radius"] * s, fill=255)
                    fill.putalpha(ImageChops.multiply(fill.getchannel("A"), edge))
                big.alpha_composite(fill)
        whole = text + (" " + unit if unit else "")
        digits = fitting(face, whole, w - 2 * pad, max(8 * s, (bottom - top) * .8), limit)
        align = it["align"]
        number, tail = digits.getlength(text), font(face, digits.size * .55)
        gap = digits.size * .1
        total = number + (gap + tail.getlength(unit) if unit else 0)
        x = {"left": pad, "right": w - pad - total}.get(align, (w - total) / 2)
        _, t, _, b = digits.getbbox("0")
        y = (top + bottom - b - t) / 2
        pen.text((x, y), text, font=digits, fill=accent if hot else fg)
        if unit:
            base = y + digits.getbbox("0")[3]
            pen.text((x + number + gap, base - tail.getbbox("0")[3]), unit, font=tail, fill=accent)

    def _plain(self, it, text, big, pen):
        w, h = big.size
        pad = 4 * SMOOTH
        face = fitting(it["font"], text, w - 2 * pad, h * .82, it["size"] * SMOOTH if it["size"] else 400)
        write(pen, (pad, 0, w - pad, h), text, face, color(it["fg"]), it["align"])

    def _clock(self, it, state, big, pen):
        self._plain(it, state, big, pen)

    _date = _clock

    def _text(self, it, state, big, pen):
        self._plain(it, it["text"] or " ", big, pen)

    def _box(self, it, state, big, pen):
        pass

    def _analog(self, it, state, big, pen):
        w, h = big.size
        cx, cy, radius = w / 2, h / 2, min(w, h) / 2 - SMOOTH
        fg, accent = color(it["fg"]), color(it["accent"])
        for i in range(60):
            angle = math.radians(i * 6)
            inner = radius * (.84 if i % 5 == 0 else .94)
            pen.line((cx + inner * math.sin(angle), cy - inner * math.cos(angle), cx + radius * math.sin(angle),
                      cy - radius * math.cos(angle)), fill=fg if i % 5 == 0 else color(it["fg"], 110),
                     width=SMOOTH * (2 if i % 5 == 0 else 1))
        hour, minute, second = map(int, state.split(":"))
        for turn, length, width, fill in ((hour % 12 / 12 + minute / 720, .5, .075, fg), (minute / 60 + second / 3600, .74, .05, fg),
                                          (second / 60, .82, .02, accent)):
            angle = math.tau * turn
            pen.line((cx - radius * .12 * math.sin(angle), cy + radius * .12 * math.cos(angle),
                      cx + radius * length * math.sin(angle), cy - radius * length * math.cos(angle)),
                     fill=fill, width=max(2, round(radius * width)))
        dot = radius * .06
        pen.ellipse((cx - dot, cy - dot, cx + dot, cy + dot), fill=accent)

    def _spectrum(self, it, state, big, pen):
        w, h = big.size
        step = w / len(state)
        for i, level in enumerate(state):
            height = max(2 * SMOOTH, level * SMOOTH)
            pen.rounded_rectangle((i * step, h - height, (i + 1) * step - step * .25, h), step * .2, fill=color(it["accent"]))

    def _music(self, it, state, big, pen):
        w, h = big.size
        pad = 5 * SMOOTH
        title, artist = state
        first = font(it["font"], min(it["size"] * SMOOTH if it["size"] else 400, h * .42))
        second = font(it["font"], first.size * .75)
        write(pen, (pad, 0, w - pad, h * .55), short(first, title, w - 2 * pad), first, color(it["fg"]), it["align"])
        write(pen, (pad, h * .52, w - pad, h * .95), short(second, artist, w - 2 * pad), second, color(it["accent"]), it["align"])

    def _weather(self, it, state, big, pen):
        w, h = big.size
        fg, accent = color(it["fg"]), color(it["accent"])
        if state == ("wait",):
            self._plain(it, "Clima: informe a cidade", big, pen)
            return
        temp, text, code, humidity, city, high, low = state
        side = min(h * .62, w * .34)
        self._sky(pen, code, (w * .04, h * .05), side, fg, accent)
        left = w * .06 + side
        write(pen, (left, h * .05, w * .97, h * .55), f"{temp:.0f}°", fitting(it["font"], f"{temp:.0f}°", w * .5, h * .42), fg)
        write(pen, (left, h * .53, w * .97, h * .7), text, fitting(it["font"], text or "0", w * .55, h * .13), accent)
        line = f"{city}  {low:.0f}° / {high:.0f}°  {humidity:.0f}%"
        write(pen, (w * .03, h * .75, w * .97, h * .95), line, fitting(it["font"], line, w * .92, h * .13), color(it["fg"], 190))

    @staticmethod
    def _sky(pen, code, corner, side, fg, accent):
        x, y = corner
        if code <= 2:
            c, r = side * (.5 if code == 0 else .62), side * .22
            for i in range(8):
                a = math.tau * i / 8
                pen.line((x + c + r * 1.35 * math.cos(a), y + side * .42 + r * 1.35 * math.sin(a), x + c + r * 1.85 * math.cos(a),
                          y + side * .42 + r * 1.85 * math.sin(a)), fill=(255, 200, 60, 255), width=max(2, round(side * .05)))
            pen.ellipse((x + c - r, y + side * .42 - r, x + c + r, y + side * .42 + r), fill=(255, 200, 60, 255))
        if code:
            top = y + side * .38
            for cx, cy, r in ((.3, .24, .17), (.52, .14, .23), (.74, .25, .16)):
                pen.ellipse((x + side * (cx - r), top + side * (cy - r), x + side * (cx + r), top + side * (cy + r)), fill=fg)
            pen.rounded_rectangle((x + side * .14, top + side * .2, x + side * .9, top + side * .41), side * .1, fill=fg)
        if code >= 51:
            for i in range(3):
                dx = x + side * (.32 + .2 * i)
                pen.line((dx, y + side * .84, dx - side * .06, y + side), fill=accent, width=max(2, round(side * .05)))

    def _picture(self, it):
        size = it["w"], it["h"]
        if it["kind"] == "image":
            picture = open_picture(it["path"], size, it["fit"]) if it["path"] else None
        else:
            picture = self.context.media.cover
            if picture:
                scaled, crop = fit_box(*picture.size, *size, "fill")
                picture = picture.resize(scaled, Image.Resampling.LANCZOS).crop(crop).convert("RGBA")
        whole = Image.new("RGBA", size, color(it["bg"]) if it["bg"] else (0, 0, 0, 0))
        if not picture:
            return whole
        whole.alpha_composite(picture, ((size[0] - picture.width) // 2, (size[1] - picture.height) // 2))
        mask = Image.new("L", (size[0] * SMOOTH, size[1] * SMOOTH))
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, mask.width - 1, mask.height - 1), it["radius"] * SMOOTH, fill=255)
        whole.putalpha(ImageChops.multiply(whole.getchannel("A"), mask.resize(size, Image.Resampling.BOX)))
        return whole


@lru_cache(maxsize=16)
def open_picture(path, size, fit):
    try:
        with Image.open(path) as source:
            source.draft("RGB", (size[0] * 2, size[1] * 2))
            target, crop = fit_box(*source.size, *size, fit)
            picture = source.convert("RGBA").resize(target, Image.Resampling.LANCZOS)
            return picture.crop(crop) if crop else picture
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
