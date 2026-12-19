"""Frozen entry point. Load the desktop only when requested."""
import argparse
from pathlib import Path
import sys
import traceback

import common
from session import ControlError, exclusive


def main():
    parser = argparse.ArgumentParser()
    actions = parser.add_mutually_exclusive_group()
    for flag in ('worker', 'scan', 'list-receivers', 'self-check', 'repair-network', 'resume', 'configure'):
        actions.add_argument('--' + flag, action='store_true')
    parser.add_argument('--data-dir')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    folder = common.data_dir(args.data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    if args.worker:
        with exclusive(folder, 'worker', 0):
            common.configure_devices(folder)
            from engine import worker
            from realtime import run_audio
            run_audio(worker(folder))
    elif args.self_check:
        from diagnostics import self_check
        return 0 if self_check(folder)['ok'] else 1
    else:
        from bedroom_audio import BedroomAudio
        api = BedroomAudio(args.data_dir)
        if args.scan or args.list_receivers:
            records = api.refresh() if args.scan else api.receivers()
            if args.output:
                common.write_json(args.output, records)
            elif sys.stdout:
                import json
                print(json.dumps(records, ensure_ascii=False))
        elif args.repair_network:
            api.repair()
        else:
            try:
                with exclusive(api.folder, 'desktop', 0):
                    from desktop import run
                    return run(api, resume=args.resume, configure=args.configure)
            except ControlError as error:
                if error.code != 'busy':
                    raise
                import ctypes
                user = ctypes.WinDLL('user32')
                user.FindWindowW.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p)
                user.FindWindowW.restype = ctypes.c_void_p
                user.ShowWindow.argtypes = (ctypes.c_void_p, ctypes.c_int)
                user.SetForegroundWindow.argtypes = (ctypes.c_void_p,)
                window = user.FindWindowW(None, common.TITLE)
                if window:
                    user.ShowWindow(window, 9)
                    user.SetForegroundWindow(window)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception:
        if sys.stderr:
            traceback.print_exc()
        else:
            args = sys.argv
            folder = common.data_dir(args[args.index('--data-dir')+1] if '--data-dir' in args else None)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'startup-error.log').write_text(traceback.format_exc(), encoding='utf8')
        sys.exit(1)
