# AI会议纪要 · 录音转译客户端

<p align="center">
  <img src="assets/logo.png" width="120" alt="AI会议纪要">
</p>

<p align="center">
  <b>录完一场会，自动得到会议记录、决议、需求与待办。</b><br>
  Windows 桌面客户端 · 离线语音识别 · 数据全部保存在本机
</p>

## 这是什么

一个可以在 Windows 上直接用的**会议录音 + 语音转译客户端**：

1. 开会前点「新建会议」，选择录**麦克风**、**系统声音**（线上会议里对方的声音）或者两者同时录；
2. 录音过程中可以看**实时字幕**，硬件不好也可以关掉；
3. 会议结束后自动**离线转写**（faster-whisper / Whisper，本地跑，不联网）；
4. 自动整理出**会议摘要、议题、会议决议、需求与约束、待办事项、风险与待确认**，并在左侧会议列表里长期保存；
5. 支持导出 Markdown / 纯文本 / HTML，待办可以勾选完成状态，可选接入大模型做「AI 精炼」。

> 全部音频与文本都只存在本机 `data/` 目录里，不会上传到任何服务器。

## 功能一览

| 模块 | 能力 |
| --- | --- |
| 录音 | 麦克风 / 系统声音回环（WASAPI Loopback）/ 两者混音；暂停继续；实时电平表；录音中途崩溃可自动恢复 |
| 转写 | faster-whisper CTranslate2 离线识别，模型 tiny/base/small/medium 可选，VAD 静音检测，简体中文 + 标点后处理，术语纠错表 |
| 实时字幕 | 录音时按片段滚动识别，只用于预览，不写入正式逐字稿 |
| 会议记录 | 会议列表、搜索（标题/摘要/逐字稿全文）、状态、时长、统计；每场会议独立目录，含音频、逐字稿、纪要 |
| 纪要 | 会议摘要、议题与讨论、发言分布、关键词 |
| 需求与决议 | 会议决议列表；需求/约束结构化提取（编号、类型、负责人、截止时间、优先级），相对时间自动换算成具体日期 |
| 待办 | 从「负责人 / 跟进 / 完成 / 截止」等表达中抽取任务，支持勾选完成并在本地持久化 |
| 导出 | Markdown（含需求表格与逐字稿）、纯文本、HTML（可直接打印/发邮件） |
| AI 精炼（可选） | 兼容 OpenAI 协议的接口（DeepSeek、通义、Kimi、Ollama…），把逐字稿交给大模型重写纪要；不配置则完全离线 |
| 桌面集成 | 单文件 exe + 带图标的桌面快捷方式、任务栏图标、深色/浅色主题 |

## 界面预览

| 会议列表与纪要 | 需求与决议 |
| --- | --- |
| ![会议纪要](docs/screenshots/main.png) | ![需求与决议](docs/screenshots/requirements.png) |

| 待办事项 | 新建会议 / 录音 |
| --- | --- |
| ![待办事项](docs/screenshots/actions.png) | ![新建会议](docs/screenshots/record.png) |

## 快速开始

### 方式一：使用打包好的客户端（推荐）

```powershell
# 1. 构建（首次约 3-8 分钟，会生成 dist\AI会议纪要\AI会议纪要.exe）
powershell -ExecutionPolicy Bypass -File build.ps1 -Shortcut

# 2. 之后直接双击桌面上的「AI会议纪要」即可启动
```

`build.ps1 -Shortcut` 会做三件事：

1. 用 PyInstaller 打出 `dist\AI会议纪要\` 目录（含 exe）；
2. 把 `dist\AI会议纪要\models`、`data` 链接到工程目录，复用已下载的模型与会议记录；
3. 在桌面创建快捷方式，图标使用 `assets/app.ico`（即需求中指定的那张图）。

### 方式二：源码运行

```powershell
git clone https://github.com/waitforwind1/AI_meeting.git
cd AI_meeting

python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt

