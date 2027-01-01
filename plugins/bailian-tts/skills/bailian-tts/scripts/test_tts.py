"""模型配置、音色校验与合成请求契约测试，全部离线。"""
import importlib.util
from contextlib import nullcontext
import io
import json
import os
import shutil
from pathlib import Path
import tempfile
import sys
from types import SimpleNamespace
import unittest
import wave
from unittest.mock import MagicMock, patch

spec = importlib.util.spec_from_file_location("tts", Path(__file__).with_name("tts.py"))
tts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tts)


CLONE = tts.MODEL + "-ygd-" + "a" * 32
OLD_CLONE = "qwen-audio-3.1-tts-flash-ygd-" + "b" * 32
RETIRED = ("qwen-audio-3.1-tts-flash", "qwen-audio-3.1-tts-plus", "qwen-audio-3.1-tts-next", "eleven_v4", "eleven_v4_turbo")


class ModelTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for module, name, filename in ((tts, "SETTINGS_PATH", "settings.json"),
                                       (tts, "FAV_PATH", "favorites.txt"),
                                       (tts, "KEY_PATH", "bailian.key"),
                                       (tts.doubao, "KEY_PATH", "doubao.key"),
                                       (tts.doubao, "CLONE_PATH", "doubao-clones.json"),
                                       (tts.doubao, "FAV_PATH", "doubao-favorites.json")):
            p = patch.object(module, name, self.tmp.name + "/" + filename)
            p.start()
            self.addCleanup(p.stop)
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        network = patch("urllib.request.urlopen", side_effect=AssertionError("意外发起了网络请求"))
        self.urlopen = network.start()
        self.addCleanup(network.stop)

    def studio_routes(self):
        with patch.object(tts.LocalUI, "serve", autospec=True) as serve, patch.object(sys, "stdout", new=io.StringIO()):
            tts.cmd_ui(SimpleNamespace(page="voices", port=0, no_open=True))
        ui, _, routes, *_ = serve.call_args.args
        self.addCleanup(shutil.rmtree, ui.workdir)
        return ui, routes


