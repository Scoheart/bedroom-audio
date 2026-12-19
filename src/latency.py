"""Playback scheduling and a bounded, fresh queue for live system audio."""
import asyncio
import threading
import time

RATE = 44100
FRAME_BYTES = 4
CALLBACK_BYTES = ((RATE + 199) // 200) * FRAME_BYTES
MODES = {'realtime': 100, 'compatible': 150, 'low': 500, 'stable': 1500}
DEFAULT_MODE='compatible'

def mode_name(value):
    return value if isinstance(value,str) and value in MODES else DEFAULT_MODE

def negotiated_frames(requested_ms, response):
    """Honor an explicit receiver window; an absent reply is not confirmation."""
    desired = round(RATE * requested_ms / 1000)
    limits = shared_latency_window([response])
    if 'latencyMin' in limits:
        desired = max(desired, limits['latencyMin'])
    if 'latencyMax' in limits:
        desired = min(desired, limits['latencyMax'])
    return desired

def shared_latency_window(windows):
    limits = {}
    for window in windows:
        lower = window.get('latencyMin')
        upper = window.get('latencyMax')
        if type(lower) is not int or not 0 < lower <= RATE * 10:
            lower = 0
        if lower:
            limits['latencyMin'] = max(lower, limits.get('latencyMin', lower))
        if type(upper) is int and 0 < upper <= RATE * 10 and upper >= lower:
            limits['latencyMax'] = min(upper, limits.get('latencyMax', upper))
    if limits.get('latencyMin', 0) > limits.get('latencyMax', RATE * 10):
        raise RuntimeError('两台音箱报告的播放缓冲范围没有交集')
    return limits

class LiveQueue:
    """Hold a small live queue plus PCM already due for immediate RTP catch-up."""
    def __init__(self, clock=time.perf_counter):
        self.clock=clock;self.lock=threading.Lock();self.data=bytearray()
        self.limit=RATE*30//1000*FRAME_BYTES
        self.target=RATE*10//1000*FRAME_BYTES
        self.last_capture=None;self.first_read=True
        self.dropped_frames=0;self.silence_frames=0;self.high_water_bytes=0
        self.next_due = None
        self.catchups = self.completed_tails = self.partial_gaps = 0
        self._pending = None
        self._wait_expired = False
        self.boundary_batches = self.recovered_bursts = self.idle_frames = 0

    def _capacity(self, now):
        # pyatv sends overdue packets back to back. Their audio is not extra
        # latency: throwing it away forces the sender to fill that time with zeros.
        if self.next_due is None:
            return self.limit
        late = now - self.next_due
        if not 0 < late < .080:
            return self.limit
        return self.limit + int(min(late, .060) * RATE) * FRAME_BYTES

    def _keep(self,size):
        extra=max(0,len(self.data)-size)
        if extra:
            del self.data[:extra];self.dropped_frames+=extra//FRAME_BYTES

    def push(self,data):
        if len(data)%FRAME_BYTES:raise ValueError('PCM must contain complete stereo frames')
        with self.lock:
            now=self.clock()
            if self.last_capture is not None and now-self.last_capture>.1:self._keep(0)
            self.last_capture=now
            self._wait_expired = False
            previous = len(self.data)
            self.data.extend(data)
            if len(self.data) > self.limit:
                capacity = self._capacity(now)
                if (self.next_due is not None and previous <= self.limit
                        and self.limit < len(self.data) <= self.limit + CALLBACK_BYTES
                        and len(data) <= CALLBACK_BYTES and len(self.data) > capacity):
                    # A single 5 ms callback can straddle the soft limit. The
                    # next 352-frame read drains more than the extra 221 frames.
                    self.boundary_batches += 1
                elif len(self.data) > capacity:
                    self._keep(self.target)
                elif previous <= self.limit:
                    self.catchups += 1
            self.high_water_bytes=max(self.high_water_bytes,len(self.data))
            if self._pending is not None and len(self.data) >= self._pending[0]:
                _, loop, ready = self._pending
                self._pending = None
                loop.call_soon_threadsafe(ready.set)

    async def read_packet(self, frames):
        """Let delayed capture callbacks run before padding overdue packets."""
        size = frames * FRAME_BYTES
        pending = None
        with self.lock:
            now = self.clock()
            late = self.next_due is not None and .004 < now - self.next_due < .080
            fresh = self.last_capture is not None and now - self.last_capture < (.080 if late else .020)
            if len(self.data) < size and fresh and not self._wait_expired:
                ready = asyncio.Event()
                pending = self._pending = (size, asyncio.get_running_loop(), ready)
        if pending:
            try:
                # One bounded wait per gap, woken by the capture thread itself.
                # The source is shared, so both speakers get the same PCM.
                async with asyncio.timeout(.006):
                    await ready.wait()
            except TimeoutError:
                with self.lock:
                    if self._pending is pending:
                        self._wait_expired = True
            finally:
                with self.lock:
                    if self._pending is pending:
                        self._pending = None
                    if late and len(self.data) >= size:
                        self.recovered_bursts += 1
        return self.read(frames, waited=pending is not None)

    def read(self,frames,*,waited=False):
        size=frames*FRAME_BYTES
        with self.lock:
            now = self.clock()
            if self.first_read:
                # A packet started after the handshake is already current.
                if not waited:
                    self._keep(self.target)
                self.first_read = False
            if self.last_capture is not None and now-self.last_capture>.1:self._keep(0)
            if self.next_due is None or now - self.next_due >= .080:
                self.next_due = now
                if len(self.data) > self.limit:
                    self._keep(self.target)
            self.next_due = min(now, self.next_due) + frames/RATE
            if 0 < len(self.data) < size:
                self.partial_gaps += 1
            elif not self.data and (self.last_capture is None or now - self.last_capture > .080):
                self.idle_frames += frames
            elif waited and len(self.data) >= size:
                self.completed_tails += 1
            result=bytes(self.data[:size]);del self.data[:len(result)]
            self.silence_frames+=(size-len(result))//FRAME_BYTES
        return result+b'\0'*(size-len(result))

    def snapshot(self):
        with self.lock:
            return {'capture_queue_ms':round(len(self.data)/FRAME_BYTES/RATE*1000,1),
                'capture_queue_high_ms':round(self.high_water_bytes/FRAME_BYTES/RATE*1000,1),
                'capture_queue_limit_ms':30,'catchup_limit_ms':90,'dropped_frames':self.dropped_frames,
                'catchup_events':self.catchups,'completed_tails':self.completed_tails,
                'boundary_batches':self.boundary_batches,'recovered_bursts':self.recovered_bursts,
                'idle_frames':self.idle_frames,
                'partial_gaps':self.partial_gaps,
                'silence_fill_frames':self.silence_frames}
