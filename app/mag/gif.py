"""Turns GIFs and other animated pictures into clips that the board plays from its own memory.

Playing from there does not depend on the USB line, so quality comes first and the board sets the rate.
"""
import collections
import hashlib
import io
import json
from pathlib import Path
import struct
import threading

import numpy as np
from PIL import Image, ImageSequence

DEMOS = Path(__file__).resolve().parent.parent / "demo"
QUALITIES = (95, 92, 90)  # Never below the last one: a long GIF loses pictures per second instead.
SHORTEST = 31  # Milliseconds the panel needs for one picture.
LARGEST = 32768  # Bytes of one picture that the board accepts.
STILL = 5000  # Milliseconds for a picture that does not move, in a list with others.
LONGEST = 1500
RECIPE = 1  # Goes up when clips must be made again.


def real_path(path):
    """`demo:name` stands for a GIF that comes with the program, wherever it is installed."""
    return str(DEMOS / f"{Path(path[5:]).name}.webp") if path.startswith("demo:") else path


def moves(path):
    """True for a file with more than one picture."""
    try:
        with Image.open(real_path(path)) as source:
            return getattr(source, "n_frames", 1) > 1
    except (OSError, ValueError, Image.DecompressionBombError):
        return False


def fit_box(width, height, w, h, fit):
    """Size for scaling the source and the crop inside it, for `fit` fill, contain or stretch."""
    if fit == "stretch":
        return (w, h), None
    scale = (max if fit == "fill" else min)(w / width, h / height)
    size = max(1, round(width * scale)), max(1, round(height * scale))
    if fit == "contain":
        return size, None
    left, top = (size[0] - w) // 2, (size[1] - h) // 2
    return size, (left, top, left + w, top + h)


def pictures(path, size, fit):
    """Yields (RGBA or RGB picture scaled to `size`, milliseconds)."""
    with Image.open(real_path(path)) as source:
        target, crop = fit_box(*source.size, *size, fit)
        single = getattr(source, "n_frames", 1) == 1
        for frame in ImageSequence.Iterator(source):
            frame.load()  # WebP only knows how long a picture lasts after this.
            lasts = frame.info.get("duration", 0)
            # Browsers read a missing or tiny delay as a tenth of a second, and GIFs are made to look right there.
            lasts = STILL if single else 100 if lasts <= 10 else lasts
            image = frame.convert("RGBA" if frame.has_transparency_data else "RGB")
            image = image.resize(target, Image.Resampling.LANCZOS)
            yield (image.crop(crop) if crop else image), lasts


def encoded(image, quality, largest=LARGEST):
    """A JPEG, with less quality only when it would not fit in the board's memory for one picture."""
    while True:
        output = io.BytesIO()
        image.save(output, "JPEG", quality=quality, subsampling=2, optimize=True)
        if output.tell() <= largest or quality <= 8:
            return output.getvalue()
        quality -= 4


class Player:
    """Plays a list of files in a loop. `frame(now)` never blocks."""

    def __init__(self, paths, size, fit="fill", speed=1.0):
        self.paths, self.size, self.fit, self.speed = list(paths), size, fit, speed
        self.error = ""
        self._ready = collections.deque()
        self._space = threading.Condition()
        self._closed = False
        self._start = None
        self._shown = None
        threading.Thread(target=self._decode, daemon=True, name="gif").start()

    def close(self):
        with self._space:
            self._closed = True
            self._ready.clear()
            self._space.notify_all()

    def frame(self, now):
        with self._space:
            if self._ready:
                if self._start is None:
                    self._start = now
                position = now - self._start
                # After a long stall, continue from here instead of rushing to catch up.
                if position - self._ready[-1][0] > 1.0:
                    self._start = now - self._ready[-1][0]
                    position = now - self._start
                while self._ready and self._ready[0][0] <= position + 0.004:
                    self._shown = self._ready.popleft()[1]
                self._space.notify_all()
            return self._shown

    def _put(self, when, image):
        with self._space:
            while len(self._ready) >= 8 and not self._closed:
                self._space.wait(0.5)
            if not self._closed:
                self._ready.append((when, image))
            return not self._closed

    def _decode(self):
        base, failures = 0.0, 0
        while not self._closed and self.paths:
            for path in self.paths:
                length = self._decode_file(path, base)
                if self._closed:
                    return
                failures = failures + 1 if length is None else 0
                base += length or 0
            if failures >= len(self.paths):
                return

    def _decode_file(self, path, base):
        """Puts every picture of a file in the line. Returns how long they last, or None when it cannot be read."""
        moment = 0.0
        try:
            for image, milliseconds in pictures(path, self.size, self.fit):
                if not self._put(base + moment, image):
                    return None
                moment += milliseconds / 1000 / self.speed
            return moment or None
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            self.error = f"Não consegui abrir {path}: {error}"
            return None


def drawing_time(size):
    """Milliseconds the board takes for a JPEG of `size` bytes, from measurements with small ones."""
    return 16 + size * 0.0014


