# Qwen-Audio-4 的表达控制

默认模型是 `qwen-audio-4-tts` 时读本文件。参数总表在 SKILL.md，这里只写用法细节。官方文档：[语音合成](https://help.aliyun.com/zh/model-studio/qwen-tts)、[音色列表](https://help.aliyun.com/zh/model-studio/qwen-audio-tts-voice-list)。

## 音色

33 个系统音色，ID 以 `_v4` 结尾，区分大小写，都支持指令、标签和全部语种方言。用 `run.py voices` 查看，可加 `--gender`、`--scene`。分组：社交陪伴、有声书与旁白、客服与助手、体育解说、英文、童声。没有收藏时默认用 `longanhuan_v4`（龙安欢，女）。数据在 [voices.json](voices.json)。

## 指令

- 任意自然语言，上限 100 字符：汉字计 2，其它计 1，超长直接报错。
- 可以组合性别、年龄、音调、语速、情感、用途。描述声音特质，不模仿具体人物。
- 示例：「沉稳的中年女声，语速偏慢，适合新闻播报」「年轻活泼的女声，语速较快，语调上扬，适合介绍时尚产品」。
- 方言不写进指令，用 `--lang`。

## 标签清单

只能用下面 30 个，写法要完全一致。

**控制类（23 个）**，作用于其后所有文本，直到下一个控制类标签，或长句被服务端自动切分为止：

`[sad]` 悲伤、`[amazed]` 惊叹、`[angry]` 愤怒、`[excited]` 兴奋、`[sarcastic]` 讽刺、`[curious]` 好奇、`[bored]` 无聊、`[tired]` 疲惫、`[scornful]` 轻蔑、`[panicked]` 恐慌、`[mischievously]` 调皮、`[empathetic]` 共情、`[reluctantly]` 不情愿、`[serious]` 严肃、`[crying]` 哭泣、`[trembling]` 颤抖、`[whispers]` 耳语、`[asmr]` 轻柔耳语、`[shouting]` 大喊、`[deep and loud shouting]` 深沉大声呐喊、`[like dracula]` 低沉阴森、`[very slowly]` 非常缓慢、`[very fast]` 非常快速

**富语言类（7 个）**，在当前位置插入一段拟声，不影响前后的情感：

`[laughing]` 大笑、`[giggles]` 咯咯笑、`[sighing]` 叹息、`[gasp]` 倒吸一口气、`[cough]` 咳嗽、`[clears throat]` 清嗓、`[snorts]` 哼声

示例：`[serious]请注意安全事项。[excited]好了，现在让我们开始吧！[laughing]`

## 写法规则

- **不要用 `--pitch`。** 实测只设音高时语速会跟着变（1.2 时长约为 70%，0.75 约为 1.8 倍），同时设 `--rate` 则音高失效。要低沉或明亮，写进指令或换音色。
- `[bored]`、`[tired]`、`[reluctantly]` 听感接近，`[asmr]` 和 `[whispers]` 接近，选意思最贴的一个。
- 语速小幅调整用 `@rate`；`[very slowly]`、`[very fast]` 只有「非常」一档。
- `--emotion` 可用 `neutral / happy / angry / sad / surprised / fearful / disgusted`，对整条命令里没有指令的段生效。

## 重音

`<strong>词语</strong>`，成对、不嵌套。标在真正形成对比或决定意思的词上，一段最多一两处。可以和标签一起用：`[serious]截止时间是<strong>周五</strong>，不是下周一。`

## 目标时长

`gen` / `preview` 用 `--duration 6`，脚本里用 `@duration 6`（只管下一段）。大于 0、不超过 60 秒，宜为自然时长的 0.5～2 倍，超出容易失真。不确定自然时长时先合成一次看。实测误差约 0.1 秒。和 `@rate` 同时用时，最终时长约为目标时长除以语速，一般只用一个。

目标时长比自然时长长很多时，模型可能照常语速念完，再在末尾补空白。想让人声铺满，同时加「一字一顿，慢慢说」一类的指令。实测一句目标 4 秒：不加指令，人声 2.9 秒就说完；加了以后说到约 3.65 秒。

## 方言与语种

`--lang zh-sh`，脚本里 `@lang zh-sh`（之后各段有效，留空回到命令行的设置）。代码用 `run.py voices` 查看，其它语言的在 voices.json 的 `languages`。

2027-01-02 实测（每种一到三句，由 Codex 辨认，可能有误，重要内容请懂这种方言的人听）：

| 效果 | 方言 |
| --- | --- |
| 清楚 | 上海话 `zh-sh`、苏州话 `zh-sz`、杭州话 `zh-hz`、四川话 `zh-sc`、重庆话 `zh-cq`、湖南话 `zh-hn`、陕西话 `zh-sx`、广东话 `zh-yue`、香港粤语 `zh-yue-hk` |
| 有口音，但较轻或地区特征不准 | 河南、济南、青岛、山西、云南、安徽、湖北、江西、甘肃、宁夏、温州、闽南话，广西和香港口音 |
| 基本是普通话，或时有时无 | 东北、天津、河北、南京话，台湾和 ABC 口音 |

- 用户要最后一行那几种时，先说明效果有限，再试听一句。
- **方言会改掉部分用词，字幕不会跟着变**：上海话说「今朝」「阿拉」「侬」，四川话把「的」念成「嘞」。需要一致时，请用户确认后手动改字幕。
- 广东话逐字念书面语会生硬，想要口语就请用户把文案写成粤语。
- 美式、英式英语和日语、法语、西班牙语实测发音自然。

```text
@instruct 亲切自然的女声，像在和朋友聊天
@duration 4
新版本的启动时间，<strong>缩短了一半</strong>。
@lang zh-sc
[excited]走嘛，今天去吃火锅！
@lang
回到普通话，继续往下讲。
```
