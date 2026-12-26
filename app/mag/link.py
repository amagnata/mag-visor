"""USB link with the board: protocol, reconnection and what goes to its memory."""
import collections
import queue
import struct
import threading
import time
import zlib

import numpy as np
from PIL import ImageDraw
import serial
from serial.tools.list_ports import comports

from .gif import LARGEST, Overlay, encoded

BOOT_BAUD = 921600
FAST_BAUDS = (2000000, 1500000)
BAND = 16
CLIP_BLOCK = 65536  # Clips begin at multiples of this in the memory of the board.
CLIPS = 8
MAX_JPEG = 12000
LIVE_QUALITY = 88  # For what moves and is sent by the PC. Looks come first, so the rate gives way.
LATEST_FIRMWARE = 4
REPLIES = b"KENIU"


Scene = collections.namedtuple("Scene", "clip overlay")  # A GIF for the board to play and the picture that goes over it.


class LinkError(OSError):
    pass


class OldFirmware(LinkError):
    pass


def candidate_ports(preferred=""):
    """Ports that may hold the board, the preferred one first."""
    ports = list(comports())
    names = [p.device for p in ports if p.vid == 0x1A86 or "CH34" in (p.description or "").upper()]
    if preferred:
        names = [preferred] + [n for n in names if n != preferred] if any(
            p.device == preferred for p in ports) or "://" in preferred else names
    return names


def rgb565(image):
    """Big-endian RGB565, the byte order the panel takes."""
    rgb = np.asarray(image, dtype=np.uint16)
    return (((rgb[:, :, 0] & 248) << 8) | ((rgb[:, :, 1] & 252) << 3) | (rgb[:, :, 2] >> 3)).astype(">u2")


