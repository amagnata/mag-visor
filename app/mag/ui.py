"""The program window and the tray icon."""
import copy
from pathlib import Path
import threading
import time

from PIL import Image
from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QTime, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QGridLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
    QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSlider, QSpinBox, QStackedWidget, QSystemTrayIcon, QTableWidget,
    QTableWidgetItem, QTextBrowser, QTimeEdit, QVBoxLayout, QWidget)

from . import VERSION, flasher, system
from .diagnosis import color_bars, report
from .link import LATEST_FIRMWARE, candidate_ports
from .media import make_clip
from .presets import ready
from .render import BACKGROUNDS, FITS, FONTS, KINDS, STYLES, ZOOMS, Renderer, adapted, item, layout
from .sensors import CATALOG, describe
from .settings import FOLDER, export_layout, import_layout
from .update import UpdateError, Updater

ROOT = Path(__file__).resolve().parent.parent
VIDEO_FILES = "Vídeos e GIFs (*.mp4 *.mkv *.avi *.mov *.webm *.wmv *.m4v *.mpg *.mpeg *.flv *.gif *.webp *.apng)"
IMAGE_FILES = "Imagens (*.png *.jpg *.jpeg *.bmp *.webp *.gif)"
STYLE = """
* { font-family: 'Segoe UI', 'Inter'; font-size: 13px; color: #e8edf8; }
QMainWindow, QDialog, QStackedWidget, QScrollArea, #page { background: #0f1420; border: none; }
#side { background: #0a0e17; }
#side QPushButton { background: transparent; text-align: left; padding: 11px 16px; border-radius: 8px; border: none; color: #a9b4ca; }
#side QPushButton:hover { background: #161d2d; }
#side QPushButton:checked { background: #1c2740; color: #ffffff; font-weight: 600; }
#title { font-size: 21px; font-weight: 700; } #hint { color: #93a0b9; }
#brand { font-size: 24px; font-weight: 800; color: #35d6ff; padding: 8px 14px; }
QGroupBox { background: #161d2d; border-radius: 10px; margin-top: 24px; padding: 12px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 4px; top: 2px; color: #b9c5dc; }
QPushButton { background: #24304a; border: 1px solid #33415f; border-radius: 7px; padding: 7px 13px; }
QPushButton:hover { background: #2d3c5c; } QPushButton:disabled { color: #67738a; background: #1a2234; }
QPushButton:focus, QComboBox:focus, QLineEdit:focus, QSpinBox:focus { border: 1px solid #35d6ff; }
QPushButton:checked { background: #0f7fa3; border-color: #35d6ff; }
QPushButton#main { background: #0f7fa3; border-color: #1da5cf; font-weight: 600; } QPushButton#main:hover { background: #1492ba; }
QLineEdit, QComboBox, QSpinBox, QTimeEdit { background: #0d1220; border: 1px solid #2c3852; border-radius: 6px; padding: 5px 7px; min-height: 18px; }
QComboBox QAbstractItemView { background: #161d2d; selection-background-color: #24557a; }
QListWidget, QTableWidget, QTextBrowser { background: #0d1220; border: 1px solid #222c42; border-radius: 8px; }
QListWidget::item { padding: 4px; border-radius: 6px; } QListWidget::item:selected { background: #1f4a68; }
QHeaderView::section { background: #161d2d; border: none; padding: 6px; } QMenu { background: #161d2d; border: 1px solid #33415f; padding: 4px; }
QMenu::item { padding: 6px 22px; } QMenu::item:selected { background: #24557a; }
QProgressBar { background: #0d1220; border: 1px solid #2c3852; border-radius: 6px; text-align: center; height: 18px; } QProgressBar::chunk { background: #0f7fa3; border-radius: 5px; }
QSlider::groove:horizontal { height: 5px; background: #2c3852; border-radius: 2px; } QSlider::sub-page:horizontal { background: #1da5cf; border-radius: 2px; }
QSlider::handle:horizontal { background: #e8edf8; width: 16px; margin: -6px 0; border-radius: 8px; }
QScrollBar:vertical { background: transparent; width: 10px; } QScrollBar::handle:vertical { background: #2c3852; border-radius: 5px; min-height: 30px; }
QScrollBar:horizontal { background: transparent; height: 10px; } QScrollBar::handle:horizontal { background: #2c3852; border-radius: 5px; min-width: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; } QToolTip { background: #24304a; border: 1px solid #33415f; }
QCheckBox::indicator, QListWidget::indicator { width: 17px; height: 17px; border: 1px solid #4a5a7d; border-radius: 4px; background: #0d1220; }
QCheckBox::indicator:checked, QListWidget::indicator:checked { background: #0f7fa3; border-color: #35d6ff; image: url(CHECK); }
""".replace("CHECK", (ROOT / "check.png").as_posix())


def pixmap(image, width=None):
    image = image.convert("RGB")
    data = image.tobytes()
    picture = QPixmap.fromImage(QImage(data, image.width, image.height, image.width * 3, QImage.Format_RGB888))
    return picture.scaledToWidth(width, Qt.SmoothTransformation) if width else picture


def button(text, action, main=False, tip=""):
    made = QPushButton(text)
    made.clicked.connect(lambda *_: action())
    made.setToolTip(tip)
    if main:
        made.setObjectName("main")
    return made


def row(*parts, stretch=True):
    line = QHBoxLayout()
    line.setSpacing(8)
    for part in parts:
        line.addWidget(part) if isinstance(part, QWidget) else line.addLayout(part)
    if stretch:
        line.addStretch()
    return line


def label(text, kind="", wrap=True):
    made = QLabel(text)
    made.setObjectName(kind)
    made.setWordWrap(wrap)
    return made


def choice(options, value, changed):
    """Combo box over {value: text}."""
    box = QComboBox()
    for key, text in options.items():
        box.addItem(text, key)
    box.setCurrentIndex(max(0, box.findData(value)))
    box.currentIndexChanged.connect(lambda *_: changed(box.currentData()))
    return box


def number(low, high, value, changed, suffix=""):
    box = QSpinBox()
    box.setRange(low, high)
    box.setValue(value)
    box.setSuffix(suffix)
    box.valueChanged.connect(changed)
    return box


def group(title, *parts):
    box = QGroupBox(title)
    column = QVBoxLayout(box)
    column.setSpacing(9)
    for part in parts:
        column.addWidget(part) if isinstance(part, QWidget) else column.addLayout(part)
    return box


class Bridge(QObject):
    """Brings results of worker threads to the window's thread."""
    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(lambda action: action())


