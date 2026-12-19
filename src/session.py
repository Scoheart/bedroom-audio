"""Locate a running sender without trusting a stale or virtualized profile."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import os
from pathlib import Path

import psutil
import common


class ControlError(RuntimeError):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code = code
        self.details = details


@contextmanager
def exclusive(folder, purpose='control', timeout=30):
    """A Windows mutex covers read/modify/write *and* acknowledgement across clients."""
    key = os.path.normcase(str(folder.resolve())).replace('\\\\localhost\\', '')
    digest = hashlib.sha256(key.replace('$', ':').encode()).hexdigest()
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.ReleaseMutex.argtypes = kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateMutexW(None, False, f'Local\\BedroomAudio-{purpose}-{digest}')
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        result = kernel.WaitForSingleObject(handle, int(timeout * 1000))
        if result == 258:
            raise ControlError('busy', '另一条控制指令仍在处理。')
        if result not in (0, 128):  # Also take ownership after a crashed client.
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield
        finally:
            kernel.ReleaseMutex(handle)
    finally:
        kernel.CloseHandle(handle)


def legacy_path():
    return Path(os.environ['LOCALAPPDATA']) / 'BedroomAudio'


def physical_view(path):
    # Only the local machine's drive. No network host or credentials supplied by the caller.
    if len(path.drive) == 2 and path.drive[1] == ':':
        return Path(r'\\localhost') / (path.drive[0] + '$') / path.relative_to(path.anchor)
    return path


def locate(value=None):
    if value is not None:
        return common.data_dir(value), False
    standard = common.data_dir()
    legacy = legacy_path()
    # Resolve the old desktop's --data-dir even when a packaged launcher sees a
    # different worker.json at exactly that path. Never start over a hidden worker.
    for proc in psutil.process_iter(['name']):
        if (proc.info['name'] or '').casefold() != 'bedroomaudio.exe':
            continue
        if not common.worker_process(proc.pid, legacy):
            continue
        if common.current_worker(standard):
            raise ControlError('ambiguous', '发现两个活动会话，请指定 --data-dir。')
        for candidate in (legacy, physical_view(legacy)):
            worker = common.current_worker(candidate)
            status = common.read_json(candidate/'status.json', {})
            if worker and worker.pid == proc.pid and status.get('pid') == worker.pid:
                return candidate, True
        raise ControlError('profile_mismatch', '检测到旧版转发，无法核实其数据目录。请从普通 Windows 终端运行。')
    return standard, False


def legacy_devices(folder):
    records = common.read_json(folder/'devices.json', [])
    if not isinstance(records, list):
        return []
    return [r for r in records if isinstance(r, dict) and r.get('id') and r.get('name')]


def _selection(source):
    if (source/'config.json').exists():
        known, preferred = common.configure_devices(source)
        return [dict(id=k, name=v) for k, v in known.items()], preferred
    return legacy_devices(source), common.read_json(source/'status.json', {}).get('target_id', '')


def _newest(sources, name):
    candidates = [folder/name for folder in sources if (folder/name).is_file()]
    if not candidates:
        return {}
    path = max(candidates, key=lambda p: p.stat().st_mtime_ns)
    data = common.read_json(path)
    if not isinstance(data, dict):
        raise ValueError(f'{name} 格式错误。')
    return data


def import_profile(destination, source=None):
    """Merge same-pair legacy views, never import unselected addresses or runtime files."""
    from device_setup import save_selection
    from latency import mode_name
    files = ('airpods.json', 'airpods-pro.json', 'wired.json')
    if any((destination/name).exists() for name in ('config.json', 'settings.json', *files)):
        raise ControlError('configured', '目标已有本机配置，未覆盖。')
    sources = [source] if source else [legacy_path(), physical_view(legacy_path())]
    selections = [(_selection(folder), folder) for folder in sources if folder.is_dir()]
    selections = [(pair, folder) for pair, folder in selections if pair[0]]
    if not selections:
        raise ValueError('未找到旧配置。')
    (records, preferred), _ = selections[0]
    if len(records) != 2:
        raise ValueError('旧配置需要包含两台已知音箱。')
    sources = []
    for (pair, _), folder in selections:
        if common.same_folder(destination, folder):
            raise ValueError('旧配置与新配置不能使用同一目录。')
        if {d['id'] for d in pair} != {d['id'] for d in records}:
            raise ControlError('ambiguous', '旧版目录中的音箱不同，请用 migrate --source 明确选择。')
        sources.append(folder)
    settings = _newest(sources, 'settings.json')
    bindings = {name: _newest(sources, name) for name in files}
    destination.mkdir(parents=True, exist_ok=True)
    save_selection(destination, *records, preferred or '')
    common.write_json(destination/'settings.json', {
        'volume': common.volume_value(settings.get('volume')),
        'unmuted_volume': common.volume_value(settings.get('unmuted_volume')),
        'latency_mode': mode_name(settings.get('latency_mode'))})
    for name, data in bindings.items():
        if data.get('endpoint_id'):
            common.write_json(destination/name, {key: data.get(key, '') for key in ('endpoint_id', 'device_name')})
    return {'configured': True}
