---
name: bailian-tts
description: 把中文(及方言、多语种)文案合成自然语音,模型跟随工作台默认设置(百炼 qwen-audio-4-tts / qwen-audio-3.1-tts-flash / qwen-audio-3.1-tts-plus / qwen-audio-3.1-tts-next,ElevenLabs Eleven v4 / v4 Turbo,或火山引擎豆包 Doubao-Seed-TTS-3.0),不要自行切换模型;支持试听音色、单段生成 wav、按脚本批量生成并输出字幕(SRT)与拼接音轨,以及用自己的录音复刻音色(百炼 Qwen-Audio-4 / 3.1 Flash / 3.1 Plus、豆包各自独立复刻)。百炼这三个模型还可用自然语言指令控制语气/情感/语速/角色,并在文本里嵌入 [excited]、[laughing] 等情感与拟声标签;qwen-audio-4-tts 另可指定方言、目标时长和重音。当用户想用阿里/百炼/Qwen-Audio/DashScope/ElevenLabs/火山引擎/豆包语音做语音合成、TTS、配音、旁白、朗读、文字转语音,给视频/PPT/课件加配音,要带情感或方言的配音,按文案内容设计语气、标签和语速,试听音色,把多段文案批量转成 wav 并对齐字幕,或复刻自己的声音时,使用本技能。不要每次现写 SDK 代码。
---

# 语音合成工作台（百炼 Qwen-Audio-4 / 3.1 Flash / 3.1 Plus / 3.1 Next、Eleven v4、豆包 TTS-3.0）

把文案合成成接近真人的语音。核心是 `scripts/tts.py`,封装了「读 key → 调 Qwen-Audio-TTS(带指令)→ 规范化为 24kHz 单声道 wav → 量时长」,以及复刻音色的创建、查询、删除。

## 运行环境(一次性)

- **统一入口** `scripts/run.py` 仅依赖 Python 标准库。首次运行需确认创建或修复 `~/.bailian-tts-venv`，从阿里云 PyPI 镜像安装 `scripts/requirements.txt` 中固定版本的 `dashscope` 和 `websocket-client`；后续复用，不向系统 Python 安装、不需要 sudo。`BAILIAN_TTS_VENV` 可指定其他用户目录，不能放进插件目录。启动器不是常驻服务。
- **API key**:北京地域的百炼 key,脚本按「环境变量 `DASHSCOPE_API_KEY` → 文件 `~/.dashscope_key`(权限 600)」读取。只用 `key` 子命令或工作台页面保存;**不要自己读剪贴板、`cat` key 文件,不要把 key 打印到对话或写进其它文件**。
- **音频工具**:`ffmpeg`、`afplay`(macOS 试听播放)。

运行前先把 `skill_dir` 解析为当前 `SKILL.md` 所在目录。调用统一写法:
```bash
python3 "$skill_dir/scripts/run.py" <子命令> ...
```

## 开工前自查与首次引导

每次被调用先跑 `python3 "$skill_dir/scripts/run.py" --check`（本地检查，不安装、不联网）。如果 `ready: false`，先说明会在用户目录下载并安装依赖，征得同意后执行 `python3 "$skill_dir/scripts/run.py" --setup --yes`；初始化失败时转述原因，不继续启动。非交互模式不会读取朗读正文作为确认输入，也不会擅自安装；交互式终端可直接运行启动器并回答确认提示。随后运行 `... run.py status`（本地检查，不联网）。最后一行是 `onboarding: 需要` 时，先按当前默认模型配置 Key，再做用户要的事：默认 Eleven v4 / Turbo 时打开 `ui`，在顶部模型设置中保存 ElevenLabs Key（见下文）；默认 Doubao-Seed-TTS-3.0 时同样打开 `ui`，在顶部模型设置中保存豆包语音 Key（见下文）；默认 Qwen-Audio-4 / 3.1 Flash / 3.1 Plus / 3.1 Next 时按以下百炼引导执行，不为 Eleven 或豆包配置百炼 Key:

1. 后台运行 `ui`(运行方式见下文 **ui**),它会在用户默认浏览器打开工作台的「开始」页:说明插件能做什么、创建 API Key 的三步,以及「从剪贴板读取并保存」按钮。
2. 运行 `... run.py key --console`,在用户默认浏览器打开百炼控制台的 API Key 页(不依赖任何浏览器自动化工具),然后把操作交给用户:「请在刚打开的页面登录阿里云,确认右上角地域是华北2(北京),点『创建 API Key』(选项保持默认),再点 Key 旁的复制图标;复制好了回来告诉我。」不要替用户登录、填写或点击创建。
3. 用户说复制好了,运行 `... run.py key --clipboard`:读剪贴板 → 向百炼校验 → 写入 `~/.dashscope_key`(权限 600)→ 清空剪贴板,只打印掩码。失败时把报错原样转述(多半是没复制完整或地域不对),请用户重新复制后再跑。用户也可以直接在「开始」页点按钮或手动粘贴保存,效果相同。
4. 成功后「开始」页会自动显示新 key 的掩码。用户想先试听或复刻时,让他在同一个工作台里点顶栏的「选音色」「声音复刻」;否则继续原任务。

运行环境需要修复时，先确认后重跑 `run.py --setup --yes`；不手动向系统 Python 安装 pip 包。`ffmpeg` 是独立的系统工具，启动器只检查、不自动通过包管理器安装，缺失时需按系统说明安装。

## 模型与音色

百炼模型在本文里用简称：**3.1 Flash / 3.1 Plus / 3.1 Next** 指 `qwen-audio-3.1-tts-flash` / `-plus` / `-next`，**Qwen-Audio-4** 指 `qwen-audio-4-tts`。