# 下载语音模型（首次，约 461 MB，仅一次）
.venv\Scripts\python -m appmeeting.cli models
.venv\Scripts\python -c "from appmeeting.models import ModelDownloader; from appmeeting.config import Config; ModelDownloader(Config()).download('small', progress=lambda d,t,n: print(d,t,n))"

# 启动
.venv\Scripts\python main.py
```

也可以只创建桌面快捷方式（指向源码运行时使用 `pythonw.exe`）：

```powershell
powershell -ExecutionPolicy Bypass -File tools\create_shortcut.ps1 `
  -Target "C:\code\AI_meeting\.venv\Scripts\pythonw.exe" `
  -Icon "C:\code\AI_meeting\assets\app.ico" `
  -Name "AI会议纪要"
```

## 使用流程

1. **新建会议** — 填会议主题、参会人（可选，用于纠正人名）、选择音源；线上会议建议「系统声音」或「麦克风 + 系统声音」。
2. **录音** — 大计时器 + 电平表，可暂停/继续；实时字幕窗口滚动显示识别结果。
3. **结束并生成纪要** — 点击后自动：混音保存 → 离线转写（带进度条与取消）→ 生成摘要/决议/需求/待办。
4. **查看会议记录** — 左侧列表按时间倒序，显示状态、时长、决议/需求/待办数量与摘要；点击进入详情，四个标签页：会议纪要、需求与决议、待办事项、逐字稿。
5. **跟进与导出** — 在待办页勾选完成状态；右上角「复制 / 导出 / ⋯（重新转写、AI 精炼、重命名、删除）」。
6. **会后搜索** — 顶部搜索框支持标题、摘要、关键词与逐字稿全文。

## 已实现的需求与设计细节

> 这一节对应「我需要实现的需求和细节」清单，逐条说明实现方式与位置。

### 功能需求

| 编号 | 需求 | 实现 |
| --- | --- | --- |
| FR-1 | 开会能录音 | `appmeeting/audio.py` `Recorder`：PortAudio 麦克风（16 kHz）+ WASAPI 回环（48 kHz）双轨采集，边录边写 WAV，每 2 秒刷新 RIFF 头，进程被杀也能修复 |
| FR-2 | 线上会议要能录到对方声音 | `list_loopback_devices()` 枚举扬声器回环设备，支持「麦克风 + 系统声音」混音（`mix_to_16k`） |
| FR-3 | 录音转文字，离线可用 | `appmeeting/asr.py` `ASREngine`：faster-whisper（CTranslate2 int8，CPU 多线程），VAD 静音检测，beam 1-8 可调 |
| FR-4 | 会后能列出本次会议记录 | `appmeeting/store.py` `Store`：每场会议一个目录，`meta.json` + `transcript.json` + `minutes.json` + `audio.wav`；列表按时间倒序并支持全文搜索 |
| FR-5 | 要列出会议定下的**需求与细节** | `appmeeting/minutes.py`：决议句识别、需求/约束结构化提取（编号 R1..、类型、负责人、截止时间、优先级），`Store.save_minutes` 回写会议元信息 |
| FR-6 | 待办与负责人 | 行动句识别 + 负责人/截止时间抽取，`due_date` 自动把「下周三 / 本月底 / 12月25日」换算为 ISO 日期 |
| FR-7 | 会议纪要可读 | 摘要（TF-IDF + 线索词 + MMR 去重）、议题分块、关键词、发言分布条形图 |
| FR-8 | 可以导出成正式文档 | Markdown / TXT / HTML 三种导出，Markdown 含需求表格与逐字稿 |
| FR-9 | 纪要质量可再提升 | 可选「AI 精炼」：把逐字稿交给任意 OpenAI 兼容接口，回写结构化 JSON 并合并本地结果 |
| FR-10 | 桌面快捷方式 + 指定图标 | `build.ps1 -Shortcut` / `tools/create_shortcut.ps1`，图标取自需求中提供的那张图（`tools/make_icon.py` 裁切生成多尺寸 ico） |
| FR-11 | 人名识别更准 | 新建会议可填参会人，作为 Whisper `hotwords` 提示，并对识别结果做模糊匹配（李纳 → 李娜） |
| FR-12 | 术语纠错 | 设置里的「术语纠错」表（`错词=正确词`），默认包含 代办=待办、介面=界面、转易=转写 等 |

