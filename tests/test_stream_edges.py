import asyncio
import logging
import os
from pathlib import Path
import plistlib
import struct
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import engine
from common import WorkerStop
from group_stream import PairFanout
from pyatv.protocols.raop.fifo import PacketFifo
from pyatv.protocols.raop.packets import RetransmitReqeust
from pyatv.protocols.raop.protocols import StreamContext
from pyatv.protocols.raop.stream_client import ControlClient
from realtime import TransportHealth


class StreamEdges(unittest.IsolatedAsyncioTestCase):
    def test_each_receiver_can_recover_a_missing_range_across_sequence_zero(self):
        numbers = (65534, 65535, 0, 1)
        request = RetransmitReqeust.encode(0x80, 0xd5, 1, numbers[0], len(numbers))
        health = TransportHealth()
        for peer in ('left', 'right'):
            backlog = PacketFifo(4)
            for number in numbers:
                backlog[number] = struct.pack('!BBH', 0x80, 0x60, number) + peer.encode()
            control = ControlClient(StreamContext(), backlog)
            control.transport = Mock()
            address = (peer, 7001)
            with patch.object(engine, 'HEALTH', health):
                control.datagram_received(request, address)
            self.assertEqual([call.args for call in control.transport.sendto.call_args_list], [
                (b'\x80\xd6' + number.to_bytes(2, 'big') + backlog[number], address)
                for number in numbers
            ])
        self.assertEqual((health.retransmit_requests, health.retransmit_packets), (2, 8))

    async def negotiate(self, setup_limits, record_limits):
        members = list(setup_limits)
        group = PairFanout(members, members[0], lambda: 123456, lambda client: None)
        both_set_up = asyncio.Event()
        async def setup_response(rtsp, **kwargs):
            limits = setup_limits[rtsp.connection.remote_ip]
            return SimpleNamespace(code=200, headers={}, body=plistlib.dumps(
                {'streams': [{'type': 96, **limits}]}, fmt=plistlib.FMT_BINARY))

        async def finish_setup(protocol, *args):
            await engine.alac_setup(protocol.rtsp, body={'streams': [{'type': 96}]})
            if protocol.rtsp.connection.remote_ip == members[0]:
                await both_set_up.wait()
            else:
                both_set_up.set()

        async def record_response(rtsp):
            return SimpleNamespace(code=200, headers=record_limits[rtsp.connection.remote_ip])

        async def before_flush(address):
            rtsp = SimpleNamespace(connection=SimpleNamespace(remote_ip=address))
            context = StreamContext()
            protocol = SimpleNamespace(rtsp=rtsp, context=context)
            await engine.live_audio_setup(protocol)
            context.reset()
            await engine.record_with_latency(rtsp)
            return context.rtptime

        with patch.object(engine, 'LATENCY_MS', 100), patch.object(engine, 'PAIR', group), \
             patch.object(engine, 'PLAYOUT_FRAMES', 4410), patch.object(engine, 'RECEIVER_WINDOW', {}), \
             patch.object(engine, 'original_audio_setup', finish_setup), \
             patch.object(engine, 'original_setup', setup_response), \
             patch.object(engine, 'original_record', record_response):
            return await asyncio.gather(*(before_flush(peer) for peer in members), return_exceptions=True)

    async def test_both_flush_timestamps_adopt_late_record_floor(self):
        result = await self.negotiate(
            {'left': {'latencyMin': 5500, 'latencyMax': 7500}, 'right': {}},
            {'left': {'Audio-Latency': '6000'}, 'right': {'audio-latency': '4800'}})
        self.assertEqual(result, [6000, 6000])

    async def test_both_flush_timestamps_obey_narrower_receiver_ceiling(self):
        result = await self.negotiate({'left': {'latencyMax': 3500}, 'right': {}},
                                      {'left': {}, 'right': {}})
        self.assertEqual(result, [3500, 3500])

    async def test_incompatible_receivers_are_reported_before_either_flush(self):
        result = await self.negotiate({'left': {}, 'right': {'latencyMax': 5800}},
                                      {'left': {'Audio-Latency': '6000'}, 'right': {}})
        for outcome in result:
            self.assertIsInstance(outcome, RuntimeError)
            self.assertIn('缓冲', str(outcome))

    async def test_orphaned_parent_marker_cannot_stop_the_replacement_worker(self):
        root_logger = logging.getLogger()
        old_level = root_logger.level
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            marker = folder / 'stop.request'
            marker.write_text('parent exited', encoding='utf8')
            async def play(*args):
                marker.write_text('stop', encoding='utf8')
            stream = AsyncMock(side_effect=play)
            try:
                with patch.object(engine, 'session', stream), \
                     patch.object(engine, 'discover', AsyncMock(return_value=[])):
                    await engine.worker(folder)
            finally:
                root_logger.setLevel(old_level)
            stream.assert_awaited_once()

    def test_parent_exit_stops_only_its_own_worker_and_user_stop_is_latched(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            marker = folder / 'stop.request'
            with subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.buffer.read(1)'],
                                  stdin=subprocess.PIPE,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as parent:
                old = WorkerStop(folder, parent.pid)
                self.assertFalse(old.is_set())
                parent.stdin.close()
                parent.wait(timeout=5)
                self.assertTrue(old.is_set())
            self.assertFalse(marker.exists())
            new = WorkerStop(folder, os.getpid())
            self.assertFalse(new.is_set())
            marker.write_text('stop', encoding='utf8')
            self.assertTrue(new.is_set())
            marker.unlink()
            self.assertTrue(new.is_set())
