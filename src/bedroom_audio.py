"""Blocking local API. No Qt, UI event loop, background service or open port."""
import asyncio
from dataclasses import asdict
import logging
from pathlib import Path
import time
import uuid

import common
import controller
import playback_output as outputs
from device_setup import save_selection
from latency import MODES, mode_name
from player_model import session_view
from session import ControlError, exclusive, import_profile, legacy_devices, locate


def read_settings(folder):
    data = common.read_json(folder/'settings.json', {})
    if not isinstance(data, dict):
        raise ValueError('settings.json 格式错误。')
    return data


def volume_target(action, value, current, muted, restore):
    if action in ('set', 'adjust'):
        if type(value) is not int:
            raise ValueError('音量必须是整数。')
        if action == 'set' and 0 <= value <= 100:
            return value
        if action == 'adjust' and -100 <= value <= 100:
            return max(0, min(100, current + value))
        raise ValueError('音量或变化量超出范围。')
    if value is not None:
        raise ValueError('静音操作不接受数值。')
    if action == 'mute' or (action == 'toggle' and not muted):
        return 0
    if action in ('unmute', 'toggle'):
        return current or restore
    raise ValueError('未知音量操作。')


class BedroomAudio:
    def __init__(self, data_dir=None):
        self.folder, self.legacy = locate(data_dir)

    def selected(self):
        if self.legacy and not (self.folder/'config.json').exists():
            return {d['id']: d['name'] for d in legacy_devices(self.folder)}
        if not (self.folder/'config.json').exists():
            return {}
        return common.configure_devices(self.folder)[0]

    def snapshot(self, endpoint):
        process = common.current_worker(self.folder)
        status = common.read_json(self.folder/'status.json', {}) if process else {}
        known = self.selected()
        return session_view(status, process.pid if process else None,
                            common.initial_devices(self.folder, known), endpoint.route, known)

    def _endpoint(self):
        try:
            return outputs.sample(self.folder)
        except Exception:
            # Core Audio may have no default render endpoint during a device
            # transition. Keep receiver status readable, never target a native endpoint.
            logging.getLogger('BedroomAudio').debug('endpoint_unavailable', exc_info=True)
            return outputs.Endpoint()

    def status(self, route=None):
        endpoint = self._endpoint()
        view = self.snapshot(endpoint)
        settings = read_settings(self.folder)
        remote = view.status.get('remote_volume') if view.state == 'streaming' else None
        route = route or view.route
        if route not in outputs.LABELS:
            raise ValueError('未知播放设备。')
        if route in outputs.NATIVE and endpoint.route != route:
            raise ControlError('output_changed', '请求的输出不是当前 Windows 播放设备。')
        if route in outputs.NATIVE:
            value, muted = endpoint.volume, endpoint.muted or endpoint.volume == 0
        else:
            value = remote if remote is not None else common.volume_value(settings.get('volume'))
            muted = value == 0
        return dict(state=view.state, pid=view.pid, running=view.running,
                    playing=view.playing, connected=view.connected, configured=bool(view.members),
                    legacy=self.legacy, output=endpoint.route, route=route, volume=value, muted=muted,
                    remote_volume=remote, volume_source='windows' if route in outputs.NATIVE else
                    ('receiver' if remote is not None else 'settings'),
                    latency=view.status.get('latency_mode', mode_name(settings.get('latency_mode'))),
                    scheduled_ms=view.status.get('scheduled_latency_ms'),
                    packets=view.status.get('packets'), error=view.status.get('error', ''),
                    volume_error=view.status.get('volume_error', ''),
                    request=view.status.get('volume_request'))

    def devices(self):
        return [asdict(member) for member in self.snapshot(self._endpoint()).members]

    def receivers(self):
        return asyncio.run(common.list_receivers())

    def outputs(self):
        return outputs.outputs(self.folder)

    def _writable(self):
        if self.legacy:
            raise ControlError('legacy', '旧版会话仅支持查询、调音、停止和导入，请先退出旧版再切换。')
        self.folder.mkdir(parents=True, exist_ok=True)

    def configure(self, first, second):
        with exclusive(self.folder):
            self._writable()
            if common.current_worker(self.folder):
                raise ControlError('running', '请先停止转发再更换音箱。')
            def record(item):
                return dict(id=item, name='HomePod ' + item[-4:]) if isinstance(item, str) else item
            return save_selection(self.folder, record(first), record(second))

    def migrate(self, source=None):
        target = common.data_dir() if self.legacy else self.folder
        with exclusive(target):
            if common.current_worker(target):
                raise ControlError('running', '目标目录正在转发。')
            return import_profile(target, Path(source) if source else None)

    def bind(self, route, identity=None):
        with exclusive(self.folder):
            self._writable()
            outputs.bind(self.folder, route, identity or outputs.sample(self.folder).identity)
            return {'bound': route}

    def refresh(self, force=True):
        with exclusive(self.folder, 'discovery'):
            self._writable()
            return controller.refresh(self.folder, force)

    def repair(self):
        from network import repair_network
        self._writable()
        return repair_network(self.folder)

    def check_output(self, route):
        return outputs.require_output(route, self.folder)

    def cancel_test(self, cancelled):
        controller.cancel_test(cancelled)

    def test(self, cancelled):
        self._writable()
        controller.play_test(self.folder, cancelled)

    def transition(self, action, wait=0):
        if type(wait) not in (int, float) or not 0 <= wait <= 300:
            raise ValueError('等待时间应在 0 至 300 秒之间。')
        if action not in ('start', 'restart', 'stop', 'homepod', *outputs.NATIVE):
            raise ValueError('未知操作或播放设备。')
        with exclusive(self.folder):
            if action != 'stop' or not self.legacy:
                self._writable()
            if action == 'stop':
                controller.stop(self.folder)
                return {'state': 'stopped'}
            if action in outputs.NATIVE:
                controller.use_native(self.folder, action)
                return {'output': action, 'state': 'stopped'}
            operation = {'start': controller.start, 'restart': controller.restart,
                         'homepod': controller.use_homepod}[action]
            pid = operation(self.folder)
        # Never block a concurrent stop behind a receiver handshake.
        deadline = time.monotonic() + wait
        while True:
            status = self.status()
            if not status['running'] or status['pid'] != pid:
                raise ControlError('worker_changed', '转发进程已退出或被替换。')
            if not wait or (status['state'] == 'streaming' and status['connected']):
                return status
            if time.monotonic() >= deadline:
                raise ControlError('timeout', '等待转发超时，进程可能仍在重连。', pid=pid)
            time.sleep(.15)

    def latency(self, mode):
        if mode not in MODES:
            raise ValueError('未知延迟模式。')
        with exclusive(self.folder):
            self._writable()
            settings = read_settings(self.folder)
            changed = mode_name(settings.get('latency_mode')) != mode
            settings['latency_mode'] = mode
            common.write_json(self.folder/'settings.json', settings)
            if changed and common.current_worker(self.folder):
                controller.restart(self.folder)
            return {'latency': mode, 'requested_ms': MODES[mode]}

    def volume(self, action='get', value=None, *, route=None, identity=None, timeout=7):
        if action == 'get':
            if value is not None:
                raise ValueError('get 不接受数值。')
            return self.status(route)
        if route is not None and route not in outputs.LABELS:
            raise ValueError('未知播放设备。')
        if type(timeout) not in (float, int) or not 0 < timeout <= 60:
            raise ValueError('回执超时时间必须大于 0 且不超过 60 秒。')
        with exclusive(self.folder):
            endpoint = self._endpoint()
            view = self.snapshot(endpoint)
            route = route or view.route
            settings = read_settings(self.folder)
            if route in outputs.NATIVE:
                self._writable()
                if route != endpoint.route or (identity and identity != endpoint.identity):
                    raise ControlError('output_changed', '播放设备已变化。')
                return self._native(action, value, endpoint, settings)
            if view.running and (view.state != 'streaming' or not view.connected):
                raise ControlError('not_ready', '尚未收到有效的播放反馈，未调整音量。')
            if self.legacy and not view.running:
                raise ControlError('worker_changed', '旧版转发已退出。')
            if not self.legacy:
                self._writable()
            current = common.volume_value(view.status.get('remote_volume', settings.get('volume')))
            restored = current or common.volume_value(settings.get('unmuted_volume')) or 35
            target = volume_target(action, value, current, current == 0, restored)
            request = None
            if view.running:
                request = self._send(view.status['pid'], view.status.get('stream_id'), target, timeout)
            settings.update(volume=target, unmuted_volume=target or restored)
            common.write_json(self.folder/'settings.json', settings)
            return dict(route='homepod', volume=target, muted=target == 0, request=request,
                        receipt='confirmed' if request else 'saved')

    def _send(self, pid, stream_id, target, timeout):
        token = uuid.uuid4().hex
        command = dict(volume=target, request=token, pid=pid, stream_id=stream_id, expires=time.time()+timeout)
        common.write_json(self.folder/'volume.json', command)
        deadline = time.monotonic() + timeout
        while True:
            current = common.current_worker(self.folder)
            if not current or current.pid != pid:
                raise ControlError('worker_changed', '转发进程已退出或被替换。', request=token)
            status = common.read_json(self.folder/'status.json', {})
            if stream_id and status.get('stream_id', stream_id) != stream_id:
                raise ControlError('worker_changed', '接收会话已更换。', request=token)
            if (status.get('pid') == pid and status.get('volume_request') == token
                    and common.display_state(status, True) == 'streaming'):
                if status.get('volume_error') or status.get('remote_volume') != target:
                    raise ControlError('rejected', status.get('volume_error') or '回执音量不匹配。', request=token)
                return token
            if common.read_json(self.folder/'volume.json', {}).get('request') != token:
                raise ControlError('superseded', '指令已被其他客户端替换。', request=token)
            if time.monotonic() >= deadline:
                raise ControlError('timeout', '音箱未及时确认，请重新查询状态。', request=token)
            time.sleep(.045)

    def _native(self, action, value, endpoint, settings):
        route = endpoint.route
        previous = settings.get('last_native', {})
        restored = common.volume_value(previous.get(endpoint.identity), 25) or 25
        target = volume_target(action, value, endpoint.volume, endpoint.muted or not endpoint.volume, restored)
        mute = action == 'mute' or (action == 'toggle' and target == 0)
        with outputs.windows_audio() as audio:
            outputs.set_native_volume(audio.GetSpeakers(), route, endpoint.identity, target, mute, self.folder)
            actual = outputs.read_endpoint(audio.GetSpeakers(), self.folder)
        if (actual.identity != endpoint.identity or actual.muted != mute
                or (not mute and abs(actual.volume - target) > 1)):
            raise ControlError('rejected', 'Windows 未确认音量或设备已切换。')
        previous[actual.identity] = actual.volume or endpoint.volume or restored
        settings['last_native'] = previous
        common.write_json(self.folder/'settings.json', settings)
        return dict(route=route, volume=actual.volume, muted=actual.muted or not actual.volume, receipt='confirmed')
