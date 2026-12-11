# ets-bot

[![CI](https://github.com/ca2u/ETS-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/ca2u/ETS-bot/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows-lightgrey)]()
[![QQ群](https://img.shields.io/badge/QQ群-1107099592-12B7F5)](#-交流群)

一个**纯 Python** 的 Windows 桌面客户端自动化工具，演示三件通用能力：

1. **CEF 客户端 CDP 自动化** —— 通过 Chrome DevTools Protocol 连接基于 CEF 的桌面应用
   （如 Electron/CEF 壳），执行 JS、读写页面、自动点击。
2. **虚拟声卡音频注入** —— 把程序生成的音频（TTS）播放到 [VB-Cable] 虚拟线缆，
   让任意桌面应用在"录音"时录到程序生成的音频。
3. **桌面通知** —— 作业做完后通过 PushPlus / Server酱 推送微信通知（见下方「手机通知」）。

项目内置一个 **E听说（讯飞易听说）作业自动化** 的参考实现，用于验证上述能力。

> ⚠️ **请先阅读 [DISCLAIMER.md](DISCLAIMER.md)。本项目仅供学习、软件测试与无障碍用途，
> 禁止用于任何考试作弊或学术不端行为。**

> 🚀 **第一次拿到本项目？请看 [docs/QUICKSTART.md](docs/QUICKSTART.md)** ——
> 从装 VB-Cable 到跑通第一份作业的完整步骤 + 常见问题排查。

## 两种用法

### 🖱️ 普通用户：直接双击 exe

去 [Releases](../../releases) 下载 `ets-bot.exe`，双击运行：

1. 点 **「① 检查环境」**（自动启动客户端、设好虚拟声卡）
2. 点 **「② 刷新列表」** 看有哪些作业
3. 选好第几份，点 **「③ 开始做作业」**
4. 做完点 **「查看分数」** 核对

> exe 是单文件、免安装；但**仍需先装 VB-Cable 并重启一次**（见下文安装步骤），
> 这是音频注入的硬件前提，任何软件都绕不过。
>
> 🔓 **双击被 Windows 拦截？** 跑一次 `unblock.ps1`（管理员）把 exe 加入 Defender
> 排除项即可，详见 [docs/QUICKSTART.md](docs/QUICKSTART.md#双击-exe-被-windows-拦截windows-已保护你的电脑)。

### ⌨️ 开发者：命令行 / 二次开发

见下方「安装」与「使用」。源码 MIT 许可，`ets_bot/cdp.py`（CEF 自动化）和
音频注入部分可单独拆解复用。

## 为什么有意思

| 问题 | 本项目给出的通用解法 |
|---|---|
| CEF 应用没有开放 API，怎么自动化？ | 它默认开 DevTools 调试端口（如 10086），用 CDP 直接操作页面 DOM |
| 应用只允许"麦克风"录音，怎么喂音频？ | 装 VB-Cable，把音频播到 `CABLE In`，默认录音设备设为 `CABLE Output` |
| CEF 客户端一装虚拟声卡就崩？ | 先禁用虚拟声卡 → 启动客户端 → 再启用（已封装） |
| 想批量做重复朗读题？ | Edge-TTS 合成 + 自动点击录音/下一题/提交 |

## 仓库结构

```
ets-bot/
├── ets_bot/
│   ├── __init__.py
│   ├── cdp.py           # 纯 Python CDP 客户端（WebSocket，无 Node 依赖）
│   ├── run.py           # 主程序：客户端控制 / 自动化流程 / CLI
│   ├── gui.py           # 图形界面（tkinter）
│   └── set_default.py   # 通过 IPolicyConfig 设置默认音频设备
├── launcher.py          # exe 启动入口
├── ets-bot.spec         # PyInstaller 打包配置
├── build_exe.ps1        # 一键打包 exe
├── config.example.json  # 配置示例（复制为 config.json 后修改）
├── setup.ps1            # 一键安装 VB-Cable / 检查环境
├── pyproject.toml
├── DISCLAIMER.md
├── LICENSE
├── docs/QUICKSTART.md
└── .github/workflows/   # CI + Release（打 tag 自动构建 exe）
```

## 安装

### 1. 依赖

- Windows 10/11
- Python 3.10+
- [VB-Cable](https://vb-audio.com/Cable/) 虚拟声卡
- 目标客户端（默认 E听说，装在 `C:\Program Files (x86)\ETS`）

### 2. 安装 Python 依赖

```powershell
pip install -e .
# 或
pip install aiohttp edge-tts sounddevice
```

### 3. 安装 VB-Cable（管理员，仅首次）

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

> VB-Cable 装好后可能需要**重启**一次，虚拟线缆才会真正开始传输音频。

### 4. 配置

```powershell
copy config.example.json config.json
# 按需修改路径 / 设备名 / 语音
```

## 使用

```powershell
python -m ets_bot.run setup     # 环境检查 + 启动客户端
python -m ets_bot.run list      # 列出待完成/已完成作业
python -m ets_bot.run do 1      # 做第 1 份待完成作业（自动识别题型 → 合成 → 录音 → 提交）
python -m ets_bot.run status    # 打印当前页面文本（核对分数）
python -m ets_bot.run restart   # 重启客户端（自动规避启动崩溃）
```

## 📱 手机通知（可选）

作业做完后自动推送到微信，不用一直守着电脑。

### 开启步骤

1. 打开软件，点 **「设置」**
2. 勾选 **「启用手机通知」**
3. 选推送服务，按弹窗里的提示去拿 Token：

   | 服务 | 注册地址 | 要求 |
   |---|---|---|
   | **PushPlus** | [pushplus.plus](https://www.pushplus.plus) | 微信扫码登录 + 实名认证 + 关注公众号 |
   | **Server酱** | [sct.ftqq.com](https://sct.ftqq.com) | 微信扫码登录 + 关注公众号，拿 SendKey |

4. 把 Token 粘贴到输入框
5. 点 **「测试发送」** —— 微信收到就说明打通了
6. 点 **「保存」**

### 会收到什么

| 时机 | 内容 |
|---|---|
| 每份作业完成 | `✅ 作业完成 · Unit 6 短文 逐句跟读` / `得分：95分` |
| 全部做完 | `🎉 全部做完：共 4 份` |

### 配置存在哪

Token 保存在 exe 同目录的 `notify.json` —— **纯本地，不上传任何服务器**。
覆盖新版本 exe 不会丢配置；换电脑需要重填（或手动把这一个文件复制过去）。

> 通知失败（断网 / Token 写错 / 服务端故障）只会打印一行 `[通知]` 日志，
> **绝不影响做作业**。

## 工作原理（技术细节）

```
┌────────────┐   CDP (ws://127.0.0.1:10086)   ┌──────────────┐
│  cdp.py    │ ─────────────────────────────▶ │ CEF 客户端页面 │
└────────────┘                                └──────────────┘
       ▲                                              │
       │ 读页面 / 点击按钮 / 读取分数                    │
       │                                              ▼
┌────────────┐   Edge-TTS 合成 mp3 → wav      ┌──────────────┐
│  run.py    │ ─────────────────────────────▶ │  CABLE In    │
└────────────┘                                └──────┬───────┘
       │                                             │ 虚拟线缆
       │ 点击"录音"                                  ▼
       │                                      ┌──────────────┐
       └──────────────────────────────────────│ CABLE Output │◀── 客户端录音输入
                                              └──────────────┘
```

### 关键步骤

1. **启动客户端**：`pnputil /disable-device` 禁用 VB-Cable → 启动 → 再启用（避免 CEF 启动崩溃）。
2. **连接 CDP**：`cdp.py` 用 `aiohttp` WebSocket 连 `http://127.0.0.1:10086/json` 得到的页面 target。
3. **识别题型**：
   - `readAloud_resource` → 一次一题，有"下一题"；
   - `readSentence` → 一页多句，每句独立录音按钮。
4. **准备朗读音频（本地优先）**：
   - **优先**：扫描 `%APPDATA%\ETS\<作业目录>\content_*\material\*.mp3`，用**官方示范音频**（发音标准、离线、更快）；
   - **回退**：找不到本地音频时用 Edge-TTS 合成。
5. **注入录音**：播放到 CABLE In，客户端从 CABLE Output 录音。
6. **提交**：点"提交" → "确定"，或跟读类自动提交。

## 🗂️ E听说 本地数据揭秘（技术观察）

这是一个可能很多人不知道的点：**E听说 每次打开作业，都会把整份内容下载到本地**，
而不是每次操作都联网去取。

这意味着做自动化时，**根本不用"识别屏幕"**——直接读文件就能知道题目是什么。

### 数据位置

```
%APPDATA%\ETS\
└── <作业编号>\
    ├── content_<题目ID>\
    │   ├── content.json      ← 题目内容（结构类型 + 值 + 翻译）
    │   ├── content2.json     ← 同上（副本）
    │   ├── info.json         ← 题目附加信息
    │   └── material\
    │       └── content.mp3   ← ⭐ 官方示范音频
    └── template_<模板ID>\    ← 试卷/练习模板
        ├── ctrl.json         ← 答题流程控制（播放顺序）
        ├── info.json         ← 考试说明（题型、时间要求）
        ├── res.json          ← 资源清单
        └── material\*.mp3    ← 整段音频（短文/对话等）
```

### `content.json` 长这样

```json
{
  "structure_type": "collector.word",
  "info": {
    "stid": "860947",
    "value": "fire",
    "translate": "火；火灾；射击；开火",
    "audio": "content.mp3"
  }
}
```

`structure_type` 标明题型（`collector.word` / `collector.read` / `collector.repeat_essay` 等），
`info.value` 就是题目本身。

### 能拿到什么？

| 内容 | 状态 | 说明 |
|---|---|---|
| **题目** | ✅ 确认 | `info.value` |
| **翻译** | ✅ 确认 | `info.translate` |
| **官方示范音频** | ✅ 确认 | `material/content.mp3` |
| **答案** | ⚠️ 部分 | **朗读类**的"答案"就是 `value` 本身；**客观题（选择/填空）的答案字段尚未确认** |

> ⚠️ 客观题的答案**不一定**在本地：`info.json` 是考试说明、`ctrl.json` 是流程控制，
> 真正的答案可能在 `res.json` 里，或需要联网获取——本项目尚未验证这一点。

### 本项目怎么用它

单词 / 词组 / 句子跟读类作业，会优先读取 `material/content.mp3` 这个**官方示范音频**：

- 发音是讯飞官方的，比 TTS 更标准（打分更稳）
- 完全离线，不依赖网络
- 无需合成，速度更快

找不到本地音频时才回退到 Edge-TTS。

## 已知限制

- **付费作业**：部分作业标记"付费作业"，需要有效的 E 卡，过期会弹付费墙，无法绕过。
- **极少数短语**：独立短语（如 `draw to a close`）在某些题型下录音可能卡住，
  脚本有超时保护但可能得 0 分；整句朗读不受影响。
- **句子抽取是启发式**：按"英文行、去中文、去角色名"从 DOM 提取，
  个别排版特殊页面可能需微调 `_extract_js`。
- **词汇训练速度较慢**：`朗读词汇` 这类题型一次只显示一个单词，无法预先抽取全部，
  只能逐题现场 TTS 合成（约 1-2 秒/词）。62 词的作业会多花 1-2 分钟。
- **目前只支持朗读/跟读类题型**：单词朗读、分句练习、句子跟读、看音标跟读、
  **对话逐句跟读、短文逐句跟读、短文整篇朗读**都可以；
  听力选择题、听填表格、情景反应、口语表达/口头作文、阅读理解/写作暂不支持。
  工具核心是 CDP 操控客户端 UI——理论上能点任何按钮、填任何输入框，缺的只是每种题型的自动化逻辑。

## 🎧 逐句跟读是怎么做的（技术细节）

「对话逐句跟读 / 短文逐句跟读」是**系统自动连播**的题型：
点开始后，App 自己播放原文示范 → 停顿 → 自动录音 → 下一句，全程不停。

### ⚠️ 使用说明（第一次用必看）

逐句跟读的流程和其他题型不一样，**第一次进入练习时软件不会立刻开始读**：

1. **第一次进入练习** → 软件**不读**，先处理音频（从本地切割官方逐句音频，约 2 秒）
2. **处理完成后** → 软件会**自动退出练习，再重新进入**（保证从第 1 句开始，顺序不乱）
3. **重新进入后** → 才真正开始逐句跟读

> **这个"退出重进"是故意的**，目的是防止中途操作打乱系统安排的顺序。
> 看到软件退出重进**不要慌，也不要手动操作**，让它自己跑完即可。

### 难点
1. 你没法控制节奏，音频慢一步就错过整句
2. 不知道当前读的是第几句

### 解法
**本地数据里有逐句时间轴**。E听说 把内容下载到本地时，每个句子都有一个 `ctrl` 文件：

```json
{"type":"file.audio","filename":"576591.mp3","playparams":"0,3.5","playhint":"原文播放"}
                                              ↑ 第1句 = 整段音频的 0~3.5 秒
{"type":"action.record","playtime":5.9,"playhint":"录音中"}
```

所以可以：

1. **切割官方音频**：按 `playparams` 用 ffmpeg 切出每一句的官方录音
   → 23 句仅需 **2 秒**（TTS 合成要 60 秒），且发音标准
2. **监听状态机**：页面按钮类名就是状态——
   `btn-pause`（原文播放）→ `btn-stopRecord`（录音）→ `btn-loading`（下一句）
   一检测到录音就注入音频（延迟 < 200ms）
3. **重启练习从头跟**：如果发现已在自动连播中途，自动退出并按**作业名称**重新进入，
   之后纯顺序 +1 跟读（不靠时长猜，避免重复时长导致乱跳）

### 与普通题型的区别

| 题型 | 模式 |
|---|---|
| 单词朗读 / 分句练习 / 句子跟读 | 手动点录音 → 播放 → 下一题（原流程） |
| 对话/短文 **逐句跟读** | 重启+顺序跟读（系统自动连播，必须从头） |

### 后续计划

- **听填表格、听力选择题**：可能**不需要接入 AI**，因为本地 `content.json` 里通常带答案
  → 直接读答案 → 自动点选/填写。
- **情景反应、口语表达/作文**：需要**现场生成回答**，计划让用户手动接入 AI 模型 API
  （自己填 Key，作者不承担调用费用）。

## 贡献

欢迎提交 Issue / PR，尤其是：

- 更稳健的页面元素定位（避免依赖某个版本的类名）；
- 更多题型支持；
- 纯 Python 的音频设备管理（目前 `set_default.py` 用 ctypes 调 COM）。

## 💬 交流群

有问题、想反馈 bug、或者想交流使用心得，欢迎加群：

- **QQ 群**：`1107099592`

> 加群请备注「GitHub」，方便通过。

---

## 许可证

[MIT](LICENSE)。使用前请阅读 [DISCLAIMER.md](DISCLAIMER.md)。

## ❤️ 支持作者

**您的支持是我前进的动力 ❤️ 感谢每一份心意！**

如果这个小工具帮到了你，欢迎：

- 给仓库点个 **⭐ Star**
- 把软件推荐给需要的同学
- 点界面上的 **「❤️ 打赏」** 按钮（微信 / 支付宝收款码已内置，见 [DONATE.md](DONATE.md)）

[VB-Cable]: https://vb-audio.com/Cable/
