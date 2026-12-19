"""Composable, presentation-only panels for Bedroom Audio."""
from collections import deque
import math
import time

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QLabel, QMenu, QPushButton, QSizePolicy, QWidget

from artwork import (INK, MUTED, ACCENT, AMBER, GREEN, WHITE, backdrop,
                     gradient, icon, mark)
from latency import MODES
from player_model import MODE_LABELS
from playback_output import HEADPHONES, LABELS, NATIVE
from widgets import Button, Card, box, font, label, rule, tint


class DeviceButton(QPushButton):
    """The highlighted device and the current Windows destination can differ."""
    def __init__(self, route, name, hint):
        super().__init__()
        self.route, self.hint = route, hint
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(name)
        self.setFixedHeight(68)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row = box(self, margins=(11, 0, 9, 0), gap=10)
        self.symbol = QLabel()
        self.symbol.setFixedSize(34, 34)
        self.symbol.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.symbol)
        text = box(vertical=True, gap=3)
        self.title = label(name, 14, bold=True)
        self.detail = label(hint, 12, MUTED)
        text.addStretch()
        text.addWidget(self.title)
        text.addWidget(self.detail)
        text.addStretch()
        row.addLayout(text, 1)
        for item in (self.symbol, self.title, self.detail):
            item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.last = None

    def present(self, selected, current, pending):
        if self.last == (selected, current, pending):
            return
        self.last = (selected, current, pending)
        base, hover = ('#EDEEFF', '#E6E7FE') if selected else ('transparent', '#F5F6FA')
        self.setStyleSheet(f"""
            QPushButton {{background:{base};border:1px solid transparent;border-radius:14px;}}
            QPushButton:hover {{background:{hover};}}
            QPushButton:focus {{border:1px solid #9592EC;}}
            QPushButton:pressed {{background:#DFE2F9;}}
        """)
        tile = ACCENT if selected else '#F0F2F7'
        self.symbol.setStyleSheet(f'background:{tile};border-radius:11px;')
        self.symbol.setPixmap(icon(self.route, WHITE if selected else MUTED, 21).pixmap(21, 21))
        tint(self.title, '#4139BC' if selected else INK)
        info = '●  当前输出' if current else '等待连接' if pending else self.hint
        self.detail.setText(info)
        tint(self.detail, GREEN if current else AMBER if pending else MUTED)
        self.setAccessibleDescription(info)


class Sidebar(QFrame):
    def __init__(self):
        super().__init__()
        self.setFixedWidth(212)
        self.setObjectName('sidebar')
        self.setStyleSheet('QFrame#sidebar {background:white; border-right:1px solid #E5E8F1;}')
        column = box(self, vertical=True, margins=(13, 23, 13, 17), gap=6)
        brand = box(margins=(6, 0, 0, 0), gap=9)
        logo = QLabel()
        image = QPixmap.fromImage(mark(99))
        image.setDevicePixelRatio(3.)
        logo.setPixmap(image)
        brand.addWidget(logo)
        brand.addWidget(label('Bedroom Audio', 17, bold=True))
        brand.addStretch()
        column.addLayout(brand)
        column.addSpacing(22)
        title = label('输出设备', 12, MUTED, True)
        title.setIndent(10)
        column.addWidget(title)
        column.addSpacing(2)
        self.routes = {}
        for route, name, hint in (('homepod', 'HomePod mini', 'AirPlay 2'),
                                  ('airpods', 'AirPods Max', '头戴式耳机'),
                                  ('airpods_pro', 'AirPods Pro', '入耳式耳机'),
                                  ('wired', '有线音箱', 'Windows 输出')):
            control = DeviceButton(route, name, hint)
            column.addWidget(control)
            self.routes[route] = control
        column.addStretch()
        column.addWidget(rule())
        column.addSpacing(5)
        self.more = Button('更多设置', 'adjust', width=None, height=42, radius=12, style='light')
        column.addWidget(self.more)
        self.menu = QMenu(self)
        self.menu.setFont(font(14))
        self.menu.setStyleSheet("""
            QMenu { background:white; color:#1B2034; border:1px solid #E2E5F1;
                    border-radius:12px; padding:6px; }
            QMenu::item { padding:9px 24px 9px 14px; border-radius:7px; }
            QMenu::item:selected { background:#EFEEFF; color:#524DDA; }
            QMenu::item:disabled {color:#9299B0;}
            QMenu::separator { height:1px;background:#E6E9F2;margin:4px 10px;}
        """)
        self.sound = self.menu.addAction(icon('sound'), 'Windows 声音设置')
        self.bluetooth = self.menu.addAction(icon('airpods'), '蓝牙和设备')
        self.bind_outputs = {route: self.menu.addAction(icon(route), '将当前输出绑定为 ' + LABELS[route])
                             for route in NATIVE}
        self.logs = self.menu.addAction(icon('log'), '查看日志')
        self.network_separator = self.menu.addSeparator()
        self.repair = self.menu.addAction(icon('shield'), '修复网络许可')
        self.more.clicked.connect(self._menu)

    def _menu(self):
        self.menu.popup(self.more.mapToGlobal(QPoint(0, -self.menu.sizeHint().height()-6)))

    def select(self, page, locked):
        self.network_separator.setVisible(page.airplay)
        self.repair.setVisible(page.airplay)
        for key, action in self.bind_outputs.items():
            action.setVisible(page.route == key)
            action.setEnabled(not locked)
        for route, button in self.routes.items():
            button.present(route == page.route, route == page.current, page.waiting and route == page.route)
            button.setEnabled(not locked)


