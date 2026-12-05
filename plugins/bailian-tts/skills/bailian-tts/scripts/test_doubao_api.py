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
                  patch.object(api, "CLONE_PATH", Path(tmp.name) / "doubao-clones.json"),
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

    def test_pitch_and_volume_are_sent_only_when_changed_and_clamped(self):
        api.save_key(KEY)
        for kwargs, expected in (({}, None), ({"pitch": 0, "volume": 1.0}, None),
                                 ({"pitch": 7, "volume": 1.41}, {"pitch": 7, "volume": 1.41}),
                                 ({"pitch": -40, "volume": 9}, {"pitch": -12, "volume": 2.0}),
                                 ({"pitch": 3.6, "volume": 0.1}, {"pitch": 4, "volume": 0.5})):
            with self.subTest(kwargs=kwargs):
                self.urlopen.side_effect = None
                self.urlopen.return_value = response(AUDIO + FINAL)
                api.synth("你好", "clone-1", **kwargs)
                self.assertEqual(json.loads(self.urlopen.call_args.args[0].data).get("voice_settings"), expected)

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

    def clone_result(self, status=2, voice="S_sample123"):
        return response(json.dumps({"speaker_id": voice, "status": status, "available_training_times": 0,
                                    "speaker_status": [{"demo_audio": ""}, {"demo_audio": "https://demo.test/audio"}]}).encode())

    def test_clone_contract_and_record(self):
        api.save_key(KEY)
        wav = api.CLONE_PATH.with_suffix(".wav")
        wav.write_bytes(b"wav")
        ids = set()
        for custom in (None, "My-Voice_123"):
            speaker_id = None if custom else "S_sample123"
            self.urlopen.side_effect = [self.clone_result()]
            result = api.clone(wav, speaker_id, custom, language=3, denoise=bool(custom))
            self.assertEqual(result, {"voice": "S_sample123", "status": 2, "trainings_left": 0, "ready": True,
                                      "demo_audio": "https://demo.test/audio", "postpaid": bool(custom)})
            request = self.urlopen.call_args.args[0]
            self.assertEqual(request.get_method(), "POST")
            self.assertEqual(request.full_url, "https://voice.cn-beijing.volces.com/api/v3/tts/voice_clone")
            self.assertEqual(self.urlopen.call_args.kwargs, {"timeout": 180})
            headers = {k.lower(): v for k, v in request.header_items()}
            ids.add(uuid.UUID(headers.pop("x-api-request-id")))
            self.assertEqual(headers, {"content-type": "application/json", "x-api-key": KEY})
            payload = {"speaker_id": speaker_id or "custom_speaker_id", "language": 3, "audio": {"data": "d2F2", "format": "wav"}}
            if custom:
                payload.update(custom_speaker_id=custom, extra_params={"enable_audio_denoise": True})
            self.assertEqual(json.loads(request.data), payload)
            self.assertEqual(api.clones(), {"S_sample123": {"postpaid": True, "custom": custom, "activated": False}} if custom else {})
        self.assertEqual(len(ids), 2)

    def test_clone_sends_demo_text_only_when_given(self):
        api.save_key(KEY)
        wav = api.CLONE_PATH.with_suffix(".wav")
        wav.write_bytes(b"wav")
        for demo_text, expected in ((" 换一句台词 ", {"demo_text": "换一句台词"}), ("  ", None)):
            self.urlopen.side_effect = [self.clone_result()]
            api.clone(wav, custom_name="My-Voice_123", demo_text=demo_text)
            self.assertEqual(json.loads(self.urlopen.call_args.args[0].data).get("extra_params"), expected)

    def test_clone_validates_arguments_file_and_key_before_network(self):
        wav = api.CLONE_PATH.with_suffix(".wav")
        for name in ("S_abc12345", "zh_female_x1", "myvoice_bigtts", "short", api.DEFAULT_VOICE):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "自定义名称须以字母开头"):
                api.clone(wav, custom_name=name)
        for arguments in ({}, {"speaker_id": "S_sample123", "custom_name": "My-Voice_123"}):
            with self.assertRaisesRegex(ValueError, "二选一"):
                api.clone(wav, **arguments)
        with open(wav, "wb") as f:
            f.truncate(10 * 1024 * 1024 + 1)
        with self.assertRaisesRegex(ValueError, "超过 10 MB"):
            api.clone(wav, speaker_id="S_sample123")
        wav.write_bytes(b"wav")
        with self.assertRaisesRegex(ValueError, "保存豆包语音 API Key"):
            api.clone(wav, custom_name="My-Voice_123")
        self.assertTrue(api.is_custom_name("A" * 256))
        api.check_voice("A" * 256)
        self.assertFalse(api.is_custom_name("A" * 257))
        with patch.object(api, "catalog", return_value=[{"voice": "My-Voice_123"}]):
            with self.assertRaisesRegex(ValueError, "自定义名称须以字母开头"):
                api.clone(wav, custom_name="My-Voice_123")
        self.urlopen.assert_not_called()

    def test_clone_polls_using_registered_custom_name(self):
        api.save_key(KEY)
        wav = api.CLONE_PATH.with_suffix(".wav")
        wav.write_bytes(b"wav")
        self.urlopen.side_effect = [self.clone_result(1), self.clone_result(4)]
        with patch.object(api.time, "sleep") as sleep:
            result = api.clone(wav, custom_name="My-Voice_123")
        sleep.assert_called_once_with(2)
        req = self.urlopen.call_args.args[0]
        self.assertEqual(req.full_url, "https://voice.cn-beijing.volces.com/api/v3/tts/get_voice")
        self.assertEqual(json.loads(req.data), {"speaker_id": "custom_speaker_id", "custom_speaker_id": "My-Voice_123"})
        self.assertTrue(result["ready"])
        self.assertTrue(api.clones()["S_sample123"]["activated"])

    def test_pending_clone_keeps_guard_after_poll_deadline_or_query_failure(self):
        api.save_key(KEY)
        wav = api.CLONE_PATH.with_suffix(".wav")
        wav.write_bytes(b"wav")
        elapsed = 0
        def wait(seconds):
            nonlocal elapsed
            elapsed += seconds
        self.urlopen.side_effect = lambda *args, **kwargs: self.clone_result(1)
        with patch.object(api.time, "monotonic", side_effect=lambda: elapsed), patch.object(api.time, "sleep", side_effect=wait):
            result = api.clone(wav, custom_name="My-Voice_123")
        self.assertFalse(result["ready"])
        self.assertLessEqual(elapsed, 60)
        self.assertGreater(elapsed, 0)
        paths = [c.args[0].full_url.split("/")[-1] for c in self.urlopen.call_args_list]
        self.assertEqual(paths.count("voice_clone"), 1)
        self.assertEqual(paths[1:], ["get_voice"] * (len(paths) - 1))
        self.urlopen.side_effect = OSError("offline")
        with self.assertRaisesRegex(ValueError, "豆包声音复刻连接失败"):
            api.synth("试听", result["voice"])
        self.assertTrue(self.urlopen.call_args.args[0].full_url.endswith("/get_voice"))

    def test_concurrent_registrations_keep_each_postpaid_id(self):
        from concurrent.futures import ThreadPoolExecutor
        api.save_key(KEY)
        wav = api.CLONE_PATH.with_suffix(".wav")
        wav.write_bytes(b"wav")
        names = [f"My-Voice-{i}" for i in range(8)]
        self.urlopen.side_effect = lambda req, timeout: self.clone_result(2, "S_" + json.loads(req.data)["custom_speaker_id"])
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda name: api.clone(wav, custom_name=name), names))
        self.assertEqual(api.clones(), {r["voice"]: {"postpaid": True, "activated": False, "custom": name}
                                        for name, r in zip(names, results)})

    def test_needs_activation_and_status_cache(self):
        self.assertFalse(api.needs_activation(api.DEFAULT_VOICE))
        self.assertFalse(api.needs_activation("S_sample123"))
        self.urlopen.assert_not_called()
        api.save_key(KEY)
        voice = "My-Voice_123"
        self.urlopen.side_effect = [self.clone_result(0), self.clone_result(2), self.clone_result(4), self.clone_result()]
        with self.assertRaisesRegex(ValueError, "不存在或尚未训练成功"):
            api.needs_activation(voice)
        self.assertTrue(api.needs_activation(voice))
        self.assertFalse(api.needs_activation(voice))
        self.assertFalse(api.needs_activation(voice))
        self.assertEqual(api.clones()[voice], {"postpaid": True, "activated": True, "account": api._account()})
        self.assertEqual(self.urlopen.call_count, 3)
        self.assertEqual(json.loads(self.urlopen.call_args.args[0].data), {"speaker_id": "custom_speaker_id", "custom_speaker_id": voice})
        api.get_voice("S_sample123")
        self.assertEqual(json.loads(self.urlopen.call_args.args[0].data), {"speaker_id": "S_sample123"})
        self.urlopen.side_effect = OSError("offline")
        with self.assertRaisesRegex(ValueError, "豆包声音复刻连接失败"):
            api.needs_activation("Another-voice")

    def test_synth_requires_explicit_activation_then_reuses_record(self):
        api.save_key(KEY)
        wav = api.CLONE_PATH.with_suffix(".wav")
        wav.write_bytes(b"wav")
        self.urlopen.side_effect = [self.clone_result(), self.clone_result(), response(FINAL), response(AUDIO + FINAL), response(AUDIO + FINAL)]
        voice = api.clone(wav, custom_name="My-Voice_123")["voice"]
        self.urlopen.reset_mock()
        with self.assertRaisesRegex(api.ActivationRequired, "首次合成将收取 138 元音色槽位费"):
            api.synth("试听", voice)
        self.assertEqual([c.args[0].full_url.split("/")[-1] for c in self.urlopen.call_args_list], ["get_voice"])
        with self.assertRaisesRegex(ValueError, "未返回音频"):
            api.synth("确认", voice, activate=True)
        self.assertFalse(api.clones()[voice]["activated"])
        self.assertEqual(api.synth("确认", voice, activate=True), b"abc")
        self.assertEqual(api.clones()[voice], {"postpaid": True, "custom": "My-Voice_123", "activated": True,
                                               "account": api._account()})
        self.assertEqual(api.synth("朗读", voice), b"abc")
        self.assertEqual([c.args[0].full_url.split("/")[-1] for c in self.urlopen.call_args_list],
                         ["get_voice", "streaming", "streaming", "streaming"])
        # 换了 Key（另一个账号）后，同名音色的激活记录不再作数，要重新查询并确认
        api.save_key(KEY + "other")
        self.urlopen.reset_mock()
        self.urlopen.side_effect = [self.clone_result()]
        with self.assertRaises(api.ActivationRequired):
            api.synth("朗读", voice)
        self.assertEqual([c.args[0].full_url.split("/")[-1] for c in self.urlopen.call_args_list], ["get_voice"])

    def test_clone_http_errors_redact_details_and_keep_hints(self):
        api.save_key(KEY)
        for status, code, hint in ((403, "forbidden", "后付费音色服务"), (400, 45001123, "该音色的训练次数已用完"),
                                   (400, 45001107, "音色 ID 不存在"), (401, "unauthorized", "重新保存豆包语音 API Key")):
            payload = {"code": code, "message": KEY + " https://example.test/private " + "错" * 800}
            if status == 403:
                payload = {"event": "error", "error": payload}
            self.urlopen.side_effect = urllib.error.HTTPError("", status, "", {"X-Tt-Logid": "log123"}, io.BytesIO(json.dumps(payload).encode()))
            with self.subTest(status=status, code=code), self.assertRaises(ValueError) as e:
                api.get_voice("S_sample123")
            message = str(e.exception)
            self.assertTrue(message.startswith(f"豆包声音复刻请求失败（HTTP {status}）：{code}："))
            self.assertIn("（logid log123）", message)
            self.assertIn(hint, message)
            self.assertNotIn(KEY, message)
            self.assertNotIn("example.test", message)
            self.assertLessEqual(len(message), 600)
        self.urlopen.side_effect = urllib.error.HTTPError("", 500, "", {}, io.BytesIO(b"<html>"))
        with self.assertRaisesRegex(ValueError, "服务端未提供错误详情"):
            api.get_voice("S_sample123")

    def test_fetch_demo_is_bounded_and_has_no_api_key(self):
        api.save_key(KEY)
        with self.assertRaisesRegex(ValueError, "试听音频地址不正确"):
            api.fetch_demo("http://demo.test/audio")
        self.urlopen.assert_not_called()
        self.urlopen.side_effect = [io.BytesIO(b"demo"), io.BytesIO(b"x" * (20 * 1024 * 1024 + 1))]
        self.assertEqual(api.fetch_demo("https://demo.test/audio"), b"demo")
        request = self.urlopen.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(request.header_items(), [])
        self.assertEqual(self.urlopen.call_args.kwargs, {"timeout": 60})
        with self.assertRaisesRegex(ValueError, "超过 20 MB"):
            api.fetch_demo("https://demo.test/audio")


if __name__ == "__main__":
    unittest.main()
