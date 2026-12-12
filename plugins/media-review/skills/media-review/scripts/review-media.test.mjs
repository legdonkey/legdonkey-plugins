// 运行：node --test plugins/media-review/skills/media-review/scripts/review-media.test.mjs
// 全部测试只访问本机的模拟服务，不调用真实 API，文件只写临时目录。

import assert from "node:assert/strict";
import { execFile, execFileSync } from "node:child_process";
import { readFileSync, mkdirSync, mkdtempSync, rmSync, truncateSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { buildInteractionBody, extractText, parseCli, reviewMedia, UsageError } from "./review-media.mjs";

const dir = mkdtempSync(join(tmpdir(), "media-review-test-"));
const video = join(dir, "clip.mp4");
const audio = join(dir, "track.m4a");
const webm = join(dir, "track.webm");
function fixture(path, videoCodec) {
  const picture = videoCodec ? ["-f", "lavfi", "-i", "testsrc2=size=128x96:rate=25", "-c:v", videoCodec] : [];
  execFileSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "sine=duration=1", ...picture,
    "-t", "1", ...(path.endsWith(".ogg") ? ["-c:a", "libopus"] : []), path], { env: { PATH: process.env.PATH } });
}
fixture(video, "libx264");
fixture(audio);
fixture(webm, "libvpx");
const audioWebm = join(dir, "audio.webm");
fixture(audioWebm);
const exec = promisify(execFile);
const cli = fileURLToPath(new URL("./review-media.mjs", import.meta.url));
const openAIKey = "mock-astra-secret";
const openAIId = "file-astra";
const openAIModel = "gpt-6.3-astra";
const openAIUsage = { input_tokens: 100, output_tokens: 20, total_tokens: 120 };
const completedOpenAIResponse = {
  status: "completed",
  output_text: "不使用此字段",
  output: [
    { type: "video_read_call", status: "failed", content: [{ type: "output_text", text: "忽略工具输出" }] },
    { type: "message", role: "assistant", status: "completed", content: [{ type: "output_text", text: "第一段" }, { type: "output_text", text: "第二段" }] },
  ],
  usage: openAIUsage,
};

let server;
let base;
let calls;
let failInteraction = false;
let uploadedGeminiMime;
let openAIMock;

before(async () => {
  server = createServer((req, res) => {
    const chunks = [];
    req.on("data", (chunk) => chunks.push(chunk));
    req.on("end", () => {
      const body = Buffer.concat(chunks);
      calls.push({ method: req.method, url: req.url, headers: req.headers, body });
      const json = (status, data, headers = {}) => { res.writeHead(status, { "content-type": "application/json", ...headers }); res.end(JSON.stringify(data)); };
      if (req.method === "POST" && req.url === "/upload/v1beta/files") {
        uploadedGeminiMime = req.headers["x-goog-upload-header-content-type"];
        return json(200, {}, { "x-goog-upload-url": `${base}/upload-session` });
      }
      const geminiFile = { name: "files/abc", uri: `${base}/v1beta/files/abc`, mimeType: uploadedGeminiMime };
      if (req.method === "POST" && req.url === "/upload-session") return json(200, { file: { ...geminiFile, state: "PROCESSING" } });
      if (req.method === "GET" && req.url === "/v1beta/files/abc") return json(200, { ...geminiFile, state: "ACTIVE" });
      if (req.method === "POST" && req.url === "/v1beta/interactions") {
        if (failInteraction) return json(429, { error: { message: "quota exceeded for test-key" } });
        return json(200, { status: "completed", steps: [{ type: "thought" }, { type: "model_output", content: [{ type: "text", text: "00:03 转场生硬" }] }], usage: { total_tokens: 1234 } });
      }
      if (req.method === "DELETE" && req.url === "/v1beta/files/abc") return json(200, {});
      if (req.method === "POST" && req.url === "/v1/files") {
        if (openAIMock.uploadError) return json(400, { error: { message: `文件无效：${openAIKey}` } });
        return json(200, { id: openAIId });
      }
      if (req.method === "POST" && req.url === "/v1/responses") {
        if (openAIMock.stall) return;
        if (openAIMock.responseError) return json(429, { error: { message: `超出配额：${openAIKey}` } });
        return json(200, openAIMock.response ?? completedOpenAIResponse);
      }
      if (req.method === "DELETE" && req.url === `/v1/files/${openAIId}`) {
        if (openAIMock.deleteError) return json(503, { error: { message: `无法删除：${openAIKey}` } });
        return json(200, { id: openAIId, deleted: true });
      }
      return json(404, { error: { message: "not found" } });
    });
  });
  await new Promise((done) => server.listen(0, "127.0.0.1", done));
  base = `http://127.0.0.1:${server.address().port}`;
});

