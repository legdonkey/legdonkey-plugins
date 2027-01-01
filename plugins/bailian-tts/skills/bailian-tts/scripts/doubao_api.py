"""豆包语音合成 3.0 的密钥、音色收藏与 JSONL 流接口。"""
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


MODEL = "doubao-seed-tts-3.0"
MODELS = (MODEL,)
DEFAULT_VOICE = "multi_female_tuanzi_v3_uranus_bigtts"
TEXT_LIMIT = 10000
KEY_ENV = "DOUBAO_SPEECH_API_KEY"
KEY_PATH = os.path.expanduser("~/.config/bailian-tts/doubao.key")
FAV_PATH = os.path.expanduser("~/.config/bailian-tts/doubao-favorites.json")
CLONE_PATH = os.path.expanduser("~/.config/bailian-tts/doubao-clones.json")
CLONE_FEE = 138
CLONE_LANGS = {"zh": 0, "en": 1, "ja": 2, "es": 3, "id": 4, "pt": 5, "de": 6, "fr": 7,
               "ko": 8, "it": 9, "th": 10, "vi": 11, "ru": 12, "fil": 13, "ms": 14, "ar": 15}
CUSTOM_NAME_RE = re.compile(r"""\A
    (?![a-z]{2}_)
    (?!(?i:BV|(?:s|icl|mix|dit|wvae|moon|mercury|venus|earth|mars|
                 jupiter|saturn|uranus|neptune|pluto|umm)_))
    (?!.*_(?i:bigtts|bigtts_cc|tob|cs_tob|streaming)\Z)
    [A-Za-z][A-Za-z0-9_-]{6,254}[A-Za-z0-9]\Z""", re.VERBOSE)
KEY_CONSOLE = "https://console.volcengine.com/speech/new/setting/apikeys?projectName=default"
_CATALOG = Path(__file__).resolve().parent.parent / "references" / "doubao-voices.json"


def atomic_write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def read_key():
    key = os.environ.get(KEY_ENV, "").strip()
    if not key and os.path.exists(KEY_PATH):
        key = Path(KEY_PATH).read_text(encoding="utf-8").strip()
    return key


def key_status():
    key = read_key()
    return {"configured": bool(key), "masked": f"{key[:3]}…{key[-4:]}" if len(key) > 10 else "…" if key else "",
            "source": "env" if os.environ.get(KEY_ENV, "").strip() else "file"}


def save_key(key):
    key = key.strip() if isinstance(key, str) else ""
    if not re.fullmatch(r"[\x21-\x7e]{8,512}", key):
        raise ValueError("豆包语音 API Key 格式不正确，请重新复制")
    env = os.environ.get(KEY_ENV, "").strip()
    if env and env != key:
        raise ValueError(f"{KEY_ENV} 环境变量已有另一个 Key，请先修改或移除该变量")
    atomic_write(KEY_PATH, key + "\n")
    return key_status()


def catalog():
    return json.loads(_CATALOG.read_text(encoding="utf-8"))["voices"]


def voice_name(voice):
    return next((row["name"] for row in catalog() if row["voice"] == voice), voice)


def check_voice(voice):
    if not isinstance(voice, str) or not (re.fullmatch(r"[A-Za-z0-9_-]{1,100}", voice) or CUSTOM_NAME_RE.fullmatch(voice)):
        raise ValueError("豆包音色 ID 格式不正确")


def favorites():
    if not os.path.exists(FAV_PATH):
        return []
    return json.loads(Path(FAV_PATH).read_text(encoding="utf-8"))


def save_favorites(rows):
    cleaned = []
    for row in rows:
        voice = row["voice"]
        check_voice(voice)
        cleaned.append({"voice": voice, "name": (row.get("name") or voice_name(voice))[:200]})
    atomic_write(FAV_PATH, json.dumps(cleaned, ensure_ascii=False))
    return cleaned


