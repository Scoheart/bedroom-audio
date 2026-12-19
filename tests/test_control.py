"""End-to-end session contract. Every mutation is confined to a fake device or temp folder."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock, AsyncMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
from bedroom_audio import BedroomAudio, ControlError
import common
import controller
import playback_output as outputs
import session

LEFT, RIGHT = 'AABBCCDDEE01', 'AABBCCDDEE02'
CLI = [os.environ['BEDROOM_TEST_EXE']] if os.environ.get('BEDROOM_TEST_EXE') else [sys.executable, str(ROOT/'src/cli.py')]


class LocalSession(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='测试 audio ')
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.mode = self.folder/'fixture'
        self.mode.write_text('normal')
        self.api = BedroomAudio(self.folder)
        self.api.configure(LEFT, RIGHT)
        self.endpoint = outputs.Endpoint('digital', 'S/PDIF', 'homepod')
        self.enterContext(patch.object(outputs, 'sample', side_effect=lambda _: self.endpoint))
        self.require = self.enterContext(patch.object(outputs, 'require_output', return_value='digital'))
        self.activate = self.enterContext(patch.object(outputs, 'activate'))
        self.enterContext(patch.object(controller, 'command', side_effect=lambda folder: [
            sys.executable, str(ROOT/'tests/fake/app.py'), '--worker', '--data-dir', str(folder)]))
        self.addCleanup(self.stop_fixture)

    def stop_fixture(self):
        if common.current_worker(self.folder):
            self.api.transition('stop')

    def cli(self, *args, lines=None, code=0):
        process = subprocess.run([*CLI, '--data-dir', str(self.folder), *args], input=lines,
                                 capture_output=True, encoding='utf8', timeout=35)
        self.assertEqual(process.returncode, code, process.stdout + process.stderr)
        if lines is None:
            return json.loads(process.stdout)
        return [json.loads(line) for line in process.stdout.splitlines()]

    def test_start_race_shared_session_stop_and_restart(self):
        with ThreadPoolExecutor(3) as pool:
            statuses = list(pool.map(lambda _: self.api.transition('start', wait=3), range(3)))
        self.assertEqual(len({s['pid'] for s in statuses}), 1)
        pid = statuses[0]['pid']
        self.assertEqual(self.cli('status')['result']['pid'], pid)
        self.assertEqual(self.api.status()['connected'], 2)
        self.assertEqual(self.require.call_count, 1)
        self.assertNotEqual(self.api.transition('restart', wait=3)['pid'], pid)
        self.assertTrue(self.cli('stop')['ok'])
        self.assertFalse(self.api.status()['running'])
        self.assertEqual(self.api.transition('stop')['state'], 'stopped')

    def test_offscreen_desktop_shares_worker_and_close_detaches(self):
        with patch.dict(os.environ, {'QT_QPA_PLATFORM': 'offscreen'}):
            from PySide6.QtWidgets import QApplication
            import desktop
            app = QApplication.instance() or QApplication([])
            monitor = Mock(sample=self.endpoint)
            before = self.api.transition('start', wait=3)
            with patch.object(desktop, 'OutputMonitor', return_value=monitor), \
                 patch.object(self.api, 'refresh', return_value=[]):
                window = desktop.BedroomWindow(self.api)
                try:
                    window.show()
                    window._poll()
                    app.processEvents()
                    self.assertEqual(window.ui.volume.slider.value(), 50)
                    self.cli('volume', 'set', '36', '--route', 'homepod')
                    window._poll()
                    self.assertEqual(window.ui.volume.slider.value(), 36)
                    window.ui.volume.up.click()
                    deadline = time.monotonic() + 3
                    while window.jobs.volumes and time.monotonic() < deadline:
                        time.sleep(.05)
                        window._poll()
                    self.assertEqual(self.api.status()['volume'], 41)
                finally:
                    window.close()
                    app.processEvents()
                self.assertEqual(self.api.status()['pid'], before['pid'])

    def test_latency_restarts_only_when_changed_and_running(self):
        self.api.latency('low')
        self.assertFalse(self.api.status()['running'])
        before = self.api.transition('start', wait=3)
        self.api.latency('low')
        self.assertEqual(self.api.status()['pid'], before['pid'])
        self.api.latency('stable')
        self.assertNotEqual(self.api.status()['pid'], before['pid'])
        self.assertEqual(self.api.status()['latency'], 'stable')

    def test_concurrent_independent_clients_no_lost_deltas(self):
        self.api.transition('start', wait=3)
        def run(i):
            if i % 2:
                return self.cli('volume', 'adjust', '+1', '--route', 'homepod')['result']
            return BedroomAudio(self.folder).volume('adjust', 1, route='homepod')
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(run, range(10)))
        self.assertEqual(sorted(r['volume'] for r in results), list(range(51, 61)))
        self.assertEqual(len({r['request'] for r in results}), 10)
        self.assertTrue(all(r['receipt'] == 'confirmed' for r in results))
        self.assertEqual(self.api.status()['remote_volume'], 60)
        self.assertEqual(common.read_json(self.folder/'settings.json')['volume'], 60)

    def test_mute_restore_and_json_lines(self):
        self.api.transition('start', wait=3)
        self.api.volume('set', 37)
        replies = self.cli('api', lines=(
            '{"command":"mute","id":1,"route":"homepod"}\n'
            'bad json\n{"command":"invalid"}\n'
            '{"command":"unmute","id":2,"route":"homepod"}\n'))
        self.assertEqual(replies[0]['id'], 1)
        self.assertEqual(replies[0]['result']['volume'], 0)
        self.assertFalse(replies[1]['ok'] or replies[2]['ok'])
        self.assertEqual(replies[3]['result']['volume'], 37)
        self.assertEqual(self.api.volume('adjust', 95)['volume'], 100)
        self.assertEqual(self.api.volume('adjust', -100)['volume'], 0)
        self.assertEqual(self.api.volume('toggle')['volume'], 100)

    def test_failures_never_confirm_or_save(self):
        self.api.transition('start', wait=3)
        for mode, code in [('reject', 'rejected'), ('wrong', 'rejected'), ('overwrite', 'superseded'),
                           ('silent', 'timeout'), ('reconnect', 'worker_changed'), ('exit', 'worker_changed')]:
            with self.subTest(mode=mode):
                self.mode.write_text(mode)
                with self.assertRaises(ControlError) as error:
                    self.api.volume('set', 15, timeout=.45)
                self.assertEqual(error.exception.code, code)
                self.assertTrue(error.exception.details['request'])
                self.assertFalse((self.folder/'settings.json').exists())

    def test_unavailable_windows_endpoint_does_not_hide_receiver_status(self):
        self.api.transition('start', wait=3)
        with patch.object(outputs, 'sample', side_effect=OSError('offline')):
            status = self.api.status()
            self.assertIsNone(status['output'])
            self.assertEqual(status['connected'], 2)
            self.assertEqual([item['id'] for item in self.api.devices()], [LEFT, RIGHT])
            with self.assertRaises(ControlError):
                self.api.volume('set', 8, route='wired')

    def test_stopped_preset_never_claims_remote_confirmation(self):
        self.assertEqual(self.api.volume('set', 21)['receipt'], 'saved')
        self.assertIsNone(self.api.status()['remote_volume'])
        self.assertFalse((self.folder/'volume.json').exists())
        self.assertEqual(self.api.transition('start', wait=3)['remote_volume'], 21)
        self.mode.write_text('silent')
        result = self.cli('mute', '--route', 'homepod', '--timeout', '.3', code=3)
        self.assertEqual(result['error']['code'], 'timeout')
        self.assertEqual(self.cli('volume', 'set', '105', '--route', 'homepod', code=2)['error']['code'], 'invalid')

    def test_no_qt_import_for_headless_actions(self):
        script = """import sys