after(() => {
  server.close();
  rmSync(dir, { recursive: true, force: true });
});

const env = () => ({ PATH: process.env.PATH, GEMINI_API_KEY: "test-key", GEMINI_API_BASE: base, GEMINI_VIDEO_POLL_MS: "1" });
const openAIEnv = () => ({ ...env(), OPENAI_API_KEY: openAIKey, OPENAI_BASE_URL: `${base}/v1/`, GEMINI_VIDEO_MODEL: "gemini-4-argon" });
const requestLabels = () => calls.map(({ method, url }) => `${method} ${url}`);
const openAIRequests = ["POST /v1/files", "POST /v1/responses", `DELETE /v1/files/${openAIId}`];

function resetOpenAIMock(config = {}) {
  calls = [];
  openAIMock = config;
}

async function review(argv, config = openAIEnv()) {
  return reviewMedia(parseCli(argv, config), config);
}

async function assertOpenAIUpload({ filename, mime, bytes }) {
  const request = calls[0];
  assert.match(request.headers["content-type"], /^multipart\/form-data; boundary=/);
  const form = await new Response(request.body, { headers: { "content-type": request.headers["content-type"] } }).formData();
  assert.deepEqual([...form.keys()].sort(), ["expires_after[anchor]", "expires_after[seconds]", "file", "purpose"]);
  assert.equal(form.get("purpose"), "user_data");
  assert.equal(form.get("expires_after[anchor]"), "created_at");
  assert.equal(form.get("expires_after[seconds]"), "86400");
  const file = form.get("file");
  assert.equal(file.name, filename);
  assert.equal(file.type, mime);
  assert.deepEqual(Buffer.from(await file.arrayBuffer()), bytes);
}

test("完整流程：上传、等待、分析、删除", async () => {
  calls = []; failInteraction = false;
  const result = await reviewMedia(parseCli([video, "--question", "转场是否自然？", "--fps", "5", "--start", "2", "--end", "8", "--resolution", "high"], {}), env());
  assert.equal(result.text, "00:03 转场生硬");
  assert.equal(result.provider, "gemini");
  assert.equal(result.mediaType, "video");
  assert.equal(result.cleanup, "已删除上传的文件");
  assert.deepEqual(result.usage, { total_tokens: 1234 });
  assert.deepEqual(calls.map((c) => `${c.method} ${c.url}`), [
    "POST /upload/v1beta/files", "POST /upload-session", "GET /v1beta/files/abc", "POST /v1beta/interactions", "DELETE /v1beta/files/abc",
  ]);
  assert.deepEqual(calls[1].body, readFileSync(video));
  assert.equal(calls[0].headers["x-goog-api-key"], "test-key");
  assert.deepEqual(JSON.parse(calls[3].body.toString()), {
    model: "gemini-4-carbon",
    input: [
      { type: "video", uri: `${base}/v1beta/files/abc`, mime_type: "video/mp4", processing: { type: "static", fps: 5, start_offset: "2s", end_offset: "8s" }, resolution: "high" },
      { type: "text", text: "转场是否自然？" },
    ],
    store: false,
  });
});