class Hero(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(225)
        self.setMaximumHeight(320)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.route = 'homepod'
        page = box(self, vertical=True, margins=(27, 24, 20, 24))
        status = box(gap=9)
        self.dot = QFrame()
        self.dot.setFixedSize(9, 9)
        self.status = label('', 14, '#E6E8FF', True)
        status.addWidget(self.dot)
        status.addWidget(self.status)
        status.addStretch()
        page.addLayout(status)
        page.addStretch(2)
        self.name = label('HomePod mini', 33, WHITE, True)
        self.summary = label('', 14, '#DAE7F8')
        page.addWidget(self.name)
        page.addSpacing(3)
        page.addWidget(self.summary)
        page.addStretch(4)
        actions = box(gap=12)
        self.main = Button('启动转发', 'play', style='primary', width=126, height=42, radius=13, glyph=16)
        self.test = Button('测试音', 'signal', style='glass', width=110, height=42, radius=13,
                           tip='播放 4 秒测试音')
        actions.addWidget(self.main)
        actions.addWidget(self.test)
        actions.addStretch()
        page.addLayout(actions)
        self._color = ''

    def paintEvent(self, event):
        with QPainter(self) as painter:
            backdrop(painter, self.width(), self.height(), self.route)

    def render_session(self, page, session, endpoint, action, testing, locked):
        route = page.route
        if self.route != route:
            self.route = route
            self.update()
        self.name.setText(LABELS[route] if route in NATIVE else 'HomePod mini')
        color = '#FFD38C'
        detail = {'airpods': '蓝牙   /   头戴式耳机', 'airpods_pro': '蓝牙   /   入耳式耳机',
                  'wired': '有线连接   /   显示器音箱'}.get(route, '')
        if action:
            state = {'stop': '正在停止', 'homepod': '正在连接', 'restart': '正在重新连接'}.get(
                action, '正在切换')
            detail = '正在切换系统输出' if route in NATIVE else '正在更新转发状态'
        elif page.waiting:
            state = '等待蓝牙连接'
        elif route in NATIVE:
            if page.volume_ready:
                state, color = '当前输出', '#79F3C6'
            else:
                state = '未连接' if route in HEADPHONES else '未启用'
        elif session.playing:
            state, color = '正在转发', '#79F3C6'
            detail = ('AirPlay 2   /   卧室立体声' if session.connected == 2
                      else 'AirPlay 2   /   已连接 1 台音箱')
        elif session.state == 'streaming' and endpoint.route != 'homepod':
            state, detail = '系统输出已变化', '选择 HomePod mini 恢复转发'
        elif session.state == 'unresponsive':
            state, detail = '连接无响应', '请重新连接卧室音箱'
        elif session.state == 'reconnecting':
            wait = session.status.get('next_retry', 0)
            state, detail = '正在重连', f'{wait} 秒后重试' if wait else '正在恢复连接'
        elif session.running:
            state, detail = '正在连接', '正在查找卧室音箱' if session.status.get('phase') == 'device_discovery' else '正在等待音箱回应'
        else:
            state, color = '未启动', '#C0C6E8'
            count = sum(member.state == 'online' for member in session.members)
            detail = f'AirPlay 2   /   {count} 台音箱可连接' if count else 'AirPlay 2   /   卧室音箱'
        self.status.setText(state)
        self.summary.setText(detail)
        if color != self._color:
            self.dot.setStyleSheet(f'background:{color};border-radius:4px;')
            self._color = color
        if route in HEADPHONES:
            self.main.configure('蓝牙设置', 'bluetooth', 'primary')
        elif route == 'wired':
            self.main.configure('声音设置', 'sound', 'primary')
        elif session.state == 'unresponsive':
            self.main.configure('重新连接', 'refresh', 'primary')
        elif session.running:
            self.main.configure('停止转发', 'stop', 'primary')
        else:
            self.main.configure('启动转发', 'play', 'primary')
        self.main.setEnabled(not locked)
        retry = route in NATIVE and not page.volume_ready and not action
        if page.waiting:
            title, symbol, tip = '取消等待', 'close', '保留当前播放设备'
        elif retry:
            title, symbol, tip = '重新连接', 'refresh', '尝试再次切换到这台设备'
        elif testing:
            title, symbol, tip = '停止测试', 'stop', '停止播放测试音'
        else:
            title, symbol, tip = '测试音', 'signal', '播放 4 秒测试音'
        self.test.configure(title, symbol, 'glass')
        self.test.setToolTip(tip)
        self.test.setEnabled(not locked and (page.can_test or retry or testing))


class Notice(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName('notice')
        self.setStyleSheet('QFrame#notice {background:#FFF3E1; border:1px solid #F2DDBE; border-radius:13px;}')
        layout = box(self, margins=(16, 8, 10, 8), gap=10)
        self.message = label('', 13, '#8B4A09')
        self.message.setWordWrap(True)
        self.message.setMinimumWidth(150)
        layout.addWidget(self.message, 1)
        self.action = Button('修复许可', 'shield', style='circle', width=108, size=13)
        self.dismiss = Button(symbol='close', tip='关闭提示')
        layout.addWidget(self.action)
        layout.addWidget(self.dismiss)
        self.hide()

    def display(self, text, repair, settings=False, bluetooth=False):
        self.message.setText(text)
        if bluetooth:
            self.action.configure('蓝牙设置', 'airpods', 'circle')
        elif settings:
            self.action.configure('声音设置', 'sound', 'circle')
        else:
            self.action.configure('修复许可', 'shield', 'circle')
        self.action.setVisible(repair or settings or bluetooth)
        self.opens_settings = settings
        self.setVisible(bool(text))


class ReceiverRow(QWidget):
    HEALTH = {
        'connected': ('已连接', GREEN, '#E4F7F0'),
        'waiting': ('等待反馈', AMBER, '#FFF3DF'),
        'online': ('可连接', ACCENT, '#EFEEFF'),
        'offline': ('离线', '#9B5263', '#FCEEF1'),
        'unknown': ('待检测', MUTED, '#EFF1F7'),
    }

    def __init__(self, name):
        super().__init__()
        self.setMinimumHeight(55)
        row = box(self, gap=12)
        self.speaker = QLabel()
        self.speaker.setFixedSize(40, 40)
        self.speaker.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.speaker.setStyleSheet('background:#F1F1FC; border-radius:12px;')
        self.speaker.setPixmap(icon('pod', ACCENT, 24).pixmap(24, 24))
        row.addWidget(self.speaker)
        title = box(vertical=True, gap=1)
        title.addWidget(label(name, 15, bold=True))
        self.address = label('', 12, MUTED)
        title.addWidget(self.address)
        row.addLayout(title)
        row.addStretch()
        self.badge = label('', 12, bold=True)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setFixedHeight(27)
        row.addWidget(self.badge)
        self.permission = Button('更新许可', 'shield', style='warning', width=98, height=30,
                                 size=12, glyph=16, radius=15,
                                 tip='音箱已在线，但当前地址不在本程序的网络许可中。点击重新核验并更新。')
        self.permission.hide()
        row.addWidget(self.permission)
        self.last = None

    def present(self, member, uncovered):
        needs_update = member.state == 'online' and member.address in uncovered
        if (member, needs_update) == self.last:
            return
        self.last = member, needs_update
        self.permission.setVisible(needs_update)
        self.badge.setVisible(not needs_update)
        self.address.setText(member.address)
        name, color, background = self.HEALTH[member.state]
        self.badge.setText('●  ' + name)
        self.badge.setFixedWidth(35 + 13*len(name))
        self.badge.setStyleSheet(f'background:{background};color:{color};border-radius:13px;')
        self.setToolTip(member.detail)


class Receivers(Card):
    def __init__(self, members):
        super().__init__(16)
        self.setMinimumHeight(190)
        heading = box()
        heading.addWidget(label('卧室音箱', 16, bold=True))
        heading.addStretch()
        self.refresh = Button(symbol='refresh', tip='重新搜索卧室音箱', width=32, height=32, radius=16)
        heading.addWidget(self.refresh)
        self.body.addLayout(heading)
        self.rows = [ReceiverRow(member.name) for member in members]
        for i, row in enumerate(self.rows):
            if i:
                self.body.addWidget(rule())
            self.body.addWidget(row, 1)


class SignalHistory(QWidget):
    """A short history of measured Windows peaks, with a quiet baseline."""
    def __init__(self):
        super().__init__()
        self.peaks = deque([0.] * 160, maxlen=160)
        self.setFixedHeight(30)
        self.setMinimumWidth(110)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def push(self, value):
        if value < .0005 and not any(self.peaks):
            return
        self.peaks.append(min(1., math.sqrt(value)) if value >= .0005 else 0.)
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            fill = gradient(0, 0, self.width(), 0, '#979FFB', '#594BEE')
            count = min(self.width()//5, len(self.peaks))
            for i, peak in enumerate(list(self.peaks)[-count:]):
                h = 3 + 25 * peak
                p.setBrush(fill if peak else QColor('#D4D8E9'))
                p.drawRoundedRect(QRectF(i*5, (30-h)/2, 3, h), 1.5, 1.5)


class SignalStrip(QWidget):
    def __init__(self, title):
        super().__init__()
        row = box(self, gap=12)
        row.addWidget(label(title, 13, bold=True))
        self.wave = SignalHistory()
        row.addWidget(self.wave, 1)
        self.input = label('等待输入', 12, MUTED)
        self.input.setFixedWidth(54)
        self.input.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.input)
        self.identity = None
        self.last_signal = 0.

    def sample(self, endpoint):
        if self.identity != endpoint.identity:
            self.identity = endpoint.identity
            self.wave.peaks = deque([0.] * 160, maxlen=160)
            self.wave.update()
            self.last_signal = 0.
            self.wave.setToolTip(endpoint.name)
        muted = endpoint.muted or endpoint.volume == 0
        peak = 0. if muted else endpoint.peak
        self.wave.push(peak)
        if peak >= .0005:
            self.last_signal = time.monotonic()
        active = time.monotonic() - self.last_signal < .8
        message = '系统静音' if muted else ('有信号' if active else '等待输入')
        if self.input.text() != message:
            self.input.setText(message)
            tint(self.input, AMBER if muted else GREEN if active else MUTED)


class OutputInfo(Card):
    """Only display data belonging to the selected Windows endpoint."""
    def __init__(self):
        super().__init__(22)
        self.setMinimumHeight(148)
        row = box(gap=13)
        self.symbol = QLabel()
        self.symbol.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.symbol.setFixedSize(42, 42)
        self.symbol.setStyleSheet('background:#EFF1FC; border-radius:13px;')
        row.addWidget(self.symbol)
        text = box(vertical=True, gap=3)
        self.heading = label('', 12, MUTED)
        self.device = label('', 15, bold=True)
        self.device.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        text.addWidget(self.heading)
        text.addWidget(self.device)
        row.addLayout(text, 1)
        self.settings = Button('声音设置', 'sound', width=112, height=36, radius=11, size=13, style='light')
        row.addWidget(self.settings)
        self.body.addLayout(row, 1)
        self.body.addSpacing(10)
        self.body.addWidget(rule())
        self.body.addSpacing(10)
        self.meter = SignalStrip('输出电平')
        self.body.addWidget(self.meter)
        self.help = label('', 13, MUTED)
        self.help.setWordWrap(True)
        self.help.setMinimumHeight(32)
        self.body.addWidget(self.help)
        self._full_name = ''

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def _elide(self):
        self.device.setText(self.device.fontMetrics().elidedText(
            self._full_name, Qt.TextElideMode.ElideRight, max(50, self.device.width())))

    def present(self, page, endpoint, action):
        live = page.volume_ready
        self.meter.setVisible(live)
        self.help.setVisible(not live)
        self.settings.setVisible(page.route in HEADPHONES)
        self.settings.setEnabled(not action)
        if getattr(self, 'route', None) != page.route:
            self.route = page.route
            self.symbol.setPixmap(icon(page.route, ACCENT, 24).pixmap(24, 24))
        self.heading.setText('Windows 默认播放设备' if live else '目标设备')
        self._full_name = endpoint.name if live else LABELS[page.route]
        self.device.setToolTip(self._full_name)
        self._elide()
        if action:
            hint = '正在等待 Windows 确认播放设备…'
        elif page.waiting:
            hint = '在蓝牙设置中连接这副耳机，连接后会自动切换。'
        elif page.route in HEADPHONES:
            hint = '连接耳机后，点击“重新连接”即可切换。'
        else:
            hint = '请检查显示器连接，并在声音设置中启用该输出。'
        self.help.setText(hint)


class Playback(Card):
    def __init__(self):
        super().__init__(16)
        self.setMinimumHeight(190)
        heading = box()
        heading.addWidget(label('转发延迟', 16, bold=True))
        heading.addStretch()
        self.hint = label('', 12, MUTED)
        heading.addWidget(self.hint)
        self.body.addLayout(heading)
        self.body.addStretch()
        group = box(gap=5)
        self.modes = {}
        for key, ms in MODES.items():
            name = f'{MODE_LABELS[key]}\n{ms} ms'
            button = Button(name, style='mode', width=None, height=59, radius=12, size=13,
                            tip=f'HomePod 播放预留 {ms} 毫秒，转发中切换会重连')
            button.setMinimumWidth(56)
            group.addWidget(button, 1)
            self.modes[key] = button
        self.body.addLayout(group)
        self.body.addStretch()
        self.body.addWidget(rule())
        self.body.addSpacing(10)
        self.meter = SignalStrip('电脑声音')
        self.body.addWidget(self.meter)

    def configure(self, selected, session, locked):
        for key, button in self.modes.items():
            button.configure(button.text(), '', 'active' if selected == key else 'mode')
            button.setEnabled(not locked and session.route == 'homepod')
        actual = session.status.get('scheduled_latency_ms')
        if session.status.get('latency_protection') and actual:
            text = f'稳定保护  {actual:.0f} ms'
        elif session.playing:
            text = f"采集队列  {session.status.get('capture_queue_ms', 0):.0f} ms"
        else:
            text = '播放预留'
        self.hint.setText(text)
