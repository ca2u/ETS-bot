# 快速上手（Quick Start）

这份文档写给**第一次拿到本项目的人**：从零开始，一步步跑通。

## 0. 先确认前提

| 前提 | 说明 | 不满足会怎样 |
|---|---|---|
| Windows 10/11 | 本项目只支持 Windows（用了 `pnputil`、COM、WASAPI） | 无法运行 |
| Python 3.10+ | 用来跑 `ets_bot` | 无法安装 |
| 目标客户端已安装并已登录 | 默认是 E听说，装在 `C:\Program Files (x86)\ETS` | 连不上调试端口 |
| VB-Cable 虚拟声卡 | 音频注入的桥梁，需装一次 | 录音里没有声音，得 0 分 |

## 1. 下载代码

```powershell
git clone https://github.com/<你的用户名>/ets-bot.git
cd ets-bot
```

（没装 git？点 GitHub 页面的 **Code → Download ZIP**，解压后进目录。）

## 2. 安装 Python 依赖

```powershell
pip install -e .
```

> 国内网络慢可以换源：
> ```powershell
> pip install -e . -i https://pypi.tuna.tsinghua.edu.cn/simple
> ```

装完验证：

```powershell
python -m ets_bot.run --help
```

能看到命令帮助就说明装好了。

## 3. 安装 VB-Cable（首次，需重启）

**方式 A：用脚本自动装**

```powershell
# 需要管理员 PowerShell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

**方式 B：手动装**

1. 打开 <https://vb-audio.com/Cable/>
2. 下载 `VBCABLE_Driver_Pack43.zip`，解压
3. 右键 `VBCABLE_Setup_x64.exe` → **以管理员身份运行** → Install
4. **重启电脑**（重要：不重启虚拟线缆可能不传输音频）

装完检查：设备管理器 → 声音、视频和游戏控制器 → 应能看到
`VB-Audio Virtual Cable`，以及 "CABLE Input" / "CABLE Output"。

## 4. 配置

```powershell
copy config.example.json config.json
```

用记事本打开 `config.json`，按你的机器修改：

```json
{
  "ets_dir": "C:\\Program Files (x86)\\ETS",     // 客户端安装目录
  "cable_capture": "CABLE Output",              // 虚拟声卡"录音"设备名
  "cable_render": "CABLE",                      // 虚拟声卡"播放"设备名
  "voice": "en-US-AriaNeural",                  // TTS 语音
  "cdp_port": 10086                             // 客户端调试端口
}
```

**设备名怎么确认？**
- 右键任务栏音量图标 → 声音设置 → 看"输入/输出"里 VB-Cable 的名字；
- 中文系统可能叫 `扬声器 (VB-Audio Virtual Cable)` / `CABLE Output (VB-Audio Virtual Cable)`；
- 把 `cable_capture` 填成录音设备里那个 **CABLE Output ...** 的名字即可。

## 5. 检查环境（管理员 PowerShell）

```powershell
python -m ets_bot.run setup
```

它会：
- 检查客户端是否在运行，没运行就**自动启动**（含崩溃规避）；
- 把默认录音设备设为 `CABLE Output`；
- 检查 VB-Cable 和依赖。

看到 `== 检查完毕 ==` 且没有明显报错即可。

## 6. 开始用

```powershell
python -m ets_bot.run list      # 看有哪些作业
python -m ets_bot.run do 1      # 自动做第 1 份待完成作业
python -m ets_bot.run status    # 看当前页面分数
```

`do` 会依次：进入作业 → 识别题型 → 合成英文朗读音频 → 逐句注入虚拟声卡录音
→ 提交 → 打印最终分数。

## 常见问题（Troubleshooting）

### 双击 exe 被 Windows 拦截（"Windows 已保护你的电脑"）？
这是 Windows 对**未数字签名**的 exe 的标准提示。三种解法：

1. **（推荐）加入 Defender 排除项** —— 管理员 PowerShell 运行：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\unblock.ps1
   ```
   它会把 exe 加入 Defender 排除，之后双击不再拦截。

2. **去掉"来自 Internet"标记**（如果是下载来的）：
   ```powershell
   Unblock-File .\dist\ets-bot.exe
   ```
   或右键 exe → 属性 → 勾选「解除锁定」。

3. **SmartScreen 一次性放行**：点「更多信息」→「仍要运行」（仅首次）。

> 要让**所有人**下载后都不被拦截，只能购买代码签名证书（约 ¥1000+/年）；
> 这是所有个人开发的小工具的共性问题。

### 客户端启动就崩溃？
E听说 在 **VB-Cable 启用时** 启动会崩。本项目已内置规避顺序：
先 `pnputil /disable-device` 禁用 VB-Cable → 启动客户端 → 再 `enable-device` 启用。
如果手动启动，请记住这个顺序。

### 连不上 CDP 端口 10086？
- 确认客户端真的在运行（任务管理器里有 `ETSShell.exe`）；
- 用浏览器打开 `http://127.0.0.1:10086/json`，能看到 JSON 就说明端口通；
- 端口可能变了：看 `C:\Program Files (x86)\ETS\temp\Cache_ETSShell\DevToolsActivePort` 文件里第一行。

### 录音里没声音 / 一直 0 分？
按顺序检查：
1. 默认录音设备是不是 `CABLE Output`（`python -m ets_bot.run setup` 会设）；
2. `config.json` 里 `cable_render` / `cable_capture` 名字对不对；
3. 播放音频时，系统音量里 "CABLE Input" 的音量条有没有动；
4. 装完 VB-Cable **重启过**没有。

### 弹出「E卡升级 / 付费作业」？
那是平台的付费墙，本项目**无法绕过**，需要真实付费/家长代付。

### 抽到的句子不全 / 有中文混进去？
句子抽取是启发式的（按英文行过滤）。若页面结构特殊，改
`ets_bot/run.py` 里的 `_extract_js` 即可。

## 给开发者的提示

- 想支持**别的 CEF 客户端**：改 `config.json` 的 `ets_dir`/`ets_exe`，
  再改 `run.py` 里的页面选择器和题型判断。
- 想支持**别的题型**：在 `run.py` 里加一个 `loop_xxx()`，参考 `loop_sentence_allpage`。
- 本项目刻意把"平台相关逻辑"和"通用能力（CDP / 音频注入）"分开，
  通用部分在 `ets_bot/cdp.py` 和 `run.py` 的音频/客户端管理函数里，可单独复用。