test("分析失败时仍删除已上传的文件，错误信息不含 key", async () => {
  calls = []; failInteraction = true;
  await assert.rejects(reviewMedia(parseCli([video, "--question", "q"], {}), env()), (error) => {
    assert.match(error.message, /HTTP 429/);
    assert.match(error.message, /quota exceeded/);
    assert.doesNotMatch(error.message, /test-key/);
    return true;
  });
  assert.equal(calls.at(-1).method, "DELETE");
});

test("--keep-file 不删除文件", async () => {
  calls = []; failInteraction = false;
  const result = await reviewMedia(parseCli([video, "--question", "q", "--keep-file"], {}), env());
  assert.match(result.cleanup, /已保留 files\/abc/);
  assert.ok(!calls.some((c) => c.method === "DELETE"));
});

test("没有环境变量时从 key 文件读取", async () => {
  calls = []; failInteraction = false;
  const keyFile = join(dir, "api-key.env");
  writeFileSync(keyFile, "# 注释\nexport GEMINI_API_KEY='file-key'\n");
  await reviewMedia(parseCli([video, "--question", "q"], {}), { GEMINI_API_KEY_FILE: keyFile, GEMINI_API_BASE: base, GEMINI_VIDEO_POLL_MS: "1" });
  assert.equal(calls[0].headers["x-goog-api-key"], "file-key");
});

test("YouTube 链接：不上传、不删除，链接直接作为 uri", async () => {
  calls = []; failInteraction = false;
  const url = "https://www.youtube.com/watch?v=abc123";
  const result = await reviewMedia(parseCli([url, "--question", "讲了什么？", "--start", "10", "--end", "40"], {}), env());
  assert.equal(result.text, "00:03 转场生硬");
  assert.equal(result.bytes, null);
  assert.match(result.cleanup, /没有上传文件/);
  assert.deepEqual(calls.map((c) => `${c.method} ${c.url}`), ["POST /v1beta/interactions"]);
  assert.deepEqual(JSON.parse(calls[0].body.toString()).input[0], {
    type: "video", uri: url, processing: { type: "static", start_offset: "10s", end_offset: "40s" },
  });
  assert.equal(parseCli(["https://youtu.be/abc123", "--question", "q"], {}).youtubeUrl, "https://youtu.be/abc123");
  assert.throws(() => parseCli(["https://example.com/a.mp4", "--question", "q"], {}), UsageError);
});

test("没有 key、文件不存在、扩展名不支持时在上传前报错", async () => {
  calls = [];
  await assert.rejects(reviewMedia(parseCli([video, "--question", "q"], {}), {}), UsageError);
  await assert.rejects(reviewMedia(parseCli([join(dir, "missing.mp4"), "--question", "q"], {}), env()), UsageError);
  await assert.rejects(reviewMedia(parseCli([join(dir, "clip.txt"), "--question", "q"], {}), env()), UsageError);
  assert.equal(calls.length, 0);
});

test("参数校验", () => {
  assert.throws(() => parseCli([video], {}), UsageError);
  assert.throws(() => parseCli([video, "--question", "q", "--question-file", "f"], {}), UsageError);
  assert.throws(() => parseCli([video, "--question", "q", "--fps", "0"], {}), UsageError);
  assert.throws(() => parseCli([video, "--question", "q", "--start", "5", "--end", "5"], {}), UsageError);
  assert.throws(() => parseCli([video, "--question", "q", "--mode", "agentic", "--fps", "2"], {}), UsageError);
  assert.throws(() => parseCli([video, "--question", "q", "--resolution", "4k"], {}), UsageError);
  assert.equal(parseCli([video, "--question", "q"], { GEMINI_VIDEO_MODEL: "gemini-4-argon" }).model, "gemini-4-argon");
  assert.equal(parseCli([video, "--question", "q", "--model", "m"], { GEMINI_VIDEO_MODEL: "gemini-4-argon" }).model, "m");
});

test("请求体：默认不带 processing；agentic 用字符串", () => {
  const file = { uri: "u", mimeType: "video/mp4" };
  assert.equal(buildInteractionBody(parseCli([video, "--question", "q"], {}), file, "q").input[0].processing, undefined);
  assert.equal(buildInteractionBody(parseCli([video, "--question", "q", "--mode", "agentic"], {}), file, "q").input[0].processing, "agentic");
});

