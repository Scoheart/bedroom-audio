"""Read-only address checks and user-initiated Windows Firewall repair."""
from __future__ import annotations
import asyncio
import ctypes
from ipaddress import ip_address, ip_network
import os
from pathlib import Path
import subprocess
import sys
import time
from common import FROZEN,RESOURCE,discover,read_json


def verified_addresses(devices):
    return {device['address'] for device in devices if device.get('id') and device.get('reachable') and device.get('identity_verified') and device.get('address')}


def missing_addresses(devices, allowed):
    """Compare only freshly checked speakers. Leave special Windows keywords alone."""
    try:
        networks = [ip_network(entry.strip(), strict=False) for entry in allowed.split(',')]
        return {address for address in verified_addresses(devices)
                if not any(ip_address(address) in network for network in networks)}
    except (TypeError, ValueError, AttributeError):
        return set()


def _rule_addresses(program):
    from comtypes.client import CreateObject
    policy = CreateObject('HNetCfg.FwPolicy2', dynamic=True)
    rule = policy.Rules.Item('Bedroom Audio - HomePod UDP')
    if (rule.Enabled and rule.Direction == 1 and rule.Action == 1 and rule.Protocol == 17
            and Path(rule.ApplicationName).resolve() == Path(program).resolve()):
        return rule.RemoteAddresses
    return None


def worker_exe():
    return Path(sys.executable).with_name('BedroomAudio.exe')


def permission_gaps(devices, program=None):
    """A missing or inaccessible rule is inconclusive. Never elevate on discovery."""
    if not FROZEN and program is None:
        return set()
    import comtypes
    comtypes.CoInitialize()
    try:
        return missing_addresses(devices, _rule_addresses(program or worker_exe()))
    except (OSError, AttributeError, TypeError, comtypes.COMError):
        return set()
    finally:
        comtypes.CoUninitialize()


def repair_network(folder):
    if not FROZEN:
        raise RuntimeError('请使用打包后的 BedroomAudio.exe 修复网络许可。')
    devices=asyncio.run(discover(folder,force=True))
    addresses=sorted(verified_addresses(devices))
    if not addresses:
        raise RuntimeError('暂时没有音箱通过地址核验，请稍后再试。')
    request=str(time.time_ns())
    powershell=Path(os.environ['SystemRoot'])/'System32'/'WindowsPowerShell'/'v1.0'/'powershell.exe'
    params=subprocess.list2cmdline(['-NoProfile','-NonInteractive','-File',
        str(RESOURCE/'Repair-HomePod-Network.ps1'),'-Program',str(worker_exe()),
        '-DataDir',str(folder),'-Request',request,'-RemoteAddresses',','.join(addresses)])
    shell=ctypes.WinDLL('shell32',use_last_error=True)
    shell.ShellExecuteW.argtypes=[ctypes.c_void_p,ctypes.c_wchar_p,ctypes.c_wchar_p,
        ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_int]
    shell.ShellExecuteW.restype=ctypes.c_void_p
    result=shell.ShellExecuteW(None,'runas',str(powershell),params,None,0)
    if not result or result<=32:
        raise RuntimeError('网络许可尚未更新：管理员确认被取消或无法启动。')
    deadline=time.monotonic()+90
    while time.monotonic()<deadline:
        answer=read_json(folder/'network-repair.json',{})
        if answer.get('request')==request:
            if not answer.get('ok'):raise RuntimeError(answer.get('error','网络许可更新失败'))
            if set(answer.get('remote_addresses',[]))!=set(addresses):
                raise RuntimeError('实际网络许可范围与核验的音箱地址不一致。')
            return answer
        time.sleep(.25)
    raise RuntimeError('网络许可更新尚未完成，请查看管理员确认或稍后重试。')
