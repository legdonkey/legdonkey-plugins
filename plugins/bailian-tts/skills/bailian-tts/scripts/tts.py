#!/usr/bin/env python3
"""语音合成工作台(文本合成跟随默认模型；百炼音色管理与复刻支持 Flash / Plus / Qwen-Audio-4)。

- voices:  列出系统音色(与官方对齐);--mine 列出账号下全部复刻音色,标出哪些本模型可用
- preview: 合成一句并播放(试听)
- gen:     合成整段并保存 wav(规范化 + 时长)
- script:  按脚本逐段生成 wav,并输出 manifest.json、subtitles.srt 与拼接好的 all.wav
- clone:   用本地录音(自动转码、上传百炼临时存储)或公网 URL 复刻音色
- delete:  删除一个复刻音色
- fav:     管理收藏音色;未指定 -v 时默认用收藏的第 1 个
- status:  检查运行环境与 API key(不联网);未配置 key 时提示打开引导页
- ui:      打开本地配音工作台:开始(配置 API key、功能介绍)、选音色、声音复刻在同一个页面
           clone-ui / pick-ui 是它的别名,分别直接打开声音复刻 / 选音色
- say:     朗读选中文本(macOS):配合鼠标按键或快捷键,整段合成后播放,再次触发即打断

指令(instruction):任意自然语言,≤100 字符(汉字计 2),系统音色与复刻音色都支持。
文本内可直接嵌入 [excited]、[laughing] 等情感/富语言标签。
qwen-audio-4-tts 另支持 --lang(语种、方言、口音)、--duration(目标时长)和文本内 <strong> 重音标记。

API key:环境变量 DASHSCOPE_API_KEY → 文件 ~/.dashscope_key(权限 600,可在工作台「开始」页校验后保存)。
依赖:dashscope、ffmpeg、afplay(macOS 播放)。
"""
import argparse, json, os, re, subprocess, sys, tempfile, time, wave
from contextlib import contextmanager, redirect_stderr, redirect_stdout
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import doubao_api as doubao
import elevenlabs_api as eleven

MODEL = "qwen-audio-3.1-tts-flash"
PLUS_MODEL = "qwen-audio-3.1-tts-plus"
V4_MODEL = "qwen-audio-4-tts"
BAILIAN_VOICE_MODELS = (MODEL, PLUS_MODEL, V4_MODEL)
NEXT_MODEL = "qwen-audio-3.1-tts-next"
READ_LIMIT_CAPS = {MODEL: 20000, PLUS_MODEL: 20000, V4_MODEL: 20000, NEXT_MODEL: 2800, eleven.MODEL: 2000,
                   eleven.TURBO_MODEL: 2000, doubao.MODEL: doubao.TEXT_LIMIT}
DEFAULT_READ_LIMIT = 1500
SETTINGS_PATH = os.path.expanduser("~/.config/bailian-tts/settings.json")
UI_PORT_PATH = os.path.expanduser("~/.config/bailian-tts/ui-port")
DEFAULT_VOICE = "longanhuan_v3.1"
V4_DEFAULT_VOICE = "longanhuan_v4"
V4_MAX_DURATION = 60  # 目标时长上限(秒)
DEFAULT_SAMPLE = "这次活动的效果，真是出乎我的意料。"
EMOTION_ZH = {"neutral": "平静", "happy": "开心", "angry": "生气", "sad": "难过",
              "surprised": "惊讶", "fearful": "害怕", "disgusted": "厌恶"}
INSTRUCTION_LIMIT = 100
CLONE_LANGS = ["zh", "en", "fr", "de", "ja", "ko", "ru", "pt", "th", "id", "vi", "it", "es", "ms", "fil", "ar"]
TAG = re.compile(r"\[[^\[\]]*\]")
STRONG = re.compile(r"</?strong>")

_CATALOG_PATH = os.path.join(os.path.dirname(__file__), "..", "references", "voices.json")
_V4_CATALOG_PATH = os.path.join(os.path.dirname(__file__), "..", "references", "voices-v4.json")
FAV_PATH = os.path.expanduser("~/.config/bailian-tts/favorites.txt")
PLUS_FAV_PATH = os.path.expanduser("~/.config/bailian-tts/plus-favorites.txt")
V4_FAV_PATH = os.path.expanduser("~/.config/bailian-tts/v4-favorites.txt")
KEY_PATH = os.path.expanduser("~/.dashscope_key")
KEY_CONSOLE = "https://bailian.console.aliyun.com/cn-beijing/model/settings/api-key"


def load_settings():
    settings = {"model": MODEL, "workspace_id": "", "description": "沉稳知性的女声，语速适中"}
    if os.path.exists(SETTINGS_PATH):
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            settings.update(json.load(f))
    settings["read_limits"] = {**dict.fromkeys(READ_LIMIT_CAPS, DEFAULT_READ_LIMIT), **settings.get("read_limits", {})}
    settings["workspace_id"] = os.environ.get("SFM_WORKSPACE_ID") or settings["workspace_id"]
    return settings


def save_settings(data):
    settings = {k: str(data.get(k, "")).strip() for k in ("model", "workspace_id", "description")}
    if settings["model"] not in READ_LIMIT_CAPS:
        raise ValueError("不支持的模型")
    if settings["workspace_id"] and not re.fullmatch(r"[A-Za-z0-9-]{1,100}", settings["workspace_id"]):
        raise ValueError("业务空间 ID 只能包含字母、数字和连字符，不要填写完整 URL")
    if len(settings["description"]) > 100:
        raise ValueError("声音描述不能超过 100 字")
    if settings["model"] == NEXT_MODEL and not (settings["workspace_id"] and settings["description"]):
        raise ValueError("使用 Next 请先填写业务空间 ID 和声音描述")
    updates = data.get("read_limits", {})
    if not isinstance(updates, dict) or any(model not in READ_LIMIT_CAPS for model in updates):
        raise ValueError("朗读字数配置必须按已支持的模型填写")
    limits = {**load_settings()["read_limits"], **updates}
    for model, limit in limits.items():
        if type(limit) is not int or not 1 <= limit <= READ_LIMIT_CAPS[model]:
            raise ValueError(f"{model} 朗读上限必须是 1～{READ_LIMIT_CAPS[model]} 的整数")
    settings["read_limits"] = limits
    os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(SETTINGS_PATH))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False)
        os.replace(tmp, SETTINGS_PATH)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return load_settings()


