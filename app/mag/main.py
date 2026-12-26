"""Starts the program."""
import faulthandler
import logging
import logging.handlers
import sys
import threading

from PySide6.QtCore import Qt
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from . import VERSION, system
from .engine import Engine
from .settings import FOLDER, Settings
from .ui import ROOT, STYLE, Window

CHANNEL = "MAG-janela-2"


def start_log():
    FOLDER.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(FOLDER / "mag.log", maxBytes=500_000, backupCount=1, encoding="utf-8")
    logging.basicConfig(handlers=[handler], level=logging.INFO, format="%(asctime)s %(message)s")
    logging.info("MAG %s", VERSION)
    sys.excepthook = lambda *error: logging.error("Erro", exc_info=error)
    threading.excepthook = lambda e: logging.error("Erro em %s", e.thread.name if e.thread else "?", exc_info=(e.exc_type, e.exc_value, e.exc_traceback))
    faulthandler.enable(open(FOLDER / "falha.log", "w"))


def main():
    if "--autoteste" in sys.argv[:-1]:
        from .selftest import run
        return run(sys.argv[sys.argv.index("--autoteste") + 1])
    if "--testar-placa" in sys.argv[:-1]:
        from .diagnosis import measure
        return measure(sys.argv[sys.argv.index("--testar-placa") + 1])
    app = QApplication(sys.argv)
    app.setApplicationName("MAG")
    app.setQuitOnLastWindowClosed(False)
    background = "--segundo-plano" in sys.argv
    other = QLocalSocket()
    other.connectToServer(CHANNEL)
    if other.waitForConnected(400):
        other.write(b"sair" if "--sair" in sys.argv else b"nada" if background else b"abrir")
        other.waitForBytesWritten(1000)
        other.disconnectFromServer()
        return 0
    if "--sair" in sys.argv:
        return 0
    start_log()
    QLocalServer.removeServer(CHANNEL)
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    server.listen(CHANNEL)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    settings = Settings()
    # The installed copy also takes the place of a loose one that started with Windows.
    if settings["first_run"] or system.installed():
        system.set_startup(settings["start_with_windows"])
    engine = Engine(settings, ROOT / "sensores" / "MagSensores.exe")
    engine.begin()
    window = Window(engine)

    def called():
        link = server.nextPendingConnection()
        link.waitForReadyRead(1000)
        order = bytes(link.readAll())
        if order == b"sair":
            window.leave()
        elif order == b"abrir":
            window.open_window()

    server.newConnection.connect(called)
    if not background:
        window.show()
    code = app.exec()
    engine.stop()
    return code