class Preview(QLabel):
    def __init__(self, engine, width=400):
        super().__init__()
        self.engine, self.wide, self.last = engine, width, None
        self.setAlignment(Qt.AlignCenter)
        self.setFixedSize(width + 24, width * 3 // 4 + 24)
        self.setStyleSheet("background:#05070c; border-radius:14px;")

    def refresh(self):
        image = self.engine.image
        if image is None or image is self.last:
            return
        self.last = image
        height = self.height() - 24
        self.setPixmap(pixmap(image).scaled(self.wide, height, Qt.KeepAspectRatio, Qt.SmoothTransformation))


class Canvas(QWidget):
    """Shows the layout enlarged; elements are dragged and resized with the mouse or the arrow keys."""
    picked = Signal(int)
    changed = Signal()
    SCALE = 1.6

    def __init__(self, editor):
        super().__init__()
        self.editor, self.image, self.grab, self.mode = editor, None, None, ""
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedSize(int(320 * self.SCALE), int(320 * self.SCALE))
        self.setMouseTracking(True)

    def origin(self):
        source = self.editor.layout
        return (self.width() - source["w"] * self.SCALE) / 2, 0

    def paintEvent(self, event):
        pen = QPainter(self)
        pen.setRenderHint(QPainter.SmoothPixmapTransform)
        source = self.editor.layout
        x, y = self.origin()
        if self.image:
            pen.drawPixmap(QRectF(x, y, source["w"] * self.SCALE, source["h"] * self.SCALE), pixmap(self.image),
                           QRectF(0, 0, self.image.width, self.image.height))
        chosen = self.editor.current()
        if chosen:
            box = QRectF(x + chosen["x"] * self.SCALE, y + chosen["y"] * self.SCALE, chosen["w"] * self.SCALE, chosen["h"] * self.SCALE)
            pen.setPen(QPen(QColor("#ffffff"), 1.5, Qt.DashLine))
            pen.drawRect(box)
            pen.fillRect(QRectF(box.right() - 6, box.bottom() - 6, 12, 12), QColor("#35d6ff"))

    def spot(self, event):
        x, y = self.origin()
        return QPointF((event.position().x() - x) / self.SCALE, (event.position().y() - y) / self.SCALE)

    def mousePressEvent(self, event):
        at, chosen = self.spot(event), self.editor.current()
        reach = 7
        if chosen and abs(at.x() - chosen["x"] - chosen["w"]) < reach and abs(at.y() - chosen["y"] - chosen["h"]) < reach:
            self.mode, self.grab = "size", (at.x() - chosen["w"], at.y() - chosen["h"])
            return
        for index in reversed(range(len(self.editor.layout["items"]))):
            it = self.editor.layout["items"][index]
            if it["x"] <= at.x() < it["x"] + it["w"] and it["y"] <= at.y() < it["y"] + it["h"]:
                self.picked.emit(index)
                self.mode, self.grab = "move", (at.x() - it["x"], at.y() - it["y"])
                return
        self.picked.emit(-1)
        self.grab = None

    def mouseMoveEvent(self, event):
        chosen = self.editor.current()
        if self.grab is None or not chosen or not event.buttons():
            return
        at = self.spot(event)
        w, h = self.editor.layout["w"], self.editor.layout["h"]
        a, b = round(at.x() - self.grab[0]), round(at.y() - self.grab[1])
        if not event.modifiers() & Qt.AltModifier:
            a, b = round(a / 2) * 2, round(b / 2) * 2
        if self.mode == "move":
            chosen["x"], chosen["y"] = max(0, min(w - chosen["w"], a)), max(0, min(h - chosen["h"], b))
        else:
            chosen["w"], chosen["h"] = max(8, min(w - chosen["x"], a)), max(8, min(h - chosen["y"], b))
        self.changed.emit()

    def mouseReleaseEvent(self, event):
        self.grab = None

    def keyPressEvent(self, event):
        moves = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}
        chosen = self.editor.current()
        if chosen and event.key() in moves:
            dx, dy = moves[event.key()]
            chosen["x"] = max(0, min(self.editor.layout["w"] - chosen["w"], chosen["x"] + dx))
            chosen["y"] = max(0, min(self.editor.layout["h"] - chosen["h"], chosen["y"] + dy))
            self.changed.emit()
        elif chosen and event.key() == Qt.Key_Delete:
            self.editor.remove()
        else:
            super().keyPressEvent(event)


class Page(QWidget):
    def __init__(self, window, title, hint=""):
        super().__init__()
        self.setObjectName("page")
        self.window_, self.engine, self.settings = window, window.engine, window.settings
        self.switches = {}
        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(24, 18, 24, 18)
        self.column.setSpacing(10)
        self.column.addWidget(label(title, "title"))
        if hint:
            self.column.addWidget(label(hint, "hint"))

    def add(self, part):
        self.column.addWidget(part) if isinstance(part, QWidget) else self.column.addLayout(part)
        return part

    def keep(self, key):
        """A handler that stores one setting and applies it."""
        def store(value):
            self.settings[key] = value
            self.engine.refresh()
            self.window_.save_soon()
        return store

    def check(self, key, text, after=None):
        box = QCheckBox(text)
        box.setChecked(self.settings[key])
        store = self.keep(key)
        box.toggled.connect(lambda value: (store(value), after and after(value)))
        self.switches[key] = box
        return box

    def shown(self):
        pass

    def tick(self):
        pass


