import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { access, copyFile, mkdir, mkdtemp, open, readdir, rm, stat, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { delimiter, dirname, join, resolve } from "node:path";
import test from "node:test";
import { setTimeout as sleep } from "node:timers/promises";
import { promisify } from "node:util";
import { prepareMedia } from "./prepare.mjs";

const exec = promisify(execFile);
const toolEnv = { PATH: process.env.PATH, LANG: "C" };

async function workspace(t) {
  const path = await mkdtemp(join(tmpdir(), "prepare-media-test-"));
  t.after(() => rm(path, { recursive: true, force: true }));
  return path;
}

async function ffmpeg(path, args) {
  await exec("ffmpeg", ["-v", "error", "-nostdin", ...args, path], { env: toolEnv });
  return path;
}

async function inspect(path) {
  const { stdout } = await exec("ffprobe", ["-v", "error", "-show_streams", "-of", "json", "-i", path], { env: toolEnv });
  return JSON.parse(stdout).streams;
}

async function padMp4(path, size) {
  const { size: bytes } = await stat(path);
  const header = Buffer.alloc(8);
  header.writeUInt32BE(size - bytes);
  header.write("free", 4);
  const file = await open(path, "r+");
  try {
    await file.write(header, 0, header.length, bytes);
    await file.truncate(size);
  } finally {
    await file.close();
  }
}

async function wav(path, duration) {
  return ffmpeg(path, ["-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono", "-t", String(duration)]);
}

async function video(path, width = 96, height = 64, fps = 7) {
  return ffmpeg(path, ["-f", "lavfi", "-i", `testsrc2=s=${width}x${height}:r=${fps}:d=0.3`,
    "-f", "lavfi", "-i", "sine=f=400:d=0.3", "-f", "lavfi", "-i", "sine=f=800:d=0.3",
    "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:v", "ffv1", "-c:a", "pcm_s16le"]);
}

function setEnv(t, key, value) {
  const previous = process.env[key];
  t.after(() => { if (previous === undefined) delete process.env[key]; else process.env[key] = previous; });
  process.env[key] = value;
}

async function isolateTools(t, root) {
  const bin = join(root, "bin");
  const temp = join(root, "temp");
  await mkdir(bin);
  await mkdir(temp);
  for (const dir of toolEnv.PATH.split(delimiter)) {
    const candidate = resolve(dir, "ffprobe");
    if (await access(candidate).then(() => true, () => false)) {
      await symlink(candidate, join(bin, "ffprobe"));
      break;
    }
  }
  await access(join(bin, "ffprobe"));
  setEnv(t, "PATH", bin);
  setEnv(t, "TMPDIR", temp);
  const stub = join(bin, "ffmpeg");
  return { temp, stub, writeTool: body => writeFile(stub, `#!${process.execPath}\n${body}`, { mode: 0o700 }) };
}

const prepareVideo = (path, options) => prepareMedia({ path, mediaType: "video", provider: "openai", ...options });
const prepareAudio = (path, options) => prepareMedia({ path, mediaType: "audio", provider: "openai", ...options });

test("prepareMedia 原样返回兼容文件，清理不删除原件", async t => {
  const root = await workspace(t);
  const path = await ffmpeg(join(root, "-原件 : 测试.mp4"), ["-f", "lavfi", "-i", "testsrc2=s=96x64:r=10:d=0.3", "-c:v", "libx264"]);
  const { cleanup, ...result } = await prepareVideo(path);
  const { size } = await stat(path);
  assert.deepEqual(result, { path, bytes: size, originalBytes: size, duration: 0.3, converted: false });
  await cleanup();
  await cleanup();
  assert.equal((await stat(path)).size, size);
});

for (const [width, height, fps, expectedFps] of [[2000, 1124, 60, 30], [1124, 2000, 7, 7], [96, 64, 7, 7]]) {
  test(`prepareMedia 转码 ${width}x${height} @ ${fps}，限制分辨率和帧率且保留双音轨`, async t => {
    const root = await workspace(t);
    const path = await video(join(root, "source.mkv"), width, height, fps);
    const converted = await prepareVideo(path);
    t.after(converted.cleanup);
    assert.equal(converted.converted, true);
    assert.match(converted.path, /\.mp4$/);
    assert.equal(converted.originalBytes, (await stat(path)).size);
    assert.equal(converted.bytes, (await stat(converted.path)).size);
    assert.ok(converted.bytes < converted.originalBytes);
    const [image, ...audio] = await inspect(converted.path);
    assert.equal(image.codec_name, "h264");
    assert.ok(image.width <= Math.min(width, width > height ? 1920 : 1080));
    assert.ok(image.height <= Math.min(height, width > height ? 1080 : 1920));
    assert.ok(Math.abs(image.width / image.height - width / height) < 0.02);
    if (width < 1920 && height < 1080) assert.deepEqual([image.width, image.height], [width, height]);
    assert.equal(image.avg_frame_rate, `${expectedFps}/1`);
    assert.deepEqual(audio.map(track => track.codec_name), ["aac", "aac"]);
    assert.ok(converted.duration >= 0.29 && converted.duration < 0.6);
    await converted.cleanup();
    await assert.rejects(stat(dirname(converted.path)), { code: "ENOENT" });
    assert.equal((await stat(path)).size, converted.originalBytes);
  });
}

test("prepareMedia 超过 100 MB 时压缩独立音频，确认后可保留原件", async t => {
  const root = await workspace(t);
  const path = await ffmpeg(join(root, "source.m4a"), ["-f", "lavfi", "-i", "sine=d=0.4", "-c:a", "aac"]);
  await padMp4(path, 100_000_000);
  assert.equal((await prepareAudio(path)).converted, false);
  await padMp4(path, 100_000_008);
  const original = await prepareAudio(path, { allowLarge: true });
  assert.equal(original.converted, false);
  assert.equal(original.bytes, 100_000_008);
  const converted = await prepareAudio(path);
  t.after(converted.cleanup);
  assert.equal(converted.converted, true);
  assert.equal(converted.originalBytes, original.bytes);
  assert.ok(converted.bytes < 100_000_000);
  assert.match(converted.path, /\.m4a$/);
  assert.deepEqual((await inspect(converted.path)).map(track => track.codec_name), ["aac"]);
  assert.ok(Math.abs(converted.duration - original.duration) < 0.1);
  await converted.cleanup();
  await assert.rejects(stat(dirname(converted.path)), { code: "ENOENT" });
  assert.equal((await stat(path)).size, original.bytes);
});

test("prepareMedia 不用 --allow-large 跳过服务商硬限", async t => {
  const root = await workspace(t);
  for (const [provider, limit] of [["openai", 100 * 1024 ** 2], ["gemini", 2 * 1024 ** 3]]) {
    const path = await ffmpeg(join(root, `${provider}.m4a`), ["-f", "lavfi", "-i", "sine=d=0.2", "-c:a", "aac"]);
    await padMp4(path, limit);
    assert.equal((await prepareAudio(path, { provider, allowLarge: true })).bytes, limit);
    await padMp4(path, limit + 8);
    const result = await prepareAudio(path, { provider, allowLarge: true });
    t.after(result.cleanup);
    assert.equal(result.converted, true);
    assert.ok(result.bytes < limit);
  }
});

test("prepareMedia 时长超过 600 秒要求确认，OpenAI 独立音频不得超过 1200 秒", async t => {
  const root = await workspace(t);
  const short = await wav(join(root, "600.wav"), 600);
  assert.equal((await prepareAudio(short)).duration, 600);
  const long = await wav(join(root, "1200.wav"), 1200);
  const { size } = await stat(long);
  await assert.rejects(prepareAudio(long), new RegExp(`1200 秒.*${size} 字节.*openai.*用户确认.*--allow-long`));
  assert.equal((await prepareAudio(long, { allowLong: true })).duration, 1200);
  const tooLong = await wav(join(root, "1201.wav"), 1201);
  await assert.rejects(prepareAudio(tooLong, { allowLong: true, allowLarge: true }), /openai.*不得超过 1200 秒/);
  assert.equal((await prepareAudio(tooLong, { allowLong: true, provider: "gemini" })).duration, 1201);
});

test("prepareMedia 在启动转码前检查长视频确认", async t => {
  const root = await workspace(t);
  const path = await ffmpeg(join(root, "long.mkv"), ["-f", "lavfi", "-i", "testsrc2=s=16x16:r=1:d=601", "-c:v", "ffv1"]);
  const { temp } = await isolateTools(t, root);
  await assert.rejects(prepareVideo(path), /601 秒.*\d+ 字节.*openai.*用户确认.*--allow-long/);
  assert.deepEqual(await readdir(temp), []);
  await assert.rejects(prepareVideo(path, { allowLong: true }), /缺少 ffmpeg/);
});

test("prepareMedia 拒绝 URL、非文件、错误类型、损坏文件和外链播放列表", async t => {
  const root = await workspace(t);
  const audio = await wav(join(root, "source.wav"), 0.2);
  const movie = await video(join(root, "source.mkv"));
  const text = join(root, "损坏且私有.mp4");
  const hls = join(root, "伪装视频.mp4");
  const concat = join(root, "伪装音频.wav");
  await writeFile(text, "不是媒体");
  await writeFile(hls, "#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nhttp://127.0.0.1:1/private.ts\n#EXT-X-ENDLIST\n");
  await writeFile(concat, `ffconcat version 1.0\nfile '${audio}'\n`);
  await assert.rejects(prepareVideo("https://example.invalid/private.mp4"), /绝对本地文件路径/);
  await assert.rejects(prepareVideo(root), /无法读取本地媒体/);
  await assert.rejects(prepareVideo(audio), /没有视频轨道/);
  await assert.rejects(prepareAudio(movie), /不是独立音频/);
  await assert.rejects(prepareVideo(text), error => /无法用 ffprobe/.test(error.message) && !error.message.includes(text));
  await assert.rejects(prepareVideo(hls), /不含外链/);
  await assert.rejects(prepareAudio(concat), /不含外链/);
});

test("prepareMedia 缺少依赖时停止，清理临时目录", async t => {
  const root = await workspace(t);
  const path = await video(join(root, "source.mkv"));
  const { temp, stub } = await isolateTools(t, root);
  await assert.rejects(prepareVideo(path), /缺少 ffmpeg/);
  assert.deepEqual(await readdir(temp), []);
  await rm(join(dirname(stub), "ffprobe"));
  await assert.rejects(prepareVideo(path), /缺少 ffprobe/);
  assert.deepEqual(await readdir(temp), []);
  await access(path);
});

test("prepareMedia 拒绝变大的转码和超硬限的转码，清理失败结果", async t => {
  const root = await workspace(t);
  const source = await video(join(root, "source.mkv"));
  const valid = await ffmpeg(join(root, "fixture.mp4"), ["-i", source, "-map", "0", "-c:v", "libx264", "-c:a", "aac"]);
  const oversized = join(root, "oversized.mp4");
  await copyFile(valid, oversized);
  await padMp4(oversized, 100_000_009);
  const { temp, writeTool } = await isolateTools(t, root);
  setEnv(t, "MEDIA_REVIEW_TEST_SYNTHETIC_KEY", "fixture-only");
  const makeOutput = size => writeTool(`
    const { copyFileSync, openSync, statSync, writeSync, ftruncateSync } = require('node:fs');
    if ('MEDIA_REVIEW_TEST_SYNTHETIC_KEY' in process.env) process.exit(2);
    const output = process.argv.at(-1);
    copyFileSync(${JSON.stringify(valid)}, output);
    const n = statSync(output).size, header = Buffer.alloc(8);
    header.writeUInt32BE(${size} - n);
    header.write('free', 4);
    const fd = openSync(output, 'r+');
    writeSync(fd, header, 0, header.length, n);
    ftruncateSync(fd, ${size});
  `);
  const grown = (await stat(source)).size + 8;
  await makeOutput(grown);
  await assert.rejects(prepareVideo(source), new RegExp(`转码结果 ${grown} 字节.*比原文件大.*--allow-large`));
  assert.deepEqual(await readdir(temp), []);
  await makeOutput(100_000_001);
  await assert.rejects(prepareVideo(oversized), /原文件 100000009 字节，转码结果 100000001 字节.*--allow-large/);
  assert.deepEqual(await readdir(temp), []);
  const allowed = await prepareVideo(source, { allowLarge: true });
  assert.equal(allowed.bytes, 100_000_001);
  await allowed.cleanup();
  await makeOutput(512_000_001);
  await assert.rejects(prepareVideo(source, { allowLarge: true }), /512000001 字节.*openai.*512000000 字节硬限/);
  assert.deepEqual(await readdir(temp), []);
  await access(source);
});

test("prepareMedia 不回显转码错误的原始输出，并清理不完整结果", async t => {
  const root = await workspace(t);
  const source = await video(join(root, "source.mkv"));
  const { temp, writeTool } = await isolateTools(t, root);
  await writeTool(`
    require('node:fs').writeFileSync(process.argv.at(-1), '不完整');
    console.error('模拟私有内容');
    process.exit(2);
  `);
  await assert.rejects(prepareVideo(source), { message: "ffmpeg 转码失败。未更换服务商。" });
  assert.deepEqual(await readdir(temp), []);
});

test("prepareMedia 拒绝丢失音轨或时长不符的转码结果", async t => {
  const root = await workspace(t);
  const source = await video(join(root, "source.mkv"));
  const noAudio = await ffmpeg(join(root, "silent.mp4"), ["-i", source, "-an", "-c:v", "libx264"]);
  const shortened = await ffmpeg(join(root, "short.mp4"), ["-i", source, "-t", "0.1", "-map", "0", "-c:v", "libx264", "-c:a", "aac"]);
  const { temp, writeTool } = await isolateTools(t, root);
  for (const [path, error] of [[noAudio, /未完整保留原音轨/], [shortened, /与原文件的时长不符/]]) {
    await writeTool(`require('node:fs').copyFileSync(${JSON.stringify(path)}, process.argv.at(-1));`);
    await assert.rejects(prepareVideo(source), error);
    assert.deepEqual(await readdir(temp), []);
  }
});

test("prepareMedia 取消前置检查或正在转码的进程，清理临时目录", async t => {
  const root = await workspace(t);
  const path = await video(join(root, "source.mkv"));
  await assert.rejects(prepareVideo(path, { signal: AbortSignal.abort("这段内容不得回显") }), { message: "媒体准备已取消。" });
  const { temp, writeTool } = await isolateTools(t, root);
  const marker = join(root, "transcode-started");
  await writeTool(`
    const { writeFileSync } = require('node:fs');
    writeFileSync(process.argv.at(-1), '不完整');
    writeFileSync(${JSON.stringify(marker)}, '');
    setInterval(() => {}, 100);
  `);
  const controller = new AbortController();
  const result = assert.rejects(prepareVideo(path, { signal: controller.signal }), { message: "媒体准备已取消。" });
  let started = false;
  try {
    for (let i = 0; !started && i < 200; i++) {
      started = await access(marker).then(() => true, () => false);
      if (!started) await sleep(10);
    }
  } finally {
    controller.abort("这段内容不得回显");
    await result;
  }
  assert.equal(started, true);
  assert.deepEqual(await readdir(temp), []);
  await access(path);
});