class ModelTests(ModelTestBase):
    def test_generation_dispatches_selected_model(self):
        for model, expected in ((tts.MODEL, b"qwen"), (tts.doubao.MODEL, b"doubao")):
            args = SimpleNamespace(synth_settings={"model": model}, rate=1.0, pitch=1.0, volume=50)
            with self.subTest(model=model), patch.object(tts, "synth", return_value=b"qwen") as qwen, \
                    patch.object(tts.doubao, "synth", return_value=b"doubao") as doubao, \
                    patch.object(tts, "normalize") as normalize, patch.object(tts, "duration", return_value=1):
                tts.synth_to_file("voice123", "你好", None, args, "out.wav")
                normalize.assert_called_once_with(expected, "out.wav")
                self.assertEqual(qwen.call_count + doubao.call_count, 1)
                if model == tts.MODEL:
                    qwen.assert_called_once_with("voice123", "你好", None, 1.0, 1.0, 50, None, None)

    def test_doubao_cli_default_and_favorite(self):
        tts.save_settings({"model": tts.doubao.MODEL})
        for source, voice in (("内置默认", tts.doubao.DEFAULT_VOICE), ("豆包收藏第 1 个", "custom-1")):
            if voice == "custom-1":
                tts.doubao.update_favorite(voice, "", "add")
            for cmd, extra in (("gen", ["--out", "test.wav"]), ("preview", []), ("script", ["test.txt", "--out-dir", "out"]), ("say", [])):
                with self.subTest(source=source, cmd=cmd), patch.object(sys, "argv", ["tts.py", cmd, *extra]), \
                        patch.object(sys, "stderr", new=io.StringIO()) as err, patch.object(tts, "cmd_" + cmd) as run:
                    tts.main()
                self.assertEqual(run.call_args.args[0].voice, voice)
                self.assertIn("使用模型:" + tts.doubao.MODEL, err.getvalue())
                self.assertIn(f"未指定音色,使用{source}:{voice}", err.getvalue())

    def test_doubao_options_and_limits(self):
        model, voice = tts.doubao.MODEL, tts.doubao.DEFAULT_VOICE
        args = SimpleNamespace(synth_settings={"model": model}, rate=1.5, pitch=1.0, volume=50, emotion="happy")
        self.assertEqual(tts.READ_LIMIT_CAPS[model], 10000)
        tts.validate_synthesis(voice, "甲" * 10000, "轻" * 50, args)
        for vid, text, instr, change, expected in (
                (voice, "甲" * 10001, None, {}, "单段正文不能超过 10000 字符"),
                (voice, "甲", "轻" * 51, {}, "指令过长"),
                (tts.DEFAULT_VOICE, "甲", None, {}, "不能使用百炼音色 ID"),
                (OLD_CLONE, "甲", None, {}, "不能使用百炼音色 ID"),
                ("longanhuan_v3.1", "甲", None, {}, "不能使用百炼音色 ID")):
            with self.subTest(expected=expected, change=change), self.assertRaisesRegex(SystemExit, expected):
                tts.validate_synthesis(vid, text, instr, SimpleNamespace(**{**vars(args), **change}))
        source = Path(self.tmp.name) / "script.txt"
        source.write_text("[happy]第一段\n@instruct 温柔自然\n第二段", encoding="utf-8")
        args.file, args.voice, args.instruct, args.out_dir, args.gap = str(source), voice, None, self.tmp.name, 0

        def write_wav(raw, path):
            with tts.wave.open(path, "wb") as wav:
                wav.setparams((1, 2, 24000, 0, "NONE", ""))
                wav.writeframes(b"\x00\x00" * 240)

        with patch.object(tts.doubao, "synth", return_value=b"mp3") as synth, patch.object(tts, "normalize", side_effect=write_wav):
            tts.cmd_script(args)
        self.assertEqual([call.args for call in synth.call_args_list],
                         [("[happy]第一段", voice, "用开心的语气说话。", 1.5), ("第二段", voice, "温柔自然", 1.5)])

    def test_doubao_say_passes_instruction_rate_to_synth_and_plays_once(self):
        tts.save_settings({"model": tts.doubao.MODEL})
        argv = ["tts.py", "say", "--text", "[sighs]你好", "--instruct", "轻柔", "--rate", "0.9"]
        with patch.object(sys, "argv", argv), patch.object(sys, "platform", "darwin"), \
                patch.object(tts, "SAY_DIR", self.tmp.name), patch.object(tts, "SAY_LOG", self.tmp.name + "/say.log"), \
                patch.object(tts, "stop_previous_say"), patch.object(tts, "say_session", return_value=nullcontext(0)), \
                patch("signal.signal"), patch.object(tts.subprocess, "run") as play, patch.object(tts, "normalize") as normalize, \
                patch.object(tts.doubao, "synth", return_value=b"mp3") as synth, patch.object(sys, "stdout"), patch.object(sys, "stderr"):
            tts.main()
        synth.assert_called_once_with("[sighs]你好", tts.doubao.DEFAULT_VOICE, "轻柔", 0.9, activate=False)
        self.assertEqual(normalize.call_args.args[0], b"mp3")
        play.assert_called_once_with(["afplay", normalize.call_args.args[1]], pass_fds=(0,))

    def test_doubao_status_onboarding_and_active_key(self):
        tts.save_settings({"model": tts.doubao.MODEL})
        with patch.dict(os.environ, {"DASHSCOPE_API_KEY": "other-key", "PATH": "/usr/bin"}), patch.object(sys, "stdout", new=io.StringIO()) as out:
            tts.cmd_status(None)
            self.assertIn("✗ 豆包语音 API key 未配置", out.getvalue())
            self.assertEqual(out.getvalue().splitlines()[-1], "onboarding: 需要,运行 ui 在顶部模型设置中配置豆包语音 API Key")
            with self.assertRaisesRegex(SystemExit, "豆包语音 API key"):
                tts.say_check()
        with patch.dict(os.environ, {tts.doubao.KEY_ENV: "offline-test-key"}), patch.object(sys, "stdout", new=io.StringIO()) as out, \
                patch.object(tts.LocalUI, "serve", autospec=True) as serve:
            tts.doubao.update_favorite("custom-doubao", "", "add")
            tts.cmd_status(None)
            tts.cmd_ui(SimpleNamespace(page="voices", port=0, no_open=True))
            self.addCleanup(shutil.rmtree, serve.call_args.args[0].workdir)
            self.assertEqual(serve.call_args.args[-1], "voices")
            self.assertIn("环境变量 DOUBAO_SPEECH_API_KEY", out.getvalue())
            self.assertIn("当前收藏:custom-doubao(默认 custom-doubao)", out.getvalue())
            self.assertNotIn("offline-test-key", out.getvalue())

    def test_script_preflight_and_manifest_model(self):
        source, out = Path(self.tmp.name) / "script.txt", Path(self.tmp.name) / "dub"
        source.write_text("第一段\n@voice longanhuan_v3.1\n第二段", encoding="utf-8")
        args = SimpleNamespace(file=str(source), voice=tts.DEFAULT_VOICE, instruct=None, emotion=None, rate=1.0, pitch=1.0, volume=50, synth_settings={"model": tts.MODEL}, out_dir=str(out), gap=0.3)
        with patch.object(tts, "synth_to_file") as synth, self.assertRaisesRegex(SystemExit, "属于旧模型"):
            tts.cmd_script(args)
        synth.assert_not_called()
        source.write_text("第一段\n第二段", encoding="utf-8")

        def fake_audio(voice, text, instr, args, path):
            with tts.wave.open(path, "wb") as wav:
                wav.setparams((1, 2, 24000, 0, "NONE", ""))
                wav.writeframes(b"\x00\x00" * 240)
            return 0.01
        with patch.object(tts, "synth_to_file", side_effect=fake_audio), patch.object(sys, "stdout", new=io.StringIO()):
            tts.cmd_script(args)
        manifest = json.loads((out / "manifest.json").read_text())
        self.assertEqual((manifest["model"], len(manifest["segments"])), (tts.MODEL, 2))
        self.assertTrue((out / "subtitles.srt").exists())

    def test_local_ui_say_passes_settings_language_and_activation(self):
        ui = tts.LocalUI("studio.html")
        self.addCleanup(shutil.rmtree, ui.workdir)
        for options, expected in (({}, (tts.MODEL, None, False)), ({"settings": {"model": tts.MODEL}, "lang": "zh-sh"}, (tts.MODEL, "zh-sh", False)),
                                  ({"settings": {"model": tts.doubao.MODEL}, "activate": True}, (tts.doubao.MODEL, None, True))):
            def fake_audio(voice, text, instr, args, path):
                self.assertEqual((args.synth_settings["model"], args.lang, args.activate), expected)
                Path(path).write_bytes(b"audio")
                return 1
            with self.subTest(options=options), patch.object(tts, "synth_to_file", side_effect=fake_audio):
                self.assertEqual(ui.say("voice", "你好", **options)[1], 1)

    def test_settings_roundtrip(self):
        self.assertEqual(tts.load_settings()["model"], tts.MODEL)
        for model in (tts.doubao.MODEL, tts.MODEL):
            saved = tts.save_settings({"model": model})
            self.assertEqual(saved, {"model": model, "read_limits": {tts.MODEL: 1500, tts.doubao.MODEL: 1500}})
            self.assertEqual(saved, tts.load_settings())
            self.assertEqual(os.stat(tts.SETTINGS_PATH).st_mode & 0o777, 0o600)
        for model in RETIRED:
            with self.subTest(model=model), self.assertRaisesRegex(ValueError, "不支持的模型"):
                tts.save_settings({"model": model})
        self.assertEqual(tts.load_settings(), saved)

    def test_retired_model_falls_back_with_notice_until_saved(self):
        for model in RETIRED:
            Path(tts.SETTINGS_PATH).write_text(json.dumps({"model": model, "workspace_id": "llm-x", "description": "女声", "read_limits": {model: 800, tts.doubao.MODEL: 900}}))
            with self.subTest(model=model):
                self.assertEqual(tts.load_settings(), {"model": tts.MODEL, "retired_model": model, "read_limits": {tts.MODEL: 1500, tts.doubao.MODEL: 900}})
                with patch.object(tts, "cmd_gen") as gen, patch.object(sys, "argv", ["tts.py", "gen", "--text", "你好", "--out", "x.wav"]), patch.object(sys, "stderr", new=io.StringIO()) as err:
                    tts.main()
                self.assertEqual((gen.call_args.args[0].synth_settings["model"], gen.call_args.args[0].voice), (tts.MODEL, tts.DEFAULT_VOICE))
                self.assertIn(f"原默认模型 {model} 已不再支持,改用 {tts.MODEL}", err.getvalue())
        self.assertNotIn("retired_model", tts.save_settings({"model": tts.MODEL}))

    def test_per_model_read_limits_roundtrip_and_validation(self):
        base = {"model": tts.MODEL}
        tts.save_settings(dict(base, read_limits={tts.MODEL: 4000}))
        saved = tts.save_settings(dict(base, read_limits={tts.doubao.MODEL: 10000}))
        self.assertEqual(saved["read_limits"], {tts.MODEL: 4000, tts.doubao.MODEL: 10000})
        self.assertEqual(tts.save_settings(base), saved)
        for limits in ([1], {"unsupported": 10}, {tts.MODEL: True}, {tts.MODEL: "10"}, {tts.MODEL: 1.5}, {tts.MODEL: 0}, {tts.MODEL: 20001}, {tts.doubao.MODEL: 10001}):
            with self.subTest(limits=limits), self.assertRaises(ValueError):
                tts.save_settings(dict(base, read_limits=limits))
            self.assertEqual(tts.load_settings(), saved)

    def test_read_limit_configuration_and_cli_priority(self):
        settings = {"model": tts.doubao.MODEL, "read_limits": {tts.MODEL: 5000, tts.doubao.MODEL: 800}}
        self.assertEqual(tts.read_limit(settings), 800)
        self.assertEqual(tts.read_limit(settings, 1000), 1000)
        self.assertEqual(tts.read_limit({"model": tts.MODEL}), 1500)
        for limit in (0, 10001, True, "100"):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                tts.read_limit(settings, limit)

    def test_say_logs_and_notifies_when_ffmpeg_missing(self):
        import contextlib, signal
        a = SimpleNamespace(synth_settings={"model": tts.MODEL}, rate=1, pitch=1, volume=50)
        err = io.StringIO()
        with patch.object(tts, "say_session", lambda: contextlib.nullcontext(0)), patch.object(signal, "signal"), patch.object(tts, "synth", return_value=b"x") as synth, patch.object(tts, "normalize", side_effect=FileNotFoundError("ffmpeg")), patch.object(tts, "notify") as notify, patch.object(sys, "stderr", err):
            self.assertFalse(tts.speak_segments(["测试"], "voice", None, a))
            synth.assert_called_once_with("voice", "测试", None, 1, 1, 50, None, None)
        self.assertIn("ffmpeg", err.getvalue())
        notify.assert_called_once()

    def test_say_check_and_last_trigger(self):
        with tempfile.TemporaryDirectory() as root, patch.object(tts, "SAY_LOG", root + "/say.log"):
            self.assertEqual(tts.last_triggers(), {"按键触发": "", "快捷键触发": ""})
            Path(tts.SAY_LOG).write_text("\n--- 2026-10-30 10:00:00 按键触发\n\n--- 2026-10-30 10:00:01 qwen 3 字\n"
                                         "\n--- 2026-10-30 10:00:05 快捷键触发\n\n--- 2026-10-30 10:00:06 按键触发\n")
            # 两种来源分开记:「快捷键触发」不能被当成鼠标的「按键触发」
            self.assertEqual(tts.last_triggers(), {"按键触发": "2026-10-30 10:00:06", "快捷键触发": "2026-10-30 10:00:05"})
        with patch.object(tts, "load_settings", return_value={"model": tts.MODEL}), patch.object(tts, "deps_status", return_value={"ffmpeg": False, "dashscope": True}), patch.object(tts, "key_status", return_value={"configured": True}), patch.dict(os.environ, {"PATH": "/usr/bin"}):
            with self.assertRaises(SystemExit) as e:
                tts.say_check()
            self.assertIn("ffmpeg", str(e.exception.code))

    def test_say_respects_model_limit_and_interface_boundary(self):
        for model, configured, override, expected in [(tts.MODEL, 20000, None, 3000), (tts.MODEL, 20, None, 22), (tts.doubao.MODEL, 20, None, 22), (tts.doubao.MODEL, 20, 10, 12)]:
            with self.subTest(model=model, configured=configured, override=override):
                args = SimpleNamespace(install=False, check=False, save=False, clipboard=False, text="甲" * 3000,
                                       max=override, voice=tts.DEFAULT_VOICE if model == tts.MODEL else "voice123", instruct=None, emotion=None)
                settings = {"model": model, "read_limits": {model: configured}}
                stdout, stderr = sys.stdout, sys.stderr
                with tempfile.TemporaryDirectory() as root, patch.object(tts.sys, "platform", "darwin"), patch.object(tts, "SAY_DIR", root), patch.object(tts, "SAY_LOG", root + "/say.log"), patch.object(tts, "stop_previous_say"), patch.object(tts, "load_settings", return_value=settings), patch.object(tts, "speak_segments") as speak:
                    try:
                        tts.cmd_say(args)
                    finally:
                        sys.stdout, sys.stderr = stdout, stderr
                    self.assertEqual(len(speak.call_args.args[0]), 1)
                    self.assertEqual(len(speak.call_args.args[0][0]), expected)
                    self.assertEqual(speak.call_args.args[0][0].endswith("……"), expected < 3000)

    def test_say_uses_whole_truncated_text(self):
        raw = "甲" * 1000 + "。" + "乙" * 1000
        args = SimpleNamespace(install=False, check=False, save=False, clipboard=False, text=raw,
                               max=1500, voice="custom-1", instruct=None, emotion=None)
        settings = {"model": tts.doubao.MODEL}
        stdout, stderr = sys.stdout, sys.stderr
        with tempfile.TemporaryDirectory() as root, patch.object(tts.sys, "platform", "darwin"), patch.object(tts, "SAY_DIR", root), patch.object(tts, "SAY_LOG", root + "/say.log"), patch.object(tts, "stop_previous_say"), patch.object(tts, "load_settings", return_value=settings), patch.object(tts, "check_voice") as check, patch.object(tts, "speak_segments") as speak:
            try:
                tts.cmd_say(args)
            finally:
                sys.stdout, sys.stderr = stdout, stderr
            self.assertEqual(speak.call_args.args[0], ["甲" * 1000 + "。"])
            self.assertEqual(args.synth_settings, settings)
            check.assert_not_called()

    def test_clipboard_closes_stdout_after_restoring(self):
        # 快捷键小助手靠 stdout 关闭判断剪贴板已还原,所以必须先还原、再关、再合成
        args = SimpleNamespace(install=False, check=False, save=False, clipboard=True, text=None,
                               max=1500, voice="custom-1", instruct=None, emotion=None)
        order = []
        stdout, stderr = sys.stdout, sys.stderr
        with tempfile.TemporaryDirectory() as root, patch.object(tts.sys, "platform", "darwin"), patch.object(tts, "SAY_DIR", root), \
                patch.object(tts, "SAY_CLIP", root + "/clip.txt"), patch.object(tts, "SAY_LOG", root + "/say.log"), \
                patch.object(tts, "pb_paste", return_value="选中的字"), patch.object(tts, "pb_copy", side_effect=lambda t: order.append(("copy", t))), \
                patch.object(tts.os, "open", return_value=99), patch.object(tts.os, "dup2", side_effect=lambda a, b: order.append(("dup2", b))), \
                patch.object(tts, "load_settings", return_value={"model": tts.doubao.MODEL}), \
                patch.object(tts, "speak_segments", side_effect=lambda *a: order.append(("speak",))):
            Path(tts.SAY_CLIP).write_text("原剪贴板")
            try:
                tts.cmd_say(args)
            finally:
                sys.stdout, sys.stderr = stdout, stderr
        self.assertEqual(order, [("copy", "原剪贴板"), ("dup2", 1), ("speak",)])

    def test_check_voice_allows_only_current_model(self):
        with patch.object(sys, "stderr", new=io.StringIO()) as err:
            for voice in (tts.DEFAULT_VOICE, "Ethan_v4", CLONE, tts.MODEL + "-official-language"):
                tts.check_voice(voice)
                self.assertTrue(tts.is_bailian_voice(voice))
            self.assertEqual(err.getvalue(), "")
            tts.check_voice("new-unknown-voice")
            self.assertIn("⚠ new-unknown-voice 不在 " + tts.MODEL, err.getvalue())
        for voice, error in ((OLD_CLONE, "是为 qwen-audio-3.1-tts-flash 创建的复刻音色"), ("qwen-audio-3.1-tts-plus-short", "是为 其它模型 创建"), ("longanhuan_v3.1", "属于旧模型")):
            with self.subTest(voice=voice), self.assertRaisesRegex(SystemExit, error):
                tts.check_voice(voice)
            self.assertTrue(tts.is_bailian_voice(voice))
        self.assertFalse(tts.is_bailian_voice(tts.doubao.DEFAULT_VOICE))

    def test_validate_synthesis_length_and_instruction_boundaries(self):
        args = SimpleNamespace(synth_settings={"model": tts.MODEL}, rate=1.0, pitch=1.0, volume=50, emotion=None)
        for voice in (tts.DEFAULT_VOICE, CLONE):
            tts.validate_synthesis(voice, "甲" * 20000, "轻" * 50, args)
        for text, instr, error in (("甲" * 20001, None, "单段正文不能超过 20000 字符"), ("你好", "甲" * 51, "指令过长")):
            with self.subTest(error=error), self.assertRaisesRegex(SystemExit, error):
                tts.validate_synthesis(tts.DEFAULT_VOICE, text, instr, args)

    def test_main_uses_favorite_for_every_synthesis_command(self):
        tts.save_favorites([CLONE])
        for command, extra in (("gen", ["--text", "你好", "--out", "out.wav"]), ("preview", []),
                               ("script", ["input.txt", "--out-dir", "dub"]), ("say", ["--text", "你好"])):
            for explicit in ([], ["-v", "xunanchuan_v4"]):
                with self.subTest(command=command, explicit=explicit), patch.object(tts, "cmd_" + command) as handler, patch.object(sys, "argv", ["tts.py", command, *extra, *explicit]), patch.object(sys, "stderr", new=io.StringIO()):
                    tts.main()
                args = handler.call_args.args[0]
                self.assertEqual((args.voice, args.synth_settings["model"]), (explicit[1] if explicit else CLONE, tts.MODEL))

    def test_main_voice_management_requires_qwen_default_or_explicit_model(self):
        for command, extra in (("voices", []), ("fav", []), ("clone", ["sample.wav", "--prefix", "ygd"])):
            for model in tts.READ_LIMIT_CAPS:
                for explicit in ([], ["--model", tts.MODEL]):
                    with self.subTest(command=command, model=model, explicit=explicit), patch.object(tts, "load_settings", return_value={"model": model}), patch.object(tts, "cmd_" + command) as handler, patch.object(sys, "argv", ["tts.py", command, *extra, *explicit]), patch.object(sys, "stderr", new=io.StringIO()) as err:
                        if explicit or model == tts.MODEL:
                            tts.main()
                            self.assertEqual(handler.call_args.args[0].target_model, tts.MODEL)
                            continue
                        with self.assertRaises(SystemExit) as raised:
                            tts.main()
                        self.assertIn("只用于百炼" if command == "clone" else "显式传 --model", str(raised.exception) + err.getvalue())
                        handler.assert_not_called()

    def test_doubao_pitch_and_volume_are_converted_to_its_own_units(self):
        for pitch, volume, expected in ((1.0, 50, (0, 1.0)), (2.0, 100, (12, 2.0)), (0.5, 0, (-12, 0.5)),
                                        (1.5, 75, (7, 1.41)), (0.8, 25, (-4, 0.71)), (9, 500, (12, 2.0)), (0.1, -5, (-12, 0.5))):
            with self.subTest(pitch=pitch, volume=volume):
                self.assertEqual(tts.doubao_pitch_volume(pitch, volume), expected)
        args = SimpleNamespace(synth_settings={"model": tts.doubao.MODEL}, rate=1.0, pitch=1.5, volume=75, emotion=None)
        tts.validate_synthesis(tts.doubao.DEFAULT_VOICE, "你好", None, args)
        with patch.object(tts.doubao, "synth", return_value=b"mp3") as synth:
            tts.synth_for_model(tts.doubao.DEFAULT_VOICE, "你好", None, args.synth_settings, args.rate, args.pitch, args.volume)
        self.assertEqual(synth.call_args.kwargs, {"activate": False, "pitch": 7, "volume": 1.41})

    def test_script_rate_applies_per_segment_and_is_validated_first(self):
        source = Path(self.tmp.name) / "script.txt"
        source.write_text("第一段\n@rate 0.9\n第二段\n@rate\n第三段", encoding="utf-8")
        out = Path(self.tmp.name) / "dub"
        args = SimpleNamespace(file=str(source), voice=tts.DEFAULT_VOICE, instruct=None, emotion=None, rate=1.1, pitch=1.0,
                               volume=50, synth_settings={"model": tts.MODEL}, out_dir=str(out), gap=0.3)
        rates = []

        def fake_audio(voice, text, instr, seg_args, path):
            rates.append(seg_args.rate)
            with tts.wave.open(path, "wb") as wav:
                wav.setparams((1, 2, 24000, 0, "NONE", ""))
                wav.writeframes(b"\x00\x00" * 240)
            return 0.01

        with patch.object(tts, "synth_to_file", side_effect=fake_audio), patch.object(sys, "stdout", new=io.StringIO()):
            tts.cmd_script(args)
        self.assertEqual(rates, [1.1, 0.9, 1.1])
        self.assertEqual(args.rate, 1.1)
        manifest = json.loads((out / "manifest.json").read_text())
        self.assertEqual([s["rate"] for s in manifest["segments"]], [1.1, 0.9, 1.1])

        for line in ("@rate 快", "@rate 3", "@rate 0.4"):
            source.write_text("第一段\n" + line + "\n第二段", encoding="utf-8")
            with self.subTest(line=line), self.assertRaisesRegex(SystemExit, "@rate 须为"):
                tts.parse_script(str(source), tts.DEFAULT_VOICE, None)

    def test_clone_voice_passes_target_model_to_sdk_and_cli(self):
        service = MagicMock()
        service.create_voice.return_value = CLONE
        service.query_voice.return_value = {"status": "OK"}
        sdk = SimpleNamespace(VoiceEnrollmentService=MagicMock(return_value=service))
        with patch.dict(sys.modules, {"dashscope.audio.tts_v2": sdk}), patch.object(tts, "init_dashscope"), patch.object(sys, "stdout", new=io.StringIO()):
            self.assertEqual(tts.clone_voice("https://example.test/record.wav", "YGD"), (CLONE, True))
        self.assertEqual(service.create_voice.call_args.kwargs["target_model"], tts.MODEL)
        self.assertEqual(service.create_voice.call_args.kwargs["prefix"], "ygd")
        args = SimpleNamespace(source="sample.wav", prefix="ygd", lang="zh", max_seconds=10.0, denoise=False, target_model=tts.MODEL)
        with patch.object(tts, "clone_voice", return_value=(CLONE, True)) as clone, patch.object(sys, "stdout", new=io.StringIO()):
            tts.cmd_clone(args)
        clone.assert_called_once_with("sample.wav", "ygd", "zh", 10.0, False)

    def test_cmd_voices_and_list_mine(self):
        tts.save_favorites(["xunanchuan_v4"])
        args = SimpleNamespace(mine=False, gender=None, scene=None)
        with patch.object(sys, "stdout", new=io.StringIO()) as out:
            tts.cmd_voices(args)
        for text in (tts.MODEL + " 系统音色(共 33 个", "★xunanchuan_v4", "zh-sh(上海话)"):
            self.assertIn(text, out.getvalue())
        rows = [{"voice_id": "new-id", "target_model": tts.MODEL}, {"voice_id": "old-id", "target_model": "qwen-audio-3.1-tts-flash"}]
        args.mine = True
        with patch.object(tts, "fetch_custom_voices", return_value=rows), patch.object(sys, "stdout", new=io.StringIO()) as out:
            tts.cmd_voices(args)
        usable, other = out.getvalue().split("【不可用 · 属于其它模型】")
        self.assertIn("new-id", usable)
        self.assertNotIn("old-id", usable)
        self.assertIn("old-id", other)

    def test_cmd_fav_adds_removes_and_sets_default(self):
        self.assertEqual(tts.default_voice(), (tts.DEFAULT_VOICE, "内置默认"))
        with patch.object(sys, "stdout", new=io.StringIO()) as out:
            tts.cmd_fav(SimpleNamespace(action="add", voices=["xunanchuan_v4", CLONE]))
            self.assertEqual(tts.load_favorites(), ["xunanchuan_v4", CLONE])
            self.assertEqual(tts.default_voice(), ("xunanchuan_v4", "收藏第 1 个"))
            self.assertIn(tts.FAV_PATH, out.getvalue())
            with self.assertRaises(SystemExit):
                tts.cmd_fav(SimpleNamespace(action="add", voices=["yuxiaoyun_v3.1"]))
            tts.cmd_fav(SimpleNamespace(action="rm", voices=["xunanchuan_v4", CLONE]))
        self.assertEqual(tts.load_favorites(), [])

    def test_ui_state_returns_only_current_model_catalog_and_favorites(self):
        tts.save_favorites(["xunanchuan_v4"])
        _, routes = self.studio_routes()
        for model, count, favorite in ((tts.MODEL, 33, ["xunanchuan_v4"]), (tts.doubao.MODEL, 0, [])):
            settings = {"model": model}
            with self.subTest(model=model), patch.object(tts, "load_settings", return_value=settings):
                state = routes["GET", "/state"]({}, b"", "")
            self.assertEqual((state["model"], state["settings"], len(state["catalog"]), state["favorites"]), (model, settings, count, favorite))
            self.assertEqual(bool(state["languages"]), model == tts.MODEL)

    def test_doubao_studio_routes_and_preview_cache(self):
        tts.save_settings({"model": tts.doubao.MODEL})
        _, routes = self.studio_routes()
        def post(path, **body):
            return routes["POST", path]({}, json.dumps(body).encode(), "")

        key = post("/doubao-key", key="offline-secret-value")["key"]
        rows = post("/doubao-fav", voice=tts.doubao.DEFAULT_VOICE, action="add")["favorites"]
        state = routes["GET", "/state"]({}, b"", "")
        self.assertEqual(state["doubao_key"], key)
        self.assertTrue(key["configured"])
        self.assertFalse(state["key"]["configured"])
        self.assertEqual(state["doubao_favorites"], rows)
        self.assertEqual(state["doubao_console"], tts.doubao.KEY_CONSOLE)
        self.assertEqual(state["doubao_catalog"], tts.doubao.catalog())
        self.assertEqual(state["doubao_clones"], {})
        self.assertEqual(state["doubao_clone_fee"], 138)
        self.assertEqual(tts.describe(tts.doubao.DEFAULT_VOICE), f"团子 3.0({tts.doubao.DEFAULT_VOICE})")
        with patch.object(tts.doubao, "synth", return_value=b"mp3") as synth, \
                patch.object(tts, "normalize", side_effect=lambda raw, path: Path(path).write_bytes(raw)), \
                patch.object(tts, "duration", return_value=1), patch.object(tts, "check_voice") as bailian_check:
            args = {"voice": tts.doubao.DEFAULT_VOICE, "text": "[happy]你好", "instruct": "温柔"}
            self.assertFalse(post("/say", **args)["cached"])
            self.assertTrue(post("/say", **args)["cached"])
            synth.assert_called_once_with("[happy]你好", tts.doubao.DEFAULT_VOICE, "温柔", 1.0, activate=False)
            self.assertFalse(post("/say", **dict(args, instruct="开心"))["cached"])
            self.assertEqual(post("/say", **dict(args, voice=tts.DEFAULT_VOICE))["error"], "Doubao-Seed-TTS-3.0 不能使用百炼音色 ID")
            self.assertEqual(synth.call_count, 2)
            bailian_check.assert_not_called()

    def test_clone_cli_checks_model_specific_options(self):
        for model, args, error in ((tts.MODEL, [], "clone 需要 --prefix"),
                                   (tts.doubao.MODEL, [], "二选一"),
                                   (tts.doubao.MODEL, ["--name", "My-Voice", "--speaker-id", "S_a"], "二选一"),
                                   (tts.doubao.MODEL, ["--speaker-id", "S_a", "--prefix", "abc"], "只用于百炼"),
                                   (tts.doubao.MODEL, ["--name", "My-Voice", "--max-seconds", "15"], "只用于百炼")):
            with self.subTest(args=args, model=model), patch.object(sys, "argv", ["tts.py", "clone", "record.wav", *args]), \
                    patch.object(tts, "load_settings", return_value={"model": model}), \
                    patch.object(sys, "stderr", new=io.StringIO()) as err, self.assertRaises(SystemExit) as exc:
                tts.main()
            self.assertEqual(exc.exception.code, 2)
            self.assertIn(error, err.getvalue())
        self.urlopen.assert_not_called()

    def test_clone_cli_doubao_language_favorites_and_demo(self):
        wav = Path(self.tmp.name) / "tmp.wav"
        wav.touch()
        demo = str(Path(self.tmp.name) / "demo.wav")
        result = {"voice": "S_sample", "ready": True, "status": 2, "trainings_left": 15,
                  "demo_audio": "https://demo.test", "postpaid": True}
        argv = ["tts.py", "clone", "record.m4a", "--model", tts.doubao.MODEL, "--name", "My-Voice",
                "--lang", "fil", "--denoise", "--demo-out", demo]
        with patch.object(sys, "argv", argv), patch.object(sys, "stdout", new=io.StringIO()) as out, \
                patch.object(tts, "prepare_recording", return_value=wav) as prepare, \
                patch.object(tts.doubao, "clone", return_value=result) as clone, \
                patch.object(tts.doubao, "fetch_demo", return_value=b"demo"), \
                patch.object(tts, "normalize", side_effect=lambda raw, path: Path(path).write_bytes(raw)):
            tts.main()
        self.assertEqual(Path(demo).read_bytes(), b"demo")
        prepare.assert_called_once_with("record.m4a", 10)
        clone.assert_called_once_with(wav, custom_name="My-Voice", speaker_id=None, language=13, denoise=True, demo_text=None)
        self.assertEqual(set(tts.CLONE_LANGS), set(tts.doubao.CLONE_LANGS))
        self.assertFalse(wav.exists())
        self.assertEqual(tts.doubao.favorites(), [{"voice": "S_sample", "name": "My-Voice"}])
        self.assertEqual(out.getvalue().splitlines(), ["✅ 已创建豆包复刻音色:S_sample", "剩余训练次数:15", f"官方试听:{demo}",
                         "⚠ 首次合成将收取 138 元音色槽位费并锁定音色;请先听官方试听,确认后合成时加 --activate", "合成时用 -v S_sample"])
        with self.assertRaisesRegex(SystemExit, "只支持本地录音文件"):
            tts.doubao_clone_voice("https://demo.test/file", name="My-Voice")
        wav.touch()
        with patch.object(tts, "prepare_recording", return_value=wav), \
                patch.object(tts.doubao, "clone", side_effect=ValueError("次数已用完")), self.assertRaisesRegex(SystemExit, "✗ 复刻失败：次数已用完"):
            tts.doubao_clone_voice("input.wav", name="My-Voice")
        self.assertFalse(wav.exists())

    def test_gen_and_preview_require_explicit_activation(self):
        tts.save_settings({"model": tts.doubao.MODEL})
        voice = "My-Voice"
        for command in ("gen", "preview"):
            argv = ["tts.py", command, "--text", "你好", "--out", "test.wav", "-v", voice]
            with self.subTest(command=command), patch.object(sys, "argv", argv), \
                    patch.object(tts.doubao, "needs_activation", return_value=True), self.assertRaises(SystemExit) as exc:
                tts.main()
            self.assertEqual(exc.exception.code, str(tts.doubao.ActivationRequired(voice)))
            self.urlopen.assert_not_called()
            with patch.object(sys, "argv", argv + ["--activate"]), patch.object(tts.doubao, "needs_activation") as check, \
                    patch.object(tts.doubao, "synth", return_value=b"mp3") as synth, patch.object(tts, "normalize"), \
                    patch.object(tts, "duration", return_value=1), patch.object(tts.subprocess, "run"):
                tts.main()
            synth.assert_called_once_with("你好", voice, None, 1.0, activate=True)
            check.assert_not_called()
            with patch.object(sys, "argv", argv), patch.object(tts.doubao, "needs_activation", return_value=False), \
                    patch.object(tts.doubao, "synth", side_effect=tts.doubao.ActivationRequired(voice)), \
                    self.assertRaisesRegex(SystemExit, "首次合成将收取 138 元"):
                tts.main()

    def test_doubao_preview_supports_full_length_custom_name(self):
        tts.save_settings({"model": tts.doubao.MODEL})
        argv = ["tts.py", "preview", "-v", "A" * 256, "--activate"]
        with patch.object(sys, "argv", argv), patch.object(tts.subprocess, "run"), \
                patch.object(tts, "synth_to_file", return_value=1) as synth:
            tts.main()
        self.assertLessEqual(len(Path(synth.call_args.args[-1]).name), 255)

    def test_prepare_recording_uses_model_duration_minimum(self):
        source = str(Path(self.tmp.name) / "voice.wav")
        Path(source).touch()
        for minimum, seconds, valid, hint in ((5, 5, True, True), (10, 9.9, False, False),
                                              (10, 10, True, False), (10, 60, True, False), (10, 60.1, False, False)):
            with self.subTest(minimum=minimum, seconds=seconds), patch.object(tts.subprocess, "run", return_value=SimpleNamespace(returncode=0)), \
                    patch.object(tts, "duration", return_value=seconds), patch.object(sys, "stderr", new=io.StringIO()) as err:
                if valid:
                    os.unlink(tts.prepare_recording(source, minimum))
                else:
                    with self.assertRaisesRegex(SystemExit, f"{minimum}~60 秒之间"):
                        tts.prepare_recording(source, minimum)
                self.assertEqual("推荐 10~20 秒" in err.getvalue(), hint)

    def test_say_activation_exits_without_playing_or_charging(self):
        tts.save_settings({"model": tts.doubao.MODEL})
        tts.doubao.save_key("offline-test-key")
        argv = ["tts.py", "say", "-v", "My-Voice", "--text", "你好"]
        with patch.object(sys, "argv", argv), patch.object(sys, "platform", "darwin"), \
                patch.object(tts, "SAY_DIR", self.tmp.name), patch.object(tts, "SAY_LOG", self.tmp.name + "/say.log"), \
                patch.object(tts, "stop_previous_say"), patch.object(tts, "say_session", return_value=nullcontext(0)), \
                patch("signal.signal"), patch.object(tts.subprocess, "run") as play, \
                patch.object(tts.doubao, "get_voice", return_value={"status": 2}), self.assertRaisesRegex(SystemExit, "首次合成将收取 138 元"):
            tts.main()
        play.assert_not_called()
        self.urlopen.assert_not_called()
        with patch.object(sys, "argv", argv + ["--activate"]), patch.object(sys, "stderr", new=io.StringIO()) as err, self.assertRaises(SystemExit):
            tts.main()
        self.assertIn("unrecognized arguments: --activate", err.getvalue())

    def test_script_checks_all_voices_and_passes_activation_to_each_segment(self):
        tts.save_settings({"model": tts.doubao.MODEL})
        script = Path(self.tmp.name) / "input.txt"
        script.write_text("第一段\n@voice My-Voice\n第二段", encoding="utf-8")
        out = Path(self.tmp.name) / "output"
        argv = ["tts.py", "script", str(script), "--out-dir", str(out)]
        with patch.object(sys, "argv", argv), patch.object(tts.doubao, "needs_activation", side_effect=[False, True]), \
                patch.object(tts.doubao, "synth") as synth, self.assertRaisesRegex(SystemExit, "首次合成将收取 138 元"):
            tts.main()
        synth.assert_not_called()
        self.assertFalse(out.exists())

        def normalize(raw, path):
            with tts.wave.open(path, "wb") as wav:
                wav.setparams((1, 2, 24000, 0, "NONE", ""))
                wav.writeframes(b"\x00\x00" * 240)

        with patch.object(sys, "argv", argv + ["--activate"]), patch.object(tts.doubao, "synth", return_value=b"mp3") as synth, \
                patch.object(tts, "normalize", side_effect=normalize):
            tts.main()
        self.assertEqual([(c.args[1], c.kwargs) for c in synth.call_args_list],
                         [(tts.doubao.DEFAULT_VOICE, {"activate": True}), ("My-Voice", {"activate": True})])

    def test_doubao_ui_activation_requires_json_true_and_caches_only_success(self):
        tts.save_settings({"model": tts.doubao.MODEL})
        ui, routes = self.studio_routes()
        voice = "My-Voice"
        args = {"voice": voice, "text": "你好"}
        def post(**extra):
            return routes["POST", "/say"]({}, json.dumps(dict(args, **extra)).encode(), "")

        def synth(text, voice, instr, rate, activate):
            if not activate:
                raise tts.doubao.ActivationRequired(voice)
            tts.doubao.mark_activated(voice)
            return b"audio"

        with patch.object(tts.doubao, "synth", side_effect=synth) as call, patch.object(tts, "duration", return_value=1), \
                patch.object(tts, "normalize", side_effect=lambda raw, path: Path(path).write_bytes(raw)):
            for options in ({}, {"activate": False}, {"activate": "true"}, {"activate": 1}):
                self.assertEqual(post(**options), {"error": str(tts.doubao.ActivationRequired(voice)), "needs_activation": True, "fee": 138})
                self.assertFalse(ui.audio)
            result = post(activate=True)
            self.assertFalse(result["cached"])
            self.assertTrue(result["clones"][voice]["activated"])
            self.assertTrue(post()["cached"])
            self.assertEqual(call.call_count, 5)

    def test_studio_doubao_clone_uses_only_official_demo(self):
        ui, routes = self.studio_routes()
        clone = routes["POST", "/doubao-clone"]
        self.assertIn("请刷新页面", clone({}, b"", "audio/wav")["error"])
        tts.save_settings({"model": tts.doubao.MODEL})
        result = {"voice": "S_sample", "ready": True, "status": 2, "postpaid": True,
                  "trainings_left": 15, "demo_audio": "https://demo.test/audio"}
        with patch.object(tts, "doubao_clone_voice", return_value=result) as create, \
                patch.object(tts.doubao, "fetch_demo", return_value=b"demo") as fetch, \
                patch.object(tts, "normalize", side_effect=lambda raw, path: Path(path).write_bytes(raw)), \
                patch.object(tts.doubao, "synth") as synth:
            data = clone({"name": "My-Voice", "denoise": "1"}, b"recording", "audio/mp4")
            path = Path(create.call_args.args[0])
            self.assertEqual((path.suffix, path.read_bytes()), (".m4a", b"recording"))
            self.assertEqual(create.call_args.kwargs, {"name": "My-Voice", "speaker_id": None, "denoise": True, "demo_text": None})
            self.assertEqual(set(data), {"voice", "ready", "postpaid", "trainings_left", "audio", "favorites", "clones"})
            self.assertEqual(ui.audio[data["audio"].split("&k=")[1]], b"demo")
            fetch.assert_called_once_with(result["demo_audio"])
            fetch.side_effect = ValueError("官方试听音频下载失败")
            result["ready"] = False
            data = clone({"speaker_id": "S_sample"}, b"recording", "audio/wav")
            self.assertEqual(data["audio"], "")
            self.assertEqual(data["error"], "音色仍在训练中,请稍后再试听")
            synth.assert_not_called()

    def test_ui_bailian_management_rejects_doubao_before_side_effects(self):
        ui, routes = self.studio_routes()
        for method, path, payload in (("GET", "/mine", {}), ("POST", "/fav", {"voice": tts.DEFAULT_VOICE, "action": "add"}),
                                      ("POST", "/clone", {}), ("POST", "/say", {"voice": tts.DEFAULT_VOICE, "text": "你好", "clone": True})):
            with self.subTest(path=path), patch.object(tts, "load_settings", return_value={"model": tts.doubao.MODEL}), patch.object(tts, "fetch_custom_voices") as fetch, patch.object(tts, "clone_voice") as clone, patch.object(tts, "save_favorites") as save, patch.object(ui, "say") as say:
                with self.assertRaisesRegex(SystemExit, "请先在顶部切换为 Qwen-Audio-4"):
                    routes[method, path]({}, json.dumps(payload).encode(), "audio/wav" if path == "/clone" else "")
                for call in (fetch, clone, save, say):
                    call.assert_not_called()
                self.assertEqual(list(Path(ui.workdir).iterdir()), [])

    def test_ui_mine_favorites_and_clone(self):
        tts.save_favorites(["longanhuan_v4"])
        ui, routes = self.studio_routes()
        rows = [{"voice_id": CLONE, "target_model": tts.MODEL}, {"voice_id": OLD_CLONE, "target_model": "qwen-audio-3.1-tts-flash"}]
        with patch.object(tts, "fetch_custom_voices", return_value=rows):
            self.assertEqual([v["voice"] for v in routes["GET", "/mine"]({}, b"", "")["voices"]], [CLONE])
        body = lambda action, voice: json.dumps({"voice": voice, "action": action}).encode()
        self.assertEqual(routes["POST", "/fav"]({}, body("default", CLONE), "")["favorites"], [CLONE, "longanhuan_v4"])
        with self.assertRaises(SystemExit):
            routes["POST", "/fav"]({}, body("add", OLD_CLONE), "")
        with patch.object(tts, "clone_voice", return_value=(CLONE, True)) as clone, patch.object(ui, "say", return_value=("/audio", 1)) as say:
            result = routes["POST", "/clone"]({"prefix": "ygd", "denoise": "1"}, b"fake-recording", "audio/wav")
        self.assertEqual((result["voice_id"], clone.call_args.kwargs, say.call_args.args[0]), (CLONE, {"denoise": True}, CLONE))

    def test_ui_say_caches_and_rejects_stale_model_or_old_voice(self):
        ui, routes = self.studio_routes()
        send = lambda **kw: routes["POST", "/say"]({}, json.dumps({"voice": tts.DEFAULT_VOICE, "text": "你好", "model": tts.MODEL, **kw}).encode(), "")
        with patch.object(tts, "load_settings", return_value={"model": tts.MODEL}), patch.object(ui, "say", return_value=("/audio", 1)) as say:
            self.assertFalse(send(clone=True)["cached"])
            self.assertTrue(send()["cached"])
            say.assert_called_once_with(tts.DEFAULT_VOICE, "你好", None, {"model": tts.MODEL}, activate=False)
            self.assertIn("默认模型已在其他工作台更改", send(model=tts.doubao.MODEL)["error"])
            with self.assertRaises(SystemExit):
                send(voice="yuxiaoyun_v3.1")
            self.assertEqual(say.call_count, 1)

    def test_cmd_say_validates_voice_and_logs_clipboard_errors(self):
        for model, voice in ((tts.doubao.MODEL, CLONE), (tts.MODEL, OLD_CLONE)):
            with self.subTest(model=model), patch.object(tts.sys, "platform", "darwin"), patch.object(tts, "SAY_DIR", self.tmp.name), patch.object(tts, "stop_previous_say"), \
                    patch.object(tts, "load_settings", return_value={"model": model}), patch.object(tts, "speak_segments") as speak, \
                    patch.object(sys, "argv", ["tts.py", "say", "-v", voice, "--text", "你好"]), patch.object(sys, "stderr", new=io.StringIO()), self.assertRaises(SystemExit):
                tts.main()
            speak.assert_not_called()
        args = SimpleNamespace(install=False, check=False, save=False, clipboard=True, text=None,
                               max=1500, voice="yuxiaoyun_v3.1", instruct=None, emotion=None)
        root = self.tmp.name
        with patch.object(tts.sys, "platform", "darwin"), patch.object(tts, "SAY_DIR", root), patch.object(tts, "SAY_CLIP", root + "/clip.txt"), \
                patch.object(tts, "SAY_LOG", root + "/say.log"), patch.object(tts, "pb_paste", return_value="选中文字"), \
                patch.object(tts, "pb_copy"), patch.object(tts.os, "open", return_value=99), patch.object(tts.os, "dup2"), \
                patch.object(tts, "notify") as notify, patch.object(tts, "speak_segments") as speak:
            tts.cmd_say(args)
            self.assertIn("yuxiaoyun_v3.1", Path(tts.SAY_LOG).read_text())
            notify.assert_called_once()
            speak.assert_not_called()

    def test_ui_delete_removes_voice_from_favorites(self):
        _, routes = self.studio_routes()
        service = MagicMock()
        sdk = SimpleNamespace(VoiceEnrollmentService=MagicMock(return_value=service))
        tts.save_favorites([CLONE, "longanhuan_v4"])
        with patch.dict(sys.modules, {"dashscope.audio.tts_v2": sdk}), patch.object(tts, "init_dashscope"):
            self.assertEqual(routes["POST", "/delete"]({}, json.dumps({"voice": CLONE}).encode(), ""), {"deleted": CLONE})
        service.delete_voice.assert_called_with(CLONE)
        self.assertEqual(tts.load_favorites(), ["longanhuan_v4"])

    def test_ui_say_state_uses_current_model_default(self):
        tts.save_favorites(["xunanchuan_v4"])
        _, routes = self.studio_routes()
        for model, voice, name in ((tts.MODEL, "xunanchuan_v4", "许南川"), (tts.doubao.MODEL, tts.doubao.DEFAULT_VOICE, "团子 3.0")):
            with self.subTest(model=model), patch.object(tts, "load_settings", return_value={"model": model}), patch.object(tts, "say_wrapper_status", return_value={}), patch.object(tts, "openlogi_status", return_value={}), patch.object(tts, "say_env_check"), patch.object(tts, "last_triggers", return_value={tts.SAY_TRIGGER: "", tts.HOTKEY_TRIGGER: ""}), patch.object(tts, "say_log_tail", return_value=[]), patch.object(tts, "hotkey_status", return_value={}):
                result = routes["GET", "/say-state"]({}, b"", "")
            self.assertEqual(result["voice"], voice)
            self.assertIn(name, result["voice_name"])

    def test_status_and_ui_exit_report_only_current_model_config(self):
        tts.save_favorites(["qwen-only"])
        tts.doubao.save_favorites([{"voice": "doubao-only", "name": "豆包"}])
        for model, expected, absent in ((tts.MODEL, "qwen-only", "doubao-only"), (tts.doubao.MODEL, "doubao-only", "qwen-only")):
            tts.save_settings({"model": model})
            with self.subTest(model=model), patch.object(tts, "deps_status", return_value={"dashscope": True, "ffmpeg": True}), patch.object(tts.LocalUI, "serve", autospec=True) as serve:
                for run in (lambda: tts.cmd_status(None), lambda: tts.cmd_ui(SimpleNamespace(page="voices", port=0, no_open=True))):
                    with patch.object(sys, "stdout", new=io.StringIO()) as out:
                        run()
                    self.assertIn(expected, out.getvalue())
                    self.assertIn("默认模型:" + model, out.getvalue())
                    self.assertNotIn(absent, out.getvalue())
                self.addCleanup(shutil.rmtree, serve.call_args.args[0].workdir)
                self.assertEqual(serve.call_args.args[-1], "home")