def synth_next(text, settings, rate=1.0, volume=50):
    """Next 只使用文字描述声音，不传 Flash 音色 ID。"""
    import urllib.request, urllib.error
    workspace = settings["workspace_id"]
    if not re.fullmatch(r"[A-Za-z0-9-]{1,100}", workspace):
        raise ValueError("请在 UI 中配置 Next 的业务空间 ID")
    prompt = f"{settings['description']}。只朗读以下文本，不加开场白、配乐或音效：\n{text}"
    if len(prompt) > 3000:
        raise ValueError("Next 的声音描述与正文合计不能超过 3000 字符")
    endpoint = f"https://{workspace}.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer"
    payload = {"model": NEXT_MODEL, "input": {"text_prompt": prompt, "format": "wav",
               "sample_rate": 24000, "channels": 1, "rate": _clamp(rate, 0.5, 2.0),
               "volume": int(_clamp(volume, 0, 100))}}
    req = urllib.request.Request(endpoint, data=json.dumps(payload).encode(),
                                 headers={"Authorization": f"Bearer {get_key()}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as response:
            result = json.load(response)
    except urllib.error.HTTPError as e:
        try:
            with e:
                error = json.loads(e.read(16384))
            if not isinstance(error, dict):
                error = {}
        except (ValueError, UnicodeError):
            error = {}
        details = "；".join(str(error[k]) for k in ("code", "message", "request_id") if error.get(k))
        # 服务端可能回显请求内容；错误提示不暴露 Key 或签名下载链接。
        authorization = req.get_header("Authorization") or ""
        if authorization.startswith("Bearer "):
            details = details.replace(authorization[7:], "[已隐藏 Key]")
        details = re.sub(r"https?://[^\s；]+", "[已隐藏 URL]", details)[:800]
        raise ValueError(f"Next 请求失败（HTTP {e.code}）：{details or '服务端未提供错误详情'}") from None
    audio = result.get("output", {}).get("audio", {})
    if not audio.get("url"):
        raise ValueError("Next 未返回音频下载地址，请稍后重试")
    from urllib.parse import urlsplit
    url = urlsplit(audio["url"])
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password:
        raise ValueError("Next 返回了无效的音频地址，仅支持 HTTP/HTTPS 下载链接")
    # 对象存储可能返回 HTTP 签名链接；保留主机、路径和签名，仅升级传输协议。
    download_url = url._replace(scheme="https").geturl()
    with urllib.request.urlopen(download_url, timeout=60) as response:
        return response.read()


def bailian_voice_model(settings=None):
    """百炼管理入口只接受当前 Flash / Plus / Qwen-Audio-4，不代替其他模型选择 Flash。"""
    model = (settings or load_settings())["model"]
    if model not in BAILIAN_VOICE_MODELS:
        sys.exit("当前默认模型不支持百炼音色管理或声音复刻，请先在顶部切换为 Flash、Plus 或 Qwen-Audio-4")
    return model


def load_catalog(model=None):
    if model == V4_MODEL:
        with open(_V4_CATALOG_PATH, encoding="utf-8") as f:
            return json.load(f)["voices"]
    with open(_CATALOG_PATH, encoding="utf-8") as f:
        voices = json.load(f)["voices"]
    return [v for v in voices if v.get("plus")] if model == PLUS_MODEL else voices


def load_languages():
    """qwen-audio-4-tts 支持的语种、方言与口音:[{code, name, group}]。"""
    with open(_V4_CATALOG_PATH, encoding="utf-8") as f:
        return json.load(f)["languages"]


def check_v4_options(model, text="", lang=None, seconds=None):
    """语种、目标时长与重音标记只有 qwen-audio-4-tts 支持;其它模型会忽略参数或把标记读出来,所以合成前拦下。"""
    marks = STRONG.findall(text)
    if model != V4_MODEL:
        used = [name for name, on in (("--lang / @lang", lang), ("--duration / @duration", seconds is not None),
                                      ("<strong> 重音标记", marks)) if on]
        if used:
            sys.exit(f"{'、'.join(used)} 仅 {V4_MODEL} 支持,当前模型是 {model};请移除,或在工作台切换模型。")
        return
    if lang and lang not in {x["code"] for x in load_languages()}:
        dialects = " ".join(f"{x['code']}({x['name']})" for x in load_languages() if x["group"] != "其他语言")
        sys.exit(f"不支持的语种代码:{lang}。常用:{dialects};其余见 references/voices-v4.json")
    if seconds is not None and not 0 < seconds <= V4_MAX_DURATION:
        sys.exit(f"目标时长须大于 0 且不超过 {V4_MAX_DURATION} 秒:{seconds:g}")
    if marks != ["<strong>", "</strong>"] * (len(marks) // 2):
        sys.exit("重音标记要成对书写且不能嵌套:<strong>词语</strong>")


def voice_entry(voice, model=None):
    for v in load_catalog(model):
        if v["voice"] == voice:
            return v
    return None


def check_voice(voice, model=MODEL):
    """音色必须属于本模型,否则服务端只回 411。系统音色查 catalog,复刻音色看 ID 前缀。"""
    if voice_entry(voice, model) or voice.startswith(model + "-"):
        return
    m = re.match(r"(.+)-[A-Za-z0-9]{1,10}-[0-9a-f]{16,}$", voice)  # 复刻音色 ID:{target_model}-{prefix}-{hex}
    if m:
        sys.exit(f"音色 {voice} 是为 {m.group(1)} 创建的复刻音色,不能用于 {model}。需要用本模型重新 clone。")
    for other in BAILIAN_VOICE_MODELS:
        if other != model and voice.startswith(other + "-"):
            sys.exit(f"音色 {voice} 属于 {other},不能用于 {model}。")
    if (model == V4_MODEL) != voice.endswith("_v4") and re.search(r"_v(3\.\d|4)$", voice):
        sys.exit(f"系统音色 {voice} 不属于 {model}:{V4_MODEL} 的系统音色以 _v4 结尾,3.1 系列以 _v3.1 结尾,不能混用。")
    if model == PLUS_MODEL and voice_entry(voice, MODEL):
        sys.exit(f"系统音色 {voice} 仅 {MODEL} 支持,不能用于 {PLUS_MODEL}。Plus 系统音色仅支持 {' / '.join(v['voice'] for v in load_catalog(PLUS_MODEL))},或使用本模型的复刻音色。")
    print(f"⚠ {voice} 不在 {model} 的音色 catalog 中(系统音色以 {'_v4' if model == V4_MODEL else '_v3.1'} 结尾)。"
          "若是官方新增音色可继续;报 411 即音色不属于本模型。", file=sys.stderr)


def is_bailian_voice(voice):
    return bool(voice_entry(voice, MODEL) or voice_entry(voice, V4_MODEL)) or any(voice.startswith(m + "-") for m in BAILIAN_VOICE_MODELS)


def voice_api(model):
    if model == doubao.MODEL:
        return doubao
    if model in eleven.MODELS:
        return eleven
    return None


def model_key_status(model):
    api = voice_api(model)
    return api.key_status() if api else key_status()


KEY_LABELS = {doubao: "豆包语音", eleven: "ElevenLabs", None: "百炼"}


def read_key():
    """返回 (key, 来源);来源为 "env" / "file",没有 key 时为 ("", None)。"""
    k = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if k:
        return k, "env"
    if os.path.exists(KEY_PATH):
        k = open(KEY_PATH).read().strip()
    return (k, "file") if k else ("", None)


def get_key():
    k = read_key()[0]
    if not k:
        sys.exit("找不到 API key:运行 tts.py ui 在「开始」页配置,或设置 DASHSCOPE_API_KEY / 写入 ~/.dashscope_key")
    return k


def tilde(path):
    """页面与输出里的路径用 ~ 代替家目录。"""
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path.startswith(home + os.sep) else path


def mask_key(k):
    return f"{k[:3]}…{k[-4:]}" if len(k) > 10 else "…"


def key_status():
    """页面与 status 用的 key 状态;只给掩码,不回传完整 key。"""
    k, source = read_key()
    st = {"configured": bool(k), "source": source, "masked": mask_key(k) if k else "",
          "path": tilde(KEY_PATH)}
    if source == "file":
        st["loose"] = bool(os.stat(KEY_PATH).st_mode & 0o077)  # 组或其他用户可读
    return st


def verify_key(k):
    """用免费的「列出复刻音色」接口校验 key:能通过说明 key 有效且属于北京地域。失败时 sys.exit 给出原因。"""
    from dashscope.audio.tts_v2 import VoiceEnrollmentService
    try:
        VoiceEnrollmentService(api_key=k).list_voices(page_size=1)
    except Exception as e:
        err = str(e)
        if "InvalidApiKey" in err or "401" in err:
            sys.exit("这个 API Key 无效:确认复制完整,且是在「华北2(北京)」地域创建的。")
        sys.exit(f"暂时无法校验(网络或服务异常):{err[-200:]}")


def save_key(k):
    """校验后写入 ~/.dashscope_key:先写同目录临时文件(权限 600)再原子替换,不会留下半截或可被他人读取的文件。"""
    k = k.strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{16,200}", k):
        sys.exit("格式不对:API Key 一般以 sk- 开头,只含字母、数字和连字符,中间不能有空格。")
    verify_key(k)
    tmp = KEY_PATH + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(k + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, KEY_PATH)
    if os.environ.get("DASHSCOPE_API_KEY", "").strip() not in ("", k):
        os.environ["DASHSCOPE_API_KEY"] = k  # 本进程立即改用新 key;环境变量仍优先,需用户自己移除
        return dict(key_status(), source="env", env_conflict=True)
    return key_status()


def clipboard(text=None):
    """读(text 为 None)或写系统剪贴板;macOS 用 pbpaste / pbcopy,Linux 用 wl-paste 或 xclip。没有可用工具时返回 None。"""
    import shutil
    tools = ([["pbpaste"], ["pbcopy"]] if sys.platform == "darwin" else
             [["wl-paste", "-n"], ["wl-copy"]] if shutil.which("wl-paste") else
             [["xclip", "-o", "-selection", "clipboard"], ["xclip", "-selection", "clipboard"]] if shutil.which("xclip") else None)
    if not tools:
        return None
    if text is None:
        return subprocess.run(tools[0], capture_output=True, text=True).stdout
    subprocess.run(tools[1], input=text, text=True)
    return text


def save_key_from_clipboard():
    """读剪贴板里刚复制的 key,校验并保存;保存成功后清空剪贴板,不让 key 留在里面。"""
    raw = clipboard()
    if raw is None:
        sys.exit("这台电脑读不了剪贴板,请把 key 粘贴到页面输入框,或用 key --stdin。")
    if not raw.strip():
        sys.exit("剪贴板是空的:在百炼控制台点 API Key 旁的复制图标后再试。")
    if not re.fullmatch(r"sk-[A-Za-z0-9._-]{8,}", raw.strip()):  # 不回显内容,剪贴板里可能是别的隐私
        sys.exit(f"剪贴板里不是 API Key(读到 {len(raw.strip())} 个字符,不是 sk- 开头):"
                 "可能复制没成功,或被别的程序覆盖了。回到百炼控制台点 Key 旁的复制图标后再试。")
    st = save_key(raw)
    clipboard("")
    return st


def deps_status():
    import importlib.util, shutil
    return {"dashscope": importlib.util.find_spec("dashscope") is not None,
            "ffmpeg": shutil.which("ffmpeg") is not None}


def init_dashscope():
    import dashscope
    dashscope.api_key = get_key()


def instruction_length(text):
    """按官方口径计长度:汉字计 2,其余字符计 1。"""
    return sum(2 if re.match(r"[㐀-䶿一-鿿豈-﫿]", ch) else 1 for ch in text)


def resolve_instruction(instruct, emotion):
    """--instruct 原样使用;只给 --emotion 时拼成一句自然语言。"""
    instr = instruct or (f"用{EMOTION_ZH[emotion]}的语气说话。" if emotion else None)
    if instr and instruction_length(instr) > INSTRUCTION_LIMIT:
        sys.exit(f"指令过长:{instruction_length(instr)} 字符(汉字计 2),上限 {INSTRUCTION_LIMIT}:{instr}")
    return instr


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def synth(voice, text, instruction=None, rate=1.0, pitch=1.0, volume=50, model=MODEL, lang=None, seconds=None):
    from dashscope.audio.tts_v2 import SpeechSynthesizer, AudioFormat
    init_dashscope()
    kw: dict = dict(model=model, voice=voice, format=AudioFormat.WAV_24000HZ_MONO_16BIT,
              speech_rate=_clamp(rate, 0.5, 2.0), pitch_rate=_clamp(pitch, 0.5, 2.0),
              volume=int(_clamp(volume, 0, 100)))
    if instruction:
        kw["instruction"] = instruction
    if lang:
        kw["language_hints"] = [lang]
    if seconds is not None:
        kw["additional_params"] = {"duration": seconds}
    try:
        audio = SpeechSynthesizer(**kw).call(text)
        if isinstance(audio, (bytes, bytearray)) and len(audio) > 2000:
            return bytes(audio)
    except Exception as e:
        print(f"  合成异常: {str(e)[-200:]}", file=sys.stderr)
    return None


def normalize(raw, out_path):
    """流式返回的 wav 头长度不可靠,统一用 ffmpeg 重写成 24kHz 单声道 16bit。"""
    parent = os.path.dirname(out_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        f.write(raw); tmp = f.name
    try:
        subprocess.run(["ffmpeg", "-y", "-i", tmp, "-ar", "24000", "-ac", "1",
                        "-c:a", "pcm_s16le", out_path],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    finally:
        os.unlink(tmp)


def duration(path):
    with wave.open(path) as w:
        return w.getnframes() / w.getframerate()


def doubao_pitch_volume(pitch, volume):
    """命令行沿用百炼的单位:音高是倍率 0.5~2.0,音量是 0~100。
    豆包的音高是 -12~12 的偏移(按半音换算,一个八度 12 个半音),音量是 0.5~2.0 的倍率;两端和默认值一一对应。"""
    import math
    return (round(12 * math.log2(_clamp(pitch, 0.5, 2.0))),
            round(2 ** ((_clamp(volume, 0, 100) - 50) / 50), 2))


def synth_for_model(voice, text, instr, settings, rate=1.0, pitch=1.0, volume=50, activate=False, lang=None, seconds=None):
    if settings["model"] == doubao.MODEL:
        semitones, gain = doubao_pitch_volume(pitch, volume)
        tuned = {**({"pitch": semitones} if semitones else {}), **({"volume": gain} if gain != 1.0 else {})}
        return doubao.synth(text, voice, instr, rate, activate=activate, **tuned)
    if settings["model"] in eleven.MODELS:
        return eleven.synth(text, voice, settings["model"])
    if settings["model"] == NEXT_MODEL:
        return synth_next(text, settings, rate, volume)
    extra = {**({"lang": lang} if lang else {}), **({"seconds": seconds} if seconds is not None else {})}
    return synth(voice, text, instr, rate, pitch, volume, settings["model"], **extra)


def synth_to_file(voice, text, instr, a, out_path):
    raw = synth_for_model(voice, text, instr, a.synth_settings, a.rate, a.pitch, a.volume,
                          activate=getattr(a, "activate", False), lang=getattr(a, "lang", None),
                          seconds=getattr(a, "duration", None))
    if not raw:
        sys.exit("✗ 合成失败(411 = 音色不属于本模型;指令过长或格式异常也会失败)")
    normalize(raw, out_path)
    return duration(out_path)


def fav_path(model=MODEL):
    return {PLUS_MODEL: PLUS_FAV_PATH, V4_MODEL: V4_FAV_PATH}.get(model, FAV_PATH)


def load_favorites(model=MODEL):
    if os.path.exists(fav_path(model)):
        with open(fav_path(model), encoding="utf-8") as f:
            return [line.strip() for line in f if line.strip()]
    if model == PLUS_MODEL:
        return [v for v in load_favorites(MODEL) if voice_entry(v, PLUS_MODEL)]
    return []


def save_favorites(favs, model=MODEL):
    path = fav_path(model)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(v + "\n" for v in favs))


def builtin_voice(model=MODEL):
    return V4_DEFAULT_VOICE if model == V4_MODEL else DEFAULT_VOICE


def default_voice(model=MODEL):
    favs = load_favorites(model)
    if favs:
        return favs[0], {PLUS_MODEL: "Plus ", V4_MODEL: "Qwen-Audio-4 "}.get(model, "") + "收藏第 1 个"
    return builtin_voice(model), "内置默认"


def cmd_fav(a):
    model = getattr(a, "target_model", MODEL)
    favs = load_favorites(model)
    if a.action == "add":
        for v in a.voices:
            check_voice(v, model)
            if v not in favs:
                favs.append(v)
        save_favorites(favs, model)
    elif a.action == "rm":
        missing = [v for v in a.voices if v not in favs]
        if missing:
            print(f"⚠ 不在收藏中:{' '.join(missing)}", file=sys.stderr)
        favs = [v for v in favs if v not in a.voices]
        save_favorites(favs, model)
    if not favs:
        print(f"收藏为空({fav_path(model)})。未指定 -v 时使用内置默认 {builtin_voice(model)}。用 fav add <音色> 添加。")
        return
    print(f"收藏音色({fav_path(model)}):第 1 个为未指定 -v 时的默认音色\n")
    for i, v in enumerate(favs, 1):
        e = voice_entry(v, model)
        info = f"{e['name']} {e['gender']} {e.get('trait', '')}" if e else "复刻/catalog 外音色"
        print(f"  {i}. {v:20s} {info}" + ("  ← 默认" if i == 1 else ""))


def describe(voice, model=None):
    if (model or load_settings()["model"]) == doubao.MODEL:
        return f"{doubao.voice_name(voice)}({voice})"
    v = voice_entry(voice) or voice_entry(voice, V4_MODEL)
    return f"{voice}({v['name']}·{v['gender']})" if v else voice


# ---------- voices / clone / delete ----------

def cmd_voices(a):
    target_model = getattr(a, "target_model", MODEL)
    if a.mine:
        return list_mine(target_model)
    cat = [v for v in load_catalog(target_model)
           if (not a.gender or v["gender"] == a.gender) and (not a.scene or a.scene in v["scene"] + v.get("usage", ""))]
    groups = {}
    for v in cat:
        groups.setdefault(v["scene"], []).append(v)
    favs = set(load_favorites(target_model))
    print(f"{target_model} 系统音色(共 {len(cat)} 个;全部支持自然语言指令;★ = 已收藏)\n")
    for scene, vs in groups.items():
        print(f"【{scene}】")
        for v in vs:
            star = "★" if v["voice"] in favs else " "
            print(f" {star}{v['voice']:20s} {v['name']:8s} {v['gender']:2s} {v.get('trait', ''):10s} {v['lang']}")
            if v.get("usage"):
                print(f"        适用: {v['usage']}")
        print()
    if target_model == V4_MODEL:
        print("方言与口音:--lang <代码>,所有音色都支持:" +
              " ".join(f"{x['code']}({x['name']})" for x in load_languages() if x["group"] in ("方言", "口音")))
    print("指令:--instruct \"自然语言描述\"(≤100 字符,汉字计 2);文本内标签见 references/voices.md")
    print("数据来源(以官方为准):https://help.aliyun.com/zh/model-studio/qwen-audio-tts-voice-list")


def fetch_custom_voices():
    """账号下全部自定义(复刻)音色,含其它模型的。"""
    from dashscope.audio.tts_v2 import VoiceEnrollmentService
    init_dashscope()
    svc, rows, page = VoiceEnrollmentService(), [], 0
    while True:
        batch = svc.list_voices(prefix=None, page_index=page, page_size=100) or []
        rows += batch
        if len(batch) < 100:
            break
        page += 1
    return rows


def list_mine(target_model=MODEL):
    rows = fetch_custom_voices()
    usable = [r for r in rows if r.get("target_model") == target_model]
    others = [r for r in rows if r.get("target_model") != target_model]
    print(f"账号共 {len(rows)} 个自定义音色(上限 1000):本模型可用 {len(usable)} 个,其它模型 {len(others)} 个\n")
    for title, group in [(f"【可用 · {target_model}】", usable), ("【不可用 · 属于其它模型】", others)]:
        if not group:
            continue
        print(title)
        for r in group:
            model = "" if r.get("target_model") == target_model else f"  模型 {r.get('target_model')}"
            print(f"  {r['voice_id']}  [{r.get('status')}]  创建于 {r.get('gmt_create')}{model}")
        print()
    if others:
        print(f"其它模型的音色不能用于 {target_model};不再需要可用 delete <voice_id> 释放配额。")


def prepare_recording(path, min_seconds=5):
    """把本地录音转成 24kHz 单声道 16bit wav 并检查时长,返回临时 wav 路径。"""
    if not os.path.isfile(path):
        sys.exit(f"找不到录音文件:{path}")
    fd, out = tempfile.mkstemp(suffix=".wav", prefix="clone_"); os.close(fd)
    r = subprocess.run(["ffmpeg", "-y", "-i", path, "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", out],
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if r.returncode:
        os.unlink(out)
        sys.exit(f"录音转码失败(ffmpeg 无法读取 {path}):{r.stderr.strip().splitlines()[-1:]}")
    d = duration(out)
    if not min_seconds <= d <= 60:
        os.unlink(out)
        hint = "(推荐 10~20 秒)" if min_seconds == 5 else ""
        sys.exit(f"录音时长 {d:.1f}s,需在 {min_seconds}~60 秒之间{hint}")
    if min_seconds == 5 and not 10 <= d <= 20:
        print(f"⚠ 录音时长 {d:.1f}s,推荐 10~20 秒效果最好", file=sys.stderr)
    return out


def upload_recording(path):
    """上传到百炼免费临时存储(48 小时有效),返回 oss:// 地址。文件与 voice-enrollment 绑定。"""
    from dashscope.utils.oss_utils import OssUtils
    url, _ = OssUtils.upload(model="voice-enrollment", file_path=path, api_key=get_key())
    return url


def clone_voice(source, prefix, lang="zh", max_seconds=10.0, denoise=False, target_model=MODEL):
    """复刻音色:source 为本地录音路径或公网 URL。返回 (voice_id, 是否已可用);出错时 sys.exit。"""
    from dashscope.audio.tts_v2 import VoiceEnrollmentService
    prefix = prefix.lower()  # SDK 约定前缀为小写字母和数字
    if not re.fullmatch(r"[a-z0-9]{1,10}", prefix):
        sys.exit("前缀只能是英文字母和数字,最多 10 个字符")
    init_dashscope()
    if re.match(r"https?://", source):
        url, svc = source, VoiceEnrollmentService()
    else:
        wav = prepare_recording(source)
        try:
            print("⬆ 上传录音到百炼临时存储…")
            url = upload_recording(wav)
        except Exception as e:
            sys.exit(f"✗ 上传失败:{str(e)[-200:]}")
        finally:
            os.unlink(wav)
        # oss:// 临时地址必须带这个请求头,服务端才会去解析
        svc = VoiceEnrollmentService(headers={"X-DashScope-OssResourceResolve": "enable"})
    kw: dict = dict(target_model=target_model, prefix=prefix, url=url, language_hints=[lang],
                    max_prompt_audio_length=max_seconds)
    if denoise:
        kw["enable_preprocess"] = True
    try:
        voice_id = svc.create_voice(**kw)
    except Exception as e:
        sys.exit(f"✗ 复刻失败:{str(e)[-200:]}\n检查录音:10~20 秒、单人、无背景音;用 URL 时须公网可直接下载")
    print(f"已提交复刻:{voice_id}")
    for _ in range(30):  # 最多等约 60 秒
        info: dict = svc.query_voice(voice_id) or {}  # type: ignore[assignment]  # SDK 注解为 list,实际返回 dict
        if info.get("status") == "OK":
            return voice_id, True
        time.sleep(2)
    return voice_id, False


def doubao_clone_voice(source, name=None, speaker_id=None, lang="zh", denoise=False, demo_text=None):
    if re.match(r"https?://", source, re.IGNORECASE):
        sys.exit("豆包声音复刻只支持本地录音文件")
    wav = prepare_recording(source, 10)
    try:
        result = doubao.clone(wav, speaker_id=speaker_id, custom_name=name, language=doubao.CLONE_LANGS[lang], denoise=denoise,
                              demo_text=demo_text)
    except ValueError as e:
        sys.exit(f"✗ 复刻失败：{e}")
    finally:
        os.unlink(wav)
    doubao.update_favorite(result["voice"], name or "", "add")
    return result


def save_doubao_demo(url, path):
    try:
        raw = doubao.fetch_demo(url)
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)
        # 转码完成才替换目标；输出格式不依赖用户指定的扩展名。
        with tempfile.TemporaryDirectory(dir=parent) as directory:
            wav = os.path.join(directory, "demo.wav")
            normalize(raw, wav)
            os.replace(wav, path)
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        print(f"⚠ 官方试听保存失败：{e}", file=sys.stderr)
        return False
    return True


def cmd_clone(a):
    target_model = getattr(a, "target_model", MODEL)
    if target_model == doubao.MODEL:
        result = doubao_clone_voice(a.source, a.name, a.speaker_id, a.lang, a.denoise, a.demo_text)
        voice = result["voice"]
        print(f"✅ 已创建豆包复刻音色:{voice}" if result["ready"] else f"仍在训练,稍后再试:{voice}")
        if result["trainings_left"] is not None:
            print(f"剩余训练次数:{result['trainings_left']}")
        if result["demo_audio"] and a.demo_out and save_doubao_demo(result["demo_audio"], a.demo_out):
            print(f"官方试听:{a.demo_out}")
        if result["postpaid"]:
            print(f"⚠ 首次合成将收取 {doubao.CLONE_FEE} 元音色槽位费并锁定音色;请先听官方试听,确认后合成时加 --activate")
        print(f"合成时用 -v {voice}")
        return
    voice_id, ready = clone_voice(a.source, a.prefix, a.lang, a.max_seconds, a.denoise,
                                  target_model=target_model)
    print(f"✅ 可用。合成时用 -v {voice_id}" if ready else f"仍未就绪,稍后用 voices --mine 查看:{voice_id}")


def bind_ui(port, handler):
    """port 为 None 时沿用上次的端口:浏览器按地址记麦克风权限,端口不变就不用每次重新授权。"""
    import http.server
    server = None
    if port is None:
        try:
            with open(UI_PORT_PATH, encoding="utf-8") as f:
                server = http.server.ThreadingHTTPServer(("127.0.0.1", int(f.read())), handler)
        except (OSError, ValueError, OverflowError):
            pass  # 没有记录,或端口被占用(例如另一个工作台还开着)
    server = server or http.server.ThreadingHTTPServer(("127.0.0.1", port or 0), handler)
    if port is None:
        eleven.atomic_write(UI_PORT_PATH, str(server.server_address[1]))
    return server


class LocalUI:
    """本地页面服务:只监听 127.0.0.1,每个请求须带一次性随机 token。
    routes 把 (方法, 路径) 映射到处理函数 fn(query, body, content_type),返回 dict(按 JSON 回复)。
    GET / 返回页面,GET /audio 取本次合成的音频,POST /done 关闭服务。"""

    def __init__(self, asset):
        import itertools, secrets
        self.asset_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "assets"))
        with open(os.path.join(self.asset_dir, asset), "rb") as source:
            self.page = source.read()
        self.token = secrets.token_urlsafe(16)
        self.audio, self._ids = {}, itertools.count()  # 页面并发请求时编号也不冲突
        self.workdir = tempfile.mkdtemp(prefix="bailian_ui_")

    def register_audio(self, data):
        key = str(next(self._ids))
        self.audio[key] = data
        return f"/audio?t={self.token}&k={key}"

    def say(self, voice, text, instruction=None, settings=None, model=None, activate=False, lang=None):
        """合成并暂存在内存,返回 (页面可用的音频地址, 时长秒)。"""
        import types
        key = str(next(self._ids))
        path = os.path.join(self.workdir, f"say_{key}.wav")
        if model is None and settings and settings["model"] in (NEXT_MODEL, *eleven.MODELS, doubao.MODEL):
            raw = synth_for_model(voice, text, instruction, settings, activate=activate)
            normalize(raw, path)
            secs = duration(path)
        else:
            use_model = model or (settings["model"] if settings and settings.get("model") in BAILIAN_VOICE_MODELS else MODEL)
            secs = synth_to_file(voice, text, instruction, types.SimpleNamespace(rate=1.0, pitch=1.0, volume=50, lang=lang, synth_settings={"model": use_model}), path)
        with open(path, "rb") as audio:
            return self.register_audio(audio.read()), round(secs, 2)

    def serve(self, title, routes, a, page=""):
        import http.server, threading, urllib.parse, webbrowser
        ui = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002  # 静默访问日志
                pass

            def reply(self, body, ctype="application/json; charset=utf-8"):
                data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(data)))
                self.end_headers(); self.wfile.write(data)

            def media(self, filename, ctype, head=False):
                try:
                    source = open(os.path.join(ui.asset_dir, filename), "rb")
                except FileNotFoundError:
                    return self.send_error(404)
                except OSError:
                    return self.send_error(500)
                with source:
                    size = os.fstat(source.fileno()).st_size
                    start, end, status = 0, size - 1, 200
                    requested = self.headers.get("Range") if not head else None
                    if requested:
                        # shortcut: 只支持浏览器单段 Range；需要多段下载时再实现 multipart/byteranges。
                        match = re.fullmatch(r"bytes=(\d{0,20})-(\d{0,20})", requested.strip())
                        valid = bool(match and any(match.groups()))
                        if valid:
                            first, last = match.groups()
                            if first:
                                start = int(first)
                                end = min(int(last), size - 1) if last else size - 1
                            else:
                                suffix = int(last)
                                start = max(0, size - suffix)
                                valid = suffix > 0
                            valid = valid and 0 <= start <= end < size
                        if not valid:
                            self.send_response(416)
                            self.send_header("Content-Range", f"bytes */{size}")
                            self.send_header("Content-Length", "0")
                            self.end_headers()
                            return
                        status = 206
                    length = max(0, end - start + 1)
                    self.send_response(status)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Length", str(length))
                    if status == 206:
                        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                    self.end_headers()
                    if head:
                        return
                    source.seek(start)
                    try:
                        while length:
                            block = source.read(min(length, 64 * 1024))
                            if not block:
                                break
                            self.wfile.write(block)
                            length -= len(block)
                    except (BrokenPipeError, ConnectionResetError):
                        pass  # 切页或拖动进度时，浏览器会主动取消旧请求。

            def handle_request(self, method):
                u = urllib.parse.urlparse(self.path)
                q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
                if q.get("t") != ui.token:
                    return self.send_error(403)
                if method == "GET" and u.path == "/":
                    return self.reply(ui.page, "text/html; charset=utf-8")
                if method == "GET" and u.path == "/audio" and q.get("k") in ui.audio:
                    return self.reply(ui.audio[q["k"]], "audio/wav")
                media = {
                    "/promo/video": ("promo.mp4", "video/mp4"),
                    "/promo/poster": ("promo-cover.webp", "image/webp"),
                    "/promo/captions": ("promo.zh.vtt", "text/vtt; charset=utf-8"),
                }
                if method in ("GET", "HEAD") and u.path in media:
                    return self.media(*media[u.path], head=method == "HEAD")
                if method == "POST" and u.path == "/done":
                    self.reply({})
                    threading.Thread(target=server.shutdown, daemon=True).start()
                    return
                fn = routes.get((method, u.path))
                if not fn:
                    return self.send_error(404)
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) if method == "POST" else b""
                try:
                    out = fn(q, body, (self.headers.get("Content-Type") or "").split(";")[0])
                except SystemExit as e:
                    out = {"error": str(e)}
                except Exception as e:
                    out = {"error": str(e)[-300:]}
                self.reply(out)

            def do_GET(self):
                self.handle_request("GET")

            def do_HEAD(self):
                self.handle_request("HEAD")

            def do_POST(self):
                self.handle_request("POST")

        server = bind_ui(a.port, Handler)
        url = f"http://127.0.0.1:{server.server_address[1]}/?t={self.token}" + (f"#{page}" if page else "")
        print(f"{title}已启动:{url}\n在页面上点「完成」后自动退出(或按 Ctrl-C)。", flush=True)
        if not a.no_open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
            import shutil; shutil.rmtree(self.workdir, ignore_errors=True)


