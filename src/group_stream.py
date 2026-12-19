"""Send one captured stereo timeline to every physical member of the pair."""
import asyncio
import time
from latency import shared_latency_window

class PairFanout:
    def __init__(self,addresses,primary,anchor,start_control):
        self.addresses=set(addresses);self.primary=primary
        self.anchor=anchor;self.start_control=start_control
        self.peers={};self.ready=asyncio.Event();self.finished=asyncio.Event()
        self.packets={address:0 for address in addresses}
        self.feedback={address:0.0 for address in addresses}
        self.latency=0
        self.receiver_windows = {}
        self.windows_ready = asyncio.Event()

    async def playback_window(self, address, limits):
        self.receiver_windows[address] = dict(limits)
        if self.receiver_windows.keys() == self.addresses:
            self.windows_ready.set()
        await asyncio.wait_for(self.windows_ready.wait(), 12)
        return shared_latency_window(self.receiver_windows.values())

    async def prepare(self,client,transport):
        address=client.rtsp.connection.remote_ip
        self.peers[address]=(client,transport)
        if set(self.peers)==self.addresses:
            origin=self.anchor()
            self.latency=max(peer.context.latency for peer,_ in self.peers.values())
            for peer,_ in self.peers.values():
                peer.context.start_ts=origin;peer.context.head_ts=origin
                peer.context.latency=self.latency
                self.start_control(peer)
            self.ready.set()
        await asyncio.wait_for(self.ready.wait(),12)

    async def send(self,protocol,transport,header,payload,frames,send):
        primary,_=self.peers[self.primary]
        result=await send(protocol,transport,header,payload)
        self.packets[self.primary]+=1
        for address,(peer,peer_transport) in self.peers.items():
            if address==self.primary:continue
            sequence=peer.context.rtpseq
            peer_header=header[:2]+sequence.to_bytes(2,'big')+header[4:8]+peer.rtsp.session_id.to_bytes(4,'big')
            number,packet=await send(peer._protocol,peer_transport,peer_header,payload)
            peer._packet_backlog[number]=packet
            peer.context.rtpseq=(sequence+1)%65536
            peer.context.head_ts=primary.context.head_ts+frames
            self.packets[address]+=1
        return result

    def healthy(self):
        now=time.monotonic()
        return self.ready.is_set() and all(self.packets[ip]>0 and self.feedback[ip]>0
            and now-self.feedback[ip]<13 for ip in self.addresses)

    def snapshot(self):
        now=time.monotonic()
        return [{'address':address,'packets':self.packets[address],
            'feedback_ok':bool(self.feedback[address]) and now-self.feedback[address]<13,
            'feedback_age':round(now-self.feedback[address],1) if self.feedback[address] else None}
            for address in sorted(self.addresses)]
