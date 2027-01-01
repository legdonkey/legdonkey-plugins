# 百炼 Qwen-Audio-4 / Flash / Plus 的表达控制

默认模型是 `qwen-audio-4-tts`、`qwen-audio-3.1-tts-flash` 或 `qwen-audio-3.1-tts-plus` 时读本文件。标签的写法只对这三个模型有效，不要用到其它模型上。

官方文档：https://help.aliyun.com/zh/model-studio/realtime-tts-user-guide 、https://help.aliyun.com/zh/model-studio/qwen-tts

## 能用的手段

| 手段 | 写法 | 作用范围 |
| --- | --- | --- |
| 指令 | `--instruct "…"`，脚本里 `@instruct …` | 整段。脚本里对之后各段一直有效，`@instruct` 留空清除 |
| 预设情绪 | `--emotion neutral/happy/angry/sad/surprised/fearful/disgusted` | 整条命令。只对没有指令的段生效，会拼成「用开心的语气说话。」 |
| 语速 | `--rate 0.5-2.0`，脚本里 `@rate …` | 整段 |
| 音高、音量 | `--pitch 0.5-2.0`、`--volume 0-100` | 整条命令 |
| 文本内标签 | 正文里写 `[excited]`、`[sighing]` | 控制类管到下一个控制类标签为止，富语言类只在当前位置插入一个声音 |
| 语种与方言（仅 Qwen-Audio-4） | `--lang zh-sh`，脚本里 `@lang …` | 整段。脚本里对之后各段一直有效，留空回到命令行的 `--lang` |
| 目标时长（仅 Qwen-Audio-4） | `gen` / `preview` 用 `--duration 6`，脚本里 `@duration 6` | 整段。脚本里只管紧接着的那一段 |
| 重音（仅 Qwen-Audio-4） | 正文里写 `<strong>词语</strong>` | 标记内的词 |

## 指令

- 系统音色和复刻音色都接受任意自然语言，不需要固定句式。
- 上限 100 字符：汉字（含繁体、日文汉字、韩文汉字）计 2，其它字符（标点、字母、数字、假名、谚文）计 1。超长时脚本直接报错。
- 写具体的声音特征，不写主观评价：「低沉」「语速偏快」有效，「好听」无效。可以组合多个维度：性别、年龄、音调、语速、情感、用途。描述声音特质，不模仿具体人物。
- 示例：「沉稳的中年女声，语速偏慢，适合新闻播报」「年轻活泼的女声，语速较快，语调上扬，适合介绍时尚产品」。
- Flash / Plus 的方言也用指令：「请用河南话表达。」只对多语种与方言组的 4 个音色有效。
- Qwen-Audio-4 的方言、口音和语种用 `--lang` / `@lang`，不写进指令。所有音色都支持。

## 标签清单

只能用下面 30 个，写法要完全一致。

**控制类（23 个）**，作用于其后所有文本，直到下一个控制类标签，或长句被服务端自动切分为止：

`[sad]` 悲伤、`[amazed]` 惊叹、`[angry]` 愤怒、`[excited]` 兴奋、`[sarcastic]` 讽刺、`[curious]` 好奇、`[bored]` 无聊、`[tired]` 疲惫、`[scornful]` 轻蔑、`[panicked]` 恐慌、`[mischievously]` 调皮、`[empathetic]` 共情、`[reluctantly]` 不情愿、`[serious]` 严肃、`[crying]` 哭泣、`[trembling]` 颤抖、`[whispers]` 耳语、`[asmr]` 轻柔耳语、`[shouting]` 大喊、`[deep and loud shouting]` 深沉大声呐喊、`[like dracula]` 低沉阴森、`[very slowly]` 非常缓慢、`[very fast]` 非常快速

**富语言类（7 个）**，在当前位置插入一段拟声，不影响前后的情感：

`[laughing]` 大笑、`[giggles]` 咯咯笑、`[sighing]` 叹息、`[gasp]` 倒吸一口气、`[cough]` 咳嗽、`[clears throat]` 清嗓、`[snorts]` 哼声

示例：`[serious]请注意安全事项。[excited]好了，现在让我们开始吧！[laughing]`

## 写法规则

- 语速的小幅调整用 `@rate`。`[very slowly]` 和 `[very fast]` 只有「非常」一档，适合明显的放慢或加快。
- 标签不要照搬豆包的写法。两家的拼写不同（百炼 `[whispers]`、`[sighing]`、`[very slowly]`，豆包 `[whispering]`、`[sighs]`、`[very slow]`），同一个 `[laughing]` 在百炼是插入一声大笑，在豆包是边笑边说。
- 三个模型的标签相同。Qwen-Audio-4 只能用 `_v4` 音色和它自己的复刻音色；Plus 只能用 4 个旗舰系统音色和 Plus 自己的复刻音色。

## Qwen-Audio-4 的重音、时长和方言

- **重音**：标在一句话里真正形成对比或决定意思的词上，一段最多一两处。标记要成对，不能嵌套。和标签可以同时用：`[serious]截止时间是<strong>周五</strong>，不是下周一。`
- **目标时长**：用于对齐画面。取值大于 0、不超过 60 秒，宜为自然朗读时长的 0.5～2 倍。不确定自然时长时先不设、合成一次看时长。实测误差约 0.1 秒。与 `@rate` 同时用时，最终时长约为目标时长除以语速，一般只用其中一个。
- **方言**：常用代码有 `zh-yue` 广东话、`zh-sh` 上海话、`zh-sc` 四川话、`zh-cq` 重庆话、`zh-ne` 东北话、`zh-ha` 河南话、`zh-sx` 陕西话、`zh-nan` 闽南话、`zh-tj` 天津话、`zh-cmn-tw` 台湾口音普通话。完整清单在 [voices-v4.json](voices-v4.json) 的 `languages`。

```text
@instruct 亲切自然的女声，像在和朋友聊天
@duration 4
新版本的启动时间，<strong>缩短了一半</strong>。
@lang zh-sc
[excited]走嘛，今天去吃火锅！
@lang
回到普通话，继续往下讲。
```

## 脚本示例

```text
# 产品发布旁白
@instruct 沉稳自信的女声，语速适中
过去一年，我们把启动时间缩短了一半。
[serious]但真正的难题不在速度。
@rate 0.9
它在于，用户根本不该等待。
@rate
[excited]所以今天，我们带来了全新的架构。
```