test("提取文字：兼容 output_text 和 steps", () => {
  assert.equal(extractText({ output_text: "a" }), "a");
  assert.equal(extractText({ steps: [{ type: "model_output", content: [{ type: "text", text: "b" }, { type: "text", text: "c" }] }] }), "b\nc");
  assert.equal(extractText({ steps: [{ type: "thought" }] }), "");
});

test("Neon：设置页选择和单次指定均传到 Gemini 音视频请求", async () => {
  const home = mkdtempSync(join(dir, "neon-"));
  const folder = join(home, ".config", "media-review");
  mkdirSync(folder, { recursive: true });
  writeFileSync(join(folder, "settings.json"), JSON.stringify({ provider: "gemini", geminiModel: "gemini-4-neon" }));
  const config = { ...env(), HOME: home };
  failInteraction = false;
  for (const file of [audio, video]) {
    calls = [];
    const result = await review([file, "--question", "q"], config);
    assert.equal(result.model, "gemini-4-neon");
    assert.equal(JSON.parse(calls[3].body).model, "gemini-4-neon");
    assert.equal(calls.at(-1).method, "DELETE");
  }
  calls = [];
  await review(["https://youtu.be/test", "--model", "gemini-4-neon", "--mode", "agentic", "--question", "q"], openAIEnv());
  const body = JSON.parse(calls[0].body);
  assert.equal(body.model, "gemini-4-neon");
  assert.equal(body.input[0].processing, "agentic");
  assert.equal(parseCli([video, "--question", "q", "--model", "gemini-4-carbon"], config).model, "gemini-4-carbon");
});

test("OpenAI 视频：上传 multipart，调用 video_read，提取文字和用量，删除文件", async () => {
  resetOpenAIMock();
  const questionFile = join(dir, "question.txt");
  writeFileSync(questionFile, "  描述画面。\n");
  const { stdout, stderr } = await exec(process.execPath, [cli, video, "--model", openAIModel, "--question-file", questionFile, "--json"], { env: openAIEnv() });
  assert.equal(stderr, "");
  assert.deepEqual(JSON.parse(stdout), {
    ok: true, provider: "openai", model: openAIModel, mediaType: "video", text: "第一段\n第二段",
    bytes: readFileSync(video).length, originalBytes: readFileSync(video).length, converted: false, duration: 1, usage: openAIUsage, cleanup: "已删除上传的文件",
  });
  assert.deepEqual(requestLabels(), openAIRequests);
  for (const { headers } of calls) {
    assert.equal(headers.authorization, `Bearer ${openAIKey}`);
    assert.equal(headers["x-goog-api-key"], undefined);
  }
  await assertOpenAIUpload({ filename: "clip.mp4", mime: "video/mp4", bytes: readFileSync(video) });
  assert.deepEqual(JSON.parse(calls[1].body), {
    model: openAIModel, store: false,
    input: [{ role: "user", content: [
      { type: "input_video_reference", execution: "server", file_id: openAIId },
      { type: "input_text", text: "描述画面。" },
    ] }],
    tools: [{ type: "video_read", execution: "server" }],
  });
});

test("Gemini 默认处理独立音频，按音频 MIME 上传和分析，最后删除", async () => {
  failInteraction = false;
  for (const [ext, mime] of [["m4a", "audio/m4a"], ["mp3", "audio/mpeg"], ["ogg", "audio/ogg"], ["wav", "audio/wav"], ["webm", "audio/webm"]]) {
    calls = [];
    const source = join(dir, "sample." + ext);
    fixture(source);
    const result = await review([source, "--question", "听到了什么？", ...(ext === "webm" ? ["--type", "audio"] : [])], env());
    assert.equal(result.provider, "gemini");
    assert.equal(result.mediaType, "audio");
    assert.equal(result.mode, undefined);
    assert.equal(calls[0].headers["x-goog-upload-header-content-type"], mime);
    assert.deepEqual(JSON.parse(calls[3].body), {
      model: "gemini-4-carbon", store: false,
      input: [{ type: "audio", uri: base + "/v1beta/files/abc", mime_type: mime }, { type: "text", text: "听到了什么？" }],
    });
    assert.equal(calls.at(-1).method, "DELETE");
  }
});

