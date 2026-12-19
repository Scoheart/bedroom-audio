"""Bedroom Audio application shell. Audio sending stays in a separate process."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
import sys
import threading
import time

import common
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QApplication, QFrame, QLayout, QMainWindow,
                               QMessageBox, QScrollArea, QWidget)

from panels import Sidebar, Hero, Notice, OutputInfo, Playback, Receivers
from playback_output import HEADPHONES, LABELS, NATIVE, OutputMonitor
from player_model import device_page
from bedroom_audio import read_settings
from latency import mode_name
from tasks import Tasks
from volume_control import VolumeCard
from widgets import box, font


class Dashboard(QWidget):
    def __init__(self, members):
        super().__init__()
        outer = box(self)
        self.sidebar = Sidebar()
        outer.addWidget(self.sidebar)
        scroll = QScrollArea()
        outer.addWidget(scroll, 1)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setObjectName('canvas')
        scroll.setStyleSheet("""
            QScrollArea#canvas, QWidget#page {background:#F3F5F9;}
            QScrollBar:vertical {background:transparent; width:9px; margin:4px 1px;}
            QScrollBar::handle:vertical {background:#C9CDDD; border-radius:4px; min-height:42px;}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0;}
        """)
        page = QWidget()
        page.setObjectName('page')
        center = box(page)
        center.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.content = QWidget()
        self.content.setMaximumWidth(1000)
        center.addStretch()
        center.addWidget(self.content, 1000)
        center.addStretch()
        column = box(self.content, vertical=True, margins=(20, 20, 20, 20), gap=14)
        self.hero = Hero()
        self.alert = Notice()
        self.volume = VolumeCard()
        self.receivers = Receivers(members)
        self.playback = Playback()
        self.output = OutputInfo()
        column.addWidget(self.hero, 3)
        column.addWidget(self.alert)
        column.addWidget(self.volume)
        self.pair = QWidget()
        bottom = box(self.pair, gap=14)
        bottom.addWidget(self.receivers, 46)
        bottom.addWidget(self.playback, 54)
        column.addWidget(self.pair, 2)
        column.addWidget(self.output, 2)
        scroll.setWidget(page)
        self.scroll = scroll
        self.last_route = None

    def present(self, page, locked):
        self.sidebar.select(page, locked)
        self.pair.setVisible(page.airplay)
        self.output.setVisible(not page.airplay)
        self.volume.setVisible(page.volume_ready)
        if self.last_route != page.route:
            self.scroll.verticalScrollBar().setValue(0)
            self.last_route = page.route


class BedroomWindow(QMainWindow):
    def __init__(self, api):
        super().__init__()
        self.api = api
        self.folder = api.folder
        self.jobs = Tasks(api)
        self.monitor = OutputMonitor(self.folder)
        self.closing = False
        self.cancel_tone = threading.Event()
        self.notice = ''
        self.dismissed = ''
        self.change = None
        self.wait_until = self.next_check = 0.
        self.wait_route = None
        self.preview = None
        self.loading = True
        self.starting = time.monotonic()
        self.bluetooth_hint = False
        self.view = self._snapshot()
        self.setWindowTitle(common.TITLE)
        self.setWindowIcon(QIcon(str(common.RESOURCE/'bedroom.ico')))
        self.setMinimumSize(884, 504)
        available = self.screen().availableGeometry()
        self.resize(min(974, available.width()-32), min(664, available.height()-48))
        self.ui = Dashboard(self.view.members)
        self.setCentralWidget(self.ui)
        self._bind()
        self.monitor.start()
        self.page = device_page(self.view, self.monitor.sample)
        self.ui.content.hide()
        self.ui.sidebar.setEnabled(False)
        self.poll.setInterval(60)

    def _snapshot(self):
        self.settings = read_settings(self.folder)
        self.mode = mode_name(self.settings.get('latency_mode'))
        return self.api.snapshot(self.monitor.sample)

    def _bind(self):
        ui = self.ui
        ui.sidebar.routes['homepod'].clicked.connect(lambda: self._select_homepod())
        for route in NATIVE:
            ui.sidebar.routes[route].clicked.connect(lambda checked=False, key=route: self._switch(key))
        for route, action in ui.sidebar.bind_outputs.items():
            action.triggered.connect(lambda checked=False, key=route: self._bind_output(key))
        ui.sidebar.bluetooth.triggered.connect(self._bluetooth)
        ui.sidebar.logs.triggered.connect(self._logs)
        ui.sidebar.sound.triggered.connect(self._settings)
        ui.sidebar.repair.triggered.connect(self._repair)
        ui.hero.main.clicked.connect(self._main_action)
        ui.hero.test.clicked.connect(self._secondary_action)
        ui.output.settings.clicked.connect(self._settings)
        ui.receivers.refresh.clicked.connect(lambda: self._scan(True))
        for row in ui.receivers.rows:
            row.permission.clicked.connect(self._repair)
        ui.alert.action.clicked.connect(self._notice_action)
        ui.alert.dismiss.clicked.connect(self._dismiss)
        ui.volume.edited.connect(self._volume_edit)
        ui.volume.committed.connect(self._flush)
        ui.volume.toggle.connect(self._mute)
        ui.volume.adjusted.connect(self._nudge)
        for key, btn in ui.playback.modes.items():
            btn.clicked.connect(lambda checked=False, key=key: self._mode(key))
        self.write_timer = QTimer(self)
        self.write_timer.setSingleShot(True)
        self.write_timer.timeout.connect(self._flush)
        self.poll = QTimer(self)
        self.poll.timeout.connect(self._poll)
        self.poll.start(350)
        self.meter = QTimer(self)
        self.meter.timeout.connect(self._sample)
        self.meter.start(80)
        self.discovery = QTimer(self)
        self.discovery.timeout.connect(self._scan)
        self.discovery.start(15000)

    def _scan(self, force=False):
        if self.page.airplay and not self.loading and not self.closing and (force or self.view.needs_scan):
            self.jobs.scan(force)
            self._paint_state()

    def _select_homepod(self):
        self._cancel_wait()
        self.preview = None
        self.notice = ''
        if self.view.playing:
            if self.view.connected < len(self.view.members):
                self._switch('restart')
            else:
                self._paint_state()
            return
        self._switch('homepod')

    def _switch(self, action):
        if self.jobs.action or self.closing:
            return
        self._cancel_wait()
        self.preview = None
        self.notice = self.dismissed = ''
        if (action in NATIVE and not self.view.running and self.view.route == action
                and self.monitor.sample.route == action):
            self._paint_state()
            return
        self._flush()
        self._cancel_test()
        self.jobs.transition(action)
        self._paint_state()

    def _secondary_action(self):
        if self.page.waiting:
            self._cancel_wait()
            self.preview = None
            self._paint_state()
        elif 'test' in self.jobs.active:
            self._cancel_test()
        elif not self.page.airplay and not self.page.volume_ready:
            self._switch(self.page.route)
        elif self.page.can_test:
            self._test()

    def _main_action(self):
        if self.page.route in HEADPHONES:
            self._bluetooth()
        elif self.page.route == 'wired':
            self._settings()
        elif self.view.state == 'unresponsive':
            self._switch('restart')
        else:
            self._switch('stop' if self.view.running else 'homepod')

    def _mode(self, key):
        if self.mode == key or self.jobs.action or not self.page.airplay:
            return
        self._flush()
        self.jobs.mode(key)
        self._paint_state()

    def _volume_edit(self, value):
        endpoint = self.monitor.sample
        if not self.page.volume_ready or self.page.route != self.view.route:
            return
        if not self.page.airplay and endpoint.route != self.page.route:
            return
        self.change = (self.page.route, endpoint.identity, value)
        if not self.write_timer.isActive():
            self.write_timer.start(120)

    def _flush(self):
        self.write_timer.stop()
        if self.change is None:
            return
        route, identity, value = self.change
        self.change = None
        self.jobs.volume(route, identity, 'set', value)

    def _nudge(self, delta):
        self._flush()
        self.jobs.volume(self.view.route, self.monitor.sample.identity, 'adjust', delta)

    def _mute(self):
        self._flush()
        self.jobs.volume(self.view.route, self.monitor.sample.identity, 'toggle')
        self._paint_state()

    def _show_volume(self, locked):
        panel, view = self.ui.volume, self.view
        endpoint = self.monitor.sample
        native = not self.page.airplay
        panel.heading.setText('播放音量' if native else '音箱音量')
        ready = native or not view.running or bool(view.connected)
        panel.setEnabled(not locked and self.page.volume_ready and ready)
        if not self.page.volume_ready:
            panel.note.setText('')
            return
        if self.change is not None or panel.slider.isSliderDown():
            return
        if self.jobs.volumes:
            panel.note.setText('正在应用…')
            return
        if native:
            if endpoint.route != view.route:
                return
            panel.display(endpoint.volume, endpoint.muted or endpoint.volume == 0)
            panel.note.setText('Windows  ·  ' + LABELS[view.route])
            panel.note.setToolTip(endpoint.name)
            return
        value = common.volume_value(view.status.get('remote_volume', self.settings.get('volume')))
        panel.display(value, value == 0)
        note = '' if ready else '等待音箱连接'
        if not view.running:
            note = '启动时应用'
        elif view.status.get('volume_error'):
            note = '音箱未确认'
        panel.note.setText(note)
        panel.note.setToolTip(view.status.get('volume_error') or '单独控制 HomePod，保留电脑的音量设置')

    def _repair(self):
        if self.jobs.action or self.closing:
            return
        self._cancel_wait()
        self.notice = '正在核对音箱地址，请在 Windows 提示中确认网络许可。'
        self.dismissed = ''
        self.jobs.repair()
        self._paint_state()

    def _test(self):
        if not self.page.can_test:
            return
        if self.view.route != self.monitor.sample.route:
            return
        self.cancel_tone = threading.Event()
        self.jobs.test(self.cancel_tone)
        self._paint_state()

    def _cancel_test(self):
        if 'test' in self.jobs.active:
            self.api.cancel_test(self.cancel_tone)

    def _settings(self):
        os.startfile('ms-settings:sound')

    def _bluetooth(self):
        os.startfile('ms-settings:bluetooth')

    def _bind_output(self, route):
        endpoint = self.monitor.sample
        if self.jobs.action or self.closing:
            return
        label = LABELS[route]
        if not endpoint.identity or endpoint.route not in (None, route):
            self._cancel_wait()
            self.notice = f'请先在 Windows 声音设置中选择 {label} 的立体声输出。'
            return
        if QMessageBox.question(self, f'绑定 {label}',
                                f'将“{endpoint.name}”设为 {label} 吗？',
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self._cancel_wait()
        try:
            self.api.bind(route, endpoint.identity)
            self.monitor.refresh.set()
            self.notice = ''
            self._switch(route)
        except Exception as error:
            self.notice = str(error)

    def _notice_action(self):
        if self.bluetooth_hint:
            self._bluetooth()
        elif self.ui.alert.opens_settings:
            self._settings()
        else:
            self._repair()

    def _cancel_wait(self):
        if self.bluetooth_hint:
            self.notice = ''
        self.wait_until = 0.
        self.wait_route = None
        self.bluetooth_hint = False

    def _check_wait(self):
        if not self.wait_until or self.closing:
            return
        now = time.monotonic()
        if now >= self.wait_until:
            name = LABELS[self.wait_route]
            self.preview = self.wait_route
            self._cancel_wait()
            self.notice = f'已停止等待。连接后可再次选择 {name}。'
            self.bluetooth_hint = True
        elif now >= self.next_check:
            self.jobs.check_headphones(self.wait_route)
            self.next_check = now + 1.5

    def _logs(self):
        path = self.folder / 'audio.log'
        if not path.exists():
            path.touch()
        os.startfile(str(path))

    def _dismiss(self):
        self._cancel_wait()
        self.dismissed = self.ui.alert.message.text()
        self.notice = ''
        self.ui.alert.hide()

    def _sample(self):
        endpoint, page = self.monitor.sample, self.page
        if not page.volume_ready or endpoint.route != page.route:
            return
        meter = self.ui.playback.meter if page.airplay else self.ui.output.meter
        meter.sample(endpoint)

    def _paint_state(self):
        ui, view, jobs = self.ui, self.view, self.jobs
        endpoint = self.monitor.sample
        page = device_page(view, endpoint, jobs.action, self.wait_route, self.preview)
        self.page = page
        locked = bool(jobs.action) or self.closing
        repairing = 'repair' in jobs.active
        ui.present(page, locked)
        ui.sidebar.repair.setEnabled(not repairing and not locked)
        ui.hero.render_session(page, view, endpoint, jobs.action, 'test' in jobs.active, locked)
        error, permission = '', False
        if page.airplay:
            for row, member in zip(ui.receivers.rows, view.members):
                row.present(member, jobs.uncovered)
                row.permission.setEnabled(not repairing and not locked)
            scanning = 'scan' in jobs.active
            ui.receivers.refresh.setEnabled(not scanning and not self.closing)
            ui.receivers.refresh.setToolTip('正在搜索…' if scanning else '重新搜索卧室音箱')
            ui.playback.configure(self.mode, view, locked)
            permission = view.status.get('needs_network_permission', False)
            error = view.status.get('error', '')
            if permission:
                error = '未收到音箱的校时回复，请检查网络许可。'
            elif view.state == 'streaming' and endpoint.muted and endpoint.route == 'homepod':
                error = 'Windows 输出已静音，请在系统声音设置中取消静音。'
            elif view.state == 'streaming' and view.status.get('volume_error'):
                error = '音箱未确认音量调整。' + view.status.get('volume_error')
        else:
            ui.output.present(page, endpoint, jobs.action)
        self._show_volume(locked)
        message = (self.notice or error).strip()
        if message == self.dismissed:
            message = ''
        if not error and not self.notice:
            self.dismissed = ''
        ui.alert.display(message, permission and not repairing and not locked,
                         '声音设置' in message, self.bluetooth_hint)

    def _poll(self):
        was_loading = self.loading
        if self.loading:
            if not self.monitor.sample.identity and time.monotonic() - self.starting < 1.5 and not self.closing:
                return
            self.loading = False
            self.poll.setInterval(300)
            self.ui.sidebar.setEnabled(True)
        for result in self.jobs.complete():
            if result.name in self.jobs.controls:
                self.monitor.refresh.set()
                self.notice = result.error
                if result.name in NATIVE:
                    self.preview = result.name
                if result.headphones_offline and not self.closing:
                    self.preview = None
                    self.notice = ''
                    self.bluetooth_hint = True
                    self.wait_route = result.name
                    self.wait_until = time.monotonic() + 120
                    self.next_check = time.monotonic() + 1.5
            elif result.name.startswith('check_'):
                target = result.name.removeprefix('check_')
                if (target == self.wait_route and time.monotonic() < self.wait_until
                        and not self.closing and not result.headphones_offline):
                    self._cancel_wait()
                    if result.error:
                        self.notice = result.error
                    else:
                        self._switch(target)
            elif result.name in ('repair', 'scan') and not self.page.airplay:
                continue
            elif result.name == 'repair':
                self.notice = result.error
                if not result.error:
                    self._scan(True)
            elif result.error and not self.closing:
                self.notice = result.error
        before = self.view
        self.view = self._snapshot()
        if self.closing:
            if not self.jobs.action and not self.jobs.volumes:
                self.close()
            return
        if self.preview == self.view.route:
            self.preview = None
            self.notice = ''
        if before.running and not self.view.running and not self.jobs.action and self.page.airplay:
            last = common.read_json(self.folder/'status.json', {})
            if last.get('state') not in ('stopped', 'stopping'):
                self.notice = '转发进程已退出，请重新启动转发或查看日志。'
        if before.route != self.view.route:
            self._flush()
            self.ui.volume.cancel_edit()
            self._cancel_test()
            if self.view.route in NATIVE and self.wait_route in (None, self.view.route):
                self._cancel_wait()
                if not self.jobs.action and self.preview and self.preview == self.page.route:
                    self.preview = None
                    self.notice = ''
            elif (before.route in NATIVE and not self.view.running and not self.jobs.action
                  and self.view.route not in NATIVE and not self.wait_route and not self.preview):
                self.preview = before.route
        self._check_wait()
        self._paint_state()
        if was_loading:
            self.ui.content.show()
            self._scan()

    def closeEvent(self, event):
        if not self.closing:
            self.closing = True
            self._flush()
            self._cancel_test()
            self.discovery.stop()
            self.meter.stop()
        if self.jobs.action or self.jobs.volumes:
            event.ignore()
            self.hide()
            return
        self.jobs.commands.shutdown(wait=False)
        self.poll.stop()
        self.monitor.close()
        self.monitor.join(timeout=.5)
        event.accept()
        QApplication.quit()


def run(api, resume=False, configure=False):
    folder = api.folder
    log = RotatingFileHandler(folder/'interface-error.log', maxBytes=512*1024, backupCount=1,
                              encoding='utf8', delay=True)
    log.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    logging.getLogger().addHandler(log)
    sys.excepthook = lambda *exc: logging.error('Desktop error', exc_info=exc)
    app = QApplication([sys.argv[0]])
    app.setApplicationName('Bedroom Audio')
    app.setStyle('Fusion')
    app.setFont(font(14))
    app.setStyleSheet('QToolTip {background:#20243B; color:white; border:0; padding:6px;}')
    try:
        needs_setup = configure or not api.selected()
    except ValueError:
        needs_setup = True
    if needs_setup:
        from setup_dialog import select_pair
        if not select_pair(api):
            return 0
    window = BedroomWindow(api)
    window.show()
    if resume:
        QTimer.singleShot(0, window._select_homepod)
    return app.exec()
