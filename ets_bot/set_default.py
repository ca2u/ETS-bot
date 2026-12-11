# -*- coding: utf-8 -*-
"""列出音频端点 + 用 IPolicyConfig 设置默认输入/输出设备
设备 ID 直接从注册表 MMDevices 读取（避免复杂的 COM 枚举）。
用法:
  python set_default.py list                          # 列出 render/capture 端点
  python set_default.py set-input "CABLE Output"      # 设默认输入
  python set_default.py set-render "CABLE In 16 Ch"   # 设默认输出
"""
import ctypes, sys, winreg
from ctypes import wintypes

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


CLSID_POLICYCONFIG = GUID(0x870af99c, 0x171d, 0x4f9e, (ctypes.c_ubyte * 8)(0xaf, 0x0d, 0xe6, 0x3d, 0xf4, 0x0c, 0x2b, 0xc9))
IID_IPOLICYCONFIG = GUID(0xf8679f50, 0x850a, 0x41cf, (ctypes.c_ubyte * 8)(0x9c, 0x72, 0x43, 0x0f, 0x29, 0x02, 0x90, 0xc8))
CLSCTX_ALL = 0x17
eConsole, eMultimedia, eCommunications = 0, 1, 2


def _friendly_name(props_key):
    # PKEY_Device_FriendlyName = {a45c254e-df1c-4efd-8020-67d146a850e0},14
    try:
        with winreg.OpenKey(props_key, '') as k:
            for i in range(winreg.QueryInfoKey(k)[1]):
                name, val, _ = winreg.EnumValue(k, i)
                if 'a45c254e' in name.lower() or name.startswith('{a45c254e'):
                    return val
    except Exception:
        pass
    return None


def enumerate_endpoints(kind):
    """kind: 'Render' 或 'Capture'，返回 [(device_id, friendly_name)]"""
    base = r'SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio'
    hklm = winreg.ConnectRegistry(None, winreg.HKEY_LOCAL_MACHINE)
    result = []
    try:
        with winreg.OpenKey(hklm, base + '\\' + kind) as k:
            n = winreg.QueryInfoKey(k)[0]
            for i in range(n):
                guid = winreg.EnumKey(k, i)
                device_id = ('{0.0.0.00000000}.' if kind == 'Render' else '{0.0.1.00000000}.') + guid
                with winreg.OpenKey(k, guid) as dk:
                    state = winreg.QueryValueEx(dk, 'DeviceState')[0] if True else 0
                    try:
                        state = winreg.QueryValueEx(dk, 'DeviceState')[0]
                    except Exception:
                        state = -1
                name = _friendly_name(hklm, base, kind, guid)
                result.append((device_id, name, state))
    except Exception as e:
        print('enum err:', e)
    return result


def _friendly_name2(reg, base, kind, guid):
    try:
        with winreg.OpenKey(reg, f'{base}\\{kind}\\{guid}\\Properties') as k:
            for i in range(winreg.QueryInfoKey(k)[1]):
                name, val, _ = winreg.EnumValue(k, i)
                if 'a45c254e' in name.lower():
                    return val
    except Exception:
        pass
    return None


def enumerate2(kind):
    base = r'SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio'
    hklm = winreg.ConnectRegistry(None, winreg.HKEY_LOCAL_MACHINE)
    result = []
    try:
        with winreg.OpenKey(hklm, base + '\\' + kind) as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                guid = winreg.EnumKey(k, i)
                device_id = ('{0.0.0.00000000}.' if kind == 'Render' else '{0.0.1.00000000}.') + guid
                try:
                    with winreg.OpenKey(k, guid) as dk:
                        state = winreg.QueryValueEx(dk, 'DeviceState')[0]
                except Exception:
                    state = -1
                name = _friendly_name2(hklm, base, kind, guid)
                result.append((device_id, name, state))
    except Exception as e:
        print('enum err:', e)
    return result


def set_default(device_id, roles=(eConsole, eMultimedia, eCommunications)):
    ole32 = ctypes.WinDLL('ole32')
    ole32.CoInitialize(None)
    ole32.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, wintypes.DWORD,
                                       ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
    ole32.CoCreateInstance.restype = ctypes.c_long
    pc = ctypes.c_void_p()
    hr = ole32.CoCreateInstance(ctypes.byref(CLSID_POLICYCONFIG), None, CLSCTX_ALL,
                                ctypes.byref(IID_IPOLICYCONFIG), ctypes.byref(pc))
    if hr != 0 or not pc:
        print('CoCreateInstance IPolicyConfig failed', hex(hr & 0xffffffff)); return False
    vtable = ctypes.cast(pc, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))
    # SetDefaultEndpoint 在 vtable 索引 13
    SetDefaultEndpoint = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int)(
        vtable[0][13])
    ok = True
    for role in roles:
        hr = SetDefaultEndpoint(pc, device_id, role)
        print(f'  SetDefaultEndpoint role={role} hr={hex(hr & 0xffffffff)}')
        ok = ok and hr == 0
    # Release
    ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[0][2])(pc)
    return ok


def main():
    args = sys.argv[1:]
    if not args or args[0] == 'list':
        print('=== Render ===')
        for did, name, st in enumerate2('Render'):
            print(f'  state={st} [{name}] {did}')
        print('=== Capture ===')
        for did, name, st in enumerate2('Capture'):
            print(f'  state={st} [{name}] {did}')
        return 0
    cmd, key = args[0], args[1]
    kind = 'Capture' if cmd == 'set-input' else 'Render'
    target = None
    for did, name, st in enumerate2(kind):
        if name and key.lower() in name.lower() and st == 1:
            target = did
            print(f'目标: [{name}] {did}')
            break
    if not target:
        print('未找到目标设备:', key, '（可能 state != 1）')
        return 2
    ok = set_default(target)
    print('设置完成' if ok else '设置失败')
    return 0 if ok else 3


if __name__ == '__main__':
    import traceback
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(99)
