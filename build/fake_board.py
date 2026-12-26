"""A stand-in for the board on a TCP port, with the timing of the real one: serial line, four buffers, decoding.

Used to check the pace of the PC side. Not a measurement of the real board.
"""
import io, queue, random, select, socket, struct, sys, threading, time, zlib
from PIL import Image

LINE = float(sys.argv[2]) if len(sys.argv) > 2 else 0.95  # share of the nominal serial rate
SHARED_LOCK = "trava" in sys.argv  # Firmware 1 and 2: a waiting read holds back the answers.
LOSS = 0.02 if "perda" in sys.argv else 0  # Share of packets that vanish.
DRAW = float(sys.argv[3]) / 1000 if len(sys.argv) > 3 else 0.0320  # seconds per picture


def main(port):
    server = socket.create_server(("127.0.0.1", port))
    while True:
        client, _ = server.accept()
        client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)  # A small one stalls on TCP window probes, unlike a serial line.
        client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            serve(client)
        except (ConnectionError, OSError):
            pass


def serve(client):
    state = dict(baud=921600, frames=0, free=time.perf_counter(), sizes=[], rotation=1)
    slots, jobs, began = threading.Semaphore(4), queue.Queue(), time.perf_counter()

    lock = threading.Lock()

    def reply(status, seq, data=b""):
        if SHARED_LOCK:
            with lock:
                pass
        client.sendall(struct.pack("<BcBB", 0xA7, status, seq, len(data)) + data)

    def draw():
        while (job := jobs.get()) is not None:
            kind, seq, data = job
            if kind == b"H":
                reply(b"I", seq, struct.pack("<4sBBBBHI16s", b"MAG3", 1, 1, state["rotation"], 3, 12288, 3010560, bytes(16)))
            elif kind == b"?":
                reply(b"I", seq, struct.pack("<7IB", int((time.perf_counter() - began) * 1000), state["frames"], 20000, int(DRAW * 1e6), 0, 170000, 0, 0))
            elif kind == b"J":
                Image.open(io.BytesIO(data)).verify()
                time.sleep(DRAW)
                state["frames"] += 1
                state["sizes"].append(len(data))
                reply(b"K", seq)
            elif kind == b"N":
                reply(b"K", seq)
                state["baud"] = struct.unpack("<I", data)[0]
            elif kind == b"R" and not any(data[:8]):
                reply(b"E", seq)
            else:
                time.sleep(0.002)
                reply(b"K", seq)
            slots.release()

    threading.Thread(target=draw, daemon=True).start()

    def take(size):
        data = b""
        while len(data) < size:
            part = client.recv(min(1024, size - len(data)))
            if not part:
                raise ConnectionError
            data += part
            now = time.perf_counter()
            state["free"] = max(state["free"], now - 0.002) + len(part) * 10 / (state["baud"] * LINE)
            if state["free"] > now:
                time.sleep(state["free"] - now)
        return data

    while True:
        with lock:
            ready = select.select([client], [], [], 0.06)[0]
        if not ready:
            continue
        if take(1) != b"\xa7" or take(1) != b"\x5a":
            continue
        slots.acquire()
        head = take(4)
        kind, seq, size = struct.unpack("<cBH", head)
        data = take(size)
        assert zlib.crc32(head + data) == struct.unpack("<I", take(4))[0]
        if kind == b"J" and random.random() < LOSS:
            slots.release()
            continue
        jobs.put((kind, seq, data))
        if len(state["sizes"]) >= 90:
            print("bytes por quadro", sum(state["sizes"]) // len(state["sizes"]), flush=True)
            state["sizes"] = []


main(int(sys.argv[1]))
