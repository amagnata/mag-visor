"""Draws the active layout at a steady pace and decides which layout is active."""
import copy
import datetime as dt
import sys
import threading
import time

from PIL import Image, ImageEnhance

from .link import ScreenLink
from .render import Context, Renderer, adapted, item, layout
from .sensors import Media, Sensors, Spectrum, Weather

FADE = 0.35


def tuned(image, swap, dark_tones, saturation):
    """Corrects the colours for this display. 100 leaves the dark tones and the saturation as they are."""
    if saturation != 100:
        image = ImageEnhance.Color(image).enhance(saturation / 100)
    if dark_tones != 100:
        image = image.point([round(255 * (v / 255) ** (dark_tones / 100)) for v in range(256)] * 3)
    if swap:
        red, green, blue = image.split()
        image = Image.merge("RGB", (blue, green, red))
    return image


class Engine(threading.Thread):
    def __init__(self, settings, helper=None):
        super().__init__(daemon=True, name="motor")
        self.settings = settings
        self.link = ScreenLink()
        self.sensors, self.media = Sensors(helper), Media()
        self.spectrum, self.weather = Spectrum(), Weather()
        self.context = Context(self.sensors, self.media, self.spectrum, self.weather)
        self.image = None
        self.showing = ""
        self.reason = ""
        self.held_layout = None
        self.test = None
        self.pattern = None  # A picture that covers everything while the colours are being checked.
        self.problem = ""
        self.drawn_fps = 0.0
        self._lock = threading.Lock()
        self._changed = True
        self._quit = threading.Event()
        self._renderer = None
        self._carousel_at = 0.0
        self._carousel_index = 0
        self._last_warning = 0.0

    def begin(self):
        for worker in (self.sensors, self.media, self.spectrum, self.weather, self.link):
            worker.start()
        self.refresh()
        self.start()

    def refresh(self):
        """Call after changing settings or layouts."""
        with self._lock:
            self._changed = True
        s = self.settings
        self.link.port, self.link.fps_limit = s["port"], s["fps"]
        self.media.extra_app = s["music_app"]
        self.weather.set_city(s["city"])
        idle = {"keep": 0, "off": 1, "clip": 2}.get(s["idle"], 0)
        self.link.set(rotation=s["rotation"], invert=s["invert"], idle=(idle, max(3, min(3600, s["idle_seconds"]))))

    def stop(self):
        self._quit.set()
        self.join(2)
        self.link.stop()
        self.sensors.stop()

    def adjust(self, image):
        s = self.settings
        return tuned(image, s["swap_colors"], s["dark_tones"], s["saturation"])

    def portrait(self):
        return self.settings["rotation"] % 2 == 0

    def start_test(self, seconds=12):
        """Plays a full-screen video and collects the rate that the board itself measures."""
        self.test = dict(end=time.monotonic() + seconds, begin=time.monotonic() + 3, rates=[], decode=[], done=False)

    def _choose(self, now):
        s = self.settings
        names = s.layouts
        if self.test and not self.test["done"]:
            return "teste", layout([item("clock", 206, 8, 106, 34, seconds=True, bg="#000000", opacity=60)],
                                   type="video", paths=["demo:neon"], color="#000000")
        if self.held_layout in names:  # The layout open in the editor stays on the screen.
            return self.held_layout, names[self.held_layout]
        app, full = self.sensors.foreground[:2]
        if s["game"] and full and s["game_layout"] in names:
            self.reason = f"jogo: {app}"
            return s["game_layout"], names[s["game_layout"]]
        if s["music"] and self.media.playing and s["music_layout"] in names:
            self.reason = "música tocando"
            return s["music_layout"], names[s["music_layout"]]
        self.reason = ""
        if s["carousel"]:
            turn = [n for n in s["carousel_names"] if n in names]
            if turn:
                if now >= self._carousel_at:
                    self._carousel_index += 1
                    self._carousel_at = now + max(3, s["carousel_seconds"])
                self.reason = "carrossel"
                name = turn[self._carousel_index % len(turn)]
                return name, names[name]
        return s["active"], names.get(s["active"]) or next(iter(names.values()))

    def _is_night(self):
        s = self.settings
        if not s["night"]:
            return False
        now = dt.datetime.now().strftime("%H:%M")
        a, b = s["night_from"], s["night_to"]
        return a <= now < b if a <= b else now >= a or now < b

    def _lights(self, warning, now):
        s = self.settings
        percent = s["night_brightness"] if self._is_night() else s["brightness"]
        # Eyes notice small changes more in the dark, hence the curve.
        level = 0 if percent <= 0 else max(3, round(255 * (percent / 100) ** 1.8))
        led = (0, 0, 0)
        if warning and s["alert"]:
            self._last_warning = now
            level = 255 if int(now * 2) % 2 else max(level // 3, 20)
            if s["led"] != "off":
                led = (255, 0, 0)
        elif s["led"] == "temp" and percent > 0:
            hottest = max((self.sensors.values.get(k, 0) for k in ("cpu.temp", "gpu.temp")), default=0)
            part = max(0.0, min(1.0, (hottest - 40) / 45))
            led = (round(255 * part) // 8 * 8, 0, round(255 * (1 - part)) // 8 * 8)
        self.link.set(brightness=level, led=led)

    def run(self):
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.winmm.timeBeginPeriod(1)
        due = time.perf_counter()
        current = None
        fade_from, fade_end = None, 0.0
        next_lights = 0.0
        frames, counted = 0, time.perf_counter()
        while not self._quit.is_set():
            now = time.perf_counter()
            clock = time.monotonic()
            try:
                name, source = self._choose(clock)
                with self._lock:
                    changed, self._changed = self._changed, False
                size = (240, 320) if self.portrait() else (320, 240)
                if changed or name != current or self._renderer.size != size:
                    wanted = adapted(copy.deepcopy(source), *size)
                    if self._renderer is None or name != current or self._renderer.size != size:
                        if self._renderer:
                            if self._renderer.size == size and self.image is not None:
                                fade_from, fade_end = self.image, now + FADE
                            self._renderer.close()
                        self._renderer = Renderer(wanted, self.context)
                    else:
                        self._renderer.layout = wanted
                    current = self.showing = name
                image = self.pattern or self._renderer.render(now)
                fading = fade_from is not None and now < fade_end
                if fading:
                    image = Image.blend(fade_from, image, 1 - (fade_end - now) / FADE)
                else:
                    fade_from = None
                live = (self._renderer.moving or fading) and not self.pattern
                if image is not self.image or changed:
                    self.image = image
                    self.link.submit(self.adjust(image), live)
                    frames += 1
                if clock >= next_lights:
                    self._lights(self._renderer.warning, clock)
                    self.problem = "; ".join(self._renderer.errors())
                    next_lights = clock + 0.25
                if now - counted >= 1:
                    self.drawn_fps, frames, counted = frames / (now - counted), 0, now
                    self._measure(clock)
                kinds = {it["kind"] for it in self._renderer.layout["items"]}
                rate = self.settings["fps"] if live or "spectrum" in kinds else 5
            except Exception as error:  # A bad layout must not stop the screen.
                self.problem, rate = f"Erro ao desenhar: {error}", 2
            due = max(due + 1 / rate, time.perf_counter() - 0.1)
            time.sleep(max(0.001, due - time.perf_counter()))
        if self._renderer:
            self._renderer.close()

    def _measure(self, now):
        test = self.test
        if not test or test["done"]:
            return
        if now > test["begin"] and self.link.state == "connected":
            test["rates"].append(self.link.real_fps)
            test["decode"].append(self.link.board_stats.get("decode", 0) / 1000)
        if now > test["end"]:
            test["done"] = True
