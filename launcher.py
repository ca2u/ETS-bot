#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ets-bot 图形界面启动入口（供 PyInstaller 打包成 exe）。

双击 exe 后直接进入 GUI，不弹控制台。
"""
import sys
import os

# PyInstaller onefile：把打包资源解压目录加到 sys.path
if getattr(sys, 'frozen', False):
    base = getattr(sys, '_MEIPASS', os.path.dirname(sys.executable))
    if base not in sys.path:
        sys.path.insert(0, base)

from ets_bot.gui import main  # noqa: E402

if __name__ == '__main__':
    main()
