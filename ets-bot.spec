# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包配置：生成单文件、无控制台的 GUI exe。
#
# 用法:
#   pyinstaller ets-bot.spec
#
# 产物: dist/ets-bot.exe

import os
import sys

block_cipher = None

# 项目根目录（本 spec 所在目录）
ROOT = os.path.abspath(SPECPATH if 'SPECPATH' in globals() else os.getcwd())

datas = []
# 把示例配置和说明文档带进 exe（首次运行时可复制出来）
for name in ('config.example.json', 'README.md', 'DISCLAIMER.md', 'DONATE.md'):
    p = os.path.join(ROOT, name)
    if os.path.isfile(p):
        datas.append((p, '.'))
# 打赏配置与二维码（存在才打包，作者填好后一起进 exe）
for name in ('donate.json', 'qrcode_wechat.png', 'qrcode_alipay.png'):
    p = os.path.join(ROOT, name)
    if os.path.isfile(p):
        datas.append((p, '.'))

# 可选：把 ETS 自带 ffmpeg 一起打包（体积较大，默认不打包；
# 目标机器装了 E听说 就有 ffmpeg，直接用它）
# FFMPEG = r'C:\Program Files (x86)\ETS\ffmpeg\ffmpeg.exe'
# if os.path.isfile(FFMPEG):
#     datas.append((FFMPEG, 'ffmpeg'))

hiddenimports = [
    'aiohttp',
    'edge_tts',
    'sounddevice',
    'tkinter',
    'tkinter.ttk',
    'tkinter.scrolledtext',
    'asyncio',
    'wave',
    'numpy',
]

a = Analysis(
    [os.path.join(ROOT, 'launcher.py')],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['pytest', 'coverage', 'matplotlib'],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='ets-bot',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,          # 无控制台窗口（纯 GUI）
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