def print_favorites_summary(model=MODEL):
    favs = load_favorites(model)
    print("当前收藏:" + (" ".join(favs) if favs else "无") + (f"(默认 {favs[0]})" if favs else ""))


def cmd_status(a):
    """不联网的快速自查:依赖、ffmpeg、API key。未配置 key 时最后一行提示打开引导页。"""
    settings = load_settings()
    api = voice_api(settings["model"])
    deps, key = deps_status(), model_key_status(settings["model"])
    print(f"默认模型:{settings['model']}")
    yes = lambda ok: "✓" if ok else "✗"
    print(f"{yes(deps['dashscope'])} Python 依赖 dashscope" + ("" if deps["dashscope"] else
          "(缺失:python3 -m venv ~/.bailian-tts-venv && ~/.bailian-tts-venv/bin/pip install "
          "-i https://mirrors.aliyun.com/pypi/simple/ dashscope)"))
    print(f"{yes(deps['ffmpeg'])} ffmpeg" + ("" if deps["ffmpeg"] else "(缺失:macOS 用 brew install ffmpeg)"))
    key_name = f"{KEY_LABELS[api]} API key"
    if key["configured"]:
        env_name = {doubao: doubao.KEY_ENV, eleven: "ELEVENLABS_API_KEY", None: "DASHSCOPE_API_KEY"}[api]
        where = f"环境变量 {env_name}" if key["source"] == "env" else (api.KEY_PATH if api else KEY_PATH)
        print(f"✓ {key_name} {key['masked']}(来自 {where})" + (",⚠ 文件权限过宽,建议 chmod 600" if key.get("loose") else ""))
    else:
        print(f"✗ {key_name} 未配置")
    if settings["model"] == NEXT_MODEL:
        print("业务空间 ID:" + ("已配置" if settings["workspace_id"] else "未配置"))
        print(f"声音描述:{settings['description'] or '未设置'}")
    else:
        favs = [v["voice"] for v in api.favorites()] if api else load_favorites(settings["model"])
        print(f"收藏音色:{len(favs)} 个" + (f",默认 {favs[0]}" if favs else ""))
    onboarding = {None: "需要,运行 ui 打开「开始」页配置 API key",
                  eleven: "需要,运行 ui 在顶部模型设置中配置 ElevenLabs API Key",
                  doubao: "需要,运行 ui 在顶部模型设置中配置豆包语音 API Key"}
    print("onboarding: " + ("不需要" if key["configured"] else onboarding[api]))