test("OpenAI 音频：指定服务商，上传 MIME 正确，Responses 请求不带工具", async () => {
  resetOpenAIMock();
  const result = await review([audio, "--provider", "openai", "--question", "转写音频。"]);
  assert.equal(result.provider, "openai");
  assert.equal(result.model, openAIModel);
  assert.equal(result.mediaType, "audio");
  assert.deepEqual(requestLabels(), openAIRequests);
  await assertOpenAIUpload({ filename: "track.m4a", mime: "audio/mp4", bytes: readFileSync(audio) });
  assert.deepEqual(JSON.parse(calls[1].body), {
    model: openAIModel, store: false,
    input: [{ role: "user", content: [{ type: "input_audio", file_id: openAIId }, { type: "input_text", text: "转写音频。" }] }],
  });
});

test("WebM 默认使用 Gemini 视频，可显式使用 OpenAI 音频并保留文件", async () => {
  resetOpenAIMock();
  failInteraction = false;
  await review([webm, "--question", "q"]);
  assert.equal(calls[0].headers["x-goog-upload-header-content-type"], "video/webm");
  assert.equal(JSON.parse(calls[3].body).input[0].mime_type, "video/webm");
  resetOpenAIMock();
  const result = await review([audioWebm, "--provider", "openai", "--type", "audio", "--question", "q", "--keep-file"]);
  assert.equal(result.mediaType, "audio");
  assert.match(result.cleanup, /已保留 file-astra，24 小时后自动过期/);
  assert.deepEqual(requestLabels(), openAIRequests.slice(0, 2));
  await assertOpenAIUpload({ filename: "audio.webm", mime: "audio/webm", bytes: readFileSync(audioWebm) });
  assert.deepEqual(JSON.parse(calls[1].body).input[0].content[0], { type: "input_audio", file_id: openAIId });
});

test("OpenAI 上传失败时不分析、不重试、不切换服务商", async () => {
  resetOpenAIMock({ uploadError: true });
  await assert.rejects(review([audio, "--provider", "openai", "--question", "q"]), (error) => {
    assert.match(error.message, /HTTP 400.*文件无效/);
    assert.ok(!error.message.includes(openAIKey));
    assert.match(error.cleanup, /未取得上传文件 id/);
    return true;
  });
  assert.deepEqual(requestLabels(), openAIRequests.slice(0, 1));
});

test("OpenAI 分析和删除都失败时，JSON 保留原错并提示文件 id，不输出 key", async () => {
  resetOpenAIMock({ responseError: true, deleteError: true });
  await assert.rejects(exec(process.execPath, [cli, audio, "--provider", "openai", "--question", "q", "--json"], { env: openAIEnv() }), (error) => {
    assert.equal(error.code, 1);
    assert.ok(!(error.stdout + error.stderr).includes(openAIKey));
    const result = JSON.parse(error.stdout);
    assert.equal(result.ok, false);
    assert.match(result.error, /HTTP 429.*超出配额/);
    assert.match(result.cleanup, /file-astra 失败（HTTP 503）/);
    return true;
  });
  assert.deepEqual(requestLabels(), openAIRequests);
});

test("OpenAI 分析失败且指定 --keep-file 时，不删除上传文件", async () => {
  resetOpenAIMock({ responseError: true });
  await assert.rejects(review([audio, "--provider", "openai", "--question", "q", "--keep-file"]), (error) => {
    assert.match(error.message, /HTTP 429/);
    assert.match(error.cleanup, /已保留 file-astra/);
    return true;
  });
  assert.deepEqual(requestLabels(), openAIRequests.slice(0, 2));
});

