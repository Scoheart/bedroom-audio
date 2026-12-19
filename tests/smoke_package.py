"""Offline Windows packaging check, including the worker's pre-discovery stop path."""
from pathlib import Path
import hashlib
import json
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT/'dist'
APP = DIST/'BedroomAudio'
PRIVATE_NAMES = {'config.json', 'devices.seed.json', 'devices.json', 'status.json', 'settings.json',
                 'volume.json', 'worker.json', 'airpods.json', 'airpods-pro.json', 'wired.json'}


def main():
    version = json.loads((APP/'release-info.json').read_text('utf8'))['version']
    archive = DIST/f'BedroomAudio-{version}-windows-x64-portable.zip'
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == archive.with_suffix('.sha256').read_text().split()[0]
    with zipfile.ZipFile(archive) as bundle:
        assert bundle.testzip() is None
        assert not {Path(name).name for name in bundle.namelist()} & PRIVATE_NAMES
        for name in ('bedroom.exe', 'BedroomAudio.exe', 'START-HERE.txt', 'README.md'):
            assert bundle.read('BedroomAudio/' + name) == (APP/name).read_bytes()

    with tempfile.TemporaryDirectory(prefix='Bedroom 测试 ') as tmp:
        folder = Path(tmp)
        gui = APP/'BedroomAudio.exe'
        cli = APP/'bedroom.exe'
        opts = ['--data-dir', tmp]

        def run(command):
            return subprocess.run(command, cwd=folder, capture_output=True, encoding='utf8',
                                  creationflags=subprocess.CREATE_NO_WINDOW, timeout=40)

        checked = run([gui, '--self-check', *opts])
        result = json.loads((folder/'self-check.json').read_text('utf8'))
        assert checked.returncode == 0 and result['ok'] and result['frozen'], result.get('error')
        print('self-check:', len(result['checks']), 'passed')
        assert run([cli, *opts, 'configure', 'AABBCCDDEE01', 'AABBCCDDEE02']).returncode == 0
        # Worker reads this marker before calling device discovery or opening any audio stream.
        (folder/'stop.request').write_text('stop', encoding='utf8')
        worker = run([gui, '--worker', *opts])
        assert worker.returncode == 0, worker.stderr
        assert json.loads((folder/'status.json').read_text('utf8'))['state'] == 'stopped'
        assert not (folder/'devices.json').exists()
        result = json.loads(run([cli, *opts, 'status']).stdout)
        assert result['ok'] and not result['result']['running']
    print('archive, CLI, isolated worker, and Unicode paths passed')


if __name__ == '__main__':
    main()