### 非功能需求与细节

- **隐私**：无任何网络上传；只有主动下载模型或启用 AI 精炼时才会联网（`README` 与设置界面均有说明）。
- **数据位置**：默认 `data/`（便携），不可写时回落到 `%LOCALAPPDATA%\AI-Meeting`。
- **崩溃安全**：录音期间持续刷新 WAV 头；启动时 `Store.recover()` 自动修复并混音上次未完成的录音，状态标记为「已中断」，可一键重新转写。
- **删除安全**：删除会议只移动到 `data/trash/`，不会立刻销毁音频。
- **进度与取消**：转写、模型下载、AI 精炼都有进度窗口与取消按钮。
- **性能**：i5-1135G7（4 核）实测 base 模型 RTF≈0.1、small≈0.2（即 1 小时会议约 6-12 分钟转完）；实时字幕每 1-2 秒一个片段，仅预览用。
- **界面**：Tkinter + 自绘圆角控件，深色/浅色主题，字体自动选择「Microsoft YaHei UI」；按 DPI 缩放（100%/125%/150% 均按比例调整间距与控件尺寸，高分屏不模糊、不挤压）。
- **可维护性**：核心逻辑（audio/asr/minutes/store）与 UI 完全解耦，可无 GUI 使用（`appmeeting/cli.py`）。

## 目录结构

```
AI_meeting/
├─ main.py                   # GUI 入口（DPI、日志、单实例提示）
├─ appmeeting/
│  ├─ config.py              # 配置、路径、系统代理探测
│  ├─ audio.py               # 设备枚举、双轨录音、WAV 写入/修复、混音
│  ├─ asr.py                 # faster-whisper 封装、分片实时识别
│  ├─ minutes.py             # 本地纪要分析 + 大模型精炼 + 导出渲染
│  ├─ textutil.py            # 简繁转换、标点规整、分词、人名/日期抽取
│  ├─ store.py               # 会议存储、搜索、导出、崩溃恢复
│  ├─ models.py              # 模型清单与断点续传下载（hf-mirror 优先）
│  ├─ cli.py                 # 命令行：transcribe / models
│  └─ ui/                    # 主题、控件、主窗口、录音窗、设置、模型、详情页
├─ tools/
│  ├─ make_icon.py           # 从原图生成 app.ico / logo png
│  ├─ create_shortcut.ps1    # 创建带图标的桌面快捷方式
│  ├─ capture.ps1            # 窗口截图（验证界面用）
│  ├─ seed_demo.py           # 生成演示数据
│  ├─ smoke_minutes.py       # 只用已有逐字稿验证纪要算法
│  ├─ test_record.py         # 录音链路自测（回环/麦克风/混音）
│  └─ test_flow.py           # GUI 全流程测试（录音→转写→纪要）
├─ tests/                    # 28 个单元测试
├─ build.ps1                 # PyInstaller 打包 + 数据目录链接 + 快捷方式
└─ assets/                   # 图标、logo、自检音频
```

## 数据与配置

```
data/
├─ settings.json            # 全部设置
├─ logs/                    # 运行日志（排错用）
├─ trash/                   # 删除的会议
└─ meetings/<id>/
   ├─ meta.json             # 标题/时间/时长/状态/模型/统计
   ├─ audio.wav             # 16 kHz 单声道混音（播放与转写用）
   ├─ transcript.json       # 逐字稿（时间戳 + 文本）
   └─ minutes.json          # 摘要/议题/决议/需求/待办/风险
```

`settings.json` 关键字段：

