# -*- coding: utf-8 -*-
"""E听说 自动作业助手 —— 图形界面（tkinter，零额外依赖）。

设计语言（轻质感极简工具风）：
  · 背景纯浅灰 #F8F9FA，内容不自带色相
  · 低饱和莫兰迪绿 #52B788，充足留白
  · 统一圆角 RADIUS=8，极淡柔投影，细腻微质感
  · 日志深炭灰 #24292E + 等宽字体 + 拉开行距

线程模型：所有 UI 更新经 queue + 主线程 _pump 完成。
"""
import sys
import os
import math
import queue
import threading
import tkinter as tk
from tkinter import messagebox

from . import run as bot

try:
    from . import __version__ as APP_VERSION
except Exception:
    APP_VERSION = ''

# ================= 配色（低饱和 / 莫兰迪） =================
C_BG = '#E9EDF0'
C_SURFACE = '#FFFFFF'
C_BORDER = '#DCE2E6'
C_TEXT = '#343A40'
C_TEXT_2 = '#495057'
C_MUTED = '#868E96'
C_FAINT = '#ADB5BD'

C_PRIMARY = '#52B788'
C_PRIMARY_LIGHT = '#74C69D'
C_PRIMARY_HOVER = '#40916C'
C_PRIMARY_PRESS = '#2D6A4F'
C_PRIMARY_TEXT = '#2D6A4F'

C_OK = '#52B788'
C_WARN = '#E9B949'
C_ERR = '#E07A5F'
C_UNKNOWN = '#CED4DA'

C_FILL = '#FFFFFF'          # 次要按钮填充
C_FILL_HOVER = '#F5F8F9'

C_LOG_BG = '#24292E'
C_LOG_FG = '#ABB2BF'
C_LOG_SEL = '#3E4451'

C_OK_LOG = '#95D5B2'
C_WARN_LOG = '#E7C66B'
C_ERR_LOG = '#E8A18D'
C_INFO_LOG = '#87B5C9'

FONT = 'Microsoft YaHei UI'
FONT_MONO = 'Consolas'

# ================= 统一规范 =================
RADIUS = 8
BTN_H = 38
BTN_H_SM = 32
GAP = 12
GAP_V = 36           # 模块纵向间距（比上一版再 +30%）
PAD_X = 40           # 页面左右留白
SHADOW = 3


# ================= 绘图工具 =================
def _lerp(c1, c2, t):
    """两个 #RRGGBB 颜色按 t (0~1) 插值。"""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return '#%02x%02x%02x' % tuple(int(a[k] + (b[k] - a[k]) * t) for k in range(3))


