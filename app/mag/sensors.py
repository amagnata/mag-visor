"""Everything the screen can show about the computer."""
import asyncio
import collections
import ctypes
import datetime as dt
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

import numpy as np
import psutil

WINDOWS = sys.platform == "win32"
PORT = 47653
NO_WINDOW = 0x08000000

# key: (name, unit, value that fills a gauge, decimals)
CATALOG = {
    "cpu.temp": ("CPU temperatura", "°C", 100, 0), "cpu.load": ("CPU uso", "%", 100, 0),
    "cpu.clock": ("CPU clock", "GHz", 6, 1), "cpu.power": ("CPU consumo", "W", 200, 0),
    "gpu.temp": ("GPU temperatura", "°C", 100, 0), "gpu.hot": ("GPU ponto quente", "°C", 110, 0),
    "gpu.load": ("GPU uso", "%", 100, 0), "gpu.clock": ("GPU clock", "MHz", 3000, 0),
    "gpu.power": ("GPU consumo", "W", 400, 0), "gpu.mem": ("GPU memória", "%", 100, 0),
    "gpu.fan": ("GPU ventoinha", "RPM", 3500, 0),
    "ram.load": ("RAM uso", "%", 100, 0), "ram.used": ("RAM usada", "GB", None, 1),
    "ram.temp": ("RAM temperatura", "°C", 90, 0),
    "disk.temp": ("Disco temperatura", "°C", 80, 0), "disk.load": ("Disco ocupado", "%", 100, 0),
    "disk.free": ("Disco livre", "GB", None, 0), "disk.read": ("Disco leitura", "MB/s", 500, 1),
    "disk.write": ("Disco gravação", "MB/s", 500, 1),
    "board.temp": ("Placa-mãe temperatura", "°C", 90, 0),
    "fan.1": ("Ventoinha 1", "RPM", 2500, 0), "fan.2": ("Ventoinha 2", "RPM", 2500, 0),
    "fan.3": ("Ventoinha 3", "RPM", 2500, 0),
    "net.down": ("Internet download", "Mb/s", 500, 1), "net.up": ("Internet upload", "Mb/s", 200, 1),
    "fps": ("FPS do jogo", "FPS", 144, 0), "battery": ("Bateria", "%", 100, 0),
    "uptime": ("PC ligado há", "h", None, 1), "procs": ("Processos", "", None, 0),
}


def describe(key):
    if key in CATALOG:
        return CATALOG[key]
    return key.rsplit("/", 2)[-2] if "/" in key else key, "", 100, 1