| 字段 | 说明 |
| --- | --- |
| `model_size` | tiny / base / small / medium |
| `language` | `zh` 或 `auto` |
| `initial_prompt` | 引导模型输出简体中文与标点的提示词 |
| `glossary` | 术语纠错，`错词=正确词`，逗号分隔 |
| `beam_size` | 1-8，越大越准越慢（推荐 3-5） |
| `audio_source` | `mic` / `system` / `both` |
| `mic_device` / `loopback_device` | 输入设备编号 / 回环设备名 |
| `live_preview` | 录音时是否实时字幕 |
| `keep_sources` | 是否保留麦克风与系统声音原始音轨 |
| `llm_enabled` / `llm_base_url` / `llm_api_key` / `llm_model` / `llm_auto` | AI 精炼配置 |
| `data_dir` / `model_dir` | 数据与模型目录 |

## 命令行

```powershell
# 转写一个音频文件并输出 Markdown 纪要
.venv\Scripts\python -m appmeeting.cli transcribe meeting.wav -o minutes.md --model small

# 查看模型下载状态
.venv\Scripts\python -m appmeeting.cli models

# 录音链路自测（会播放 6 秒测试音频并回环录制）
.venv\Scripts\python tools\test_record.py both 6
```

## 测试

```powershell
# 单元测试（28 个用例，秒级完成）
.venv\Scripts\python -m unittest discover -s tests -v

# 自检：本机跑通「解码 → 模型 → 转写 → 纪要 → 落盘」全链路
.venv\Scripts\python main.py --selftest
# 打包后的客户端同样可以自检（结果写入 data/selftest/result.json 与日志）
dist\AI会议纪要\AI会议纪要.exe --selftest

# 端到端录音链路（会播放 8 秒测试音频并用系统声音回环录制，再转写）
.venv\Scripts\python tools\test_flow.py 8
```

覆盖范围：简繁转换与标点规整、相对日期换算、负责人/截止时间抽取、纪要分析（决议/需求过滤/待办/发言分布）、LLM JSON 归一化、WAV 读写与断头修复、会议存储与搜索、导出、崩溃恢复、文件名清洗，以及真实录音 → 转写 → 纪要的 GUI 流程。

## 打包与发布

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1 -Clean -Shortcut
```

模型**不打进 exe**，首次使用在「设置 → 语音识别模型」或首次新建会议时下载；下载器优先走 `hf-mirror.com`（国内直连，实测 3-4 MB/s），失败才回落到 `huggingface.co`（自动探测系统代理），支持断点续传。

## 常见问题

- **下载模型很慢 / 失败**：默认走 hf-mirror；若仍失败，请在设置里改用 tiny/base，或手动把模型目录放到 `models/<size>/`（需要 `config.json`、`model.bin`、`tokenizer.json`、`vocabulary.txt`）。
- **录不到会议室/对方声音**：Windows 只能通过扬声器回环采集系统声音，请选择「系统声音」或「麦克风 + 系统声音」，并确认有可用扬声器设备。
- **麦克风打不开**：Windows 设置 → 隐私和安全性 → 麦克风，允许桌面应用访问；或换一个输入设备。
- **人名识别不准**：在「新建会议」里填写参会人（逗号分隔），既作为解码提示，也会对结果做纠错。
- **想更准/更快**：small 是默认平衡点；追求准确率可用 medium（会后批量跑），追求速度可用 base。
- **高分屏字体变大/界面拥挤**：程序会按系统 DPI 自动缩放控件尺寸；若仍不合适，可在系统「显示设置」调整缩放后再启动。
- **转到一半没结果**：转写支持取消，取消后会议标记为「已中断」，音频仍在，可随时「重新转写」。

## 路线图

- 说话人分离（声纹聚类，离线）
- 会议模板与自定义字段（如「问题 / 决策 / 责任人」）
- 日历集成（钉钉 / 腾讯会议）自动创建会议记录
- 批量导入历史音频

## 许可

MIT License，详见 [LICENSE](LICENSE)。图标素材来源于需求方提供图片。