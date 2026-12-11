#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
E听说 自动作业机器人（可移植版）
=================================

把之前反复摸索出来的整套流程固化成一个脚本：启动客户端 → 进入作业 →
自动识别题型 → 合成朗读音频 → 注入虚拟声卡录音 → 提交 → 报告分数。

用法:
  python run.py setup                 # 环境检查（客户端/虚拟声卡/依赖/设备）
  python run.py list                  # 列出待完成/已完成作业
  python run.py do <序号>             # 做第 <序号> 份待完成作业（1=列表第一份）
  python run.py all [上限]            # 一键做完所有待完成作业（默认最多 30 份）
  python run.py status                # 报告当前页面上的各题分数
  python run.py restart               # 重启客户端（含 VB-Cable 崩溃规避）

依赖:
  pip install edge-tts sounddevice   （本包 pylib/ 已内置，可直接用）
  Node.js（运行 cdp.js 控制客户端，DSH 自带 runtime 即可）

已知限制:
  - 付费作业（如"听说模拟"）需要有效的 E 卡，过期会弹"E卡升级"付费墙，脚本无法绕过。
  - 极少数短语（"draw to a close" / "last but not least" 这类独立短语）录音可能卡住，
    脚本有超时保护但可能得 0 分；整句/单词不受影响。
"""
import os
import random as _rand_mod
import sys
import json
import time
import re
import subprocess
import tempfile
import glob

def _resolve_base_dir():
    """运行根目录：源码时为仓库根（run.py 上两级）；exe 时为 exe 所在目录。"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    here = os.path.dirname(os.path.abspath(__file__))
    parent = os.path.dirname(here)
    if os.path.isfile(os.path.join(parent, 'pyproject.toml')):
        return parent
    return here


WS = _resolve_base_dir()
PKG_DIR = os.path.dirname(os.path.abspath(__file__))


def _resolve_data_dir():
    """可写数据目录：源码用仓库根；exe 用临时目录（避免 Program Files 无写权限）。"""
    if getattr(sys, 'frozen', False):
        d = os.path.join(tempfile.gettempdir(), 'ets_bot')
        os.makedirs(d, exist_ok=True)
        return d
    return WS


DATA_DIR = _resolve_data_dir()

# ---------------------------------------------------------------- 配置
CONFIG = {
    'ets_dir': r'C:\Program Files (x86)\ETS',
    'ets_exe': r'C:\Program Files (x86)\ETS\ETSShell.exe',
    'mq_server': r'C:\Program Files (x86)\ETS\mq_server\ets_mq_server.exe',
    'ffmpeg': r'C:\Program Files (x86)\ETS\ffmpeg\ffmpeg.exe',
    'cable_instance': r'ROOT\VB-AUDIO_VIRTUAL_CABLE\0000',
    'cable_render': 'CABLE',
    'cable_capture': 'CABLE Output',
    'voice': 'en-US-AriaNeural',
    'cdp_port': 10086,
    'settle': 18,          # 每句/每词录完后等待评分的秒数（自动停止模式）
    'nav_pause': 2.0,      # 点"下一题/下一句"后的停顿
    # ---- 控分 ----
    'score_control': False,      # 控分开关（默认关 = 不控制，用原始音频）
    'score_tier': 'good',        # 开启后的档位：good / medium / poor / random
    'tier_jitter': 0.05,         # 每次运行音量的随机抖动幅度
}

# 题型识别用的关键字
READALOUD_HASH = 'readaloud'      # 单词/句子跟读：一次一题，有"下一题"
SENTENCE_HASH = 'readsentence'   # 分句练习：一页多句，每句独立按钮


def load_config():
    """若仓库根目录存在 config.json，合并到 CONFIG（用户可覆盖路径/设备/语音）。"""
    import json as _json
    path = os.path.join(WS, 'config.json')
    if os.path.isfile(path):
        try:
            with open(path, encoding='utf-8') as f:
                CONFIG.update(_json.load(f))
            print('[config] 已加载 config.json')
        except Exception as e:  # 配置错误不致命
            print('[config] 加载失败:', e)


# ---------------------------------------------------------------- 手机通知
def _notify_load():
    """读取 notify.json（exe 同目录）。未配置/未启用返回 None。"""
    p = os.path.join(WS, 'notify.json')
    if not os.path.isfile(p):
        return None
    try:
        import json as _j
        with open(p, encoding='utf-8-sig') as f:   # 兼容带 BOM 的编辑器
            c = _j.load(f)
    except Exception as e:
        print('  [通知] notify.json 读取失败: %s' % e)
        return None
    if not c.get('enabled'):
        return None
    if not (c.get('token') or '').strip():
        print('  [通知] notify.json 里没有 token')
        return None
    return c


def notify(title, content, cfg=None):
    """发手机通知。支持 PushPlus / Server酱。任何失败都只打印，不影响作业。

    cfg 不为 None 时直接用它（用于设置页的「测试发送」）。
    """
    if cfg is None:
        cfg = _notify_load()
    if not cfg:
        return False
    provider = (cfg.get('provider') or 'pushplus').strip().lower()
    token = (cfg.get('token') or '').strip()
    try:
        import ssl as _ssl
        import urllib.request as _u
        import urllib.parse as _up
        ctx = _ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = _ssl.CERT_NONE

        if provider == 'pushplus':
            body = json.dumps({'token': token, 'title': title,
                               'content': content, 'template': 'txt'}).encode('utf-8')
            req = _u.Request('https://www.pushplus.plus/send', data=body,
                             headers={'Content-Type': 'application/json',
                                      'User-Agent': 'ets-bot'},
                             method='POST')
            with _u.urlopen(req, timeout=8, context=ctx) as r:
                txt = r.read().decode('utf-8', 'replace')
            if '"code":200' in txt:
                print('  [通知] ✓ 已发送到手机')
                return True
            print('  [通知] PushPlus 返回: %s' % txt[:160])
            return False

        if provider == 'serverchan':
            url = 'https://sctapi.ftqq.com/%s.send' % token
            body = _up.urlencode({'title': title, 'desp': content}).encode('utf-8')
            req = _u.Request(url, data=body,
                             headers={'Content-Type': 'application/x-www-form-urlencoded',
                                      'User-Agent': 'ets-bot'},
                             method='POST')
            with _u.urlopen(req, timeout=8, context=ctx) as r:
                txt = r.read().decode('utf-8', 'replace')
            if '"code":0' in txt or '"errno":0' in txt:
                print('  [通知] ✓ 已发送到手机')
                return True
            print('  [通知] Server酱 返回: %s' % txt[:160])
            return False

        print('  [通知] 未知 provider: %s（支持 pushplus / serverchan）' % provider)
        return False
    except Exception as e:
        print('  [通知] 发送失败（不影响作业）: %s' % e)
        return False


def notify_homework_done(score, name=''):
    """作业完成通知。返回是否发送成功。"""
    try:
        t = '✅ 作业完成'
        if name:
            t += ' · %s' % name
        body = '得分：%s\n时间：%s' % (
            score or '?', time.strftime('%Y-%m-%d %H:%M:%S'))
        return notify(t, body)
    except Exception:
        return False


def load_donate_config():
    """读取打赏配置（donate.json）。返回 dict 或 None。

    支持字段:
      url        : 打赏链接（爱发电/GitHub Sponsors/BuyMeACoffee），优先打开
      wechat_qr  : 微信赞赏码图片路径（相对仓库根/exe 目录）
      alipay_qr  : 支付宝收款码图片路径
      message    : 显示给用户的感谢语
    """
    bases = []
    # PyInstaller onefile：打包进去的资源解压在 _MEIPASS 根目录
    if getattr(sys, 'frozen', False):
        meipass = getattr(sys, '_MEIPASS', None)
        if meipass:
            bases.append(meipass)
    bases.extend([WS, PKG_DIR])
    for base in bases:
        path = os.path.join(base, 'donate.json')
        if os.path.isfile(path):
            try:
                with open(path, encoding='utf-8') as f:
                    cfg = json.load(f)
                # 把相对路径转成绝对路径
                for key in ('wechat_qr', 'alipay_qr'):
                    if cfg.get(key) and not os.path.isabs(cfg[key]):
                        cfg[key] = os.path.join(base, cfg[key])
                return cfg
            except Exception as e:
                print('[donate] 读取 donate.json 失败:', e)
    return None


load_config()

# ---------------------------------------------------------------- 运行环境
def ensure_pylib():
    lib = os.path.join(WS, 'pylib')
    if os.path.isdir(lib) and lib not in sys.path:
        sys.path.insert(0, lib)

PY = sys.executable
PORT = CONFIG['cdp_port']

ensure_pylib()

# ---------------------------------------------------------------- 进度回调（GUI 用）
_PROGRESS_CB = None


def set_progress_cb(cb):
    """注册进度回调 cb(msg, cur=None, total=None)，GUI 启动时调用。"""
    global _PROGRESS_CB
    _PROGRESS_CB = cb


def _progress(msg, cur=None, total=None):
    """上报进度（无回调时静默忽略）。"""
    cb = _PROGRESS_CB
    if cb:
        try:
            cb(msg, cur, total)
        except Exception:
            pass

# ---------------------------------------------------------------- CDP 基础
try:
    from cdp import cdp_eval, cdp_alive, cdp_screenshot
except ImportError:  # 兼容从仓库根目录运行
    from ets_bot.cdp import cdp_eval, cdp_alive, cdp_screenshot

def cdp(js, timeout=40):
    """在客户端页面执行 JS，返回结果（字符串/对象）。"""
    try:
        return cdp_eval(PORT, js, timeout)
    except Exception as e:
        print('[cdp]', e)
        return None

def cdp_text():
    t = cdp('document.body.innerText')
    return t if isinstance(t, str) else ''

_click_text_tpl = """(function(){
  var want = %s;
  var els = document.querySelectorAll('button,.btn,[onclick],div,span,a');
  for (var i=0;i<els.length;i++){
    var e = els[i];
    if (e.offsetParent === null) continue;
    var s = (e.innerText||'').trim();
    if (s === want) { e.click(); return {ok:1}; }
  }
  return {ok:0};
})()"""

def click_text(text):
    return cdp(_click_text_tpl % json.dumps(text))

_click_sel_tpl = """(function(){
  var e = document.querySelector(%s);
  if (e) { e.click(); return {ok:1}; }
  return {ok:0};
})()"""

def click_sel(sel):
    return cdp(_click_sel_tpl % json.dumps(sel))

# ---- 开始练习按钮：旧版按 class，新版按文字（「重新练习」等）----
START_TEXTS = ['开始练习', '继续练习', '重新练习', '去练习',
               '补交练习', '开始做题', '立即开始']

_start_btn_js = """(function(){
  var e = document.querySelector('.start-btn, .start-btn1');
  if (e && e.offsetParent !== null) return {ok:1, via:'class'};
  var want = ['开始练习','继续练习','重新练习','去练习','补交练习','开始做题','立即开始'];
  var els = document.querySelectorAll('button,.btn,[onclick],div,span,a');
  for (var i=0;i<els.length;i++){
    var t = (els[i].innerText||'').replace(/\\s+/g,'');
    if (want.indexOf(t) >= 0 && els[i].offsetParent !== null) {
      return {ok:1, via:'text', text:t};
    }
  }
  return {ok:0};
})()"""

_click_start_js = """(function(){
  var e = document.querySelector('.start-btn, .start-btn1');
  if (e && e.offsetParent !== null) { e.click(); return {ok:1, via:'class'}; }
  var want = ['开始练习','继续练习','重新练习','去练习','补交练习','开始做题','立即开始'];
  var els = document.querySelectorAll('button,.btn,[onclick],div,span,a');
  for (var i=0;i<els.length;i++){
    var t = (els[i].innerText||'').replace(/\\s+/g,'');
    if (want.indexOf(t) >= 0 && els[i].offsetParent !== null) {
      els[i].click(); return {ok:1, via:'text', text:t};
    }
  }
  return {ok:0};
})()"""


def click_start_button():
    r = cdp(_click_start_js)
    return r if isinstance(r, dict) else {'ok': 0}


# ---------------------------------------------------------------- 客户端控制
def port_open():
    return cdp_alive(PORT, 3)

def pnputil(*args):
    subprocess.run(['pnputil'] + list(args), capture_output=True, timeout=60)

def is_admin():
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False