class LayoutsPage(Page):
    def __init__(self, window):
        super().__init__(window, "Layouts", "Clique num layout para usar no visor. Marque a caixa para ele entrar no carrossel.")
        self.preview = Preview(self.engine, 360)
        self.facts = label("", "hint")
        self.facts.setMinimumHeight(74)
        bright = QSlider(Qt.Horizontal)
        bright.setRange(5, 100)
        bright.setValue(self.settings["brightness"])
        bright.setAccessibleName("Brilho")
        bright.valueChanged.connect(self.keep("brightness"))
        self.turns = {}
        turn = QHBoxLayout()
        for angle, value in ((0, 1), (90, 2), (180, 3), (270, 0)):
            made = button(f"{angle}°", lambda value=value: self.rotate(value))
            made.setCheckable(True)
            self.turns[value] = made
            turn.addWidget(made)
        right = QVBoxLayout()
        right.addWidget(self.facts)
        right.addWidget(label("Girar a tela"))
        right.addLayout(turn)
        right.addWidget(label("Brilho"))
        right.addWidget(bright)
        right.addLayout(row(self.check("carousel", "Trocar de layout sozinho (carrossel)")))
        right.addStretch()
        self.add(row(self.preview, right, stretch=False))
        self.grid = QListWidget()
        self.grid.setViewMode(QListWidget.IconMode)
        self.grid.setResizeMode(QListWidget.Adjust)
        self.grid.setMovement(QListWidget.Static)
        self.grid.setIconSize(QSize(160, 120))
        self.grid.setGridSize(QSize(184, 158))
        self.grid.setWordWrap(True)
        self.grid.itemClicked.connect(self.use)
        self.grid.itemChanged.connect(self.marked)
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self.menu)
        self.add(self.grid)
        self.add(row(button("Editar", self.edit, True), button("Novo", self.create), button("Duplicar", self.duplicate),
                     button("Renomear", self.rename), button("Excluir", self.delete), button("Importar", self.bring),
                     button("Exportar", self.export), button("Restaurar os prontos", self.restore)))
        self.filling = False
        self.rotate(self.settings["rotation"], False)
        self.fill()

    def rotate(self, value, store=True):
        for key, made in self.turns.items():
            made.setChecked(key == value)
        if store:
            self.keep("rotation")(value)

    def fill(self):
        self.filling = True
        self.grid.clear()
        for name, source in self.settings.layouts.items():
            entry = QListWidgetItem(QIcon(self.thumbnail(source)), name)
            entry.setFlags(entry.flags() | Qt.ItemIsUserCheckable)
            entry.setCheckState(Qt.Checked if name in self.settings["carousel_names"] else Qt.Unchecked)
            self.grid.addItem(entry)
            if name == self.settings["active"]:
                self.grid.setCurrentItem(entry)
        self.filling = False

    def thumbnail(self, source):
        still = copy.deepcopy(source)
        first = still["bg"]["paths"][:1]
        moving = still["bg"]["type"] == "video" and first
        if still["bg"]["type"] == "video":
            still["bg"]["type"] = "color"
        elif still["bg"]["type"] == "screen":
            still["bg"].update(type="gradient", color="#10243c", color2="#2a5f7a")
            still["items"].append(item("text", 40, 100, 240, 40, text="Seu monitor aqui"))
        still["items"] = [it for it in still["items"] if it["kind"] != "video"]
        painter = Renderer(still, self.engine.context)
        image = painter.render(0)
        if moving:
            frame = self.window_.first_frame(first[0], (still["w"], still["h"]), still["bg"]["fit"])
            if frame:
                layers = Image.new("RGB", image.size)
                layers.paste(frame, ((image.width - frame.width) // 2, (image.height - frame.height) // 2))
                for _, tile, at in painter.held[1]:
                    layers.paste(tile, at, tile if tile.mode == "RGBA" else None)
                image = layers
        base = Image.new("RGB", (320, 240), "#0a0e17")
        image.thumbnail((320, 240))
        base.paste(image, ((320 - image.width) // 2, 0))
        return pixmap(base)

    def name(self):
        entry = self.grid.currentItem()
        return entry.text() if entry else self.settings["active"]

    def use(self, entry):
        self.keep("active")(entry.text())
        if self.settings["carousel"]:
            self.window_.notice("O carrossel está ligado, então os layouts marcados continuam trocando.")

    def marked(self, entry):
        if self.filling:
            return
        names = [self.grid.item(i).text() for i in range(self.grid.count()) if self.grid.item(i).checkState() == Qt.Checked]
        self.keep("carousel_names")(names)

    def menu(self, at):
        if not self.grid.itemAt(at):
            return
        self.grid.setCurrentItem(self.grid.itemAt(at))
        menu = QMenu(self)
        for text, action in (("Editar", self.edit), ("Duplicar", self.duplicate), ("Renomear", self.rename),
                             ("Exportar", self.export), ("Excluir", self.delete)):
            menu.addAction(text, action)
        menu.exec(self.grid.viewport().mapToGlobal(at))

    def store(self, name, source):
        self.settings.layouts[name] = source
        self.settings["active"] = name
        self.engine.refresh()
        self.window_.save_soon()
        self.fill()

    def edit(self):
        self.window_.open_editor(self.name())

    def create(self):
        name, ok = QInputDialog.getText(self, "Novo layout", "Nome do layout")
        if ok:
            w, h = (240, 320) if self.engine.portrait() else (320, 240)
            self.store(self.settings.new_name(name), layout(w=w, h=h))
            self.edit()

    def duplicate(self):
        name = self.name()
        self.store(self.settings.new_name(name), copy.deepcopy(self.settings.layouts[name]))

    def rename(self):
        old = self.name()
        name, ok = QInputDialog.getText(self, "Renomear", "Novo nome", text=old)
        if not ok or not name.strip() or name.strip() == old:
            return
        name = self.settings.new_name(name)
        self.settings.layouts = {name if k == old else k: v for k, v in self.settings.layouts.items()}
        for key in ("active", "game_layout", "music_layout"):
            if self.settings[key] == old:
                self.settings[key] = name
        self.settings["carousel_names"] = [name if n == old else n for n in self.settings["carousel_names"]]
        self.engine.refresh()
        self.window_.save_soon()
        self.fill()

    def delete(self):
        name = self.name()
        if len(self.settings.layouts) < 2 or QMessageBox.question(self, "Excluir", f"Excluir o layout {name}?") != QMessageBox.Yes:
            return
        del self.settings.layouts[name]
        if self.settings["active"] == name:
            self.settings["active"] = next(iter(self.settings.layouts))
        self.engine.refresh()
        self.window_.save_soon()
        self.fill()

    def restore(self):
        for name, source in ready().items():
            self.settings.layouts.setdefault(name, source)
        self.window_.save_soon()
        self.fill()
        self.window_.notice("Os layouts prontos que faltavam voltaram para a lista.")

    def bring(self):
        path, _ = QFileDialog.getOpenFileName(self, "Importar layout", "", "Layout do MAG (*.maglayout)")
        if path:
            try:
                name, source = import_layout(path)
            except Exception as error:  # The file comes from outside and may fail in many ways.
                QMessageBox.warning(self, "Importar", f"Não consegui importar: {error}")
                return
            self.store(self.settings.new_name(name), source)

    def export(self):
        name = self.name()
        path, _ = QFileDialog.getSaveFileName(self, "Exportar layout", f"{name}.maglayout", "Layout do MAG (*.maglayout)")
        if path:
            try:
                export_layout(name, self.settings.layouts[name], path)
            except OSError as error:
                QMessageBox.warning(self, "Exportar", f"Não consegui exportar: {error}")

    def shown(self):
        self.fill()

    def tick(self):
        self.preview.refresh()
        link = self.engine.link
        lines = [link.status, f"No visor: {self.engine.showing}" + (f" ({self.engine.reason})" if self.engine.reason else "")]
        if link.state == "connected":
            lines.append(f"Quadros por segundo medidos pela placa: {link.real_fps:.0f}" if link.real_fps > 0.5
                         else "Imagem parada: só as mudanças são enviadas")
        if self.engine.problem:
            lines.append(self.engine.problem)
        self.facts.setText("\n".join(lines))


class EditorPage(Page):
    FIELDS = ("x", "y", "w", "h", "size", "radius", "opacity", "speed", "warn")

    def __init__(self, window):
        super().__init__(window, "Editor", "Arraste os elementos na tela. O quadrado azul muda o tamanho e as setas movem um ponto.")
        self.name, self.layout, self.index = "", layout(), -1
        self.renderer = None
        self.loading = False
        self.canvas = Canvas(self)
        self.canvas.picked.connect(self.pick)
        self.canvas.changed.connect(self.dragged)
        self.names = QComboBox()
        self.names.textActivated.connect(self.open)
        self.column.insertLayout(2, row(label("Layout", wrap=False), self.names, button("Pronto", window.close_editor, True)))
        side = QVBoxLayout()
        self.kind = choice(KINDS, "metric", lambda value: None)
        side.addLayout(row(self.kind, button("Adicionar", self.insert, True)))
        self.list = QListWidget()
        self.list.setMaximumHeight(120)
        self.list.currentRowChanged.connect(lambda i: None if self.loading else self.pick(i))
        side.addWidget(self.list)
        side.addLayout(row(button("Excluir", self.remove), button("Copiar", self.copy), button("Trás", lambda: self.reorder(-1), tip="Passar para trás"),
                           button("Frente", lambda: self.reorder(1), tip="Passar para a frente")))
        self.form_box = QWidget()
        self.form = QFormLayout(self.form_box)
        self.form.setContentsMargins(4, 4, 10, 4)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.form_box)
        self.form_box.setObjectName("page")
        side.addWidget(scroll, 1)
        panel = QWidget()
        panel.setLayout(side)
        panel.setMinimumWidth(300)
        side.setContentsMargins(0, 0, 0, 0)
        body = QHBoxLayout()
        body.addWidget(self.canvas, 0, Qt.AlignTop)
        body.addWidget(panel, 1)
        self.column.addLayout(body, 1)

    def open(self, name):
        self.name, self.layout, self.index = name, self.settings.layouts[name], -1
        self.names.clear()
        self.names.addItems(list(self.settings.layouts))
        self.names.setCurrentText(name)
        self.engine.held_layout = name
        self.engine.refresh()
        self.close_renderer()
        self.renderer = Renderer(self.layout, self.engine.context)
        self.fill()

    def close_renderer(self):
        if self.renderer:
            self.renderer.close()
            self.renderer = None

    def current(self):
        return self.layout["items"][self.index] if 0 <= self.index < len(self.layout["items"]) else None

    def fill(self):
        self.loading = True
        self.list.clear()
        for it in self.layout["items"]:
            text = KINDS[it["kind"]]
            if it["kind"] == "metric":
                text = describe(it["sensor"])[0]
            elif it["kind"] == "text":
                text = f"Texto: {it['text']}"
            self.list.addItem(text)
        self.list.setCurrentRow(self.index)
        self.loading = False
        self.show_form()

    def pick(self, index):
        self.index = index
        self.loading = True
        self.list.setCurrentRow(index)
        self.loading = False
        self.show_form()

    def applied(self):
        self.engine.refresh()
        self.window_.save_soon()

    def dragged(self):
        self.loading = True
        for key in ("x", "y", "w", "h"):
            self.spins[key].setValue(self.current()[key])
        self.loading = False
        self.applied()

    def insert(self):
        kind = self.kind.currentData()
        w, h = {"metric": (110, 64), "clock": (140, 48), "analog": (120, 120), "video": (160, 120), "image": (120, 120),
                "spectrum": (200, 70), "music": (200, 56), "cover": (90, 90), "weather": (180, 96)}.get(kind, (140, 32))
        new = item(kind, (self.layout["w"] - w) // 2, (self.layout["h"] - h) // 2, w, h)
        if kind in ("metric", "weather", "box"):
            new["bg"] = "#141d33"
        if kind == "metric":
            new["label"] = "CPU"
        self.layout["items"].append(new)
        self.index = len(self.layout["items"]) - 1
        self.fill()
        self.applied()
        if kind in ("video", "image"):
            self.choose_file()

    def remove(self):
        if self.current():
            del self.layout["items"][self.index]
            self.index = -1
            self.fill()
            self.applied()

    def copy(self):
        if self.current():
            new = copy.deepcopy(self.current())
            new["x"] = min(self.layout["w"] - new["w"], new["x"] + 8)
            new["y"] = min(self.layout["h"] - new["h"], new["y"] + 8)
            self.layout["items"].append(new)
            self.index = len(self.layout["items"]) - 1
            self.fill()
            self.applied()

    def reorder(self, step):
        items, target = self.layout["items"], self.index + step
        if self.current() and 0 <= target < len(items):
            items[self.index], items[target] = items[target], items[self.index]
            self.index = target
            self.fill()
            self.applied()

    def change(self, holder, key, rebuild=False):
        def store(value):
            if self.loading:
                return
            holder[key] = value
            self.applied()
            if rebuild:
                QTimer.singleShot(0, self.fill)
        return store

    def color_button(self, holder, key, clearable=False):
        made = QPushButton(holder[key] or "Sem cor")
        made.setAccessibleName(key)

        def paint():
            value = holder[key]
            made.setText(value or "Sem cor")
            light = QColor(value).lightness() > 128 if value else False
            made.setStyleSheet(f"background:{value}; color:{'#000' if light else '#fff'};" if value else "")

        def ask():
            chosen = QColorDialog.getColor(QColor(holder[key] or "#141d33"), self, "Escolha a cor")
            if chosen.isValid():
                holder[key] = chosen.name()
                paint()
                self.applied()

        def clear():
            holder[key] = ""
            paint()
            self.applied()

        made.clicked.connect(ask)
        paint()
        return row(made, button("Tirar", clear)) if clearable else made

    def show_form(self):
        while self.form.rowCount():
            self.form.removeRow(0)
        self.spins = {}
        it = self.current()
        if it is None:
            self.background_form()
            return
        add, w, h = self.form.addRow, self.layout["w"], self.layout["h"]
        kind = it["kind"]

        def spin(key, low, high, suffix="", special=""):
            box = number(low, high, it[key], self.change(it, key), suffix)
            if special:
                box.setSpecialValueText(special)
            self.spins[key] = box
            return box

        if kind == "metric":
            options = {key: value[0] for key, value in CATALOG.items()}
            for s in self.engine.sensors.raw:
                options[s["id"]] = f"{s['hardware']}: {s['name']} ({s['type']})"
            options.setdefault(it["sensor"], it["sensor"])
            add("Sensor", choice(options, it["sensor"], self.change(it, "sensor", True)))
            add("Estilo", choice(STYLES, it["style"], self.change(it, "style")))
            add("Alerta a partir de", spin("warn", 0, 5000, special="Desligado"))
        if kind in ("metric", "text"):
            key = "label" if kind == "metric" else "text"
            line = QLineEdit(it[key])
            line.textEdited.connect(self.change(it, key))
            add("Título" if kind == "metric" else "Texto", line)
        if kind in ("video", "image"):
            add("Arquivo", row(button(Path(it["path"]).name or "Escolher...", self.choose_file)))
            add("Encaixe", choice(FITS, it["fit"], self.change(it, "fit")))
        if kind == "video":
            add("Velocidade", spin("speed", 10, 400, " %"))
            only = QCheckBox("Só quando tocar música")
            only.setChecked(it["music_only"])
            only.toggled.connect(self.change(it, "music_only"))
            add("", only)
        if kind == "clock":
            seconds = QCheckBox("Mostrar segundos")
            seconds.setChecked(it["seconds"])
            seconds.toggled.connect(self.change(it, "seconds"))
            add("", seconds)
        if kind not in ("video", "image", "cover", "box", "analog", "spectrum"):
            add("Fonte", choice({name: name for name in FONTS}, it["font"], self.change(it, "font")))
            add("Tamanho da fonte", spin("size", 0, 200, special="Automático"))
            if kind in ("text", "clock", "date", "music", "metric"):
                add("Alinhar", choice({"left": "Esquerda", "center": "Centro", "right": "Direita"}, it["align"], self.change(it, "align")))
        if kind not in ("video", "image", "cover", "box", "spectrum"):
            add("Cor do texto", self.color_button(it, "fg"))
        if kind in ("metric", "analog", "spectrum", "music", "weather"):
            add("Cor de destaque", self.color_button(it, "accent"))
        if kind != "video":
            add("Fundo", self.color_button(it, "bg", True))
            add("Opacidade do fundo", spin("opacity", 0, 100, " %"))
            add("Cantos", spin("radius", 0, 120))
        add("Posição", row(spin("x", 0, w - 8), spin("y", 0, h - 8)))
        add("Largura e altura", row(spin("w", 8, w), spin("h", 8, h)))

    def background_form(self):
        bg, add = self.layout["bg"], self.form.addRow
        add(label("Fundo do layout. Clique num elemento para editar só ele.", "hint"))
        add("Tipo", choice(BACKGROUNDS, bg["type"], self.change(bg, "type", True)))
        add("Cor", self.color_button(bg, "color"))
        if bg["type"] == "gradient":
            add("Segunda cor", self.color_button(bg, "color2"))
        if bg["type"] in ("image", "video"):
            names = "\n".join(Path(p).name for p in bg["paths"]) or "Nenhum arquivo"
            add("Arquivos", label(names))
            add("", row(button("Escolher...", self.choose_background)))
        if bg["type"] == "screen":
            add("Monitor", number(1, 8, bg["monitor"], self.change(bg, "monitor")))
            add("Aproximar", choice(ZOOMS, bg["zoom"], self.change(bg, "zoom")))
        if bg["type"] in ("image", "video", "screen"):
            add("Encaixe", choice(FITS, bg["fit"], self.change(bg, "fit")))
            add("Escurecer", number(0, 90, bg["dim"], self.change(bg, "dim"), " %"))

    def choose_background(self):
        bg = self.layout["bg"]
        if bg["type"] == "video":
            paths, _ = QFileDialog.getOpenFileNames(self, "Escolha os vídeos", "", VIDEO_FILES)
        else:
            path, _ = QFileDialog.getOpenFileName(self, "Escolha a imagem", "", IMAGE_FILES)
            paths = [path] if path else []
        if paths:
            bg["paths"] = paths
            self.applied()
            self.show_form()

    def choose_file(self):
        it = self.current()
        path, _ = QFileDialog.getOpenFileName(self, "Escolha o arquivo", "", VIDEO_FILES if it["kind"] == "video" else IMAGE_FILES)
        if path:
            it["path"] = path
            self.applied()
            self.show_form()

    def tick(self):
        if self.renderer:
            self.renderer.layout = self.layout
            self.canvas.image = self.renderer.render(time.perf_counter())
            self.canvas.update()


class VideoPage(Page):
    def __init__(self, window):
        super().__init__(window, "Vídeo", "O vídeo sai do PC pelo USB e pode ter qualquer duração. O programa mira em 30 quadros por segundo.")
        self.preview = Preview(self.engine, 320)
        self.facts = label("", "hint")
        self.files = QListWidget()
        self.files.setMaximumHeight(110)
        fits = choice(FITS, "fill", lambda value: self.set_background(fit=value))
        self.fits = fits
        data = QVBoxLayout()
        data.addLayout(row(button("Escolher vídeos...", self.pick, True), button("Tirar da lista", self.drop)))
        data.addWidget(self.files)
        data.addLayout(row(label("Encaixe", wrap=False), fits))
        self.with_data = QCheckBox("Mostrar temperatura e uso por cima do vídeo")
        self.with_data.toggled.connect(self.overlay)
        data.addWidget(self.with_data)
        data.addWidget(self.facts)
        data.addStretch()
        self.add(row(self.preview, data, stretch=False))
        self.test_button = button("Testar 30 FPS na minha placa", self.test)
        self.test_result = label("Toca um vídeo por 12 segundos e mostra quantos quadros a placa realmente exibiu.", "hint")
        self.add(group("Teste", row(self.test_button), self.test_result,
                       row(label("Quadros por segundo", wrap=False), choice({30: "30", 24: "24", 15: "15 (imagem mais nítida)"},
                                                                            self.settings["fps"], self.keep("fps")))))
        self.clip_progress = QProgressBar()
        self.clip_progress.hide()
        self.clip_note = label("O clipe fica na memória da placa e pode tocar com o programa fechado ou o PC desligado, "
                               "se o USB continuar com energia. Cabem de 10 a 20 segundos.", "hint")
        self.clip_button = button("Gravar clipe na placa...", self.clip)
        self.add(group("Clipe gravado na placa", self.clip_note, row(self.clip_button), self.clip_progress))
        self.zoom = choice(ZOOMS, 1, self.set_zoom)
        self.add(group("Espelho do monitor", row(button("Espelhar o monitor", self.mirror), label("Aproximar", wrap=False), self.zoom),
                       label("Na tela inteira, os textos ficam pequenos demais para ler. Aproxime para acompanhar o que está perto do mouse.", "hint")))
        self.column.addStretch()

    def target(self):
        """The video layout in use, or the ready one."""
        name = self.settings["active"]
        if self.settings.layouts[name]["bg"]["type"] != "video":
            name = "Vídeo com dados" if self.with_data.isChecked() else "Só vídeo"
            if name not in self.settings.layouts:
                self.settings.layouts[name] = ready()[name]
        return name

    def set_background(self, **values):
        name = self.target()
        self.settings.layouts[name]["bg"].update(values)
        self.keep("active")(name)
        self.shown()

    def pick(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Escolha os vídeos", "", VIDEO_FILES)
        if paths:
            self.set_background(paths=paths)

    def drop(self):
        index = self.files.currentRow()
        paths = list(self.settings.layouts[self.target()]["bg"]["paths"])
        if 0 <= index < len(paths) and len(paths) > 1:
            del paths[index]
            self.set_background(paths=paths)

    def overlay(self, wanted):
        paths = self.settings.layouts[self.target()]["bg"]["paths"]
        name = "Vídeo com dados" if wanted else "Só vídeo"
        if name not in self.settings.layouts:
            self.settings.layouts[name] = ready()[name]
        self.settings.layouts[name]["bg"].update(type="video", paths=list(paths))
        self.keep("active")(name)
        self.shown()

    def mirror(self):
        name = "Espelho do monitor"
        self.settings.layouts.setdefault(name, ready()[name])
        self.keep("active")(name)
        self.window_.notice("O visor agora mostra uma cópia do seu monitor.")

    def set_zoom(self, value):
        name = "Espelho do monitor"
        self.settings.layouts.setdefault(name, ready()[name])
        self.settings.layouts[name]["bg"]["zoom"] = value
        self.mirror()

    def shown(self):
        source = self.settings.layouts[self.target()]
        self.files.clear()
        self.files.addItems(["Exemplo do programa" if p.startswith("demo:") else Path(p).name for p in source["bg"]["paths"]])
        self.with_data.blockSignals(True)
        self.with_data.setChecked(bool(source["items"]))
        self.with_data.blockSignals(False)
        self.fits.blockSignals(True)
        self.fits.setCurrentIndex(max(0, self.fits.findData(source["bg"]["fit"])))
        self.fits.blockSignals(False)

    def test(self):
        if self.engine.link.state != "connected":
            QMessageBox.information(self, "Teste", "Conecte o visor primeiro, na aba Visor.")
            return
        self.engine.start_test()
        self.test_button.setEnabled(False)

    def clip(self):
        if self.engine.link.state != "connected":
            QMessageBox.information(self, "Clipe", "Conecte o visor primeiro, na aba Visor.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Escolha o vídeo", "", VIDEO_FILES)
        if not path:
            return
        start, ok = QInputDialog.getInt(self, "Clipe", "Começar em qual segundo do vídeo?", 0, 0, 86400)
        if not ok:
            return
        size, capacity = ((240, 320) if self.engine.portrait() else (320, 240)), self.engine.link.info["capacity"]
        rotation = self.settings["rotation"]
        self.clip_button.setEnabled(False)
        self.clip_progress.show()
        call = self.window_.bridge.call.emit

        def finished(result, error):
            text = f"Não deu certo: {error}" if error else (
                "Clipe gravado. Para ele tocar com o PC desligado, escolha essa opção em Automação.")
            call(lambda: (self.clip_note.setText(text), self.clip_progress.hide(), self.clip_button.setEnabled(True)))

        def work():
            try:
                show = lambda part: call(lambda: self.clip_progress.setValue(int(part * 30)))
                frames, seconds = make_clip(path, size, "fill", 30, capacity, show, start, adjust=self.engine.adjust)
            except Exception as error:  # Any broken video ends here.
                finished(None, error)
                return
            call(lambda: self.clip_note.setText(f"Enviando {seconds:.0f} segundos para a placa..."))
            self.engine.link.upload_clip(frames, 1 / 30, rotation, finished)

        threading.Thread(target=work, daemon=True).start()

    def tick(self):
        self.preview.refresh()
        link, test = self.engine.link, self.engine.test
        if link.progress is not None:
            self.clip_progress.setValue(30 + int(link.progress * 70))
        self.facts.setText(f"{link.status}\nMedido pela placa: {link.real_fps:.1f} quadros por segundo" if link.state == "connected" else link.status)
        if test and not test["done"]:
            self.test_result.setText(f"Testando... {max(0, test['end'] - time.monotonic()):.0f} s")
        elif test and test["done"] and not self.test_button.isEnabled():
            self.test_button.setEnabled(True)
            rates = test["rates"]
            if not rates:
                self.test_result.setText("O visor desconectou durante o teste. Tente de novo.")
                return
            average, worst = sum(rates) / len(rates), min(rates)
            verdict = "Sua placa segura os 30 FPS." if average >= 29 else "Ficou abaixo de 30. Tente outra porta USB, sem hub, e feche programas pesados."
            self.test_result.setText(f"{verdict} Média de {average:.1f} quadros por segundo, com mínimo de {worst:.1f}. "
                                     f"Velocidade do USB: {link.baud:,} bits por segundo.".replace(",", "."))


class SensorsPage(Page):
    def __init__(self, window):
        super().__init__(window, "Sensores", "Tudo o que o programa consegue ler neste PC. Qualquer linha pode virar um elemento no editor.")
        self.status = self.add(label("", "hint"))
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Componente", "Sensor", "Tipo", "Valor"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.add(self.table)
        self.next = 0

    def tick(self):
        if time.monotonic() < self.next:
            return
        self.next = time.monotonic() + 1
        sensors = self.engine.sensors
        self.status.setText(sensors.status)
        units = {"Temperature": "°C", "Load": "%", "Clock": "MHz", "Power": "W", "Fan": "RPM", "Voltage": "V", "Data": "GB",
                 "SmallData": "MB", "Throughput": "B/s", "Control": "%", "Level": "%"}
        types = {"Temperature": "Temperatura", "Load": "Uso", "Clock": "Clock", "Power": "Consumo", "Fan": "Ventoinha", "Voltage": "Tensão",
                 "Data": "Dados", "SmallData": "Dados", "Throughput": "Tráfego", "Control": "Controle", "Level": "Nível"}
        order = {"Temperature": 0, "Fan": 1, "Power": 2, "Load": 3}
        lines = [("Resumo", CATALOG[k][0], "", f"{v:.{CATALOG[k][3]}f} {CATALOG[k][1]}") for k, v in sensors.values.items() if k in CATALOG]
        lines += [(s["hardware"], s["name"], types.get(s["type"], s["type"]), f"{s['value']:.1f} {units.get(s['type'], '')}")
                  for s in sorted(sensors.raw, key=lambda s: order.get(s["type"], 9))]
        self.table.setRowCount(len(lines))
        for y, line in enumerate(lines):
            for x, text in enumerate(line):
                cell = self.table.item(y, x)
                if cell is None:
                    self.table.setItem(y, x, QTableWidgetItem(text))
                elif cell.text() != text:
                    cell.setText(text)


class AutoPage(Page):
    def __init__(self, window):
        super().__init__(window, "Automação")
        s = self.settings
        self.pickers = []

        def picker(key):
            box = QComboBox()
            box.textActivated.connect(self.keep(key))
            self.pickers.append((key, box))
            return box

        def clock(key):
            box = QTimeEdit(QTime.fromString(s[key], "HH:mm"))
            box.setDisplayFormat("HH:mm")
            box.timeChanged.connect(lambda value: self.keep(key)(value.toString("HH:mm")))
            return box

        self.add(group("Programa", self.check("start_with_windows", "Abrir junto com o Windows, em segundo plano", self.startup)))
        self.add(group("Troca de layouts",
                       row(self.check("carousel", "Carrossel: trocar a cada"), number(3, 3600, s["carousel_seconds"], self.keep("carousel_seconds"), " s")),
                       row(self.check("game", "Num jogo em tela cheia, usar"), picker("game_layout")),
                       row(self.check("music", "Quando tocar música, usar"), picker("music_layout"))))
        self.add(group("Noite", row(self.check("night", "Diminuir o brilho das"), clock("night_from"), label("às", wrap=False), clock("night_to"),
                                    label("para", wrap=False), number(0, 100, s["night_brightness"], self.keep("night_brightness"), " %")),
                       label("Com 0 % a tela apaga nesse horário.", "hint")))
        self.add(group("Alerta e luz da placa", self.check("alert", "Piscar a tela quando um sensor passar do limite definido no layout"),
                       row(label("LED da placa", wrap=False), choice({"off": "Apagado", "alert": "Vermelho no alerta", "temp": "Azul a vermelho conforme a temperatura"},
                                                                     s["led"], self.keep("led")))))
        self.add(group("Com o programa fechado ou o PC desligado",
                       row(choice({"keep": "Manter a última imagem", "off": "Apagar a tela", "clip": "Tocar o clipe gravado na placa"}, s["idle"], self.keep("idle")),
                           label("depois de", wrap=False), number(3, 3600, s["idle_seconds"], self.keep("idle_seconds"), " s"))))
        city, app = QLineEdit(s["city"]), QLineEdit(s["music_app"])
        city.setPlaceholderText("Ex.: Campinas")
        city.editingFinished.connect(lambda: self.keep("city")(city.text()))
        app.editingFinished.connect(lambda: self.keep("music_app")(app.text()))
        app.setToolTip("Para um player que o Windows não reconhece como música, use o nome mostrado abaixo.")
        self.weather, self.music = label("", "hint"), label("", "hint")
        self.add(group("Clima e música", row(label("Cidade do clima", wrap=False), city), self.weather,
                       row(label("App de música extra", wrap=False), app), self.music))
        self.column.addStretch()

    def startup(self, value):
        problem = system.set_startup(value)
        if problem:
            self.window_.notice(problem)

    def shown(self):
        for key, box in self.pickers:
            box.clear()
            box.addItems(list(self.settings.layouts))
            box.setCurrentText(self.settings[key])

    def tick(self):
        self.weather.setText(self.engine.weather.status if self.settings["city"] else "O nome da cidade vai para o serviço Open-Meteo")
        self.music.setText(self.engine.media.status)


class DisplayPage(Page):
    def __init__(self, window):
        super().__init__(window, "Visor")
        self.status = label("")
        self.port = QComboBox()
        self.port.activated.connect(lambda *_: self.keep("port")(self.port.currentData()))
        self.add(group("Conexão", self.status, row(label("Porta", wrap=False), self.port, button("Atualizar lista", self.shown),
                                                    button("Copiar diagnóstico", self.diagnose, tip="Copia os números da conexão e dos sensores para você colar numa mensagem."))))
        slider = lambda key, low, high: number(low, high, self.settings[key], self.keep(key), " %")
        self.dark = slider("dark_tones", 60, 220)
        self.add(group("Cores", row(button("Testar as cores", self.check_colors), self.check("invert", "Corrigir negativo"),
                                    self.check("swap_colors", "Trocar vermelho e azul")),
                       row(label("Escurecer tons escuros", wrap=False), self.dark, label("Saturação", wrap=False), slider("saturation", 0, 200))))
        self.controller = choice({"": "Automática", "ili9341": "ILI9341 (mais comum)", "st7789": "ST7789"}, "", lambda value: None)
        self.progress = QProgressBar()
        self.progress.hide()
        self.note = label("O vídeo precisa do firmware novo. O programa salva uma cópia completa do que está na placa antes de gravar. "
                          "Leva uns 3 minutos.", "hint")
        self.flash_button = button("Instalar o firmware na placa", self.flash, True)
        self.restore_button = button("Voltar um backup...", self.restore)
        self.add(group("Firmware da placa", self.note, row(label("Controladora da tela", wrap=False), self.controller),
                       row(self.flash_button, self.restore_button, button("Abrir a pasta dos backups", self.open_backups)), self.progress,
                       label("Se depois da gravação a tela ficar branca ou sem imagem, escolha a outra controladora e grave de novo.", "hint")))
        self.column.addStretch()
        self.busy = False

    def shown(self):
        self.port.clear()
        self.port.addItem("Automática", "")
        names = set(candidate_ports()) | ({self.settings["port"]} - {""})
        for name in sorted(names):
            self.port.addItem(name, name)
        self.port.setCurrentIndex(max(0, self.port.findData(self.settings["port"])))

    def tick(self):
        link = self.engine.link
        text = link.status
        if link.state == "connected" and link.info:
            text += f"\nFirmware {link.info['version']}, tela {(link.info['driver'] or '?').upper()}, USB a {link.baud // 1000} mil bits por segundo"
            if (link.info["version"] or 0) < LATEST_FIRMWARE:
                text += "\nHá um firmware mais novo, e o vídeo a 30 quadros depende dele. Clique em Instalar o firmware na placa."
        if not self.busy:
            self.status.setText(text)

    def check_colors(self):
        self.engine.pattern = color_bars((240, 320) if self.engine.portrait() else (320, 240))
        box = QMessageBox(self)
        box.setWindowTitle("Testar as cores")
        box.setText("O visor está mostrando faixas com o nome da cor escrito em cada uma. Elas batem com o nome?")
        box.setInformativeText("A última faixa vai do preto ao branco e deve começar bem escura.")
        fine = box.addButton("Estão certas", QMessageBox.AcceptRole)
        swapped = box.addButton("Vermelho e azul trocados", QMessageBox.ActionRole)
        negative = box.addButton("Parece um negativo", QMessageBox.ActionRole)
        washed = box.addButton("Claras demais", QMessageBox.ActionRole)
        try:
            while True:
                box.exec()
                clicked = box.clickedButton()
                if clicked is swapped:
                    self.switches["swap_colors"].toggle()
                elif clicked is negative:
                    self.switches["invert"].toggle()
                elif clicked is washed:
                    self.dark.setValue(self.dark.value() + 20)
                else:
                    break
        finally:
            self.engine.pattern = None

    def diagnose(self):
        QApplication.clipboard().setText(report(self.engine))
        self.window_.notice("Diagnóstico copiado. Cole numa mensagem.")

    def open_backups(self):
        flasher.BACKUPS.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(flasher.BACKUPS)))

    def flash(self):
        self.run_flash(None, "O programa vai fazer um backup e trocar o firmware da placa em {port}. Não desligue o cabo. Continuar?")

    def restore(self):
        path, _ = QFileDialog.getOpenFileName(self, "Escolha o backup", str(flasher.BACKUPS), "Backup (*.bin)")
        if not path:
            return
        if Path(path).stat().st_size != flasher.FLASH_SIZE:
            QMessageBox.warning(self, "Backup", "Esse arquivo não é um backup completo da placa.")
            return
        self.run_flash(path, "O conteúdo da placa em {port} vai ser trocado pelo backup. Continuar?")

    def run_flash(self, image, question):
        port = self.settings["port"] or next(iter(candidate_ports()), "")
        if not port:
            QMessageBox.warning(self, "Firmware", "Não encontrei a placa. Confira o cabo USB de dados e o driver CH340.")
            return
        if QMessageBox.question(self, "Firmware", question.format(port=port)) != QMessageBox.Yes:
            return
        self.busy = True
        self.flash_button.setEnabled(False)
        self.restore_button.setEnabled(False)
        self.progress.show()
        call = self.window_.bridge.call.emit
        controller = self.controller.currentData() or None

        def progress(step, percent):
            call(lambda: (self.status.setText(step + "..."), self.progress.setValue(percent)))

        def ask_boot():
            answer, ready_ = [], threading.Event()

            def ask():
                answer.append(QMessageBox.information(
                    self, "Modo de gravação", "A placa não entrou sozinha no modo de gravação.\n\nSegure o botão BOOT, aperte e solte o RST "
                    "(ou EN), solte o BOOT e clique em OK.", QMessageBox.Ok | QMessageBox.Cancel) == QMessageBox.Ok)
                ready_.set()
            call(ask)
            ready_.wait()
            return answer[0]

        def finished(text, good):
            self.busy = False
            self.flash_button.setEnabled(True)
            self.restore_button.setEnabled(True)
            self.progress.hide()
            self.note.setText(text)
            self.engine.link.resume()
            if not good:
                QMessageBox.warning(self, "Firmware", text)

        def work():
            if not self.engine.link.pause():
                call(lambda: finished("A porta não foi liberada. Tente de novo.", False))
                return
            try:
                backup, used = flasher.install(port, controller, progress, ask_boot, image)
            except Exception as error:  # esptool raises many unrelated types.
                text = f"Não deu certo: {error}"
                call(lambda: finished(text, False))
                return
            text = "Backup devolvido à placa." if image else f"Firmware gravado para a tela {used.upper()}. Backup: {backup.name}"
            call(lambda: finished(text, True))

        threading.Thread(target=work, daemon=True).start()


class HelpPage(Page):
    def __init__(self, window):
        super().__init__(window, "Ajuda")
        text = QTextBrowser()
        text.setOpenExternalLinks(True)
        try:
            text.setMarkdown((ROOT / "GUIA.md").read_text(encoding="utf-8"))
        except OSError:
            text.setPlainText("O guia não foi encontrado.")
        self.add(text)
        self.update_status = label("", "hint")
        self.update_button = button("Atualizar agora", window.install_update, True)
        self.add(group("Atualização", self.update_status, row(
            self.update_button, button("Procurar atualização", lambda: window.updater.check_now()),
            self.check("auto_update", "Procurar e baixar sozinho"))))
        self.tick()

    def tick(self):
        updater = self.window_.updater
        self.update_status.setText(updater.status)
        self.update_button.setVisible(updater.file is not None)


class Window(QMainWindow):
    def __init__(self, engine):
        super().__init__()
        self.engine, self.settings = engine, engine.settings
        self.bridge = Bridge()
        self.frames = {}
        self.updater = Updater(self.settings, lambda found: self.bridge.call.emit(lambda: self.update_ready(found)))
        self.setWindowTitle("MAG")
        self.setWindowIcon(QIcon(str(ROOT / "mag.ico")))
        self.resize(1120, 800)
        side = QFrame()
        side.setObjectName("side")
        side.setFixedWidth(184)
        menu = QVBoxLayout(side)
        menu.setContentsMargins(10, 12, 10, 12)
        menu.addWidget(label("MAG", "brand"))
        self.stack = QStackedWidget()
        self.menu_buttons = []
        self.pages = {}
        for key, name, kind in (("layouts", "Layouts", LayoutsPage), ("editor", "Editor", EditorPage), ("video", "Vídeo", VideoPage),
                                ("sensors", "Sensores", SensorsPage), ("auto", "Automação", AutoPage), ("display", "Visor", DisplayPage),
                                ("help", "Ajuda", HelpPage)):
            page = self.pages[key] = kind(self)
            holder = QScrollArea()
            holder.setWidgetResizable(True)
            holder.setWidget(page)
            self.stack.addWidget(holder)
            made = button(name, lambda key=key: self.go(key))
            made.setCheckable(True)
            self.menu_buttons.append(made)
            menu.addWidget(made)
        menu.addStretch()
        self.state = label("", "hint")
        menu.addWidget(self.state)
        body = QWidget()
        line = QHBoxLayout(body)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(0)
        line.addWidget(side)
        line.addWidget(self.stack, 1)
        self.setCentralWidget(body)
        self.saver = QTimer(self, singleShot=True, interval=700, timeout=self.save)
        self.ticker = QTimer(self, interval=40, timeout=self.tick)
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("MAG")
        self.tray_menu = QMenu()
        self.tray_menu.aboutToShow.connect(self.fill_tray)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(lambda why: self.open_window() if why != QSystemTrayIcon.Context else None)
        self.fill_tray()
        self.tray.show()
        self.updater.start()
        self.firmware_timer = QTimer(self, interval=5000, timeout=lambda: (self.check_firmware(), self.check_cpu()))
        self.firmware_timer.start()
        self.go("layouts")
        if self.settings.problem:
            QTimer.singleShot(500, lambda: self.notice(self.settings.problem))

    def go(self, key):
        index = list(self.pages).index(key)
        if key != "editor":
            self.leave_editor()
        elif self.engine.held_layout is None:
            self.pages["editor"].open(self.pages["layouts"].name())
        self.stack.setCurrentIndex(index)
        for i, made in enumerate(self.menu_buttons):
            made.setChecked(i == index)
        self.pages[key].shown()

    def open_editor(self, name):
        self.pages["editor"].open(name)
        self.go("editor")

    def leave_editor(self):
        if self.engine.held_layout is not None:
            self.settings["active"] = self.engine.held_layout
            self.engine.held_layout = None
            self.pages["editor"].close_renderer()
            self.engine.refresh()

    def close_editor(self):
        self.go("layouts")

    def first_frame(self, path, size, fit):
        """A frame for the thumbnail; decoded once."""
        key = path, size, fit
        if key not in self.frames:
            from .media import Player
            player, limit = Player([path], size, fit), time.monotonic() + 0.8
            frame = None
            while frame is None and not player.error and time.monotonic() < limit:
                frame = player.frame(time.perf_counter())
                time.sleep(0.01)
            player.close()
            self.frames[key] = frame.convert("RGB") if frame else None
        return self.frames[key]

    def tick(self):
        if not self.isVisible() or self.isMinimized():
            return
        list(self.pages.values())[self.stack.currentIndex()].tick()
        words = {"connected": "Visor conectado", "searching": "Procurando o visor", "old": "Firmware antigo na placa", "paused": "Conexão pausada"}
        self.state.setText(words.get(self.engine.link.state, ""))

    def showEvent(self, event):
        self.ticker.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self.ticker.stop()
        super().hideEvent(event)

    def save_soon(self):
        self.saver.start()

    def save(self):
        try:
            self.settings.save()
        except OSError as error:
            self.notice(f"Não consegui salvar: {error}")

    def notice(self, text):
        self.tray.showMessage("MAG", text, self.windowIcon(), 6000)

    def update_ready(self, found):
        self.notice(f"A versão {found['version']} do MAG já foi baixada. Clique com o botão direito no ícone e escolha Atualizar.")

    def install_update(self):
        if self.pages["display"].busy:
            self.notice("Espere a gravação do firmware terminar.")
            return
        self.save()
        try:
            self.updater.install()
        except UpdateError as error:
            self.notice(f"Não consegui atualizar: {error}.")

    def check_firmware(self):
        """Says once that the board can be updated. Writing to it is always the person's choice."""
        info = self.engine.link.info
        if self.engine.link.state != "connected" or not info or info["version"] >= LATEST_FIRMWARE:
            return
        if self.settings["firmware_notice"] < LATEST_FIRMWARE:
            self.settings["firmware_notice"] = LATEST_FIRMWARE
            self.save_soon()
            self.notice("Há um firmware mais novo para a placa, e o vídeo depende dele. Abra Visor e clique em Instalar o firmware na placa.")

    def check_cpu(self):
        """Explains once why a layout shows dashes in place of the CPU temperature."""
        sensors, layout_ = self.engine.sensors, self.engine.settings.layouts.get(self.engine.showing)
        wanted = layout_ and any(it["kind"] == "metric" and it["sensor"] == "cpu.temp" for it in layout_["items"])
        if wanted and sensors.raw and "cpu.temp" not in sensors.values and not self.settings["cpu_notice"]:
            self.settings["cpu_notice"] = True
            self.save_soon()
            self.notice(sensors.status)

    def open_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def fill_tray(self):
        menu = self.tray_menu
        menu.clear()
        menu.addAction("Abrir o MAG", self.open_window)
        if self.updater.file:
            menu.addAction(f"Atualizar para a versão {self.updater.found['version']}", self.install_update)
        choices = menu.addMenu("Layout")
        for name in self.settings.layouts:
            action = QAction(name, choices, checkable=True, checked=name == self.settings["active"])
            action.triggered.connect(lambda *_, name=name: self.choose(name))
            choices.addAction(action)
        carousel = QAction("Carrossel", menu, checkable=True, checked=self.settings["carousel"])
        carousel.triggered.connect(self.toggle_carousel)
        menu.addAction(carousel)
        menu.addSeparator()
        menu.addAction("Sair e parar o visor", self.leave)

    def choose(self, name):
        self.settings["active"] = name
        self.engine.refresh()
        self.save_soon()

    def toggle_carousel(self, value):
        self.settings["carousel"] = value
        self.engine.refresh()
        self.save_soon()

    def closeEvent(self, event):
        event.ignore()
        self.leave_editor()
        self.hide()
        if self.settings["first_run"]:
            self.settings["first_run"] = False
            self.notice("O MAG continua rodando aqui, perto do relógio, e o visor segue ligado. Para fechar de vez, clique com o botão direito no ícone.")
        self.save()

    def leave(self):
        if self.pages["display"].busy:
            self.notice("Espere a gravação do firmware terminar.")
            return
        self.leave_editor()
        self.save()
        self.tray.hide()
        QApplication.quit()
