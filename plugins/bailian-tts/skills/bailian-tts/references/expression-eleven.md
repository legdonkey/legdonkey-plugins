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

## 标点和文本结构

- 省略号 `…` 增加停顿和分量。
- 普通标点决定自然的节奏。想放慢就写短句、多断句；想连贯就少断句。
- 英文单词全大写表示强调，如 `It was a VERY long day`。中文没有大小写，强调靠标签或把要强调的词单独成句。
- 没有语速参数，节奏写进标签，如 `[Quiet, measured narration]`、`[Quick, light, playful pace]`。

## 用在脚本里

- `script` 每行是一次独立的请求，行首的标签只管这一行。每行都要按需重写。
- 长篇旁白的官方示例是每个段落开头放一个描述性标签定调，段内不再加。
- 标签计入单段 2000 字符的本地长度限制。

```text
# 产品发布旁白
[Calm, confident narration] 过去一年，我们把启动时间缩短了一半。
[Serious, slower] 但真正的难题不在速度…… 它在于，用户根本不该等待。
[Gradually building energy] 所以今天，我们带来了全新的架构。
```
