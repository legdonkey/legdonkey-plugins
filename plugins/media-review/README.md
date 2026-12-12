# media-review：用 Gemini 或 GPT-6.3 Astra 审查音视频

在 Claude Code、Codex 或 Pi 里直接问：“用 Astra 看一下 `out/final.mp4`，从哪句话开始旁白比画面快？”也可以让它听录音、找背景声，或检查视频字幕和转场。

| 输入 | 默认服务 | 如何选择 |
|---|---|---|
| 本地 MP4 | 跟随设置，初始为 Gemini | 超过 100 MB 先本地压缩，不改投其他服务 |
| 其他支持的本地视频 | 跟随设置 | 选 OpenAI 时先转成 MP4 |
| 公开 YouTube、指定采样或片段 | Gemini | 默认是 OpenAI 时需先确认切换 |
| WAV、MP3、M4A、OGG 录音 | 跟随设置 | 超过 100 MB 先本地压缩，无需转写 |
| WebM | 默认按视频处理 | 纯音频 WebM 要加 `--type audio`，跟随默认模型 |

## 设置默认模型和 API Key

需要 Node.js 20 或更高版本，无需安装 npm 依赖。对助手说“打开 media-review 设置”，或在仓库根目录执行：

```bash
node plugins/media-review/skills/media-review/scripts/settings.mjs
```