def launch_client():
    """客户端在 VB-Cable 激活时会崩溃，所以：禁用声卡 → 启动 → 再启用。
    无管理员权限时跳过禁用（并提示），因为 pnputil 需要管理员。"""
    if port_open():
        print('[client] 客户端已在运行（CDP 端口 %d）' % PORT)
        return True
    if not os.path.isfile(CONFIG['ets_exe']):
        print('[client] ❌ 找不到客户端: %s' % CONFIG['ets_exe'])
        print('       请修改 config.json 里的 ets_exe（或确认 E听说 已安装）')
        return False
    print('[client] 客户端未运行，开始启动…')
    admin = is_admin()
    if admin:
        print('[client] 禁用 VB-Cable（规避启动崩溃）…')
        pnputil('/disable-device', CONFIG['cable_instance'])
        time.sleep(2)
    else:
        print('[client] ⚠️ 非管理员：跳过禁用 VB-Cable。')
        print('       如果客户端启动即崩溃，请右键 exe →「以管理员身份运行」。')
    try:
        subprocess.Popen([CONFIG['mq_server']], cwd=os.path.dirname(CONFIG['mq_server']))
    except Exception as e:
        print('[client] mq_server 启动失败:', e)
    time.sleep(2)
    try:
        subprocess.Popen([CONFIG['ets_exe']], cwd=CONFIG['ets_dir'])
    except Exception as e:
        print('[client] ❌ 客户端启动失败:', e)
        return False
    for i in range(25):
        if port_open():
            print('[client] ✅ 客户端就绪（CDP 端口 %d）' % PORT)
            if admin:
                print('[client] 启用 VB-Cable …')
                pnputil('/enable-device', CONFIG['cable_instance'])
                time.sleep(3)
            return True
        if i % 5 == 0:
            print('  等待客户端启动… %d/25 秒' % (i + 1), flush=True)
        time.sleep(1)
    print('[client] ❌ 启动超时（25 秒）。可能原因：')
    print('  1. 未用管理员运行，VB-Cable 未禁用导致客户端崩溃')
    print('  2. 客户端路径不对 / 未登录')
    return False

def set_default_input():
    """把默认录音设备设为 CABLE Output（进程内调用，exe 里也能用）。"""
    try:
        try:
            from . import set_default as sd
        except ImportError:
            import set_default as sd
    except Exception as e:
        print('[audio] 加载 set_default 失败:', e)
        return False
    old_argv = sys.argv
    try:
        sys.argv = ['set_default.py', 'set-input', CONFIG['cable_capture']]
        rc = sd.main()
    except Exception as e:
        print('[audio] 设置默认输入异常:', e)
        rc = -1
    finally:
        sys.argv = old_argv
    print('[audio] 默认输入 -> %s : %s' % (CONFIG['cable_capture'], 'OK' if rc == 0 else 'FAILED'))
    return rc == 0

def setup():
    print('== E听说 环境检查 ==')
    print('[1] 运行目录:', WS)
    print('[1] 客户端:', '运行中（CDP 端口 %d）' % PORT if port_open() else '未运行')
    launch_client()
    set_default_input()
    try:
        import sounddevice as sd
        devs = [d['name'] for d in sd.query_devices()
                if CONFIG['cable_render'] in d['name'] or CONFIG['cable_capture'] in d['name']]
        print('[2] VB-Cable 设备:', ', '.join(devs) or '未找到（请先安装 VB-Cable）')
    except Exception as e:
        print('[2] sounddevice 不可用:', e)
    try:
        import edge_tts  # noqa: F401
        print('[3] edge-tts: OK')
    except Exception as e:
        print('[3] edge-tts 不可用:', e)
    try:
        alive = cdp_alive(PORT, 2)
        print('[4] CDP 客户端: %s' % ('OK（可连接页面）' if alive else '⚠️ 连不上调试端口'))
    except Exception as e:
        print('[4] CDP 客户端不可用:', e)
    print('== 检查完毕 ==')

# ---------------------------------------------------------------- 页面操作
def page_hash():
    h = cdp('location.hash')
    return h if isinstance(h, str) else ''

def get_pos():
    r"""读页面当前位置「N/M」。

    ⚠️ 之前是全文找第一个 \d+/\d+，日期（2026/12/6）、分数、比率都会误匹配，
    导致题号错位 → 播错音频 → 用户看到的就是"跳题/漏题"。
    现在：优先从进度类元素里找；兜底要求 cur<=total 且 total<=200。
    """
    js = """(function(){
      var sels = ['[class*=progress]','[class*=Progress]','[class*=pager]',
                  '[class*=page-num]','[class*=pagenum]','[class*=indicator]'];
      for (var s=0;s<sels.length;s++){
        var els = document.querySelectorAll(sels[s]);
        for (var i=0;i<els.length;i++){
          var t = (els[i].innerText||'').trim();
          var m = t.match(/^(\\d{1,3})\\s*\\/\\s*(\\d{1,3})$/);
          if (m && +m[1] >= 0 && +m[2] > 0) return {cur:+m[1], total:+m[2], via:sels[s]};
        }
      }
      var all = document.body.innerText.match(/(\\d{1,3})\\s*\\/\\s*(\\d{1,3})/g) || [];
      for (var k=0;k<all.length;k++){
        var mm = all[k].match(/(\\d{1,3})\\s*\\/\\s*(\\d{1,3})/);
        if (mm && +mm[1] <= +mm[2] && +mm[2] <= 200 && +mm[2] >= 2) {
          return {cur:+mm[1], total:+mm[2], via:'text'};
        }
      }
      return null;
    })()"""
    m = cdp(js)
    return m

def go_list():
    click_text('班级练习'); time.sleep(3)

def open_homework(index=1):
    """点第 index 个「做练习」，进入作业详情/练习。"""
    js = """(function(){
      var els = document.querySelectorAll('.overtime.do');
      var n = %d - 1;
      if (els[n]) { els[n].click(); return {ok:1, count: els.length}; }
      return {ok:0, count: els.length};
    })()""" % int(index)
    for attempt in range(1, 4):
        r = cdp(js)
        time.sleep(3)
        if isinstance(r, dict) and r.get('ok'):
            print('  已打开第 %d 份作业（共 %d 份待完成）' % (index, r.get('count', '?')))
            return True
        print('  ⚠️ 没找到第 %d 个「做练习」按钮（第 %d 次重试）' % (index, attempt))
        click_text('待完成')
        time.sleep(2)
    return False

def wait_page_loaded(timeout=25):
    """等练习页加载完成：主按钮不再是 .btn-loading。

    readAloud / readSentence 等页面的主按钮有状态机：
        btn-loading（加载中） → btn-record（点击录音） → btn-stopRecord（录音中）
    资源没加载完就去点录音必然找不到按钮。
    """
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = cdp("""(function(){
          var b = document.querySelector('.btn-loading');
          return (b && b.offsetParent !== null) ? 1 : 0;
        })()""")
        if r == 0:
            return True
        time.sleep(0.4)
    print('  ⚠️ 页面加载超时（%.0f 秒），继续尝试' % timeout)
    return False


def start_practice():
    """点「开始练习/继续练习/重新练习/补交练习」，如弹确认框则点「确定」。

    注意：进入练习常会弹「确认开始」对话框，必须点「确定」才进得去，
    千万不能点「取消」。
    """
    for _ in range(20):
        r = click_start_button()
        if isinstance(r, dict) and r.get('ok'):
            if r.get('via') == 'text':
                print('  ✓ 按文字点到「%s」' % r.get('text'))
            time.sleep(2)
            # 可能有「确认开始练习」对话框 → 点「确定」
            for txt in ('确定', '确认', '开始', '是'):
                c = click_text(txt)
                if isinstance(c, dict) and c.get('ok'):
                    print('  (确认开始练习: 点了「%s」)' % txt)
                    break
            # 等资源加载完（主按钮从 .btn-loading 变成 .btn-record 等）
            print('  等待练习资源加载…', flush=True)
            wait_page_loaded()
            time.sleep(1)
            return True
        time.sleep(2)
    return False

def detect_type(wait=8):
    """等练习页 hash 出现；hash 不匹配时按页面元素兜底推断。"""
    for i in range(wait):
        h = page_hash().lower()
        if SENTENCE_HASH in h:
            return 'sentence'
        if 'wordquestion' in h:      # 词汇训练（#/homeworkWordQuestion，朗读词汇）
            return 'readaloud'
        if READALOUD_HASH in h:
            return 'readaloud'
        if i < wait - 1:
            time.sleep(1)
    # 兜底：按 DOM 元素判断
    d = cdp(_diag_js)
    if isinstance(d, dict):
        if d.get('items', 0) > 0:
            print('  (hash 未识别，但发现 %d 个句子项 → 按分句练习处理)' % d['items'])
            return 'sentence'
        if d.get('records', 0) > 0:
            print('  (hash 未识别，但发现 %d 个录音按钮 → 按跟读处理)' % d['records'])
            return 'readaloud'
    return 'unknown'

# --- 分句练习（一页多句）相关 JS
_items_js = """(function(){
  var items = document.querySelectorAll('.exam-content-item, [id*=exam_content_item]');
  var out = [];
  for (var i=0;i<items.length;i++){
    var s = items[i].querySelector('.btn-score');
    out.push({idx:i+1, score: s ? s.innerText.trim() : ''});
  }
  return out;
})()"""

def get_items():
    v = cdp(_items_js)
    return v if isinstance(v, list) else []

_click_first_empty_js = """(function(){
  var items = document.querySelectorAll('.exam-content-item, [id*=exam_content_item]');
  for (var i=0;i<items.length;i++){
    var s = items[i].querySelector('.btn-score');
    if (!s || s.innerText.trim() === '') {
      var rec = items[i].querySelector('.btn-record');
      if (rec && rec.style.display !== 'none') { rec.click(); return {ok:1, idx:i+1}; }
    }
  }
  return {ok:0, allDone:true};
})()"""

def click_first_empty():
    return cdp(_click_first_empty_js)

_click_recording_js = """(function(){
  // A) 分句练习（textInfo_resource）：录音中 .btn-recording 外层 div 没有 onClick，
  //    真正的点击事件在最里面的进度圆圈上（.new-progress / .el-progress）。
  var wraps = document.querySelectorAll('.btn-recording');
  for (var k=0;k<wraps.length;k++){
    var w = wraps[k];
    if ((w.style.display||'') === 'none') continue;
    if (w.offsetParent === null) continue;
    var inner = w.querySelector('.new-progress') || w.querySelector('.el-progress') ||
                w.querySelector('.progress-square') || w.firstElementChild;
    if (inner) { inner.click(); return {ok:1, kind:'recordRing', idx:k}; }
    w.click(); return {ok:1, kind:'recordWrap', idx:k};
  }
  // B) 词汇训练：录音中图片变成 word_recording*.gif，点它即结束
  var ri = document.querySelector('img.record-rec');
  if (ri && ri.offsetParent !== null && (ri.src||'').indexOf('recording') >= 0) {
    ri.click(); return {ok:1, kind:'recordRec'};
  }
  // C) 跟读/逐句跟读的"停止录音"按钮
  var s = document.querySelector('.btn-stopRecord');
  if (s && s.offsetParent !== null) { s.click(); return {ok:1, kind:'stopRecord'}; }
  return {ok:0};
})()"""

def click_recording():
    """点录音中的停止按钮（提前结束录音，省时间）。

    兼容两种页面：
      - 跟读/逐句跟读：<button class="btn btn-stopRecord">
      - 分句练习：     .btn-recording
    """
    return cdp(_click_recording_js)

