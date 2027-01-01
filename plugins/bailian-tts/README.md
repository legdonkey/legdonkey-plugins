<p align="center">
  <img src="assets/banner.svg" alt="bailian-tts — 阿里百炼 Qwen-Audio-4 与豆包 TTS 3.0 配音" width="100%">
</p>

# bailian-tts

> 一个跨 **Claude Code**、**Codex** 与 **Pi** 的插件（基于开放标准 [skill](https://agentskills.io)）：用阿里百炼 `qwen-audio-4-tts`（简称 Qwen-Audio-4，默认）或火山引擎豆包 `doubao-seed-tts-3.0` 把文案合成自然语音。
>
> ← 返回[仓库总览](../../README.md) ｜ 姊妹插件：[privatize-fork](../privatize-fork/)

同一份技能可安装到 Claude Code、Codex 与 Pi。所有合成命令跟随工作台保存的默认模型，支持百炼 Qwen-Audio-4 与火山引擎豆包 TTS 3.0。两个模型都接受自然语言指令和文本内标签，并各自支持声音复刻与独立收藏；音色、标签写法与复刻音色不跨模型通用。

## 解决什么问题

做视频、PPT、课件、演示或产品旁白时，常见问题不是“能不能合成语音”，而是每次都要重写 SDK 调用、查音色与模型绑定关系、处理参数报错，再拿音频时长对时间轴、手打字幕。

`bailian-tts` 把这些动作收进一个技能：

| 能力 | 说明 |
|------|------|
| **Qwen-Audio-4（默认）** | 百炼 `qwen-audio-4-tts`：内置 33 个系统音色（ID 以 `_v4` 结尾），所有系统音色和复刻音色都支持 24 种方言、7 种口音及其它语种（`--lang` / `@lang`），支持目标时长（`--duration` / `@duration`，>0 且 ≤60 秒，仅命令行与脚本可用）、正文 `<strong>词语</strong>` 重音（字幕自动去掉）和 30 个文本内标签；单段上限 20000 字符，价格 1.4 元/万字符（1 个汉字计 2 个字符，以官方账单为准）。 |
| **豆包 TTS 3.0** | 火山引擎 `doubao-seed-tts-3.0`：内置 69 个预置音色的官方快照，支持 82 个文本内英文方括号标签，可单独调节音高（`--pitch` 0.5～2.0）；不支持 `--lang` / `--duration` / `<strong>`（使用会在合成前报错，不计费）。单段上限 10000 字符，价格 1.5 元/万字符（1 个汉字计 2 个字符，新账号有 20,000 字符免费额度，以官方账单为准）。 |
| **自然语言指令与标签** | `--instruct "沉稳的中年女声，语速偏慢"` 原样传给模型（上限 100 字符，汉字计 2）；也支持 `--rate`（0.5～2.0）和 `--volume`（0～100，默认 50）。文本内标签与写法因模型而异，不可跨模型照搬，清单见 [qwen.md](skills/bailian-tts/references/qwen.md) 与 [doubao.md](skills/bailian-tts/references/doubao.md)。 |
| **先试听再生成** | `preview` 合成一句并播放；`gen` 生成正式 `wav`，统一规范化为 24kHz 单声道并打印时长。 |
| **脚本批量配音** | `script` 按脚本逐段生成，每段可切换音色、指令、语速（Qwen-Audio-4 另可用 `@lang`、`@duration` 和 `<strong>` 重音）。所有段落先校验再提交，输出分段 `wav`、拼接好的 `all.wav`、`subtitles.srt` 和 `manifest.json`，字幕自动去掉标签和重音标记。 |
| **配音工作台** | `ui` 在浏览器打开本地页面（只监听 `127.0.0.1`、校验一次性 token、不引用外部资源），顶栏四栏：**开始**介绍用法、检查运行环境并引导配置百炼 API Key；**选音色**左侧清单列出当前模型的系统音色与复刻音色，右侧试听台用同一句话现场试听（Qwen-Audio-4 多一个「方言与语种」下拉框），清单记录每条试听时长，可收藏、设为默认或删除百炼复刻音色；**声音复刻**提供「录音 → 质检 → 试听 → 完成」四步向导；**选中朗读**（仅 macOS）一键安装入口、写入 OpenLogi 鼠标按键（先备份再只改一处）或编译安装全局快捷键小助手「百炼朗读助手」，支持现场试读和查看日志。 |
| **模型切换与朗读字数** | 工作台顶部展开「默认模型」即可在 Qwen-Audio-4 与豆包 TTS 3.0 之间切换，配置保存在 `~/.config/bailian-tts/settings.json`，保存后同时用于试听及 `gen` / `script` / `preview` / `say`。每个模型可独立配置选中朗读字数上限（初始均为 1500 字，Qwen-Audio-4 可设 1～20000，豆包可设 1～10000；CLI 可用 `say --max N` 覆盖；UI 音色试听上限为 200 字）。 |
| **选中即朗读** | `say`（仅 macOS）：在任意 App 选中文字，按鼠标按键或快捷键即用当前默认模型和第 1 个收藏音色读出，再按一次停止。自动去掉代码块、Markdown 符号和 `<strong>` 标记，按上限截断后整段合成播放。`say --install` 生成 `~/.local/bin/bailian-say` 入口。 |
| **声音复刻** | `clone` 接收本地录音（m4a/mp3/wav 等）完成复刻。Qwen-Audio-4 录音 5～60 秒（推荐 10～20 秒），自动上传百炼免费临时存储（无需自备 OSS），创建免费，`voices --mine` 查询、`delete` 删除；豆包录音 10～60 秒（≤10 MB），支持后付费（自己起名，首次正式合成收 138 元并锁定）与预付费（已购音色 ID）。 |
| **收藏与防错配** | 两个模型的收藏互不影响，未指定 `-v` 时默认用第 1 个收藏。Qwen-Audio-4 收藏存在 `~/.config/bailian-tts/v4-favorites.txt`（空时默认 `longanhuan_v4`），可通过 `fav` 或工作台管理；豆包收藏存在 `~/.config/bailian-tts/doubao-favorites.json`（空时默认 `multi_female_tuanzi_v3_uranus_bigtts`），在工作台管理。音色与当前模型不匹配，或在豆包下使用 Qwen-Audio-4 专属参数时，合成前直接拦截报错。 |

## 从 2.x 升级

3.0.0 移除了 3.1 Flash / 3.1 Plus / 3.1 Next 和 ElevenLabs（Eleven v4 / v4 Turbo），只保留百炼 `qwen-audio-4-tts` 和豆包 `doubao-seed-tts-3.0`。

- 之前保存的旧默认模型会自动改用 Qwen-Audio-4，并在命令行和工作台提示；在工作台保存一次模型设置后提示消失。
- 旧音色和为旧模型复刻的音色不能再用于 3.0.0，请用原录音重新复刻。
- 本机的旧 Key、旧收藏文件和百炼账号里的旧音色不会被删除。
- 如果仍需要旧模型，请停留在 `2.18.2`。

## 安装

插件名 `bailian-tts@legdonkey`。完整安装方式（含桌面端图形界面、一键脚本 `install-plugins.sh`）见[根 README 的安装区](../../README.md#安装)。命令行速记：

```bash
# Claude Code
/plugin marketplace add legdonkey/legdonkey-plugins
/plugin install bailian-tts@legdonkey

# Codex
codex plugin marketplace add legdonkey/legdonkey-plugins --ref main
codex plugin add bailian-tts@legdonkey

# Pi（整个仓库作为 Pi 包安装）
pi install git:github.com/legdonkey/legdonkey-plugins
```

装完重启对应客户端（Pi 会话内可用 `/reload`）。触发名：**Claude Code** 用 `/bailian-tts`（插件命名空间下 `/bailian-tts:bailian-tts`）；**Codex** 用 `$bailian-tts`；**Pi** 用 `/skill:bailian-tts`。也可以直接说「帮我配一段音」，模型会自动调用。

## 运行环境

插件通过标准库启动器准备专用 Python 环境，安装插件本身不运行 pip。首次使用时由助手先征求同意（或在交互式终端确认），再创建 `~/.bailian-tts-venv` 并从阿里云 PyPI 镜像安装固定版本依赖（见 `scripts/requirements.txt`，必要时可对照官方 PyPI 校验）。环境保存在用户目录，插件升级不删除，不需要 sudo；可用 `BAILIAN_TTS_VENV` 指定其它用户目录（不要指向插件缓存内部）。

```bash
# skill_dir 是安装后的技能目录，包含 SKILL.md 和 scripts/
python3 "$skill_dir/scripts/run.py" --check
python3 "$skill_dir/scripts/run.py" --setup --yes  # 明确同意后初始化
python3 "$skill_dir/scripts/run.py" ui
```

启动器不常驻，仅打开工作台时启动本地 HTTP 服务，中键与快捷键朗读不依赖它。旧版中键入口需运行一次 `run.py say --install` 更新。

API Key 互不共用，均只在本机保存（权限 600），不要发进对话或写入项目文件：

- **百炼 Key（Qwen-Audio-4）**：依次读取环境变量 `DASHSCOPE_API_KEY` 和 `~/.dashscope_key`。需在百炼控制台华北2（北京）地域创建；首次使用时工作台「开始」页和 `run.py key --clipboard` 会引导从剪贴板校验、保存并清空剪贴板。
- **豆包语音 Key（豆包 TTS 3.0）**：依次读取环境变量 `DOUBAO_SPEECH_API_KEY` 和 `~/.config/bailian-tts/doubao.key`。在工作台顶部切到 `doubao-seed-tts-3.0` 后粘贴保存（不是百炼 Key，也不是火山方舟 Key）。

还需要本机有 `ffmpeg`；macOS 试听播放使用系统自带的 `afplay`。

## 用法

触发后，告诉模型文案、想要的语气和用途即可。典型流程：

0. 第一次使用先打开工作台「开始」页，按引导配置并保存 API Key；
1. 说「帮我选个音色」打开工作台「选音色」逐个试听，收藏并设为默认；Qwen-Audio-4 也可以用 `run.py voices --gender 女 --scene 旁白` 筛选、`fav add` 收藏；
2. 用 `preview` 试听 1～2 句确认效果；
3. 单段用 `gen`，多段旁白交给 `script` 生成 `all.wav` 和 `subtitles.srt`。未标注的文案会按当前模型能力自动设计指令、标签和语速，确认后再合成；说「照原样读」可跳过；
4. 说「帮我配置选中朗读」打开工作台「选中朗读」完成鼠标按键或快捷键配置；
5. 说「复刻我的声音」打开工作台「声音复刻」录音、质检并试听，已有录音文件可直接用 `clone`。

Qwen-Audio-4 脚本示例（每行一段，`@voice` / `@instruct` / `@rate` / `@lang` 对之后各段生效，留空重置；`@duration` 只管紧接着的一段；`<strong>` 标注重音并在字幕里去掉）：

```text
@voice longanhuan_v4
@instruct 亲切自然的女声，语速适中
@duration 4
新版本的启动时间，<strong>缩短了一半</strong>。
@lang zh-sc
[excited]走嘛，今天去吃火锅！
@lang
回到普通话，继续往下讲。
```

豆包脚本同样用 `@voice` / `@instruct` / `@rate`，但要去掉 `<strong>`、`@duration`、`@lang`，并改用豆包音色和标签清单。两模型完整对照见 [SKILL.md](skills/bailian-tts/SKILL.md)、[qwen.md](skills/bailian-tts/references/qwen.md) 与 [doubao.md](skills/bailian-tts/references/doubao.md)。

底层脚本 `skills/bailian-tts/scripts/tts.py` 从自身相邻的 `references/voices.json` 与 `references/doubao-voices.json` 读取音色数据，不依赖固定安装路径。

## 模型支持边界

- **音色与复刻绑定**：Qwen-Audio-4 系统音色以 `_v4` 结尾，复刻音色以 `qwen-audio-4-tts-` 开头；豆包只能使用语音合成 3.0 音色与豆包复刻音色。两边音色不能混用。
- **豆包复刻费用与激活闸门**：后付费音色提交和官方试听不收音色费，首次正式合成收取 138 元音色槽位费并锁定音色（7 天内未激活会被系统删除）；预付费音色需先在控制台购买槽位，最多训练 15 次。未激活的后付费音色在合成前会被拦截：工作台弹确认框，命令行必须显式传 `--activate`；`say` 不能用于未激活音色。
- **音色管理命令**：`voices` / `fav` 只管理 Qwen-Audio-4 音色，默认模型是豆包时需显式加 `--model qwen-audio-4-tts`，否则直接报错；`clone` 默认跟随工作台模型，也可用 `--model` 指定。豆包收藏在工作台管理，没有云端删除接口。
- **音高参数**：Qwen-Audio-4 设 `--pitch` 会连带改变语速，文档与技能默认不使用；豆包支持单独调 `--pitch`（0.5～2.0）。
- **费用与上限**：Qwen-Audio-4 单段上限 20000 字符（1.4 元/万字符），豆包单段上限 10000 字符（1.5 元/万字符），均按 1 个汉字计 2 个字符，以官方账单为准。

不在范围内：

- `qwen-audio-4-tts` 的音色与韵律分离（`speaker_timbre` / `speaker_prosody` / `speech_mode`）；
- 多人对话、参考录音、配乐与音效编排；
- 声音设计（按文字描述生成音色）与 SSML；
- 百炼与火山引擎上的其它语音合成模型。

## 安装验证

```bash
python3 -m unittest discover -s plugins/bailian-tts/skills/bailian-tts/scripts -p 'test_*.py'
# 以下验收会真实下载依赖，但不读取真实用户配置、不调用模型：
python3 plugins/bailian-tts/skills/bailian-tts/scripts/smoke_install.py --claude
python3 plugins/bailian-tts/skills/bailian-tts/scripts/smoke_install.py --codex
```

两种验收使用真实市场安装命令和临时 HOME / 宿主配置目录，覆盖安装、确认前不装依赖、初始化、直接调用 `tts.py`、复用环境、工作台启停以及 macOS 中键入口和升级回退；不验证真实 API 权限、额度或音频合成。

## 插件结构

```text
plugins/bailian-tts/
├── .claude-plugin/plugin.json      # CC 插件清单
├── .codex-plugin/plugin.json       # Codex 插件清单（skills 指向 ./skills/）
├── assets/                         # README 配图（src/ 为可编辑源，由根 assets/build-svg.sh 生成）
└── skills/bailian-tts/
    ├── SKILL.md                    # 入口（可自动调用）
    ├── agents/openai.yaml          # Codex 专属元数据
    ├── scripts/run.py              # 标准库启动器与环境初始化，不常驻
    ├── scripts/requirements.txt    # 固定 Python 依赖版本
    ├── scripts/tts.py              # 合成、试听、脚本批量配音、选中朗读、声音复刻、本机页面服务
    ├── scripts/doubao_api.py       # 豆包 TTS 3.0 合成、复刻与本地配置
    ├── scripts/hotkey_helper.swift # macOS 全局快捷键小助手源码
    ├── scripts/smoke_install.py    # 隔离用户目录的真实市场安装验收
    ├── assets/studio.html          # 配音工作台页面：开始 / 选音色 / 声音复刻 / 选中朗读
    └── references/
        ├── qwen.md                 # Qwen-Audio-4 的指令、30 个标签、方言、时长与重音写法
        ├── doubao.md               # 豆包 TTS 3.0 的指令、82 个标签与写法
        ├── workbench.md            # 工作台启动、模型切换与 Key 配置
        ├── clone.md                # Qwen-Audio-4 与豆包声音复刻说明
        ├── read-aloud.md           # macOS 选中朗读配置与行为说明
        ├── voices.json             # Qwen-Audio-4 音色及语种、方言、口音清单
        └── doubao-voices.json      # 豆包 TTS 3.0 预置音色官方快照
```