def update_favorite(voice, name, action):
    check_voice(voice)
    rows = favorites()
    existing = next((row for row in rows if row["voice"] == voice), None)
    if action == "default":
        rows = [existing or {"voice": voice, "name": name}] + [row for row in rows if row["voice"] != voice]
    elif action == "add":
        if not existing:
            rows.append({"voice": voice, "name": name})
    elif action == "rm":
        rows = [row for row in rows if row["voice"] != voice]
    else:
        raise ValueError("不支持的收藏操作")
    return save_favorites(rows)


def default_voice():
    rows = favorites()
    return (rows[0]["voice"], "豆包收藏第 1 个") if rows else (DEFAULT_VOICE, "内置默认")


def _redact(value, key):
    return re.sub(re.escape(key) + r"|(?i:https?://\S+)",
                  lambda match: "[已隐藏 Key]" if match[0] == key else "[已隐藏 URL]", str(value))


def _request_error(error, key, status=None):
    error = error if isinstance(error, dict) else {}
    code = str(error.get("code") or "unknown")
    hint = ""
    if code == "insufficient_credits":
        hint = "免费额度已用完或账户余额不足"
    elif code in ("invalid_api_key", "missing_api_key", "unauthorized"):
        hint = "请在顶部模型设置中重新保存豆包语音 API Key"
    elif code in ("forbidden", "model_access_denied", "insufficient_permissions"):
        hint = "请确认已在豆包语音控制台开通语音合成大模型 3.0"
    elif code in ("voice_not_found", "voice_access_denied", "invalid_voice_id"):
        hint = "该音色不属于语音合成 3.0，或当前账号无权使用"

    prefix = "豆包语音请求失败" + (f"（HTTP {status}）" if status is not None else "")
    detail = f"{prefix}：{_redact(code, key)}：{_redact(error.get('message') or '服务端未提供错误详情', key)}"
    suffix = f"（request_id {_redact(error['request_id'], key)[:128]}）" if error.get("request_id") else ""
    if hint:
        suffix += "。" + hint
    return ValueError(detail[:600 - len(suffix)] + suffix)


def _http_error(response, key, status):
    try:
        error = json.load(response).get("error")
    except (ValueError, AttributeError, OSError, http.client.HTTPException):
        error = None
    return _request_error(error, key, status)


class ActivationRequired(ValueError):
    def __init__(self, voice):
        super().__init__(f"复刻音色 {voice} 尚未激活：首次合成将收取 {CLONE_FEE} 元音色槽位费，并锁定音色、不能再重新训练。"
                         "请先听官方试听确认效果；确认后在工作台点“确认并激活”，或在命令行加 --activate 重试")


