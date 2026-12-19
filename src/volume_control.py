"""Large hit area, absolute positioning and keyboard-accessible volume controls."""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractSpinBox, QSlider, QSpinBox

from artwork import ACCENT, MUTED, WHITE, gradient
from widgets import Button, Card, box, font, label


def percentage_at(x, width, padding=18):
    length = max(1, width - padding * 2)
    return max(0, min(100, round((x - padding) * 100 / length)))


class VolumeSlider(QSlider):
    def __init__(self):
        super().__init__(Qt.Orientation.Horizontal)
        self.setRange(0, 100)
        self.setSingleStep(1)
        self.setPageStep(5)
        self.setFixedHeight(46)
        self.setMinimumWidth(180)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName('播放音量')

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(True)
            self.setValue(percentage_at(event.position().x(), self.width()))
            event.accept()
        else:
            event.ignore()

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self.setValue(percentage_at(event.position().x(), self.width()))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isSliderDown():
            self.setValue(percentage_at(event.position().x(), self.width()))
            self.setSliderDown(False)

    def wheelEvent(self, event):
        if self.hasFocus() and event.angleDelta().y():
            self.setValue(self.value() + (2 if event.angleDelta().y() > 0 else -2))
            event.accept()
        else:
            event.ignore()

    def paintEvent(self, event):
        w, y = self.width() - 36, self.height()/2
        x = 18 + w*self.value()/100
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor('#E8EAF3'))
            p.drawRoundedRect(QRectF(18, y-5, w, 10), 5, 5)
            if self.value():
                p.setBrush(gradient(18, y, x, y, '#8683FC', ACCENT))
                p.drawRoundedRect(QRectF(18, y-5, max(10, x-18), 10), 5, 5)
            c = QPointF(x, y)
            if self.hasFocus() or self.isSliderDown():
                p.setBrush(QColor('#255852DC'))
                p.drawEllipse(c, 17, 17)
            p.setBrush(QColor('#220E1032'))
            p.drawEllipse(QPointF(x, y+2), 14, 14)
            p.setPen(QPen(QColor(ACCENT if self.isEnabled() else MUTED), 3.))
            p.setBrush(QColor(WHITE))
            p.drawEllipse(c, 12, 12)


class VolumeCard(Card):
    edited = Signal(int)
    adjusted = Signal(int)
    committed = Signal()
    toggle = Signal()

    def __init__(self):
        super().__init__(22)
        self.setFixedHeight(132)
        title = box(gap=10)
        self.heading = label('播放音量', 16, bold=True)
        self.note = label('', 12, MUTED)
        self.mute = Button('静音', 'sound', width=108, height=40, radius=12,
                           style='light', size=13, glyph=17)
        title.addWidget(self.heading)
        title.addWidget(self.note)
        title.addStretch()
        self.body.addLayout(title)
        self.body.addStretch()
        row = box()
        self.down = Button(symbol='minus', style='circle', width=38, height=38, radius=19, tip='音量减 5%')
        self.up = Button(symbol='plus', style='circle', width=38, height=38, radius=19, tip='音量加 5%')
        for button in (self.down, self.up):
            button.setAutoRepeat(True)
            button.setAutoRepeatDelay(410)
            button.setAutoRepeatInterval(115)
        self.slider = VolumeSlider()
        self.number = QSpinBox()
        self.number.setAccessibleName('音量百分比')
        self.number.setRange(0, 100)
        self.number.setSuffix('%')
        self.number.setFixedSize(92, 42)
        self.number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.number.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.number.setKeyboardTracking(False)
        self.number.setFont(font(24, True))
        self.number.setToolTip('输入 0 到 100，按回车确认')
        self.number.setStyleSheet("""
            QSpinBox {color:#514ACF;background:#F3F3FD;border:1px solid transparent;
                      border-radius:11px; padding:0;}
            QSpinBox:focus {border-color:#8D89F2; background:white;}
        """)
        title.addWidget(self.number)
        row.addWidget(self.mute)
        row.addSpacing(14)
        row.addWidget(self.down)
        row.addWidget(self.slider, 1)
        row.addWidget(self.up)
        self.body.addLayout(row)
        self.slider.valueChanged.connect(self._edit)
        self.slider.sliderReleased.connect(self.committed.emit)
        self.number.valueChanged.connect(self._edit)
        self.number.editingFinished.connect(self.committed.emit)
        self.down.clicked.connect(lambda: self.nudge(-5))
        self.up.clicked.connect(lambda: self.nudge(5))
        self.mute.clicked.connect(lambda: self.toggle.emit())

    def cancel_edit(self):
        # A focus loss can commit a partially typed value to the next device.
        for control in (self.number, self.slider):
            blocked = control.blockSignals(True)
            try:
                if control is self.slider:
                    control.setSliderDown(False)
                control.clearFocus()
            finally:
                control.blockSignals(blocked)

    def display(self, value, muted):
        for widget in (self.slider, self.number):
            if widget is self.number and widget.hasFocus():
                continue
            if widget.value() != value:
                blocked = widget.blockSignals(True)
                widget.setValue(value)
                widget.blockSignals(blocked)
        self.mute.configure('取消静音' if muted else '静音',
                            'mute' if muted else 'sound', 'subtle' if muted else 'light')

    def _edit(self, value):
        self.display(value, value == 0)
        self.edited.emit(value)

    def nudge(self, amount):
        self.adjusted.emit(amount)
