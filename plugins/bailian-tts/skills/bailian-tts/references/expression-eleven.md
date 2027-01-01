# Eleven v4 / Eleven v4 Turbo 的表达控制

默认模型是 `eleven_v4` 或 `eleven_v4_turbo` 时读本文件。写法只对这两个模型有效，不要用到其它模型上。

内容来自官方文档在 2026-12-04 的版本：[Eleven v4](https://elevenlabs.io/docs/overview/capabilities/text-to-speech/eleven-v4)、[Prompting Eleven v4](https://elevenlabs.io/docs/overview/capabilities/text-to-speech/best-practices)。

## 能用的手段

只有两种，都写在正文里：

- **音频标签**：英文方括号里的一小段英文描述。
- **标点和文本结构**：省略号、分行、句子长短。

`--instruct` / `--emotion` / `--pitch` / `@instruct` 和非默认的 `--rate` / `--volume` / `@rate` 都会在合成前报错。官方说明 v4 没有语速和风格参数，也不支持 SSML。

## 音频标签

v4 的标签没有固定清单。方括号里写英文描述，模型按意思理解，所以既可以用单词，也可以用短语。

- **表达方式**：`[whispers]`、`[sarcastic]`、`[curious]`、`[excited]`、`[crying]`、`[mischievously]`
- **人声事件**：`[laughs]`、`[laughs harder]`、`[starts laughing]`、`[sighs]`、`[exhales]`、`[snorts]`、`[wheezing]`、`[swallows]`、`[gulps]`
- **自由描述**：`[Quiet, measured narration]`、`[Gradually building energy]`、`[Quick, light, playful pace]`、`[Low, steady voice, restrained urgency]`、`[Softening, reflective]`、`[Warm, conversational tone, faint amusement]`
- **停顿**：`[Brief pause]`，或 `[Pause, dry amusement]` 这样把停顿和接下来的语气写在一起
- **音效**：`[applause]`、`[gunshot]`、`[explosion]`、`[clapping]`。模型会生成对应的声音，旁白里一般不用
- **实验性**：`[strong French accent]`、`[sings]`。官方说明这类标签在不同音色上不稳定

官方给的写法建议：

- 描述要明确指向人声。模型同时会生成说话方式和音效，写得含糊时标签可能被当成音效。写 `[low, gravelly voice]`，不要写可能被理解成声音事件的词。
- 标签要和音色的性格相符。沉静的音色喊不出来，亢奋的音色也很难耳语。音色的原始录音里有过的表达方式，更容易做出来。
- 官方说明标签目前不保证每次都按指示执行，重要的段落要试听。

## 中文实测：防止重复念字

2027-01-02 用中文实测，标签可能让模型把一句话念重，或多出听不懂的音。例如 `[Soft, calm voice, slowing down] 一键开启，世界瞬间安静。` 在 v4 上合成 9 次，有 8 次把「一键开启」念了两遍或多出怪音，Turbo 也出现过；去掉标签后时长都正常。

- **不写放慢类标签**：`slower`、`slowing down`。想慢一点就多断句，或让用户在剪辑里调。
- **短句不加标签。** 十来个字以内的句子优先保持原样，或并进相邻的一行。
- **合成后查每段时长**：念重的段落会明显变长（上例从 3.2 秒变成 5 秒以上）。发现后去掉标签重新合成。
- **描述性短语比单词稳定。** `[Warm, conversational tone, faint amusement]` 这类在中性句子上也听得出来；`[curious]`、`[mischievously]`、`[sarcastic]` 要配意思相符的句子，`[sarcastic]` 在 v4 上仍不明显。
- **对中文基本没有效果**：`[strong French accent]`；`[sings]` 只是语调起伏大一些，不是唱歌。
- **停顿用 `[Brief pause]`**：实测停顿从约 0.5 秒增加到 0.7～0.8 秒。省略号对中文停顿的影响很小。
- 不要短时间内密集提交。并发请求可能触发账号风控，返回要求升级套餐的错误。

## 标点和文本结构

- 省略号 `…` 增加停顿和分量（官方说明，中文里不明显）。
- 普通标点决定自然的节奏。想放慢就写短句、多断句；想连贯就少断句。
- 英文单词全大写表示强调，如 `It was a VERY long day`。中文没有大小写，强调靠标签或把要强调的词单独成句。
- 没有语速参数，节奏写进标签（不要写放慢类，见上文），如 `[Quiet, measured narration]`、`[Quick, light, playful pace]`。

## 用在脚本里

- `script` 每行是一次独立的请求，行首的标签只管这一行。每行都要按需重写。
- 长篇旁白的官方示例是每个段落开头放一个描述性标签定调，段内不再加。
- 标签计入单段 2000 字符的本地长度限制。

```text
# 产品发布旁白
[Calm, confident narration] 过去一年，我们把启动时间缩短了一半。
[Serious, firm voice] 但真正的难题不在速度，它在于，用户根本不该等待。
[Gradually building energy] 所以今天，我们带来了全新的架构。
```
