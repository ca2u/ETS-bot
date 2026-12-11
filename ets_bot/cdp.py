# -*- coding: utf-8 -*-
"""纯 Python 的 Chrome DevTools Protocol (CDP) 客户端。

用于控制基于 CEF 的桌面客户端（如 E听说），无需 Node.js。
通过 CEF 暴露的调试端口（默认 10086）读取/操作页面。

依赖: aiohttp（已在 pylib 内置）
"""
import asyncio
import json

try:
    import aiohttp
except ImportError:  # 允许在没有 aiohttp 时给出清晰报错
    aiohttp = None


class CDPError(RuntimeError):
    pass


async def _eval_async(port: int, expression: str, timeout: float = 30.0):
    if aiohttp is None:
        raise CDPError('需要 aiohttp：pip install aiohttp')
    base = f'http://127.0.0.1:{port}'
    timeout = aiohttp.ClientTimeout(total=timeout)
    async with aiohttp.ClientSession(timeout=timeout) as sess:
        async with sess.get(f'{base}/json') as resp:
            targets = await resp.json()
        pages = [t for t in targets if t.get('type') == 'page']
        if not pages:
            raise CDPError('找不到页面 target：' + json.dumps(
                [t.get('type') for t in targets]))
        ws_url = pages[0]['webSocketDebuggerUrl']
        async with sess.ws_connect(ws_url) as ws:
            await ws.send_json({
                'id': 1,
                'method': 'Runtime.evaluate',
                'params': {
                    'expression': expression,
                    'returnByValue': True,
                    'awaitPromise': True,
                },
            })
            while True:
                msg = await ws.receive_json()
                if msg.get('id') != 1:
                    continue
                if 'error' in msg:
                    raise CDPError(str(msg['error']))
                result = msg.get('result', {})
                if result.get('exceptionDetails'):
                    detail = result['exceptionDetails']
                    exc = detail.get('exception', {})
                    raise CDPError('JS 异常: ' + str(exc.get('description', detail.get('text'))))
                return result.get('result', {}).get('value')


def cdp_eval(port: int, expression: str, timeout: float = 30.0):
    """同步执行一段页面 JS，返回可 JSON 化的结果。"""
    return asyncio.run(_eval_async(port, expression, timeout))


async def _screenshot_async(port: int, out_path: str, timeout: float = 30.0):
    if aiohttp is None:
        raise CDPError('需要 aiohttp')
    import base64
    base = f'http://127.0.0.1:{port}'
    timeout = aiohttp.ClientTimeout(total=timeout)
    async with aiohttp.ClientSession(timeout=timeout) as sess:
        async with sess.get(f'{base}/json') as resp:
            targets = await resp.json()
        pages = [t for t in targets if t.get('type') == 'page']
        if not pages:
            raise CDPError('找不到页面 target')
        async with sess.ws_connect(pages[0]['webSocketDebuggerUrl']) as ws:
            await ws.send_json({'id': 1, 'method': 'Page.captureScreenshot',
                                'params': {'format': 'png'}})
            while True:
                msg = await ws.receive_json()
                if msg.get('id') != 1:
                    continue
                data = msg.get('result', {}).get('data')
                if not data:
                    raise CDPError('截图失败')
                with open(out_path, 'wb') as f:
                    f.write(base64.b64decode(data))
                return out_path


def cdp_screenshot(port: int, out_path: str, timeout: float = 30.0):
    return asyncio.run(_screenshot_async(port, out_path, timeout))


def cdp_alive(port: int, timeout: float = 3.0) -> bool:
    """检测调试端口是否可连（即客户端是否在运行）。"""
    import urllib.request
    try:
        urllib.request.urlopen(f'http://127.0.0.1:{port}/json/version',
                               timeout=timeout)
        return True
    except Exception:
        return False
