"""Full-screen chooser for the Ancient Stone Tablets launcher.

Keyboard: Up/Down, Enter, Esc.  Controller: D-pad or left stick, A/Start to
confirm, B to go back (read straight from evdev so no emulator is involved).
"""

import time

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPalette
from PyQt6.QtWidgets import QApplication, QFrame, QLabel, QVBoxLayout, QWidget

try:
    import evdev
    from evdev import ecodes
except Exception:  # controller navigation is optional
    evdev = None

K = 1.0  # UI scale, set from the screen height when a chooser opens


def px(v):
    return int(round(v * K))


def font(family, size, weight=QFont.Weight.Normal):
    f = QFont(family)
    f.setPixelSize(px(size))
    f.setWeight(weight)
    return f


GOLD = "#e8c460"
DIM = "#8f8a78"
TEXT = "#efe9d8"


class Pads:
    """Minimal non-blocking gamepad reader."""

    CONFIRM = {0x130, 0x13b}        # BTN_SOUTH, BTN_START
    CANCEL = {0x131}                # BTN_EAST
    UP, DOWN = 0x220, 0x221         # BTN_DPAD_UP / DOWN

    def __init__(self):
        self.devices = {}
        self.stick = {}
        self.last_scan = 0.0

    def scan(self):
        self.last_scan = time.monotonic()
        if evdev is None:
            return
        try:
            paths = evdev.list_devices()
        except Exception:
            return
        for path in paths:
            if path in self.devices:
                continue
            try:
                dev = evdev.InputDevice(path)
                keys = dev.capabilities().get(ecodes.EV_KEY, [])
                if 0x130 in keys and ecodes.EV_ABS in dev.capabilities():
                    self.devices[path] = dev
                else:
                    dev.close()
            except Exception:
                continue

    def poll(self):
        """Yield 'up', 'down', 'confirm', 'cancel'."""
        if time.monotonic() - self.last_scan > 2.0:
            self.scan()
        for path, dev in list(self.devices.items()):
            try:
                events = list(dev.read())
            except BlockingIOError:
                continue
            except Exception:
                self.devices.pop(path, None)
                continue
            for ev in events:
                if ev.type == ecodes.EV_KEY and ev.value == 1:
                    if ev.code in self.CONFIRM:
                        yield "confirm"
                    elif ev.code in self.CANCEL:
                        yield "cancel"
                    elif ev.code == self.UP:
                        yield "up"
                    elif ev.code == self.DOWN:
                        yield "down"
                elif ev.type == ecodes.EV_ABS:
                    if ev.code == ecodes.ABS_HAT0Y and ev.value:
                        yield "up" if ev.value < 0 else "down"
                    elif ev.code == ecodes.ABS_Y:
                        try:
                            info = dev.absinfo(ecodes.ABS_Y)
                            mid = (info.max + info.min) / 2
                            span = (info.max - info.min) / 2 or 1
                        except Exception:
                            continue
                        pos = (ev.value - mid) / span
                        state = -1 if pos < -0.6 else 1 if pos > 0.6 else 0 if abs(pos) < 0.3 else None
                        if state is None:
                            continue
                        if state != self.stick.get(path, 0):
                            self.stick[path] = state
                            if state:
                                yield "up" if state < 0 else "down"


class Option(QFrame):
    def __init__(self, label, description):
        super().__init__()
        self.title = QLabel(label)
        self.title.setFont(font("Noto Serif", 27, QFont.Weight.DemiBold))
        self.desc = QLabel(description)
        self.desc.setFont(font("Noto Sans", 15))
        self.desc.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(26), px(14), px(26), px(14))
        lay.setSpacing(px(4))
        lay.addWidget(self.title)
        if description:
            lay.addWidget(self.desc)
        self.select(False)

    def select(self, on):
        if on:
            self.setStyleSheet(f"Option {{ border: {px(2)}px solid {GOLD}; border-radius: {px(6)}px; "
                               f"background: rgba(232,196,96,28); }}")
            self.title.setStyleSheet(f"color: {GOLD}; border: none; background: transparent;")
            self.desc.setStyleSheet(f"color: {TEXT}; border: none; background: transparent;")
        else:
            self.setStyleSheet(f"Option {{ border: {px(2)}px solid transparent; border-radius: {px(6)}px; }}")
            self.title.setStyleSheet(f"color: {TEXT}; border: none; background: transparent;")
            self.desc.setStyleSheet(f"color: {DIM}; border: none; background: transparent;")


