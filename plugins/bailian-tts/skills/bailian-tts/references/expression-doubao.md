# Doubao-Seed-TTS-3.0 的表达控制

默认模型是 `doubao-seed-tts-3.0` 时读本文件。标签和指令的写法只对豆包有效，不要用到其它模型上。

内容来自官方文档在 2026-12-04 的版本：[音频情感标签最佳实践](https://docs.volcengine.com/docs/doubao-voice/audio-emotion-tag-inline-best-practices)、[单向流式 HTTP 接口](https://docs.volcengine.com/docs/doubao-voice/seed-tts-3-0-http-streaming)、[语音指令与标签](https://docs.volcengine.com/docs/doubao-voice/doubao-text-to-speech-20-capability-introduction)。

## 能用的手段

| 手段 | 写法 | 作用范围 |
| --- | --- | --- |
| 表达指令 | `--instruct "…"`，脚本里 `@instruct …` | 整段。脚本里对之后各段一直有效，`@instruct` 留空清除 |
| 预设情绪 | `--emotion neutral/happy/angry/sad/surprised/fearful/disgusted` | 整条命令。只对没有指令的段生效，会拼成「用开心的语气说话。」 |
| 语速 | `--rate 0.5-2.0`，脚本里 `@rate …` | 整段 |
| 音高、音量 | `--pitch 0.5-2.0`、`--volume 0-100` | 整条命令 |
| 文本内标签 | 正文里写 `[happy]`、`[sighs]` | 控制类管到下一个控制类标签为止，副语言类只在当前位置插入一个声音 |

`--pitch` 和 `--volume` 沿用百炼的取值，脚本换算成豆包接口的单位后发送：

| 命令行 | 豆包接口 | 换算 |
| --- | --- | --- |
| `--pitch` 0.5～2.0，默认 1.0 | `pitch` -12～12 的整数，默认 0 | 按半音换算并取整：2.0 是 +12（高一个八度），0.5 是 -12，1.5 是 +7。约 1.06 倍才够 1 个半音，更小的改动不起作用 |
| `--volume` 0～100，默认 50 | `volume` 0.5～2.0 倍，默认 1.0 | 100 是 2 倍，75 是 1.41 倍，25 是 0.71 倍，0 是 0.5 倍。豆包最低只到一半音量，0 不是静音 |

这两个参数对整条命令生效，不能逐段改。段内的局部变化用 `[low pitch]`、`[quiet]` 这类标签。

## 表达指令

- 用一句自然语言描述整体的情绪、语气和节奏。本技能限制 100 字符，汉字计 2。
- 官方示例：「温柔自然」「用低沉沙哑的语气、带着沧桑与绝望地说」「用试探性的犹豫、带点害羞又藏着温柔期待的语气说」。
- 指令只走 `--instruct` / `@instruct`，不要写进正文。2.0 模型把指令写成 `[#…]` 放在正文开头，3.0 不用这种写法。
- 指令定整段的基调，标签处理段内的局部变化。两者可以同时用，不要让它们互相矛盾。

## 标签清单

只能用下面 82 个，写法要完全一致，用英文方括号。官方也接受对应的中文标签（如 `[开心]`），本技能统一用英文。

### 控制类（54 个）

改变其后文本的情绪、音高、音量、语速或发声方式。

| 类别 | 标签 |
| --- | --- |
| 正面情绪 | `[happy]` 开心、`[excited]` 兴奋、`[confident]` 自信、`[curious]` 好奇 |
| 负面情绪 | `[sad]` 伤心、`[distressed]` 心理痛苦、`[angry]` 生气、`[disgusted]` 厌恶、`[disappointed]` 失望、`[hopeless]` 无望、`[desperate]` 急切无助、`[frustrated]` 挫败、`[bored]` 无聊 |
| 紧张与惊讶 | `[nervous]` 紧张、`[fearful]` 恐惧、`[panicked]` 恐慌、`[surprised]` 惊讶、`[worried]` 担心、`[embarrassed]` 尴尬、`[guilty]` 愧疚、`[puzzled]` 疑惑、`[thoughtful]` 若有所思 |
| 态度 | `[serious]` 严肃、`[commanding]` 命令、`[pleading]` 恳求、`[reassuring]` 安抚、`[sarcastic]` 讽刺、`[sympathetic]` 同情、`[indifferent]` 冷漠 |
| 音高 | `[very low pitch]` 很低、`[low pitch]` 低、`[high pitch]` 高、`[very high pitch]` 很高 |
| 语速 | `[very slow]` 很慢、`[slow]` 慢、`[fast]` 快、`[very fast]` 很快、`[hurried]` 急促 |
| 音量 | `[very quiet]` 极低、`[quiet]` 低、`[loud]` 高、`[very loud]` 极高 |
| 发声方式 | `[whispering]` 耳语、`[soft]` 轻柔、`[shouting]` 大喊、`[muttering]` 咕哝、`[stammering]` 结巴 |
| 身体状态 | `[weak]` 无力、`[tired]` 疲惫、`[in pain]` 疼痛中说话、`[panting]` 边喘气边说、`[trembling]` 声音颤抖 |
| 边说边发声 | `[laughing]` 边笑边说、`[crying]` 边哭边说 |

### 副语言类（28 个）

在标签所在位置插入一个非言语的人声。

| 类别 | 标签 |
| --- | --- |
| 笑 | `[laughs]` 笑声、`[chuckles]` 轻笑、`[giggles]` 咯咯笑、`[laughing hysterically]` 失控狂笑 |
| 哭 | `[whimpers]` 呜咽、`[cries]` 哭声、`[sobs]` 抽泣、`[wails]` 嚎哭 |
| 呼吸 | `[inhales]` 吸气、`[inhales deeply]` 深吸气、`[gasps]` 倒吸气、`[exhales]` 呼气、`[exhales sharply]` 急促呼气、`[sighs]` 叹气、`[pants]` 喘息、`[wheezing]` 喘鸣 |
| 喉鼻口 | `[clears throat]` 清嗓、`[coughs]` 咳嗽、`[sniffs]` 抽鼻子、`[sneezes]` 打喷嚏、`[smacks lips]` 咂嘴、`[clicks tongue]` 啧舌、`[yawns]` 打哈欠、`[swallows]` 吞咽 |
| 其它 | `[screams]` 尖叫、`[scoffs]` 轻蔑哼声、`[grunts]` 闷哼、`[groans]` 呻吟 |

## 写法规则

- 标签放在意思相符的句子上才明显。实测在中性句子上，`[curious]`、`[serious]`、`[reassuring]`、`[sarcastic]` 等听不出来；换成内容相符的句子复测 15 个，除 `[indifferent]` 外都能分辨。
- 预设情绪 `--emotion` 偏弱，厌恶、难过几乎听不出来。优先用 `[angry]`、`[sad]`、`[surprised]` 这类标签。
- 意思相近的标签听感差不多，不用反复比较：`[tired]`、`[bored]`、`[hopeless]` 都是有气无力，`[laughs]`、`[chuckles]`、`[giggles]` 都是短笑。`[cries]` 实测听起来像短笑，`[sneezes]` 像急促的喘气，需要哭声用 `[sobs]`。
- 方言音色念书面语时仍像普通话，要把文案写成方言的说法才有口音，加方言指令没有用。
- 控制类标签紧贴在它要控制的那句话前面。同一句最多一个，表达真的变了才换下一个。
- 情绪转折处要换标签。`[sad]原以为这次没机会了。[happy]刚收到通知，我们入选了！` 比只在开头写一个 `[sad]` 好。
- 副语言标签不要和拟声词重复。写 `[laughs]这个主意太好了！`，不要写 `[laughs]哈哈哈，这个主意太好了！`。
- 情绪和副语言可以组合：`[happy]这个主意太好了！[laughs]我们今晚就试试。`
- 不要自造标签。清单外的方括号内容会被服务端删掉，不读出来，也不产生效果。
- 只认英文方括号，不能嵌套，不能和 Markdown 语法套在一起。正文里的 Markdown 链接写法 `[文字](地址)` 会被破坏。
- 正文较长时服务端会自动分轮合成，控制类标签对后面的轮次几乎不起作用。一段很长又要保持同一种表达时，拆成几行，每行开头重写标签，或改用 `@instruct`。
- 标签不要照搬百炼的写法，常见差别：

| 想要的效果 | 豆包 | 百炼 3.1 Flash / 3.1 Plus |
| --- | --- | --- |
| 插入一声笑 | `[laughs]` | `[laughing]` |
| 边笑边说 | `[laughing]` | 没有对应标签 |
| 耳语 | `[whispering]` | `[whispers]` |
| 很慢 | `[very slow]` | `[very slowly]` |
| 叹气 | `[sighs]` | `[sighing]` |
| 倒吸气 | `[gasps]` | `[gasp]` |
| 咳嗽 | `[coughs]` | `[cough]` |

## 脚本示例

```text
# 产品发布旁白
@instruct 沉稳自信的讲述，语速适中
过去一年，我们把启动时间缩短了一半。
[serious]但真正的难题不在速度。
@rate 0.9
[thoughtful]它在于，用户根本不该等待。
@rate
[excited]所以今天，我们带来了全新的架构。
```
