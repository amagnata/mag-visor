"""Installs the firmware on the board, with a backup of what was there."""
import contextlib
import datetime as dt
import hashlib
import io
from pathlib import Path
import re

from .settings import FOLDER

FIRMWARE = Path(__file__).resolve().parent.parent / "firmware"
BACKUPS = FOLDER / "Backups"
BAUD = 460800
FLASH_SIZE = 4 * 1024 * 1024
# Program area of the previous MAG firmware, which tells the display controller apart.
OLD_PROGRAMS = {
    "ili9341": (356592, "ed4fc6629dd37e20d915d04c4d04a79c7721880e85254af185bae1792c5959a8"),
    "st7789": (356480, "d87624feba09e73739d2506ba0acdc5afc1f9719496448be729c7a8ac0375f49"),
}


class _Report(io.TextIOBase):
    def __init__(self, step, progress):
        self.step, self.progress = step, progress

    def write(self, text):
        found = re.findall(r"\((\d+) ?%\)", text)
        if found:
            self.progress(self.step, int(found[-1]))
        return len(text)

    def isatty(self):
        return False


def controller_in(backup):
    data = Path(backup).read_bytes()
    for name, (end, digest) in OLD_PROGRAMS.items():
        if hashlib.sha256(data[0x10000:end]).hexdigest() == digest:
            return name
    for name in OLD_PROGRAMS:
        image = (FIRMWARE / f"mag-{name}.bin").read_bytes()
        if data[0x10000:len(image)] == image[0x10000:]:
            return name
    return None


def _connect(port, ask_boot):
    from esptool.targets.esp32 import ESP32ROM
    from esptool.util import FatalError
    loader = ESP32ROM(port, 115200)
    try:
        for mode in ("default_reset", "no_reset"):
            try:
                loader.connect(mode, attempts=3, warnings=False)
                return loader
            except FatalError:
                continue
        if not ask_boot():
            raise OSError("Gravação cancelada.")
        loader.connect("no_reset", attempts=5, warnings=False)
        return loader
    except BaseException:
        loader._port.close()
        raise


def install(port, controller, progress, ask_boot, image=None):
    """Backs up the board and writes the firmware. Returns (backup, controller used).

    `controller` None means automatic. `image` restores a full backup instead.
    """
    import esptool
    from esptool.util import FatalError
    BACKUPS.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"\W+", "", port)
    backup = BACKUPS / f"{name}-{dt.datetime.now():%Y%m%d-%H%M%S}.bin"
    base = ["--chip", "esp32", "--port", port, "--before", "no_reset", "--baud", str(BAUD)]
    progress("Conectando à placa", 0)
    loader = None
    try:
        with contextlib.redirect_stdout(_Report("Conectando à placa", progress)) as report, \
                contextlib.redirect_stderr(io.StringIO()):
            loader = _connect(port, ask_boot)
            if image is None:
                report.step = "Fazendo backup"
                progress(report.step, 0)
                esptool.main(base + ["--after", "no_reset", "read_flash", "0", str(FLASH_SIZE), str(backup)], esp=loader)
                if backup.stat().st_size != FLASH_SIZE:
                    raise OSError("O backup ficou incompleto e nada foi gravado.")
                controller = controller or controller_in(backup) or "ili9341"
                # The stub leaves at its own speed, so the ROM loader is contacted again.
                loader._port.baudrate = 115200
                loader.connect("no_reset", attempts=5, warnings=False)
            report.step = "Gravando"
            progress(report.step, 0)
            source = Path(image) if image else FIRMWARE / f"mag-{controller}.bin"
            esptool.main(base + ["--after", "hard_reset", "write_flash", "--flash_size", "keep", "0x0", str(source)], esp=loader)
    except FatalError as error:
        raise OSError(f"A placa não entrou no modo de gravação: {error}") from error
    except SystemExit as error:
        raise OSError(f"O gravador parou: {error}") from error
    finally:
        if loader is not None:
            loader._port.close()
    progress("Concluído", 100)
    return (None if image else backup), controller