class QwenTests(ModelTestBase):
    def args(self, model=tts.MODEL, **kw):
        return SimpleNamespace(**{**dict(synth_settings={"model": model}, rate=1.0, pitch=1.0, volume=50, emotion=None,
                                         instruct=None, voice=tts.DEFAULT_VOICE, lang=None, duration=None), **kw})

    def test_catalog_and_languages(self):
        voices = tts.load_catalog()
        self.assertEqual(len({v["voice"] for v in voices}), 33)
        self.assertTrue(all(v["voice"].endswith("_v4") for v in voices))
        self.assertIn(tts.DEFAULT_VOICE, [v["voice"] for v in voices])
        codes = [x["code"] for x in tts.load_languages()]
        self.assertEqual(len(codes), len(set(codes)))
        self.assertLessEqual({"zh", "en", "zh-sh", "zh-yue", "zh-cmn-tw"}, set(codes))
        self.assertEqual(tts.describe("xuyanchu_v4", tts.MODEL), "xuyanchu_v4(许言初·女)")

    def test_sdk_receives_language_and_duration_only_when_set(self):
        sdk = SimpleNamespace(SpeechSynthesizer=MagicMock(), AudioFormat=SimpleNamespace(WAV_24000HZ_MONO_16BIT="wav"))
        sdk.SpeechSynthesizer.return_value.call.return_value = b"a" * 2100
        with patch.dict(sys.modules, {"dashscope.audio.tts_v2": sdk}), patch.object(tts, "init_dashscope"), patch.object(tts, "normalize"), patch.object(tts, "duration", return_value=5):
            tts.synth_to_file("longanhuan_v4", "你好", None, self.args(lang="zh-sh", duration=5.0), "out.wav")
            sent = sdk.SpeechSynthesizer.call_args.kwargs
            self.assertEqual((sent["model"], sent["language_hints"], sent["additional_params"]), (tts.MODEL, ["zh-sh"], {"duration": 5.0}))
            tts.synth_to_file("longanhuan_v4", "你好", None, self.args(), "out.wav")
            self.assertFalse({"language_hints", "additional_params"} & set(sdk.SpeechSynthesizer.call_args.kwargs))

    def test_options_are_validated_before_synthesis(self):
        ok = "我说的是<strong>明天</strong>，不是<strong>今天</strong>。"
        tts.validate_synthesis("longanhuan_v4", ok, None, self.args(lang="zh-yue", duration=60))
        for text, kw, error in (("你好", {"lang": "zh-xx"}, "不支持的语种代码"), ("你好", {"duration": 0}, "目标时长"),
                                ("你好", {"duration": 60.5}, "目标时长"), ("你好", {"duration": float("nan")}, "目标时长"),
                                ("<strong>你好", {}, "成对"), ("</strong>你好<strong>", {}, "成对"),
                                ("<strong>你<strong>好</strong></strong>", {}, "成对")):
            with self.subTest(text=text, kw=kw), self.assertRaisesRegex(SystemExit, error):
                tts.validate_synthesis("longanhuan_v4", text, None, self.args(**kw))
        for text, kw in ((ok, {}), ("你好", {"lang": "zh-sh"}), ("你好", {"duration": 3.0})):
            with self.subTest(kw=kw), self.assertRaisesRegex(SystemExit, "仅 qwen-audio-4-tts 支持"):
                tts.validate_synthesis(tts.doubao.DEFAULT_VOICE, text, None, self.args(tts.doubao.MODEL, **kw))

    def test_script_language_persists_duration_is_one_shot_and_subtitles_are_clean(self):
        source = Path(self.tmp.name) / "script.txt"
        source.write_text("@duration 3.5\n[serious]我说的是<strong>明天</strong>。\n@lang zh-sh\n第二段\n第三段\n@lang\n第四段", encoding="utf-8")
        out, seen = Path(self.tmp.name) / "dub", []

        def fake(voice, text, instr, a, path):
            seen.append((a.lang, a.duration))
            with wave.open(path, "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(b"\0\0" * 2400)
            return 0.1
        with patch.object(tts, "synth_to_file", side_effect=fake), patch.object(sys, "stdout", new=io.StringIO()):
            tts.cmd_script(self.args(file=str(source), out_dir=str(out), gap=0))
        self.assertEqual(seen, [(None, 3.5), ("zh-sh", None), ("zh-sh", None), (None, None)])
        self.assertIn("\n我说的是明天。\n", (out / "subtitles.srt").read_text(encoding="utf-8"))
        segments = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["segments"]
        self.assertEqual((segments[0]["target_duration"], segments[1]["lang"]), (3.5, "zh-sh"))
        for text, error in (("第一段\n@duration 3", "后面没有"), ("@duration 三秒\n第一段", "须为秒数"),
                            ("@duration nan\n@duration 4\n第一段", ":1 目标时长"), ("@lang bad\n@lang zh-sh\n第一段", ":1 不支持的语种代码")):
            source.write_text(text, encoding="utf-8")
            with self.subTest(text=text), self.assertRaisesRegex(SystemExit, error):
                tts.parse_script(str(source), "longanhuan_v4", None, tts.MODEL)

    def test_script_rejects_unused_qwen_settings_on_doubao(self):
        source = Path(self.tmp.name) / "script.txt"
        for text, line in (("第一段\n@lang zh-sh", 2), ("@duration 3\n第一段", 1)):
            source.write_text(text, encoding="utf-8")
            with self.subTest(text=text), self.assertRaisesRegex(SystemExit, f":{line} .*仅 qwen-audio-4-tts 支持"):
                tts.parse_script(str(source), tts.doubao.DEFAULT_VOICE, None, tts.doubao.MODEL)

    def test_selected_text_drops_strong_markup(self):
        self.assertEqual(tts.clean_markdown("是<strong>明天</strong>，不是今天。</strong>"), "是明天，不是今天。")

    def test_studio_state_and_language_preview(self):
        ui, routes = self.studio_routes()
        with patch.object(tts, "load_settings", return_value={"model": tts.doubao.MODEL}):
            self.assertEqual(routes["GET", "/state"]({}, b"", "")["languages"], [])
        settings = {"model": tts.MODEL}
        with patch.object(tts, "load_settings", return_value=settings), patch.object(ui, "say", return_value=("/audio", 1)) as say:
            state = routes["GET", "/state"]({}, b"", "")
            self.assertEqual((len(state["catalog"]), state["favorites"]), (33, []))
            self.assertIn("zh-sh", [x["code"] for x in state["languages"]])
            send = lambda **kw: routes["POST", "/say"]({}, json.dumps({"voice": "longanhuan_v4", "text": "你好", "model": tts.MODEL, **kw}).encode(), "")
            self.assertFalse(send()["cached"])
            self.assertFalse(send(lang="zh-sh")["cached"])
            self.assertTrue(send(lang="zh-sh")["cached"])
            say.assert_called_with("longanhuan_v4", "你好", None, settings, activate=False, lang="zh-sh")
            with self.assertRaisesRegex(SystemExit, "不支持的语种代码"):
                send(lang="xx")


class UIPortTests(unittest.TestCase):
    """工作台端口:没指定时沿用上次的,被占用时换一个。"""

    def setUp(self):
        import http.server
        self.handler = http.server.BaseHTTPRequestHandler
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.object(tts, "UI_PORT_PATH", self.tmp.name + "/conf/ui-port")
        p.start()
        self.addCleanup(p.stop)

    def bind(self, port):
        server = tts.bind_ui(port, self.handler)
        self.addCleanup(server.server_close)
        return server.server_address[1]

    def test_reuses_last_port_after_restart(self):
        first = tts.bind_ui(None, self.handler)
        port = first.server_address[1]
        first.server_close()
        self.assertEqual(Path(tts.UI_PORT_PATH).read_text(), str(port))
        self.assertEqual(self.bind(None), port)

    def test_falls_back_when_last_port_is_busy_or_record_is_broken(self):
        busy = self.bind(None)
        other = self.bind(None)
        self.assertNotEqual(other, busy)
        self.assertEqual(Path(tts.UI_PORT_PATH).read_text(), str(other))
        for broken in ("", "abc", "-1", "99999"):
            Path(tts.UI_PORT_PATH).write_text(broken)
            self.assertGreater(self.bind(None), 0)

    def test_explicit_port_is_not_recorded(self):
        self.assertGreater(self.bind(0), 0)
        self.assertFalse(os.path.exists(tts.UI_PORT_PATH))


class HotkeyTests(unittest.TestCase):
    """全局快捷键小助手:只测本地判断,不编译、不碰 launchctl。"""

    def test_status_survives_broken_agent_plist(self):
        with tempfile.TemporaryDirectory() as root, patch.object(tts, "HOTKEY_AGENT", root + "/agent.plist"), \
                patch.object(tts, "HOTKEY_STATUS", root + "/status.json"), patch.object(tts, "HOTKEY_ERR", root + "/err.log"), \
                patch.object(tts, "_launchctl", return_value=SimpleNamespace(stdout="", returncode=113)):
            self.assertFalse(tts.hotkey_status()["installed"])
            Path(tts.HOTKEY_AGENT).write_text("不是 plist")
            st = tts.hotkey_status()  # 启动项坏了也要返回状态,页面才能显示「移除」
            self.assertEqual((st["installed"], st["running"], st["key"], st["label"]), (True, False, "", ""))

    def test_status_reads_key_from_agent(self):
        import plistlib
        with tempfile.TemporaryDirectory() as root, patch.object(tts, "HOTKEY_AGENT", root + "/agent.plist"), \
                patch.object(tts, "HOTKEY_STATUS", root + "/status.json"), patch.object(tts, "HOTKEY_ERR", root + "/err.log"), \
                patch.object(tts, "_launchctl", return_value=SimpleNamespace(stdout="state = running", returncode=0)):
            Path(tts.HOTKEY_AGENT).write_bytes(plistlib.dumps({"ProgramArguments": ["bin", str(tts.KEYCODES["s"]), "st"]}))
            Path(tts.HOTKEY_STATUS).write_text('{"registered": true, "trusted": true}')
            st = tts.hotkey_status()
            self.assertEqual((st["key"], st["label"], st["running"], st["trusted"]), ("s", "⌃⌥⌘S", True, True))

    def test_install_rejects_bad_letter_and_taken_combo(self):
        with self.assertRaises(SystemExit):
            tts.hotkey_install("1")
        # 修饰键顺序不同也算同一个组合
        with patch.object(tts, "_pbs_status", return_value={"(null) - 切换 - runWorkflowAsService": {"key_equivalent": "^~@d"}}), \
                patch.object(tts.subprocess, "run", return_value=SimpleNamespace(stdout="")), \
                patch.object(tts, "write_say_wrapper") as wrapper, self.assertRaises(SystemExit) as e:
            tts.hotkey_install("d")
        self.assertIn("切换", str(e.exception.code))
        wrapper.assert_not_called()

    def test_keycodes_cover_alphabet(self):
        self.assertEqual(sorted(tts.KEYCODES), list("abcdefghijklmnopqrstuvwxyz"))
        self.assertEqual(len(set(tts.KEYCODES.values())), 26)


if __name__ == "__main__":
    unittest.main()
