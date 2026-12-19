"""Route Windows playback and keep each endpoint's volume independent."""
from contextlib import contextmanager
from dataclasses import dataclass
import logging
import re
import threading
import time
import unicodedata

HEADPHONES = ('airpods', 'airpods_pro')
NATIVE = ('wired', *HEADPHONES)
LABELS = {'airpods': 'AirPods Max', 'airpods_pro': 'AirPods Pro',
          'wired': '有线音箱', 'homepod': 'S/PDIF'}


class AirPodsOffline(RuntimeError):
    pass


def profile_path(folder, route):
    return folder / (route.replace('_', '-') + '.json')


def profile(folder, route):
    from common import read_json
    return read_json(profile_path(folder, route), {}) if folder else {}


def headphone_name(name):
    name = unicodedata.normalize('NFKC', name or '').strip()
    name = re.sub(r'^(?:headphones|earbuds|earphones|耳机|耳塞)\s*\((.*)\)$', r'\1', name, flags=re.I)
    return re.sub(r'(?:\s+-\s+Find My)?(?:\s+(?:- )?(?:Stereo|立体声))?$', '', name, flags=re.I).strip()


def bind(folder, route, identity):
    """Only bind the current render endpoint, never a stale UI selection."""
    from common import write_json
    if route not in NATIVE:
        raise ValueError('请选择有线音箱或蓝牙耳机。')
    with windows_audio() as audio:
        device = audio.GetSpeakers()
        name = unicodedata.normalize('NFKC', device.FriendlyName or '')
        existing = identify(name, device.id, folder)
        if (not identity or device.id != identity or existing not in (None, route)
                or re.search(r'hands[\s-]*free|免提|ag audio|^headset\b|^耳麦', name, re.I)
                or (route in HEADPHONES and not re.match(
                    r'^(?:headphones|earphones|earbuds|耳机|耳塞)\s*\(', name, re.I))):
            raise RuntimeError('请选择要绑定的 Windows 立体声播放设备。')
        write_json(profile_path(folder, route), {'device_name': headphone_name(name), 'endpoint_id': identity})


def identify(name, identity=None, folder=None):
    name = unicodedata.normalize('NFKC', name or '').casefold().strip()
    if 's/pdif' in name:
        return 'homepod'
    if re.search(r'hands[\s-]*free|免提|ag audio|^headset\b|^耳麦', name):
        return None
    profiles = {route: profile(folder, route) for route in NATIVE}
    for route, saved in profiles.items():
        if identity and identity == saved.get('endpoint_id'):
            return route
    match = re.search(r'(?<![a-z0-9])air\s*pods[\s-]*(max|pro)(?![a-z])', name)
    if match:
        return 'airpods_pro' if match[1] == 'pro' else 'airpods'
    inner = headphone_name(name).casefold()
    matches = [route for route, saved in profiles.items()
               if inner and inner == headphone_name(saved.get('device_name')).casefold()]
    return matches[0] if len(matches) == 1 else None


def homepod_loopback(devices):
    matches = [d for d in devices if identify(d['name']) == 'homepod']
    if len(matches) != 1:
        raise RuntimeError('无法确定唯一的 S/PDIF 转发设备，请检查 Windows 声音设置。')
    return matches[0]


@contextmanager
def windows_audio():
    import comtypes
    comtypes.CoInitialize()
    try:
        from pycaw.pycaw import AudioUtilities
        yield AudioUtilities
    finally:
        comtypes.CoUninitialize()


def current_output(folder):
    with windows_audio() as audio:
        device = audio.GetSpeakers()
        return identify(device.FriendlyName, device.id, folder)


def require_output(route, folder):
    with windows_audio() as audio:
        from pycaw.constants import DEVICE_STATE, EDataFlow
        devices = audio.GetAllDevices(data_flow=EDataFlow.eRender.value,
                                      device_state=DEVICE_STATE.ACTIVE.value)
        return select_output(route, devices, folder)


def select_output(route, active_devices, folder):
    matches = [d.id for d in active_devices if identify(d.FriendlyName, d.id, folder) == route]
    name = LABELS[route]
    preferred = profile(folder, route).get('endpoint_id')
    if preferred and preferred in matches:
        return preferred
    if route in HEADPHONES:
        if not matches:
            raise AirPodsOffline(f'{name} 尚未连接。请在蓝牙设置中连接耳机，连接后将自动切换。')
    if not matches:
        hint = '请在 Windows 中选中有线输出，再运行 bedroom bind wired。' if route == 'wired' else '请在 Windows 声音设置中启用数字音频输出。'
        raise RuntimeError(f'当前没有可用的 {name} 输出。{hint}')
    if len(matches) > 1:
        raise RuntimeError(f'找到多个 {name} 输出，请在声音设置中只启用要使用的设备。')
    return matches[0]