- **3.1 Flash / 3.1 Plus**：`qwen-audio-3.1-tts-flash` 支持全部 68 个系统音色；`qwen-audio-3.1-tts-plus` 仅支持 4 个多语种与方言旗舰系统音色：龙安欢 `longanhuan_v3.1`、龙安灵心 `longanlingxin_v3.1`、龙安风悦 `longanfengyue_v3.1`、许南川 `xunanchuan_v3.1`。两模型均支持自然语言指令、文本内标签与各自的声音复刻。3.1 Plus 沿用北京地域百炼 Key，按输入文本字符计费，价格为 1.4 元/万字符，以官方账单为准。
- **Qwen-Audio-4**：`qwen-audio-4-tts`，2026-12-30 发布。33 个系统音色（ID 以 `_v4` 结尾），快照在 [references/voices-v4.json](references/voices-v4.json)，与 3.1 系列的音色互不通用。沿用北京地域百炼 Key，1.4 元/万字符，1 个汉字计 2 个字符，以官方账单为准。支持指令、文本内标签和声音复刻，并多出三项只有它支持的控制，其它模型用了会在合成前报错：
  - **语种与方言** `--lang` / `@lang`：所有系统音色和复刻音色都支持 24 种方言、7 种口音和 140 多种语言，如 `zh-sh` 上海话、`zh-yue` 广东话、`zh-sc` 四川话。方言不要写进指令。代码用 `voices --model qwen-audio-4-tts` 查看，完整清单在 `voices-v4.json` 的 `languages`。方言会改掉部分用词（上海话把「今天」念成「今朝」、「我们」念成「阿拉」），字幕仍是原文，要给用户说明并核对。各方言的实测效果见 [references/expression-bailian.md](references/expression-bailian.md)。
  - **目标时长** `--duration <秒>`（`gen` / `preview`）或脚本里的 `@duration <秒>`：大于 0、不超过 60 秒。宜为自然朗读时长的 0.5～2 倍，超出容易失真或时长不准。同时设了语速时，先按目标时长合成再调语速，最终时长约为目标时长除以语速。
  - **重音** `<strong>词语</strong>`：写在正文里，成对、不嵌套，字幕里会自动去掉。
- **默认模型与音色**：`gen` / `script` / `preview` / `say` 均跟随工作台默认模型，配置保存在 `~/.config/bailian-tts/settings.json`。Qwen-Audio-4 / 3.1 Flash / 3.1 Plus 未指定 `-v` 时用**对应模型收藏的第 1 个**(见 `fav`)，为空时 3.1 Flash / 3.1 Plus 用 `longanhuan_v3.1`(女)，Qwen-Audio-4 用 `longanhuan_v4`(女)。3.1 Next 使用声音描述，不使用音色 ID。脚本会在 stderr 打印实际模型与默认音色来源。
- **独立收藏**：3.1 Flash 使用 `favorites.txt`，3.1 Plus 使用 `plus-favorites.txt`，Qwen-Audio-4 使用 `v4-favorites.txt`（不继承其它模型的收藏），均位于 `~/.config/bailian-tts/`。3.1 Plus 文件不存在时，只读继承 3.1 Flash 收藏中 3.1 Plus 支持的旗舰系统音色，不继承 3.1 Flash 复刻音色、不落盘；首次增删或设默认时独立保存。3.1 Plus 文件存在但为空时不再继承。
- 3.1 Flash / 3.1 Plus 的音色快照在 [references/voices.json](references/voices.json)，3.1 Plus 仅使用标有 `plus: true` 的 4 个音色。`voices` 按目标模型读取。3.1 Flash / 3.1 Plus 的系统音色名都以 `_v3.1` 结尾，区分大小写。
- **音色必须属于本模型**:其它模型的系统音色(如 3.0 系列的 `*_v3.6`)、为其它模型创建的复刻音色都不能用,服务端只会回 `411` 或 `418`。脚本会提前识别并提示。
- 3.1 Flash 分组:**多语种与方言**(4 个,支持 8 种方言与 8 种外语)、**精品中文**(22 个,仅普通话)、**精品英文**(15 个,仅英文)、**其他系统**(27 个,角色/童声/陪伴等)。

### Eleven v4 / Eleven v4 Turbo