def wait_score(idx, timeout=20):
    """轮询等第 idx 句出分（0.25s 一次，出分后立刻返回）。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        for it in get_items():
            if it.get('idx') == idx and it.get('score'):
                return it['score']
        time.sleep(0.25)
    return None

def find_dialogue_audio_dir(page_texts=None):
    """在本地数据里找含「逐句 ctrl」的对话/短文类型内容目录。

    给了 page_texts 时，按句子内容匹配度选最合适的；否则返回第一个。
    """
    base = get_ets_data_dir()
    if not base:
        return None
    page_norm = [_norm_text(t) for t in (page_texts or []) if t]
    best = None
    best_score = -1
    for hw in glob.glob(os.path.join(base, '*')):
        if not os.path.isdir(hw):
            continue
        for cdir in glob.glob(os.path.join(hw, 'content_*')):
            cj = os.path.join(cdir, 'content.json')
            if not os.path.isfile(cj):
                continue
            try:
                with open(cj, encoding='utf-8') as f:
                    data = json.load(f)
            except Exception:
                continue
            st = (data.get('structure_type') or '').lower()
            if 'repeat_dialogue' not in st and 'repeat_essay' not in st:
                continue
            ctrls = glob.glob(os.path.join(cdir, '*', '*.ctrl'))
            if not ctrls or not os.path.isfile(os.path.join(cdir, 'material', 'content.mp3')):
                continue
            if not page_norm:
                return cdir
            # 按句子内容匹配度打分
            try:
                local_texts = [_norm_text(it['text']) for it in parse_sentence_ctrls(cdir)]
            except Exception:
                continue
            local_set = set(local_texts)
            score = sum(1 for p in page_norm if p in local_set)
            if score > best_score:
                best_score, best = score, cdir
    # 关键：之前只要对上 1 句就用该目录 → 会播错作业的音频
    # 要求至少 max(2, 50%)，否则宁可回退 TTS
    need = max(2, int(len(page_norm) * 0.5))
    if best and best_score >= need:
        print('  (本地对话匹配度 %d/%d，达标)' % (best_score, len(page_norm)))
        return best
    if best:
        print('  ⚠️ 本地对话匹配度只有 %d/%d（需 %d），放弃本地音频，改用 TTS'
              % (best_score, len(page_norm), need))
    return None


def parse_sentence_ctrls(content_dir):
    """解析逐句 ctrl + txt → [{idx, text, start, end, record_time}]。"""
    items = []
    ctrls = glob.glob(os.path.join(content_dir, '*', '*.ctrl'))
    # 按序号排序
    def _num(p):
        m = re.search(r'_(\d+)\.ctrl$', os.path.basename(p))
        return int(m.group(1)) if m else 0
    ctrls.sort(key=_num)
    for ctrl in ctrls:
        try:
            with open(ctrl, encoding='utf-8-sig') as f:
                data = json.load(f)
        except Exception:
            continue
        base_name = os.path.splitext(os.path.basename(ctrl))[0]
        txt_path = os.path.join(content_dir, base_name, base_name + '.txt')
        text = ''
        if os.path.isfile(txt_path):
            raw = open(txt_path, encoding='utf-8', errors='replace').read()
            m = re.search(r'\[content\]\s*\n?(.*)', raw, re.S)
            text = (m.group(1) if m else raw).strip()
        audio_seg = None
        record_time = None
        for s in (data.get('set') or []):
            if s.get('playhint') == '原文播放':
                audio_seg = s.get('playparams', '')
            if s.get('type') == 'action.record':
                try:
                    record_time = float(s.get('playtime') or 0)
                except Exception:
                    pass
        start = end = None
        if audio_seg and ',' in audio_seg:
            try:
                a, b = audio_seg.split(',')[:2]
                start, end = float(a), float(b)
            except Exception:
                pass
        items.append({'ctrl': base_name, 'text': text, 'start': start, 'end': end,
                      'record_time': record_time})
    return items


def build_dialogue_audio(content_dir, outdir):
    """用 ctrl 的 playparams 切割官方音频 → 逐句 wav（秒出，不用 TTS）。"""
    ff = CONFIG['ffmpeg']
    items = parse_sentence_ctrls(content_dir)
    mp3 = os.path.join(content_dir, 'material', 'content.mp3')
    if not os.path.isfile(mp3) or not items:
        return []
    os.makedirs(outdir, exist_ok=True)
    good = []
    for i, it in enumerate(items, 1):
        if it['start'] is None or it['end'] is None or it['end'] <= it['start']:
            good.append(None)
            continue
        out = os.path.join(outdir, '%02d.wav' % i)
        dur = it['end'] - it['start']
        r = subprocess.run([ff, '-y', '-ss', str(it['start']), '-t', str(dur),
                            '-i', mp3, '-ac', '1', '-ar', '16000',
                            '-sample_fmt', 's16', out], capture_output=True)
        good.append(out if (r.returncode == 0 and os.path.isfile(out)) else None)
    return good


# ---------------------------------------------------------------- 音频
def get_ets_data_dir():
    """E听说 数据目录：%APPDATA%\\ETS（里面每个子目录是一份作业）。"""
    appdata = os.environ.get('APPDATA') or os.path.expanduser(os.path.join('~', 'AppData', 'Roaming'))
    p = os.path.join(appdata, 'ETS')
    return p if os.path.isdir(p) else None


def _norm_text(s):
    """文本归一化：去 HTML 标签、去前导编号/角色前缀、压缩空白、小写。"""
    s = (s or '').strip()
    s = re.sub(r'<[^>]+>', ' ', s)                    # 去 HTML 标签（<b>、</br> 等）
    s = re.sub(r'^\d+\s*[.、)．:：]\s*', '', s)        # 去前导编号 "1. " / "1、"
    s = re.sub(r'^\s*[A-Za-z]{2,}\s*:\s*', '', s)     # 去角色前缀 "Susan: "
    s = re.sub(r'\s+', ' ', s)
    return s.strip().lower()


def build_local_audio_index():
    """扫描 ETS 数据目录，建立「文本 -> 本地官方示范音频」索引。

    结构: %APPDATA%\\ETS\\<作业目录>\\content_<stid>\\{content.json, material/*.mp3}
    """
    base = get_ets_data_dir()
    idx = {}
    if not base:
        return idx
    for homework_dir in glob.glob(os.path.join(base, '*')):
        if not os.path.isdir(homework_dir):
            continue
        for cdir in glob.glob(os.path.join(homework_dir, 'content_*')):
            cj = os.path.join(cdir, 'content.json')
            if not os.path.isfile(cj):
                continue
            try:
                with open(cj, encoding='utf-8') as f:
                    data = json.load(f)
            except Exception:
                continue
            info = data.get('info') or {}
            value = info.get('value') or ''
            audio_name = info.get('audio') or 'content.mp3'
            if not value:
                continue
            for cand in (os.path.join(cdir, 'material', audio_name),
                         os.path.join(cdir, 'material', 'content.mp3')):
                if os.path.isfile(cand):
                    key = _norm_text(value)
                    if key and key not in idx:
                        idx[key] = cand
                    break
    return idx


def synth(texts, outdir, voice=None, start_idx=1):
    """合成/准备朗读音频到 outdir/NN.wav。

    优先使用本地官方示范音频（发音标准、离线、快），找不到才用 Edge-TTS。
    start_idx: 起始序号（用于「一次只显示一题」的页面现场补合成）。
    """
    import asyncio
    os.makedirs(outdir, exist_ok=True)
    voice = voice or CONFIG['voice']
    import edge_tts
    ff = CONFIG['ffmpeg']

    local_idx = build_local_audio_index()
    print('  [audio] 本地示范音频索引 %d 条' % len(local_idx))

    def _to_wav(src, out):
        r = subprocess.run([ff, '-y', '-i', src, '-ac', '1', '-ar', '16000',
                            '-sample_fmt', 's16', out], capture_output=True)
        return r.returncode == 0 and os.path.isfile(out)

    async def one(i, text):
        out = os.path.join(outdir, '%02d.wav' % i)
        if os.path.isfile(out):
            return out
        # 1) 优先本地官方示范音频
        local_src = local_idx.get(_norm_text(text))
        if local_src:
            if _to_wav(local_src, out):
                print('  [%d] 本地示范音频 ✓' % i)
                return out
            print('  [%d] 本地音频转换失败，改用 TTS' % i)
        # 2) 回退 Edge-TTS
        mp3 = out + '.mp3'
        try:
            await asyncio.wait_for(
                edge_tts.Communicate(text, voice).save(mp3), timeout=30)
            if _to_wav(mp3, out):
                return out
            raise RuntimeError('ffmpeg 转换失败')
        finally:
            try: os.remove(mp3)
            except OSError: pass

    async def main():
        local_n = 0
        tts_n = 0
        fail_n = 0
        for k, t in enumerate(texts):
            i = start_idx + k
            try:
                await one(i, t)
            except Exception as e:
                print('  ⚠️ 音频失败 #%d: %s' % (i, e))
                fail_n += 1
            if (k + 1) % 5 == 0:
                print('  已处理 %d/%d' % (k + 1, len(texts)), flush=True)
        # 统计来源
        for k, t in enumerate(texts):
            out = os.path.join(outdir, '%02d.wav' % (start_idx + k))
            if os.path.isfile(out):
                src = local_idx.get(_norm_text(t))
                if src:
                    local_n += 1
                else:
                    tts_n += 1
        print('  音频完成：本地 %.0f 条 / TTS %.0f 条 / 失败 %d 条'
              % (local_n, tts_n, fail_n))
    asyncio.run(main())

def play(wav_path):
    """把 wav 播到 CABLE 虚拟声卡（不依赖 numpy，只用标准库）。"""
    import sounddevice as sd
    import wave
    import array

    target = None
    for i, d in enumerate(sd.query_devices()):
        if CONFIG['cable_render'] in d['name'] and d['max_output_channels'] > 0:
            target = i
            break
    if target is None:
        raise RuntimeError('找不到 CABLE 播放设备')

    with wave.open(wav_path, 'rb') as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        raw = w.readframes(w.getnframes())

    # 用标准库 array 解析 int16 采样（不依赖 numpy）
    a = array.array('h')
    a.frombytes(raw)
    # 多声道降混为单声道（取每帧第一声道）
    if ch > 1:
        a = array.array('h', a[::ch])

    with sd.OutputStream(device=target, samplerate=sr, channels=1, dtype='int16') as st:
        st.write(a)
    return True

# ---------------------------------------------------------------- 控分（分数档位）
# 原理：评测引擎会做响度归一化+降噪，音量/混响无效（实测 93 分不变）。
# 真正有效的是【变速】和【变调】—— 打乱音素时长和频谱包络。
#
# 每句独立随机 → 25 句分数自然分散，不同人/不同次都不一样。

SCORE_TIER_PROFILES = {
    # speed/pitch = 变速变调幅度；cut = 每句最多截掉多长的尾巴
    'good': {'speed': 0.04, 'pitch': 0.05, 'cut': 0.06, 'label': '轻'},
    'medium': {'speed': 0.06, 'pitch': 0.08, 'cut': 0.12, 'label': '中'},
    'poor': {'speed': 0.08, 'pitch': 0.11, 'cut': 0.20, 'label': '重'},
}

SCORE_TIER_LABELS = {k: v['label'] for k, v in SCORE_TIER_PROFILES.items()}
SCORE_TIER_LABELS['random'] = '随机'
SCORE_TIER_LABELS['excellent'] = '优秀'


def _make_sentence_filter(tier):
    """生成【单句】的 ffmpeg 滤镜，每句参数都不同。"""
    import random as _rand
    prof = SCORE_TIER_PROFILES.get(tier)
    if not prof:
        return None
    speed = 1.0 + _rand.uniform(-prof['speed'], prof['speed'])
    pitch = 1.0 + _rand.uniform(-prof['pitch'], prof['pitch'])
    rate = 16000.0 * pitch
    tempo = max(0.5, min(2.0, speed / pitch))
    vol = 0.92 + _rand.uniform(-0.04, 0.04)
    return ('asetrate=%.1f,aresample=16000,atempo=%.4f,'
            'volume=%.3f,aecho=0.8:0.88:45:0.10,highpass=f=100,lowpass=f=7800'
            % (rate, tempo, vol))


def apply_score_tier(audio_dir, tier=None):
    """按档位处理 audio_dir 下所有 %02d.wav（每句独立随机）。

    返回实际使用的档位名。失败时保持原样、不中断流程。
    """
    # 开关优先：没勾「控分」就完全不动音频
    if tier is None and not CONFIG.get('score_control'):
        print('  [控分] 未开启 → 使用原始音频（不处理）')
        return 'excellent'

    tier = (tier or CONFIG.get('score_tier') or 'excellent').strip().lower()
    if tier in ('', 'off', 'none', 'excellent'):
        print('  [控分] 档位=优秀，音频不处理')
        return 'excellent'

    if tier == 'random':
        import random as _rand
        tier = _rand.choice(['good', 'good', 'medium', 'medium', 'poor'])

    if tier not in SCORE_TIER_PROFILES:
        print('  [控分] 未知档位 %r，按优秀处理' % tier)
        return 'excellent'

    label = SCORE_TIER_LABELS.get(tier, tier)
    prof = SCORE_TIER_PROFILES[tier]
    print('  [控分] 档位=%s（变速±%d%% 变调±%d%% 截尾最多%d%%）'
          % (label, int(prof['speed'] * 100), int(prof['pitch'] * 100),
             int(prof.get('cut', 0) * 100)))

    ff = CONFIG['ffmpeg']
    wavs = sorted(glob.glob(os.path.join(audio_dir, '*.wav')))
    if not wavs:
        print('  [控分] 没有找到 wav，跳过')
        return tier

    ok = 0
    samples = []
    max_cut = prof.get('cut', 0.0)
    for fn in wavs:
        filt = _make_sentence_filter(tier)
        if not filt:
            continue
        # 每句随机截掉 0~max_cut 的尾巴（模拟读漏最后一个词）
        try:
            import wave as _w
            with _w.open(fn, 'rb') as _wf:
                _dur = _wf.getnframes() / float(_wf.getframerate())
        except Exception:
            _dur = 0.0
        keep = _dur
        if max_cut > 0 and _dur > 0.4:
            cut = _rand_mod.uniform(0, max_cut)
            keep = max(0.35, _dur * (1.0 - cut))
        if len(samples) < 3:
            samples.append('%s | 截尾→%.2fs/%.2fs' % (filt, keep, _dur))
        tmp = fn + '.src'
        try:
            os.replace(fn, tmp)
            cmd = [ff, '-y', '-i', tmp, '-af', filt, '-ar', '16000', '-ac', '1']
            if keep < _dur:
                cmd += ['-t', '%.3f' % keep]
            cmd.append(fn)
            r = subprocess.run(cmd, capture_output=True, timeout=90)
            if r.returncode == 0 and os.path.isfile(fn):
                ok += 1
                try:
                    os.remove(tmp)
                except Exception:
                    pass
            else:
                if os.path.isfile(tmp):
                    os.replace(tmp, fn)
        except Exception as e:
            print('    ⚠️ 处理 %s 失败: %s' % (os.path.basename(fn), e))
            if os.path.isfile(tmp) and not os.path.isfile(fn):
                os.replace(tmp, fn)

    print('  [控分] 已处理 %d/%d 句（每句参数不同）' % (ok, len(wavs)))
    for s in samples:
        print('    例: %s' % s)
    return tier


def apply_score_tier_one(path):
    """对【单个 wav】应用当前控分档位。

    用途：词汇训练是一次一题、运行时现场合成的，
    走不到 cmd_do 里那次 apply_score_tier(audio_dir)，必须单独处理。
    """
    if not path or not os.path.isfile(path):
        return False
    if not CONFIG.get('score_control'):
        return False
    tier = (CONFIG.get('score_tier') or 'excellent').strip().lower()
    if tier in ('', 'off', 'none', 'excellent'):
        return False
    if tier == 'random':
        import random as _rand
        tier = _rand.choice(['good', 'good', 'medium', 'medium', 'poor'])
    prof = SCORE_TIER_PROFILES.get(tier)
    if not prof:
        return False
    filt = _make_sentence_filter(tier)
    if not filt:
        return False

    ff = CONFIG['ffmpeg']
    try:
        import wave as _w
        with _w.open(path, 'rb') as _wf:
            dur = _wf.getnframes() / float(_wf.getframerate())
    except Exception:
        dur = 0.0
    keep = dur
    max_cut = prof.get('cut', 0.0)
    if max_cut > 0 and dur > 0.4:
        keep = max(0.35, dur * (1.0 - _rand_mod.uniform(0, max_cut)))

    tmp = path + '.src'
    try:
        os.replace(path, tmp)
        cmd = [ff, '-y', '-i', tmp, '-af', filt, '-ar', '16000', '-ac', '1']
        if keep < dur:
            cmd += ['-t', '%.3f' % keep]
        cmd.append(path)
        r = subprocess.run(cmd, capture_output=True, timeout=90)
        if r.returncode == 0 and os.path.isfile(path):
            try:
                os.remove(tmp)
            except Exception:
                pass
            return True
        if os.path.isfile(tmp):
            os.replace(tmp, path)
    except Exception as e:
        print('    ⚠️ 单文件控分失败: %s' % e)
        if os.path.isfile(tmp) and not os.path.isfile(path):
            os.replace(tmp, path)
    return False


def play_idx(audio_dir, idx):
    p = os.path.join(audio_dir, '%02d.wav' % idx)
    if not os.path.isfile(p):
        return False
    try:
        play(p)
        return True
    except Exception as e:
        print('  ⚠️ 播放音频失败: %s' % e)
        return False

# ---------------------------------------------------------------- 录题循环
_diag_js = """(function(){
  var out = {hash: location.hash, url: location.href};
  out.items = document.querySelectorAll('.exam-content-item, [id*=exam_content_item]').length;
  out.records = document.querySelectorAll('.btn-record').length;
  out.btnAll = [];
  var btns = document.querySelectorAll('button, .btn, [class*=btn], [class*=record], [class*=Record]');
  for (var i=0;i<btns.length && i<80;i++){
    var b = btns[i];
    out.btnAll.push({
      tag: b.tagName,
      cls: (b.className||'').toString().slice(0,70),
      txt: (b.innerText||'').trim().slice(0,24),
      vis: b.offsetParent !== null,
      disabled: !!b.disabled
    });
  }
  return out;
})()"""

DIAG_FILE = os.path.join(DATA_DIR, 'diagnose.txt')


_diag_scan_js = """(function(){
  var sels = ['.exam-content-item','[id*=exam_content_item]','.btn-record',
              '.sound-record-icon','.sound-record-icon-normal','[class*=record]',
              '[class*=item]','[class*=sentence]','[class*=progress]','[class*=score]',
              '.footer-btn','.next-btn','[class*=submit]','[class*=recite]'];
  var r = {};
  for (var i=0;i<sels.length;i++){
    try { r[sels[i]] = document.querySelectorAll(sels[i]).length; }
    catch(e) { r[sels[i]] = -1; }
  }
  return r;
})()"""

_diag_dom_js = """(function(){
  var out = [];
  var rootEl = document.querySelector('#app') || document.body;
  var MAX = 260;
  function walk(el, depth){
    if (out.length > MAX || depth > 8) return;
    if (!el || el.nodeType !== 1) return;
    var cls = '';
    try { cls = (el.className || '').toString(); } catch(e) { cls = ''; }
    var parts = cls.split(/\\s+/).filter(function(x){ return x; }).slice(0,3);
    var txt = '';
    if (el.children.length === 0) txt = (el.innerText || '').trim().slice(0, 36);
    var line = ('  '.repeat(depth)) + el.tagName.toLowerCase();
    if (parts.length) line += '.' + parts.join('.');
    if (txt) line += '  <<' + txt + '>>';
    out.push(line);
    for (var i = 0; i < el.children.length; i++) walk(el.children[i], depth + 1);
  }
  walk(rootEl, 0);
  return out;
})()"""


def diagnose():
    """打印并保存页面结构诊断，供排查"找不到按钮"问题。"""
    d = cdp(_diag_js)
    lines = []
    if isinstance(d, dict):
        lines.append('hash: %s' % d.get('hash'))
        lines.append('url : %s' % d.get('url'))
        lines.append('句子项(.exam-content-item): %s' % d.get('items'))
        lines.append('录音按钮(.btn-record): %s' % d.get('records'))
        lines.append('--- 所有按钮/可点元素 ---')
        for b in (d.get('btnAll') or []):
            lines.append('  [%s] vis=%s dis=%s cls=%s txt=%r' % (
                b.get('tag'), b.get('vis'), b.get('disabled'), b.get('cls'), b.get('txt')))
    else:
        lines.append('诊断失败: %r' % d)

    # ---- 增强：选择器计数 ----
    try:
        sc = cdp(_diag_scan_js)
        if isinstance(sc, dict):
            lines.append('--- 选择器命中数 ---')
            for k, v in sc.items():
                lines.append('  %-28s %s' % (k, v))
    except Exception as e:
        lines.append('选择器扫描失败: %s' % e)

    # ---- 增强：DOM 结构树（限深 8 / 最多 260 节点）----
    try:
        dom = cdp(_diag_dom_js)
        if isinstance(dom, list):
            lines.append('--- DOM 结构（限深 8）---')
            lines.extend(dom)
    except Exception as e:
        lines.append('DOM 导出失败: %s' % e)
    txt = '\n'.join(lines)
    print('\n===== 页面诊断 =====')
    print(txt)
    print('====================')
    try:
        with open(DIAG_FILE, 'w', encoding='utf-8') as f:
            f.write(txt)
        print('诊断已保存: %s' % DIAG_FILE)
    except Exception as e:
        print('诊断保存失败:', e)
    return d

def loop_sentence_allpage(audio_dir, max_rounds=60):
    """分句练习：一页多句，录完立刻手动停止（不等系统自动停），再轮询等出分。"""
    print('== 分句练习（手动停止提速）==')
    first = True
    for rnd in range(1, max_rounds + 1):
        r = click_first_empty()          # 点该句录音按钮，开始录音
        if not isinstance(r, dict) or r.get('ok') != 1:
            if first:
                print('  ⚠️ 一个空句都没找到，检查页面结构：')
                diagnose()
                print('  → 可能：不在练习页 / 页面结构变了 / 已全部录过')
            else:
                print('  ✅ 全部句子已录完')
            break
        first = False
        idx = r['idx']
        _progress('分句练习 第 %d 句' % rnd, rnd, None)
        print('  [%d] 第 %d 句：播放…' % (rnd, idx), flush=True)
        ok = play_idx(audio_dir, idx)
        if not ok:
            print('  ❌ 第 %d 句音频播放失败，中止循环！' % idx)
            print('     请检查：VB-Cable 是否安装/启用、默认输出是否正常、exe 依赖是否完整')
            diagnose()
            return False
        time.sleep(0.8)                  # 音频尾巴缓冲
        stop = click_recording()         # ← 手动停止，不等系统
        stop_ok = isinstance(stop, dict) and stop.get('ok')
        score = wait_score(idx, timeout=20)
        print('    停止=%s 分数=%s' % ('YES' if stop_ok else '已自动停', score or '超时'),
              flush=True)
        if not score:
            print('  ⚠️ 第 %d 句未出分，可能是短句被提前自动停或评测超时' % idx)
    done = [x for x in get_items() if x['score']]
    print('  结果：%d/%d 句有分数' % (len(done), len(get_items())))
    return True

def loop_readaloud(audio_dir, count):
    """单词/句子跟读：逐题录，低分自动重录一次（App 要求连续两次才出「下一题」）。

    词汇训练（#/homeworkWordQuestion）关键行为：
      · 第 1 次录音评分低 → 页面不显示「下一题」，也不让手动跳过
      · 第 2 次录音评分低 → 右下角才出现「下一题」
      · 所以必须自动重录，不能只等
    """
    print('== 跟读（按页面位置逐题，共 %d 题）==' % count)
    pos = get_pos()
    total = pos.get('total') if isinstance(pos, dict) else None
    if total and total != count:
        print('  ⚠️ 页面显示共 %d 题，但抽取到 %d 句，按页面题数为准' % (total, count))
        count = total

    last_cur = None
    stuck = 0

    for step in range(1, count + 1):
        pos = get_pos()
        cur = pos.get('cur') if isinstance(pos, dict) else None
        if not cur:
            cur = step

        # ---- 卡题保护：同一题连续走了 3 轮（每轮最多 3 次录音）还没过 → 中止 ----
        if cur == last_cur:
            stuck += 1
            if stuck >= 3:
                print('  ❌ 第 %d/%d 题连续 %d 轮都过不去（评分始终过低）' % (cur, count, stuck))
                print('     💡 这一题可能评测引擎无法识别，建议跳过或手动处理')
                force_stop_recording()
                diagnose()
                return False
            print('  ↻ 第 %d 题仍在原地，第 %d 轮重试…' % (cur, stuck))
        else:
            stuck = 0
            last_cur = cur

        _progress('跟读 %d/%d' % (cur, count), cur, count)

        done = False
        for attempt in range(1, MAX_RECORD_TRY + 1):
            if attempt == 1 and dismiss_modal_fast():
                print('    (清掉居中弹窗)', flush=True)
                time.sleep(0.4)
            # ---- 清场：上一轮若残留录音，先结束 ----
            if is_recording_word():
                print('    (残留录音中，先结束)', flush=True)
                force_stop_recording()
                time.sleep(1.0)

            # ---- 音频（缺失则现场合成）----
            if not os.path.isfile(os.path.join(audio_dir, '%02d.wav' % cur)):
                cur_texts = extract_sentences('readaloud')
                if cur_texts:
                    print('    (音频缺失 → 现场合成: %s)' % cur_texts[0][:40], flush=True)
                    synth([cur_texts[0]], audio_dir, start_idx=cur)
                    # 现场合成的音频也要过控分（词汇训练走的就是这条路）
                    _one = os.path.join(audio_dir, '%02d.wav' % cur)
                    if apply_score_tier_one(_one):
                        print('    (现场音频已按档位处理)', flush=True)
                else:
                    print('  ⚠️ 无法读取当前题目文字（页面片段: %s）' % cdp_text()[:120])

            print('  [%d/%d] 第 %d 次录音，播放…' % (cur, count, attempt), flush=True)

            # 录音前先等评分结束（有时评分要几十秒，期间没有录音按钮）
            _wait_scoring = 0
            while is_scoring() and _wait_scoring < 240:
                if _wait_scoring == 0:
                    print('    (页面正在评分中，耐心等待…)', flush=True)
                time.sleep(0.5)
                _wait_scoring += 1

            r = click_sel('.btn-record')
            if not (isinstance(r, dict) and r.get('ok')):
                r = click_sel('img.record-rec')
            if not (isinstance(r, dict) and r.get('ok')):
                r = click_text('点击录音')
            if not (isinstance(r, dict) and r.get('ok')):
                # 还在评分 → 再等一轮，不要立刻判失败
                if is_scoring():
                    print('    (仍在评分中，继续等…)', flush=True)
                    time.sleep(3)
                    continue
                print('  ⚠️ 找不到录音按钮（.btn-record / img.record-rec / 点击录音）')
                diagnose()
                return False

            ok = play_idx(audio_dir, cur)
            if not ok:
                print('  ❌ 第 %d 题音频播放失败，中止循环！' % cur)
                print('     请检查：VB-Cable 是否安装/启用、默认输出是否正常、exe 依赖是否完整')
                diagnose()
                return False
            time.sleep(0.8)
            stop = click_recording()
            print('    停止=%s' % ('YES' if isinstance(stop, dict) and stop.get('ok') else '已自动停'),
                  flush=True)

            # ---- 等出分 ----
            res = wait_advance(cur)
            if res == 'advanced':
                print('    ✓ 已自动进阶（第 %d 次）' % attempt)
                done = True
                break
            if res == 'next':
                print('    ✓ 出现「下一题」（第 %d 次）' % attempt)
                done = True
                break

            # 没进阶 → 大概率第 1 次低分，重录
            force_stop_recording()
            if attempt < MAX_RECORD_TRY:
                print('    ↻ 未进阶（多半是低分）→ 自动重录第 %d 次' % (attempt + 1))
                time.sleep(1.2)

        # ---- 进阶：若页面没自动走，点「下一题」----
        if cur < count:
            moved = False
            nxt = click_next_button()
            if isinstance(nxt, dict) and nxt.get('ok'):
                moved = True
                print('    ✓ 点了「%s」' % nxt.get('text'))
            if not moved:
                for txt in ('下一题', '下一词', '下一个', '继续'):
                    nxt = click_text(txt)
                    if isinstance(nxt, dict) and nxt.get('ok'):
                        moved = True
                        print('    ✓ 按文字点了「%s」' % txt)
                        break
            if not moved:
                for sel in ('.bottom-next', '.next', '.btn-next', '.next-btn', '.arrow-right'):
                    nxt = click_sel(sel)
                    if isinstance(nxt, dict) and nxt.get('ok'):
                        moved = True
                        break
            if not moved and not done:
                print('  ⚠️ 第 %d 题录了 %d 次仍未出现「下一题」' % (cur, MAX_RECORD_TRY))
            time.sleep(CONFIG['nav_pause'])
        else:
            # 最后一题：这里的「下一题」就是「结束/提交」入口，必须点
            print('  [%d] 最后一题完成 → 点「下一题」结束并提交…' % cur, flush=True)
            fin = click_next_button()
            if isinstance(fin, dict) and fin.get('ok'):
                print('    ✓ 点了「%s」' % fin.get('text'))
            else:
                hit = None
                for txt in ('提交', '完成', '结束', '下一题', '继续'):
                    fin = click_text(txt)
                    if isinstance(fin, dict) and fin.get('ok'):
                        hit = txt
                        break
                if hit:
                    print('    ✓ 按文字点了「%s」' % hit)
                else:
                    print('    ⚠️ 最后一题没找到「下一题/提交」按钮')
            time.sleep(2.5)

    print('  ✅ 完成')
    return True

# ---------------------------------------------------------------- 词汇训练辅助
_IS_RECORDING_JS = """(function(){
  var t = document.querySelector('.record-title');
  if (t && t.offsetParent !== null) {
    var s = (t.innerText||'').replace(/\\s+/g,'');
    if (s.indexOf('结束') >= 0) return {rec:true, text:s};
    return {rec:false, text:s};
  }
  var ri = document.querySelector('img.record-rec');
  if (ri && ri.offsetParent !== null && (ri.src||'').indexOf('recording') >= 0) {
    return {rec:true, text:'img'};
  }
  return {rec:false, text:''};
})()"""

_HAS_NEXT_JS = """(function(){
  var els = document.querySelectorAll('.bottom-next,.next,.btn-next,.next-btn,button');
  for (var i=0;i<els.length;i++){
    var e = els[i];
    if (e.offsetParent === null) continue;
    var t = (e.innerText||'').replace(/\\s+/g,'');
    if (t === '下一题' || t === '下一词' || t === '下一个' || t === '继续') {
      return {ok:1, cls:(e.className||'').toString()};
    }
  }
  return {ok:0};
})()"""

_CLICK_NEXT_JS = """(function(){
  var els = document.querySelectorAll('.bottom-next,.next,.btn-next,.next-btn,button');
  for (var i=0;i<els.length;i++){
    var e = els[i];
    if (e.offsetParent === null) continue;
    var t = (e.innerText||'').replace(/\\s+/g,'');
    if (t === '下一题' || t === '下一词' || t === '下一个' || t === '继续') {
      e.click(); return {ok:1, text:t};
    }
  }
  return {ok:0};
})()"""


_IS_SCORING_JS = """(function(){
  // 「正在评分中」/「评分中」/ loading 图标 → 说明后端还在算分
  var t = document.body.innerText || '';
  if (t.indexOf('评分中') >= 0) return 1;
  if (t.indexOf('正在评分') >= 0) return 1;
  var els = document.querySelectorAll('.btn-loading,[class*=loading],[class*=Loading]');
  for (var i=0;i<els.length;i++){
    if (els[i].offsetParent !== null) return 1;
  }
  return 0;
})()"""


def is_scoring():
    """页面是否正在评分中（这时不能点录音、也不能判定失败）。"""
    r = cdp(_IS_SCORING_JS)
    return bool(r)


def is_recording_word():
    """词汇训练页是否正处于录音中（record-title 显示「点击结束」）。"""
    r = cdp(_IS_RECORDING_JS)
    return bool(r.get('rec')) if isinstance(r, dict) else False


def has_next_button():
    r = cdp(_HAS_NEXT_JS)
    return bool(r.get('ok')) if isinstance(r, dict) else False


def click_next_button():
    r = cdp(_CLICK_NEXT_JS)
    return r if isinstance(r, dict) else {'ok': 0}


def force_stop_recording(max_try=3):
    """还在录音就反复点停止，最多 max_try 次。返回是否成功停下。"""
    for i in range(max_try):
        if not is_recording_word():
            return True
        click_recording()
        time.sleep(1.2)
    return not is_recording_word()


# App 逻辑：第 1 次低分只计数，第 2 次低分才出现「下一题」
MAX_RECORD_TRY = 3


def wait_advance(cur, timeout=22, hard_cap=120):
    """等页面进阶或出现「下一题」。

    评测有时会很慢（几十秒），期间页面显示「正在评分中」。
    这种情况下【不算超时】，一直等到评分结束，但总时长不超过 hard_cap 秒。
    """
    start = time.time()
    t0 = start
    while time.time() - start < hard_cap:
        time.sleep(0.3)
        # 录音中 / 评分中 → 说明还在处理，重置超时计时
        if is_recording_word() or is_scoring():
            t0 = time.time()
            continue
        p = get_pos()
        c = p.get('cur') if isinstance(p, dict) else None
        if c and c != cur:
            return 'advanced'
        if has_next_button():
            return 'next'
        if time.time() - t0 > timeout:
            return None
    return None


# ---------------------------------------------------------------- 逐句跟读（自动连播模式）
_STATE_JS = """(function(){
  var els = document.querySelectorAll('.btn-pause, .btn-stopRecord, .btn-loading, .btn-play');
  for (var i=0;i<els.length;i++){
    var e = els[i];
    if (e.offsetParent === null) continue;
    var c = (e.className||'').toString();
    if (c.indexOf('btn-pause') >= 0) return 'pause';
    if (c.indexOf('btn-stopRecord') >= 0) return 'recording';
    if (c.indexOf('btn-loading') >= 0) return 'loading';
    if (c.indexOf('btn-play') >= 0) return 'idle';
  }
  return 'unknown';
})()"""


def button_state():
    """读取逐句跟读页的状态：pause(播放中)/recording(录音中)/loading/idle/unknown。"""
    v = cdp(_STATE_JS)
    return v if isinstance(v, str) else 'unknown'


def wait_for_state(target, timeout=20.0):
    """等待页面进入指定状态。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        if button_state() == target:
            return True
        time.sleep(0.2)
    return False


def match_sentence_by_duration(seg_durations, measured_dur, tol=1.0):
    """按 demo 播放时长匹配是第几句。seg_durations: [(idx, dur)]。"""
    if not seg_durations or measured_dur is None:
        return None
    best, best_diff = None, 1e9
    for idx, dur in seg_durations:
        d = abs(dur - measured_dur)
        if d < best_diff:
            best_diff, best = d, idx
    return best if best_diff <= tol else None


def _click_any(texts):
    """依次尝试点击一组文字，返回点中的那个（或 None）。"""
    for t in texts:
        r = click_text(t)
        if isinstance(r, dict) and r.get('ok'):
            return t
    return None


def dismiss_popups():
    """尝试关闭「提示类」弹窗（资源过期/升级提示）。

    ⚠️ 这里**绝不能包含「取消」**——"确认开始练习"对话框也有「取消」按钮，
    误点会把刚要开始的作业取消掉（v0.1.10 的 bug）。
    """
    for txt in ('下次再说', '稍后再说', '暂不升级', '先不升级', '关闭', '我知道了'):
        r = click_text(txt)
        if isinstance(r, dict) and r.get('ok'):
            print('  (关闭弹窗: 点了「%s」)' % txt)
            time.sleep(1)
            return True
    return False
    return False


def close_practice():
    """退出练习页，并自动处理可能的确认弹窗。

    安全护栏：如果当前处于 /main 层级（主页/列表），点右上角叉会【退出软件】，
    这种情况直接返回 False，不点。
    """
    if _hash_is_main_level():
        print('  (已在主页/列表层级，不点右上角叉，避免退出软件)')
        return False
    # 先关掉居中弹窗（优秀榜/恭喜完成），否则叉点不到
    close_modal(max_try=2)
    time.sleep(0.5)
    click_sel('.btn-tool.icon-close')
    time.sleep(2)
    # 可能弹「确认退出」之类的对话框
    hit = _click_any(['确定', '确认', '退出', '是', '继续退出'])
    if hit:
        print('  (已处理退出弹窗: 点了「%s」)' % hit)
        time.sleep(2)
    # 退出后可能弹「资源已过期/升级」提示，一并关掉
    dismiss_popups()
    time.sleep(1)
    return True


def ensure_fresh_start():
    """确保自动连播从头开始：如果已在录音/播放中途，退出练习后按**作业名称**重新进入。

    按名称找回，避免误点到别的作业（如付费作业会弹"资源已过期"）。
    """
    st = button_state()
    if st in ('idle', 'unknown'):
        return st
    name = get_current_homework_name()
    print('  ⚠️ 作业已在自动连播中途（状态: %s），尝试重启练习…' % st)
    print('  记录作业名称: %s' % (name or '(未识别)'))
    close_practice()
    st2 = detect_page_state()
    print('  退出后页面状态: %s' % st2)
    if st2 == 'detail':
        start_practice()
    else:
        if st2 != 'list':
            go_list()              # 只有在主页/其他地方才导航
            time.sleep(2)
        else:
            print('  (已在列表页，保持当前 tab)')
        # 优先按名称找回原来那份作业
        opened = open_homework_by_name(name)
        if not opened:
            print('  按名称没找到，回退按序号找…')
            if not open_homework_any(1):
                print('  ⚠️ 当前列表里没找到可做作业')
                return button_state()
        start_practice()
    time.sleep(2)
    new_st = button_state()
    print('  重启后状态: %s' % new_st)
    return new_st


def loop_sequential_follow(audio_dir, count, seg_durations=None, start_idx=1, max_extra=10):
    """逐句跟读（自动连播）：等录音开始 → 立即播放 → 等录音自动结束 → 下一句。

    默认从第 start_idx 句开始顺序跟读（自动连播是顺序的，不需要猜）。
    """
    print('== 逐句跟读（自动连播模式，%d 句起）==' % start_idx)
    st = button_state()
    print('  初始状态: %s' % st)
    if st in ('idle', 'unknown'):
        print('  点「播放」开始流程…')
        click_sel('.btn-play')
        time.sleep(1)

    total = len(seg_durations) if seg_durations else count
    cur_idx = start_idx
    done = 0
    for i in range(1, count + max_extra + 1):
        # 等录音开始
        t0 = time.time()
        while time.time() - t0 < 20:
            if button_state() == 'recording':
                break
            time.sleep(0.1)
        else:
            if i == 1:
                print('  ⚠️ 未等到录音开始（当前状态: %s）' % button_state())
            else:
                print('  ✅ 流程结束（已处理 %d 句）' % done)
            break

        if cur_idx > total:
            print('  ✅ 已到总句数（%d），结束' % total)
            break
        # 每句开始前清一下居中弹窗（「恭喜完成练习」会延迟弹出，挡住画面）
        if dismiss_modal_fast():
            print('    (清掉延迟弹出的居中弹窗)', flush=True)
            time.sleep(0.4)
        _progress('逐句跟读 %d/%d' % (cur_idx, total), cur_idx, total)
        print('  [第 %d/%d 句] 录音已开始 → 立即播放…' % (cur_idx, total), flush=True)

        ok = play_idx(audio_dir, cur_idx)
        if not ok:
            print('  ❌ 音频播放失败，中止（检查 VB-Cable / 依赖）')
            diagnose()
            return False
        # 音频播完后立即点「停止录音」，不等系统自动停（每句省 10+ 秒）
        t0 = time.time()
        time.sleep(CONFIG.get('audio_tail', 0.5))   # 等声卡缓冲排空，避免截断尾音
        stop_r = click_recording()
        if isinstance(stop_r, dict) and stop_r.get('ok'):
            print('    音频结束 → 立即停止录音', flush=True)
        else:
            print('    音频结束（未找到停止按钮，等系统自动停）', flush=True)
        # 等录音真正结束（状态离开 recording）
        while time.time() - t0 < 30:
            if button_state() != 'recording':
                break
            time.sleep(0.3)
        print('    录音结束（%.1fs），等待下一句…' % (time.time() - t0), flush=True)
        done += 1
        cur_idx += 1
    print('  ✅ 完成，共处理 %d 句' % done)
    return True
_find_submit_js = """(function(){
  var cands = document.querySelectorAll('.footer-btn, button, .btn, [class*=submit]');
  for (var i=0;i<cands.length;i++){
    var b = cands[i];
    if (b.offsetParent === null) continue;
    if ((b.innerText||'').trim() === '提交') {
      var cls = (b.className||'').toString();
      var dis = !!b.disabled || cls.indexOf('is-disabled') >= 0;
      return {found:true, disabled:dis, cls:cls.slice(0,80)};
    }
  }
  return {found:false};
})()"""

_click_submit_js = """(function(){
  var cands = document.querySelectorAll('.footer-btn, button, .btn');
  for (var i=0;i<cands.length;i++){
    var b = cands[i];
    if (b.offsetParent === null) continue;
    if ((b.innerText||'').trim() === '提交') { b.click(); return {ok:1}; }
  }
  return {ok:0};
})()"""

def submit():
    """点提交并**验证**是否真的提交成功（有结果页 = 成功）。"""
    st = cdp(_find_submit_js)
    print('  [提交] 按钮检测:', st)
    if not isinstance(st, dict) or not st.get('found'):
        print('  [提交] ❌ 页面上找不到「提交」按钮（可能还有题没录完）')
        return False
    if st.get('disabled'):
        print('  [提交] ❌ 「提交」按钮是灰的（还有题没录完），无法提交')
        return False
    r = cdp(_click_submit_js)
    if not (isinstance(r, dict) and r.get('ok')):
        print('  [提交] ❌ 点击失败')
        return False
    time.sleep(2)
    t = cdp_text()
    if '是否确定提交' in t or '确定提交' in t:
        print('  [提交] 出现确认框，点「确定」')
        click_text('确定')
        time.sleep(4)
    t2 = cdp_text()
    if ('完成时间' in t2 or '完整度' in t2 or '准确度' in t2
            or '优秀练习榜' in t2 or '恭喜完成' in t2):
        print('  [提交] ✅ 检测到结果页，提交成功')
        return True
    print('  [提交] ⚠️ 已点提交但未检测到结果页')
    print('  当前页面片段:', t2[:200].replace('\n', ' | '))
    return False

def report_score():
    """从结果页解析总分（不是第一个"N分"，避免误取完整度/单题分）。"""
    t = cdp_text()
    lines = [l.strip() for l in t.split('\n')]
    # 结果页格式: "<标题>完成时间：<时间>\n<总分>分\n完整度: N分..."
    for i, line in enumerate(lines):
        if '完成时间' in line:
            for j in range(i + 1, min(i + 4, len(lines))):
                m = re.match(r'^(\d+)\s*分$', lines[j])
                if m:
                    return m.group(0)
    # 兜底：紧挨着"完整度"的上一行通常是总分
    for i, line in enumerate(lines):
        if line.startswith('完整度'):
            if i > 0:
                m = re.match(r'^(\d+)\s*分$', lines[i - 1])
                if m:
                    return m.group(0)
    # 最后兜底：第一个单独成行的"N分"
    for line in lines:
        m = re.match(r'^(\d+)\s*分$', line)
        if m:
            return line
    return '(页面未显示总分)'

# ---------------------------------------------------------------- CLI
def cmd_list():
    launch_client()
    go_list()
    click_text('待完成'); time.sleep(2)
    t = cdp_text()
    print(t[:1200])

_extract_js = """(function(){
  var items = document.querySelectorAll('.exam-content-item, [id*=exam_content_item]');
  var out = [];
  var names = ['S','J','Susan','John','Tina','Jason'];
  for (var i=0;i<items.length;i++){
    var t = items[i].innerText || '';
    var lines = t.split('\\n').map(function(s){return s.trim();}).filter(Boolean);
    var eng = lines.filter(function(l){
      return /[A-Za-z]{2,}/.test(l) && !/[\\u4e00-\\u9fff]/.test(l) && names.indexOf(l) < 0;
    });
    if (eng.length) out.push(eng.join(' '));
  }
  return out;
})()"""

_extract_readaloud_js = """(function(){
  // 一次一题：取页面主区域英文行（去中文、去角色名）
  var t = document.body.innerText || '';
  var names = ['S','J','Susan','John','Tina','Jason'];
  var lines = t.split('\\n').map(function(s){return s.trim();}).filter(Boolean);
  var eng = lines.filter(function(l){
    return /[A-Za-z]{2,}/.test(l) && !/[\\u4e00-\\u9fff]/.test(l) && names.indexOf(l) < 0
      && ['分句练习','展示翻译','原文试听','点击录音','上一题','下一题','设置'].indexOf(l) < 0
      && l.indexOf('Unit ') !== 0;
  });
  return eng;
})()"""

def extract_sentences(kind):
    """抽取要朗读的句子。

    优先按题型专用选择器抽，抽不到再回退到「页面英文行」方式，
    以兼容对话气泡、短文等不同排版。
    """
    candidates = []
    if kind == 'sentence':
        v = cdp(_extract_js)          # .exam-content-item 结构（分句练习）
        if isinstance(v, list) and v:
            candidates = v
    if not candidates:
        v = cdp(_extract_readaloud_js)  # 页面英文行（对话/短文/跟读通用）
        if isinstance(v, list):
            candidates = v
    # 去重（保持顺序）
    seen = set()
    out = []
    for t in candidates:
        t = (t or '').strip()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out

_click_do_js = """(function(){
  var idx = %d;
  var want = ['做练习', '继续练习', '补交', '去完成', '开始练习', '补交模考',
                '重新练习', '重新做', '再次练习', '去练习'];
  // 只认单个作业卡片 .homework-item，避免匹配到整个列表容器
  var items = document.querySelectorAll('.homework-item');
  var hits = [];
  for (var i=0;i<items.length;i++){
    var it = items[i];
    if (it.offsetParent === null) continue;
    var btns = it.querySelectorAll('[class*=overtime], [class*=btn], button, [class*=do]');
    for (var j=0;j<btns.length;j++){
      var bt = (btns[j].innerText||'').replace(/\\s+/g, '').trim();
      if (want.indexOf(bt) >= 0) { hits.push(btns[j]); break; }
    }
  }
  if (hits[idx-1]) { hits[idx-1].click(); return {ok:1, count: hits.length}; }
  return {ok:0, count: hits.length};
})()"""


def detect_page_state():
    """判断当前页面处于哪一步：practice（练习页）/ detail（详情页）/ list（作业列表）/ home（主页）。"""
    h = page_hash().lower()
    if 'readaloud' in h or 'readsentence' in h:
        return 'practice'
    d = cdp(_diag_js)
    if isinstance(d, dict) and (d.get('items', 0) > 0 or d.get('records', 0) > 0):
        return 'practice'
    r = cdp(_start_btn_js)
    if isinstance(r, dict) and r.get('ok'):
        return 'detail'
    if '/main/homework' in h:
        return 'list'
    return 'home'


def get_current_homework_name():
    """从当前练习页读取作业名称（只认含题型关键词的标题行，避免误取账号/菜单）。"""
    t = cdp_text()
    if not t:
        return ''
    lines = [l.strip() for l in t.split('\n') if l.strip()]
    for line in lines[:15]:
        if len(line) > 60:
            continue
        if any(k in line for k in ('Unit', '对话', '短文', '跟读', '朗读',
                                   '单词', '句子', '模拟', '测试', '课文', '分句')):
            return line
    return ''


_open_by_name_js = """(function(){
  var name = %s;
  var want = ['做练习', '继续练习', '补交', '去完成', '开始练习', '补交模考'];
  // 只认单个作业卡片，避免命中整个列表容器
  var items = document.querySelectorAll('.homework-item');
  for (var i=0;i<items.length;i++){
    var it = items[i];
    if (it.offsetParent === null) continue;
    if ((it.innerText||'').indexOf(name) < 0) continue;
    var btns = it.querySelectorAll('[class*=overtime], [class*=btn], button, [class*=do]');
    for (var j=0;j<btns.length;j++){
      var bt = (btns[j].innerText||'').replace(/\\s+/g, '').trim();
      if (want.indexOf(bt) >= 0) {
        btns[j].click();
        return {ok:1, count: items.length};
      }
    }
    return {ok:0, found_item:true, count: items.length};
  }
  return {ok:0, found_item:false, count: items.length};
})()"""


def open_homework_by_name(name):
    """在当前列表按作业名称找到并点开（优先于按序号）。"""
    if not name:
        return False
    r = cdp(_open_by_name_js % json.dumps(name))
    if isinstance(r, dict) and r.get('ok'):
        print('  ✓ 按名称找到作业「%s」并打开（列表共 %s 个）' % (name, r.get('count')))
        time.sleep(3)
        # 验证打开的是不是这个作业（防止点错）
        actual = get_current_homework_name()
        if actual:
            if name in actual or actual in name:
                print('  ✓ 已确认打开: %s' % actual)
            else:
                print('  ⚠️ 打开的作业不匹配！期望「%s」，实际「%s」' % (name, actual))
                return False
        return True
    if isinstance(r, dict) and r.get('found_item'):
        print('  找到作业「%s」但没有可点的按钮' % name)
    else:
        print('  当前列表里没找到作业「%s」（列表共 %s 个）' % (name, r.get('count') if isinstance(r, dict) else '?'))
    return False


def open_homework_any(index=1):
    """在当前列表找第 index 个可做作业；当前 tab 找不到才切换 tab。

    支持「做练习 / 继续练习 / 补交 / 去完成」等按钮（含已过期作业的「补交」）。
    """
    # 1. 先在当前 tab 直接找（带重试：等列表渲染 / 关掉遮挡弹窗）
    cnt = 0
    for attempt in range(1, 7):
        r = cdp(_click_do_js % int(index))
        cnt = r.get('count') if isinstance(r, dict) else 0
        if isinstance(r, dict) and r.get('ok'):
            print('  ✓ 在当前列表找到第 %d 个作业（该页共 %s 个）' % (index, cnt))
            time.sleep(3)
            return True
        if cnt > 0:
            break      # 有按钮但第 N 个不存在，不用再等
        # 0 个按钮：可能被弹窗遮挡或还没渲染
        if attempt in (1, 3):
            dismiss_popups()
        time.sleep(1.5)
    print('  当前列表没有第 %d 个可做作业（共 %s 个），尝试切换 tab…' % (index, cnt))
    # 2. 再逐个 tab 试
    for tab in ('待完成', '已过期'):
        click_text(tab)
        time.sleep(2)
        dismiss_popups()
        r = cdp(_click_do_js % int(index))
        cnt = r.get('count') if isinstance(r, dict) else '?'
        if isinstance(r, dict) and r.get('ok'):
            print('  ✓ 在「%s」里找到第 %d 个作业（该页共 %s 个）' % (tab, index, cnt))
            time.sleep(3)
            return True
        print('  「%s」里没有第 %d 个可做作业（共 %s 个）' % (tab, index, cnt))
    return False


def _is_result_page(t):
    """判断当前是否已到结果页 / 提交成功。"""
    if not t:
        return False
    return (('完成时间' in t)
            or ('完整度' in t and '准确度' in t)
            or ('成功补交' in t)
            or ('补交成功' in t)
            or ('获得' in t and '分' in t))


def cmd_do(index):
    print('=== 开始做第 %d 份作业 ===' % index)
    print('[1/6] 检查/启动客户端…')
    if not launch_client():
        print('  ❌ 客户端启动失败，终止')
        return False

    dismiss_popups()   # 先清掉可能遮挡的弹窗（资源过期/升级提示等）
    state = detect_page_state()
    print('[2/6] 当前页面状态：%s' % state)

    if state == 'practice':
        print('  ✓ 已经在练习页，跳过导航，直接开始')
    elif state == 'detail':
        print('  ✓ 已在作业详情页，点「开始练习」')
        start_practice()
    else:
        print('  → 在列表/其他页面，开始自动导航')
        if state != 'list':
            go_list()          # 只有在主页/其他地方才点「班级练习」（避免重置当前 tab）
        else:
            print('  (已在作业列表，保持当前 tab)')
        print('[3/6] 在当前列表查找第 %d 个作业…' % index)
        if not open_homework_any(index):
            print('  ❌ 当前列表里没找到第 %d 个可做作业' % index)
            print('     💡 你可以先手动点进作业（看到「开始练习」按钮），再点「开始做作业」')
            return False
        print('[4/6] 点「开始练习」…')
        if not start_practice():
            print('  ⚠️ 没找到「开始练习」按钮（可能资源包还在下载，或已是练习页）')

    kind = detect_type()
    print('[5/6] 题型 = %s（页面 hash: %s）' % (kind, page_hash()))
    if kind == 'unknown':
        # 兜底：可能只是没点进练习页（日志里出现过 #/homeworkList?id=... 详情页）
        print('  ⚠️ 题型未知，检查是否还停在详情页…')
        r = cdp(_start_btn_js)
        if isinstance(r, dict) and r.get('ok'):
            print('  发现「开始练习」按钮（%s）→ 重试进入…' % r.get('via'))
            if start_practice():
                time.sleep(2)
                kind = detect_type(wait=5)
                print('  重试后题型 = %s（hash: %s）' % (kind, page_hash()))
        if kind == 'unknown':
            _h = page_hash().lower()
            if 'textinfo' in _h and '_resource' not in _h:
                print('  ⚠️ 当前是【在线模式】的 #/textInfo 页面')
                print('     说明这份作业的【资源包没有下载完整】—— 所以走了在线模式，')
                print('     页面结构和正常情况不同，本工具无法操作。')
                print('')
                print('  💡 解决办法（重要）：')
                print('     1. 关掉本助手，在 E听说 里【手动】点进这份作业')
                print('     2. 停在练习页等 10~30 秒，让资源下载完（页面上会有进度）')
                print('     3. 退出作业，重新打开助手即可正常')
                print('     常见原因：网络异常 / 校园网限制 / 客户端版本差异')
                # 顺带检测网络异常提示条
                try:
                    _neterr = cdp('''"""(function(){
                      var e = document.querySelector('.network-error');
                      if (!e) return 0;
                      var st = getComputedStyle(e);
                      return (st.display !== 'none' && st.visibility !== 'hidden') ? 1 : 0;
                    })()"""''')
                    if _neterr:
                        print('  ⚠️ 页面显示「网络可能存在异常」→ 先解决网络')
                except Exception:
                    pass
            print('  ⚠️ 无法识别题型，当前页面片段：')
            print(cdp_text()[:300])
            print('  💡 如果是手动进入的作业，请确认已点「开始练习」、看到题目页面')
            return False
    _hw_name = ''
    try:
        _hw_name = get_current_homework_name() or ''
    except Exception:
        pass

    texts = extract_sentences(kind)
    print('  抽取到 %d 句：' % len(texts))
    for t in texts[:5]:
        print('    -', t[:80])
    if not texts:
        print('  ❌ 抽取失败，页面片段：', cdp_text()[:200])
        return False
    audio_dir = os.path.join(DATA_DIR, 'audio', 'hw%d' % int(time.time()))
    print('[6/6] 准备朗读音频…')
    # 优先：本地逐句官方音频（对话/短文类型，切割瞬间完成，不用 TTS）
    local_ok = False
    seg_durations = []
    dlg_dir = find_dialogue_audio_dir(texts)
    if dlg_dir:
        print('  ✓ 发现本地逐句音频目录: %s' % dlg_dir)
        segs = build_dialogue_audio(dlg_dir, audio_dir)
        cnt = sum(1 for x in segs if x)
        print('  ✓ 已切割 %d 句官方音频（瞬间完成）' % cnt)
        if cnt > 0:
            local_ok = True
            # 构建 (句号, demo时长) 列表，用于运行中按 demo 时长反推句号
            try:
                items = parse_sentence_ctrls(dlg_dir)
                seg_durations = [(i, it['end'] - it['start'])
                                 for i, it in enumerate(items, 1)
                                 if it['start'] is not None and it['end'] is not None]
                print('  ✓ 已记录 %d 句 demo 时长（用于定位）' % len(seg_durations))
            except Exception as e:
                print('  ⚠️ 解析 demo 时长失败:', e)
    if not local_ok:
        print('  本地无逐句音频，使用 TTS 合成 -> %s' % audio_dir)
        synth(texts, audio_dir)

    # 控分：按档位处理音频（excellent 档不做任何事）
    try:
        apply_score_tier(audio_dir)
    except Exception as e:
        print('  ⚠️ 控分处理失败（不影响做作业）:', e)

    if kind == 'sentence':
        st = button_state()
        if st != 'unknown':
            print('  检测到「自动连播」模式（当前状态: %s）' % st)
            ensure_fresh_start()          # 若已在中途，重启练习从头开始
            loop_sequential_follow(audio_dir, len(texts), seg_durations, start_idx=1)
        else:
            loop_sentence_allpage(audio_dir)
    else:
        _loop_ok = loop_readaloud(audio_dir, len(texts))
        if _loop_ok is False:
            print('  ⚠️ 跟读循环提前中断（有题没做完），本份不判为完成')
            return False

    # 等提交/评分结果
    # 关键优化：分句练习/词汇训练【不会自动提交】，页面上「提交」按钮能点就立刻点，
    # 不再死等 15 秒（之前这里白等，用户看到的就是"按钮能点了却不动"）
    print('  等待提交/评分结果…', flush=True)
    t = ''
    tried_submit = False
    tried_back = False
    t0 = time.time()
    while time.time() - t0 < 25:
        t = cdp_text()
        if _is_result_page(t):
            break
        # 句子跟读点完最后一题会【直接跳回作业列表】——说明 App 已提交并退出，
        # 不能再去找「提交」按钮（找不到会误判失败）
        if is_on_list():
            print('  ✓ 页面已返回作业列表 → 说明已提交完成', flush=True)
            notify_homework_done('已提交', _hw_name)
            return True
        if not tried_submit:
            st = cdp(_find_submit_js)
            if isinstance(st, dict) and st.get('found') and not st.get('disabled'):
                print('  ✓ 检测到可点的「提交」按钮 → 立即提交', flush=True)
                tried_submit = True
                submit()
                t = cdp_text()
                continue
        # ★ 句子跟读这类题型：读完最后一句只显示"单题结果面板"，
        #   不会自动结算、也不会自己跳走 → 必须手动点右上角叉返回上一级。
        #   这里等 4 秒确认没自动跳，就替他点叉返回列表，视为完成。
        # ★ 只有【句子跟读】(#/readAloud_resource) 有这个特性：
        #   读完最后一题只显示单题结果面板，不自动结算也不跳转。
        #   其他题型（逐句跟读/分句练习/词汇训练）都会自动结算或出「提交」按钮，
        #   所以这里严格只用 'readaloud' 判定，避免误伤。
        if (not tried_back) and (time.time() - t0 > 6):
            _h = page_hash().lower()
            if ('readaloud' in _h) and ('wordquestion' not in _h):
                # ★ 先确认真的做完了，别把 12/15 当成完成
                _pos = get_pos()
                _cur = _pos.get('cur') if isinstance(_pos, dict) else None
                _tot = _pos.get('total') if isinstance(_pos, dict) else None
                if _cur and _tot and _cur < _tot:
                    print('  ⚠️ 作业还没做完（%d/%d）→ 不点叉，避免漏掉剩下的 %d 题'
                          % (_cur, _tot, _tot - _cur), flush=True)
                    print('     原因可能是「正在评分中」太久或录音按钮没出来')
                    return False
                print('  ✓ 句子跟读不会自动结算 → 点右上角叉返回上一级', flush=True)
                tried_back = True
                back_to_list()
                if is_on_list():
                    print('  ✓ 已返回作业列表 → 视为完成', flush=True)
                    notify_homework_done('已提交', _hw_name)
                    return True
                continue
        time.sleep(0.3)

    if _is_result_page(t):
        print('✅ 已自动提交（检测到结果页）')
        _sc = report_score()
        print('最终得分:', _sc)
        notify_homework_done(_sc, _hw_name)
        return True
    elif submit():
        print('✅ 已提交')
        _sc = report_score()
        print('最终得分:', _sc)
        notify_homework_done(_sc, _hw_name)
        return True
    else:
        print('⚠️ 未确认提交成功。当前页面片段：')
        print(t[:400])
        print('（提示：短文类作业录完会自动提交，可能只是结果页还没出来；请手动检查页面）')
        return False

# ---------------------------------------------------------------- 一键全部做完
_count_pending_js = """(function(){
  var want = ['做练习','继续练习','补交','去完成','开始练习','补交模考',
              '重新练习','重新做','再次练习','去练习'];
  var items = document.querySelectorAll('.homework-item');
  var n = 0;
  for (var i=0;i<items.length;i++){
    var it = items[i];
    if (it.offsetParent === null) continue;
    var btns = it.querySelectorAll('[class*=overtime],[class*=btn],button,[class*=do]');
    for (var j=0;j<btns.length;j++){
      var t = (btns[j].innerText||'').replace(/\\s+/g,'');
      if (want.indexOf(t) >= 0) { n++; break; }
    }
  }
  return n;
})()"""


def count_pending():
    """当前列表里还剩多少份「可做」作业；读不到返回 -1。"""
    r = cdp(_count_pending_js)
    try:
        return int(r)
    except Exception:
        return -1


_LIST_COUNT_JS = """(function(){return document.querySelectorAll('.homework-item').length;})()"""

_CLOSE_POPUP_JS = """(function(){
  function visible(el){
    if (!el) return false;
    var st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden') return false;
    if (parseFloat(st.opacity || '1') < 0.05) return false;
    var r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }
  // ★ 关键护栏：顶部 60px 是【软件标题栏】，那里的 ✕ 会「退出软件」，绝不点
  function inTitleBar(el){
    try { return el.getBoundingClientRect().top < 60; } catch(e) { return true; }
  }
  function safeClick(el, how){
    if (!visible(el) || inTitleBar(el)) return null;
    el.click();
    return {ok:1, how:how, cls:((el.className||'')+'').slice(0,60)};
  }

  // 1) 本 App 自定义 Modal 的关闭按钮（.modal-close）
  var mcs = document.querySelectorAll('.modal-close');
  for (var i=0;i<mcs.length;i++){
    var r1 = safeClick(mcs[i], 'modal-close');
    if (r1) return r1;
  }

  // 2) Element UI 标准弹窗
  var std = ['.el-dialog__headerbtn','.el-dialog__close','.el-message-box__headerbtn','.el-drawer__close-btn'];
  for (var s=0;s<std.length;s++){
    var r2 = safeClick(document.querySelector(std[s]), 'el-standard');
    if (r2) return r2;
  }

  // 3) ★ E卡推广弹窗（含「延期」字样 + E卡/已过期/升级）
  var divs = document.querySelectorAll('div');
  for (var d=0;d<divs.length;d++){
    var dv = divs[d];
    if (!visible(dv)) continue;
    var t = (dv.innerText||'');
    if (t.length > 300) continue;
    if (t.indexOf('延期') < 0) continue;
    if (t.indexOf('E卡') < 0 && t.indexOf('已过期') < 0 && t.indexOf('升级') < 0) continue;
    var btn = dv.querySelector('[class*=close],[class*=Close]');
    var r3 = safeClick(btn, 'ecard-popup-x');
    if (r3) return r3;
    var btns = dv.querySelectorAll('button,[class*=btn]');
    for (var c=0;c<btns.length;c++){
      var ct = (btns[c].innerText||'').replace(/\\s+/g,'');
      if (ct === '取消' || ct === '关闭' || ct === '知道了' || ct === '稍后再说') {
        var r4 = safeClick(btns[c], 'ecard-popup-btn:'+ct);
        if (r4) return r4;
      }
    }
  }

  // 4) 任意 modal/dialog 容器【内部】的关闭按钮
  var guess = document.querySelectorAll('[class*=modal],[class*=Modal],[class*=dialog],[class*=Dialog]');
  for (var g=0;g<guess.length;g++){
    var el = guess[g];
    if (!visible(el)) continue;
    var rr = el.getBoundingClientRect();
    if (rr.width < 100 || rr.height < 80) continue;
    var cands = el.querySelectorAll('[class*=close],[class*=Close]');
    for (var k=0;k<cands.length;k++){
      var r5 = safeClick(cands[k], 'modal-inner-x');
      if (r5) return r5;
    }
    var mb = el.querySelectorAll('button,[class*=btn]');
    for (var b=0;b<mb.length;b++){
      var bt = (mb[b].innerText||'').replace(/\\s+/g,'');
      if (bt === '确定' || bt === '知道了' || bt === '关闭' || bt === '好的') {
        var r6 = safeClick(mb[b], 'modal-inner-btn:'+bt);
        if (r6) return r6;
      }
    }
  }

  return {ok:0};
})()"""


def is_on_list():
    """真正判断是否在作业列表页：页面上有 .homework-item 卡片才算。"""
    r = cdp(_LIST_COUNT_JS)
    try:
        return int(r) > 0
    except Exception:
        return False


_QUICK_MODAL_JS = """(function(){
  // 护栏：顶部 60px 是标题栏，那里的 ✕ 会退出软件，绝不点
  function inTitleBar(el){
    try { return el.getBoundingClientRect().top < 60; } catch(e) { return true; }
  }
  var mcs = document.querySelectorAll('.modal-close');
  for (var i=0;i<mcs.length;i++){
    if (mcs[i].offsetParent !== null && !inTitleBar(mcs[i])) {
      mcs[i].click(); return {ok:1, how:'modal-close'};
    }
  }
  var m = document.querySelector('.modal');
  if (m && m.offsetParent !== null) {
    var b = m.querySelector('[class*=close]');
    if (b && b.offsetParent !== null && !inTitleBar(b)) {
      b.click(); return {ok:1, how:'modal-inner-close'};
    }
  }
  return {ok:0};
})()"""


def dismiss_modal_fast():
    """轻量版：只在真的有 .modal-close 时点一下。每句调用也不贵。"""
    r = cdp(_QUICK_MODAL_JS)
    return bool(r.get('ok')) if isinstance(r, dict) else False


def close_modal(max_try=3):
    """关掉页面上的【居中弹窗】（优秀榜/恭喜完成之类）。

    只点弹窗内部的关闭控件，绝不动页面主体上的叉 —— 避免误退出软件。
    """
    hits = 0
    for i in range(max_try):
        r = cdp(_CLOSE_POPUP_JS)
        if isinstance(r, dict) and r.get('ok'):
            hits += 1
            print('    (关闭居中弹窗: %s)' % r.get('how'), flush=True)
            time.sleep(0.9)
        else:
            break
    return hits > 0


# 兼容旧名字
def close_result_popup(max_try=3):
    return close_modal(max_try)


def _hash_is_main_level():
    """是否处于 /main 层级（主页/作业列表）。这里绝对不能点右上角叉，否则退出软件。"""
    h = (page_hash() or '').lower()
    if not h:
        return True
    return h.startswith('#/main') or '/main/' in h or h in ('#/', '#')


def _is_practice_page():
    """是否在练习/结果页（可以点右上角叉返回上一级）。"""
    if _hash_is_main_level():
        return False
    h = page_hash().lower()
    for kw in ('readaloud', 'readsentence', 'wordquestion', 'homework', 'result'):
        if kw in h:
            return True
    # 兜底：页面上有练习页的关闭按钮
    r = cdp("""(function(){var e=document.querySelector('.btn-tool.icon-close');return e&&e.offsetParent!==null?1:0;})()""")
    return bool(r)


def back_to_list(max_try=5):
    """从任意页面回到作业列表。

    正确顺序（用户实测）：
      1. 先关掉【居中弹窗】（优秀榜/恭喜完成）—— 不关的话后面全乱
      2. 在练习/结果页时，点右上角叉返回上一级（只点一次）
      3. 最终点左侧「班级练习」回列表

    安全护栏：hash 处于 /main 层级时【绝不】点右上角叉，否则会退出软件。
    """
    for i in range(max_try):
        if is_on_list():
            return True

        # ---- 1. 关居中弹窗（优先，且只点弹窗内部）----
        if close_modal(max_try=2):
            time.sleep(0.8)
            if is_on_list():
                return True
            continue

        # ---- 2. 练习/结果页 → 点右上角叉（一次）----
        if _is_practice_page():
            print('    (点右上角叉返回上一级)', flush=True)
            click_sel('.btn-tool.icon-close')
            time.sleep(1.8)
            if is_on_list():
                return True
            continue

        # ---- 3. 点「返回」文字 ----
        moved = False
        for txt in ('返回', '返回列表', '完成', '关闭'):
            r = click_text(txt)
            if isinstance(r, dict) and r.get('ok'):
                moved = True
                break
        if moved:
            time.sleep(1.2)
            continue

        # ---- 4. 点左侧「班级练习」----
        go_list()
        time.sleep(2)

    ok = is_on_list()
    print('  %s 回到作业列表' % ('✓ 已' if ok else '✗ 未能'))
    return ok


def cmd_do_all(max_count=30):
    """一键做完所有待完成作业：做完一份自动回列表继续下一份。"""
    print('=== 一键做完所有待完成作业 ===')
    if not launch_client():
        print('  ❌ 客户端启动失败')
        return 0

    done = 0
    fail_streak = 0
    for i in range(1, max_count + 1):
        back_to_list()
        time.sleep(1.5)
        # 二次确认：必须真的在列表页
        if not is_on_list():
            print('  ⚠️ 没回到作业列表，再试一次…')
            back_to_list(max_try=3)
            time.sleep(1.5)
        if not is_on_list():
            print('❌ 无法回到作业列表，停止')
            print('   请手动点左侧「班级练习」回到列表后，再点「全部做完」')
            break
        n = count_pending()
        print('')
        print('=' * 54)
        print('第 %d 轮 · 列表剩余 %s 份可做作业（已完成 %d）'
              % (i, n if n >= 0 else '?', done))
        print('=' * 54)
        if n == 0:
            # 诊断：确认是「真做完了」还是「数错了」
            cards = cdp(_LIST_COUNT_JS)
            print('    [诊断] 页面 hash: %s' % page_hash())
            print('    [诊断] .homework-item 卡片数: %s' % cards)
            print('    [诊断] count_pending 返回: %s' % n)
            print('✅ 列表里没有待完成作业了')
            break

        ok = cmd_do(1)
        if ok:
            done += 1
            fail_streak = 0
            print('✅ 第 %d 份完成（累计 %d 份）' % (i, done))
        else:
            fail_streak += 1
            print('⚠️ 第 %d 份没做成（连续失败 %d 次）' % (i, fail_streak))
            if fail_streak >= 2:
                print('❌ 连续失败 2 次，停止。')
                print('   常见原因：付费作业（需 E 卡）/ 已过期 / 题型不支持')
                break
        time.sleep(2)

    print('')
    print('=' * 54)
    print('=== 全部结束：本次成功完成 %d 份 ===' % done)
    try:
        notify('🎉 全部做完：共 %d 份' % done,
               '时间：%s' % time.strftime('%Y-%m-%d %H:%M:%S'))
    except Exception:
        pass
    print('=' * 54)
    return done


def cmd_status():
    print(cdp_text()[:1500])

def cmd_diagnose():
    """诊断主流程：打开作业→进练习→dump 页面结构（排查"找不到录音按钮"）。"""
    print('=== 诊断模式 ===')
    print('[1] 客户端:', '运行中（CDP %d）' % PORT if port_open() else '未运行')
    if not launch_client():
        diagnose(); return
    go_list()
    click_text('待完成')
    time.sleep(2)
    print('[2] 列表页 hash:', page_hash())
    print('[3] 打开第 1 份作业…')
    if not open_homework(1):
        print('  ❌ 打开作业失败，dump 当前页面：')
        diagnose(); return
    time.sleep(2)
    print('[4] 作业页 hash:', page_hash())
    print('[5] 点「开始练习」…')
    ok = start_practice()
    print('    开始练习: %s' % ('OK' if ok else '未找到按钮'))
    time.sleep(3)
    print('[6] 练习页 hash:', page_hash())
    print('[7] 题型:', detect_type())
    print('[8] 抽取句子数:', len(extract_sentences(detect_type())))
    diagnose()
    print('=== 诊断结束 ===')
    print('请把上面的输出，或文件 %s 发给我。' % DIAG_FILE)

def cmd_restart():
    subprocess.run(['taskkill', '/F', '/IM', 'ETSShell.exe'], capture_output=True)
    subprocess.run(['taskkill', '/F', '/IM', 'Ets.exe'], capture_output=True)
    time.sleep(2)
    launch_client()

def _ensure_utf8_stdout():
    """Windows 控制台默认 cp936/cp1252，打印中文会 UnicodeEncodeError，强制改 UTF-8。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass


def main():
    _ensure_utf8_stdout()
    args = sys.argv[1:]
    if not args or args[0] in ('-h', '--help', 'help'):
        print(__doc__); return
    cmd = args[0]
    if cmd == 'setup':
        setup()
    elif cmd == 'list':
        cmd_list()
    elif cmd == 'do':
        cmd_do(int(args[1]) if len(args) > 1 else 1)
    elif cmd == 'all':
        cmd_do_all(int(args[1]) if len(args) > 1 else 30)
    elif cmd == 'diagnose':
        cmd_diagnose()
    elif cmd == 'status':
        cmd_status()
    elif cmd == 'restart':
        cmd_restart()
    else:
        print('未知命令:', cmd); print(__doc__)

if __name__ == '__main__':
    main()