sys.path.insert(0, 'src')
sys.modules['PySide6'] = sys.modules['tkinter'] = None
from bedroom_audio import BedroomAudio
a = BedroomAudio(sys.argv[1])
assert not a.status()['running']
assert len(a.devices()) == 2
assert a.volume('set', 1, route='homepod')['receipt'] == 'saved'
assert not any(k.startswith('PySide6.') or k == 'desktop' for k in sys.modules)
"""
        subprocess.run([sys.executable, '-c', script, str(self.folder)], check=True, cwd=ROOT, timeout=10)

    def test_refuse_wrong_pid_expired_status_and_reconfiguration(self):
        status = self.api.transition('start', wait=3)
        with self.assertRaises(ControlError):
            self.api.configure(LEFT, RIGHT)
        from player_model import session_view
        live = common.read_json(self.folder/'status.json')
        for pid, now in [(status['pid'] + 1, time.time()), (status['pid'], time.time()+60)]:
            view = session_view(live, pid, [], 'homepod', self.api.selected(), now)
            self.assertFalse(view.playing)
            self.assertEqual(view.connected, 0)
        self.assertIsNone(common.worker_process(status['pid'], self.folder/'other'))

    def test_native_readback_mute_and_endpoint_change(self):
        device = Mock(id='first', FriendlyName='AirPods Pro')
        volume = device.EndpointVolume
        volume.GetMasterVolumeLevelScalar.return_value = .42
        volume.GetMute.return_value = False
        volume.SetMute.side_effect = lambda value, _: setattr(volume.GetMute, 'return_value', value)
        volume.SetMasterVolumeLevelScalar.side_effect = lambda value, _: setattr(
            volume.GetMasterVolumeLevelScalar, 'return_value', value)
        audio = SimpleNamespace(GetSpeakers=lambda: device)
        with patch.object(outputs, 'windows_audio', side_effect=lambda: nullcontext(audio)):
            self.endpoint = outputs.read_endpoint(device, self.folder)
            self.assertTrue(self.api.volume('mute')['muted'])
            self.endpoint = outputs.read_endpoint(device, self.folder)
            self.assertEqual(self.api.volume('unmute')['volume'], 42)
            self.assertEqual(self.api.volume('adjust', 3)['volume'], 45)
            device.id = 'second'
            before = volume.SetMute.call_count
            with self.assertRaises(RuntimeError):
                self.api.volume('set', 20)
            self.assertEqual(volume.SetMute.call_count, before)

    def test_missing_output_preserves_stream_and_switch_failure_rolls_back(self):
        self.api.transition('start', wait=3)
        self.require.side_effect = outputs.AirPodsOffline('offline')
        with self.assertRaises(outputs.AirPodsOffline):
            self.api.transition('airpods')
        self.assertTrue(self.api.status()['running'])
        self.require.side_effect = None
        self.activate.side_effect = RuntimeError('switch failed')
        with self.assertRaises(RuntimeError):
            self.api.transition('wired')
        self.assertTrue(self.api.status()['running'])

    def test_stereo_selection_and_profile_import(self):
        new = self.folder/'new'
        common.write_json(self.folder/'settings.json', {'volume': 41, 'unrelated': 'ignored'})
        session.import_profile(new, self.folder)
        self.assertEqual(BedroomAudio(new).status()['volume'], 41)
        self.assertNotIn('unrelated', common.read_json(new/'settings.json'))
        self.assertFalse((new/'worker.json').exists())
        with self.assertRaises(ControlError):
            session.import_profile(new, self.folder)

    def test_migrate_newest_settings_and_bindings_only_for_same_pair(self):
        actual = self.folder/'actual'
        target = self.folder/'target'
        actual.mkdir()
        BedroomAudio(actual).configure(LEFT, RIGHT)
        common.write_json(self.folder/'settings.json', {'volume': 20})
        os.utime(self.folder/'settings.json', (100000, 100000))
        common.write_json(actual/'settings.json', {'volume': 47})
        common.write_json(self.folder/'airpods.json', {'endpoint_id': 'test', 'other': 'private'})
        with patch.object(session, 'legacy_path', return_value=self.folder), \
             patch.object(session, 'physical_view', return_value=actual):
            BedroomAudio(target).migrate()
            self.assertEqual(common.read_json(target/'settings.json')['volume'], 47)
            self.assertEqual(common.read_json(target/'airpods.json'), {'endpoint_id': 'test', 'device_name': ''})
            BedroomAudio(actual).configure(LEFT, 'AABBCCDDEE03')
            with self.assertRaises(ControlError):
                BedroomAudio(self.folder/'other').migrate()

    def test_windows_virtualized_legacy_profile_requires_matching_pid(self):
        self.assertTrue(common.same_folder(Path(r'C:\local\Example'), Path(r'\\localhost\C$\local\Example')))
        process = SimpleNamespace(info={'name': 'BedroomAudio.exe'}, pid=123)
        with patch.object(session.psutil, 'process_iter', return_value=[process]), \
             patch.object(common, 'worker_process', return_value=process), \
             patch.object(session, 'legacy_path', return_value=self.folder/'stale'), \
             patch.object(session, 'physical_view', return_value=self.folder), \
             patch.object(common, 'current_worker', side_effect=lambda f: process if f == self.folder else None):
            with self.assertRaises(ControlError):
                session.locate()
            common.write_json(self.folder/'status.json', {'pid': process.pid})
            self.assertEqual(session.locate(), (self.folder, True))


class ReceiverTests(unittest.IsolatedAsyncioTestCase):
    async def test_failure_waits_for_both_receivers(self):
        from engine import apply_all
        first = SimpleNamespace(audio=SimpleNamespace(set_volume=AsyncMock(side_effect=OSError())))
        second = SimpleNamespace(audio=SimpleNamespace(set_volume=AsyncMock()))
        with self.assertRaises(OSError):
            await apply_all([first, second], {'volume': 12})
        second.audio.set_volume.assert_awaited_once_with(12)

    async def test_single_online_member_and_true_cluster_primary(self):
        import cluster
        devices = [dict(id=key, address=f'192.0.2.{i}', reachable=True, pair_id='pair',
                        airplay={'psi': key}, leader=True) for i, key in enumerate((LEFT, RIGHT), 1)]
        with patch.object(cluster, 'read_cluster', AsyncMock(return_value={
                'cluster_id': 'pair', 'cluster_leader_uid': RIGHT})):
            target, _ = await cluster.resolve_receiver(devices, LEFT)
            self.assertEqual(target['id'], RIGHT)
            self.assertEqual(len(cluster.stream_targets(devices, target)), 2)
        devices[1]['reachable'] = False
        target, _ = await cluster.resolve_receiver(devices)
        self.assertEqual(target['id'], LEFT)
        self.assertEqual(len(cluster.stream_targets(devices, target)), 1)