class Sensors(threading.Thread):
    """Reads everything once a second. `values` is replaced, never changed in place."""

    def __init__(self, helper=None):
        super().__init__(daemon=True, name="sensores")
        self.helper = Path(helper) if helper else None
        self.values, self.raw, self.history = {}, [], {}
        self.status = "Lendo sensores..."
        self.full_access = False
        self.foreground = ("", False)
        self._quit = threading.Event()
        self._process = None
        self._next_start = 0
        self._net = self._disk = None

    def stop(self):
        self._quit.set()
        if self._process and self._process.poll() is None:
            self._process.terminate()

    def run(self):
        psutil.cpu_percent()
        while not self._quit.is_set():
            started = time.monotonic()
            values = self._basic(started)
            document = self._ask_helper()
            if document:
                self.full_access = bool(document.get("admin"))
                self.raw = document.get("sensors", [])
                values.update(pick(self.raw))
                if document.get("error"):
                    self.status = "Sensores: " + document["error"]
                elif "cpu.temp" in values:
                    self.status = f"{len(self.raw)} sensores lidos"
                elif document.get("ready"):
                    self.status = ("Sem temperatura da CPU: ela precisa de um driver que só o MAG-Instalador.exe coloca. "
                                    "Instale com a opção Temperatura da CPU e da placa-mãe marcada."
                                   if not self.full_access else "A CPU não informou a temperatura")
                self.foreground = foreground_app()
                rates = document.get("fps") or {}
                rate = rates.get(str(self.foreground[2])) if len(self.foreground) > 2 else None
                if rate:
                    values["fps"] = rate
            for key, value in values.items():
                self.history.setdefault(key, collections.deque(maxlen=90)).append(value)
            self.values = values
            self._quit.wait(max(0.1, 1 - (time.monotonic() - started)))

    def _basic(self, now):
        values = {"cpu.load": psutil.cpu_percent(), "procs": len(psutil.pids())}
        memory = psutil.virtual_memory()
        values["ram.load"], values["ram.used"] = memory.percent, memory.used / 1024 ** 3
        try:
            disk = psutil.disk_usage(os.environ.get("SystemDrive", "") + "/")
            values["disk.load"], values["disk.free"] = disk.percent, disk.free / 1024 ** 3
        except OSError:
            pass
        values["uptime"] = (time.time() - psutil.boot_time()) / 3600
        try:
            if frequency := psutil.cpu_freq():
                values["cpu.clock"] = frequency.current / 1000
            if battery := psutil.sensors_battery():
                values["battery"] = battery.percent
            net, disk = psutil.net_io_counters(), psutil.disk_io_counters()
        except (OSError, RuntimeError, AttributeError):
            net = disk = None
        if net and self._net:
            span = max(0.2, now - self._net[0])
            values["net.down"] = max(0, net.bytes_recv - self._net[1].bytes_recv) * 8e-6 / span
            values["net.up"] = max(0, net.bytes_sent - self._net[1].bytes_sent) * 8e-6 / span
        if disk and self._disk:
            span = max(0.2, now - self._disk[0])
            values["disk.read"] = max(0, disk.read_bytes - self._disk[1].read_bytes) / 1e6 / span
            values["disk.write"] = max(0, disk.write_bytes - self._disk[1].write_bytes) / 1e6 / span
        self._net = (now, net) if net else None
        self._disk = (now, disk) if disk else None
        return values

    def _ask_helper(self):
        try:
            with socket.create_connection(("127.0.0.1", PORT), 0.5) as link:
                link.settimeout(1.5)
                data = b""
                while part := link.recv(65536):
                    data += part
            return json.loads(data)
        except (OSError, ValueError):
            pass
        # Without the elevated service, an ordinary copy still reads the graphics card and disks.
        if self.helper and self.helper.is_file() and time.monotonic() > self._next_start:
            self._next_start = time.monotonic() + 20
            if self._process and self._process.poll() not in (None, 2):  # 2: another copy already has the port.
                self.raw = []
                self.status = f"O leitor de temperaturas fechou com erro ({self._process.returncode})"
            try:
                self._process = subprocess.Popen([str(self.helper)], creationflags=NO_WINDOW if WINDOWS else 0)
            except OSError as error:
                self.status = f"Sensores: {error}"
        return None


def pick(raw):
    """Chooses the readings that stand for each component."""
    found = {}

    def best(key, kinds, sensor_type, names=(), scale=1.0, reduce=None, minimum=0.0):
        options = [s for s in raw if s["type"] == sensor_type and s["kind"].startswith(kinds) and s["value"] > minimum]
        for name in names:
            match = [s["value"] for s in options if name.lower() in s["name"].lower()]
            if match:
                found[key] = match[0] * scale
                return
        if reduce and options:
            found[key] = reduce(s["value"] for s in options) * scale

    # With integrated and dedicated graphics together, the dedicated card is the one that matters.
    gpus = {s["kind"] for s in raw if s["kind"].startswith("Gpu")}
    gpu = next((kind for kind in ("GpuNvidia", "GpuAmd", "GpuIntel") if kind in gpus), "Gpu")
    best("cpu.temp", "Cpu", "Temperature", ("Package", "Tctl", "Core Average", "Core Max"), reduce=max)
    best("cpu.power", "Cpu", "Power", ("Package",))
    best("cpu.clock", "Cpu", "Clock", scale=0.001, reduce=lambda v: max(x for x in v), minimum=200)
    best("gpu.temp", gpu, "Temperature", ("GPU Core",), reduce=max)
    best("gpu.hot", gpu, "Temperature", ("Hot Spot", "Hotspot"))
    best("gpu.load", gpu, "Load", ("GPU Core", "D3D 3D"), minimum=-1)
    best("gpu.clock", gpu, "Clock", ("GPU Core",))
    best("gpu.power", gpu, "Power", ("GPU Package", "GPU Power", "GPU Core"), reduce=max)
    best("gpu.fan", gpu, "Fan", ("GPU",), reduce=max, minimum=-1)
    used = [s["value"] for s in raw if s["kind"] == gpu and s["name"] == "GPU Memory Used"]
    total = [s["value"] for s in raw if s["kind"] == gpu and s["name"] == "GPU Memory Total"]
    if used and total and total[0]:
        found["gpu.mem"] = 100 * used[0] / total[0]
    drives = [s["value"] for s in raw if s["kind"] == "Storage" and s["type"] == "Temperature"
              and not any(word in s["name"].lower() for word in ("warning", "critical", "limit")) and 0 < s["value"] < 120]
    if drives:
        found["disk.temp"] = max(drives)
    modules = [s["value"] for s in raw if s["kind"] == "Memory" and s["type"] == "Temperature"
               and not any(word in s["name"].lower() for word in ("limit", "resolution")) and 0 < s["value"] < 120]
    if modules:
        found["ram.temp"] = max(modules)
    board = [s for s in raw if s["kind"] in ("Motherboard", "SuperIO", "EmbeddedController")]
    warm = [s for s in board if s["type"] == "Temperature" and 5 < s["value"] < 115]
    named = [s for s in warm if any(word in s["name"].lower() for word in ("motherboard", "system", "chipset", "pch"))]
    if warm:
        found["board.temp"] = (named or warm)[0]["value"]
    fans = [s["value"] for s in board if s["type"] == "Fan" and s["value"] > 0]
    for index, value in enumerate(fans[:3], 1):
        found[f"fan.{index}"] = value
    for sensor in raw:
        found[sensor["id"]] = sensor["value"]
    return found


