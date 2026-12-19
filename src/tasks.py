"""Background adapter for the desktop. No direct worker or volume writes."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import logging
from queue import SimpleQueue
from threading import Thread

import playback_output
from network import permission_gaps


@dataclass(frozen=True)
class Result:
    name: str
    error: str = ''
    value: object = None
    headphones_offline: bool = False


class Tasks:
    controls = ('homepod', *playback_output.NATIVE, 'stop', 'restart', 'latency')

    def __init__(self, api):
        self.api = api
        self.active = set()
        self.results = SimpleQueue()
        self.uncovered = set()
        self.commands = ThreadPoolExecutor(1, thread_name_prefix='Bedroom control')
        self.volumes = 0
        self.last_slider = None

    @property
    def action(self):
        return next((name for name in self.controls if name in self.active), '')

    def transition(self, name):
        if not self.action:
            self._launch(name, self.api.transition, name)

    def mode(self, key):
        self._launch('latency', self.api.latency, key)

    def volume(self, route, identity, action, value=None):
        # A slow receiver should not replay an entire drag after the user lets
        # go. Collapse only consecutive, queued absolute edits for one endpoint.
        if action == 'set' and self.last_slider:
            key, future = self.last_slider
            if key == (route, identity) and future.cancel():
                self.volumes -= 1
        self.volumes += 1
        future = self._launch('volume', lambda: self.api.volume(action, value, route=route, identity=identity))
        self.last_slider = ((route, identity), future) if action == 'set' else None

    def scan(self, force=False):
        if not self.api.legacy:
            self._launch('scan', lambda: permission_gaps(self.api.refresh(force)))

    def repair(self):
        self._launch('repair', self.api.repair)

    def check_headphones(self, route='airpods'):
        if route in playback_output.HEADPHONES:
            self._launch('check_' + route, self.api.check_output, route)

    def test(self, cancelled):
        self._launch('test', self.api.test, cancelled)

    def _launch(self, name, command, *args):
        if name in self.active and name != 'volume':
            return
        self.active.add(name)

        def execute():
            try:
                result = Result(name, value=command(*args))
            except playback_output.AirPodsOffline as exc:
                result = Result(name, str(exc), headphones_offline=True)
            except Exception as exc:
                logging.exception('Desktop task failed: %s', name)
                result = Result(name, str(exc) or type(exc).__name__)
            self.results.put(result)

        if name in self.controls or name == 'volume':
            self.last_slider = None
            return self.commands.submit(execute)
        else:
            Thread(target=execute, name='Bedroom ' + name, daemon=True).start()

    def complete(self):
        while not self.results.empty():
            result = self.results.get_nowait()
            if result.name == 'volume':
                self.volumes -= 1
            if result.name != 'volume' or not self.volumes:
                self.active.discard(result.name)
            if result.name == 'scan' and not result.error:
                self.uncovered = result.value
            elif result.name == 'repair' and not result.error:
                self.uncovered = set()
            yield result
