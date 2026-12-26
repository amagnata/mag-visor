"""Finds, downloads and starts new versions published on GitHub."""
import hashlib
import json
import re
import sys
import threading
import urllib.error
import urllib.request

from . import VERSION
from .settings import FOLDER

REPOSITORY = "amagnata/mag-visor"
LATEST = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
FILES = f"https://github.com/{REPOSITORY}/releases/download/"
INSTALLER = "MAG-Instalador.exe"
LARGEST = 400 * 1024 * 1024
FIRST_CHECK, EVERY = 60, 12 * 3600


class UpdateError(Exception):
    pass


def number(text):
    """(2, 0, 3) for "v2.0.3", or None when it is not a plain version."""
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text.strip())
    return tuple(map(int, found.groups())) if found else None


def digest(path):
    with open(path, "rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def newer(document, current=VERSION):
    """What to download from the description of the latest release, or None when this version is up to date."""
    version = number(str(document.get("tag_name", "")))
    if document.get("draft") or document.get("prerelease") or not version or version <= number(current):
        return None
    for asset in document.get("assets", ()):
        if asset.get("name") != INSTALLER:
            continue
        expected = re.fullmatch(r"sha256:([0-9a-f]{64})", str(asset.get("digest") or ""))
        url, size = str(asset.get("browser_download_url")), asset.get("size")
        if not expected or not url.startswith(FILES) or not isinstance(size, int) or not 0 < size <= LARGEST:
            raise UpdateError("a publicação não traz os dados para conferir o instalador")
        return dict(version=".".join(map(str, version)), url=url, size=size, sha256=expected[1],
                    notes=str(document.get("body") or "")[:3000])
    raise UpdateError("a publicação está sem o instalador")


class Updater(threading.Thread):
    """Checks in the background. The person decides when to install."""

    def __init__(self, settings, ready=lambda found: None):
        super().__init__(daemon=True, name="atualizacao")
        self.settings, self.ready = settings, ready
        self.status = f"Versão {VERSION}."
        self.found = self.file = None
        self._wake = threading.Event()
        self._asked = False

    def check_now(self):
        self._asked = True
        self._wake.set()

    def run(self):
        wait = FIRST_CHECK
        while True:
            self._wake.wait(wait)
            self._wake.clear()
            asked, self._asked = self._asked, False
            wait = EVERY
            if asked or self.settings["auto_update"]:
                self.look()

    def look(self):
        self.status = "Procurando versão nova..."
        try:
            request = urllib.request.Request(LATEST, headers={"Accept": "application/vnd.github+json", "User-Agent": "MAG"})
            with urllib.request.urlopen(request, timeout=20) as reply:
                found = newer(json.loads(reply.read(4_000_000)))
            if not found:
                self.found = self.file = None
                self.status = f"Você já tem a versão mais nova ({VERSION})."
                return
            known = self.found and self.found["sha256"] == found["sha256"] and self.file
            self.found = found
            self.file = self._download(found)
            self.status = f"A versão {found['version']} está pronta para instalar."
            if not known:
                self.ready(found)
        except urllib.error.HTTPError as error:
            self.status = "Ainda não há versão publicada no GitHub." if error.code == 404 else f"O GitHub respondeu com erro {error.code}."
        except (OSError, ValueError, UpdateError) as error:
            self.status = f"Não consegui atualizar: {error}."

    def _download(self, found):
        folder = FOLDER / "atualizacao"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"MAG-Instalador-{found['version']}.exe"
        for old in folder.glob("MAG-Instalador-*"):
            if old != target:
                old.unlink(missing_ok=True)
        if target.is_file() and digest(target) == found["sha256"]:
            return target
        partial, received = target.with_suffix(".parte"), 0
        with urllib.request.urlopen(urllib.request.Request(found["url"], headers={"User-Agent": "MAG"}), timeout=30) as reply, \
                open(partial, "wb") as output:
            while block := reply.read(1 << 18):
                received += len(block)
                if received > found["size"]:
                    break
                output.write(block)
                self.status = f"Baixando a versão {found['version']}: {received * 100 // found['size']} %"
        if received != found["size"] or digest(partial) != found["sha256"]:
            partial.unlink(missing_ok=True)
            raise UpdateError("o arquivo baixado não confere com o publicado e foi descartado")
        partial.replace(target)
        return target

    def install(self):
        """Starts the downloaded installer. Windows asks for permission; the installer closes and reopens MAG."""
        if not self.file or not self.file.is_file() or digest(self.file) != self.found["sha256"]:
            self.file = None
            raise UpdateError("o instalador baixado mudou ou sumiu. Procure a atualização de novo")
        if sys.platform != "win32":
            raise UpdateError("a instalação só funciona no Windows")
        import ctypes
        result = ctypes.windll.shell32.ShellExecuteW(None, "runas", str(self.file), "/S", None, 1)
        if result <= 32:
            raise UpdateError("o Windows não abriu o instalador ou a permissão foi negada")