def cmd_key(a):
    """配置 API key:--console 在默认浏览器打开百炼控制台的 API Key 页;--clipboard 读剪贴板
    (用户在控制台复制后执行);--stdin 读标准输入。只打印掩码,完整 key 不进输出。"""
    if a.console:
        import webbrowser
        webbrowser.open(KEY_CONSOLE)
        print(f"已在默认浏览器打开百炼控制台的 API Key 页:{KEY_CONSOLE}")
        return
    if a.clipboard:
        st = save_key_from_clipboard()
        print(f"✅ 已校验并保存 API key {st['masked']} → {KEY_PATH}(权限 600),剪贴板已清空")
    elif a.stdin:
        st = save_key(sys.stdin.read())
        print(f"✅ 已校验并保存 API key {st['masked']} → {KEY_PATH}(权限 600)")
    else:
        st = key_status()
        print(f"API key {st['masked']}(来自 {'环境变量' if st['source'] == 'env' else KEY_PATH})" if st["configured"]
              else f"API key 未配置。在百炼控制台创建:{KEY_CONSOLE}")
        return
    if st.get("env_conflict"):
        print("⚠ 环境变量 DASHSCOPE_API_KEY 里是另一个 key,它优先于文件;请从 shell 配置里删掉它。")


def cmd_ui(a):
    """本地配音工作台:「开始」(配置 API key、功能介绍)、「选音色」、「声音复刻」、「选中朗读」(仅 macOS)四栏在同一个页面。
    还没配置 key 时总是先打开「开始」页。"""
    ui = LocalUI("studio.html")
    doubao_created = []
    created, takes, log = [], {}, {"key_saved": False, "say_installed": False, "openlogi": "", "hotkey": ""}  # takes:(音色, 句子, 指令, 语种) → (音频地址, 时长),本次会话内不重复合成
    current = load_settings()
    active_key = model_key_status(current["model"])
    page = a.page if active_key["configured"] else "home"

    def state(q, body, ctype):
        manifest = os.path.join(os.path.dirname(__file__), "..", "..", "..", ".claude-plugin", "plugin.json")
        with open(manifest, encoding="utf-8") as f:
            version = json.load(f)["version"]
        current = load_settings()
        model = current["model"]
        return {"version": version, "settings": current, "model": model, "key": key_status(), "deps": deps_status(), "console": KEY_CONSOLE,
                "catalog": load_catalog(model) if model in BAILIAN_VOICE_MODELS else [],
                "favorites": load_favorites(model) if model in BAILIAN_VOICE_MODELS else [],
                "languages": load_languages() if model == V4_MODEL else [], "sample": DEFAULT_SAMPLE,
                "platform": sys.platform, "eleven_key": eleven.key_status(), "eleven_favorites": eleven.favorites(),
                "doubao_key": doubao.key_status(), "doubao_favorites": doubao.favorites(), "doubao_catalog": doubao.catalog(),
                "doubao_clones": doubao.clones(), "doubao_clone_fee": doubao.CLONE_FEE,
                "doubao_console": doubao.KEY_CONSOLE, "read_limit_caps": READ_LIMIT_CAPS}

    def key(q, body, ctype):
        d = json.loads(body)
        st = save_key_from_clipboard() if d.get("clipboard") else save_key(d.get("key", ""))
        log["key_saved"] = True
        return {"key": st}

    def settings_save(q, body, ctype):
        return {"settings": save_settings(json.loads(body))}

    def eleven_voices(q, body, ctype):
        voices = eleven.list_voices()
        return {"voices": voices, "favorites": eleven.seed_favorites(voices)}

    def eleven_key(q, body, ctype):
        voices = eleven.save_key(json.loads(body).get("key", ""))
        return {"key": eleven.key_status(), "voices": voices, "favorites": eleven.seed_favorites(voices)}

    def eleven_fav(q, body, ctype):
        d = json.loads(body)
        return {"favorites": eleven.update_favorite(d["voice"], d.get("name", ""), d["action"])}

    def doubao_key(q, body, ctype):
        return {"key": doubao.save_key(json.loads(body).get("key", ""))}

    def doubao_fav(q, body, ctype):
        d = json.loads(body)
        return {"favorites": doubao.update_favorite(d["voice"], d.get("name", ""), d["action"])}

    def key_get(q, body, ctype):
        return {"key": key_status()}

    def mine(q, body, ctype):
        vmodel = bailian_voice_model(load_settings())
        rows = [r for r in fetch_custom_voices() if r.get("target_model") == vmodel]
        return {"voices": [{"voice": r["voice_id"], "status": r.get("status"), "created": r.get("gmt_create")}
                           for r in rows]}

    def say(q, body, ctype):
        d = json.loads(body)
        settings = load_settings()
        if d.get("clone"):
            bailian_voice_model(settings)
        voice, text = d["voice"], d["text"].strip()[:200]
        if not text:
            return {"error": "请先写一句要试听的话。"}
        if d.get("model", settings["model"]) != settings["model"]:
            return {"error": "默认模型已在其他工作台更改，请刷新页面后重试。"}
        api = voice_api(settings["model"])
        if api and is_bailian_voice(voice):
            return {"error": ("Doubao-Seed-TTS-3.0" if api is doubao else "ElevenLabs") + " 不能使用百炼音色 ID"}
        if settings["model"] in BAILIAN_VOICE_MODELS:
            check_voice(voice, settings["model"])
        lang = (d.get("lang") or "").strip() or None
        check_v4_options(settings["model"], text, lang)
        instr = None
        if settings["model"] in (*BAILIAN_VOICE_MODELS, doubao.MODEL):
            instr = resolve_instruction((d.get("instruct") or "").strip() or None, None)
        k = (voice, text, instr, lang, json.dumps(settings, sort_keys=True))
        cached = k in takes
        activate = api is doubao and d.get("activate") is True
        if not cached:
            try:
                takes[k] = ui.say(voice, text, instr, settings, activate=activate, **({"lang": lang} if lang else {}))
            except doubao.ActivationRequired as e:
                return {"error": str(e), "needs_activation": True, "fee": doubao.CLONE_FEE}
        url, secs = takes[k]
        result = {"audio": url, "duration": secs, "cached": cached}
        if activate:
            result["clones"] = doubao.clones()
        return result

    def fav(q, body, ctype):
        d = json.loads(body)
        voice, action = d["voice"], d["action"]
        vmodel = bailian_voice_model(load_settings())
        if action in ("add", "default"):
            check_voice(voice, vmodel)
        old = load_favorites(vmodel)
        if action == "default":
            favs = [voice] + [v for v in old if v != voice]
        elif action == "add":
            favs = old if voice in old else old + [voice]
        else:
            favs = [v for v in old if v != voice]
        save_favorites(favs, vmodel)
        return {"favorites": favs}

    def save_recording(body, ctype):
        ext = {"audio/webm": ".webm", "audio/mp4": ".m4a", "audio/ogg": ".ogg", "audio/wav": ".wav",
               "audio/mpeg": ".mp3", "audio/x-m4a": ".m4a"}.get(ctype, ".bin")
        with tempfile.NamedTemporaryFile(dir=ui.workdir, suffix=ext, delete=False) as src:
            src.write(body)
            return src.name

    def doubao_clone(q, body, ctype):
        if load_settings()["model"] != doubao.MODEL:
            return {"error": "默认模型已在其他工作台更改，请刷新页面后重试。"}
        src = save_recording(body, ctype)
        result = doubao_clone_voice(src, name=q.get("name"), speaker_id=q.get("speaker_id"), denoise=q.get("denoise") == "1",
                                    demo_text=q.get("demo_text"))
        if result["voice"] not in doubao_created:  # 同名重训只记一次
            doubao_created.append(result["voice"])
        for k in [k for k in takes if k[0] == result["voice"]]:  # 重训后旧试听不再代表这个音色
            del takes[k]
        out = {key: result[key] for key in ("voice", "ready", "postpaid", "trainings_left")}
        out.update(audio="", favorites=doubao.favorites(), clones=doubao.clones())
        if result["demo_audio"] and save_doubao_demo(result["demo_audio"], src + ".wav"):
            with open(src + ".wav", "rb") as demo:
                out["audio"] = ui.register_audio(demo.read())
        if not result["ready"]:
            out["error"] = "音色仍在训练中,请稍后再试听"
        return out

    def clone(q, body, ctype):
        vmodel = bailian_voice_model(load_settings())
        src = save_recording(body, ctype)
        voice_id, ready = clone_voice(src, q.get("prefix", ""), denoise=q.get("denoise") == "1", target_model=vmodel)
        created.append(voice_id)
        if not ready:
            return {"voice_id": voice_id, "error": "音色仍在处理中,请稍后再试听"}
        return {"voice_id": voice_id,
                "audio": ui.say(voice_id, "大家好，这是用我自己的声音复刻出来的音色，听起来像不像我本人？", model=vmodel)[0]}

    def delete(q, body, ctype):
        from dashscope.audio.tts_v2 import VoiceEnrollmentService
        d = json.loads(body)
        init_dashscope(); VoiceEnrollmentService().delete_voice(d["voice"])
        if d["voice"] in created:
            created.remove(d["voice"])
        favs = load_favorites(MODEL)
        if d["voice"] in favs:
            save_favorites([v for v in favs if v != d["voice"]], MODEL)
        for model in (PLUS_MODEL, V4_MODEL):
            if os.path.exists(fav_path(model)):
                favs = load_favorites(model)
                if d["voice"] in favs:
                    save_favorites([v for v in favs if v != d["voice"]], model)
        return {"deleted": d["voice"]}

    def say_state(q, body, ctype):
        settings = load_settings()
        if settings["model"] == doubao.MODEL:
            vid, _ = doubao.default_voice()
            voice = {"voice": vid, "name": doubao.voice_name(vid)}
        elif settings["model"] in eleven.MODELS:
            favs = eleven.favorites()
            voice = favs[0] if favs else {"voice": "", "name": "请先收藏 ElevenLabs 音色"}
        elif settings["model"] == NEXT_MODEL:
            voice = {"voice": "", "name": f"Next 描述声音（{settings['description'] or '未设置'}）"}
        else:
            vid = default_voice(settings["model"])[0]
            voice = {"voice": vid, "name": describe(vid, settings["model"])}
        trig = last_triggers()
        return {"wrapper": say_wrapper_status(), "openlogi": openlogi_status(), "workflow": OPENLOGI_WORKFLOW,
                "script": SHORTCUT_SCRIPT, "voice": voice["voice"], "voice_name": voice["name"],
                "env": say_env_check(), "trigger": trig[SAY_TRIGGER], "log": say_log_tail(), "log_path": tilde(SAY_LOG),
                "hotkey": dict(hotkey_status(), trigger=trig[HOTKEY_TRIGGER])}

    def say_install(q, body, ctype):
        write_say_wrapper()
        log["say_installed"] = True
        return say_state(q, body, ctype)

    def say_bind(q, body, ctype):
        d = json.loads(body)
        backup = openlogi_bind(d["device"], d["button"])
        log["openlogi"] = f"{d['button']}(备份 {backup})"
        return dict(say_state(q, body, ctype), backup=tilde(backup))

    def say_hotkey(q, body, ctype):
        d = json.loads(body)
        if d.get("action") == "settings":
            subprocess.run(["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"])
            return {"ok": True}
        if d.get("action") not in ("install", "remove"):
            return {"error": f"未知操作:{d.get('action')}"}
        try:
            hotkey_install(d.get("key")) if d.get("action") == "install" else hotkey_remove()
        except subprocess.CalledProcessError as e:
            return {"error": "签名快捷键小助手失败:" + (e.stderr or b"").decode(errors="replace")[-300:]}
        log["hotkey"] = f"{d.get('action')} {d.get('key', '')}".strip()
        return say_state(q, body, ctype)

    def say_try(q, body, ctype):
        text = json.loads(body).get("text", "").strip()
        if not text:
            return {"error": "先写一句要朗读的话。"}
        if not os.path.exists(SAY_WRAPPER):
            return {"error": "先安装朗读入口。"}
        err = os.path.join(ui.workdir, "say_try.err")
        with open(err, "w") as ef:
            p = subprocess.Popen([SAY_WRAPPER], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                 stderr=ef, start_new_session=True, text=True, env=agent_env())
        p.stdin.write(text); p.stdin.close()  # type: ignore[union-attr]
        try:  # 正常时会一直播放;1.5 秒内就退出且返回码非 0 说明没启动起来
            if p.wait(timeout=1.5):
                return {"error": "朗读没启动起来:" + open(err).read().strip()[-300:]}
        except subprocess.TimeoutExpired:
            pass
        return {"ok": True}

    def say_stop(q, body, ctype):
        stop_previous_say()
        return {"ok": True}

    ui.serve("配音工作台", {("GET", "/say-state"): say_state, ("POST", "/say-install"): say_install,
                          ("POST", "/say-bind"): say_bind, ("POST", "/say-hotkey"): say_hotkey, ("POST", "/say-try"): say_try, ("POST", "/say-stop"): say_stop,
                          ("GET", "/state"): state, ("POST", "/settings"): settings_save, ("POST", "/key"): key, ("GET", "/key"): key_get,
                          ("GET", "/mine"): mine, ("GET", "/eleven-voices"): eleven_voices,
                          ("POST", "/eleven-key"): eleven_key, ("POST", "/eleven-fav"): eleven_fav,
                          ("POST", "/doubao-key"): doubao_key, ("POST", "/doubao-fav"): doubao_fav,
                          ("POST", "/doubao-clone"): doubao_clone,
                          ("POST", "/say"): say, ("POST", "/fav"): fav, ("POST", "/clone"): clone,
                          ("POST", "/delete"): delete}, a, page)
    current = load_settings()
    api = voice_api(current["model"])
    st = model_key_status(current["model"])
    print(f"默认模型:{current['model']}")
    print(f"{KEY_LABELS[api]} API key:" +
          (f"已配置 {st['masked']}" + (",本次新保存" if log["key_saved"] and not api else "") if st["configured"] else "未配置"))
    if current["model"] in BAILIAN_VOICE_MODELS:
        current_created = [v for v in created if v.startswith(current["model"] + "-")]
        print("本次创建的音色:" + (" ".join(current_created) if current_created else "无"))
    elif current["model"] == doubao.MODEL:
        print("本次创建的豆包复刻音色:" + (" ".join(doubao_created) or "无"))
    print(f"本次试听 {len({k[0] for k in takes})} 个音色,合成 {len(takes)} 次")
    if log["say_installed"] or log["openlogi"] or log["hotkey"]:
        hk = hotkey_status()
        print("选中朗读:" + ("已安装 ~/.local/bin/bailian-say" if log["say_installed"] else "")
              + (f";OpenLogi 已绑定 {log['openlogi']},重开 OpenLogi 后生效" if log["openlogi"] else "")
              + ((f";全局快捷键 {hk['label']}" + ("" if hk["running"] else "(小助手没在运行)")
                  + ("" if hk["trusted"] else ",还差辅助功能权限") if hk["installed"] else ";全局快捷键已移除")
                 if log["hotkey"] else ""))
    if current["model"] in BAILIAN_VOICE_MODELS:
        print_favorites_summary(current["model"])
    elif current["model"] == NEXT_MODEL:
        print("业务空间 ID:" + ("已配置" if current["workspace_id"] else "未配置"))
        print(f"声音描述:{current['description'] or '未设置'}")
    else:
        favs = api.favorites()
        print("当前收藏:" + (" ".join(v["voice"] for v in favs) if favs else "无") +
              (f"(默认 {favs[0]['voice']})" if favs else ""))


