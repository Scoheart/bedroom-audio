"""Derive the desktop state from verified worker, receiver and endpoint samples."""
from dataclasses import dataclass
import time

from common import display_state
from playback_output import NATIVE

MODE_LABELS = {'realtime': '实时', 'compatible': '兼容', 'low': '均衡', 'stable': '稳定'}


@dataclass(frozen=True)
class Member:
    id: str
    name: str
    address: str
    state: str
    detail: str


@dataclass(frozen=True)
class Session:
    pid: int | None
    state: str
    route: str
    running: bool
    playing: bool
    members: tuple[Member, ...]
    connected: int
    status: dict

    @property
    def needs_scan(self):
        # The worker already discovers on each connection attempt. A healthy
        # pair provides fresher liveness signals than periodic discovery.
        return (self.route == 'homepod' and self.state not in ('connecting', 'reconnecting')
                and self.connected < len(self.members))


def session_view(status, pid, devices, route, known, now=None):
    now = time.time() if now is None else now
    running = pid is not None
    if not running:
        state = 'stopped'
    elif status.get('pid') != pid:
        state = 'connecting' if now - status.get('time', 0) < 8 else 'unresponsive'
        status = {}
    else:
        state = display_state(status, True, now)
    if state in ('stopped', 'unresponsive'):
        status = {}

    records = {d['id']: d for d in devices}
    peers = {p['id']: p for p in status.get('peer_streams', []) if p.get('id') in known}
    age = max(0, now - status.get('time', 0))
    members = []
    for identity, name in known.items():
        record = records.get(identity, {})
        peer = peers.get(identity, {})
        feedback_age = peer.get('feedback_age')
        recent = peer.get('feedback_ok') and feedback_age is not None and feedback_age + age < 13
        if state == 'streaming' and recent and peer.get('packets', 0) > 0:
            health = 'connected'
        elif peer and state in ('streaming', 'connecting'):
            health = 'waiting'
        elif now - record.get('checked', 0) > 45 or record.get('reachable') is None:
            health = 'unknown'
        else:
            health = 'online' if record['reachable'] else 'offline'
        address = peer.get('address') or record.get('address') or '—'
        detail = record.get('reason', '') if health == 'offline' else ''
        members.append(Member(identity, name, address, health, detail))
    count = sum(m.state == 'connected' for m in members)
    playing = route == 'homepod' and count > 0 and count == len(peers)
    # During initial setup the worker switches Windows only after its handshake.
    # A streaming worker, however, can outlive a manual Windows output change.
    selected = route if route in NATIVE and (not running or state == 'streaming') else 'homepod'
    return Session(pid, state, selected, running, playing, tuple(members), count, status)


@dataclass(frozen=True)
class DevicePage:
    route: str
    current: str | None
    waiting: bool
    volume_ready: bool
    can_test: bool

    @property
    def airplay(self):
        return self.route == 'homepod'


def device_page(session, endpoint, action='', waiting=None, preview=None):
    """A requested destination may differ from the verified audio endpoint."""
    target = action if action in NATIVE else 'homepod' if action else None
    route = target or waiting or preview or session.route
    current = endpoint.route if endpoint.route in NATIVE else None
    if session.playing and endpoint.route == 'homepod':
        current = 'homepod'
    ready = not action and not waiting and route == session.route
    live = ready and current == route
    return DevicePage(route, current, bool(waiting), live or (ready and route == 'homepod'), live)