def foreground_app():
    """(program, fills the monitor, process id) of the window in use."""
    if not WINDOWS:
        return "", False, 0
    from ctypes import wintypes
    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = wintypes.HWND
    user.MonitorFromWindow.restype = wintypes.HMONITOR
    window = user.GetForegroundWindow()
    if not window:
        return "", False, 0

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]

    pid, area, info = wintypes.DWORD(), wintypes.RECT(), MonitorInfo()
    info.size = ctypes.sizeof(info)
    user.GetWindowThreadProcessId(wintypes.HWND(window), ctypes.byref(pid))
    user.GetWindowRect(wintypes.HWND(window), ctypes.byref(area))
    user.GetMonitorInfoW(wintypes.HMONITOR(user.MonitorFromWindow(wintypes.HWND(window), 2)), ctypes.byref(info))
    m = info.monitor
    full = area.left <= m.left and area.top <= m.top and area.right >= m.right and area.bottom >= m.bottom
    try:
        name = psutil.Process(pid.value).name()
    except psutil.Error:
        name = ""
    shell = name.lower() in ("explorer.exe", "searchhost.exe", "lockapp.exe", "mag.exe", "")
    return name, full and not shell, pid.value


class Media(threading.Thread):
    """Music that is playing now, from the Windows media controls."""

    def __init__(self):
        super().__init__(daemon=True, name="musica")
        self.playing, self.title, self.artist, self.cover = False, "", "", None
        self.app, self.extra_app = "", ""
        self.status = "Nenhuma música tocando"

    def run(self):
        if WINDOWS:
            asyncio.run(self._watch())

    async def _watch(self):
        try:
            from winrt.windows.media import MediaPlaybackType
            from winrt.windows.media.control import (
                GlobalSystemMediaTransportControlsSessionManager as Manager,
                GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status)
            manager = await Manager.request_async()
        except Exception as error:  # The winrt bindings raise many unrelated types.
            self.status = f"Música indisponível: {error}"
            return
        seen = None
        while True:
            try:
                current = None
                for session in manager.get_sessions():
                    info = session.get_playback_info()
                    if info.playback_status != Status.PLAYING:
                        continue
                    app = session.source_app_user_model_id
                    chosen = app.casefold() == self.extra_app.strip().casefold()
                    if info.playback_type == MediaPlaybackType.MUSIC or chosen:
                        current = session
                        break
                    self.status = f"Mídia sem classificação de música: {app}"
                if current:
                    details = await current.try_get_media_properties_async()
                    self.title, self.artist = details.title or "", details.artist or ""
                    self.app = current.source_app_user_model_id
                    if (self.title, self.artist) != seen:
                        seen = (self.title, self.artist)
                        self.cover = await self._cover(details.thumbnail)
                    self.status = f"Tocando: {self.title}"
                self.playing = current is not None
            except Exception as error:
                self.playing = False
                self.status = f"Música: {error}"
            await asyncio.sleep(0.5)

    @staticmethod
    async def _cover(reference):
        if not reference:
            return None
        from PIL import Image
        from winrt.windows.storage.streams import Buffer, InputStreamOptions
        try:
            stream = await reference.open_read_async()
            size = min(stream.size, 8_000_000)
            buffer = Buffer(size)
            await stream.read_async(buffer, size, InputStreamOptions.READ_AHEAD)
            return Image.open(io.BytesIO(bytes(memoryview(buffer)))).convert("RGB")
        except Exception:
            return None


