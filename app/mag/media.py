"""Moving pictures: video files, GIFs and the PC's own screen."""
import collections
from pathlib import Path
import sys
import threading
import time

import av
from PIL import Image

av.logging.set_level(av.logging.FATAL)
DEMOS = Path(__file__).resolve().parent.parent / "demo"


def real_path(path):
    """`demo:name` stands for a video that comes with the program, wherever it is installed."""
    return str(DEMOS / f"{Path(path[5:]).name}.mp4") if path.startswith("demo:") else path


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


class Player:
    """Plays a list of files in a loop. `frame(now)` never blocks."""

    def __init__(self, paths, size, fit="fill", speed=1.0):
        self.paths, self.size, self.fit, self.speed = list(paths), size, fit, speed
        self.error = ""
        self.alpha = False
        self._ready = collections.deque()
        self._space = threading.Condition()
        self._closed = False
        self._start = None
        self._shown = None
        threading.Thread(target=self._decode, daemon=True, name="video").start()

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
        try:
            with av.open(real_path(path)) as source:
                stream = source.streams.video[0]
                stream.thread_type = "AUTO"
                usual = 1 / float(stream.average_rate or 30)
                first, last, step = None, 0.0, usual
                next_due = 0.0
                for frame in source.decode(stream):
                    moment = frame.time if frame.time is not None else last + step
                    first = moment if first is None else first
                    moment -= first
                    step = moment - last if 0 < moment - last < 5 else step
                    last = moment
                    # Frames beyond what the screen can show are not worth scaling.
                    if moment + 1e-6 < next_due:
                        continue
                    next_due = max(next_due + 1 / 31, moment - 1 / 31)
                    if not self._put(base + moment / self.speed, self._scaled(frame)):
                        return None
                return (last + step) / self.speed if first is not None else None
        except (av.error.FFmpegError, OSError, IndexError, ValueError) as error:
            self.error = f"Não consegui abrir {path}: {error}"
            return None

    def _scaled(self, frame):
        size, crop = fit_box(frame.width, frame.height, *self.size, self.fit)
        self.alpha = any(part.is_alpha for part in frame.format.components) if hasattr(
            frame.format.components[0], "is_alpha") else frame.format.name in ("bgra", "rgba", "argb", "abgr", "yuva420p")
        kind = "rgba" if self.alpha else "rgb24"
        picture = frame.reformat(width=size[0], height=size[1], format=kind, interpolation="AREA")
        image = Image.frombuffer("RGBA" if self.alpha else "RGB", size, picture.to_ndarray().tobytes())
        return image.crop(crop) if crop else image


def pointer():
    """Position of the mouse on the desktop, or None where it cannot be read."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    point = wintypes.POINT()
    return (point.x, point.y) if ctypes.windll.user32.GetCursorPos(ctypes.byref(point)) else None


def zoomed_area(screen, size, zoom, mouse, centre):
    """Part of the monitor to copy when zoomed in, and its new centre.

    The area only moves when the mouse leaves its middle half, so small movements keep the picture still.
    """
    scale = min(screen["width"] / size[0], screen["height"] / size[1]) / zoom
    w, h = max(8, round(size[0] * scale)), max(8, round(size[1] * scale))
    left, top = screen["left"], screen["top"]
    x, y = centre or (left + screen["width"] / 2, top + screen["height"] / 2)
    if mouse and left <= mouse[0] < left + screen["width"] and top <= mouse[1] < top + screen["height"]:
        x += max(0, mouse[0] - x - w / 4) + min(0, mouse[0] - x + w / 4)
        y += max(0, mouse[1] - y - h / 4) + min(0, mouse[1] - y + h / 4)
    x = min(max(x, left + w / 2), left + screen["width"] - w / 2)
    y = min(max(y, top + h / 2), top + screen["height"] - h / 2)
    return dict(left=round(x - w / 2), top=round(y - h / 2), width=w, height=h), (x, y)


class ScreenMirror:
    """Copies a monitor, or a part of it around the pointer. An unchanged screen keeps the same picture object."""

    def __init__(self, size, monitor=1, fit="contain", rate=30, zoom=1):
        self.size, self.monitor, self.fit, self.zoom = size, monitor, fit, max(1, zoom)
        self.error, self.alpha = "", False
        self._shown, self._closed, self._period = None, False, 1 / rate
        threading.Thread(target=self._capture, daemon=True, name="espelho").start()

    def close(self):
        self._closed = True

    def frame(self, now):
        return self._shown

    def _capture(self):
        import mss
        try:
            with mss.mss() as grabber:
                centre = None
                while not self._closed:
                    started = time.perf_counter()
                    monitors = grabber.monitors
                    area, fit = monitors[self.monitor if self.monitor < len(monitors) else 1], self.fit
                    if self.zoom > 1:
                        area, centre = zoomed_area(area, self.size, self.zoom, pointer(), centre)
                        fit = "stretch"  # The area already has the shape of the display.
                    shot = grabber.grab(area)
                    image = Image.frombuffer("RGB", shot.size, shot.bgra, "raw", "BGRX")
                    size, crop = fit_box(*shot.size, *self.size, fit)
                    image = image.resize(size, Image.Resampling.BOX, reducing_gap=1.0)
                    image = image.crop(crop) if crop else image
                    if self._shown is None or image.size != self._shown.size or image.tobytes() != self._shown.tobytes():
                        self._shown = image
                    time.sleep(max(0.001, self._period - (time.perf_counter() - started)))
        except Exception as error:  # Capture errors differ on each system.
            self.error = f"Não consegui copiar a tela: {error}"


def make_clip(path, size, fit, fps, capacity, progress=lambda part: None, start=0.0, seconds=None, adjust=lambda image: image):
    """Encodes a file into JPEG frames that fit in the board. Returns (frames, seconds kept)."""
    from .link import MAX_JPEG, encode_jpeg
    wanted = []
    limit = seconds or 60.0
    with av.open(real_path(path)) as source:
        stream = source.streams.video[0]
        stream.thread_type = "AUTO"
        helper = Player.__new__(Player)
        helper.size, helper.fit = size, fit
        due, first, image, moment = 0.0, None, None, 0.0
        for frame in source.decode(stream):
            moment = frame.time if frame.time is not None else moment + 1 / float(stream.average_rate or 30)
            first = moment if first is None else first
            if moment - first - start < due - 1e-6:
                continue
            image = helper._scaled(frame)
            if image.mode == "RGBA":
                flat = Image.new("RGB", image.size)
                flat.paste(image, mask=image.getchannel("A"))
                image = flat
            if image.size != size:
                flat = Image.new("RGB", size)
                flat.paste(image, ((size[0] - image.width) // 2, (size[1] - image.height) // 2))
                image = flat
            while due <= moment - first - start + 1e-6 and due < limit:
                wanted.append(image)
                due += 1 / fps
            if due >= limit or len(wanted) * 2500 > capacity:
                break
    if not wanted:
        raise ValueError("O vídeo não tem quadros nesse trecho.")
    # Below about 5 KB a full-screen frame gets ugly, so a long video is cut instead.
    wanted = wanted[:max(1, int(capacity // 5000))]
    target = min(MAX_JPEG - 500, capacity / len(wanted) - 4)
    frames, quality, room = [], 70, capacity
    for index, image in enumerate(wanted):
        data, quality = encode_jpeg(adjust(image), min(target, room - 4), quality)
        if len(data) + 2 > room or len(data) > MAX_JPEG:
            break
        room -= len(data) + 2
        frames.append(data)
        progress((index + 1) / len(wanted))
    return frames, len(frames) / fps
