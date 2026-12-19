import asyncio,struct,sys,unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))

class PairTests(unittest.IsolatedAsyncioTestCase):
    def sender(self):
        try:from group_stream import PairFanout
        except ImportError:self.fail('The sender has no shared audio fanout for the stereo members')
        return PairFanout

    def peer(self,ip,ssrc):
        context=SimpleNamespace(start_ts=1,head_ts=1,latency=6615,rtpseq=12)
        return SimpleNamespace(context=context,rtsp=SimpleNamespace(session_id=ssrc,
            connection=SimpleNamespace(remote_ip=ip)),_protocol=SimpleNamespace(name=ip),
            _packet_backlog={},control_client=SimpleNamespace()),object()

    async def test_first_member_waits_for_both_and_uses_one_clock_anchor(self):
        Pair=self.sender();started=[]
        group=Pair(['a','b'],'a',lambda:123456,lambda client:started.append(client))
        a,ta=self.peer('a',11);b,tb=self.peer('b',22)
        task=asyncio.create_task(group.prepare(a,ta));await asyncio.sleep(0)
        self.assertFalse(task.done())
        await group.prepare(b,tb);await task
        self.assertEqual((a.context.start_ts,b.context.start_ts),(123456,123456))
        self.assertEqual((a.context.head_ts,b.context.head_ts),(123456,123456))
        self.assertEqual(len(started),2)

    async def test_each_pcm_packet_reaches_both_with_same_timestamp_and_peer_ssrc(self):
        Pair=self.sender();group=Pair(['a','b'],'a',lambda:123456,lambda client:None)
        a,ta=self.peer('a',11);b,tb=self.peer('b',22)
        await asyncio.gather(group.prepare(a,ta),group.prepare(b,tb))
        wire=[]
        async def send(protocol,transport,header,payload):
            wire.append((protocol.name,header,payload));return 12,header+payload
        header=struct.pack('!BBHII',0x80,0xe0,12,6615,11)
        result=await group.send(a._protocol,ta,header,b'same stereo frame',352,send)
        self.assertEqual([item[0] for item in wire],['a','b'])
        self.assertEqual([item[2] for item in wire],[b'same stereo frame']*2)
        self.assertEqual([struct.unpack('!I',item[1][4:8])[0] for item in wire],[6615,6615])
        self.assertEqual([struct.unpack('!I',item[1][8:12])[0] for item in wire],[11,22])
        self.assertEqual(b.context.head_ts,123808)
        self.assertEqual(b._packet_backlog[12],wire[1][1]+wire[1][2])
        self.assertEqual(result[0],12)

    async def test_failure_of_either_destination_fails_the_pair_send(self):
        Pair=self.sender();group=Pair(['a','b'],'a',lambda:123456,lambda client:None)
        a,ta=self.peer('a',11);b,tb=self.peer('b',22)
        await asyncio.gather(group.prepare(a,ta),group.prepare(b,tb))
        async def send(protocol,transport,header,payload):
            if protocol.name=='b':raise OSError('peer failed')
            return 12,header+payload
        with self.assertRaises(OSError):
            await group.send(a._protocol,ta,struct.pack('!BBHII',0x80,0x60,12,6615,11),b'pcm',352,send)

    async def test_secondary_keeps_the_sequence_it_advertised_in_record_and_flush(self):
        Pair=self.sender();group=Pair(['a','b'],'a',lambda:123456,lambda client:None)
        a,ta=self.peer('a',11);b,tb=self.peer('b',22)
        b.context.rtpseq=40000
        await asyncio.gather(group.prepare(a,ta),group.prepare(b,tb))
        wire=[]
        async def send(protocol,transport,header,payload):
            wire.append((protocol.name,header));return int.from_bytes(header[2:4],'big'),header+payload
        await group.send(a._protocol,ta,struct.pack('!BBHII',0x80,0xe0,12,6615,11),b'pcm',352,send)
        self.assertEqual([int.from_bytes(header[2:4],'big') for _,header in wire],[12,40000])
        self.assertIn(40000,b._packet_backlog)
        self.assertEqual(b.context.rtpseq,40001)

if __name__=='__main__':unittest.main()