class Clip:
    """The bytes stored in the board: for each picture its size, its milliseconds and the JPEG."""

    def __init__(self, body, quality):
        self.body, self.quality = body, quality
        self.token = hashlib.blake2s(body, digest_size=16).digest()
        self.count = self.milliseconds = at = 0
        while at < len(body):
            size, lasts = struct.unpack_from("<HH", body, at)
            self.count += 1
            self.milliseconds += lasts
            at += 4 + size
        size, = struct.unpack_from("<H", body)
        self.poster = Image.open(io.BytesIO(body[4:4 + size])).convert("RGB")

    @property
    def fps(self):
        return self.count * 1000 / self.milliseconds


def compose(plan, image):
    """One whole screen from one picture of the GIF."""
    base = plan["under"].copy()
    x, y, w, h = plan["box"]
    base.paste(image, (x + (w - image.width) // 2, y + (h - image.height) // 2), image if image.mode == "RGBA" else None)
    if plan["dim"]:
        base = base.point([round(v * (100 - plan["dim"]) / 100) for v in range(256)] * 3)
    if plan["over"]:
        base.paste(plan["over"], (0, 0), plan["over"])
    return base


def frames(plan, adjust):
    """The screens to show, without repeated ones and with no more per second than the panel can take."""
    last, last_bytes, lasts = None, None, 0.0
    moment = due = 0.0
    for path in plan["paths"]:
        for image, milliseconds in pictures(path, plan["box"][2:], plan["fit"]):
            milliseconds = milliseconds * 100 / plan["speed"]
            begins, moment = moment, moment + milliseconds
            if last is not None and begins < due - 1:
                lasts += milliseconds  # Too short to be seen, so the picture before it stays.
                continue
            due = max(due + SHORTEST, begins)
            screen = adjust(compose(plan, image))
            data = screen.tobytes()
            if last is not None and data == last_bytes and lasts < 60000:
                lasts += milliseconds
                continue
            if last is not None:
                yield last, lasts
            last, last_bytes, lasts = screen, data, milliseconds
    if last is not None:
        yield last, lasts


def make_clip(plan, capacity, adjust=lambda image: image, progress=lambda part: None):
    """The best clip that fits in `capacity` bytes, or None when it would lose too many pictures per second."""
    total = 0
    for path in plan["paths"]:
        with Image.open(real_path(path)) as source:
            total += getattr(source, "n_frames", 1)
    total = min(total, LONGEST)
    made, quality, size = [], QUALITIES[0], 0
    for index, (screen, lasts) in enumerate(frames(plan, adjust)):
        if index >= LONGEST:
            return None
        if index == 0:
            # Lower only as far as needed for the whole GIF to fit and for the board to keep up with it.
            quality = next((q for q in QUALITIES if (bytes_ := len(encoded(screen, q))) * total * 1.03 < capacity
                            and drawing_time(bytes_) <= max(lasts, SHORTEST)), QUALITIES[-1])
        data = encoded(screen, quality)
        size += len(data) + 4
        while size > capacity and quality > QUALITIES[-1]:
            quality = QUALITIES[QUALITIES.index(quality) + 1]
            made = [(encoded(Image.open(io.BytesIO(d)), quality), t) for d, t in made]
            data = encoded(screen, quality)
            size = sum(len(d) + 4 for d, _ in made) + len(data) + 4
        made.append((data, lasts))
        progress((index + 1) / total)
    if not made:
        raise ValueError("O arquivo não tem imagens.")
    before = len(made) * 1000 / sum(lasts for _, lasts in made)
    if size > capacity:
        made = thinned(made, capacity / size * 0.98)
        while sum(len(d) + 4 for d, _ in made) > capacity:
            made = thinned(made, 0.95)
        if len(made) * 1000 / sum(lasts for _, lasts in made) < min(before, 10):
            return None
    body, owed = [], 0.0
    for data, lasts in made:
        owed += lasts
        whole = max(1, min(65535, round(owed)))
        owed -= whole
        body.append(struct.pack("<HH", len(data), whole) + data)
    return Clip(b"".join(body), quality)


def thinned(made, share):
    """Leaves out pictures evenly; the ones before them stay longer."""
    kept, room = [], 1.0
    for data, lasts in made:
        if room >= 1 or not kept:
            room -= 1
            kept.append([data, lasts])
        else:
            kept[-1][1] += lasts
        room += share
    return [tuple(entry) for entry in kept]


class ClipStore:
    """Prepares clips in the background and keeps the latest ones on disk."""

    def __init__(self, folder, capacity=2_949_120):
        self.folder, self.capacity = Path(folder), capacity
        self.progress = None
        self.problem = ""
        self._ready = collections.OrderedDict()
        self._wanted = None
        self._busy = False
        self._lock = threading.Lock()

    @staticmethod
    def key(plan, tune):
        files = []
        for path in plan["paths"]:
            status = Path(real_path(path)).stat()
            files.append((path, status.st_size, status.st_mtime_ns))
        sign = [hashlib.blake2s(plan[k].tobytes()).hexdigest() if plan[k] else "" for k in ("under", "over")]
        text = json.dumps([RECIPE, files, sign, plan["box"], plan["fit"], plan["dim"], plan["speed"], plan["under"].size, tune])
        return hashlib.blake2s(text.encode(), digest_size=16).hexdigest()

    def get(self, key, plan, adjust):
        """The clip, False when this GIF has to be sent live, or None while it is being prepared."""
        with self._lock:
            if key in self._ready:
                self._ready.move_to_end(key)
                return self._ready[key]
            self._wanted = key, plan, adjust
            if not self._busy:
                self._busy = True
                threading.Thread(target=self._work, daemon=True, name="gif").start()
        return None

    def _work(self):
        while True:
            with self._lock:
                if self._wanted is None or self._wanted[0] in self._ready:
                    self._busy, self.progress = False, None
                    return
                key, plan, adjust = self._wanted
                self._wanted = None
            try:
                self.progress = 0.0
                clip = self._load(key) or make_clip(plan, self.capacity, adjust, lambda part: setattr(self, "progress", part)) or False
                self.problem = ""
                if clip:
                    self._save(key, clip)
            except Exception as error:  # A damaged file must not stop the others.
                clip, self.problem = False, f"Não consegui preparar o GIF: {error}"
            with self._lock:
                self._ready[key] = clip
                while len(self._ready) > 6:
                    self._ready.popitem(last=False)

    def _load(self, key):
        try:
            data = (self.folder / f"{key}.clip").read_bytes()
            clip = Clip(data[17:], data[0])
            return clip if clip.token == data[1:17] else None
        except (OSError, ValueError, IndexError, struct.error):
            return None

    def _save(self, key, clip):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            target = self.folder / f"{key}.clip"
            if not target.exists():
                target.with_suffix(".tmp").write_bytes(bytes((clip.quality,)) + clip.token + clip.body)
                target.with_suffix(".tmp").replace(target)
            for old in sorted(self.folder.glob("*.clip"), key=lambda p: p.stat().st_mtime)[:-20]:
                old.unlink()
        except OSError:
            pass  # Only the next start gets slower.


class Overlay:
    """Turns a transparent picture into palette indexes for the board, keeping the palette while it still fits."""

    def __init__(self):
        self.palette = None  # Rows of red, green, blue (0 to 255) and transparency (0 to 32).
        self.error = 0.0

    def index(self, image):
        """Returns (indexes, True when the palette changed)."""
        data = np.asarray(image, dtype=np.uint32)
        alpha = (data[:, :, 3] * 32 + 127) // 255
        code = (data[:, :, 0] >> 3) << 17 | (data[:, :, 1] >> 2) << 11 | (data[:, :, 2] >> 3) << 6 | alpha
        code[alpha == 0] = 0
        found, inverse, count = np.unique(code, return_inverse=True, return_counts=True)
        inverse = inverse.reshape(code.shape)
        visible = found > 0
        colors = np.stack([(found >> 17 & 31) * 255 / 31, (found >> 11 & 63) * 255 / 63, (found >> 6 & 31) * 255 / 31, found & 63], 1)[visible]
        weight = count[visible]
        table = np.zeros(len(found), np.uint8)
        changed = False
        if len(colors):
            nearest, error = self._match(colors)
            if nearest is None or error > self.error * 1.2 + 3:
                self._learn(colors, weight)
                nearest, self.error = self._match(colors)
                changed = True
            table[visible] = nearest + 1
        return table[inverse], changed

    @staticmethod
    def _space(colors):
        # What shows on the screen is the colour times its opacity.
        part = colors[:, 3:4] / 32
        return np.hstack([colors[:, :3] * part, part * 255]).astype(np.float32)

    def _match(self, colors):
        if self.palette is None:
            return None, 1e9
        ours, theirs = self._space(colors), self._space(self.palette)
        distance = (ours ** 2).sum(1)[:, None] + (theirs ** 2).sum(1)[None] - 2 * ours @ theirs.T
        nearest = distance.argmin(1)
        return nearest, float(np.sqrt(np.maximum(0, distance[np.arange(len(ours)), nearest])).max())

    def _learn(self, colors, weight):
        if len(colors) <= 255:
            self.palette = colors
            return
        # Starts from the most used colours and those farthest from them, then settles with weighted means.
        order = np.argsort(-weight)
        chosen = list(order[:96])
        space = self._space(colors)
        distance = np.min(((space[:, None] - space[chosen][None]) ** 2).sum(2), 1)
        while len(chosen) < 255:
            far = int(distance.argmax())
            chosen.append(far)
            distance = np.minimum(distance, ((space - space[far]) ** 2).sum(1))
        self.palette = colors[chosen].astype(float)
        strength = np.sqrt(weight)[:, None]
        for _ in range(3):
            nearest, _ = self._match(colors)
            total = np.zeros((255, 1))
            np.add.at(total, nearest, strength)
            mean = np.zeros((255, 4))
            np.add.at(mean, nearest, colors * strength)
            self.palette = np.where(total > 0, mean / np.maximum(total, 1e-9), self.palette)

    def packed(self):
        """The palette as the board takes it, entry 1 first."""
        entries = np.rint(self.palette).astype(int)
        return b"".join(struct.pack("<HB", (r & 248) << 8 | (g & 252) << 3 | b >> 3, a) for r, g, b, a in entries)