在本机浏览器中选择 Gemini 4 Carbon、[Gemini 4 Neon](https://ai.google.dev/gemini-api/docs/models/gemini-4-neon) 或 GPT-6.3 Astra，填入要用的 API Key，点「保存设置」。两个 Key 可以一起保存，也可以只填一个。留空保留已有值；点「移除」再保存才会删除本页保存的 Key。保存仅做本地检查，不验证账户和余额。下次调用立即生效，不必重启插件。

- **Google**：Carbon 和 Neon 都支持音频、视频、YouTube 与 agentic 模式，共用同一把 Gemini Key 和项目额度。`--model` 优先于 `GEMINI_VIDEO_MODEL`，其次是设置页记录的 Gemini 模型，未指定时用 `gemini-4-carbon`。切换到 Astra 不会清除上次选择的 Gemini 模型。[创建 Gemini API Key](https://aistudio.google.com/apikey)。优先用 `GEMINI_API_KEY`，其次用页面保存的 Key，最后兼容 `~/.config/gemini/api-key.env`（或 `GEMINI_API_KEY_FILE` 指向的文件）。移除页面保存的 Key 后，原配置仍可生效。
- **OpenAI**：[创建 OpenAI API Key](https://platform.openai.com/api-keys)。优先用 `OPENAI_API_KEY`，其次用页面保存的 Key。不使用 ChatGPT 或 Codex 登录凭据。

设置页只监听 `127.0.0.1`。加 `--no-open` 可只打印地址，按 Ctrl+C 停止服务，空闲 30 分钟也会自动停止。设置和 Key 以明文存放在 `~/.config/media-review/settings.json`（Unix 权限 `600`），不要分享这个文件。页面只显示已存 Key 的来源和掩码；环境变量生效时不能在页面中覆盖它。页面保存的 Key 仅用于官方地址。如果设置了 `OPENAI_BASE_URL` 或 `GEMINI_API_BASE` 指向其他服务，请清除对应的地址覆盖，或通过环境变量明确提供该服务的 Key。

## 上传和用量保护

- 本地音视频先用 `ffprobe` 检测，转码需要带 libx264 和 AAC 编码器的 `ffmpeg`。无法检测或转码时停止，不会改投另一家。YouTube 直接传链接，不做本地预检。
- 本地文件超过 10 分钟暂停，显示时长、大小和服务。确认费用风险后才用 `--allow-long`，或先在本机剪出要审查的片段。
- 超过 100 MB 时自动压缩。视频用 H.264、CRF 23，按比例缩至最高 1080p、30 fps，不放大小画面；音频用 AAC 128 kbps。保留原件，结束后删除转码副本。需要检查小字、闪帧时，优先截取原画质短片。
- 转码后仍超目标或比原件大，默认停止。明确同意发送较大文件时才加 `--allow-large`，可能直接上传原件，服务硬限仍有效。
- 不因文件过大、缺 Key 或请求失败自动换服务。需要切换时先确认，再用 `--provider gemini` 或 `--provider openai` 指定本次服务。

压缩能减少上传量，**不保证按比例降低费用**。

音视频分析按 key 所属的 API 项目计费，不包含在聊天订阅里。`--json` 可查看服务返回的 `usage`。视频越长、检查越细，通常用量越高；Astra 重看同一片段也会计入用量。

## 直接运行

在仓库根目录执行：

```bash
review=plugins/media-review/skills/media-review/scripts/review-media.mjs

# 临时使用 Neon，不改变默认模型
node "$review" out/final.mp4 --model gemini-4-neon --question '检查画面和旁白是否一致。'

# Astra 自主查看视频片段，结合声音判断
node "$review" out/final.mp4 --provider openai --question '指出旁白和操作不同步的地方，给出时间戳和依据。'

# 独立音频跟随设置，也可以用 --provider gemini 或 --provider openai 指定
node "$review" meeting.m4a --question '哪几次出现了打断说话的背景声？标出时间和声音特征。' --json

# Gemini 高帧率复查
node "$review" out/final.mp4 --start 12 --end 20 --fps 10 --question '列出闪帧和生硬的转场。'

# Gemini 直接接收公开链接
node "$review" 'https://www.youtube.com/watch?v=...' --question '概括内容，列出关键时间点。'
```

长问题可改用 `--question-file <路径>`。全部选项见 `node "$review" --help`，按审查目的选参数见 [SKILL.md](skills/media-review/SKILL.md)。

## 数据流和限制

本地文件会将原件或转码副本完整上传给所选服务，包括指定分析片段时。只处理允许外发的内容。两个接口均设置 `store: false`，这不等于删除上传文件。脚本拿到文件 ID 后默认在结束时尝试删除；`--keep-file` 会保留文件。删除失败时按提示检查远端文件。Gemini 文件有效期 48 小时，OpenAI 上传时设置 24 小时过期。

- **Gemini**：Files API 上传后调用 Interactions API。本地视频和[独立音频](https://ai.google.dev/gemini-api/docs/audio)上传上限均为 2 GiB。公开 YouTube 链接直接传给 Gemini，不下载、不上传。默认每秒采样 1 帧，容易漏掉短暂变化。
- **OpenAI**：Files API 上传后调用 Responses API。[视频理解](https://developers.openai.com/api/docs/guides/tools-video-understanding)使用服务端 `video_read`，上传时使用 MP4，上传上限 512 MB。模型按需查看，不保证逐帧覆盖。[音频理解](https://developers.openai.com/api/docs/guides/audio-understanding)使用 `input_audio`，单个文件最多 100 MiB、20 分钟，请求内解码后音频最多 64 MiB。时长和解码大小由服务端检查。

## 从 gemini-video 迁移

新插件和技能都叫 `media-review`，旧名不是别名。原 Gemini key、`GEMINI_VIDEO_MODEL` 和视频选项仍可用。直接调用脚本的自动化任务请换成上面的新路径。

- **Claude Code / Codex**：卸载 `gemini-video@legdonkey`，刷新市场，按[安装说明](../../README.md#安装)安装 `media-review@legdonkey`。分别用 `/media-review:media-review` 和 `$media-review` 调用。
- **Pi 整仓安装**：更新包并 `/reload`，改用 `/skill:media-review`。如果设置了技能过滤器，也要更新旧名。
- **Pi 单独引用本地插件目录**：在仓库根目录运行下面的命令，再 `/reload`。如果 `pi list` 中旧路径不同，按实际安装来源移除。

```bash
pi remove "$PWD/plugins/gemini-video"
pi install "$PWD/plugins/media-review"
```

## 离线测试

```bash
node --test plugins/media-review/skills/media-review/scripts/*.test.mjs
```

测试使用本地模拟服务，不消耗 API 额度。
