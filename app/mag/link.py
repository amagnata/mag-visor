"""USB link with the board: protocol, reconnection and adaptive picture encoding."""
import collections
import hashlib
import io
import queue
import struct
import threading
import time
import zlib

import numpy as np
import serial
from serial.tools.list_ports import comports

BOOT_BAUD = 921600
FAST_BAUDS = (2000000, 1500000)
BAND = 16
CLIP_MAGIC = 0x3347414D
MAX_JPEG = 12000
REPLIES = b"KENIU"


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


def encode_jpeg(image, target, quality):
    """JPEG near `target` bytes. Returns the data and the quality to start from next time."""
    for _ in range(4):
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=quality, subsampling=2, optimize=True)
        size = buffer.tell()
        if size <= target or quality <= 5:
            break
        quality = max(5, min(quality - 1, int(quality * (target / size) ** 1.1)))
    following = min(92, quality + (3 if size < target * 0.7 else 1)) if size < target * 0.9 else quality
    return buffer.getvalue(), following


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
        self.info = None
        self.latest_stats = None
        self._stats_number = 0
        self._outbox = queue.Queue()
        self._write_error = None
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
                self.line.write(data)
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
            if self.buffer[0] != 0xA7 or self.buffer[1] not in REPLIES or self.buffer[3] > 64:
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
                del self.waiting[sequence]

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
        """Sends picture data without waiting for each answer. Returns the time spent blocked."""
        started = time.perf_counter()
        self._settle(self._replies(False))
        limit = time.monotonic() + 2
        while len(self.waiting) >= window:
            self._settle(self._replies(True))
            if time.monotonic() > limit:
                raise LinkError("A placa parou de responder.")
        blocked = time.perf_counter() - started
        self.waiting[self._send(kind, payload)] = len(payload)
        return blocked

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
        self._picture = None
        self._fresh = threading.Event()
        self._jobs = queue.Queue()
        self._quit = threading.Event()
        self._idle = threading.Event()

    # Called from other threads.
    def submit(self, image, video=False):
        self._picture = (image, video)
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
        applied, shown, shown_picture = {}, None, None
        room = self.baud / 10
        share = 0.86
        quality, last_change, blurry = 50, 0.0, False
        heavy = 0
        next_stats = time.monotonic() + 1
        base, answered = None, time.monotonic()
        blocked_time = calm_since = 0.0
        while not self._quit.is_set() and self.enabled:
            self._fresh.wait(0.1)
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
            now = time.monotonic()
            if now >= next_stats:
                board.ask_stats()
                next_stats = now + 1
            stats, board.latest_stats = board.latest_stats, None
            if stats:
                if base:
                    span = (stats["millis"] - base["millis"]) / 1000
                    self.real_fps = (stats["frames"] - base["frames"]) / span if span > 0 else 0
                base = self.board_stats = stats
                answered = now
            elif now - answered > 5:
                raise LinkError("A placa parou de responder.")
            if board.damaged:
                board.damaged = False
                shown = shown_picture = None
            picture = self._picture
            if picture is None:
                continue
            image, video = picture
            size = (240, 320) if applied.get("rotation", 1) % 2 == 0 else (320, 240)
            if image.size != size:
                continue
            changed = picture is not shown_picture
            if not changed and not (blurry and now - last_change > 0.4):
                continue
            refine = not changed
            shown_picture = picture
            if changed:
                last_change = now
            target = min(MAX_JPEG, room / max(1, self.fps_limit) * share)
            packets = None
            if refine or not video:
                pixels = rgb565(image)
                packets = self._bands(pixels, shown)
                cost = sum(len(p) + 14 for _, p in packets)
                heavy = heavy + 1 if cost > target else 0
                # A single big change is sent whole; repeated ones become JPEG to keep the pace.
                if not refine and heavy > 2:
                    packets = None
            if packets is None:
                data, quality = encode_jpeg(image, target, quality)
                blocked = board.stream(b"J", data)
                shown, blurry = None, True
                period = 1 / max(1, self.fps_limit)
                # Waiting longer than the frame allows means the link is saturated.
                if blocked > period * 0.25:
                    blocked_time += 1
                    if blocked_time >= 3:
                        share, blocked_time, calm_since = max(0.35, share * 0.86), 0, now
                else:
                    blocked_time = max(0, blocked_time - 0.25)
                    if now - calm_since > 5:
                        share, calm_since = min(0.92, share * 1.01), now
            else:
                for kind, payload in packets:
                    board.stream(kind, payload)
                shown, blurry = pixels, False
        try:
            board.drain()
            if self._quit.is_set():
                board.request(b"S")
        except OSError:
            pass

    @staticmethod
    def _bands(pixels, previous):
        height, width = pixels.shape
        difference = pixels != previous if previous is not None and previous.shape == pixels.shape else None
        packets = []
        for y in range(0, height, BAND):
            top, bottom, left, right = y, min(y + BAND, height), 0, width
            if difference is not None:
                rows, columns = np.nonzero(difference[y:bottom])
                if not rows.size:
                    continue
                top, bottom = y + int(rows[0]), y + int(rows[-1]) + 1
                left, right = int(columns.min()), int(columns.max()) + 1
            raw = pixels[top:bottom, left:right].tobytes()
            packed = zlib.compress(raw, 6)
            box = struct.pack("<4H", left, top, right - left, bottom - top)
            packets.append((b"Z", box + packed) if len(packed) < len(raw) else (b"R", box + raw))
        return packets

    # ------------------------------------------------------------------ clip

    def upload_clip(self, frames, interval, rotation, done=None):
        """Stores ready JPEG frames in the board's flash memory."""
        body = b"".join(struct.pack("<H", len(frame)) + frame for frame in frames)
        token = hashlib.blake2s(body, digest_size=16).digest()

        def job(board):
            if len(body) > board.info["capacity"]:
                raise LinkError("O clipe não cabe na memória da placa.")
            header = struct.pack("<IIIB16s", CLIP_MAGIC, len(body), int(interval * 1e6), rotation, token)
            status, _ = board.request(b"B", header, timeout=5)
            if status == "U":
                for offset in range(0, len(body), 4096):
                    if self._quit.is_set():
                        raise LinkError("Envio interrompido.")
                    board.request(b"W", body[offset:offset + 4096], timeout=5)
                    self.progress = (offset + 4096) / len(body)
                board.request(b"F", timeout=5)
            board.info["clip"] = token
            return token

        self.run_job(job, done)