class Board:
    """One open connection. Used by a single thread."""

    def __init__(self, port):
        self.line = serial.serial_for_url(port, do_not_open=True)
        self.line.baudrate = BOOT_BAUD
        self.line.timeout = 0.05
        self.line.write_timeout = 3
        if "://" not in port:
            self.line.dtr = self.line.rts = False
        self.line.open()
        self.buffer = bytearray()
        self.sequence = 0
        self.waiting = collections.OrderedDict()
        self.damaged = False
        self.answered = 0.0
        self.info = None
        self.latest_stats = None
        self._stats_number = 0
        self._outbox = queue.Queue()
        self._write_error = None
        self.line_rate = 0.0  # Bytes per second that the port really takes, measured on long writes.
        self._writer = threading.Thread(target=self._write_all, daemon=True, name="visor-envio")
        self._writer.start()

    def close(self):
        self._outbox.put(None)
        self._writer.join(3.5)
        self.line.close()

    def _write_all(self):
        # Writing on its own thread lets the next picture be encoded during the transfer.
        while (data := self._outbox.get()) is not None:
            try:
                started = time.perf_counter()
                self.line.write(data)
                spent = time.perf_counter() - started
                if len(data) > 1500 and spent > 0:
                    rate = len(data) / spent
                    self.line_rate = self.line_rate * 0.9 + rate * 0.1 if self.line_rate else rate
            except (OSError, ValueError) as error:
                self._write_error = error
                return

    def _replies(self, block):
        if block:
            self.buffer += self.line.read(self.line.in_waiting or 1)
        while waiting := self.line.in_waiting:
            self.buffer += self.line.read(waiting)
        found = []
        while len(self.buffer) >= 4:
            if self.buffer[0] != 0xA7 or self.buffer[1] not in REPLIES:
                del self.buffer[0]
                continue
            end = 4 + self.buffer[3]
            if len(self.buffer) < end:
                break
            found.append((chr(self.buffer[1]), self.buffer[2], bytes(self.buffer[4:end])))
            del self.buffer[:end]
        return found

    def _send(self, kind, payload=b""):
        self.sequence = self.sequence % 255 + 1
        body = struct.pack("<cBH", kind, self.sequence, len(payload)) + payload
        if self._write_error:
            raise LinkError(f"Falha no USB: {self._write_error}")
        self._outbox.put(b"\xa7\x5a" + body + struct.pack("<I", zlib.crc32(body)))
        return self.sequence

    def _settle(self, replies):
        for status, sequence, data in replies:
            if status == "I" and sequence == self._stats_number:
                self.latest_stats = self._parse_stats(data)
                self._stats_number = 0
            elif sequence in self.waiting:
                if status != "K":
                    self.damaged = True
                # The board draws in order, so what was sent before a drawn picture and has no answer was lost on the way.
                while status != "N" and next(iter(self.waiting)) != sequence:
                    self.waiting.popitem(last=False)
                    self.damaged = True
                del self.waiting[sequence]
                self.answered = time.monotonic()

    def request(self, kind, payload=b"", timeout=1.5, accept="KIU"):
        """Sends one command and waits for its answer."""
        sequence = self._send(kind, payload)
        limit = time.monotonic() + timeout
        while time.monotonic() < limit:
            replies = self._replies(True)
            for status, number, data in replies:
                if number == sequence:
                    self._settle(replies)
                    if status not in accept:
                        raise LinkError(f"A placa recusou o comando {kind.decode()}.")
                    return status, data
            self._settle(replies)
        raise LinkError("A placa parou de responder.")

    def stream(self, kind, payload, window=3):
        """Sends picture data without waiting for each answer."""
        self._settle(self._replies(False))
        begun = time.monotonic()
        while len(self.waiting) >= window:
            self._settle(self._replies(True))
            silent = time.monotonic() - max(begun, self.answered)
            if silent > 0.5:
                # Everything in flight was lost. A board that is really gone fails the statistics check instead.
                self.waiting.clear()
                self.damaged = True
        self.waiting[self._send(kind, payload)] = len(payload)

    def picture(self, data):
        """Sends one JPEG, in parts when it is larger than a packet."""
        if len(data) <= MAX_JPEG:
            self.stream(b"J", data)
            return
        parts = [data[at:at + MAX_JPEG - 1] for at in range(0, len(data), MAX_JPEG - 1)]
        for number, part in enumerate(parts):
            self.stream(b"M" if number == len(parts) - 1 else b"j", bytes((number,)) + part)

    def drain(self, timeout=2):
        limit = time.monotonic() + timeout
        while self.waiting:
            self._settle(self._replies(True))
            if time.monotonic() > limit:
                raise LinkError("A placa parou de responder.")

    def hello(self, patience=3.0):
        limit = time.monotonic() + patience
        while time.monotonic() < limit:
            try:
                _, data = self.request(b"H", timeout=0.3)
                break
            except LinkError:
                continue
        else:
            self.line.reset_input_buffer()
            self.line.write(b"\xa7H")
            time.sleep(0.3)
            old = self.line.read(max(4, self.line.in_waiting))
            if b"CYD" in old:
                raise OldFirmware("A placa está com o firmware antigo.")
            raise LinkError("Sem resposta da placa.")
        name, version, driver, rotation, slots, slot_size, capacity, clip = struct.unpack("<4sBBBBHI16s", data)
        if name != b"MAG3":
            raise OldFirmware("Firmware não reconhecido.")
        self.info = dict(version=version, driver={1: "ili9341", 2: "st7789"}.get(driver), rotation=rotation,
                         slots=slots, capacity=capacity, clip=clip)
        return self.info

    def speed_up(self):
        """Moves to the fastest rate that survives a test. Returns the rate in use."""
        for baud in FAST_BAUDS:
            self.request(b"N", struct.pack("<I", baud))
            time.sleep(0.03)
            self.line.baudrate = baud
            try:
                probe = bytes(range(256)) * 8
                for _ in range(6):
                    # An invalid band is refused only after its checksum passed.
                    status, _ = self.request(b"R", b"\0" * 8 + probe, timeout=0.4, accept="KE")
                return baud
            except LinkError:
                self.line.baudrate = BOOT_BAUD
                time.sleep(3.3)
                self.buffer.clear()
                self.request(b"?", timeout=1)
        return BOOT_BAUD

    @staticmethod
    def _parse_stats(data):
        names = ("millis", "frames", "decode", "frame", "errors", "heap", "crc", "playing")
        return dict(zip(names, struct.unpack("<7IB", data)))

    def stats(self):
        return self._parse_stats(self.request(b"?")[1])

    def clips(self):
        """What is stored in the board: {token: (offset, bytes, rotation)}."""
        data = self.request(b"G")[1]
        found = (struct.unpack_from("<IIB16s", data, at) for at in range(0, len(data), 25))
        return {token: (offset, size, rotation) for offset, size, rotation, token in found}

    def ask_stats(self):
        """Requests statistics without stopping the pictures. The answer lands in latest_stats."""
        self._stats_number = self._send(b"?")


