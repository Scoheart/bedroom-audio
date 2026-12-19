"""Run the real supervisor and control API with both hardware boundaries replaced."""
import asyncio
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from bedroom_audio import BedroomAudio, ControlError
import common
import engine
import playback_output


class EngineContract(unittest.IsolatedAsyncioTestCase):
    async def test_stream_receipt_success_and_partial_failure(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        api = BedroomAudio(folder)
        api.configure('AABBCCDDEE01', 'AABBCCDDEE02')
        devices = [dict(id=key, address=f'192.0.2.{n}', name=f'Test {n}', port=7000, raop={},
                        reachable=True, pair_id='test') for n, key in enumerate(api.selected(), 1)]
        common.write_json(folder/'devices.json', devices)
        common.write_json(folder/'volume.json', dict(volume=99, request='stale', pid=os.getpid(),
                                                    stream_id='old', expires=time.time()+30))
        self.enterContext(patch.object(common, 'current_worker', return_value=SimpleNamespace(pid=os.getpid())))
        self.enterContext(patch.object(playback_output, 'sample', return_value=playback_output.Endpoint(
            identity='offline', name='S/PDIF', route='homepod')))
        activated = self.enterContext(patch.object(playback_output, 'activate'))
        self.enterContext(patch.object(engine, 'resolve_receiver', AsyncMock(return_value=(devices[0], {}))))
        self.enterContext(patch.object(engine, 'WindowsLoopback', return_value=SimpleNamespace(
            queue=engine.LiveQueue(), device={'name': 'offline'}, captured=0, rate=44100, error='',
            close=AsyncMock(), stopped=False, take_peak=lambda: 0, driver_latency_ms=0, capture_overflows=0)))

        async def stream(source):
            while not source.stopped:
                engine.PACKETS += 1
                engine.FEEDBACK = time.monotonic()
                engine.PAIR.ready.set()
                for address in engine.PAIR.addresses:
                    engine.PAIR.packets[address] += 1
                    engine.PAIR.feedback[address] = engine.FEEDBACK
                await asyncio.sleep(.025)

        peers = [SimpleNamespace(audio=SimpleNamespace(set_volume=AsyncMock()),
                                 stream=SimpleNamespace(stream_file=stream), close=lambda: set())
                 for _ in devices]
        self.enterContext(patch.object(engine.pyatv, 'connect', AsyncMock(side_effect=peers)))
        stop = asyncio.Event()
        task = asyncio.create_task(engine.session(folder, engine.Reporter(folder), 1, stop=stop))
        try:
            async with asyncio.timeout(4):
                while not api.status()['playing']:
                    if task.done():
                        await task
                    await asyncio.sleep(.025)
            self.assertEqual(api.status()['connected'], 2)
            result = await asyncio.to_thread(api.volume, 'set', 27)
            self.assertEqual(api.status()['request'], result['request'])
            for peer in peers:
                self.assertEqual([args.args[0] for args in peer.audio.set_volume.await_args_list], [35, 27])
            peers[1].audio.set_volume.side_effect = OSError('receiver refused')
            with self.assertLogs('BedroomAudio', level='WARNING'), self.assertRaises(ControlError) as error:
                await asyncio.to_thread(api.volume, 'mute')
            self.assertEqual(error.exception.code, 'rejected')
            self.assertEqual(common.read_json(folder/'settings.json')['volume'], 27)
            activated.assert_called_once_with('homepod', folder)
        finally:
            stop.set()
            await asyncio.wait_for(task, 4)
