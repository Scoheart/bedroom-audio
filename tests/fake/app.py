"""Offline worker fixture. No audio, network, subprocesses or Qt."""
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'src'))
from common import configure_devices, read_json, write_json

folder = Path(sys.argv[sys.argv.index('--data-dir') + 1])
assert (folder/'fixture').is_file()
known, _ = configure_devices(folder)
pid = os.getpid()
write_json(folder/'worker.json', {'pid': pid})
value = read_json(folder/'settings.json', {}).get('volume', 50)
stream_id = 'fake-session'
request = None
error = ''
packets = 1
deadline = time.monotonic() + 90
while time.monotonic() < deadline and not (folder/'stop.request').exists():
    command = read_json(folder/'volume.json', {})
    mode = (folder/'fixture').read_text()
    if (command.get('stream_id') == stream_id and command.get('request') != request and command.get('pid') == pid
            and command.get('expires', 0) > time.time() and mode != 'silent'):
        request = command['request']
        error = 'peer refused' if mode == 'reject' else ''
        if mode == 'reconnect':
            stream_id = 'replacement'
        if mode == 'exit':
            break
        if mode == 'overwrite':
            write_json(folder/'volume.json', {'request': 'other'})
            request = 'other'
        if not error:
            value = command['volume'] + (mode == 'wrong')
    packets += 1
    write_json(folder/'status.json', dict(
        state='streaming', stream_id=stream_id, pid=pid, time=time.time(), packets=packets,
        remote_volume=value, volume_request=request, volume_error=error,
        peer_streams=[dict(id=k, packets=packets, feedback_ok=True, feedback_age=.01) for k in known]))
    time.sleep(.035)