class Chooser(QWidget):
    def __init__(self, game_title, heading, text, options, default=0, cancellable=True):
        super().__init__()
        global K
        screen = QApplication.primaryScreen()
        height = screen.size().height() if screen else 800
        # Fill the screen like a game menu, but never so large that a long list is squeezed.
        K = max(0.8, min(height / 800.0, height / (340.0 + 96.0 * len(options))))
        self.result_index = None
        self.cancellable = cancellable
        self.index = max(0, min(default, len(options) - 1))
        self.opened = time.monotonic()

        self.setWindowTitle(game_title)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Window, QColor("#0b0f0c"))
        self.setPalette(pal)
        self.setAutoFillBackground(True)
        self.setCursor(Qt.CursorShape.BlankCursor)

        column = QWidget()
        column.setFixedWidth(px(760))
        lay = QVBoxLayout(column)
        lay.setSpacing(px(10))

        brand = QLabel(game_title.upper())
        brand.setFont(font("Noto Serif", 15, QFont.Weight.Medium))
        brand.setStyleSheet(f"color: {DIM}; letter-spacing: {px(3)}px;")
        brand.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        head = QLabel(heading)
        head.setFont(font("Noto Serif", 46, QFont.Weight.Bold))
        head.setStyleSheet(f"color: {GOLD};")
        head.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        body = QLabel(text)
        body.setFont(font("Noto Sans", 18))
        body.setStyleSheet(f"color: {TEXT};")
        body.setWordWrap(True)
        body.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        lay.addWidget(brand)
        lay.addWidget(head)
        lay.addSpacing(px(6))
        lay.addWidget(body)
        lay.addSpacing(px(22))

        self.rows = []
        for label, description in options:
            row = Option(label, description)
            self.rows.append(row)
            lay.addWidget(row)

        lay.addSpacing(px(22))
        hint = "D-pad / arrows: choose      A / Enter: select"
        if cancellable:
            hint += "      B / Esc: back"
        foot = QLabel(hint)
        foot.setFont(font("Noto Sans", 14))
        foot.setStyleSheet(f"color: {DIM};")
        foot.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(foot)

        outer = QVBoxLayout(self)
        outer.addStretch(1)
        outer.addWidget(column, 0, Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch(1)

        self.refresh()

        self.pads = Pads()
        self.pads.scan()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll_pads)
        self.timer.start(16)

    def refresh(self):
        for i, row in enumerate(self.rows):
            row.select(i == self.index)

    def move_selection(self, delta):
        self.index = (self.index + delta) % len(self.rows)
        self.refresh()

    def finish(self, index):
        self.result_index = index
        self.timer.stop()
        self.close()
        QApplication.instance().quit()

    def act(self, what):
        # A button still held from the game must not answer the question.
        if time.monotonic() - self.opened < 0.4:
            return
        if what == "up":
            self.move_selection(-1)
        elif what == "down":
            self.move_selection(1)
        elif what == "confirm":
            self.finish(self.index)
        elif what == "cancel" and self.cancellable:
            self.finish(None)

    def poll_pads(self):
        for what in self.pads.poll():
            self.act(what)
            if self.result_index is not None or not self.isVisible():
                break

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Up, Qt.Key.Key_W):
            self.act("up")
        elif key in (Qt.Key.Key_Down, Qt.Key.Key_S, Qt.Key.Key_Tab):
            self.act("down")
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.act("confirm")
        elif key == Qt.Key.Key_Escape:
            self.act("cancel")

    def closeEvent(self, event):
        self.timer.stop()
        QApplication.instance().quit()
        super().closeEvent(event)