def cmd_delete(a):
    from dashscope.audio.tts_v2 import VoiceEnrollmentService
    init_dashscope()
    VoiceEnrollmentService().delete_voice(a.voice_id)
    print(f"已删除 {a.voice_id}")


# ---------- preview / gen / script ----------

def read_text(a, allow_default):
    if getattr(a, "file", None):
        return open(a.file, encoding="utf-8").read().strip()
    if a.text:
        return a.text
    if allow_default:
        return DEFAULT_SAMPLE
    sys.exit("请用 --text \"...\" 或 --file 文件 提供文本。")


def doubao_instruction(voice, instr, emotion):
    if is_bailian_voice(voice):
        sys.exit("Doubao-Seed-TTS-3.0 不能使用百炼音色 ID")
    try:
        doubao.check_voice(voice)
    except ValueError as e:
        sys.exit(str(e))
    return resolve_instruction(instr, emotion)


def validate_synthesis(voice, text, instr, a):
    model = a.synth_settings["model"]
    check_v4_options(model, text, getattr(a, "lang", None), getattr(a, "duration", None))
    if model == doubao.MODEL:
        doubao_instruction(voice, instr, a.emotion)
    elif model in BAILIAN_VOICE_MODELS:
        check_voice(voice, model)
        resolve_instruction(instr, a.emotion)
    elif instr or a.emotion or a.pitch != 1.0:
        sys.exit("当前模型不支持 --instruct / --emotion / --pitch 或 @instruct；请移除这些设置。Next 请在工作台设置声音描述。")
    elif model in eleven.MODELS:
        if not voice:
            sys.exit("请先在工作台收藏 ElevenLabs 音色，或用 -v 指定 ElevenLabs voice_id")
        if is_bailian_voice(voice):
            sys.exit("ElevenLabs 不能使用百炼音色 ID")
        if a.rate != 1.0 or a.volume != 50:
            sys.exit("ElevenLabs 不支持 --rate / --volume，请使用文本内音频标签")
    elif voice:
        sys.exit("Next 使用工作台声音描述，不支持 -v 或 @voice")
    if len(text) > READ_LIMIT_CAPS[model]:
        sys.exit(f"{model} 单段正文不能超过 {READ_LIMIT_CAPS[model]} 字符；请自行拆段，不会自动截断")
    if model == doubao.MODEL and not getattr(a, "activate", False):
        try:
            if doubao.needs_activation(voice):
                raise doubao.ActivationRequired(voice)
        except ValueError as e:
            sys.exit(str(e))


def cmd_preview(a):
    text = read_text(a, True)
    validate_synthesis(a.voice, text, a.instruct, a)
    instr = resolve_instruction(a.instruct, a.emotion)
    out = a.out or os.path.join(tempfile.gettempdir(), f"preview_{a.voice}.wav")
    if not a.out and a.synth_settings["model"] == doubao.MODEL and len(os.path.basename(out)) > 255:
        import hashlib
        digest = hashlib.sha256(a.voice.encode()).hexdigest()
        out = os.path.join(tempfile.gettempdir(), f"preview_{digest}.wav")
    print(f"🎙 {describe(a.voice, a.synth_settings['model'])}  | 指令:{instr or '无'}")
    print(f"✅ {out}  ({synth_to_file(a.voice, text, instr, a, out):.2f}s)")
    if sys.platform == "darwin":
        print("▶️ 播放中…"); subprocess.run(["afplay", out])


def cmd_gen(a):
    text = read_text(a, False)
    validate_synthesis(a.voice, text, a.instruct, a)
    instr = resolve_instruction(a.instruct, a.emotion)
    print(f"🎙 {describe(a.voice, a.synth_settings['model'])}  | 指令:{instr or '无'}")
    print(f"✅ {a.out}  ({synth_to_file(a.voice, text, instr, a, a.out):.2f}s)")