test("OpenAI 分析成功但删除失败时，返回文字并提示文件 id", async () => {
  resetOpenAIMock({ deleteError: true });
  const result = await review([audio, "--provider", "openai", "--question", "q"]);
  assert.equal(result.text, "第一段\n第二段");
  assert.match(result.cleanup, /file-astra 失败（HTTP 503）/);
  assert.deepEqual(requestLabels(), openAIRequests);
});

test("OpenAI 分析超时后，用独立的时限删除文件", async () => {
  resetOpenAIMock({ stall: true });
  await assert.rejects(review([audio, "--provider", "openai", "--question", "q", "--timeout", "1"]), (error) => {
    assert.match(error.message, /超过 1 秒/);
    assert.equal(error.cleanup, "已删除上传的文件");
    return true;
  });
  assert.deepEqual(requestLabels(), openAIRequests);
});

test("OpenAI 不把未完成、无文字或拒答当成成功", async () => {
  for (const [response, message] of [
    [{ ...completedOpenAIResponse, status: "incomplete" }, /响应未完成/],
    [{ ...completedOpenAIResponse, output: [{ type: "message", status: "incomplete" }] }, /消息未完成/],
    [{ ...completedOpenAIResponse, output: [{ type: "message", content: [{ type: "output_text", text: " " }] }] }, /没有文字/],
    [{ ...completedOpenAIResponse, output: [completedOpenAIResponse.output[1], { type: "message", content: [{ type: "refusal" }] }] }, /拒绝回答/],
  ]) {
    resetOpenAIMock({ response });
    await assert.rejects(review([audio, "--provider", "openai", "--question", "q"]), message);
    assert.deepEqual(requestLabels(), openAIRequests);
  }
});

test("按来源、显式服务商、媒体类型和模型选择服务商", () => {
  const parse = (source, ...opts) => parseCli([source, "--question", "q", ...opts], openAIEnv());
  for (const ext of ["wav", "mp3", "m4a", "ogg", "WAV"]) {
    const options = parse(`track.${ext}`);
    assert.equal(options.provider, "gemini");
    assert.equal(options.mediaType, "audio");
    assert.equal(options.model, "gemini-4-argon");
  }
  for (const source of [video, webm, "https://youtu.be/abc123"]) {
    const options = parse(source);
    assert.equal(options.provider, "gemini");
    assert.equal(options.mediaType, "video");
    assert.equal(options.model, "gemini-4-argon");
  }
  assert.equal(parse(video, "--provider", "openai", "--type", "video").model, openAIModel);
  assert.equal(parse(video, "--model", openAIModel).provider, "openai");
  assert.equal(parse(video, "--provider", "gemini", "--model", "custom-gemini").model, "custom-gemini");
});

test("设置页选 Astra 后 MP4 优先走 OpenAI，切换服务前要求确认，显式选择优先", async () => {
  const config = { ...openAIEnv(), HOME: dir };
  const folder = join(dir, ".config", "media-review");
  mkdirSync(folder, { recursive: true });
  const settings = join(folder, "settings.json");
  writeFileSync(settings, JSON.stringify({ provider: "openai", keys: { openai: "saved-test-only" } }));
  const parse = (source, ...extra) => parseCli([source, "--question", "q", ...extra], config);
  resetOpenAIMock();
  assert.equal((await reviewMedia(parse(video), config)).provider, "openai");
  assert.deepEqual(requestLabels(), openAIRequests);
  assert.equal(parse(audio).provider, "openai");
  assert.equal(parse(audio, "--provider", "gemini").provider, "gemini");
  const largeAudio = join(dir, "large.m4a");
  writeFileSync(largeAudio, "");
  truncateSync(largeAudio, 100 * 1024 ** 2 + 1);
  const large = join(dir, "large.mp4");
  writeFileSync(large, "");
  truncateSync(large, 512_000_001);
  for (const file of [large, largeAudio, webm]) assert.equal(parse(file).provider, "openai");
  for (const args of [["https://youtu.be/test"], [video, "--fps", "3"], [video, "--mode", "agentic"]]) {
    assert.throws(() => parse(...args), /确认.*--provider gemini/);
    assert.equal(parse(...args, "--provider", "gemini").provider, "gemini");
  }
  assert.equal(parse(video, "--provider", "gemini").provider, "gemini");
  assert.equal(parse(video, "--model", "gemini-4-carbon").provider, "gemini");
  assert.throws(() => parse(video, "--provider", "openai", "--fps", "3"), UsageError);
  calls = [];
  delete config.OPENAI_API_KEY;
  await assert.rejects(reviewMedia(parse(video), config), /官方地址/);
  writeFileSync(settings, JSON.stringify({ provider: "openai" }));
  await assert.rejects(reviewMedia(parse(video), config), /OPENAI_API_KEY/);
  assert.equal(calls.length, 0);
  writeFileSync(settings, JSON.stringify({ provider: "gemini" }));
  assert.equal(parse(video).provider, "gemini");
  assert.equal(parse(audio).provider, "gemini");
});