def set_roles(target, roles, get_device, set_device):
    previous = {role: get_device(role) for role in roles}
    try:
        for role in roles:
            if get_device(role) != target:
                set_device(role, target)
        if any(get_device(role) != target for role in roles):
            raise RuntimeError('Windows 未确认播放设备切换。')
    except Exception:
        for role, original in previous.items():
            try:
                if get_device(role) != original:
                    set_device(role, original)
            except Exception:
                logging.getLogger('BedroomAudio').exception('output_restore_failed role=%s', role)
        raise


def activate(route, folder):
    target = require_output(route, folder)
    with windows_audio() as audio:
        from pycaw.constants import EDataFlow, ERole
        devices = audio.GetDeviceEnumerator()

        def get_device(role):
            return devices.GetDefaultAudioEndpoint(EDataFlow.eRender.value, role.value).GetId()

        def set_device(role, endpoint):
            audio.SetDefaultDevice(endpoint, roles=[role])

        set_roles(target, (ERole.eConsole, ERole.eMultimedia), get_device, set_device)
        if route == 'homepod':
            endpoint = audio.GetSpeakers()
            if endpoint.id == target and endpoint.EndpointVolume.GetMute():
                endpoint.EndpointVolume.SetMute(0, None)
    logging.getLogger('BedroomAudio').info('playback_output=%s', route)


def set_native_volume(device, route, expected_id, volume, muted, folder):
    """A delayed gesture may only touch its original render endpoint."""
    if route not in NATIVE or device.id != expected_id or identify(device.FriendlyName, device.id, folder) != route:
        raise RuntimeError('播放设备已变化，请重新选择播放设备。')
    endpoint = device.EndpointVolume
    if not muted:
        endpoint.SetMasterVolumeLevelScalar(max(0, min(100, volume)) / 100, None)
    endpoint.SetMute(int(muted), None)


@dataclass(frozen=True)
class Endpoint:
    identity: str = ''
    name: str = ''
    route: str | None = None
    volume: int = 0
    muted: bool = False
    peak: float = 0.


def read_endpoint(device, folder):
    endpoint = device.EndpointVolume
    return Endpoint(device.id, device.FriendlyName, identify(device.FriendlyName, device.id, folder),
                    round(endpoint.GetMasterVolumeLevelScalar() * 100), bool(endpoint.GetMute()))


def sample(folder):
    with windows_audio() as audio:
        return read_endpoint(audio.GetSpeakers(), folder)


def outputs(folder):
    from pycaw.constants import DEVICE_STATE, EDataFlow
    with windows_audio() as audio:
        devices = audio.GetAllDevices(data_flow=EDataFlow.eRender.value,
                                      device_state=DEVICE_STATE.ACTIVE.value)
        default = audio.GetSpeakers().id
        return [dict(name=d.FriendlyName, route=identify(d.FriendlyName, d.id, folder),
                     current=d.id == default) for d in devices]


class OutputMonitor(threading.Thread):
    """One COM apartment owns all endpoint objects. Publish immutable samples only."""
    def __init__(self, folder):
        super().__init__(daemon=True, name='Windows audio monitor')
        self.sample = Endpoint()
        self.folder = folder
        self._done = threading.Event()
        self.refresh = threading.Event()

    def close(self):
        self._done.set()

    def run(self):
        with windows_audio() as audio:
            while not self._done.is_set():
                try:
                    self._monitor(audio)
                except Exception:
                    self.sample = Endpoint()
                    self._done.wait(1)

    def _monitor(self, audio):
        import comtypes
        from pycaw.pycaw import IAudioMeterInformation
        device = meter = None
        next_check = 0
        while True:
            if self.refresh.is_set() or time.monotonic() >= next_check:
                self.refresh.clear()
                current = audio.GetSpeakers()
                if device is None or current.id != device.id:
                    device = current
                    name = device.FriendlyName
                    volume = device.EndpointVolume
                    try:
                        interface = device._dev.Activate(
                            IAudioMeterInformation._iid_, comtypes.CLSCTX_ALL, None)
                        meter = interface.QueryInterface(IAudioMeterInformation)
                    except Exception:
                        meter = None
                route = identify(name, device.id, self.folder)
                next_check = time.monotonic() + .75
            self.sample = Endpoint(device.id, name, route,
                                   round(volume.GetMasterVolumeLevelScalar() * 100),
                                   bool(volume.GetMute()), meter.GetPeakValue() if meter else 0.)
            if self._done.wait(.075):
                return
