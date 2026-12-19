"""Drawing primitives for the application mark, icons and product backdrop."""
from functools import lru_cache

from common import RESOURCE
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QIcon, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QRadialGradient, QPolygonF)

INK = '#1B2034'
MUTED = '#68718A'
ACCENT = '#5852DC'
GREEN = '#087E66'
AMBER = '#AC6210'
LINE = '#E6E9F2'
SOFT = '#F3F4FA'
WHITE = '#FFFFFF'


def gradient(x1, y1, x2, y2, *colors):
    brush = QLinearGradient(x1, y1, x2, y2)
    for i, color in enumerate(colors):
        brush.setColorAt(i / (len(colors)-1), QColor(color))
    return brush


def mark(size):
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(size/48, size/48)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(gradient(3, 1, 45, 48, '#8482FF', '#5C50EE', '#4345C7'))
        p.drawRoundedRect(QRectF(0, 0, 48, 48), 13, 13)
        p.setBrush(QColor(WHITE))
        for i, h in enumerate((10, 21, 32, 18, 10)):
            p.drawRoundedRect(QRectF(8.5 + 6.8*i, 24-h/2, 3.8, h), 1.9, 1.9)
    return image


def glyph(p, name, color):
    p.setPen(QPen(QColor(color), 1.8, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))

    def path(*points):
        p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))

    def circle(x, y, r):
        p.drawEllipse(QPointF(x, y), r, r)

    if name in ('play', 'stop', 'more'):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        if name == 'play':
            p.drawPolygon(QPolygonF([QPointF(6, 3), QPointF(21, 12), QPointF(6, 21)]))
        elif name == 'stop':
            p.drawRoundedRect(QRectF(4.5, 4.5, 15, 15), 3, 3)
        else:
            for x in (5, 12, 19):
                circle(x, 12, 1.75)
    elif name == 'homepod':
        p.drawArc(QRectF(2.5, 1.5, 19, 19), -57*16, 294*16)
        p.drawArc(QRectF(6.5, 5.5, 11, 11), -48*16, 276*16)
        p.setBrush(QColor(color))
        path((12, 13), (6.5, 21), (17.5, 21), (12, 13))
    elif name == 'airpods':
        p.drawArc(QRectF(3, 2.5, 18, 19), 0, 180*16)
        for x in (3, 16):
            p.drawRoundedRect(QRectF(x, 11, 5, 10), 2.5, 2.5)
    elif name == 'airpods_pro':
        for x in (2, 14):
            p.drawRoundedRect(QRectF(x, 3, 8, 8), 3.6, 3.6)
            stem = x if x == 2 else x+5
            p.drawRoundedRect(QRectF(stem, 10, 3, 11), 1.5, 1.5)
    elif name == 'wired':
        p.drawRoundedRect(QRectF(5, 2, 14, 20), 2.8, 2.8)
        circle(12, 14.5, 3.5)
        circle(12, 6.6, .7)
    elif name == 'pod':
        p.drawRoundedRect(QRectF(2.5, 4, 19, 16.5), 7.5, 7.5)
        p.drawEllipse(QRectF(6, 3.5, 12, 4))
        p.drawArc(QRectF(6, 11.5, 12, 5.5), 224*16, 92*16)
    elif name in ('sound', 'mute'):
        path((2, 9), (6, 9), (11, 4.5), (11, 19.5), (6, 15), (2, 15), (2, 9))
        if name == 'sound':
            p.drawArc(QRectF(6, 6.5, 11, 11), -43*16, 86*16)
            p.drawArc(QRectF(2, 2, 20, 20), -43*16, 86*16)
        else:
            path((16, 9), (22, 15))
            path((16, 15), (22, 9))
    elif name == 'bluetooth':
        path((5, 6), (18, 17), (11, 22), (11, 2), (18, 7), (5, 18))
    elif name == 'adjust':
        for y, x in ((5, 9), (12, 16), (19, 7)):
            path((3, y), (x-2, y))
            circle(x, y, 2)
            path((x+2, y), (21, y))
    elif name == 'signal':
        for x, height in zip((2, 7, 12, 17, 22), (5, 12, 20, 10, 5)):
            path((x, 12-height/2), (x, 12+height/2))
    elif name == 'refresh':
        p.drawArc(QRectF(3, 3, 18, 18), 22*16, 144*16)
        p.drawArc(QRectF(3, 3, 18, 18), 202*16, 144*16)
        path((15, 8.5), (21, 8.5), (21, 2.5))
        path((9, 15.5), (3, 15.5), (3, 21.5))
    elif name in ('plus', 'minus'):
        path((5, 12), (19, 12))
        if name == 'plus':
            path((12, 5), (12, 19))
    elif name == 'close':
        path((6, 6), (18, 18))
        path((6, 18), (18, 6))
    elif name == 'log':
        p.drawRoundedRect(QRectF(4, 2, 16, 20), 2.5, 2.5)
        for y in (7, 12, 17):
            path((8, y), (13 if y == 17 else 16, y))
    elif name == 'shield':
        path((12, 2), (21, 5), (20, 15), (17, 19), (12, 22),
             (7, 19), (4, 15), (3, 5), (12, 2))
        path((8, 11), (11, 14), (16, 9))