def parse_script(path, voice, instruct, model=MODEL, rate=1.0, lang=None):
    """脚本格式:每个非空行是一段;`#` 开头为注释;
    `@voice <音色>` / `@instruct <指令>` / `@rate <0.5-2.0>` 设置之后各段的音色、指令与语速,
    `@instruct` 留空即清除,`@rate` 留空即回到命令行的 --rate。
    `@lang <代码>` 设置之后各段的语种或方言,留空即回到命令行的 --lang;`@duration <秒>` 只管紧接着的那一段
    (这两项仅 qwen-audio-4-tts 支持)。"""
    segs, default_rate, default_lang, seconds, seconds_line = [], rate, lang, None, 0

    def check(n, **option):  # 逐行校验:后面被改写或没有用到的设置也要报错
        try:
            check_v4_options(model, **option)
        except SystemExit as e:
            sys.exit(f"{path}:{n} {e}")
    for n, line in enumerate(open(path, encoding="utf-8"), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("@"):
            key, _, val = line[1:].partition(" ")
            if key == "voice" and val.strip():
                voice = val.strip()
            elif key == "instruct":
                instruct = val.strip() or None
            elif key == "rate":
                try:
                    rate = float(val) if val.strip() else default_rate
                except ValueError:
                    rate = None
                if rate is None or not 0.5 <= rate <= 2.0:
                    sys.exit(f"{path}:{n} @rate 须为 0.5～2.0 的数字,留空则回到命令行的 --rate:{line}")
            elif key == "lang":
                lang = val.strip() or default_lang
                check(n, lang=val.strip())
            elif key == "duration":
                try:
                    seconds, seconds_line = float(val), n
                except ValueError:
                    sys.exit(f"{path}:{n} @duration 须为秒数:{line}")
                check(n, seconds=seconds)
            else:
                sys.exit(f"{path}:{n} 未知指令行:{line}(只支持 @voice / @instruct / @rate / @lang / @duration)")
            continue
        segs.append({"line": n, "voice": voice, "instruction": instruct, "rate": rate, "text": line,
                     **({"lang": lang} if lang else {}), **({"target_duration": seconds} if seconds is not None else {})})
        seconds = None
    if seconds is not None:
        sys.exit(f"{path}:{seconds_line} @duration 后面没有要合成的段落")
    if not segs:
        sys.exit(f"{path} 里没有可合成的文本行")
    for s in segs:
        if model in BAILIAN_VOICE_MODELS:
            check_voice(s["voice"], model)
        resolve_instruction(s["instruction"], None)  # 先校验长度,避免跑到一半才失败
    return segs


def srt_time(t):
    ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def cmd_script(a):
    segs = parse_script(a.file, a.voice, a.instruct, a.synth_settings["model"], a.rate, getattr(a, "lang", None))
    # 每段用自己的语速、语种与目标时长
    seg_args = lambda s: argparse.Namespace(**{**vars(a), "rate": s["rate"], "lang": s.get("lang"), "duration": s.get("target_duration")})
    for s in segs:
        validate_synthesis(s["voice"], s["text"], s["instruction"], seg_args(s))
        s["instruction"] = resolve_instruction(s["instruction"], a.emotion)
    os.makedirs(a.out_dir, exist_ok=True)
    t, srt = 0.0, []
    for i, s in enumerate(segs, 1):
        s["file"] = f"{i:03d}.wav"
        speed = "" if s["rate"] == 1.0 else f" | 语速 {s['rate']:g}"
        speed += (f" | {s['lang']}" if s.get("lang") else "") + (f" | 目标 {s['target_duration']:g}s" if "target_duration" in s else "")
        print(f"[{i}/{len(segs)}] {describe(s['voice'], a.synth_settings['model'])} | {s['instruction'] or '无指令'}{speed} | {s['text'][:30]}")
        s["duration"] = round(synth_to_file(s["voice"], s["text"], s["instruction"], seg_args(s),
                                            os.path.join(a.out_dir, s["file"])), 3)
        s["start"], s["end"] = round(t, 3), round(t + s["duration"], 3)
        subtitle = STRONG.sub("", TAG.sub("", s["text"])).strip()
        if subtitle:
            srt.append(f"{len(srt) + 1}\n{srt_time(s['start'])} --> {srt_time(s['end'])}\n{subtitle}\n")
        t = s["end"] + a.gap

    with wave.open(os.path.join(a.out_dir, "all.wav"), "wb") as out:
        out.setnchannels(1); out.setsampwidth(2); out.setframerate(24000)
        silence = b"\x00\x00" * round(24000 * a.gap)
        for i, s in enumerate(segs):
            with wave.open(os.path.join(a.out_dir, s["file"])) as w:
                out.writeframes(w.readframes(w.getnframes()))
            if i < len(segs) - 1:
                out.writeframes(silence)
    with open(os.path.join(a.out_dir, "subtitles.srt"), "w", encoding="utf-8") as f:
        f.write("\n".join(srt))
    with open(os.path.join(a.out_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"model": a.synth_settings["model"], "gap": a.gap, "total": round(t - a.gap, 3), "segments": segs},
                  f, ensure_ascii=False, indent=2)
    print(f"✅ {len(segs)} 段,总长 {t - a.gap:.2f}s → {a.out_dir}/(all.wav、subtitles.srt、manifest.json)")


# ---------- say:朗读选中文本(macOS) ----------
# 鼠标按键 / 快捷键触发:清理 Markdown → 截断 → 整段合成后播放。
# 每次朗读自成进程组,组 ID 记在 SAY_PID;再次触发时整组结束(含正在合成与播放的段落)。

SAY_DIR = os.path.expanduser("~/Library/Caches/bailian-tts/say")
SAY_PID = os.path.join(SAY_DIR, "reader.pid")
SAY_CLIP = os.path.join(SAY_DIR, "clipboard.txt")
SAY_LOG = os.path.expanduser("~/Library/Logs/bailian-tts-say.log")
SAY_WRAPPER = os.path.expanduser("~/.local/bin/bailian-say")
SAY_TRIGGER = "按键触发"
HOTKEY_TRIGGER = "快捷键触发"
AGENT_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"  # OpenLogi 后台进程、快捷指令运行命令时的 PATH
SAY_FIRST, SAY_SIZE = 80, 180  # 首段短一些,尽快开口;后续每段约 180 字


def clean_markdown(text):
    """去掉代码块与 Markdown 符号,只留要念的文字。选中的 <strong> 是原文排版,不当作重音标记。"""
    text = STRONG.sub("", text)
    text = re.sub(r"```.*?```", " ", text, flags=re.S)                    # 代码块不念
    text = re.sub(r"`([^`]*)`", r"\1", text)                              # 行内代码只留内容
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)                      # 图片
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)                  # 链接只念文字
    text = re.sub(r"^\s*(#{1,6}|>+|[-*+]|\d+[.)])\s+", "", text, flags=re.M)  # 标题、引用、列表符号
    text = re.sub(r"^\s*\|?[\s:|-]+\|[\s:|-]*$", "", text, flags=re.M)    # 表格分隔行
    text = re.sub(r"[*_~|#>]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def read_limit(settings, override=None):
    model = settings["model"]
    limit = override if override is not None else settings.get("read_limits", {}).get(model, DEFAULT_READ_LIMIT)
    if type(limit) is not int or not 1 <= limit <= READ_LIMIT_CAPS[model]:
        raise ValueError(f"朗读上限须为 1～{READ_LIMIT_CAPS[model]} 的整数")
    return limit


def truncate_text(text, limit):
    """超过 limit 字时在最后一个句末截断;句末太靠前就硬切并加省略号。"""
    if len(text) <= limit:
        return text
    head = text[:limit]
    cut = max(head.rfind(c) for c in "。！？!?；;.")
    return head[:cut + 1] if cut >= limit // 2 else head + "……"


def split_segments(text, first=SAY_FIRST, size=SAY_SIZE):
    """按句切段:首段不超过 first 字,其余不超过 size 字;超长的句子再按逗号切,找不到就硬切。"""
    pieces = []
    for sent in re.findall(r"[^。！？!?；;…\n]+[。！？!?；;…]*", text):
        while len(sent) > size:
            cut = max(sent.rfind(c, 0, size) for c in "，,、：: ")
            cut = cut + 1 if cut > size // 3 else size
            pieces.append(sent[:cut]); sent = sent[cut:]
        pieces.append(sent)
    parts, cur = [], ""
    for piece in pieces:
        if cur and len(cur) + len(piece) > (first if not parts else size):
            parts.append(cur); cur = ""
        cur += piece
    if cur.strip():
        parts.append(cur)
    return [p.strip() for p in parts if p.strip()]


def notify(text):
    subprocess.run(["osascript", "-e", f'display notification "{text}" with title "bailian-tts 朗读"'], check=False)


def pb_paste():
    return subprocess.run(["pbpaste"], capture_output=True, text=True).stdout


def pb_copy(text):
    subprocess.run(["pbcopy"], input=text, text=True)


# 选中即复制的终端:里面的程序接管鼠标时(如 Pi 全屏模式),选区由程序自己复制进剪贴板,
# 终端没有原生选区,按 Cmd+C 复制不到;这时 --save 存下的剪贴板就是刚选中的文字。
COPY_ON_SELECT_TERMINALS = {"com.mitchellh.ghostty", "com.stablyai.orca"}


def front_bundle_id():
    asn = subprocess.run(["lsappinfo", "front"], capture_output=True, text=True).stdout.strip()
    info = subprocess.run(["lsappinfo", "info", "-only", "bundleid", asn], capture_output=True, text=True).stdout
    m = re.search(r'bundleID="([^"]+)"', info)
    return m.group(1) if m else ""


def is_say_command(command):
    """只接受 Python 直接运行的插件朗读入口，不匹配正文或其他项目的 run.py。"""
    import shlex
    from pathlib import PurePath
    try:
        args = shlex.split(command)
    except ValueError:
        return False
    if not args or not PurePath(args[0]).name.lower().startswith("python"):
        return False
    i = 1
    while i < len(args) and args[i] in ("-I", "-u", "-B", "-E", "-s"):
        i += 1
    # macOS ps 不保留 argv 的引号，含空格的脚本路径会被拆开；只重组到第一个 .py 文件。
    for end in range(i, len(args)):
        if args[end].startswith("-"):
            return False
        if args[end].endswith(".py"):
            path = PurePath(" ".join(args[i:end + 1]))
            return (end + 1 < len(args) and args[end + 1] == "say"
                    and path.name in ("tts.py", "run.py")
                    and path.parts[-4:-1] == ("skills", "bailian-tts", "scripts"))
    return False


@contextmanager
def say_control():
    """串行执行停止、播放锁交接和 PID 注册。朗读仅支持 macOS。"""
    import fcntl
    os.makedirs(SAY_DIR, exist_ok=True)
    with open(os.path.join(SAY_DIR, "control.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _stop_previous_say():
    import signal
    try:
        with open(SAY_PID) as f:
            pid = int(f.read())
        if pid <= 1 or pid == os.getpid():
            return
        cmd = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True).stdout
        if is_say_command(cmd) and os.getpgid(pid) == pid:
            os.killpg(pid, signal.SIGTERM)
    except (OSError, ValueError):
        pass


def stop_previous_say():
    """停止整组朗读，并防止停止动作与新一轮 PID 注册互相覆盖。"""
    with say_control():
        _stop_previous_say()


@contextmanager
def say_session():
    """播放锁持有至任务结束；即使旧任务未立即退出也不并行播放。"""
    import fcntl
    os.makedirs(SAY_DIR, exist_ok=True)
    if os.getpgrp() != os.getpid():
        os.setpgrp()
    with open(os.path.join(SAY_DIR, "playback.lock"), "a") as playback:
        with say_control():
            _stop_previous_say()
            fcntl.flock(playback, fcntl.LOCK_EX)
            with open(SAY_PID, "w") as f:
                f.write(str(os.getpid()))
        try:
            yield playback.fileno()
        finally:
            # 仍持有播放锁，新任务尚不能注册；只清理自己的 PID。
            try:
                with open(SAY_PID) as f:
                    mine = f.read().strip() == str(os.getpid())
                if mine:
                    os.unlink(SAY_PID)
            except OSError:
                pass


def speak_segments(parts, voice, instr, a):
    """在独占播放会话内合成并播放，取消时结束整组子进程。返回是否全部念完。"""
    import shutil, signal
    from concurrent.futures import ThreadPoolExecutor
    tmp = tempfile.mkdtemp(prefix="bailian_say_")

    def interrupted(*_):  # 被打断:清掉临时音频后直接退出,不等合成线程
        shutil.rmtree(tmp, ignore_errors=True)
        os._exit(0)
    signal.signal(signal.SIGTERM, interrupted)

    def job(i):
        try:
            raw = synth_for_model(voice, parts[i], instr, a.synth_settings, a.rate, a.pitch, a.volume,
                                  **({"lang": a.lang} if getattr(a, "lang", None) else {}))
        except doubao.ActivationRequired as e:
            say_log(str(e))
            if a.clipboard:
                notify(str(e))
            sys.exit(str(e))
        except Exception as e:
            if a.synth_settings["model"] in BAILIAN_VOICE_MODELS:
                raise
            print(f"{a.synth_settings['model']} 合成失败: {e}", file=sys.stderr, flush=True)
            return None
        if not raw:
            return None
        path = os.path.join(tmp, f"{i}.wav")
        normalize(raw, path)
        return path

    try:
        with say_session() as playback_fd, ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(job, 0)
            for i in range(len(parts)):
                try:
                    path = fut.result()
                except Exception as e:  # 如找不到 ffmpeg:趁日志还开着记下原因,否则退出时 stderr 已关闭,原因丢失
                    print(f"第 {i + 1} 段处理失败: {e!r}", file=sys.stderr, flush=True)
                    path = None
                if not path:
                    notify(f"第 {i + 1} 段合成失败,详情见 {SAY_LOG}")
                    return False
                if i + 1 < len(parts):
                    fut = pool.submit(job, i + 1)
                subprocess.run(["afplay", path], pass_fds=(playback_fd,))
        return True
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


OPENLOGI_CONFIG = os.path.expanduser("~/.config/openlogi/config.toml")
# OpenLogi 鼠标按键工作流:存下剪贴板并清空 → 复制选中内容 → 朗读并还原剪贴板
OPENLOGI_WORKFLOW = ('{ Workflow = [ { RunShellCommand = "$HOME/.local/bin/bailian-say --save" }, '
                     '{ Delay = { millis = 120 } }, { PressKey = "Cmd+C" }, { Delay = { millis = 200 } }, '
                     '{ RunShellCommand = "$HOME/.local/bin/bailian-say --clipboard >/dev/null 2>&1 &" } ] }')
SHORTCUT_SCRIPT = "$HOME/.local/bin/bailian-say"
# 键盘快捷键:后台小助手用系统级接口注册 ⌃⌥⌘<字母>,按下后走鼠标中键同一流程(见 hotkey_helper.swift)
HOTKEY_LABEL = "com.legdonkey.bailian-tts.hotkey"
HOTKEY_APP = os.path.expanduser("~/Library/Application Support/bailian-tts/百炼朗读助手.app")
HOTKEY_BIN = os.path.join(HOTKEY_APP, "Contents", "MacOS", "bailian-hotkey")
HOTKEY_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hotkey_helper.swift")
HOTKEY_AGENT = os.path.expanduser(f"~/Library/LaunchAgents/{HOTKEY_LABEL}.plist")
HOTKEY_STATUS = os.path.join(SAY_DIR, "hotkey-status.json")
HOTKEY_ERR = os.path.expanduser("~/Library/Logs/bailian-tts-hotkey.log")
# macOS 虚拟键码(kVK_ANSI_*),与键盘布局的物理位置对应
KEYCODES = dict(zip("asdfhgzxcvbqweryt", [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17]),
                o=31, u=32, i=34, p=35, l=37, j=38, k=40, n=45, m=46)


def write_say_wrapper():
    """生成 ~/.local/bin/bailian-say:把参数转给当前这份 tts.py 的 say;路径失效时找插件缓存里最新的一份。"""
    import shlex
    tts = os.path.abspath(__file__)
    base_python = getattr(sys, "_base_executable", sys.executable)
    os.makedirs(os.path.dirname(SAY_WRAPPER), exist_ok=True)
    with open(SAY_WRAPPER, "w", encoding="utf-8") as f:
        f.write(f'''#!/bin/sh
# 由 bailian-tts 的 `tts.py say --install` 生成:把参数转给 tts.py say。
# 插件移动或升级后,原路径失效时自动改用 Claude Code 插件缓存里最新的 bailian-tts。
TTS={shlex.quote(tts)}
[ -f "$TTS" ] || TTS=$(ls -dt "$HOME"/.claude/plugins/cache/*/bailian-tts/*/skills/bailian-tts/scripts/tts.py "$HOME"/.codex/plugins/cache/*/bailian-tts/*/skills/bailian-tts/scripts/tts.py 2>/dev/null | head -1)
PYTHON={shlex.quote(base_python)}
[ -x "$PYTHON" ] || PYTHON=python3
exec "$PYTHON" "${{TTS%/*}}/run.py" say "$@"
''')
    os.chmod(SAY_WRAPPER, 0o755)
    return tts


def say_wrapper_status():
    """入口是否装好、指向哪份 tts.py、那份是否还在、是否就是当前这份。"""
    if not os.path.exists(SAY_WRAPPER):
        return {"installed": False, "path": tilde(SAY_WRAPPER)}
    import shlex
    with open(SAY_WRAPPER, encoding="utf-8") as f:
        m = re.search(r'^TTS=(.*)$', f.read(), re.M)
    targets = shlex.split(m.group(1)) if m else []
    target = targets[0] if targets else ""
    return {"installed": True, "path": tilde(SAY_WRAPPER), "target": tilde(target), "exists": os.path.isfile(target),
            "current": os.path.abspath(target) == os.path.abspath(__file__) if target else False}


def openlogi_status():
    """读 OpenLogi 配置:鼠标设备、各按键当前绑定(原文),以及哪些按键已经绑了 bailian-say。"""
    if not os.path.isfile(OPENLOGI_CONFIG):
        return {"found": False, "path": OPENLOGI_CONFIG}
    try:
        import tomllib
        cfg = tomllib.loads(open(OPENLOGI_CONFIG, encoding="utf-8").read())
    except ImportError:
        return {"found": True, "path": OPENLOGI_CONFIG, "error": "读取 OpenLogi 配置需要 Python 3.11 以上"}
    except Exception as e:
        return {"found": True, "path": OPENLOGI_CONFIG, "error": f"OpenLogi 配置解析失败:{str(e)[:200]}"}
    devices = []
    for dev_id, dev in (cfg.get("devices") or {}).items():
        ident = dev.get("identity") or {}
        if ident.get("kind", "mouse") != "mouse":
            continue
        raw = _openlogi_section_lines(dev_id)
        devices.append({"id": dev_id, "name": ident.get("display_name") or dev_id,
                        "bindings": {k: raw.get(k, "(多行配置)") for k in (dev.get("bindings") or {})}})
    return {"found": True, "path": OPENLOGI_CONFIG, "devices": devices}


def _openlogi_section_lines(dev_id):
    """设备 bindings 段里每个按键那一行的原文值(只用于展示)。"""
    lines, inside, out = open(OPENLOGI_CONFIG, encoding="utf-8").read().split("\n"), False, {}
    for line in lines:
        if line.startswith("["):
            inside = line.strip() == f'[devices."{dev_id}".bindings]'
            continue
        m = inside and re.match(r'\s*"?([A-Za-z0-9_]+)"?\s*=\s*(.+)$', line)
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def openlogi_bind(dev_id, button):
    """把设备的某个按键改为朗读工作流:先整份备份,再只改 bindings 段里这一行(没有就追加),
    改完用 TOML 解析器复核「只有这一项变了」,不满足就不写入。返回备份路径。"""
    import shutil, tomllib
    if not re.fullmatch(r"[A-Za-z0-9_]+", button):
        sys.exit("按键名只能是字母、数字和下划线")
    text = open(OPENLOGI_CONFIG, encoding="utf-8").read()
    before = tomllib.loads(text)
    if dev_id not in (before.get("devices") or {}):
        sys.exit("OpenLogi 配置里没有这个设备,刷新页面后再试")
    header, new_line = f'[devices."{dev_id}".bindings]', f"{button} = {OPENLOGI_WORKFLOW}"
    lines = text.split("\n")
    if header in (l.strip() for l in lines):
        i = [l.strip() for l in lines].index(header)
        j = next((k for k in range(i + 1, len(lines)) if lines[k].startswith("[")), len(lines))
        hit = next((k for k in range(i + 1, j) if re.match(rf'\s*"?{button}"?\s*=', lines[k])), None)
        if hit is not None:
            lines[hit] = new_line
        else:
            pos = j
            while pos > i + 1 and not lines[pos - 1].strip():
                pos -= 1
            lines.insert(pos, new_line)
    else:
        lines += ["", header, new_line]
    new = "\n".join(lines)
    try:
        after = tomllib.loads(new)
    except Exception:
        sys.exit("原配置里这个按键是多行写法,自动修改不安全,未做任何改动。请复制配置片段手动替换。")
    expect = tomllib.loads(f"x = {OPENLOGI_WORKFLOW}")["x"]
    got = after["devices"][dev_id].get("bindings", {}).pop(button, None)
    before["devices"][dev_id].setdefault("bindings", {}).pop(button, None)
    if got != expect or after != before:
        sys.exit("自动修改的结果和预期不一致,未做任何改动。请复制配置片段手动替换。")
    mode = os.stat(OPENLOGI_CONFIG).st_mode & 0o777
    backup = stamp = f"{OPENLOGI_CONFIG}.before-bailian-say-{time.strftime('%Y%m%d-%H%M%S')}"
    n = 1
    while os.path.exists(backup):  # 同一秒内多次修改也不覆盖上一份备份
        backup, n = f"{stamp}-{n}", n + 1
    shutil.copy2(OPENLOGI_CONFIG, backup)
    tmp = OPENLOGI_CONFIG + ".bailian-tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode), "w", encoding="utf-8") as f:
        f.write(new)
    os.replace(tmp, OPENLOGI_CONFIG)
    return backup


def _pbs_status():
    """系统服务快捷键表(defaults 域 pbs 的 NSServicesStatus);域不存在时为空。只读,用来避开已占用的组合。"""
    import plistlib
    r = subprocess.run(["defaults", "export", "pbs", "-"], capture_output=True)
    return plistlib.loads(r.stdout).get("NSServicesStatus", {}) if r.returncode == 0 and r.stdout else {}


def _launchctl(*a):
    return subprocess.run(["launchctl", *a], capture_output=True, text=True)


def hotkey_status():
    """全局快捷键:是否装好、在不在运行、绑的哪个字母、有没有辅助功能权限(小助手每 2 秒写一次状态文件)。"""
    import plistlib
    if not os.path.isfile(HOTKEY_AGENT):
        return {"installed": False, "running": False, "key": "", "label": "", "trusted": False}
    try:
        with open(HOTKEY_AGENT, "rb") as f:
            arg = str(plistlib.load(f)["ProgramArguments"][1])
    except Exception:  # 启动项被改坏也要能显示状态、能移除
        arg = ""
    key = next((k for k, c in KEYCODES.items() if str(c) == arg), "")
    running = "state = running" in _launchctl("print", f"gui/{os.getuid()}/{HOTKEY_LABEL}").stdout
    try:
        st = json.load(open(HOTKEY_STATUS))
    except (OSError, ValueError):
        st = {}
    err = open(HOTKEY_ERR, encoding="utf-8").read().strip().split("\n")[-1] if os.path.isfile(HOTKEY_ERR) else ""
    return {"installed": True, "running": running, "key": key, "label": f"⌃⌥⌘{key.upper()}" if key else "",
            "registered": st.get("registered", False), "trusted": st.get("trusted", False),
            "error": "" if running else err}


def _hotkey_build():
    """源码变了才重新编译:临时签名的程序一重编,系统就当成新程序,要重新开辅助功能权限。"""
    import hashlib, plistlib, shutil
    digest = hashlib.sha256(open(HOTKEY_SRC, "rb").read()).hexdigest()
    stamp = os.path.join(HOTKEY_APP, "Contents", "Resources", "source.sha256")
    if os.path.isfile(HOTKEY_BIN) and os.path.isfile(stamp) and open(stamp).read() == digest:
        return
    if not shutil.which("swiftc") or subprocess.run(["xcode-select", "-p"], capture_output=True).returncode:
        sys.exit("需要先安装 Command Line Tools:在「终端」里运行 xcode-select --install,装好后再点一键配置")
    tmp = HOTKEY_APP + ".bailian-tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(os.path.join(tmp, "Contents", "MacOS"))
    os.makedirs(os.path.join(tmp, "Contents", "Resources"))
    r = subprocess.run(["swiftc", "-swift-version", "5", "-O", "-o", os.path.join(tmp, "Contents", "MacOS", "bailian-hotkey"),
                        HOTKEY_SRC], capture_output=True, text=True)
    if r.returncode:
        shutil.rmtree(tmp, ignore_errors=True)
        sys.exit("编译快捷键小助手失败:" + (r.stderr or r.stdout).strip()[-300:])
    with open(os.path.join(tmp, "Contents", "Info.plist"), "wb") as f:
        plistlib.dump({"CFBundleIdentifier": HOTKEY_LABEL, "CFBundleName": "百炼朗读助手", "CFBundleDisplayName": "百炼朗读助手",
                       "CFBundleExecutable": "bailian-hotkey", "CFBundlePackageType": "APPL", "LSUIElement": True}, f)
    open(os.path.join(tmp, "Contents", "Resources", "source.sha256"), "w").write(digest)
    subprocess.run(["codesign", "--force", "-s", "-", "--identifier", HOTKEY_LABEL, tmp], check=True, capture_output=True)
    shutil.rmtree(HOTKEY_APP, ignore_errors=True)
    os.replace(tmp, HOTKEY_APP)


def hotkey_install(letter):
    """编译(需要时)并以 LaunchAgent 启动小助手,开机自动运行;已被系统服务占用的组合不用。"""
    import plistlib
    letter = (letter or "").lower()
    if letter not in KEYCODES:
        sys.exit("快捷键只能选一个英文字母")
    combo = lambda e: (frozenset(c for c in e if c in "@~^$"), e.lstrip("@~^$").lower())  # 修饰键顺序不固定
    taken = [k.split(" - ")[1] if k.count(" - ") >= 2 else k for k, v in _pbs_status().items()
             if isinstance(v, dict) and combo(v.get("key_equivalent", "")) == combo("@~^" + letter)]
    if taken:
        # 快捷指令做的服务在表里只记 UUID,换成快捷指令的名字
        names = subprocess.run(["shortcuts", "list", "--show-identifiers"], capture_output=True, text=True).stdout
        m = re.search(rf"^(.*) \({re.escape(taken[0])}\)$", names, re.M)
        sys.exit(f"⌃⌥⌘{letter.upper()} 已经给了「{m.group(1) if m else taken[0]}」,换一个字母")
    write_say_wrapper()  # 小助手要用 --save --hotkey,入口必须指向当前这份插件
    _hotkey_build()
    os.makedirs(SAY_DIR, exist_ok=True)
    for f in (HOTKEY_STATUS, HOTKEY_ERR):
        if os.path.exists(f):
            os.remove(f)
    os.makedirs(os.path.dirname(HOTKEY_AGENT), exist_ok=True)
    with open(HOTKEY_AGENT, "wb") as f:
        plistlib.dump({"Label": HOTKEY_LABEL, "ProgramArguments": [HOTKEY_BIN, str(KEYCODES[letter]), HOTKEY_STATUS],
                       "RunAtLoad": True, "ProcessType": "Interactive", "StandardErrorPath": HOTKEY_ERR}, f)
    domain = f"gui/{os.getuid()}"
    _launchctl("bootout", f"{domain}/{HOTKEY_LABEL}")
    for _ in range(30):  # bootout 返回时 launchd 可能还在拆旧服务,紧接着 bootstrap 会失败
        if _launchctl("print", f"{domain}/{HOTKEY_LABEL}").returncode:
            break
        time.sleep(0.1)
    r = _launchctl("bootstrap", domain, HOTKEY_AGENT)
    if r.returncode:
        time.sleep(0.5)
        r = _launchctl("bootstrap", domain, HOTKEY_AGENT)
    if r.returncode:
        sys.exit("启动快捷键小助手失败:" + r.stderr.strip()[-300:])
    for _ in range(20):  # 等小助手写出第一份状态
        if os.path.exists(HOTKEY_STATUS) or os.path.exists(HOTKEY_ERR) and os.path.getsize(HOTKEY_ERR):
            break
        time.sleep(0.1)


def hotkey_remove():
    """停掉并删除小助手与开机启动项。系统设置「辅助功能」里留下的条目需要用户自己删。"""
    import shutil
    _launchctl("bootout", f"gui/{os.getuid()}/{HOTKEY_LABEL}")
    for f in (HOTKEY_AGENT, HOTKEY_STATUS):
        if os.path.exists(f):
            os.remove(f)
    shutil.rmtree(HOTKEY_APP, ignore_errors=True)


def agent_env():
    """模拟鼠标按键触发时的环境:系统默认的短 PATH,没有终端里设置的 API key 等环境变量。"""
    return dict({k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "TMPDIR") if k in os.environ}, PATH=AGENT_PATH)


def say_env_check():
    """在按键触发的环境里运行 bailian-say --check,覆盖入口、Python、虚拟环境、ffmpeg 与 key。"""
    if not os.path.exists(SAY_WRAPPER):
        return None
    try:
        r = subprocess.run([SAY_WRAPPER, "--check"], env=agent_env(), stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "detail": str(e)[-300:]}
    return {"ok": r.returncode == 0, "detail": (r.stdout + r.stderr).strip()[-300:]}


def say_log(line):
    os.makedirs(os.path.dirname(SAY_LOG), exist_ok=True)
    with open(SAY_LOG, "a", encoding="utf-8") as f:
        f.write(f"\n--- {time.strftime('%F %T')} {line}\n")


def last_triggers():
    """日志里最近一次鼠标按键、快捷键触发的时间,读一遍日志同时取出;没有的为空字符串。"""
    found = {SAY_TRIGGER: "", HOTKEY_TRIGGER: ""}
    try:
        lines = open(SAY_LOG, encoding="utf-8").read().split("\n")
    except FileNotFoundError:
        return found
    for l in reversed(lines):
        for marker in found:
            if not found[marker] and l.startswith("--- ") and l.endswith(" " + marker):
                found[marker] = l[4:23]
        if all(found.values()):
            break
    return found


def say_check():
    """bailian-say --check:检查朗读要用的工具和 key,缺什么就以非 0 退出并列出来。"""
    import shutil
    settings, deps = load_settings(), deps_status()
    key = model_key_status(settings["model"])
    key_name = "豆包语音 API key" if settings["model"] == doubao.MODEL else "API Key"
    missing = [name for name, ok in [("ffmpeg", deps["ffmpeg"]), ("afplay", shutil.which("afplay")),
                                     ("dashscope", deps["dashscope"]), (key_name, key["configured"])] if not ok]
    if missing:
        sys.exit("按键触发时找不到:" + "、".join(missing) + "(PATH=" + os.environ["PATH"] + ")")
    print("按键环境正常")


def say_log_tail(n=12):
    try:
        return open(SAY_LOG, encoding="utf-8").read().strip().split("\n")[-n:]
    except FileNotFoundError:
        return []


def install_say():
    tts = write_say_wrapper()
    print(f"✅ 已生成 {SAY_WRAPPER}(指向 {tts})\n")
    print("任选一种触发方式(也可以在工作台的「选中朗读」页面里配置,鼠标按键可确认后自动写入):\n")
    print("① 鼠标按键(OpenLogi,~/.config/openlogi/config.toml 设备的 bindings 段,改后重开 OpenLogi):")
    print(f"MiddleClick = {OPENLOGI_WORKFLOW}\n")
    print("② 键盘快捷键:在工作台「选中朗读」→「键盘快捷键」一键配置(装一个后台小助手注册 ⌃⌥⌘S 等全局快捷键,需开一次辅助功能权限)。")
    print("   手动配置时用「快捷指令」:设置 → 高级 → 允许运行脚本;新建快捷指令,勾选「用作快速操作」,接收「文本」;")
    print(f"   添加「运行 Shell 脚本」,传递输入选「作为 stdin」,内容为:{SHORTCUT_SCRIPT}")
    print("   再到 系统设置 → 键盘 → 键盘快捷键 → 服务 里给它设快捷键。")


def cmd_say(a):
    if sys.platform != "darwin":
        sys.exit("say 只支持 macOS(依赖 pbpaste / pbcopy / afplay)")
    # 按键工作流和快捷指令里的 PATH 很短,合成要用 Homebrew 或 ~/.local/bin 里的 ffmpeg
    os.environ["PATH"] = (f"/opt/homebrew/bin:/usr/local/bin:{os.path.expanduser('~/.local/bin')}:"
                          + os.environ.get("PATH", "/usr/bin:/bin"))
    if a.install:
        return install_say()
    if a.check:
        return say_check()
    os.makedirs(SAY_DIR, exist_ok=True)
    # 按键工作流:--save 存下剪贴板文字并清空 → 按键发 Cmd+C 复制选中内容 → --clipboard 读出并还原剪贴板。
    # 只还原纯文字,图片等其它剪贴板内容不保留。Cmd+C 没复制到内容且前台是选中即复制的终端时,
    # 改读 --save 存下的文字。
    if a.save:
        say_log(HOTKEY_TRIGGER if a.hotkey else SAY_TRIGGER)
        stop_previous_say()
        open(SAY_CLIP, "w", encoding="utf-8").write(pb_paste())
        return pb_copy("")
    if a.clipboard:
        raw = pb_paste()
        saved = open(SAY_CLIP, encoding="utf-8").read() if os.path.exists(SAY_CLIP) else ""
        pb_copy(saved)
        # 关掉 stdout,告诉快捷键小助手剪贴板已还原,可以处理下一次按键;之后的输出都写进日志
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        if not raw.strip() and front_bundle_id() in COPY_ON_SELECT_TERMINALS:
            raw = saved
        if not raw.strip():
            say_log("没有选中文字:Cmd+C 没复制到内容")
            return notify("没有选中文字")
    else:
        raw = a.text if a.text is not None else sys.stdin.read()
        stop_previous_say()  # 没有 --save 这一步,在这里结束上一次
    a.synth_settings = load_settings()
    try:
        limit = read_limit(a.synth_settings, a.max)
    except ValueError as e:
        return notify(str(e))
    text = truncate_text(clean_markdown(raw), limit)
    # 截断附加的省略号也须落在当前接口的安全长度内。
    cap = READ_LIMIT_CAPS[a.synth_settings["model"]]
    if len(text) > cap:
        text = text[:cap - 2] + "……"
    if not text:
        return notify("没有可朗读的文字")
    model = a.synth_settings["model"]
    rate, pitch, volume = getattr(a, "rate", 1.0), getattr(a, "pitch", 1.0), getattr(a, "volume", 50)
    try:
        check_v4_options(model, lang=getattr(a, "lang", None))
        if model == doubao.MODEL:
            instr = doubao_instruction(a.voice, a.instruct, a.emotion)
        elif model in BAILIAN_VOICE_MODELS:
            check_voice(a.voice, model)
            instr = resolve_instruction(a.instruct, a.emotion)
        else:
            if a.instruct or a.emotion or pitch != 1.0:
                sys.exit("当前模型不支持 --instruct / --emotion / --pitch；请移除这些设置。Next 请在工作台设置声音描述。")
            if model in eleven.MODELS:
                if not a.voice:
                    sys.exit("请先在工作台收藏 ElevenLabs 音色，或用 -v 指定 ElevenLabs voice_id")
                if is_bailian_voice(a.voice):
                    sys.exit("ElevenLabs 不能使用百炼音色 ID")
                if rate != 1.0 or volume != 50:
                    sys.exit("ElevenLabs 不支持 --rate / --volume，请使用文本内音频标签")
            elif getattr(a, "explicit_voice", False):
                sys.exit("Next 使用工作台声音描述，不支持 -v")
            instr = None
    except SystemExit as e:
        if a.clipboard:
            say_log(f"校验失败:{e}")
            return notify(str(e))
        raise
    parts = [text]
    os.makedirs(os.path.dirname(SAY_LOG), exist_ok=True)
    with open(SAY_LOG, "a", encoding="utf-8") as log, redirect_stdout(log), redirect_stderr(log):
        print(f"\n--- {time.strftime('%F %T')} {model} {describe(a.voice, model)} {len(text)} 字,分 {len(parts)} 段 "
              f"{[len(p) for p in parts]}:{text[:40]}", flush=True)
        speak_segments(parts, a.voice, instr, a)


# ---------- CLI ----------

def add_synth_opts(sp, allow_activation=True):
    sp.add_argument("-v", "--voice", help=f"音色(默认:收藏的第 1 个,收藏为空时用当前模型的内置默认音色;复刻音色填 voice_id)")
    sp.add_argument("--instruct", help="自然语言指令(≤100 字符,汉字计 2)")
    sp.add_argument("--emotion", choices=list(EMOTION_ZH), help="情感快捷方式(未给 --instruct 时生效)")
    sp.add_argument("--rate", type=float, default=1.0, help="语速 0.5-2.0")
    sp.add_argument("--pitch", type=float, default=1.0, help="音调 0.5-2.0(豆包按半音换算成 -12~12)")
    sp.add_argument("--volume", type=int, default=50, help="音量 0-100(豆包换算成 0.5~2.0 倍)")
    sp.add_argument("--lang", help=f"语种、方言或口音代码,如 zh-sh 上海话、zh-yue 广东话(仅 {V4_MODEL};清单见 voices --model {V4_MODEL})")
    if allow_activation:
        sp.add_argument("--activate", action="store_true",
                        help=f"确认激活豆包后付费复刻音色:首次合成收取 {doubao.CLONE_FEE} 元音色槽位费并锁定音色")


def main():
    p = argparse.ArgumentParser(description=f"阿里百炼语音合成({MODEL})")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("voices", help="列出系统音色,或 --mine 列出复刻音色")
    sp.add_argument("--gender", choices=["女", "男"])
    sp.add_argument("--scene", help="按分组或适用场景筛选,如 精品中文 / 新闻播报 / 方言")
    sp.add_argument("--mine", action="store_true", help="列出账号下全部复刻音色(分本模型可用 / 属于其它模型)")
    sp.add_argument("--model", choices=list(BAILIAN_VOICE_MODELS), help="指定百炼音色模型(默认仅跟随工作台的 Flash/Plus/Qwen-Audio-4;Next/Eleven/豆包 须显式指定)")
    sp.set_defaults(func=cmd_voices)

    sp = sub.add_parser("preview", help="合成一句并试听"); add_synth_opts(sp)
    sp.add_argument("--text", help="自定义试听文本"); sp.add_argument("--out", help="保存路径")
    sp.add_argument("--duration", type=float, help=f"目标时长(秒,≤{V4_MAX_DURATION};仅 {V4_MODEL}。宜为自然时长的 0.5~2 倍)")
    sp.set_defaults(func=cmd_preview)

    sp = sub.add_parser("gen", help="合成整段并保存"); add_synth_opts(sp)
    sp.add_argument("--text", help="要合成的文本"); sp.add_argument("--file", help="从文件读取")
    sp.add_argument("--out", required=True, help="输出 wav 路径")
    sp.add_argument("--duration", type=float, help=f"目标时长(秒,≤{V4_MAX_DURATION};仅 {V4_MODEL}。宜为自然时长的 0.5~2 倍)")
    sp.set_defaults(func=cmd_gen)

    sp = sub.add_parser("script", help="按脚本逐段生成 + 字幕 + 拼接音轨"); add_synth_opts(sp)
    sp.add_argument("file", help="脚本文件(每行一段;@voice / @instruct / @rate / @lang / @duration 切换设置)")
    sp.add_argument("--out-dir", required=True, help="输出目录")
    sp.add_argument("--gap", type=float, default=0.3, help="段间静音秒数(默认 0.3)")
    sp.set_defaults(func=cmd_script)

    sp = sub.add_parser("clone", help="用本地录音或公网 URL 复刻音色")
    sp.add_argument("source", help="本地录音路径(m4a/mp3/wav 等,自动转码上传)或公网 http(s) URL")
    sp.add_argument("--prefix", help="百炼音色名前缀(字母数字,≤10 字符,自动转小写)")
    sp.add_argument("--name", help="豆包自定义名称（后付费音色）")
    sp.add_argument("--speaker-id", help="豆包已购买的音色 ID（预付费槽位）")
    sp.add_argument("--demo-out", help="豆包官方试听音频的 WAV 保存路径")
    sp.add_argument("--demo-text", help="豆包官方试听要念的台词(不填用官方默认)")
    sp.add_argument("--lang", choices=CLONE_LANGS, default="zh", help="录音语种(默认 zh)")
    sp.add_argument("--max-seconds", type=float, default=10.0, dest="max_seconds", help="参考音频最大时长 3-30 秒")
    sp.add_argument("--denoise", action="store_true", help="开启降噪/增强(录音有底噪时用)")
    sp.add_argument("--model", choices=(*BAILIAN_VOICE_MODELS, doubao.MODEL), help="指定复刻模型(默认跟随工作台的 Flash/Plus/Qwen-Audio-4/豆包)")
    sp.set_defaults(func=cmd_clone)

    sp = sub.add_parser("delete", help="删除一个复刻音色")
    sp.add_argument("voice_id")
    sp.set_defaults(func=cmd_delete)

    sp = sub.add_parser("status", help="检查运行环境与 API key(不联网)")
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("key", help="查看或保存 API key(校验后写入 ~/.dashscope_key,权限 600)")
    src = sp.add_mutually_exclusive_group()
    src.add_argument("--console", action="store_true", help="在默认浏览器打开百炼控制台的 API Key 页")
    src.add_argument("--clipboard", action="store_true", help="读取剪贴板里刚复制的 key,保存后清空剪贴板")
    src.add_argument("--stdin", action="store_true", help="从标准输入读取 key")
    sp.set_defaults(func=cmd_key)

    for name, page, desc in [("ui", "home", "打开本地配音工作台(开始 / 选音色 / 声音复刻 / 选中朗读;未配置 key 时先到「开始」)"),
                             ("pick-ui", "voices", "打开工作台的「选音色」(ui --page voices 的别名)"),
                             ("clone-ui", "clone", "打开工作台的「声音复刻」(ui --page clone 的别名)")]:
        sp = sub.add_parser(name, help=desc)
        sp.add_argument("--page", choices=["home", "voices", "clone", "say"], default=page, help=f"打开哪一栏(默认 {page})")
        sp.add_argument("--port", type=int, help="监听端口(默认沿用上次的端口,被占用时随机;0 为随机)")
        sp.add_argument("--no-open", action="store_true", dest="no_open", help="不自动打开浏览器")
        sp.set_defaults(func=cmd_ui)

    sp = sub.add_parser("say", help="朗读选中文本(macOS,配合鼠标按键或快捷键;整段合成后播放)")
    add_synth_opts(sp, allow_activation=False)
    sp.add_argument("--text", help="要朗读的文本(默认从 stdin 读)")
    sp.add_argument("--max", type=int, help="覆盖当前模型的朗读字数配置(未配置时 1500,超出优先在句末截断)")
    mode = sp.add_mutually_exclusive_group()
    sp.add_argument("--hotkey", action="store_true", help="与 --save 连用:由全局快捷键小助手触发,日志记为「快捷键触发」")
    mode.add_argument("--save", action="store_true", help="按键工作流第 1 步:结束上一次朗读,存下剪贴板文字并清空")
    mode.add_argument("--clipboard", action="store_true", help="按键工作流最后一步:朗读刚复制的文字并还原剪贴板")
    mode.add_argument("--check", action="store_true", help="检查朗读要用的 ffmpeg、依赖与 API Key(工作台用来模拟按键环境)")
    mode.add_argument("--install", action="store_true", help="生成 ~/.local/bin/bailian-say 并打印按键 / 快捷键配置")
    sp.set_defaults(func=cmd_say)

    sp = sub.add_parser("fav", help="管理收藏音色(第 1 个为默认音色)")
    sp.add_argument("action", nargs="?", choices=["list", "add", "rm"], default="list")
    sp.add_argument("voices", nargs="*", help="音色(add / rm 时必填,可多个)")
    sp.add_argument("--model", choices=list(BAILIAN_VOICE_MODELS), help="指定百炼音色模型(默认仅跟随工作台的 Flash/Plus/Qwen-Audio-4;Next/Eleven/豆包 须显式指定)")
    sp.set_defaults(func=cmd_fav)

    a = p.parse_args()
    if a.cmd == "fav" and a.action != "list" and not a.voices:
        p.error(f"fav {a.action} 需要至少一个音色")
    if a.cmd in ("gen", "preview", "script", "say"):
        a.synth_settings = load_settings()
        print(f"使用模型:{a.synth_settings['model']}", file=sys.stderr)
    if a.cmd in ("clone", "voices", "fav"):
        a.target_model = a.model or load_settings()["model"]
        if a.cmd == "clone" and a.target_model == doubao.MODEL:
            if a.prefix is not None or a.max_seconds != 10.0:
                p.error("--prefix 和 --max-seconds 只用于百炼")
            if bool(a.name) == bool(a.speaker_id):
                p.error("豆包声音复刻需要 --name（后付费）或 --speaker-id（预付费）二选一")
        elif a.target_model not in BAILIAN_VOICE_MODELS:
            cur = a.target_model
            sys.exit(f"当前默认模型 {cur} 不使用百炼音色库与声音复刻；请在工作台切换为 {' / '.join(BAILIAN_VOICE_MODELS)}，或显式传 --model 指定。")
        else:
            if a.cmd == "clone" and not a.prefix:
                p.error("clone 需要 --prefix")
            print(f"百炼音色管理使用:{a.target_model}", file=sys.stderr)
    a.explicit_voice = bool(getattr(a, "voice", None))
    if getattr(a, "voice", "") is None and not (getattr(a, "save", False) or getattr(a, "install", False)):
        if a.synth_settings["model"] == doubao.MODEL:
            a.voice, source = doubao.default_voice()
        elif a.cmd in ("gen", "preview", "script", "say") and a.synth_settings["model"] in eleven.MODELS:
            favs = eleven.favorites()
            a.voice, source = (favs[0]["voice"] if favs else ""), "ElevenLabs 收藏第 1 个"
        elif a.cmd in ("gen", "preview", "script", "say") and a.synth_settings["model"] == NEXT_MODEL:
            a.voice, source = "", "Next 声音描述"
        else:
            a.voice, source = default_voice(a.synth_settings["model"])
        print(f"未指定音色,使用{source}:{a.voice}", file=sys.stderr)
    try:
        a.func(a)
    except doubao.ActivationRequired as e:
        sys.exit(str(e))


if __name__ == "__main__":
    import run
    run.cli()