def clones():
    try:
        return json.loads(Path(CLONE_PATH).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _account():
    """当前 Key 的指纹。激活记录只对写入它的那个 Key 有效，换账号后同名音色要重新确认。"""
    return hashlib.sha256(read_key().encode()).hexdigest()[:16]


def _activated(record):
    return record.get("activated") is True and record.get("account") == _account()


def _record_clone(voice, **fields):
    if fields.get("activated"):
        fields["account"] = _account()
    # 工作台和命令行可同时更新；丢失 S_ 音色的记录会绕过首次扣费确认。
    path = Path(CLONE_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path) + ".lock", "a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        rows = clones()
        rows.setdefault(voice, {"postpaid": True}).update(fields)
        atomic_write(CLONE_PATH, json.dumps(rows, ensure_ascii=False))


def is_custom_name(voice):
    return bool(isinstance(voice, str) and CUSTOM_NAME_RE.fullmatch(voice)
                and all(row["voice"] != voice for row in catalog()))


def _clone_error(response, key):
    try:
        body = json.load(response)
        error = body.get("error", body)
    except (ValueError, AttributeError, OSError, http.client.HTTPException):
        error = {}
    error = error if isinstance(error, dict) else {}
    code = str(error.get("code") or "unknown")
    message = error.get("message") or "服务端未提供错误详情"
    detail = f"豆包声音复刻请求失败（HTTP {response.status}）：{_redact(code, key)}：{_redact(message, key)}"
    logid = (response.headers or {}).get("X-Tt-Logid")
    suffix = f"（logid {_redact(logid, key)[:128]}）" if logid else ""
    if response.status == 401:
        suffix += "。请在顶部模型设置中重新保存豆包语音 API Key"
    elif response.status == 403:
        suffix += "。请确认已在豆包语音控制台开通声音复刻 2.0；使用自定义名称时还需开通后付费音色服务"
    if code == "45001123":
        suffix += "。该音色的训练次数已用完"
    elif code == "45001107":
        suffix += "。音色 ID 不存在，请在控制台核对"
    return ValueError(detail[:600 - len(suffix)] + suffix)


def _clone_request(action, payload, timeout):
    key = read_key()
    if not key:
        raise ValueError("请先在顶部模型设置中保存豆包语音 API Key")
    req = urllib.request.Request("https://voice.cn-beijing.volces.com/api/v3/tts/" + action,
                                 data=json.dumps(payload).encode(), headers={"Content-Type": "application/json",
                                                                           "X-Api-Request-Id": str(uuid.uuid4())})
    req.add_unredirected_header("X-Api-Key", key)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            if response.status != 200:
                raise _clone_error(response, key)
            body = json.load(response)
            voice = body["speaker_id"]
            check_voice(voice)
            return {"voice": voice, "status": int(body["status"]), "trainings_left": body.get("available_training_times"),
                    "demo_audio": next((s["demo_audio"] for s in body.get("speaker_status") or [] if s.get("demo_audio")), "")}
    except urllib.error.HTTPError as e:
        with e:
            raise _clone_error(e, key) from None
    except (OSError, http.client.HTTPException):
        raise ValueError("豆包声音复刻连接失败") from None
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError):
        raise ValueError("豆包声音复刻响应格式不正确") from None


def _speaker_fields(speaker_id, custom):
    if custom:
        return {"speaker_id": "custom_speaker_id", "custom_speaker_id": custom}
    return {"speaker_id": speaker_id}


def get_voice(voice, *, timeout=60):
    custom = clones().get(voice, {}).get("custom")
    if not custom and is_custom_name(voice):
        custom = voice
    return _clone_request("get_voice", _speaker_fields(voice, custom), timeout)


def needs_activation(voice):
    record = clones().get(voice, {})
    if _activated(record) or not (record.get("postpaid") or is_custom_name(voice)):
        return False
    status = get_voice(voice)["status"]
    if status == 4:
        _record_clone(voice, activated=True)
        return False
    if status == 2:
        return True
    raise ValueError(f"豆包复刻音色 {voice} 不存在或尚未训练成功")


def mark_activated(voice):
    record = clones().get(voice, {})
    if not _activated(record) and (record.get("postpaid") or is_custom_name(voice)):
        _record_clone(voice, activated=True)


def clone(wav_path, speaker_id=None, custom_name=None, language=0, denoise=False, demo_text=None):
    if bool(speaker_id) == bool(custom_name):
        raise ValueError("请填写自定义名称（后付费）或已购买的音色 ID（预付费），二选一")
    if custom_name:
        if not is_custom_name(custom_name):
            raise ValueError("自定义名称须以字母开头、字母或数字结尾，8–256 位，只含字母、数字、下划线和连字符，且不能使用官方音色的前后缀")
    else:
        check_voice(speaker_id)
    with open(wav_path, "rb") as wav:
        data = wav.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise ValueError("录音文件超过 10 MB")
    payload = _speaker_fields(speaker_id, custom_name)
    payload.update(audio={"data": base64.b64encode(data).decode("ascii"), "format": "wav"}, language=language)
    extra = {}
    if denoise:
        extra["enable_audio_denoise"] = True
    if demo_text and demo_text.strip():
        extra["demo_text"] = demo_text.strip()  # 官方试听念这段文字；不传时用官方默认台词
    if extra:
        payload["extra_params"] = extra
    result = _clone_request("voice_clone", payload, 180)
    if custom_name:
        # 注册成功便登记；即使随后查询失败，返回的 S_ ID 也必须经过扣费确认。
        _record_clone(result["voice"], custom=custom_name, activated=result["status"] == 4)
    deadline = time.monotonic() + 60
    for _ in range(30):
        if result["status"] in (2, 4) or time.monotonic() + 2 >= deadline:
            break
        time.sleep(2)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        result = get_voice(result["voice"], timeout=remaining)
    if custom_name and result["status"] == 4:
        mark_activated(result["voice"])
    return dict(result, ready=result["status"] in (2, 4), postpaid=bool(custom_name))