- `eleven_v4_turbo` 可在同一模型下拉框中选择，与 v4 共用 ElevenLabs Key、账号音色和本地收藏。保存后同步用于 UI 试听与中键朗读；不改变现有默认音色。
- Turbo 按[官方实时对话指南](https://elevenlabs.io/docs/eleven-api/guides/how-to/websockets/realtime-tdd)使用 TTD WebSocket：注册一个 voice_id、一次提交全文、收齐 Base64 音频块后播放。不恢复文本分段，不承诺流式首包延迟；出错不自动重试、不会自动改用其他模型。
- Turbo 依赖 `websocket-client`，由启动器按 `requirements.txt` 与 dashscope 一起安装和校验；缺失时经用户确认执行 `run.py --setup --yes` 修复，不单独向其他 Python 环境安装。
- 官网当前 API 基础费率为 v4 $0.08/千字符、Turbo $0.04/千字符，实际价格与音色资格以账号为准；使用 Turbo 不解除音色库的付费套餐限制。

- UI 与 `say` 支持 `eleven_v4`，使用官方 Text to Dialogue HTTPS 接口（单人朗读发送一条 `text` / `voice_id` 输入），支持固定音色。`gen` / `script` / `preview` 同样跟随默认模型；默认选 Eleven 时只显示 Eleven 的 Key、音色与收藏，不显示 3.1 Flash / 3.1 Plus 复刻界面；如需百炼复刻必须先切换模型。
- 在工作台顶部选择 Eleven v4，打开 ElevenLabs API Key 页面，由用户创建具有读取音色与语音生成权限的 Key，粘贴到本地密码输入框并点击「校验并保存 Key」。不要读取用户剪贴板或把 Key 写进对话。校验只读取账号音色，不提交合成。
- 密钥：`ELEVENLABS_API_KEY` → `~/.config/bailian-tts/elevenlabs.key`，文件权限 600；只显示掩码，环境变量与新 Key 冲突时拒绝覆盖。
- 点「保存模型设置」切换试听与中键朗读。刷新账号音色后可加入收藏、设为默认；收藏位于 `~/.config/bailian-tts/elevenlabs-favorites.json`，第 1 个为中键默认音色，与百炼收藏隔离。本地取消收藏不删除 ElevenLabs 账号音色。首次读取账号音色时，若本地收藏文件尚不存在，从可用账号音色中导入 Siqi Liu、Adrian、Roger；不会导入 Coco Li。
- 使用 `mp3_44100_128` 下载后规范化为现有 24kHz 单声道 WAV，不需要新的 Python 依赖。仅使用文本内音频标签（写法见 [references/expression-eleven.md](references/expression-eleven.md)），不传百炼的 `--instruct` / `--emotion` / `--rate` / `--pitch` / `--volume` 参数。UI 试听最多 200 字；中键按当前模型的长度配置截断（初始 1500 字）、整段生成后播放，底层单次限制 2000 字符。
- Eleven 选音色页与 3.1 Flash 一样采用左侧列表、右侧试听台：已有收藏时默认「已收藏」，可切换「全部」「免费套餐可试」「API 需付费」「资格待确认」，支持搜索、性别筛选、↑↓ 切换与回车试听；右侧管理收藏、默认音色、播放与重复试听，列表显示试听时长。取消收藏只影响本地收藏，不删除账号音色。资格信息标注「免费套餐可试」「API 需付费」「资格待确认」，可勾选仅显示免费套餐可试。依据官方音色元数据：非本人共享音色按 API 付费资格标注，非共享 premade 音色在无付费层级限制时标为免费套餐可试；无法确认时不标免费。`sharing.free_users_allowed` 不等同于 API 免费套餐资格。标注不替代当前账号、模型和额度校验，不提交合成探测资格；免费套餐可试仍消耗额度。
- 音色清单分别标注主要语言（`labels.language`，不限制朗读语种）、Free API 资格和中文验证对应的 `model_id`；仅其他模型有中文验证时不当作当前 v4 / Turbo 已验证，无记录也不代表不能读中文。列表和搜索包含这些标注，详情列出验证模型；旧收藏缺少元数据时提示刷新。套餐标注不代表已读取账号套餐。
- 正文会发送到 ElevenLabs；生成消耗该账号额度，用户确认后才提交试听。相同音色与文本在同一工作台中复用已有音频。音色费率与模型费率需按账号确认，首次导入不代表自动核验价格。
- 参考：[模型文档](https://elevenlabs.io/docs/overview/models#eleven-v4)、[接口](https://elevenlabs.io/docs/api-reference/text-to-dialogue/convert)、[API 定价](https://elevenlabs.io/pricing/api)。

### Doubao-Seed-TTS-3.0（火山引擎豆包语音）

- 模型 ID `doubao-seed-tts-3.0`，在同一模型下拉框中选择。使用官方[单向流式 HTTP 接口](https://docs.volcengine.com/docs/doubao-voice/seed-tts-3-0-http-streaming)：一次提交全文，收齐音频后规范化为 24kHz 单声道 WAV，不需要新的 Python 依赖。出错不自动重试，不会自动改用其他模型。
- 密钥：`DOUBAO_SPEECH_API_KEY` → `~/.config/bailian-tts/doubao.key`，文件权限 600。这是豆包语音控制台的 API Key，不是百炼 Key，也不是火山方舟的 Key。由用户在[豆包语音控制台](https://console.volcengine.com/speech/new/setting/apikeys?projectName=default)创建，粘贴到工作台顶部模型设置的密码输入框并点「保存 Key」；不要读取用户剪贴板或把 Key 写进对话。保存时只检查格式、不联网校验，第一次合成才能验证 Key 是否可用。
- 音色：[references/doubao-voices.json](references/doubao-voices.json) 是官方[音色列表](https://docs.volcengine.com/docs/doubao-voice/voice-list-3-0-1)在 2026-12-03 的快照，共 69 个预置音色（视频配音、通用、客服、教学、有声阅读、趣味口音、陪聊），含英语、粤语、四川话等口音。只能用语音合成 3.0 的音色，2.0 / 1.0 音色和百炼音色 ID 都不能用。方言音色念书面语时听起来仍像普通话：实测「安逸川妹 3.0」要把文案改成四川话的说法（如「莫迟到了哈」）才有一些川渝口音，加「说四川话」的指令没有用。改文案要先征得用户同意，方言是硬要求时建议换 Qwen-Audio-4。账号里的复刻音色可用 `-v <音色 ID>` 直接指定，或在工作台「选音色」按 ID 加入收藏。
- 收藏：`~/.config/bailian-tts/doubao-favorites.json`，第 1 个是默认音色，与百炼、ElevenLabs 收藏隔离。没有收藏时用内置默认「团子 3.0」`multi_female_tuanzi_v3_uranus_bigtts`。
- 控制语气：支持 `--instruct` / `--emotion` / `@instruct`（作为表达指令发送，上限同百炼的 100 字符）、`--rate 0.5-2.0`、`--pitch 0.5-2.0` 和 `--volume 0-100`。音高和音量沿用百炼的取值，脚本换算成豆包的单位后发送（见 [references/expression-doubao.md](references/expression-doubao.md)）。文本内用英文方括号标签：`[happy] [sad] [angry] [whispering] [serious] [very slow] [fast]` 这类作用于其后文本，`[laughs] [sighs] [coughs] [gasps] [clears throat]` 这类在当前位置插入声音；完整 82 个标签和写法规则见 [references/expression-doubao.md](references/expression-doubao.md)。服务端会过滤不认识的标签，不会读出来；标签写法与百炼不完全相同（如百炼的 `[laughing]` 在豆包是「边笑边说」，插入笑声用 `[laughs]`）。
- 计费：按输入字符计费，1 个汉字计 2 个字符，标点和字母各计 1 个。后付费 1.5 元/万字符，新账号的语音合成有 20,000 字符免费额度，以官方账单为准。额度用完或余额不足时接口返回 `insufficient_credits`。
- 单段上限 10000 字符。UI 试听最多 200 字，可填指令；相同音色、文本与指令在同一工作台中复用已有音频。正文会发送到火山引擎。
- 声音复刻：用官方[音色注册](https://docs.volcengine.com/docs/doubao-voice/seed-tts-3-0-voice-cloning-register)接口，沿用同一个豆包语音 Key。录音需 10～60 秒、不超过 10 MB，只接受本地文件。音色分两种计费方式：
  - **后付费**（`--name` 自己起名）：提交和官方试听不收音色费；**第一次用它合成时收取 138 元音色槽位费，并锁定音色、不能再重新训练**；7 天内没有正式合成会被系统删除。激活前可以用同一个名字反复提交，每次都是重新训练并覆盖上一版，不消耗训练次数。需在控制台开通「声音复刻 2.0」和「后付费音色」（购买页「后付费」下的「音色槽位」）；刚开通的几分钟内接口可能仍返回 403，稍等再试。名称须以字母开头、字母或数字结尾，8～256 位，可含下划线和连字符，不能用官方音色的前后缀（如 `S_`、`zh_`、`_bigtts`）。
  - **预付费**（`--speaker-id` 填控制台已购买的音色 ID，形如 `S_xxxx`）：槽位费购买时已付，合成不再收音色费；每个音色最多训练 15 次，新的覆盖旧的。需在控制台开通「声音复刻 2.0」。
- 激活闸门：未激活的后付费复刻音色，`gen` / `script` / `preview` / `say` 和工作台试听都会在发请求前拦下并说明费用。工作台里由用户在确认框中点确认；命令行要加 `--activate`。**没有用户对这 138 元的明确同意，不要加 `--activate`，也不要替用户点确认。**先让用户听官方试听（工作台复刻页直接播放，命令行用 `--demo-out` 另存）。官方试听是训练时由服务端生成的，默认念官方台词；想听别的内容，在工作台填「试听台词」或命令行加 `--demo-text "..."` 重新提交，只收试听的字符费（0.0003 元/字），不触发音色费。试听音量很响，属服务端行为。`say`（选中朗读）没有这个参数，音色激活后才能用于朗读。激活状态记在 `~/.config/bailian-tts/doubao-clones.json`。
- 复刻成功的音色会自动加入豆包收藏。豆包没有删除接口，不想用的音色从收藏移除即可。

## 控制语气：各模型能用什么

各模型能用的手段不同。**先确认默认模型，再读它对应的参考文件，只用那份文件里的写法。** 标签不能跨模型照搬：拼写不同，同一个标签的效果也可能不同。

| 手段 | 百炼 Qwen-Audio-4 / 3.1 Flash / 3.1 Plus | 豆包 TTS-3.0 | Eleven v4 / Turbo | 百炼 3.1 Next |
| --- | --- | --- | --- | --- |
| 整段指令 `--instruct` / `@instruct` | 支持，≤100 字符 | 支持，≤100 字符 | 报错 | 报错 |
| 预设情绪 `--emotion` | 支持 | 支持 | 报错 | 报错 |
| 文本内标签 | 30 个固定标签 | 82 个固定标签 | 自由的英文描述 | 没有 |
| 语速 `--rate` / `@rate` | 支持 | 支持 | 报错 | 支持 |
| 音高 `--pitch` | 会连带改变语速，不建议用 | 支持，自动换算 | 报错 | 报错 |
| 音量 `--volume` | 支持 | 支持，自动换算 | 报错 | 支持 |
| 语种与方言 `--lang` / `@lang` | 仅 Qwen-Audio-4 | 报错 | 报错 | 报错 |
| 目标时长 `--duration` / `@duration` | 仅 Qwen-Audio-4 | 报错 | 报错 | 报错 |
| 重音 `<strong>…</strong>` | 仅 Qwen-Audio-4 | 报错 | 报错 | 报错 |
| 逐段换音色 `-v` / `@voice` | 支持 | 支持 | 支持 | 报错 |
| 写法、清单和示例 | [expression-bailian.md](references/expression-bailian.md) | [expression-doubao.md](references/expression-doubao.md) | [expression-eleven.md](references/expression-eleven.md) | 见下文 |

「报错」指给了这个参数或非默认值时，脚本在合成前退出，不会提交请求。

- **整段指令**：一句自然语言，原样传给模型，汉字计 2 个字符。写具体的声音特征比写主观词有效：「沉稳的中年女声，语速偏慢，适合新闻播报」好于「好听一点」。3.1 Flash / 3.1 Plus 的方言也用指令：「请用重庆话表达。」只对多语种与方言组的 4 个音色有效；Qwen-Audio-4 的方言用 `--lang`。
- **预设情绪**：`neutral / happy / angry / sad / surprised / fearful / disgusted`。是命令行参数，对整条命令生效；没有指令的段才用它，拼成「用开心的语气说话。」这类指令。脚本里要逐段换情绪时用 `@instruct` 或标签。实测它在 3.1 Flash 和豆包上偏弱，有的情绪听不出来，这两个模型优先用标签。
- **文本内标签**：写在正文里的英文方括号。控制类标签改变其后文本的表达，直到下一个控制类标签；另一类在当前位置插入笑声、叹气等声音。`script` 生成字幕时会去掉方括号内容。
- **语速**：`0.5-2.0`，默认 1.0。`--rate` 是整条命令的初始值，脚本里用 `@rate` 逐段改。
- **音高和音量**：`--pitch 0.5-2.0`（默认 1.0）和 `--volume 0-100`（默认 50），都是命令行参数，对整条命令生效。各模型都用这一套取值，豆包由脚本换算。**百炼的音高不要用来微调**：实测只设 `--pitch` 时语速会跟着变（1.2 时长约为原来的 70%，0.75 约为 1.8 倍），再设 `--rate` 则音高失效。想要更低沉或更明亮的声音，用指令、标签或换音色。豆包没有这个问题。
- **3.1 Next**：语气只来自工作台的「声音描述」（≤100 字），所有段落共用。官方的提示词是自然语言，没有标签语法，不要在正文里写方括号标签。要换语气时，把建议的描述写给用户，请用户在工作台修改。

> 用户说"开心点/严肃点""像客服/像主播/讲新闻""快一点""用东北话"时，按上表翻译成当前模型能用的手段（方言、固定时长、重读某个词优先考虑 Qwen-Audio-4，当前不是它时先告诉用户差异）：支持指令的模型用 `--instruct`，Eleven 用标签，3.1 Next 请用户改声音描述。需要句中插笑声、叹气，或一段内切换情绪时用文本内标签。

## 按内容设计表达

用户给的文案没有标注时，不要原样送去合成，也不要每句都贴标签。按下面的步骤为当前模型设计表达。视频旁白、课件配音、有声内容这类多段文案默认这样做。用户说「照原样读」「不要加标签」时跳过。一两句的简单合成，内容没有明显情绪时也不用标注。

1. **确认模型**：读 `~/.config/bailian-tts/settings.json` 的 `model`，在上表找到它能用的手段，读对应的参考文件。
2. **定基调**：通读全文，判断内容类型（产品介绍、教程、纪录、故事、广告）、听众和音色的人设，写成一句整段指令。Eleven 没有指令，改为在较长的段落开头放一个描述性标签，短句不加。3.1 Next 改为给用户一句建议的声音描述。
3. **分段**：脚本每行是一段，也是一条字幕和一次独立的合成请求。按意群分，一段一到两句。
4. **找出听得出来的变化**：情绪转折、要强调的结论或数字、设问和悬念、号召。只在这些位置加标记，并按范围选手段：
   - 一段之内的局部变化用文本内标签。
   - 连续几段的风格变化用 `@instruct`；Eleven 的标签只管一行，需要的行各写一次。
   - 节奏用 `@rate`：结论和重点略慢，过渡和列举略快，幅度保持在 0.9～1.1 左右。Eleven 没有语速参数，用标点和标签。
   - 停顿用标点、分段和 `--gap`。
   - 标多少看内容，见下面的「不同内容标到什么程度」。
   - 默认模型是 Qwen-Audio-4 时，要强调的词用 `<strong>`，一段最多一两处；要对齐画面时长时用 `@duration`。
5. **自查**：按下面的规则逐条检查。
6. **确认后再合成**：把标注好的脚本给用户看，用一两句话说明基调和改动的位置。用户确认后先合成一两段请用户试听，再运行 `script` 生成全部。你听不到音频，表达是否到位由用户判断；合成按次计费，不要为了自己比较而反复提交。
7. **合成后查时长**：看 `manifest.json` 里每段的 `duration`。某段每秒的字数明显低于其它段（约三分之二以下）、又没有用 `@rate` 或 `@duration` 放慢，可能是重复念字或多出怪音，请用户重点听这一段，确认有问题再重新合成。Eleven 最容易出现。

规则：

- **不改原文。** 去掉你加的标签后，正文必须和用户给的一字不差。只可以为了停顿调整标点。
- **克制。** 讲解类旁白以平稳为主，多数段落不需要标签。笑声、叹气、清嗓这类声音只用在口播、剧情和对话类内容里。
- **控制类标签不跨行。** 每行是独立的请求，上一行的标签管不到下一行，需要时每行重写。`@instruct` 和 `@rate` 会一直有效，直到被改写或清除。
- **同一句最多一个控制类标签**，表达真的变了才换下一个。
- **标签要和句子的意思相符。** 标签是放大句子本来就有的情绪。实测同一个标签，放在通知类的中性句子上常常听不出来，放在内容相符的句子上大多明显。
- **标签和指令不要矛盾。** 指令定整段的基调，标签处理局部。
- **只用参考文件里有的写法。** 不要自造标签，不要用别的模型的标签。
- **原文自带方括号时先问用户。** 像 `[1]`、`[注]` 这样的内容会被当成标签，合成时可能被删掉，字幕里也会被去掉。请用户确认改成其它括号。

### 不同内容标到什么程度

2027-01-02 用四段文案实测，每个模型各合成标注版和原文版，由 Codex 盲听两轮。样本少，只作起点，最终以用户试听为准。

| 内容 | 结果 | 建议 |
| --- | --- | --- |
| 故事、情感短片 | 五个模型都是标注版更好 | 放心标：人物对话、情绪转折、结尾各给一处 |
| 促销口播 | Qwen-Audio-4、豆包的标注版更好；3.1 Flash、3.1 Next 不分高下 | 突出价格和数量。段间停顿要短（`--gap 0.4` 实测偏长），最后的号召紧接上一句 |
| 数据、宣传旁白 | Qwen-Audio-4、3.1 Flash 的标注版更好；其它不分高下 | 只标关键数字和结论 |
| 操作教程 | 3.1 Flash、豆包的标注版更好；Qwen-Audio-4 不分高下；3.1 Next 原文版更好 | 少标。安全提醒用 `[serious]` 就够，不要压低声音或加重到像训话 |

- **Eleven 中文**：教程和促销的标注版都出现了重复念字，反而更差。短句不加标签，不写放慢类标签，规则见 [references/expression-eleven.md](references/expression-eleven.md)。
- **3.1 Next**：只能靠断句和语速，改动越多，段与段之间的音色和底噪差别越明显。平稳的内容保持原文分段即可。
- 句子中间突然换成耳语或压低声音，容易显得在表演，只在内容确实需要时用。

## 全局模型与命令行限制

`gen` / `script` / `preview` / `say` 使用工作台保存的模型，不会自动回退到 3.1 Flash。ElevenLabs 未指定 `-v` 时使用其独立收藏的第一个音色，豆包未指定 `-v` 时使用豆包收藏的第一个音色（没有收藏时用内置默认「团子 3.0」），3.1 Next 使用工作台声音描述，不接受 `-v` / `@voice`。`voices` / `fav` / `clone` 仅跟随默认的 Qwen-Audio-4 / 3.1 Flash / 3.1 Plus；默认为 3.1 Next、Eleven 或豆包时直接报错，不会静默操作 3.1 Flash。`voices` / `fav` / `clone` 可用 `--model qwen-audio-4-tts|qwen-audio-3.1-tts-flash|qwen-audio-3.1-tts-plus` 显式指定管理目标，不改变默认合成模型；`delete` 按给定 ID 删除。

`gen` / `script` / `preview` 不自动截断正文；Qwen-Audio-4 / 3.1 Flash / 3.1 Plus 单段上限均为 20000 字符，3.1 Next 单段上限 2800 字符，Eleven 单段上限 2000 字符，豆包单段上限 10000 字符。3.1 Next 不接受 `--instruct` / `--emotion` / `--pitch` / `@instruct`；Eleven 还不接受非默认 `--rate` / `--volume`；豆包接受 `--instruct` / `--emotion` / `--rate` / `--pitch` / `--volume`。不兼容设置在合成前报错；脚本先校验全部段落再提交。3.1 Next 的输出时长限制仍可能导致长文不完整，先用短句验证。

## 子命令

**voices** —— 列出系统音色;`--gender 女|男`、`--scene <分组或适用场景>` 筛选;`--mine` 列出账号下全部复刻音色,分「本模型可用」和「属于其它模型」两组(后者无法合成,可 `delete` 释放配额):
```bash
... run.py voices --gender 女 --scene 新闻播报
... run.py voices --mine
... run.py voices --model qwen-audio-3.1-tts-plus  # 仅列 4 个旗舰系统音色
... run.py voices --model qwen-audio-4-tts         # 33 个系统音色，以及方言、口音代码
```

**preview** —— 合成一句直接播放,**选音色、调语气时先用它**。以下示例中的 `xuyuyuan_v3.1` 仅适用于 3.1 Flash；3.1 Plus 请用其旗舰或复刻音色:
```bash
... run.py preview -v xuyuyuan_v3.1 --instruct "沉稳知性,像新闻播报"
... run.py preview -v longanhuan_v3.1 --instruct "请用重庆话表达。" --text "今天我们去吃火锅,好不好嘛。"
```

**gen** —— 生成单段 wav(`--text` 或 `--file`),打印时长。以下 `yuxiaoyun_v3.1` 仅适用于 3.1 Flash:
```bash
... run.py gen -v yuxiaoyun_v3.1 --text "[excited]新品上市![laughing]" --out audio/ad.wav
... run.py gen --emotion sad --file 文案.txt --out out.wav
# 默认模型为 qwen-audio-4-tts 时：
... run.py gen --lang zh-sh --text "今天天气真不错。" --out sh.wav
... run.py gen --duration 6 --text "我说的是<strong>明天</strong>下午三点。" --out cut.wav
```

**script** —— 按脚本逐段生成,**做视频配音用它**。输出目录里有 `001.wav…`、拼好的 `all.wav`(段间插 `--gap` 秒静音,默认 0.3)、`subtitles.srt`(去掉标签后的文案,时间轴与 `all.wav` 一致)和 `manifest.json`(每段的音色、指令、语速、起止时间):
```bash
... run.py script 旁白.txt --out-dir dub/ --gap 0.4
```
脚本格式:每个非空行是一段;`#` 开头为注释;`@voice <音色>`、`@instruct <指令>`、`@rate <0.5-2.0>` 设置之后各段,`@instruct` 留空即清除,`@rate` 留空即回到命令行的 `--rate`。Qwen-Audio-4 还可用 `@lang <代码>`（设置之后各段，留空即回到命令行的 `--lang`）和 `@duration <秒>`（只管紧接着的那一段）。命令行的 `-v` / `--instruct` / `--rate` 是初始值。各模型能用哪些设置见「控制语气：各模型能用什么」，不能用的会在合成前报错。以下为 3.1 Flash 示例；3.1 Plus 脚本必须使用 3.1 Plus 的旗舰或复刻音色，所有段落先校验再合成。
```text
@voice xuyuyuan_v3.1
@instruct 沉稳知性的女声，语速适中
各位好，欢迎来到今天的发布会。
@voice yuxiaoyun_v3.1
@instruct 年轻活泼的女声，语速偏快
[excited]它真的太好用了！[laughing]
@rate 0.9
[serious]不过有一点要提醒大家。
```

**ui** —— **本地配音工作台,首次引导、挑音色、复刻声音、配置选中朗读都用它**。在本机启动只监听 `127.0.0.1` 的服务(每个请求带一次性 token)并自动打开浏览器,同一个页面顶栏有四栏(选中朗读仅 macOS):
- **开始**:功能介绍、运行环境检查、创建并保存 API Key(校验后写入 `~/.dashscope_key`,权限 600)。还没配置 key 时,不论要打开哪一栏都先落在这里。
- **选音色**:左侧是 Qwen-Audio-4 33 个、3.1 Flash 68 个或 3.1 Plus 4 个系统音色，以及本模型可用的复刻音色(按分组、性别、关键词筛选),右侧试听台写一句话(可加指令，Qwen-Audio-4 可选方言与语种),逐个音色点「试听」现场合成;试听过的音色在清单上记下时长。可加入收藏、取消收藏、设为默认(按模型写 `favorites.txt` / `plus-favorites.txt` / `v4-favorites.txt`),复刻音色还可在这里删除。
- **选中朗读**(仅 macOS):安装 `bailian-say` 入口、配置鼠标按键(OpenLogi,确认后自动改配置并备份)或全局键盘快捷键(一键编译并启动后台小助手)、试读与查看朗读日志,详见下文 **say**。
- **声音复刻**:四步向导。录音(准备事项、麦克风选择、录音稿;开录后整屏只留念稿、大号计时与电平表;也可选已有文件)→ 质检(先给结论,再列时长 / 音量 / 破音与波形)→ 试听(原声与复刻对比、自定义句子再试)→ 完成(设为默认 / 加入收藏 / 不收藏 / 删除重录)。默认模型为豆包时走同一套向导，起名一步改为选择后付费或预付费，并可填写试听台词；试听播放的是官方生成的试听音频，可用「换一段台词再听」回到上一步重新提交，「确认激活并读出来」会先弹出激活确认。
```bash
... run.py ui                      # 打开「开始」
... run.py ui --page voices        # 直接打开「选音色」,等同 pick-ui
... run.py ui --page clone         # 直接打开「声音复刻」,等同 clone-ui
... run.py ui --page say           # 直接打开「选中朗读」
```
- **模型切换**：展开顶部「默认模型」，选择 Qwen-Audio-4、3.1 Flash、3.1 Plus、3.1 Next、Eleven v4、Eleven v4 Turbo 或 Doubao-Seed-TTS-3.0 后保存；同步用于工作台试听及 `gen` / `script` / `preview` / `say`。每个模型使用自己的专属配置面板：Qwen-Audio-4 / 3.1 Flash / 3.1 Plus 显示音色与复刻说明；3.1 Next 只显示业务空间 ID 与声音描述；Eleven 显示 ElevenLabs Key；豆包显示豆包语音 Key。选音色、收藏与声音复刻仅对应当前模型。3.1 Next / Eleven / 豆包不加载百炼音色目录与收藏；3.1 Next / Eleven 的复刻栏改为本模型说明和切换入口，豆包使用自己的复刻流程。3.1 Next 沿用北京地域 API Key，需要填写业务空间 ID（或设置优先级更高的 `SFM_WORKSPACE_ID`）与声音描述；参考[官方接口](https://help.aliyun.com/zh/model-studio/audio-generation-api)。不上传参考录音，不保证每次音色一致。提示词合计最多 3000 字符，普通场景音频最长 120 秒，1500 字长文可能无法完整生成；试听仍限制 200 字。先用短句试听，不要为尝试模型自动提交付费请求。
- 用户要挑音色、逐个试听比较 → `--page voices`;要复刻自己的声音 → `--page clone`;要管理音色(收藏、默认、删除复刻)→ `--page voices`。
- 它会一直运行到用户点顶栏的「完成」。宿主支持后台运行时(如 Claude Code)放到后台,不要轮询;不支持时(如 Pi)前台运行且**不设超时**,地址会先打印出来,命令在用户点「完成」后返回。启动后告诉用户「已在浏览器打开配音工作台(某一栏),操作完点右上角『完成』回到这里」。
- 进程退出时 stdout 按当前模型汇总：Qwen-Audio-4 / 3.1 Flash / 3.1 Plus 打印百炼 Key 掩码、该模型创建的音色与收藏；3.1 Next 打印百炼 Key、业务空间 ID 状态与声音描述；Eleven 打印 ElevenLabs Key 与 Eleven 收藏；豆包打印豆包语音 Key 与豆包收藏。页面关闭汇总也只显示当前模型结果，不带入 3.1 Flash 收藏。据此向用户汇报。
- 浏览器没自动打开时,把输出里的 `http://127.0.0.1:…/?t=…#…` 地址给用户手动打开(token 只在本次有效)。
- 试听按次计费;音色、句子、指令和语种都相同时，在本次页面里只合成一次。页面里的删除自带二次确认,并会同时从收藏中移除,无需再问。

**status** / **key** —— `status` 检查依赖、ffmpeg 与当前模型配置（Qwen-Audio-4 / 3.1 Flash / 3.1 Plus 的 Key 与收藏、3.1 Next 的百炼 Key 与业务空间和描述、Eleven 的 Key 与收藏、豆包的 Key 与收藏），`onboarding` 按当前服务的 Key 判断；`key` 查看 key 掩码,`key --console` 在默认浏览器打开百炼控制台的 API Key 页,`key --clipboard` 保存剪贴板里刚复制的 key 并清空剪贴板,`key --stdin` 从标准输入读取。保存前都会向百炼校验,无效 key 不会覆盖已有文件。

### 按模型配置朗读长度

- 工作台顶部模型设置提供「当前模型的朗读字数上限」，每个模型独立保存到 `settings.json` 的 `read_limits`。未配置或旧配置按 1500 字处理；修改后点击「保存模型设置」，中键、快捷键与「选中朗读」试读都会读取对应模型的值。
- CLI 显式指定 `say --max N` 时覆盖该模型的本地配置，仍需满足安全范围：Qwen-Audio-4 / 3.1 Flash / 3.1 Plus 各 1～20000、3.1 Next 1～2800、Eleven v4 与 Turbo 各 1～2000、豆包 1～10000。3.1 Next 为声音描述预留提示词长度，Eleven 使用插件保守的接口限制，不代表模型能力上限；增大字数不能解除输出时长限制。
- 字数在清理 Markdown 后计算；超出仍优先向前退到句末，必要时硬切并加省略号。整段生成后播放，不恢复自动分段。UI 的音色试听仍固定最多 200 字。

**say** —— **用户想「选中文字按一下就读出来」(鼠标按键、快捷键朗读)时用它**,仅 macOS。读入文字 → 去掉代码块、Markdown 符号和 `<strong>` 标记（选中朗读不做重音） → 超过当前模型的字数配置（未配置时 1500，`--max` 可覆盖）时优先在句末截断 → 整段一次合成,完成后播放;再次触发会结束上一次本地合成与播放，再处理当前选中的文字；新旧启动入口统一识别，所有模型共用进程间控制锁和播放锁，避免中键、热键并发播放。已提交到服务端的请求仍可能计费，不自动重试。也接受 `-v` / `--instruct` / `--emotion`,不给音色时用收藏第 1 个。输出与报错写到 `~/Library/Logs/bailian-tts-say.log`,失败弹系统通知。
```bash
... run.py say --install          # 生成 ~/.local/bin/bailian-say,并打印鼠标按键与快捷键的配置方法
echo "要读的文字" | ~/.local/bin/bailian-say
```
- **帮用户配置时默认后台运行 `ui --page say`**,打开工作台的「选中朗读」栏:一键安装 `bailian-say` 入口;鼠标按键选好 OpenLogi 设备和按键后,页面弹出确认(写明原来的动作),确认后先整份备份 `~/.config/openlogi/config.toml` 再只改那一个键,用户在菜单栏重开 OpenLogi 即生效;键盘快捷键选好 ⌃⌥⌘ + 字母后确认,用 `swiftc` 编译后台小助手「百炼朗读助手」并装成开机启动的 LaunchAgent,向系统注册全局快捷键(Orca、终端里也有效),按下后走鼠标中键同一流程;首次需在系统设置「辅助功能」里给它开权限(页面有按钮直达),没有 Command Line Tools 时提示运行 `xcode-select --install`;也可在页面移除。安装开机自启程序必须由用户在页面上点按钮确认,助手不要在后台代装;还能检查按键运行环境(模拟按键时的短 PATH)、看是否收到过按键、现场试读、看最近的朗读日志。页面里的确认就是用户同意,无需再问。
- 不方便用页面时运行 `say --install`,把它打印的配置转述给用户:**鼠标按键**(如 OpenLogi 的 `Workflow`:`bailian-say --save` → 按 `Cmd+C` → `bailian-say --clipboard`,会临时借用剪贴板,只还原纯文字;在 Ghostty、Orca 里 `Cmd+C` 复制不到时(如 Pi 全屏模式接管了鼠标),改读选中时已自动复制的文字)或**键盘快捷键**(推荐在页面一键配置;手动时用快捷指令快速操作,文字作为 stdin 传给 `bailian-say`,再在系统设置里绑快捷键)。改第三方软件的配置前先备份并征得用户同意。
- `~/.local/bin/bailian-say` 通过标准库启动器使用同一虚拟环境，不依赖工作台服务。插件移动或升级后原路径失效时，回退到 Claude Code / Codex 插件缓存的最新副本；旧版入口升级后需运行 `run.py say --install` 更新一次。不要修改原有鼠标绑定。

**clone** —— 命令行复刻,适合用户已经有录音文件、或不方便用浏览器时。目标模型跟随默认 Qwen-Audio-4 / 3.1 Flash / 3.1 Plus / 豆包，也可用 `--model` 指定；默认为 3.1 Next / Eleven 且未指定 `--model` 时直接报错。豆包的参数不同，见下方示例和上文「Doubao-Seed-TTS-3.0」。直接给**本地录音路径**(m4a/mp3/wav 等,如 macOS 语音备忘录导出的文件):脚本用 ffmpeg 转成 24kHz 单声道 wav、检查时长(5~60 秒,推荐 10~20 秒),上传到百炼免费临时存储,再提交复刻并等待音色可用。用户不需要自己的 OSS。已有公网 URL 时也可直接传 URL。录音要求:单人、无背景音乐和噪音、至少 5 秒连续清晰朗读:
```bash
... run.py clone ~/Desktop/我的录音.m4a --prefix ygd [--lang zh] [--denoise]
... run.py clone "https://..." --prefix ygd
# 默认模型为豆包（或加 --model doubao-seed-tts-3.0）：
... run.py clone ~/Desktop/我的录音.m4a --name MyVoice_01 [--lang zh] [--denoise] [--demo-text "试听要念的话"] [--demo-out /tmp/demo.wav]   # 后付费
... run.py clone ~/Desktop/我的录音.m4a --speaker-id S_xxxxxxxx                                              # 预付费
... run.py clone ~/Desktop/我的录音.m4a --prefix ygd --model qwen-audio-3.1-tts-plus
```
成功后打印 `voice_id`(形如 `qwen-audio-3.1-tts-flash-ygd-<hex>` 或 `qwen-audio-4-tts-ygd-<hex>`)。复刻 `target_model` 与合成模型强绑定，各模型的复刻音色不能混用，切换模型需重新复刻。3.1 Plus 支持抗噪能力更强的独立复刻，录音质量仍影响结果。之后在对应模型下用 `-v <voice_id>` 使用，复刻音色同样支持指令。**每次调用都会新建一个音色**(账号上限 1000 个),不要重复提交。

**delete** —— 删除复刻音色:`... run.py delete <voice_id>`。**删除不可恢复,执行前先向用户确认。**

**fav** —— 管理目标模型的收藏音色，3.1 Flash 存在 `~/.config/bailian-tts/favorites.txt`，3.1 Plus 独立存在 `~/.config/bailian-tts/plus-favorites.txt`，Qwen-Audio-4 独立存在 `~/.config/bailian-tts/v4-favorites.txt`(每行一个，按添加顺序，第 1 个即该模型默认音色)。系统音色和本模型的复刻音色都能收藏;`voices` 列表里收藏的音色标 ★:
```bash
... run.py fav                      # 查看收藏
... run.py fav add longanwen_v3.1 longanlang_v3.1
... run.py fav rm longanlang_v3.1
... run.py fav add longanhuan_v3.1 --model qwen-audio-3.1-tts-plus
```
以上 `longanwen_v3.1` / `longanlang_v3.1` 仅适用于 3.1 Flash。3.1 Plus 文件不存在时仅继承 3.1 Flash 收藏中的旗舰系统音色，保存后与 3.1 Flash 隔离；空文件也表示独立空收藏。
用户说"收藏这个音色""以后默认用 X"时用 `fav add`;要换默认就先 `rm` 再按想要的顺序 `add`。

## 典型协作流程

0. `status` 自查;需要 onboarding 时按「开工前自查与首次引导」走完。
1. 用户给文案 + 想要的语气/音色。**先读 `~/.config/bailian-tts/settings.json` 的 `model` 确认工作台默认模型(文件不存在即 3.1 Flash),始终用它合成;不要自行换模型,也不要用临时 HOME、改配置文件等方式绕开设置。** 需求超出该模型能力时(如要 `--instruct` 但默认不是 Qwen-Audio-4 / 3.1 Flash / 3.1 Plus / 豆包,差异见「全局模型与命令行限制」),先说明差异,问用户是在工作台切换模型,还是在当前模型下换种做法(如 Eleven 用文本标签)。用户没指定音色时按默认模型选:
   - **Qwen-Audio-4 / 3.1 Flash / 3.1 Plus**:先 `fav` 看对应模型收藏，`voices` 也只列该模型的系统音色:只有 1 个就直接用;有多个时问用户用哪个,或用收藏音色各 `preview` 一句让用户选。收藏为空、或用户想多比较几个时,后台运行 `ui --page voices` 让用户在页面上逐个试听挑选;只想按条件缩小范围时用 `voices`。
   - **3.1 Next**:不传 `-v` / `@voice`,用工作台声音描述;要换声音就请用户在工作台改描述。
   - **Eleven v4 / Turbo**:不看 `fav`(那是百炼收藏),不传 `-v` 时用 ElevenLabs 收藏第 1 个;用户想换或要比较时,后台运行 `ui --page voices` 让用户试听并设为默认。
   - **Doubao-Seed-TTS-3.0**:不看 `fav`,不传 `-v` 时用豆包收藏第 1 个;用户想换或要比较时,后台运行 `ui --page voices` 试听并设为默认,或从 `references/doubao-voices.json` 按场景、语种挑一个用 `-v` 指定。
2. `preview` 试听 1~2 个候选(音色 × 指令),让用户拍板。
3. 文案没有标注时,按「按内容设计表达」为当前模型设计指令、标签和语速,把标注好的脚本给用户确认。
4. 单段用 `gen`;多段/视频用 `script`,把 `all.wav` 和 `subtitles.srt` 交给剪辑工具。
5. 用户想在任意 App 里选中文字就朗读:后台运行 `ui --page say`,在页面上安装入口、配置鼠标按键或快捷键并试读。
6. 用户要用自己的声音：默认 Qwen-Audio-4 / 3.1 Flash / 3.1 Plus / 豆包时后台运行 `ui --page clone`，等用户点「完成」后汇报结果。豆包的后付费音色首次合成收 138 元，是否激活由用户在页面上确认，不要代为决定。默认 3.1 Next / Eleven 时不显示录音步骤；先请用户在顶部切换模型，或由用户明确指定 CLI 的 `clone --model` 目标。Eleven 音色在 ElevenLabs 控制台创建后回工作台刷新。用户已给出录音文件路径时可直接用目标模型的 `clone`。复刻后在同一模型下试听和收藏，不把旧模型的复刻 ID 用于新模型。

## 排错

- 找不到 API key / `InvalidApiKey`:按「开工前自查与首次引导」重新创建并 `key --clipboard` 保存。key 必须是华北2(北京)地域创建的。

- `411`(`Engine error [411]: TTS speak operation failed`):音色不属于本模型。`418`(`Invalid voice`)也是这个原因。换 `voices` 列出的音色,或为本模型重新 `clone`。
- 指令被拒或效果不明显:缩短指令、改成具体的声音特征描述;情绪切换优先用文本标签。
- 复刻失败:检查录音质量(单人、无背景音);有底噪时加 `--denoise`;用 URL 时确认无需鉴权即可下载。

- 豆包返回 `invalid_api_key`:请用户在工作台顶部重新保存豆包语音 Key。`insufficient_credits`:免费额度用完或余额不足。`forbidden` / `model_access_denied`:账号没有开通语音合成大模型 3.0。`voice_not_found`:音色不属于语音合成 3.0。

## 边界

- 支持 Qwen-Audio-4 / 3.1 Flash / 3.1 Plus 音色配音、Eleven v4 / Turbo 固定音色配音、豆包 TTS-3.0 预置音色配音，以及 3.1 Next 的文字描述声音配音；3.1 Next 的多人对话、参考录音、配乐与音效编排不在本技能内。百炼的声音设计，以及 Qwen-Audio-4 的音色与韵律分离（`speaker_timbre` / `speaker_prosody` / `speech_mode`）不在本技能内。豆包的音色设计、SSML、发音词典、字幕时间戳和双向流式接口不在本技能内；豆包复刻音色的删除、预付费槽位的购买在控制台完成。
- 复刻他人声音须取得本人授权。