class ScreenLink(threading.Thread):
    """Keeps the board connected and shows the newest submitted picture."""

    def __init__(self):
        super().__init__(daemon=True, name="visor")
        self.port = ""
        self.enabled = True
        self.status = "Procurando o visor..."
        self.state = "searching"  # searching, connected, old, paused
        self.info = None
        self.baud = 0
        self.real_fps = 0.0
        self.board_stats = {}
        self.progress = None
        self.settings = {}
        self.fps_limit = 30
        self.sending = {}
        self.gif = ""  # What is happening with the GIF of the active layout.
        self._picture = None
        self._fresh = threading.Event()
        self._jobs = queue.Queue()
        self._quit = threading.Event()
        self._idle = threading.Event()

    # Called from other threads.
    def submit(self, image, moving=False):
        """`image` is a picture, or a Scene when the firmware plays GIFs."""
        self._picture = (image, moving)
        self._fresh.set()

    def set(self, **settings):
        self.settings = {**self.settings, **settings}
        self._fresh.set()

    def run_job(self, job, done=None):
        """Runs job(board) on the link thread; done(result, error) follows."""
        self._jobs.put((job, done))
        self._fresh.set()

    def pause(self, timeout=6):
        """Releases the serial port, for the firmware installer."""
        self.enabled = False
        self._fresh.set()
        return self._idle.wait(timeout)

    def resume(self):
        self._idle.clear()
        self.enabled = True

    def stop(self):
        self._quit.set()
        self._fresh.set()
        self.join(4)

    def run(self):
        while not self._quit.is_set():
            if not self.enabled:
                self.state, self.status = "paused", "Conexão pausada"
                self._idle.set()
                self._quit.wait(0.2)
                continue
            delay = 2.0
            ports = candidate_ports(self.port)
            if not ports:
                self.state, self.status = "searching", "Visor não encontrado. Confira o cabo USB."
            for port in ports:
                board = None
                try:
                    self.status = f"Abrindo {port}..."
                    board = Board(port)
                    self.info = board.hello()
                    self.baud = board.speed_up()
                    self.state, self.status = "connected", f"Conectado em {port}"
                    self._serve(board)
                    break
                except OldFirmware as error:
                    self.state, self.status, delay = "old", f"{port}: {error} Atualize na aba Visor.", 15.0
                except (OSError, ValueError, struct.error) as error:
                    self.state, self.status = "searching", f"{port}: {error} Tentando de novo..."
                finally:
                    self.info = None if self.state != "connected" else self.info
                    self.real_fps = 0.0
                    self._fail_jobs()
                    if board:
                        try:
                            board.close()
                        except OSError:
                            pass
                if self._quit.is_set() or not self.enabled:
                    break
            limit = time.monotonic() + delay
            while time.monotonic() < limit and self.enabled and not self._quit.is_set():
                time.sleep(0.05)

    def _fail_jobs(self):
        self.progress = None
        while True:
            try:
                _, done = self._jobs.get_nowait()
            except queue.Empty:
                return
            if done:
                done(None, LinkError("O visor foi desconectado."))

    def _apply(self, board, applied):
        for name, value in self.settings.items():
            if applied.get(name) == value:
                continue
            if name == "rotation":
                board.request(b"O", bytes((value,)))
            elif name == "invert":
                board.request(b"I", bytes((int(value),)))
            elif name == "brightness":
                board.request(b"L", bytes((value,)))
            elif name == "led":
                board.request(b"C", bytes(value))
            elif name == "idle":
                board.request(b"D", struct.pack("<BH", *value))
            applied[name] = value
            if name == "rotation":
                applied["_moved"] = True
            if name != "led" and name != "brightness":
                applied["_save"] = time.monotonic() + 3
        if applied.get("_save", 0) and time.monotonic() > applied["_save"]:
            board.request(b"S")
            applied["_save"] = 0

    def _serve(self, board):
        player = ScenePlayer(self, board) if board.info["version"] >= 4 else None
        self.gif = ""
        # `shown` is the last picture sent. Bands that are not `exact` still carry JPEG losses.
        applied, shown, shown_picture, exact = {}, None, None, None
        last_jpeg, credit, heavy = 0.0, 0.0, 0
        waiting = None  # What is shown while a GIF is being stored.
        updates = 0
        next_stats = time.monotonic() + 1
        base, answered = None, time.monotonic()
        self.sending = {}
        while not self._quit.is_set() and self.enabled:
            period = 1 / max(1, self.fps_limit)
            unfinished = shown is not None and not exact.all()
            self._fresh.wait(period if unfinished else 0.1)
            self._fresh.clear()
            board._settle(board._replies(False))
            try:
                job, done = self._jobs.get_nowait()
            except queue.Empty:
                pass
            else:
                board.drain()
                try:
                    result, error = job(board), None
                except (OSError, ValueError) as problem:
                    result, error = None, problem
                self.progress = None
                shown = shown_picture = None
                if done:
                    done(result, error)
            if self.settings and any(applied.get(k) != v for k, v in self.settings.items()) or applied.get("_save"):
                board.drain()
                self._apply(board, applied)
                if applied.pop("_moved", False):
                    shown = shown_picture = None
                    if player:
                        player.playing = None
            now = time.monotonic()
            if now >= next_stats:
                board.ask_stats()
                next_stats = now + 1
            stats, board.latest_stats = board.latest_stats, None
            if stats:
                if base:
                    span = (stats["millis"] - base["millis"]) / 1000
                    self.real_fps = (stats["frames"] - base["frames"] + updates) / span if span > 0 else 0
                updates = 0
                base = self.board_stats = stats
                answered = now
            elif now - answered > 5:
                raise LinkError("A placa parou de responder.")
            if board.damaged:
                board.damaged = False
                shown = shown_picture = None
                if player:
                    player.playing = None
            picture = self._picture
            if picture is None:
                continue
            image, moving = picture
            if isinstance(image, Scene):
                poster = player.show(image, applied) if player else image.clip.poster
                if poster is None:  # The board is playing by itself.
                    shown = shown_picture = None
                    continue
                if waiting is None or waiting[0] is not poster:
                    waiting = poster, False
                picture, image, moving = waiting, *waiting
            elif player and player.wanted:
                player.leave()
                self.gif = ""
            size = (240, 320) if applied.get("rotation", 1) % 2 == 0 else (320, 240)
            if image.size != size:
                continue
            changed = picture is not shown_picture
            if not changed and (shown is None or exact.all()):
                continue
            shown_picture = picture
            room = min(self.baud / 10, board.line_rate or self.baud)
            target = min(MAX_JPEG, room * period * 0.9)
            if changed:
                pixels = rgb565(image)
                packets = self._bands(pixels, shown, target if moving else None)
                size_exact = sum(len(p) + 14 for _, p in packets) if packets is not None else float("inf")
                # A single big change is sent whole; repeated ones become JPEG to keep the pace.
                heavy = heavy + 1 if size_exact > target else 0
                if moving and packets is None or heavy > 2:
                    data = encoded(image, LIVE_QUALITY, LARGEST if player else MAX_JPEG)
                    if len(data) < size_exact:
                        board.picture(data)
                        shown, exact, credit, last_jpeg = pixels, np.zeros((size[1] + BAND - 1) // BAND, bool), 0.0, now
                        self.sending = dict(quality=LIVE_QUALITY, bytes=len(data))
                        continue
                if shown is None:
                    exact = np.ones((size[1] + BAND - 1) // BAND, bool)
                for kind, payload in packets:
                    board.stream(kind, payload)
                    credit -= len(payload) + 14
                shown = pixels
                updates += bool(packets)
                self.sending = dict(quality=100, bytes=sum(len(p) for _, p in packets))
            credit = min(credit + target, MAX_JPEG)
            # What stays still after a JPEG is replaced by exact pixels, within the same byte budget.
            if now - last_jpeg > 0.4:
                for index in np.flatnonzero(~exact):
                    kind, payload = self._pack(shown, 0, int(index) * BAND, size[0], min((int(index) + 1) * BAND, size[1]))
                    if len(payload) + 14 > credit:
                        break
                    board.stream(kind, payload)
                    credit -= len(payload) + 14
                    exact[index] = True
        try:
            board.drain()
            if self._quit.is_set():
                board.request(b"S")
        except OSError:
            pass

    @staticmethod
    def _pack(pixels, left, top, right, bottom):
        raw = pixels[top:bottom, left:right].tobytes()
        packed = zlib.compress(raw, 6)
        box = struct.pack("<4H", left, top, right - left, bottom - top)
        return (b"Z", box + packed) if len(packed) < len(raw) else (b"R", box + raw)

    @classmethod
    def _bands(cls, pixels, previous, limit=None):
        """Lossless packets with what changed, or None when they pass `limit` bytes."""
        height, width = pixels.shape
        difference = pixels != previous if previous is not None and previous.shape == pixels.shape else None
        packets, total = [], 0
        for y in range(0, height, BAND):
            top, bottom, left, right = y, min(y + BAND, height), 0, width
            if difference is not None:
                rows, columns = np.nonzero(difference[y:bottom])
                if not rows.size:
                    continue
                top, bottom = y + int(rows[0]), y + int(rows[-1]) + 1
                left, right = int(columns.min()), int(columns.max()) + 1
            packets.append(cls._pack(pixels, left, top, right, bottom))
            total += len(packets[-1][1]) + 14
            if limit and total > limit:
                return None
        return packets


class ScenePlayer:
    """Keeps the clip of a scene in the board and what is drawn over it."""

    def __init__(self, link, board):
        self.link, self.board = link, board
        self.stored = board.clips()
        self.playing = None
        self.used = {}  # When each clip was last on the screen.
        self.overlay, self.indexes, self.drawn = Overlay(), None, None
        self.since, self.wanted, self.sent = 0.0, None, 0
        self._poster = (None, None)

    def leave(self):
        self.playing = self.wanted = self.drawn = None
        self.sent = 0

    def show(self, scene, applied):
        """One step towards the scene. Returns the picture to show meanwhile, or None once the board is playing."""
        clip, now = scene.clip, time.monotonic()
        if clip.token != self.wanted:
            self.wanted, self.since, self.sent, self.playing = clip.token, now, 0, None
        if clip.token in self.stored:
            if self.playing != clip.token:
                self.board.drain()
                self.drawn = self.indexes = None
                self.board.request(b"Q", b"\xff")
                self._draw(scene.overlay)
                self.board.drain()
                self.board.request(b"P", clip.token)
                self.playing, self.started = clip.token, now
                if applied.get("idle", (0,))[0] == 2:
                    applied["_save"] = now + 3
            elif scene.overlay is not self.drawn:
                self._draw(scene.overlay)
            elif self.link.board_stats.get("playing") == 0 and now - self.started > 4:
                self.playing = None  # The board stopped by itself; start again.
            self.used[clip.token] = now
            self.link.gif = "Tocando da memória da placa"
            self.link.progress = None
            self.link.sending = dict(quality=clip.quality, bytes=len(clip.body) // clip.count)
            return None
        self._store(clip, now)
        return self._waiting(scene)

    def _draw(self, picture):
        self.drawn = picture
        indexes, repaint = self.overlay.index(picture)
        if repaint:
            entries = self.overlay.packed()
            self.board.stream(b"V", b"\1" + entries)
        for band in range(indexes.shape[0] // BAND):
            part = indexes[band * BAND:(band + 1) * BAND]
            before = self.indexes[band * BAND:(band + 1) * BAND] if self.indexes is not None else np.zeros_like(part)
            # With new colours the same numbers mean something else.
            if np.array_equal(part, before) and not (repaint and part.any()):
                continue
            self.board.stream(b"Q", bytes((band,)) + (zlib.compress(part.tobytes(), 6) if part.any() else b""))
        self.indexes = indexes

    def _store(self, clip, now):
        """Sends one block of the clip, so the rest of the link keeps working in between."""
        if not self.sent:
            place, last_used = self._place(len(clip.body), now)
            # Passing by quickly, as in a carousel, is not worth wearing the memory or losing another clip in use.
            if now - self.since < (60 if last_used and now - last_used < 1800 else 2):
                self.link.gif = "Mostrando a primeira imagem"
                return
            self.board.drain()
            header = struct.pack("<IIB16s", place, len(clip.body), self.link.settings.get("rotation", 1), clip.token)
            self.board.request(b"B", header, timeout=5)
            self.stored = {t: c for t, c in self.stored.items() if c[0] + c[1] <= place or c[0] >= place + len(clip.body)}
        self.board.drain()
        block = struct.pack("<I", self.sent) + clip.body[self.sent:self.sent + MAX_JPEG]
        for attempt in range(4):
            try:
                self.board.request(b"W", block, timeout=4)
                break
            except LinkError:
                if attempt == 3:
                    raise
        self.sent += len(block) - 4
        self.link.progress = self.sent / len(clip.body)
        self.link.gif = f"Gravando na placa: {self.link.progress:.0%}"
        self.link._fresh.set()
        if self.sent >= len(clip.body):
            self.board.request(b"F", timeout=5)
            self.stored = self.board.clips()
            self.sent = 0

    def _place(self, size, now):
        """The free space for a clip, or the one whose clips have been out of use the longest."""
        end = CLIP_BLOCK + self.board.info["capacity"]
        starts = {CLIP_BLOCK} | {-(-(offset + length) // CLIP_BLOCK) * CLIP_BLOCK for offset, length, _ in self.stored.values()}
        choices = []
        for start in starts | {(end - size) // CLIP_BLOCK * CLIP_BLOCK}:
            if start + size > end or start < CLIP_BLOCK:
                continue
            lost = [t for t, (offset, length, _) in self.stored.items() if offset < start + size and start < offset + length]
            if not lost and len(self.stored) >= CLIPS:
                continue
            choices.append((max((self.used.get(t, 1.0) for t in lost), default=0.0), len(lost), start))
        if not choices:
            raise LinkError("O GIF não cabe na memória da placa.")
        last_used, _, start = min(choices)
        return start, last_used

    def _waiting(self, scene):
        """The first picture of the GIF with a line that grows as it is sent."""
        width, height = scene.clip.poster.size
        length = int(width * (self.link.progress or 0) / 16) * 16 if self.sent else 0
        key = scene.clip.token, id(scene.overlay), length
        if self._poster[0] != key:
            image = scene.clip.poster.copy()
            image.paste(scene.overlay, (0, 0), scene.overlay)
            if length:
                ImageDraw.Draw(image).rectangle((0, height - 3, length, height), fill=(53, 214, 255))
            self._poster = key, image
        return self._poster[1]