def round_rect(canvas, x1, y1, x2, y2, r, fill, outline='', width=1, tags=None):
    """圆角矩形。"""
    r = min(r, max(1, (x2 - x1) // 2), max(1, (y2 - y1) // 2))
    pts = [
        x1 + r, y1, x2 - r, y1, x2, y1,
        x2, y1 + r, x2, y2 - r, x2, y2,
        x2 - r, y2, x1 + r, y2, x1, y2,
        x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, splinesteps=36,
                                 fill=fill, outline=outline, width=width,
                                 tags=tags or ())


def rounded_gradient(canvas, x1, y1, x2, y2, r, c1, c2, tags=None):
    """圆角矩形内填充水平渐变（逐列裁剪，两端自然收圆）。"""
    h = y2 - y1
    if h <= 0 or x2 <= x1:
        return
    for x in range(int(x1), int(x2)):
        dxl = x - x1
        dxr = x2 - x
        dy = 0.0
        if dxl < r:
            dy = max(dy, r - math.sqrt(max(0.0, r * r - (r - dxl) ** 2)))
        if dxr < r:
            dy = max(dy, r - math.sqrt(max(0.0, r * r - (r - dxr) ** 2)))
        t = (x - x1) / max(1, (x2 - x1 - 1))
        canvas.create_line(x, y1 + dy, x, y2 - dy,
                           fill=_lerp(c1, c2, t), tags=tags or ())


class RoundedButton(tk.Canvas):
    """圆角按钮（统一 RADIUS + 柔和 hover + 按压反馈）。"""

    def __init__(self, parent, text, command, width=None, height=BTN_H,
                 fill=C_FILL, hover=C_FILL_HOVER, press=None,
                 fg=C_TEXT_2, hover_fg=None,
                 font=(FONT, 10), bg=None, outline=''):
        bg = bg or parent.cget('bg')
        w = width or (len(text) * 15 + 40)
        super().__init__(parent, width=w, height=height, bg=bg,
                         highlightthickness=0, bd=0, cursor='hand2')
        self._cmd = command
        self._fill, self._hover = fill, hover
        self._press = press or hover
        self._fg = fg
        self._hover_fg = hover_fg or fg
        self._font = font
        self._text = text
        self._cw, self._ch = w, height
        self._outline = outline
        self._enabled = True
        self._draw(fill, fg)
        self.bind('<Button-1>', self._press_evt)
        self.bind('<ButtonRelease-1>', self._release)
        self.bind('<Enter>', self._enter)
        self.bind('<Leave>', self._leave)

    def _draw(self, color, fg=None):
        self.delete('all')
        round_rect(self, 1, 1, self._cw - 1, self._ch - 1, RADIUS,
                   color, outline=self._outline)
        self.create_text(self._cw // 2, self._ch // 2, text=self._text,
                         fill=fg or self._fg, font=self._font)

    def _press_evt(self, _e):
        if self._enabled:
            self._draw(self._press, self._hover_fg)

    def _release(self, _e):
        if not self._enabled:
            return
        self._draw(self._hover, self._hover_fg)
        if self._cmd:
            self._cmd()

    def _enter(self, _e):
        if self._enabled:
            self._draw(self._hover, self._hover_fg)

    def _leave(self, _e):
        if self._enabled:
            self._draw(self._fill, self._fg)

    def set_state(self, enabled):
        self._enabled = enabled
        self.configure(cursor='hand2' if enabled else 'arrow')
        if enabled:
            self._draw(self._fill, self._fg)
        else:
            self._draw('#F1F3F5', C_UNKNOWN)


class StatusCard(tk.Canvas):
    """环境状态卡片：极淡柔投影 + 微立体圆点。"""

    def __init__(self, parent, label, width=190, height=66):
        super().__init__(parent, width=width, height=height + SHADOW,
                         bg=parent.cget('bg'), highlightthickness=0, bd=0)
        self._label = label
        self._cw, self._ch = width, height
        self._color = C_UNKNOWN
        self._value = '检测中…'
        self._draw()

    def _draw(self):
        self.delete('all')
        # 柔投影（0 2px 8px rgba(0,0,0,0.04) 的近似）
        round_rect(self, 3, 3, self._cw - 3, self._ch + 2, RADIUS, '#F2F4F6')
        round_rect(self, 2, 2, self._cw - 2, self._ch + 1, RADIUS, '#F6F8F9')
        # 卡片本体
        round_rect(self, 1, 1, self._cw - 1, self._ch - 1, RADIUS,
                   C_SURFACE, outline=C_BORDER, width=1)
        cy = self._ch // 2
        # 微立体圆点：白色内圈 + 彩色外圈
        self.create_oval(19, cy - 6, 31, cy + 6, fill='#FFFFFF', outline='')
        self.create_oval(21, cy - 4, 29, cy + 4, fill=self._color, outline='')
        self.create_text(42, cy - 11, text=self._label, anchor='w',
                         fill=C_MUTED, font=(FONT, 8))
        self.create_text(42, cy + 11, text=self._value, anchor='w',
                         fill=C_TEXT, font=(FONT, 11, 'bold'))

    def set(self, color, value):
        self._color, self._value = color, value
        self._draw()


class RoundBar(tk.Canvas):
    """胶囊进度条：极浅灰轨道 + 主色渐变填充，高 6px。"""

    def __init__(self, parent, height=6):
        super().__init__(parent, height=height, bg=parent.cget('bg'),
                         highlightthickness=0, bd=0)
        self._h = height
        self._value = 0
        self._max = 100
        self._indeterminate = False
        self._phase = 0.0
        self._job = None
        self.bind('<Configure>', lambda e: self._redraw())

    def _redraw(self):
        w = self.winfo_width()
        h = self._h
        self.delete('all')
        if w <= 2:
            return
        round_rect(self, 0, 0, w, h, h // 2, '#E9ECEF')
        if self._indeterminate:
            seg = max(int(w * 0.26), h)
            span = w + seg
            left = int(self._phase * span) - seg
            x1 = max(0, left)
            x2 = min(w, left + seg)
            if x2 - x1 > 2:
                rounded_gradient(self, x1, 0, x2, h, h // 2,
                                 C_PRIMARY, C_PRIMARY_LIGHT)
        else:
            frac = 0 if not self._max else self._value / self._max
            fw = int(w * frac)
            if fw > 2:
                rounded_gradient(self, 0, 0, max(fw, h), h, h // 2,
                                 C_PRIMARY, C_PRIMARY_LIGHT)

    def set_value(self, value, maximum=None):
        if maximum is not None:
            self._max = max(1, maximum)
        self._value = value
        if self._indeterminate:
            self.stop_indeterminate()
        self._redraw()

    def start_indeterminate(self):
        if self._indeterminate:
            return
        self._indeterminate = True
        self._phase = 0.0
        self._tick()

    def _tick(self):
        if not self._indeterminate:
            return
        self._phase = (self._phase + 0.014) % 1.0
        self._redraw()
        try:
            self._job = self.after(55, self._tick)
        except Exception:
            pass

    def stop_indeterminate(self):
        self._indeterminate = False
        if self._job:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
            self._job = None

    def reset(self):
        self.stop_indeterminate()
        self._value = 0
        self._redraw()


class RoundCheck(tk.Canvas):
    """自定义复选框：圆角小方块，勾选后主色绿底 + 白色对勾。"""

    def __init__(self, parent, text, var, font=(FONT, 9), command=None):
        bg = parent.cget('bg')
        self._var = var
        self._text = text
        self._font = font
        self._cmd = command
        w = 22 + len(text) * 14
        super().__init__(parent, width=w, height=26, bg=bg,
                         highlightthickness=0, bd=0, cursor='hand2')
        self._cw = w
        self._draw()
        self.bind('<Button-1>', self._toggle)

    def _draw(self):
        self.delete('all')
        checked = bool(self._var.get())
        box = 18
        x1, y1 = 2, 4
        x2, y2 = x1 + box, y1 + box
        if checked:
            round_rect(self, x1, y1, x2, y2, 5, C_PRIMARY)
            # 白色对勾
            self.create_line(x1 + 4.5, y1 + 9, x1 + 7.8, y1 + 12.5,
                             x1 + 13.5, y1 + 5.5,
                             fill='#FFFFFF', width=2, capstyle='round',
                             joinstyle='round')
        else:
            round_rect(self, x1, y1, x2, y2, 5, '#FFFFFF',
                       outline='#CED4DA', width=1)
        self.create_text(x2 + 8, 13, text=self._text, anchor='w',
                         fill=C_TEXT_2, font=self._font)

    def _toggle(self, _e):
        self._var.set(not self._var.get())
        self._draw()
        if self._cmd:
            self._cmd()


class TierDropdown(tk.Canvas):
    """档位下拉：点击展开选择（disabled 时灰掉不可点）。"""

    OPTIONS = [('good', '轻'), ('medium', '中'), ('poor', '重'),
               ('random', '随机')]

    def __init__(self, parent, value='good', command=None, width=104, height=30):
        super().__init__(parent, width=width, height=height,
                         bg=parent.cget('bg'), highlightthickness=0, bd=0,
                         cursor='hand2')
        self._value = value
        self._cmd = command
        self._cw, self._ch = width, height
        self._enabled = True
        self._draw()
        self.bind('<Button-1>', lambda e: self._popup())

    def _label(self):
        for k, v in self.OPTIONS:
            if k == self._value:
                return v
        return self.OPTIONS[0][1]

    def _draw(self):
        self.delete('all')
        bg = C_SURFACE if self._enabled else '#EEF2F0'
        fg = C_TEXT_2 if self._enabled else C_UNKNOWN
        outline = C_BORDER if self._enabled else '#E4EBE8'
        round_rect(self, 1, 1, self._cw - 1, self._ch - 1, RADIUS, bg,
                   outline=outline)
        self.create_text(12, self._ch // 2, text=self._label(), anchor='w',
                         fill=fg, font=(FONT, 9))
        x2 = self._cw - 15
        cy = self._ch // 2
        self.create_polygon(x2 - 4, cy - 2, x2 + 4, cy - 2, x2, cy + 3,
                            fill=fg, outline='')

    def _popup(self):
        if not self._enabled:
            return
        m = tk.Menu(self, tearoff=0, font=(FONT, 9))
        for k, v in self.OPTIONS:
            m.add_command(label=v, command=lambda kk=k: self._pick(kk))
        try:
            m.tk_popup(self.winfo_rootx(),
                       self.winfo_rooty() + self._ch + 2)
        finally:
            try:
                m.grab_release()
            except Exception:
                pass

    def _pick(self, key):
        self._value = key
        self._draw()
        if self._cmd:
            self._cmd(key)

    def set_enabled(self, on):
        self._enabled = bool(on)
        self.configure(cursor='hand2' if on else 'arrow')
        self._draw()

    def get(self):
        return self._value


class NumberStepper(tk.Canvas):
    """自定义数字步进器：圆角浅灰底 + 左右加减。"""

    def __init__(self, parent, var, width=92, height=32, minv=1, maxv=50):
        bg = parent.cget('bg')
        super().__init__(parent, width=width, height=height, bg=bg,
                         highlightthickness=0, bd=0)
        self._var = var
        self._cw, self._ch = width, height
        self._min, self._max = minv, maxv
        self._hover = None
        self._draw()
        self.bind('<Button-1>', self._click)
        self.bind('<Motion>', self._motion)
        self.bind('<Leave>', lambda e: self._set_hover(None))

    def _draw(self):
        self.delete('all')
        round_rect(self, 0, 0, self._cw, self._ch, RADIUS, C_FILL)
        third = self._cw // 3
        for i, (label, zone) in enumerate((('−', 'minus'), ('+', 'plus'))):
            x = third // 2 if i == 0 else self._cw - third // 2
            col = C_PRIMARY_TEXT if self._hover == zone else C_MUTED
            self.create_text(x, self._ch // 2, text=label,
                             fill=col, font=(FONT, 12, 'bold'))
        self.create_text(self._cw // 2, self._ch // 2,
                         text=str(self._var.get()), fill=C_TEXT,
                         font=(FONT, 10, 'bold'))

    def _motion(self, e):
        third = self._cw // 3
        zone = 'minus' if e.x < third else ('plus' if e.x > self._cw - third else None)
        self._set_hover(zone)

    def _set_hover(self, zone):
        if zone != self._hover:
            self._hover = zone
            self._draw()

    def _click(self, e):
        third = self._cw // 3
        try:
            v = int(self._var.get())
        except Exception:
            v = self._min
        if e.x < third:
            v = max(self._min, v - 1)
        elif e.x > self._cw - third:
            v = min(self._max, v + 1)
        self._var.set(str(v))
        self._draw()


class _StdoutRedirector:
    """把 print 输出重定向到 GUI 日志框，并同步写入日志文件。"""

    def __init__(self, text_widget, log_file=None, post=None):
        self.text = text_widget
        self.log_file = log_file
        self._post = post or (lambda fn: text_widget.after(0, fn))

    def write(self, s):
        if not s:
            return
        if self.log_file:
            try:
                with open(self.log_file, 'a', encoding='utf-8') as f:
                    f.write(s)
            except Exception:
                pass
        self._post(lambda: self._append(s))

    def _append(self, s):
        tag = None
        if '✅' in s:
            tag = 'ok'
        elif '❌' in s or '[错误]' in s:
            tag = 'err'
        elif '⚠️' in s:
            tag = 'warn'
        elif s.lstrip().startswith('['):
            tag = 'info'
        tags = ('sp', tag) if tag else ('sp',)
        self.text.insert('end', s, tags)
        self.text.see('end')

    def flush(self):
        pass


# ================= 通知设置（用户自己填 token）=================
def _notify_cfg_path():
    return os.path.join(bot.WS, 'notify.json')


def _load_notify_cfg():
    p = _notify_cfg_path()
    if os.path.isfile(p):
        try:
            import json as _j
            with open(p, encoding='utf-8-sig') as f:
                return _j.load(f)
        except Exception:
            pass
    return {'enabled': False, 'provider': 'pushplus', 'token': ''}


def _save_notify_cfg(cfg):
    import json as _j
    p = _notify_cfg_path()
    with open(p, 'w', encoding='utf-8', newline='\n') as f:
        _j.dump(cfg, f, ensure_ascii=False, indent=2)


class MiniDrop(tk.Canvas):
    """通用下拉选择器。"""

    def __init__(self, parent, options, value, command=None,
                 width=190, height=30):
        super().__init__(parent, width=width, height=height,
                         bg=parent.cget('bg'), highlightthickness=0, bd=0,
                         cursor='hand2')
        self._opts = list(options)        # [(key, label), ...]
        self._value = value
        self._cmd = command
        self._cw, self._ch = width, height
        self._draw()
        self.bind('<Button-1>', lambda e: self._popup())

    def _label(self):
        for k, v in self._opts:
            if k == self._value:
                return v
        return self._opts[0][1] if self._opts else ''

    def _draw(self):
        self.delete('all')
        round_rect(self, 1, 1, self._cw - 1, self._ch - 1, RADIUS,
                   C_SURFACE, outline=C_BORDER)
        self.create_text(12, self._ch // 2, text=self._label(), anchor='w',
                         fill=C_TEXT_2, font=(FONT, 9))
        x2 = self._cw - 15
        cy = self._ch // 2
        self.create_polygon(x2 - 4, cy - 2, x2 + 4, cy - 2, x2, cy + 3,
                            fill=C_TEXT_2, outline='')

    def _popup(self):
        m = tk.Menu(self, tearoff=0, font=(FONT, 9))
        for k, v in self._opts:
            m.add_command(label=v, command=lambda kk=k: self._pick(kk))
        try:
            m.tk_popup(self.winfo_rootx(), self.winfo_rooty() + self._ch + 2)
        finally:
            try:
                m.grab_release()
            except Exception:
                pass

    def _pick(self, key):
        self._value = key
        self._draw()
        if self._cmd:
            self._cmd(key)

    def get(self):
        return self._value


class SettingsDialog(tk.Toplevel):
    """设置：手机通知（用户填自己的 token）。"""

    PROVIDERS = [('pushplus', 'PushPlus（微信）'),
                 ('serverchan', 'Server酱（微信）')]

    def __init__(self, parent):
        super().__init__(parent)
        self.title('设置')
        self.configure(bg=C_BG)
        self.resizable(False, False)
        self.transient(parent)
        try:
            self.grab_set()
        except Exception:
            pass

        cfg = _load_notify_cfg()
        pad = 26
        wrap = tk.Frame(self, bg=C_BG, padx=pad, pady=pad)
        wrap.pack(fill='both', expand=True)

        tk.Label(wrap, text='手机通知', font=(FONT, 12, 'bold'),
                 bg=C_BG, fg=C_TEXT).pack(anchor='w')
        tk.Label(wrap, text='作业完成后推送到微信 · 每人填自己的 token',
                 font=(FONT, 8), bg=C_BG, fg=C_MUTED).pack(anchor='w', pady=(2, 16))

        self.en_var = tk.BooleanVar(value=bool(cfg.get('enabled')))
        RoundCheck(wrap, '启用手机通知', self.en_var).pack(anchor='w')

        row = tk.Frame(wrap, bg=C_BG)
        row.pack(fill='x', pady=(16, 0))
        tk.Label(row, text='推送服务', font=(FONT, 9), bg=C_BG, fg=C_MUTED,
                 width=8, anchor='w').pack(side='left')
        self.provider = (cfg.get('provider') or 'pushplus')
        self.prov_dd = MiniDrop(row, self.PROVIDERS, self.provider,
                                self._on_provider)
        self.prov_dd.pack(side='left')

        row2 = tk.Frame(wrap, bg=C_BG)
        row2.pack(fill='x', pady=(12, 0))
        tk.Label(row2, text='Token', font=(FONT, 9), bg=C_BG, fg=C_MUTED,
                 width=8, anchor='w').pack(side='left')
        self.token_var = tk.StringVar(value=(cfg.get('token') or ''))
        tk.Entry(row2, textvariable=self.token_var, font=(FONT, 9),
                 width=34, bg=C_SURFACE, fg=C_TEXT, relief='flat',
                 insertbackground=C_TEXT, highlightthickness=1,
                 highlightbackground=C_BORDER,
                 highlightcolor=C_PRIMARY).pack(side='left', ipady=4)

        self.hint = tk.Label(wrap, text=self._hint(), font=(FONT, 8),
                             bg=C_BG, fg=C_FAINT, justify='left', anchor='w')
        self.hint.pack(fill='x', pady=(12, 0))

        btns = tk.Frame(wrap, bg=C_BG)
        btns.pack(fill='x', pady=(20, 0))
        RoundedButton(btns, '测试发送', self._test, width=104,
                      height=BTN_H_SM, fill=C_FILL, hover=C_FILL_HOVER,
                      press='#DEE2E6', fg=C_TEXT_2, font=(FONT, 9)
                      ).pack(side='left')
        self.tip = tk.Label(btns, text='', font=(FONT, 8), bg=C_BG, fg=C_MUTED)
        self.tip.pack(side='left', padx=(12, 0))
        RoundedButton(btns, '取消', self.destroy, width=80,
                      height=BTN_H_SM, fill=C_FILL, hover=C_FILL_HOVER,
                      press='#DEE2E6', fg=C_TEXT_2, font=(FONT, 9)
                      ).pack(side='right')
        RoundedButton(btns, '保存', self._save, width=88,
                      height=BTN_H_SM, fill=C_PRIMARY,
                      hover=C_PRIMARY_HOVER, press=C_PRIMARY_PRESS,
                      fg='#FFFFFF', font=(FONT, 9, 'bold')
                      ).pack(side='right', padx=(0, 10))

        self.update_idletasks()
        try:
            px = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
            py = parent.winfo_rooty() + 120
            self.geometry('+%d+%d' % (max(0, px), max(0, py)))
        except Exception:
            pass

    def _hint(self):
        if self.provider == 'pushplus':
            return ('获取 Token：\n'
                    '1. 打开 www.pushplus.plus，微信扫码登录\n'
                    '2. 完成实名认证（必须）\n'
                    '3. 关注公众号「PushPlus」\n'
                    '4. 复制页面上的 token 粘贴到上面')
        return ('获取 SendKey：\n'
                '1. 打开 sct.ftqq.com，微信扫码登录\n'
                '2. 按提示扫码关注公众号\n'
                '3. 复制页面上的 SendKey 粘贴到上面')

    def _on_provider(self, key):
        self.provider = key
        self.hint.configure(text=self._hint())

    def _cfg_from_ui(self):
        return {'enabled': bool(self.en_var.get()),
                'provider': self.provider,
                'token': self.token_var.get().strip()}

    def _test(self):
        c = self._cfg_from_ui()
        if not c['token']:
            self.tip.configure(text='请先填写 Token', fg=C_ERR)
            return
        self.tip.configure(text='发送中…', fg=C_MUTED)
        self.update_idletasks()
        ok = bot.notify('E听说助手 · 测试通知',
                        '收到这条说明配置成功 ✅', cfg=c)
        if ok:
            self.tip.configure(text='已发送，请查看微信', fg=C_PRIMARY_TEXT)
        else:
            self.tip.configure(text='发送失败，看日志 [通知] 行', fg=C_ERR)

    def _save(self):
        try:
            _save_notify_cfg(self._cfg_from_ui())
        except Exception as e:
            messagebox.showerror('保存失败', str(e), parent=self)
            return
        self.destroy()


class App:
    def __init__(self, root):
        self.root = root
        root.title('E听说 自动作业助手')
        root.geometry('940x840')
        root.minsize(860, 740)
        root.configure(bg=C_BG)

        self._build_header(root)
        self._build_env(root)
        self._build_actions(root)
        self._build_options(root)
        self._build_progress(root)
        self._build_log(root)

        self._busy = False
        self._uiq = queue.Queue()
        self.root.after(50, self._pump)

        bot.set_progress_cb(self._on_progress)
        self.root.after(300, self.refresh_status)

    # ================= 分区标题 =================
    def _section(self, parent, title, first=False):
        f = tk.Frame(parent, bg=C_BG)
        f.pack(fill='x', padx=PAD_X,
               pady=((20 if first else GAP_V), 10))
        bar = tk.Frame(f, bg=C_PRIMARY, width=2, height=11)
        bar.pack(side='left', padx=(0, 9))
        bar.pack_propagate(False)
        tk.Label(f, text=title, font=(FONT, 9, 'bold'),
                 bg=C_BG, fg=C_TEXT_2).pack(side='left')
        return f

    # ================= 标题 =================
    def _build_header(self, root):
        head = tk.Frame(root, bg=C_BG)
        head.pack(fill='x')
        inner = tk.Frame(head, bg=C_BG)
        inner.pack(fill='x', padx=PAD_X, pady=(20, 18))

        left = tk.Frame(inner, bg=C_BG)
        left.pack(side='left', anchor='w')
        tk.Label(left, text='E听说 自动作业助手', font=(FONT, 16, 'bold'),
                 bg=C_BG, fg=C_TEXT).pack(anchor='w')
        tk.Label(left, text='全自动朗读并提交 · 单词 / 分句 / 跟读 / 逐句跟读 / 短文 / 词汇训练',
                 font=(FONT, 8), bg=C_BG, fg=C_MUTED).pack(anchor='w', pady=(4, 0))

        if APP_VERSION:
            tk.Label(inner, text='v' + APP_VERSION, font=(FONT, 8),
                     bg=C_BG, fg='#C3CBD1').pack(side='right', anchor='n')

        tk.Frame(root, bg=C_BORDER, height=1).pack(fill='x')

    # ================= 环境 =================
    def _build_env(self, root):
        self._section(root, '环境', first=True)
        row = tk.Frame(root, bg=C_BG)
        row.pack(fill='x', padx=PAD_X)
        self.card_client = StatusCard(row, '客户端（CDP）', width=190)
        self.card_client.pack(side='left', padx=(0, GAP))
        self.card_cable = StatusCard(row, '虚拟声卡', width=190)
        self.card_cable.pack(side='left', padx=(0, GAP))
        self.card_admin = StatusCard(row, '管理员权限', width=190)
        self.card_admin.pack(side='left', padx=(0, GAP))

        self.btn_recheck = RoundedButton(
            row, '重新检测', self.refresh_status, width=96, height=BTN_H_SM,
            fill=C_FILL, hover=C_FILL_HOVER, press='#DEE2E6',
            fg=C_MUTED, hover_fg=C_TEXT_2, font=(FONT, 9))
        self.btn_recheck.pack(side='right', pady=(SHADOW, 0))

    # ================= 操作 =================
    def _build_actions(self, root):
        self._section(root, '操作')

        row1 = tk.Frame(root, bg=C_BG)
        row1.pack(fill='x', padx=PAD_X)
        self.btn_check = RoundedButton(
            row1, '① 检查环境', self.on_check, width=134,
            fill=C_FILL, hover=C_FILL_HOVER, press='#DEE2E6',
            fg=C_TEXT_2, hover_fg=C_TEXT, font=(FONT, 10))
        self.btn_check.pack(side='left', padx=(0, GAP))
        self.btn_list = RoundedButton(
            row1, '② 刷新列表', self.on_list, width=134,
            fill=C_FILL, hover=C_FILL_HOVER, press='#DEE2E6',
            fg=C_TEXT_2, hover_fg=C_TEXT, font=(FONT, 10))
        self.btn_list.pack(side='left', padx=(0, GAP))
        self.btn_do = RoundedButton(
            row1, '③ 开始做作业', self.on_do, width=182,
            fill=C_PRIMARY, hover=C_PRIMARY_HOVER, press=C_PRIMARY_PRESS,
            fg='#FFFFFF', font=(FONT, 10, 'bold'))
        self.btn_do.pack(side='left')
        self.btn_do_all = RoundedButton(
            row1, '④ 全部做完', self.on_do_all, width=142,
            fill='#EAF7F0', hover='#E0F2E9', press='#D5EDE2',
            fg=C_PRIMARY_TEXT, hover_fg=C_PRIMARY_TEXT,
            font=(FONT, 10))
        self.btn_do_all.pack(side='left', padx=(GAP, 0))

        row2 = tk.Frame(root, bg=C_BG)
        row2.pack(fill='x', padx=PAD_X, pady=(GAP, 0))
        self.btn_status = RoundedButton(
            row2, '查看分数', self.on_status, width=114,
            fill=C_FILL, hover=C_FILL_HOVER, press='#DEE2E6',
            fg=C_TEXT_2, hover_fg=C_TEXT, font=(FONT, 9))
        self.btn_status.pack(side='left', padx=(0, GAP))
        self.btn_diag = RoundedButton(
            row2, '诊断', self.on_diagnose, width=90,
            fill=C_FILL, hover=C_FILL_HOVER, press='#DEE2E6',
            fg=C_TEXT_2, hover_fg=C_TEXT, font=(FONT, 9))
        self.btn_diag.pack(side='left', padx=(0, GAP))
        self.btn_clear = RoundedButton(
            row2, '清空日志', self.on_clear, width=102,
            fill=C_FILL, hover=C_FILL_HOVER, press='#DEE2E6',
            fg=C_TEXT_2, hover_fg=C_TEXT, font=(FONT, 9))
        self.btn_clear.pack(side='left')

        self.btn_settings = RoundedButton(
            row2, '设置', self.on_settings, width=80,
            fill=C_FILL, hover=C_FILL_HOVER, press='#DEE2E6',
            fg=C_TEXT_2, hover_fg=C_TEXT, font=(FONT, 9))
        self.btn_settings.pack(side='left', padx=(GAP, 0))

        # 打赏：透明背景 + 浅灰文字，仅 hover 出现浅灰底
        self.btn_donate = RoundedButton(
            row2, '❤ 打赏', self.on_donate, width=66, height=BTN_H_SM,
            fill=C_BG, hover=C_FILL, press=C_FILL,
            fg=C_FAINT, hover_fg=C_MUTED, font=(FONT, 8), outline='')
        self.btn_donate.pack(side='right')

    # ================= 选项 =================
    def _build_options(self, root):
        self._section(root, '选项')
        row = tk.Frame(root, bg=C_BG)
        row.pack(fill='x', padx=PAD_X)
        tk.Label(row, text='做第几份', font=(FONT, 9), bg=C_BG,
                 fg=C_MUTED).pack(side='left')
        self.idx_var = tk.StringVar(value='1')
        NumberStepper(row, self.idx_var, width=92, height=32).pack(
            side='left', padx=(10, 24))
        self.auto_submit = tk.BooleanVar(value=True)
        RoundCheck(row, '自动提交', self.auto_submit).pack(side='left')

        # ---- 控分（默认关，勾选后档位下拉才可用）----
        self.sc_var = tk.BooleanVar(value=False)
        self.sc_check = RoundCheck(row, '控分', self.sc_var,
                                   command=self._on_score_control)
        self.sc_check.pack(side='left', padx=(26, 8))
        self.tier_dd = TierDropdown(row, value='good',
                                    command=self._on_tier_change)
        self.tier_dd.pack(side='left')
        self.tier_dd.set_enabled(False)

        tk.Label(row, text='可先手动进入作业',
                 font=(FONT, 8), bg=C_BG, fg='#DEE2E6').pack(side='right')

    # ================= 进度 =================
    def _build_progress(self, root):
        self._section(root, '进度')
        wrap = tk.Frame(root, bg=C_BG)
        wrap.pack(fill='x', padx=PAD_X)

        self.status_var = tk.StringVar(value='就绪')
        tk.Label(wrap, textvariable=self.status_var, font=(FONT, 10, 'bold'),
                 bg=C_BG, fg=C_PRIMARY_TEXT, anchor='w').pack(fill='x')

        barrow = tk.Frame(wrap, bg=C_BG)
        barrow.pack(fill='x', pady=(12, 0))
        self.bar = RoundBar(barrow, height=6)
        self.bar.pack(side='left', fill='x', expand=True, pady=(7, 0))

        self.count_var = tk.StringVar(value='—')
        tk.Label(barrow, textvariable=self.count_var,
                 font=(FONT_MONO, 10, 'bold'),
                 bg=C_BG, fg=C_MUTED, width=9, anchor='w'
                 ).pack(side='left', padx=(14, 0))

    # ================= 日志 =================
    def _build_log(self, root):
        self._section(root, '日志')
        wrap = tk.Frame(root, bg=C_BG)
        wrap.pack(fill='both', expand=True, padx=PAD_X, pady=(0, 26))

        self.log_canvas = tk.Canvas(wrap, bg=C_BG, highlightthickness=0, bd=0)
        self.log_canvas.pack(fill='both', expand=True)

        import tkinter.scrolledtext as st
        self.log = st.ScrolledText(
            self.log_canvas, font=(FONT_MONO, 10),
            bg=C_LOG_BG, fg=C_LOG_FG, insertbackground=C_LOG_FG,
            relief='flat', bd=0, padx=16, pady=14, wrap='word',
            selectbackground=C_LOG_SEL, selectforeground='#FFFFFF')
        self._log_win = self.log_canvas.create_window(
            0, 0, anchor='nw', window=self.log)

        # 细软滚动条
        try:
            self.log.vbar.configure(width=8, bg='#3A4147', troughcolor=C_LOG_BG,
                                    borderwidth=0, relief='flat',
                                    activebackground='#4A5259',
                                    highlightthickness=0)
        except Exception:
            pass

        def _relayout(e):
            self.log_canvas.delete('bg')
            round_rect(self.log_canvas, 0, 0, e.width - 1, e.height - 1,
                       RADIUS, C_LOG_BG, tags='bg')
            self.log_canvas.tag_lower('bg')
            inset = RADIUS
            self.log_canvas.itemconfig(
                self._log_win, width=max(10, e.width - inset * 2),
                height=max(10, e.height - inset * 2))
            self.log_canvas.coords(self._log_win, inset, inset)

        self.log_canvas.bind('<Configure>', _relayout)

        # 行距 1.6 的近似（10pt 字号 + 5px 行间距）
        self.log.tag_configure('sp', spacing1=2, spacing2=5, spacing3=2)
        self.log.tag_configure('ok', foreground=C_OK_LOG)
        self.log.tag_configure('err', foreground=C_ERR_LOG)
        self.log.tag_configure('warn', foreground=C_WARN_LOG)
        self.log.tag_configure('info', foreground=C_INFO_LOG)

    # ================= 线程安全的 UI 更新 =================
    def _post(self, fn):
        self._uiq.put(fn)

    def _pump(self):
        try:
            while True:
                fn = self._uiq.get_nowait()
                try:
                    fn()
                except Exception:
                    pass
        except queue.Empty:
            pass
        try:
            self.root.after(50, self._pump)
        except Exception:
            pass

    # ================= 环境状态 =================
    def refresh_status(self):
        self.card_client.set(C_UNKNOWN, '检测中…')
        self.card_cable.set(C_UNKNOWN, '检测中…')
        self.card_admin.set(C_UNKNOWN, '检测中…')

        def job():
            try:
                client = bool(bot.port_open())
            except Exception:
                client = False
            try:
                import sounddevice as sd
                devs = [d['name'] for d in sd.query_devices()]
                cable = any(bot.CONFIG['cable_render'] in d for d in devs)
            except Exception:
                cable = False
            try:
                admin = bool(bot.is_admin())
            except Exception:
                admin = False

            def apply():
                self.card_client.set(C_OK if client else C_ERR,
                                     '已连接' if client else '未运行')
                self.card_cable.set(C_OK if cable else C_ERR,
                                    '已安装' if cable else '未检测到')
                self.card_admin.set(C_OK if admin else C_WARN,
                                    '已授权' if admin else '未授权')
            self._post(apply)

        threading.Thread(target=job, daemon=True).start()

    # ================= 进度 =================
    def _on_progress(self, msg, cur=None, total=None):
        self._post(lambda: self._apply_progress(msg, cur, total))

    def _apply_progress(self, msg, cur, total):
        self.status_var.set(msg)
        if cur is not None and total:
            self.count_var.set('%d / %d' % (cur, total))
            self.bar.set_value(cur, total)
        else:
            self.count_var.set('—')
            self.bar.start_indeterminate()

    # ================= 任务 =================
    def _all_buttons(self):
        return (self.btn_check, self.btn_list, self.btn_do, self.btn_do_all,
                self.btn_status, self.btn_diag, self.btn_clear, self.btn_donate)

    def _set_busy(self, busy, msg=''):
        self._busy = busy
        for b in self._all_buttons():
            b.set_state(not busy)
        if busy:
            if not msg:
                self.status_var.set('处理中…')
                self.count_var.set('—')
        else:
            self.status_var.set(msg or '就绪')
            self.count_var.set('—')
            self.bar.reset()

    def _task(self, fn, done_msg='完成'):
        if self._busy:
            messagebox.showinfo('提示', '任务进行中，请稍候')
            return
        self._sync_score_control()
        self._set_busy(True)
        import time
        log_file = os.path.join(bot.DATA_DIR, 'ets_bot.log')
        post = self._post

        def runner():
            old = sys.stdout
            sys.stdout = _StdoutRedirector(self.log, log_file, post=post)
            try:
                with open(log_file, 'a', encoding='utf-8') as f:
                    f.write('\n===== %s =====\n' % time.strftime('%Y-%m-%d %H:%M:%S'))
                fn()
                post(lambda: self._set_busy(False, done_msg))
            except Exception as e:
                err = str(e)
                post(lambda: self._set_busy(False, '出错: ' + err))
                post(lambda: self.log.insert('end', '\n[错误] ' + err + '\n',
                                             ('sp', 'err')))
            finally:
                sys.stdout = old
                post(self.refresh_status)

        threading.Thread(target=runner, daemon=True).start()

    # ================= 按钮回调 =================
    def on_check(self):
        self._task(bot.setup, '环境检查完成')

    def on_list(self):
        def job():
            bot.launch_client()
            bot.go_list()
            print(bot.cdp_text()[:3000])
        self._task(job, '列表已刷新')

    def _on_score_control(self):
        on = bool(self.sc_var.get())
        self.tier_dd.set_enabled(on)
        try:
            bot.CONFIG['score_control'] = on
        except Exception:
            pass
        print('[控分] %s' % ('已开启，档位: %s' % self.tier_dd.get() if on else '已关闭'))

    def _on_tier_change(self, key):
        try:
            bot.CONFIG['score_tier'] = key
        except Exception:
            pass
        print('[控分] 档位切换为: %s' % key)

    def _sync_score_control(self):
        try:
            bot.CONFIG['score_control'] = bool(self.sc_var.get())
            bot.CONFIG['score_tier'] = self.tier_dd.get()
        except Exception:
            pass

    def on_do(self):
        if not messagebox.askyesno(
                '确认', '将自动完成第 %s 份待完成作业，确认开始？' % self.idx_var.get()):
            return
        idx = int(self.idx_var.get() or 1)
        self._task(lambda: bot.cmd_do(idx), '作业完成（见下方日志）')

    def on_do_all(self):
        if not messagebox.askyesno(
                '确认',
                '将依次完成【所有】待完成作业：\n\n'
                '· 每份做完自动回列表做下一份\n'
                '· 遇到付费/过期/不支持的会跳过并停止\n'
                '· 耗时较长，中途别动电脑\n\n'
                '确认开始？'):
            return
        self._task(bot.cmd_do_all, '全部作业处理完成（见日志）')

    def on_status(self):
        self._task(lambda: print(bot.cdp_text()[:2000]), '已读取页面')

    def on_diagnose(self):
        self._task(bot.cmd_diagnose, '诊断完成（诊断文件已保存）')

    def on_donate(self):
        cfg = bot.load_donate_config()
        if not cfg:
            messagebox.showinfo(
                '❤️ 支持作者',
                '作者暂未配置打赏方式。\n\n'
                '如果这个软件帮到了你，欢迎去项目主页点个 Star ⭐\n'
                '或把软件推荐给需要的同学～')
            return

        url = (cfg.get('url') or '').strip()
        if url:
            import webbrowser
            webbrowser.open(url)
            return

        qr_items = []
        for key, label in (('wechat_qr', '微信'), ('alipay_qr', '支付宝')):
            p = cfg.get(key)
            if p and os.path.isfile(p):
                qr_items.append((label, p))

        if not qr_items:
            messagebox.showinfo('❤️ 支持作者', cfg.get('message') or '感谢支持！')
            return

        win = tk.Toplevel(self.root)
        win.title('❤️ 支持作者')
        win.resizable(False, False)
        win.configure(bg=C_SURFACE)
        msg = cfg.get('message') or '如果这个软件帮到了你，欢迎请我喝杯咖啡 ☕'
        tk.Label(win, text=msg, font=(FONT, 10, 'bold'), bg=C_SURFACE,
                 fg=C_TEXT, padx=18, pady=14).pack()
        frame = tk.Frame(win, bg=C_SURFACE, padx=12, pady=8)
        frame.pack()
        for i, (label, path) in enumerate(qr_items):
            try:
                img = tk.PhotoImage(file=path)
                if img.width() > 260:
                    factor = max(1, img.width() // 260)
                    img = img.subsample(factor, factor)
                box = tk.Frame(frame, bg=C_SURFACE)
                box.grid(row=0, column=i, padx=14)
                tk.Label(box, text=label, font=(FONT, 9, 'bold'),
                         bg=C_SURFACE, fg=C_TEXT).pack()
                lbl = tk.Label(box, image=img, bg=C_SURFACE)
                lbl.image = img
                lbl.pack(pady=(4, 0))
            except Exception as e:
                tk.Label(frame, text='%s 二维码加载失败: %s' % (label, e),
                         bg=C_SURFACE, fg=C_ERR).grid(row=0, column=i)
        tk.Button(win, text='关闭', command=win.destroy, font=(FONT, 9),
                  relief='flat', bd=0, bg=C_PRIMARY, fg='white',
                  padx=26, pady=6, cursor='hand2').pack(pady=14)

    def on_settings(self):
        try:
            SettingsDialog(self.root)
        except Exception as e:
            messagebox.showerror('设置', str(e))

    def on_clear(self):
        self.log.delete('1.0', 'end')
        self.status_var.set('就绪')
        self.count_var.set('—')


def main():
    root = tk.Tk()
    try:
        root.iconbitmap(default='')
    except Exception:
        pass
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
