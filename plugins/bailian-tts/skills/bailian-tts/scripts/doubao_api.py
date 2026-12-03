"""豆包语音合成 3.0 的密钥、音色收藏与 JSONL 流接口。"""
import base64
import http.client
import json
import os
from pathlib import Path
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid

from elevenlabs_api import atomic_write

MODEL = "doubao-seed-tts-3.0"
MODELS = (MODEL,)
DEFAULT_VOICE = "multi_female_tuanzi_v3_uranus_bigtts"
TEXT_LIMIT = 10000
KEY_ENV = "DOUBAO_SPEECH_API_KEY"
KEY_PATH = os.path.expanduser("~/.config/bailian-tts/doubao.key")
FAV_PATH = os.path.expanduser("~/.config/bailian-tts/doubao-favorites.json")
KEY_CONSOLE = "https://console.volcengine.com/speech/new/setting/apikeys?projectName=default"
_CATALOG = Path(__file__).resolve().parent.parent / "references" / "doubao-voices.json"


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
    if not isinstance(voice, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", voice):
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

    def redact(value):
        return re.sub(re.escape(key) + r"|(?i:https?://\S+)",
                      lambda match: "[已隐藏 Key]" if match[0] == key else "[已隐藏 URL]", str(value))

    prefix = "豆包语音请求失败" + (f"（HTTP {status}）" if status is not None else "")
    detail = f"{prefix}：{redact(code)}：{redact(error.get('message') or '服务端未提供错误详情')}"
    suffix = f"（request_id {redact(error['request_id'])[:128]}）" if error.get("request_id") else ""
    if hint:
        suffix += "。" + hint
    return ValueError(detail[:600 - len(suffix)] + suffix)


def _http_error(response, key, status):
    try:
        error = json.load(response).get("error")
    except (ValueError, AttributeError, OSError, http.client.HTTPException):
        error = None
    return _request_error(error, key, status)


def synth(text, voice, instruction=None, speed=1.0):
    check_voice(voice)
    if not text.strip() or len(text) > TEXT_LIMIT:
        raise ValueError("Doubao-Seed-TTS-3.0 每次合成限制为 10000 字符")
    key = read_key()
    if not key:
        raise ValueError("请先在顶部模型设置中保存豆包语音 API Key")
    payload = {"text": text, "model_id": MODEL, "output_format": {"format": "mp3", "sample_rate": 24000}}
    settings = {}
    speed = max(0.5, min(2.0, speed))
    if speed != 1.0:
        settings["speed"] = speed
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
                    return bytes(audio)
    except urllib.error.HTTPError as e:
        with e:
            raise _http_error(e, key, e.code) from None
    except (OSError, http.client.HTTPException):
        raise ValueError("豆包语音连接失败或在完整音频返回前关闭") from None
    raise ValueError("豆包语音连接在完整音频返回前关闭")