@lru_cache(maxsize=64)
def icon(name, color=INK, size=18):
    pixmap = QPixmap(size * 3, size * 3)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(size / 8, size / 8)
        glyph(p, name, color)
    pixmap.setDevicePixelRatio(3)
    return QIcon(pixmap)


@lru_cache(maxsize=4)
def speakers(route):
    if route in ('airpods', 'airpods_pro'):
        return icon(route, '#F1F4FF', 148).pixmap(444, 444)
    return QPixmap(str(RESOURCE / 'assets' / (route + '.png')))


def glow(p, x, y, radius, color, opacity):
    gradient = QRadialGradient(x, y, radius)
    center = QColor(color)
    center.setAlpha(opacity)
    gradient.setColorAt(0., center)
    center.setAlpha(0)
    gradient.setColorAt(1., center)
    p.setBrush(gradient)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(x, y), radius, radius)


# Each destination has its own lighting, independent of audio levels.
LIGHTS = {
    'airpods_pro': ('#0A202D', '#103B50', '#277D8A', '#65EDD4'),
    'airpods': ('#241A34', '#422D56', '#945D82', '#FFC6A0'),
    'homepod': ('#171934', '#292A61', '#574ABC', '#A597FF'),
    'wired': ('#121F37', '#253E63', '#4377AC', '#8ECDFF'),
}


def backdrop(p, w, h, route):
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, w, h), 22, 22)
    p.setClipPath(clip)
    start, middle, edge, light = LIGHTS[route]
    p.fillRect(QRectF(0, 0, w, h), gradient(0, 0, w, .54*h, start, middle, edge))
    cx, cy = .76*w, .49*h
    glow(p, cx, cy, w*.39, light, 158)
    glow(p, w, h*1.15, w*.34, start, 155)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for radius, opacity in ((.16, 56), (.206, 42), (.267, 29), (.344, 19)):
        p.setPen(QPen(QColor(255, 255, 255, opacity), 1.))
        p.drawEllipse(QPointF(cx, cy), radius*w, radius*w)
    image = speakers(route)
    if image.isNull():
        return
    source = QRectF(image.rect())
    scale = min(.44*w/source.width(), .86*h/source.height())
    width, height = source.width()*scale, source.height()*scale
    p.save()
    p.translate(cx, cy+height*.43)
    p.scale(1., .14)
    glow(p, 0, 0, width*.53, '#081328', 190)
    p.restore()
    p.drawPixmap(QRectF(cx-width/2, cy-height/2, width, height), image, source)