def fetch_demo(url):
    if not isinstance(url, str) or not url.startswith("https://") or not urllib.parse.urlsplit(url).hostname:
        raise ValueError("试听音频地址不正确")
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=60) as response:
            data = response.read(20 * 1024 * 1024 + 1)
    except (OSError, http.client.HTTPException):
        raise ValueError("官方试听音频下载失败") from None
    if len(data) > 20 * 1024 * 1024:
        raise ValueError("试听音频超过 20 MB")
    return data


def synth(text, voice, instruction=None, speed=1.0, activate=False, pitch=0, volume=1.0):
    """pitch 是音高偏移(-12~12 的整数),volume 是音量倍率(0.5~2.0),都是豆包接口自己的单位。"""
    check_voice(voice)
    if not text.strip() or len(text) > TEXT_LIMIT:
        raise ValueError("Doubao-Seed-TTS-3.0 每次合成限制为 10000 字符")
    key = read_key()
    if not key:
        raise ValueError("请先在顶部模型设置中保存豆包语音 API Key")
    if activate is not True and needs_activation(voice):
        raise ActivationRequired(voice)
    payload = {"text": text, "model_id": MODEL, "output_format": {"format": "mp3", "sample_rate": 24000}}
    settings = {}
    speed = max(0.5, min(2.0, speed))
    if speed != 1.0:
        settings["speed"] = speed
    pitch = max(-12, min(12, round(pitch)))
    if pitch:
        settings["pitch"] = pitch
    volume = max(0.5, min(2.0, volume))
    if volume != 1.0:
        settings["volume"] = volume
    if instruction and instruction.strip():
        settings["instructions"] = [instruction]
    if settings:
        payload["voice_settings"] = settings
    url = "https://voice.cn-beijing.volces.com/api/v3/text-to-speech/" + urllib.parse.quote(voice, safe="") + "/streaming"
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode(),
                                 headers={"Content-Type": "application/json", "X-Request-Id": str(uuid.uuid4())})
    req.add_unredirected_header("X-Api-Key", key)
    audio = bytearray()
    try:
        with urllib.request.urlopen(req, timeout=180) as response:
            if response.status != 200:
                raise _http_error(response, key, response.status)
            # HTTPResponse 按换行迭代，会合并跨 HTTP 数据块的半行。
            for line in response:
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                    kind = event["event"]
                    if kind == "audio":
                        audio.extend(base64.b64decode(event["audio"], validate=True))
                except (KeyError, ValueError, TypeError):
                    raise ValueError("豆包语音响应格式不正确") from None
                if kind == "error":
                    raise _request_error(event.get("error"), key)
                if kind == "final":
                    if not audio:
                        raise ValueError("豆包语音服务未返回音频")
                    break
            else:
                raise ValueError("豆包语音连接在完整音频返回前关闭")
    except urllib.error.HTTPError as e:
        with e:
            raise _http_error(e, key, e.code) from None
    except (OSError, http.client.HTTPException):
        raise ValueError("豆包语音连接失败或在完整音频返回前关闭") from None
    mark_activated(voice)
    return bytes(audio)
