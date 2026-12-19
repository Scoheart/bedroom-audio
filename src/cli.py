"""Console and newline-delimited JSON entry points for the local API."""
import argparse
import json
import sys

from bedroom_audio import BedroomAudio
from latency import MODES
from playback_output import LABELS, NATIVE, AirPodsOffline
from session import ControlError


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def parse(argv):
    parser = Parser(prog='bedroom', description='Bedroom Audio 本机控制，结果为 UTF-8 JSON')
    parser.add_argument('--data-dir', help='使用指定会话目录')
    parser.add_argument('--json', action='store_true', help='默认输出格式')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('status', 'devices', 'discover', 'refresh', 'outputs', 'stop', 'mute', 'unmute',
                 'toggle', 'api', 'start', 'restart', 'output', 'bind', 'latency', 'configure',
                 'migrate', 'volume'):
        p = commands.add_parser(name)
        p.add_argument('--json', action='store_true', help=argparse.SUPPRESS)
        if name in ('start', 'restart', 'output'):
            p.add_argument('--wait', type=float, default=0, help='等待开始转发的秒数')
        if name == 'output':
            p.add_argument('route', choices=LABELS)
        if name == 'bind':
            p.add_argument('route', choices=NATIVE)
        if name == 'configure':
            p.add_argument('first')
            p.add_argument('second')
        if name == 'migrate':
            p.add_argument('--source')
        if name == 'latency':
            p.add_argument('mode', choices=MODES)
        if name in ('mute', 'unmute', 'toggle', 'volume'):
            p.add_argument('--route', choices=LABELS)
            p.add_argument('--timeout', type=float, default=7)
        if name == 'volume':
            p.add_argument('action', nargs='?', default='get', choices=('get', 'set', 'adjust'))
            p.add_argument('value', nargs='?', type=int)
    args = vars(parser.parse_args(argv))
    args.pop('json')
    folder = args.pop('data_dir')
    return folder, args


def dispatch(api, request):
    if not isinstance(request, dict):
        raise ValueError('需要 JSON 对象。')
    params = request.copy()
    command = params.pop('command', None)
    simple = {'status': api.status, 'devices': api.devices, 'outputs': api.outputs,
              'discover': api.receivers}
    if command in simple and not params:
        return simple[command]()
    if command == 'refresh' and not params:
        api.refresh()
        return api.devices()
    if command in ('start', 'stop', 'restart', 'output'):
        wait = params.pop('wait', 0)
        if command == 'output':
            command = params.pop('route', None)
            if command not in LABELS:
                raise ValueError('未知输出。')
        if not params:
            return api.transition(command, wait)
    if command in ('volume', 'mute', 'unmute', 'toggle'):
        action = params.pop('action', 'get') if command == 'volume' else command
        return api.volume(action, **params)
    if command == 'latency':
        return api.latency(**params)
    if command == 'configure':
        return api.configure(**params)
    if command == 'bind':
        return api.bind(**params)
    if command == 'migrate':
        return api.migrate(**params)
    raise ValueError('未知指令或多余参数。')


def emit(response, correlation):
    if correlation is not None:
        response['id'] = correlation
    print(json.dumps(response, ensure_ascii=False, allow_nan=False), flush=True)


def failure(exc, correlation=None):
    if isinstance(exc, ControlError):
        key, details = exc.code, exc.details
    elif isinstance(exc, AirPodsOffline):
        key, details = 'offline', {}
    elif isinstance(exc, (ValueError, TypeError, KeyError)):
        key, details = 'invalid', {}
    elif isinstance(exc, TimeoutError):
        key, details = 'timeout', {}
    else:
        key, details = 'failed', {}
    emit({'ok': False, 'error': {'code': key, 'message': str(exc) or type(exc).__name__, **details}}, correlation)
    return 2 if key == 'invalid' else 3 if key == 'timeout' else 1


def reply(call, correlation=None):
    try:
        emit({'ok': True, 'result': call()}, correlation)
        return 0
    except Exception as exc:
        return failure(exc, correlation)


def reject_number(value):
    raise ValueError('无效 JSON 数值。')


def main(argv=None):
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    try:
        folder, request = parse(argv)
    except ValueError as error:
        return failure(error)
    if request['command'] != 'api':
        return reply(lambda: dispatch(BedroomAudio(folder), request))
    for line in sys.stdin:
        try:
            request = json.loads(line, parse_constant=reject_number)
        except ValueError as error:
            failure(error)
            continue
        correlation = request.pop('id', None) if isinstance(request, dict) else None
        reply(lambda: dispatch(BedroomAudio(folder), request), correlation)
    return 0


if __name__ == '__main__':
    sys.exit(main())