class Spectrum(threading.Thread):
    """Loudness of 24 frequency bands of the sound the PC is playing."""
    BANDS = 24

    def __init__(self):
        super().__init__(daemon=True, name="audio")
        self.levels = np.zeros(self.BANDS)
        self.wanted_until = 0.0

    def want(self):
        self.wanted_until = time.monotonic() + 3
        return self.levels

    def run(self):
        while True:
            if time.monotonic() > self.wanted_until:
                time.sleep(0.3)
                continue
            try:
                import soundcard
                speaker = soundcard.default_speaker()
                source = soundcard.get_microphone(speaker.id, include_loopback=True)
                rate, size = 48000, 1600
                edges = np.geomspace(45, 16000, self.BANDS + 1) * 4096 / rate
                window, tail = np.hanning(4096), np.zeros(4096)
                with source.recorder(samplerate=rate, blocksize=size) as recorder:
                    while time.monotonic() < self.wanted_until:
                        block = recorder.record(numframes=size).mean(axis=1)
                        tail = np.concatenate((tail[len(block):], block))
                        power = np.abs(np.fft.rfft(tail * window)) / 400
                        bands = np.array([power[int(a):max(int(a) + 1, int(b))].max() for a, b in zip(edges, edges[1:])])
                        level = np.clip((20 * np.log10(bands + 1e-6) + 52) / 55, 0, 1)
                        self.levels = np.maximum(level, self.levels * 0.82)
            except Exception:  # No sound device, or it changed: try again later.
                self.levels = np.zeros(self.BANDS)
                time.sleep(3)


class Weather(threading.Thread):
    CODES = {0: "Céu limpo", 1: "Quase limpo", 2: "Parcial", 3: "Nublado", 45: "Neblina", 48: "Neblina",
             51: "Garoa", 53: "Garoa", 55: "Garoa", 61: "Chuva fraca", 63: "Chuva", 65: "Chuva forte",
             71: "Neve", 73: "Neve", 75: "Neve", 80: "Pancadas", 81: "Pancadas", 82: "Temporal",
             95: "Trovoadas", 96: "Granizo", 99: "Granizo"}

    def __init__(self):
        super().__init__(daemon=True, name="clima")
        self.city, self.now, self.status = "", None, "Informe a cidade"
        self.changed = threading.Event()

    def set_city(self, city):
        if city.strip() != self.city:
            self.city, self.now = city.strip(), None
            self.changed.set()

    @staticmethod
    def _get(url, **query):
        with urllib.request.urlopen(url + "?" + urllib.parse.urlencode(query), timeout=10) as reply:
            return json.load(reply)

    def run(self):
        while True:
            self.changed.clear()
            pause = 900
            if self.city:
                try:
                    place = self._get("https://geocoding-api.open-meteo.com/v1/search", name=self.city, count=1, language="pt")
                    if not place.get("results"):
                        self.status = "Cidade não encontrada"
                    else:
                        spot = place["results"][0]
                        data = self._get("https://api.open-meteo.com/v1/forecast", latitude=spot["latitude"],
                                         longitude=spot["longitude"], timezone="auto",
                                         current="temperature_2m,weather_code,relative_humidity_2m",
                                         daily="temperature_2m_max,temperature_2m_min", forecast_days=1)
                        now = data["current"]
                        self.now = dict(temp=now["temperature_2m"], text=self.CODES.get(now["weather_code"], ""),
                                        code=now["weather_code"], humidity=now["relative_humidity_2m"], city=spot["name"],
                                        high=data["daily"]["temperature_2m_max"][0], low=data["daily"]["temperature_2m_min"][0])
                        self.status = f"{spot['name']}: {self.now['temp']:.0f} °C"
                except (OSError, ValueError, KeyError, IndexError) as error:
                    self.status, pause = f"Clima indisponível: {error}", 60
            self.changed.wait(pause)


def today():
    now = dt.datetime.now()
    days = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")
    months = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")
    return now, f"{days[now.weekday()]}, {now.day} {months[now.month - 1]}"
