"""Worker lifecycle. Caller holds the session control lock."""
import asyncio
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import time
from threading import Thread
import wave
import winsound

import psutil
import playback_output
from common import (FROZEN, SOURCE, current_worker, discover, display_state,
                    read_json, write_json)

HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def command(folder):
    if FROZEN:
        args = [str(Path(sys.executable).with_name('BedroomAudio.exe'))]
    else:
        args = [sys.executable, str(SOURCE / 'app.py')]
    return args + ['--worker', '--data-dir', str(folder)]


def use_native(folder, route):
    playback_output.require_output(route, folder)
    was_running = current_worker(folder) is not None
    if was_running:
        stop(folder)
    try:
        playback_output.activate(route, folder)
    except Exception:
        if was_running:
            start(folder)
        raise


def use_homepod(folder):
    existing = current_worker(folder)
    if existing:
        status = read_json(folder / 'status.json', {})
        if status.get('pid') == existing.pid and display_state(status, True) == 'streaming':
            playback_output.activate('homepod', folder)
            return existing.pid
        stop(folder)
    return start(folder)


def start(folder):
    existing = current_worker(folder)
    if existing:
        return existing.pid
    from common import configure_devices
    configure_devices(folder)
    # The worker does a fresh, bounded discovery itself and can retry while offline.
    # Don't block the stop/switch controls behind a second discovery here.
    playback_output.require_output('homepod', folder)
    (folder / 'stop.request').unlink(missing_ok=True)
    write_json(folder / 'status.json', {'state': 'connecting', 'time': time.time()})
    with (folder / 'worker-output.log').open('w', encoding='utf8') as log:
        process = subprocess.Popen(command(folder), stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                   creationflags=HIDDEN, env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT='1'))
    # The Windows venv launcher has its own PID. Only the sender publishes
    # worker.json, and it may be the launcher's direct child.
    Thread(target=process.wait, name='Bedroom worker reaper', daemon=True).start()
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError('转发进程启动失败，请检查 worker-output.log。')
        worker = current_worker(folder)
        if worker and read_json(folder / 'status.json', {}).get('pid') == worker.pid:
            if worker.pid == process.pid or worker.ppid() == process.pid:
                return worker.pid
        time.sleep(.05)
    raise TimeoutError('转发进程尚未确认启动。')


def stop(folder):
    (folder / 'stop.request').write_text('stop', encoding='utf8')
    process = current_worker(folder)
    if process:
        try:
            process.wait(12)
        except psutil.TimeoutExpired:
            process.terminate()
            try:
                process.wait(3)
            except psutil.TimeoutExpired:
                process.kill()
                process.wait(3)
        except psutil.NoSuchProcess:
            pass
    write_json(folder / 'status.json', {'state': 'stopped', 'time': time.time()})


def restart(folder):
    stop(folder)
    return start(folder)


def refresh(folder, force=False):
    return asyncio.run(discover(folder, force=force))


def cancel_test(cancelled):
    cancelled.set()
    winsound.PlaySound(None, 0)


def play_test(folder, cancelled):
    """Play four short notes only in response to an explicit test command."""
    rate = 44100
    path = folder / 'test-tone.wav'
    frames = bytearray()
    for frequency in (523.25, 659.25, 783.99, 659.25):
        for n in range(rate):
            t = n / rate
            envelope = max(0, min(1, t / .03, (.8 - t) / .08))
            v = int(10000 * envelope * math.sin(2 * math.pi * frequency * t))
            frames.extend(struct.pack('<hh', v, v))
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((2, 2, rate, 0, 'NONE', 'not compressed'))
        stream.writeframes(frames)
    if not cancelled.is_set():
        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_NODEFAULT)
