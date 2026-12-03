"""离线检查豆包语音的本地配置与分块 HTTP 响应。"""
import http.client
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import urllib.error
import uuid

import doubao_api as api


def response(*chunks):
    wire = bytearray(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
    for chunk in chunks:
        wire.extend(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
    wire.extend(b"0\r\n\r\n")
    socket = Mock()
    socket.makefile.return_value = io.BufferedReader(io.BytesIO(wire))
    result = http.client.HTTPResponse(socket)
    result.begin()
    return result


AUDIO = b'{"event":"audio","audio":"YWJj"}\n'
FINAL = b'{"event":"final","is_final":true,"reason":"TTS_STREAM_FINAL_REASON_CLOSED"}\n'
KEY = "offline-secret-value"


class DoubaoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (patch.object(api, "KEY_PATH", Path(tmp.name) / "doubao.key"),
                  patch.object(api, "FAV_PATH", Path(tmp.name) / "doubao-favorites.json"),
                  patch.dict(os.environ, {api.KEY_ENV: ""})):
            p.start()
            self.addCleanup(p.stop)
        network = patch("urllib.request.urlopen", side_effect=AssertionError("意外发起了网络请求"))
        self.urlopen = network.start()
        self.addCleanup(network.stop)

    def test_key_storage_mask_permissions_and_priority(self):
        status = api.save_key(" " + KEY + "\n")
        self.assertEqual(status, {"configured": True, "source": "file", "masked": "off…alue"})
        self.assertEqual(api.KEY_PATH.stat().st_mode & 0o777, 0o600)
        self.assertEqual(api.read_key(), KEY)
        with patch.dict(os.environ, {api.KEY_ENV: "other-key"}):
            self.assertEqual(api.key_status(), {"configured": True, "source": "env", "masked": "…"})
            with self.assertRaisesRegex(ValueError, api.KEY_ENV):
                api.save_key("another-key")
        for value in ("x" * 7, "x" * 513, "invalid key", "invalid\x7fkey", "汉" * 10, None):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "豆包语音 API Key 格式不正确"):
                api.save_key(value)
        self.assertEqual(api.read_key(), KEY)
        self.urlopen.assert_not_called()

    def test_request_and_audio_across_http_chunks(self):
        api.save_key(KEY)
        request_ids = set()
        for speed, instruction, expected in ((1.0, None, None), (1.25, "温柔自然", {"speed": 1.25, "instructions": ["温柔自然"]}),
                                             (0.1, "", {"speed": 0.5}), (5, None, {"speed": 2.0})):
            with self.subTest(speed=speed):
                self.urlopen.side_effect = None
                self.urlopen.return_value = response(b'{"event":"ready"}\n' + AUDIO[:15], AUDIO[15:] + AUDIO + FINAL + b'bad\n')
                self.assertEqual(api.synth("[happy]你好", "clone-1", instruction, speed), b"abcabc")
                req = self.urlopen.call_args.args[0]
                self.assertEqual(self.urlopen.call_args.kwargs, {"timeout": 180})
                self.assertEqual(req.get_method(), "POST")
                self.assertEqual(req.full_url, "https://voice.cn-beijing.volces.com/api/v3/text-to-speech/clone-1/streaming")
                headers = {name.lower(): value for name, value in req.header_items()}
                request_ids.add(uuid.UUID(headers.pop("x-request-id")))
                self.assertEqual(headers, {"x-api-key": KEY, "content-type": "application/json"})
                payload = {"text": "[happy]你好", "model_id": "doubao-seed-tts-3.0",
                           "output_format": {"format": "mp3", "sample_rate": 24000}}
                if expected:
                    payload["voice_settings"] = expected
                self.assertEqual(json.loads(req.data), payload)
        self.assertEqual(len(request_ids), 4)

    def test_synth_validation_before_network(self):
        for text, voice, error in (("a", "../id", "音色 ID"), ("   ", "v", "10000 字符"),
                                   ("a" * 10001, "v", "10000 字符"), ("a", "v", "保存豆包语音 API Key")):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                api.synth(text, voice)
        self.urlopen.assert_not_called()

    def test_stream_errors_discard_audio(self):
        api.save_key(KEY)
        event = {"event": "error", "error": {"code": "voice_access_denied", "message": KEY, "request_id": "r123"}}
        for data, expected in ((AUDIO, "完整音频返回前关闭"), (FINAL, "未返回音频"),
                               (AUDIO + json.dumps(event).encode(), "豆包语音请求失败：voice_access_denied：[已隐藏 Key]（request_id r123）。该音色不属于语音合成 3.0，或当前账号无权使用"),
                               (AUDIO + b'{"event":"audio","audio":"!!"}\n' + FINAL, "响应格式不正确")):
            self.urlopen.side_effect = None
            self.urlopen.return_value = response(data)
            with self.subTest(expected=expected), self.assertRaises(ValueError) as raised:
                api.synth("你好", "v")
            self.assertIn(expected, str(raised.exception))
            self.assertNotIn(KEY, str(raised.exception))

    def test_http_error_status_hint_and_redaction(self):
        api.save_key(KEY)
        for status, code, hint in ((401, "invalid_api_key", "请在顶部模型设置中重新保存豆包语音 API Key"),
                                   (402, "insufficient_credits", "免费额度已用完或账户余额不足"),
                                   (403, "forbidden", "请确认已在豆包语音控制台开通语音合成大模型 3.0")):
            message = KEY + " https://example.org/test " + "错" * 800
            event = {"event": "error", "error": {"code": code, "message": message, "request_id": "r123"}}
            self.urlopen.side_effect = urllib.error.HTTPError("https://example.org", status, "", {}, io.BytesIO(json.dumps(event).encode()))
            with self.subTest(status=status), self.assertRaises(ValueError) as raised:
                api.synth("你好", "v")
            detail = str(raised.exception)
            self.assertTrue(detail.startswith(f"豆包语音请求失败（HTTP {status}）：{code}：[已隐藏 Key] [已隐藏 URL]"))
            self.assertIn("（request_id r123）", detail)
            self.assertIn(hint, detail)
            self.assertNotIn(KEY, detail)
            self.assertNotIn("example.org", detail)
            self.assertLessEqual(len(detail), 600)
        self.assertEqual(self.urlopen.call_count, 3)

    def test_catalog_and_favorites(self):
        rows = api.catalog()
        self.assertEqual(len(rows), 69)
        self.assertEqual(len({row["voice"] for row in rows}), 69)
        self.assertEqual(api.default_voice(), (api.DEFAULT_VOICE, "内置默认"))
        voice = api.DEFAULT_VOICE
        row = {"voice": voice, "name": "团子 3.0"}
        self.assertEqual(api.update_favorite(voice, "", "add"), [row])
        self.assertEqual(api.update_favorite(voice, "重复", "add"), [row])
        custom = {"voice": "custom-1", "name": "custom-1"}
        self.assertEqual(api.update_favorite("custom-1", "", "default"), [custom, row])
        self.assertEqual(api.default_voice(), ("custom-1", "豆包收藏第 1 个"))
        self.assertEqual(api.update_favorite("custom-1", "", "rm"), [row])
        self.assertEqual(api.save_favorites([{**row, "language": "中文"}]), [row])
        for action in ("add", "rm", "default"):
            with self.assertRaisesRegex(ValueError, "音色 ID"):
                api.update_favorite("../bad", "", action)
        self.assertEqual(api.favorites(), [row])


if __name__ == "__main__":
    unittest.main()