test("超过 100 MB 只上传本地压缩副本，长文件未经确认不发请求", async () => {
  resetOpenAIMock();
  const big = join(dir, "big.mp4");
  writeFileSync(big, readFileSync(video));
  truncateSync(big, 100_000_001);
  const result = await review([big, "--provider", "openai", "--question", "q"]);
  assert.equal(result.converted, true);
  assert.equal(result.originalBytes, 100_000_001);
  assert.ok(result.bytes < 100_000 && calls[0].body.length < 110_000);
  assert.deepEqual(requestLabels(), openAIRequests);
  calls = [];
  const long = join(dir, "long.wav");
  execFileSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono", "-t", "601", long]);
  await assert.rejects(review([long, "--question", "q"]), /--allow-long/);
  assert.equal(calls.length, 0);
  const opts = parseCli([long, "--question", "q", "--allow-long", "--allow-large"], {});
  assert.ok(opts.allowLong && opts.allowLarge);
});

test("不支持的选项、组合、文件、问题和大小在发请求之前报错", async () => {
  resetOpenAIMock();
  const empty = join(dir, "empty.mp3");
  writeFileSync(empty, "");
  for (const [argv, message] of [
    [[video, "--provider", "other"], /--provider/],
    [[video, "--type", "image"], /--type/],
    [[video, "--type", "audio"], /输入格式不符/],
    [[audio, "--type", "video"], /输入格式不符/],
    [[video, "--provider", "gemini", "--model", openAIModel], /模型.*只适用于 OpenAI/],
    [[video, "--provider", "openai", "--model", "other"], /OpenAI 只支持模型/],
    [[audio, "--provider", "openai", "--model", "other"], /OpenAI 只支持模型/],
    [["https://youtu.be/abc", "--provider", "openai"], /OpenAI 不支持 YouTube/],
    [["https://youtu.be/abc", "--model", openAIModel], /OpenAI 不支持 YouTube/],
    [["https://youtu.be/abc", "--type", "audio"], /输入格式不符/],
    [[video, "--type", "video", "--type", "audio"], /不得重复/],
    [[audio, "--timeout", "0.0001"], /--timeout/],
    [[audio, "--timeout", "2147484"], /--timeout/],
    [[empty], /大小必须大于 0/],
    [[join(dir, "missing.mp3")], /找不到媒体文件/],
    ...[["mode", "static"], ["fps", "2"], ["start", "0"], ["end", "10"], ["resolution", "high"]]
      .map(([name, value]) => [[audio, `--${name}`, value], /仅适用于视频/]),
  ]) {
    await assert.rejects(review([...argv, "--question", "q"]), (error) => error instanceof UsageError && message.test(error.message), argv.join(" "));
  }
  await assert.rejects(review([audio, "--question", " \t"]), /审查问题不能为空/);
  await assert.rejects(review([audio, "--question-file", join(dir, "missing.txt")]), /无法读取问题文件/);
  await assert.rejects(review([audio, "--provider", "openai", "--question", "q"], env()), /OPENAI_API_KEY/);
  assert.equal(calls.length, 0);
});
