# legdonkey-plugins — Claude Code、Codex 与 Pi 插件集市

<p align="center">
  <a href="https://github.com/legdonkey/legdonkey-plugins/releases"><img src="https://img.shields.io/github/v/release/legdonkey/legdonkey-plugins?sort=semver&label=release&color=2563eb" alt="release"></a>
  <img src="https://img.shields.io/badge/Claude%20Code-plugin-7C3AED" alt="Claude Code plugin">
  <img src="https://img.shields.io/badge/Codex-ready-10A37F" alt="Codex ready">
  <a href="https://agentskills.io"><img src="https://img.shields.io/badge/Agent%20Skills-Compatible-1F6FEB" alt="Agent Skills Compatible"></a>
</p>

> 四个跨 **Claude Code**、**Codex** 与 **Pi** 的插件，外加一个只支持 Claude Code 的 mod（auto-effort）：CC 与 Codex 走同一个 `legdonkey` 市场、按需各装各的，Pi 把整个仓库作为一个包安装。底层是开放标准 [skill](https://agentskills.io)。bailian-tts、explainer-video 与 media-review 会被模型自动调用；privatize-fork 有副作用，只在手动点名时运行。

## 插件

### [privatize-fork](plugins/privatize-fork/) — 开源 fork 一次性私有化

<p align="center">
  <a href="plugins/privatize-fork/"><img src="plugins/privatize-fork/assets/banner.svg" alt="privatize-fork" width="100%"></a>
</p>

把 clone 下来的开源项目 fork 私有化：upstream 只读跟踪 + 禁推、`private/` 隔离与维护规范、文档增量翻译、写 `CLAUDE.md`/`AGENTS.md` 指针——让私有 fork 能长期跟踪上游、又把定制干净隔离。**→ [详细说明](plugins/privatize-fork/README.md)**

### [bailian-tts](plugins/bailian-tts/) — 阿里百炼 Qwen-Audio 配音

<p align="center">
  <a href="plugins/bailian-tts/"><img src="plugins/bailian-tts/assets/banner.svg" alt="bailian-tts" width="100%"></a>
</p>

用阿里百炼 `qwen-audio-4-tts` 与 `qwen-audio-3.1-tts-flash` / `plus` 等模型把文案合成自然语音：自然语言指令和文本内 `[excited]`、`[laughing]` 等标签控制语气，`qwen-audio-4-tts` 还支持方言、目标时长与重音控制；能先试听再生成，按脚本批量输出分段 `wav`、拼接音轨和 SRT 字幕，也能复刻自己的声音。**→ [详细说明](plugins/bailian-tts/README.md)**

### [explainer-video](plugins/explainer-video/) — 中文讲解视频

把一个话题做成 1080p 讲解片：bailian-tts 配音、Whisper 对时、写分镜，子代理并行用 HyperFrames（HTML+GSAP）搭场景，本地 MusicGen 生成 BGM，闪避混音、响度标准化后渲染质检。**依赖 bailian-tts**。**→ [详细说明](plugins/explainer-video/README.md)**

### [media-review](plugins/media-review/) — 用 Gemini 或 GPT-6.3 Astra 审查音视频

在[本机设置页](plugins/media-review/README.md#设置默认模型和-api-key)选择 Gemini 或 GPT-6.3 Astra，分别管理 API Key。本地音视频优先用选定模型，大文件先在本机压缩，切换服务前需确认。原 `gemini-video` 用户请看[迁移说明](plugins/media-review/README.md#从-gemini-video-迁移)。

### [auto-effort](plugins/auto-effort/) — Claude Code 逐轮自动选 effort（仅 CC）

Claude Code 函数钩子 mod：每条用户消息由 Haiku 5.5（可选 OpenRouter System One）按官方指南选最低够用的 effort，逐轮切换 `claude-opus-5-5`、`claude-sonnet-5-5`、`claude-fable-5-2` 的档位，用逐消息 effort 保留提示缓存，支持 `--resume` 恢复。用 `/auto-effort` 查看状态、调整上下限或换判档器。**→ [详细说明](plugins/auto-effort/README.md)**

## 安装

前四个插件在同一个市场，CC 与 Codex 都能装，命令行与桌面端图形界面都行。装完重启对应客户端即可。

> **想一键装两边？** 跑 `./install-plugins.sh`，它用各自 CLI 把全部插件装进 Claude Code 与 Codex 的本地共享插件层；同一台机器上的 Codex CLI 与 Desktop 共用这类 marketplace、安装缓存和启用状态。OpenAI 公共目录则按 CLI/Desktop 各自的投影管理。需本机有 `claude` / `codex` CLI。

### ① Claude Code —— 插件市场

**命令行**

```
/plugin marketplace add legdonkey/legdonkey-plugins
/plugin install privatize-fork@legdonkey
/plugin install bailian-tts@legdonkey      # 按需，可只装一个
/plugin install explainer-video@legdonkey  # 需同时装 bailian-tts
/plugin install media-review@legdonkey
/plugin install auto-effort@legdonkey      # 仅 CC，装完重启后用 /auto-effort status 确认
```

之后用 `/plugin marketplace update` 拉取更新。

**桌面端图形界面**：打开插件设置里的「Add marketplace」对话框，在 URL 填 `legdonkey/legdonkey-plugins`，点 **Sync** 添加市场；再到插件列表按需安装。

![Claude Code 添加插件市场](assets/install-claude-gui.png)

> 插件方式的 skill 触发名带命名空间：`/privatize-fork:privatize-fork`、`/bailian-tts:bailian-tts`、`/explainer-video:explainer-video`、`/media-review:media-review`。

### ② Codex —— 插件市场

**命令行**

```bash
codex plugin marketplace add legdonkey/legdonkey-plugins --ref main
codex plugin add privatize-fork@legdonkey
codex plugin add bailian-tts@legdonkey      # 按需，可只装一个
codex plugin add explainer-video@legdonkey  # 需同时装 bailian-tts
codex plugin add media-review@legdonkey
```

**桌面端图形界面**：设置 →「添加插件市场」，来源填 `legdonkey/legdonkey-plugins`、Git 引用 `main`（稀疏路径留空），点「添加市场」；再到插件列表按需安装。

![Codex 添加插件市场](assets/install-codex-gui.png)

> 插件分别在 `plugins/<插件名>` 子目录（标准布局），任意 Codex 版本都能装。

### ③ Pi —— Pi 包

```bash
pi install git:github.com/legdonkey/legdonkey-plugins
```

仓库根的 `package.json` 用 `pi.skills` 向 Pi 暴露全部四个技能，一次安装就都有了。触发名 `/skill:privatize-fork`、`/skill:bailian-tts`、`/skill:explainer-video`、`/skill:media-review`，用 `pi update` 更新。

> **自动调用开关**：privatize-fork 在 CC 与 Pi 靠 frontmatter `disable-model-invocation: true`、在 Codex 靠 `agents/openai.yaml` 的 `allow_implicit_invocation: false` 禁止自动调用；另外三个不设，模型按描述自动调用。

### 本地开发安装（从 clone 下来的目录装）

改插件时直接装本地目录，不用推送到 GitHub 就能在三个端试用。下面的 `<仓库路径>` 用绝对路径，例如 `~/Projects/legdonkey-plugins`。

> 本地目录和 GitHub 上的市场同名（都叫 `legdonkey`），**同一个端只能留一个**：已经从 GitHub 装过的，先移除市场再换成本地目录，反之亦然。

**Claude Code**

```bash
claude plugin marketplace add <仓库路径>
claude plugin install privatize-fork@legdonkey
claude plugin install bailian-tts@legdonkey
claude plugin install explainer-video@legdonkey
claude plugin install media-review@legdonkey
claude plugin install auto-effort@legdonkey
```

本地目录市场直接读源码目录（`claude plugin list` 里的 `Read from` 是仓库下的 `plugins/<插件名>`），改完重启 Claude Code 即生效。只想临时试某个插件、不写进配置：`claude --plugin-dir <仓库路径>/plugins/privatize-fork`，仅对本次会话有效。

**Codex**

```bash
codex plugin marketplace add <仓库路径>
codex plugin add privatize-fork@legdonkey
codex plugin add bailian-tts@legdonkey
codex plugin add explainer-video@legdonkey
codex plugin add media-review@legdonkey
```

Codex 安装时会把插件复制到 `~/.codex/plugins/cache/legdonkey/<插件名>/<版本>/`，**改了源码不会自动同步**：用 `codex plugin remove <插件名>@legdonkey` 再 `codex plugin add` 重装，或升版本号后重装。用完换回 GitHub 市场：`codex plugin marketplace remove legdonkey`。

**Pi**

```bash
pi install <仓库路径>
```

Pi 直接引用这个目录（`pi list` 显示本地路径），改完在会话里 `/reload` 即生效；`pi remove <仓库路径>` 卸载。不想写进配置、只试一次：`pi --skill <仓库路径>/plugins/privatize-fork/skills/privatize-fork`。

## 仓库结构

```text
package.json                                   # Pi 包入口（pi.skills 列出四个插件的技能）
.claude-plugin/marketplace.json                # CC 市场清单（含仅 CC 的 auto-effort）
.agents/plugins/marketplace.json               # Codex 市场清单（列出 4 个插件）
plugins/
├── privatize-fork/                            # 插件①：开源 fork 私有化
│   ├── .claude-plugin/plugin.json             #   CC 插件清单
│   ├── .codex-plugin/plugin.json              #   Codex 插件清单（skills 指向 ./skills/）
│   ├── assets/                                #   该插件 README 配图（banner / features）
│   ├── README.md                              #   插件详细说明
│   └── skills/privatize-fork/                 #   技能本体（SKILL.md + scripts + references）
├── bailian-tts/                               # 插件②：阿里百炼 Qwen-Audio 配音
│   ├── .claude-plugin/plugin.json             #   CC 插件清单
│   ├── .codex-plugin/plugin.json              #   Codex 插件清单
│   ├── assets/                                #   该插件 README 配图（banner）
│   ├── README.md                              #   插件详细说明
│   └── skills/bailian-tts/                    #   技能本体（SKILL.md + scripts + references）
├── explainer-video/                           # 插件③：中文讲解视频（依赖 bailian-tts）
│   ├── .claude-plugin/plugin.json             #   CC 插件清单
│   ├── .codex-plugin/plugin.json              #   Codex 插件清单
│   ├── README.md                              #   插件详细说明
│   └── skills/explainer-video/                #   技能本体（SKILL.md + scripts + references + assets）
├── media-review/                              # 插件④：Gemini / Astra 音视频审查
└── auto-effort/                               # 仅 CC 的函数钩子 mod（无技能、无 Codex/Pi 清单）
    ├── .claude-plugin/plugin.json             #   CC 插件清单（含 userConfig）
    ├── hooks/                                 #   hooks.json 用 modules 加载 register.ts
    ├── bench/ scripts/ tests/                 #   判档测评、检查与端到端脚本、模拟测试
    └── README.md                              #   插件详细说明
install-plugins.sh                             # 一键把全部插件装进 CC + Codex
assets/                                        # 共享配图：安装截图 + build-svg.sh（生成各插件 SVG）
README.md                                      # 本文件（仓库总览 / 导航）
```
