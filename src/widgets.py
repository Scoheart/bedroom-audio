"""Shared typography, buttons and surface styles for the desktop."""
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QVBoxLayout)
from artwork import INK, MUTED, WHITE, ACCENT, SOFT, LINE, icon


def font(size, bold=False):
    face = QFont()
    face.setFamilies(['Segoe UI', 'Microsoft YaHei UI'])
    face.setPixelSize(size)
    face.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return face


def tint(widget, color):
    palette = widget.palette()
    palette.setColor(QPalette.ColorRole.WindowText, QColor(color))
    widget.setPalette(palette)


def label(text, size=14, color=INK, bold=False):
    value = QLabel(text)
    value.setTextFormat(Qt.TextFormat.PlainText)
    value.setFont(font(size, bold))
    tint(value, color)
    return value


def box(widget=None, *, vertical=False, margins=(0, 0, 0, 0), gap=0):
    kind = QVBoxLayout if vertical else QHBoxLayout
    layout = kind(widget) if widget is not None else kind()
    layout.setContentsMargins(*margins)
    layout.setSpacing(gap)
    return layout


def rule():
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet('background: #EDF0F6;')
    return line


class Card(QFrame):
    def __init__(self, margin=20):
        super().__init__()
        self.setObjectName('surface')
        self.setStyleSheet('QFrame#surface {background: white; border: 1px solid '
                           + LINE + '; border-radius: 18px;}')
        self.body = box(self, vertical=True, margins=(margin, 14, margin, 14))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)


# foreground, background, hover, pressed, outline
STYLES = {
    'plain': (MUTED, 'transparent', '#E6E8F3', '#DADDEB', 'transparent'),
    'selected': (WHITE, ACCENT, '#514AD7', '#4943CC', ACCENT),
    'primary': ('#252651', WHITE, '#F1F1FF', '#DBDCFF', 'transparent'),
    'glass': (WHITE, 'rgba(255,255,255,21)', 'rgba(255,255,255,45)',
              'rgba(255,255,255,60)', 'rgba(255,255,255,58)'),
    'light': (INK, SOFT, '#E9E9FA', '#DCDDF7', 'transparent'),
    'circle': (INK, WHITE, '#F4F4FF', '#E5E5FC', LINE),
    'subtle': (ACCENT, '#EFEEFF', '#E1E0FF', '#D6D5FA', 'transparent'),
    'warning': ('#925109', '#FFF1D7', '#FFE6BD', '#FFDFAB', 'transparent'),
    'mode': ('#555F79', '#F3F5F9', '#EEEDFF', '#E4E3FF', 'transparent'),
    'active': (WHITE, ACCENT, '#514AD7', '#4943CC', ACCENT),
}


class Button(QPushButton):
    def __init__(self, text='', symbol='', *, style='plain', width=34, height=34,
                 radius=10, size=14, glyph=18, tip=''):
        super().__init__()
        self.radius = radius
        self.glyph_size = glyph
        self.current = None
        self.setFont(font(size, True))
        self.setFixedHeight(height)
        if width:
            self.setFixedWidth(width)
        else:
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(QSize(glyph, glyph))
        if tip:
            self.setToolTip(tip)
        self.setAccessibleName(text or tip)
        self.configure(text, symbol, style)

    def configure(self, text, symbol, style):
        if (text, symbol, style) == self.current:
            return
        self.current = text, symbol, style
        fg, bg, hover, down, stroke = STYLES[style]
        self.setText(text)
        if text:
            self.setAccessibleName(text)
        if symbol:
            self.setIcon(icon(symbol, fg, self.glyph_size))
        disabled = 'rgba(255,255,255,135)' if style == 'glass' else '#939AB0'
        self.setStyleSheet(f"""
            QPushButton {{background:{bg}; color:{fg}; border:1px solid {stroke};
                border-radius:{self.radius}px; padding:0px;}}
            QPushButton:hover {{background:{hover};}}
            QPushButton:pressed {{background:{down};}}
            QPushButton:focus {{border:1px solid #928BF5;}}
            QPushButton:disabled {{color:{disabled};}}
        """)
