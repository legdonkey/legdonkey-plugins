# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

本地单文件 HTML：原生 HTML / CSS / JS，不引用 CDN 或任何外部资源。一个页面 `studio.html`（配音工作台：开始 / 选音色 / 声音复刻 / 选中朗读四栏，`#home` / `#voices` / `#clone` / `#say` 切换；选中朗读只在 macOS 显示）由 `tts.py ui`（别名 `pick-ui`、`clone-ui` 直接打开对应栏）用 Python 标准库 `http.server` 在 `127.0.0.1` 上提供，接口与页面同源，请求带一次性 token。

## Users

- 插件作者本人：技术管理者，做 Vibe Coding 与 FDE 工作，用自己的声音给课件、视频、讲解配音。
- 业务部门同事：插件会交给他们使用，多数不熟悉技术，第一次复刻声音时往往没有专业录音经验，也不会去看命令行输出。

两类人都在 Claude Code / Codex / Pi 的对话里说「复刻我的声音」或「帮我选个音色」后被带到工作台的对应栏，在自己的电脑前独立完成。第一次使用时先落在「开始」：助手在用户默认浏览器打开百炼控制台的 API Key 页（不依赖浏览器自动化工具）并把操作交给用户，用户创建、复制 key 后，由助手或页面读取剪贴板保存。

## Product Purpose

bailian-tts 用阿里百炼 `qwen-audio-4-tts`、`qwen-audio-3.1-tts-flash` / `qwen-audio-3.1-tts-plus` 把文案合成为配音。Qwen-Audio-4 支持 33 个系统音色（ID 以 `_v4` 结尾，默认 `longanhuan_v4`）与独立声音复刻，沿用北京地域百炼 API Key，按 1.4 元/万字符计费（1 个汉字计 2 个字符，以官方账单为准），单段上限 20000 字符；并支持只有它可用的三项控制：`--lang` / `@lang`（24 种方言、7 种口音和其它语种，所有音色都支持）、`--duration`（`gen` / `preview`）与脚本里只管下一段的 `@duration`（大于 0、不超过 60 秒；仅命令行与脚本可用，工作台没有），以及正文 `<strong>词语</strong>` 重音（字幕自动去掉），其它模型使用这三项会在合成前报错。Flash 支持 68 个系统音色，Plus 支持龙安欢、龙安灵心、龙安风悦、许南川这 4 个多语种与方言旗舰系统音色，以及 Plus 独立复刻音色；三个模型均支持自然语言指令与文本内标签，但 Qwen-Audio-4 与 3.1 系列的音色和复刻音色互不通用。Plus 沿用北京地域百炼 API Key，合成按输入文本字符计费，1.4 元/万字符，以官方账单为准。工作台顶部可保存所有文本合成命令的默认模型（下拉框第一项为 `qwen-audio-4-tts · 方言、重音与时长控制`，其后为 Flash / Plus / `qwen-audio-3.1-tts-next` / `eleven_v4` / `eleven_v4_turbo` / `doubao-seed-tts-3.0`；原有模型不变，不自动切换用户的默认模型），配置位于 `~/.config/bailian-tts/settings.json`。Next 沿用 API Key，另需北京业务空间 ID（环境变量 `SFM_WORKSPACE_ID` 优先）与文字声音描述，不使用其它百炼模型的音色 ID，不上传参考录音；普通场景最长 120 秒。Qwen-Audio-4 / Flash / Plus 收藏独立保留，分别使用 `~/.config/bailian-tts/v4-favorites.txt` / `favorites.txt` / `plus-favorites.txt`；Qwen-Audio-4 不继承其它模型，Plus 文件不存在时只读继承 Flash 收藏中的旗舰系统音色，不继承 Flash 复刻音色、不落盘，保存后独立，空文件不再继承。所有文本合成命令（gen / script / preview / say）跟随默认模型；百炼声音复刻与音色管理仅对应默认 Qwen-Audio-4 / Flash / Plus，Next / Eleven / 豆包不加载或下发百炼目录与收藏，Next / Eleven 也不显示百炼录音步骤。CLI 的 voices / fav / clone 可用 --model 显式指定百炼管理目标，不改变默认合成模型；默认 Next / Eleven / 豆包且未指定目标时直接报错（clone 另支持豆包），不会静默操作 Flash。模型设置通过 `POST /settings` 保存，`GET /state` 返回当前设置。Eleven v4 使用独立的密钥和本地收藏（`elevenlabs.key`、`elevenlabs-favorites.json`，均在 `~/.config/bailian-tts/`），不修改百炼收藏；账号音色由 `GET /eleven-voices` 获取，`POST /eleven-key` 只校验并保存 Key，`POST /eleven-fav` 管理本地收藏。Eleven 音色范围在已有收藏时默认仅显示本地收藏，没有收藏时默认显示全部账号音色；用户可主动切换到全部，免费套餐筛选与音色范围取交集，刷新不改变当前范围。Eleven 选音色页与 Flash 共用左右双栏布局和列表样式：左侧提供全部、已收藏、免费套餐可试、API 需付费及资格待确认分组、搜索、性别筛选和键盘切换；行尾显示收藏序号与本次文本的试听时长。右侧是文本输入、音色名称与描述、API 资格、播放器、收藏与设为默认操作；不显示百炼指令输入。支持仅显示免费套餐可试；不以共享音色的 free_users_allowed 字段保证 API 免费调用。标注不替代模型、账号及额度校验，也不通过合成探测资格。Eleven v4 与 Turbo 共用固定 voice_id、API Key 和本地收藏；Turbo 使用官方 TTD WebSocket，一次提交全文，收齐完整音频后播放，不恢复文本分段或自动重试。Eleven v4 单独使用固定 voice_id 与文本内标签，通过 Text to Dialogue API 合成，UI 音色试听最多 200 字；中键、快捷键与选中朗读试读的上限按模型分别保存在 settings.json 的 read_limits，未配置时 1500 字，CLI 显式 --max 优先。配置安全范围为 Qwen-Audio-4 / Flash / Plus 各 1～20000、Next 1～2800、Eleven v4 / Turbo 各 1～2000、豆包 1～10000；界面按所选模型回显并校验，保存其他模型时保留已有数值。整段生成后播放，输出时长限制不变。密钥仅在本机输入、落盘权限 600，页面只显示掩码；不会自动购买、订阅或提交付费合成。「开始」负责第一次使用的引导：说明插件能做什么、检查运行环境，并把创建 API Key 这件事拆成三步；成功标准是**不懂技术的人两分钟内配好 key，且 key 不经过对话**。

