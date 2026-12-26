"""Draws the active layout at a steady pace and decides which layout is active."""
import copy
import datetime as dt
import sys
import threading
import time

from PIL import Image, ImageEnhance

from .gif import ClipStore
from .link import Scene, ScreenLink
from .render import Context, Renderer, adapted
from .sensors import Media, Sensors, Spectrum, Weather
from .settings import FOLDER

FADE = 0.35


def tuned(image, swap, dark_tones, saturation):
    """Corrects the colours for this display. 100 leaves the dark tones and the saturation as they are."""
    if image.mode == "RGBA":
        result = tuned(image.convert("RGB"), swap, dark_tones, saturation)
        result.putalpha(image.getchannel("A"))
        return result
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
        self.clips = ClipStore(FOLDER / "gifs")
        self.moving = self.sends_gif = False
        self.watched = False  # True while the window shows the picture, which then moves at full rate.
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
        self._plan = self._tune = self._clip_key = self._over = None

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

    def _scene(self, previous):
        """What the board can play by itself, "live" for a GIF that the PC has to send, or None for anything else."""
        plan = self._renderer.plan()
        if not plan:
            return None
        info = self.link.info
        if self.link.state != "connected" or not info or info["version"] < 4:
            return "live"
        s = self.settings
        tune = s["swap_colors"], s["dark_tones"], s["saturation"]
        if plan is not self._plan or tune != self._tune:
            try:
                self._clip_key = self.clips.key(plan, tune)
            except OSError:
                return "live"
            self._plan, self._tune = plan, tune
        clip = self.clips.get(self._clip_key, plan, lambda image: tuned(image, *tune))
        if not clip:
            return "live"
        over = self._renderer.overlay(plan)
        if isinstance(previous, Scene) and previous.clip is clip and self._over is over:
            return previous
        self._over = over
        return Scene(clip, tuned(over, *tune))

    def portrait(self):
        return self.settings["rotation"] % 2 == 0

    def _choose(self, now):
        s = self.settings
        names = s.layouts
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
        scene = None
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
                before, scene = scene, None if fading or self.pattern else self._scene(scene)
                fresh, self.image = image is not self.image, image
                if isinstance(scene, Scene):
                    if scene is not before or changed:
                        self.link.submit(scene)
                elif fresh or changed or isinstance(before, Scene):
                    self.link.submit(self.adjust(image), live)
                frames += fresh
                self.moving, self.sends_gif = self._renderer.moving, scene == "live"
                if clock >= next_lights:
                    self._lights(self._renderer.warning, clock)
                    self.problem = "; ".join(self._renderer.errors() + [self.clips.problem] * bool(self.clips.problem))
                    next_lights = clock + 0.25
                if now - counted >= 1:
                    self.drawn_fps, frames, counted = frames / (now - counted), 0, now
                kinds = {it["kind"] for it in self._renderer.layout["items"]}
                rate = self.settings["fps"] if live or "spectrum" in kinds else 5
                if isinstance(scene, Scene) and not self.watched:
                    rate = 15 if "spectrum" in kinds else 5
            except Exception as error:  # A bad layout must not stop the screen.
                self.problem, rate = f"Erro ao desenhar: {error}", 2
            due = max(due + 1 / rate, time.perf_counter() - 0.1)
            time.sleep(max(0.001, due - time.perf_counter()))
        if self._renderer:
            self._renderer.close()