「声音复刻」负责把「复刻自己的声音」这件事一次走完：准备环境 → 录音 → 复刻 → 试听 → 收藏。

「选音色」负责「从几十个音色里挑出合适的」：用同一句话逐个试听、横向比较，收藏或设为默认。成功标准是**少花几次合成就挑定音色**：同一音色同一句话只合成一次，试听过的音色在清单上留下记录。

「声音复刻」的成功标准：**一次就录出干净可用的声音**。复刻会把录音里的房间混响、底噪和过小的电平一起学进去，录音质量直接决定复刻质量，所以向导的核心价值是在提交前把录音问题拦下来，减少重录和无效复刻。

## Operating Context

- 用户坐在电脑前，可能用笔记本自带麦克风，也可能用领夹麦（如 DJI Mic）或桌面麦。
- 录音在浏览器内完成（MediaRecorder），关闭浏览器自带降噪 / 回声消除 / 自动增益以保留原始音色；也可以选择已有的录音文件。
- 复刻需要 10～30 秒等待（上传百炼临时存储 + 创建音色 + 等待可用），期间页面不能关。
- 向导由 agent 在后台启动，用户点「完成」后服务退出，agent 回到对话汇报结果。

## Capabilities and Constraints

- 单路朗读：中键、热键与 UI 停止操作共用进程间控制锁；识别 run.py / tts.py 的 say 进程并校验进程组，停止上一轮后交接播放锁，播放子进程也持有该锁，防止同时出声。正常退出清理自己的 PID，进程异常终止由操作系统释放锁。取消不保证撤销服务端已计费请求。
- 启动：`scripts/run.py` 仅依赖标准库。首次确认后在用户目录创建虚拟环境，按 requirements.txt 固定版本从阿里云镜像安装依赖；正常命令转交该环境执行，直接调用 tts.py 也会走相同检查。非交互首次缺依赖时不读取正文、不自动安装。工作台与中键无需互相常驻；ffmpeg 作为系统工具独立检查。升级旧中键入口需运行 `run.py say --install`，不改鼠标绑定。
- 录音：麦克风选择、实时电平、计时（10～20 秒最佳，5～60 秒可用）、回放与重录、选择已有文件。
- 录后检查：帧电平 p90 低于 -24 dBFS 提示音量偏小（会带回响），采样峰值 ≥ 0.98 提示削波。
- 复刻：前缀为 1～10 位字母数字；可选降噪与增强。Qwen-Audio-4 / Flash / Plus 各自创建音色，`target_model` 与合成模型强绑定；Plus 的独立复刻抗噪能力更强，各模型的复刻 ID 互不通用，切换模型需重新复刻。
- 模型界面：顶部 Qwen-Audio-4、Flash、Plus、Next、Eleven、豆包配置区严格互斥；豆包（`doubao-seed-tts-3.0`）与 Eleven 一样使用独立 Key、音色清单和收藏，不受百炼 Key gate 限制，试听台另有指令输入框；Qwen-Audio-4 / Flash / Plus 展示各自的音色与复刻，Next 隐藏音色清单、收藏与指令框，显示已保存的声音描述；Eleven 只使用 ElevenLabs Key 和音色库，不受百炼 Key gate 限制。Next / Eleven 的复刻栏以现有 gate / verdict 展示本模型说明和模型设置入口，Eleven 另提供去选音色按钮，不显示百炼录音界面。状态与关闭汇总只报告当前模型的 Key、收藏或声音描述；Eleven onboarding 按 ElevenLabs Key 判断。
- 试听：原声与复刻音色对比；可输入自定义句子（支持 `[laughing]`、`[serious]` 等标签）再合成，限当前 Qwen-Audio-4 / Flash / Plus / 豆包；其他模型调用百炼复刻管理接口直接报错。
- 豆包复刻：起名一步改为选择后付费（自己起名）或预付费（已购音色 ID）并写明各自费用；试听播放官方生成的试听音频，不触发扣费；可填写试听台词，并用「换一段台词再听」以同一段录音重新训练。后付费音色首次合成收 138 元并锁定，任何会触发它的操作（复刻页「再试一句」、选音色页试听）都先弹出确认框写明金额与不可逆，取消时明确告知没有扣费；未激活的音色在选音色页有文字标注。
- 收尾：设为默认音色 / 加入收藏 / 不收藏 / 删除并重录（删除不可恢复，需确认）；点「完成」关闭服务。
- 选音色：Qwen-Audio-4 显示 33 个系统音色（ID 以 `_v4` 结尾），Flash 显示 68 个系统音色，Plus 仅显示 4 个旗舰系统音色，不显示空系统分组；清单按分组（3.1 系列为精品中文 / 多语种与方言 / 精品英文 / 其他系统，Qwen-Audio-4 为社交陪伴 / 有声书与旁白 / 客服与助手 / 体育解说 / 英文 / 童声，外加我的复刻 / 已收藏）、性别、关键词筛选；试听句子与指令（≤100 字符，汉字计 2）对所有音色通用；Qwen-Audio-4 试听台多一个「方言与语种」下拉框（仅该模型显示，含 24 种方言、7 种口音及其它语种），目标时长不在工作台提供；键盘 ↑↓ 换音色、回车试听；收藏 / 取消收藏 / 设为默认按目标模型写 `v4-favorites.txt` / `favorites.txt` / `plus-favorites.txt`；复刻音色可删除（需确认）；没有官方样音，全部现场合成。
- API Key：先向百炼校验（免费的列出复刻音色接口），再原子写入 `~/.dashscope_key`（权限 600）；从剪贴板读取后清空剪贴板；页面与命令输出只显示掩码。未配置时「开始」每 2.5 秒查一次状态，助手在命令行保存后页面自动更新；选音色与声音复刻只显示「去配置 API Key」。
- 选中朗读：安装 `~/.local/bin/bailian-say`（显示是否指向当前插件）；OpenLogi 鼠标按键在用户确认后写入——先整份备份为 `config.toml.before-bailian-say-<时间>`，只改目标设备 bindings 段里那一个键（单行替换或追加），再用 TOML 解析复核「只有这一项变化」，不满足就不写；多行写法的按键不自动改，改给复制片段。键盘快捷键在用户确认后一键配置：用 Command Line Tools 的 `swiftc` 把 `scripts/hotkey_helper.swift` 编译为 `~/Library/Application Support/bailian-tts/百炼朗读助手.app`（ad-hoc 签名，源码哈希不变就不重编，避免辅助功能授权失效），写入 LaunchAgent `com.legdonkey.bailian-tts.hotkey` 开机启动。小助手用 `RegisterEventHotKey` 注册 ⌃⌥⌘ + 用户选的字母（不经过前台 App，Orca、终端里也有效；已被系统服务占用的组合拒绝），按下后等修饰键松开，走鼠标中键同一流程：`bailian-say --save --hotkey` → 模拟 Cmd+C → `bailian-say --clipboard`。模拟按键需要辅助功能权限，小助手首次启动弹系统提示，并把「已注册 / 已授权」写入状态文件供页面显示；可一键移除。macOS「服务」快捷键要靠前台 App 转交，Orca 里不可靠，不再使用。试读走真实的 `bailian-say` 路径，且用按键触发时的短 PATH（`/usr/bin:/bin:/usr/sbin:/sbin`）、不带终端环境变量；同一环境里运行 `bailian-say --check` 亮「按键运行环境」灯（ffmpeg、afplay、依赖、key）；按键工作流第 1 步写一行「按键触发」日志，页面据此亮「收到按键」灯（覆盖 OpenLogi 运行、已加载配置、辅助功能权限）；显示 `~/Library/Logs/bailian-tts-say.log` 最后几行。
- 接口：`GET /say-state`、`POST /say-install`、`POST /say-bind`（`{device, button}`）、`POST /say-hotkey`（`{action: install, key}`、`{action: remove}` 或 `{action: settings}` 打开辅助功能设置）、`POST /say-try`、`POST /say-stop`；以及 `GET /state`、`GET /key`、`POST /key`（`{key}` 或 `{clipboard: true}`）、`GET /mine`、`POST /say`、`POST /fav`（`action` 为 `add` / `rm` / `default`）、`POST /clone`（请求体为音频，query 带 `prefix`、`denoise`）、`POST /delete`、`POST /done`、`GET /audio`，全部带 `?t=<token>`。
- 开始页提供 11 条「自然语言需求 → AI 命令 / 操作」使用案例，说明全局模型适用范围、模型专属音色管理、收费与删除边界；帮助区只导航，不自动执行命令。
- 界面语言为简体中文。

## Brand Commitments

无绑定的视觉品牌。插件 README banner 的风格不约束本页面。

## Evidence on Hand

- 朗读文案（约 15 秒）已在页面中给出。
- 不存在用户评价、使用数据或案例，不得虚构。

## Product Principles

1. 录音质量先于流程速度：宁可在提交前多拦一次，也不要让用户拿到一个带回响的音色。
2. 给不懂技术的人写：每一步都说清楚该做什么、为什么，技术数值只作为辅助信息。
3. 每个结果都可撤回：不满意可以删除重录，删除前必须确认。
4. 每一栏只做一件事：「开始」只管引导与配置，「选音色」只管挑选和管理音色，「声音复刻」不引入与复刻无关的功能，「选中朗读」只管配置与试读朗读入口；四栏共用一个服务，收藏按模型隔离，栏间切换不丢进度。
5. 密钥不过对话：key 只经剪贴板或页面输入框进入本机文件，助手不读取、不打印完整 key。

## Accessibility & Inclusion

需满足 WCAG AA 对比度；操作需可用键盘完成；状态变化（录音中、复刻中、出错）要有文字说明，不只靠颜色。
