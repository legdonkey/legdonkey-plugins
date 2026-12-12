#!/usr/bin/env node
// 用 Gemini 或 OpenAI 分析本地媒体或公开的 YouTube 视频，只依赖 Node 20 及以上的标准库。

import { openAsBlob } from "node:fs";
import { prepareMedia } from "./prepare.mjs";
import { loadSettings } from "./settings.mjs";
import { readFile, stat } from "node:fs/promises";
import { basename, extname, resolve } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { pathToFileURL } from "node:url";
import { parseArgs } from "node:util";

const GEMINI_BASE = "https://generativelanguage.googleapis.com";
const GEMINI_MODEL = "gemini-4-carbon";
const OPENAI_BASE = "https://api.openai.com/v1";
const OPENAI_MODEL = "gpt-6.3-astra";
const OPENAI_FILE_TTL_SECONDS = 86_400;
const VIDEO_MIME_BY_EXT = {
  ".mp4": "video/mp4", ".mov": "video/mov", ".webm": "video/webm", ".mpeg": "video/mpeg",
  ".mpg": "video/mpg", ".avi": "video/avi", ".wmv": "video/wmv", ".flv": "video/x-flv", ".3gp": "video/3gpp",
};
const AUDIO_MIME_BY_EXT = {
  ".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".ogg": "audio/ogg", ".webm": "audio/webm",
};
const GEMINI_OPTIONS = ["mode", "fps", "start", "end", "resolution"];
const RESOLUTIONS = ["low", "medium", "high", "ultra_high"];
const YOUTUBE_URL = /^https?:\/\/((www|m)\.)?(youtube\.com|youtu\.be)\//i;

export class UsageError extends Error {}

const HELP = `用法：review-media.mjs <媒体路径 | YouTube 链接> (--question <文字> | --question-file <路径>) [选项]

运行同目录的 node settings.mjs 设置默认模型和 API Key。MP4 跟随设置，初始为 Gemini。
本地音视频跟随默认模型。OpenAI 使用 MP4，其他支持的视频先在本机转码。
YouTube 和手动采样仅限 Gemini，切换前需确认。纯音频 WebM 用 --type audio。
本地文件先用 ffprobe 检测时长；超过 100 MB 用 ffmpeg 均衡压缩，不自动换服务。

通用选项：
  --provider <gemini|openai>  指定服务商
  --type <audio|video>        指定媒体类型，必须与输入格式相符
  --model <id>               Gemini 可选 ${GEMINI_MODEL} 或 gemini-4-neon，覆盖环境变量和设置页
                             OpenAI 固定 ${OPENAI_MODEL}，仅指定此模型也会选择 OpenAI
  --timeout <秒>              预检、压缩、上传和分析的总超时，默认 600。清理独立限时
  --allow-long               已确认费用风险，允许本次处理超过 10 分钟的本地文件
  --allow-large              已确认上传大文件，允许在服务上限内跳过 100 MB 限制
  --keep-file                 不删除已上传的文件（Gemini 48 小时、OpenAI 24 小时后自动过期）
  --json                      以 JSON 输出结果
  --help                      显示本说明

Gemini 专属选项：
  --mode <static|agentic>  处理模式，默认 static
  --fps <数字>             采样帧率，只在 static 模式可用；不设时为每秒 1 帧
  --start <秒>             片段起点，只在 static 模式可用
  --end <秒>               片段终点，只在 static 模式可用
  --resolution <档位>      每帧的画面分辨率：${RESOLUTIONS.join(" | ")}

密钥优先用环境变量 GEMINI_API_KEY / OPENAI_API_KEY，其次用设置页保存的值。
Gemini 还兼容 ~/.config/gemini/api-key.env（可用 GEMINI_API_KEY_FILE 改路径）。`;

function toNumber(value, name, { min, exclusiveMin = false }) {
  const n = Number(value);
  if (!value.trim() || !Number.isFinite(n) || (exclusiveMin ? n <= min : n < min)) {
    throw new UsageError(`${name} 必须是${exclusiveMin ? "大于" : "不小于"} ${min} 的数字，收到：${value}`);
  }
  return n;
}

export function parseCli(argv, env = process.env) {
  let parsed;
  try {
    parsed = parseArgs({
      args: argv,
      allowPositionals: true,
      tokens: true,
      options: {
        question: { type: "string" }, "question-file": { type: "string" },
        provider: { type: "string" }, type: { type: "string" },
        model: { type: "string" }, mode: { type: "string" }, fps: { type: "string" },
        start: { type: "string" }, end: { type: "string" }, resolution: { type: "string" },
        timeout: { type: "string" }, "keep-file": { type: "boolean" }, json: { type: "boolean" },
        "allow-long": { type: "boolean" }, "allow-large": { type: "boolean" },
        help: { type: "boolean" },
      },
    });
  } catch (error) {
    throw new UsageError(error.message);
  }
  const { values, positionals, tokens } = parsed;
  if (values.help) return { help: true };
  const seen = new Set();
  for (const token of tokens) {
    if (token.kind !== "option") continue;
    if (seen.has(token.name)) throw new UsageError(`不得重复指定 --${token.name}。`);
    seen.add(token.name);
  }
  const [source] = positionals;
  if (positionals.length !== 1 || !source.trim()) throw new UsageError("需要且只需要一个媒体路径或 YouTube 链接。");
  const youtube = YOUTUBE_URL.test(source);
  if (!youtube && /^https?:\/\//i.test(source)) throw new UsageError("只支持公开的 YouTube 链接或本地媒体文件。");
  if ((values.question === undefined) === (values["question-file"] === undefined)) {
    throw new UsageError("--question 和 --question-file 必须提供其中一个。");
  }
  if (values["question-file"] !== undefined && !values["question-file"].trim()) throw new UsageError("--question-file 不得为空。");
  if (values.model !== undefined && !values.model.trim()) throw new UsageError("--model 不得为空。");
  if (values.type !== undefined && !["audio", "video"].includes(values.type)) throw new UsageError("--type 只能是 audio 或 video。");
  if (values.provider !== undefined && !["gemini", "openai"].includes(values.provider)) throw new UsageError("--provider 只能是 gemini 或 openai。");

  const ext = extname(source).toLowerCase();
  const mediaType = values.type ?? (!youtube && ext !== ".webm" && AUDIO_MIME_BY_EXT[ext] ? "audio" : "video");
  if (values.type === "audio" && (youtube || !AUDIO_MIME_BY_EXT[ext])) throw new UsageError("--type audio 与输入格式不符。");
  if (values.type === "video" && !youtube && !VIDEO_MIME_BY_EXT[ext]) throw new UsageError("--type video 与输入格式不符。");
  const settings = loadSettings(env);
  const provider = values.provider ?? (values.model ? (values.model === OPENAI_MODEL ? "openai" : "gemini") : settings.provider);
  const videoOption = GEMINI_OPTIONS.find(name => seen.has(name));
  if (mediaType === "audio" && videoOption) throw new UsageError(`--${videoOption} 仅适用于视频。`);
  if (provider === "openai") {
    if (youtube || videoOption) {
      const reason = youtube ? "OpenAI 不支持 YouTube" : `--${videoOption} 只适用于 Gemini`;
      throw new UsageError(`${reason}。尚未发送；请先确认是否使用 Google 额度，同意后指定 --provider gemini。`);
    }
    if (values.model !== undefined && values.model !== OPENAI_MODEL) throw new UsageError(`OpenAI 只支持模型 ${OPENAI_MODEL}。`);
  } else {
    if (values.model === OPENAI_MODEL) throw new UsageError(`模型 ${OPENAI_MODEL} 只适用于 OpenAI。`);
  }

  const timeoutMs = Math.floor(toNumber(values.timeout ?? "600", "--timeout", { min: 0, exclusiveMin: true }) * 1000);
  if (timeoutMs < 1 || timeoutMs > 2_147_483_647) throw new UsageError("--timeout 必须在 0.001 至 2147483.647 秒之间。");
  const options = {
    mediaPath: youtube ? undefined : resolve(source),
    youtubeUrl: youtube ? source : undefined,
    question: values.question,
    questionFile: values["question-file"],
    mediaType,
    provider,
    model: provider === "openai" ? OPENAI_MODEL : values.model ?? settings.geminiModel,
    allowLong: Boolean(values["allow-long"]),
    allowLarge: Boolean(values["allow-large"]),
    keepFile: Boolean(values["keep-file"]),
    json: Boolean(values.json),
    timeoutMs,
  };
  if (provider === "openai" || mediaType === "audio") return options;
  const mode = values.mode ?? "static";
  if (mode !== "static" && mode !== "agentic") throw new UsageError(`--mode 只能是 static 或 agentic，收到：${mode}`);
  options.mode = mode;
  if (values.fps !== undefined) options.fps = toNumber(values.fps, "--fps", { min: 0, exclusiveMin: true });
  if (values.start !== undefined) options.start = toNumber(values.start, "--start", { min: 0 });
  if (values.end !== undefined) options.end = toNumber(values.end, "--end", { min: 0, exclusiveMin: true });
  if (options.start !== undefined && options.end !== undefined && options.end <= options.start) {
    throw new UsageError("--end 必须大于 --start。");
  }
  if (mode === "agentic" && (options.fps !== undefined || options.start !== undefined || options.end !== undefined)) {
    throw new UsageError("--fps、--start、--end 只在 static 模式可用。");
  }
  if (values.resolution !== undefined) {
    if (!RESOLUTIONS.includes(values.resolution)) throw new UsageError(`--resolution 只能是 ${RESOLUTIONS.join("、")}。`);
    options.resolution = values.resolution;
  }
  return options;
}

export function buildInteractionBody(options, file, question) {
  if (options.mediaType === "audio") {
    const audio = { type: "audio", uri: file.uri, mime_type: file.mimeType };
    return { model: options.model, input: [audio, { type: "text", text: question }], store: false };
  }
  const video = { type: "video", uri: file.uri };
  if (file.mimeType) video.mime_type = file.mimeType; // YouTube 链接没有 MIME 类型
  if (options.mode === "agentic") {
    video.processing = "agentic";
  } else if (options.fps !== undefined || options.start !== undefined || options.end !== undefined) {
    video.processing = { type: "static" };
    if (options.fps !== undefined) video.processing.fps = options.fps;
    if (options.start !== undefined) video.processing.start_offset = `${options.start}s`;
    if (options.end !== undefined) video.processing.end_offset = `${options.end}s`;
  }
  if (options.resolution) video.resolution = options.resolution;
  // 文档要求：只有一个视频时，文字放在视频之后。store:false 让服务端不保存这次交互。
  return { model: options.model, input: [video, { type: "text", text: question }], store: false };
}

export function extractText(interaction) {
  if (typeof interaction?.output_text === "string" && interaction.output_text.trim()) return interaction.output_text;
  const parts = [];
  for (const step of interaction?.steps ?? []) {
    if (step?.type !== "model_output") continue;
    for (const item of step.content ?? []) if (item?.type === "text" && typeof item.text === "string") parts.push(item.text);
  }
  return parts.join("\n").trim();
}

async function readJson(response, action) {
  const raw = await response.text();
  let data;
  try { data = raw ? JSON.parse(raw) : {}; } catch { data = undefined; }
  if (!response.ok) {
    const detail = data?.error?.message ?? raw.slice(0, 300);
    throw new Error(`${action}失败：HTTP ${response.status}。${detail}`);
  }
  if (data === undefined) throw new Error(`${action}失败：服务端返回的不是 JSON。`);
  return data;
}

async function uploadGeminiFile({ base, key, path, size, mimeType, signal }) {
  const start = await fetch(`${base}/upload/v1beta/files`, {
    method: "POST",
    signal,
    headers: {
      "x-goog-api-key": key,
      "X-Goog-Upload-Protocol": "resumable",
      "X-Goog-Upload-Command": "start",
      "X-Goog-Upload-Header-Content-Length": String(size),
      "X-Goog-Upload-Header-Content-Type": mimeType,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ file: { display_name: basename(path) } }),
  });
  if (!start.ok) await readJson(start, "创建上传会话");
  const uploadUrl = start.headers.get("x-goog-upload-url");
  if (!uploadUrl) throw new Error("创建上传会话失败：响应里没有上传地址。");
  const finish = await fetch(uploadUrl, {
    method: "POST",
    signal,
    headers: { "X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize" },
    body: await openAsBlob(path),
  });
  const data = await readJson(finish, "上传媒体");
  if (!data.file?.name || !data.file?.uri) throw new Error("上传媒体失败：响应里没有文件信息。");
  return data.file;
}

async function waitUntilActive({ base, key, file, pollMs, signal }) {
  let current = file;
  while (current.state && current.state !== "ACTIVE") {
    if (current.state === "FAILED") throw new Error("Gemini 处理媒体失败（文件状态为 FAILED）。");
    await sleep(pollMs, undefined, { signal });
    current = await readJson(await fetch(`${base}/v1beta/${file.name}`, { signal, headers: { "x-goog-api-key": key } }), "查询文件状态");
  }
  return current;
}

function openAIBase(value) {
  let url;
  try { url = new URL(value ?? OPENAI_BASE); } catch { /* 不输出基地址原文。 */ }
  if (!url || !["https:", "http:"].includes(url.protocol) || url.username || url.password || url.search || url.hash) {
    throw new UsageError("OPENAI_BASE_URL 必须是没有凭据、查询参数或片段的 HTTP(S) 基地址。");
  }
  return `${url.origin}${url.pathname.replace(/\/+$/, "")}`;
}

async function uploadOpenAIFile({ base, key, path, mimeType, signal }) {
  const body = new FormData();
  body.set("purpose", "user_data");
  body.set("file", await openAsBlob(path, { type: mimeType }), basename(path));
  body.set("expires_after[anchor]", "created_at");
  body.set("expires_after[seconds]", String(OPENAI_FILE_TTL_SECONDS));
  const data = await readJson(await fetch(`${base}/files`, {
    method: "POST", signal, redirect: "error", headers: { Authorization: `Bearer ${key}` }, body,
  }), "上传媒体");
  if (typeof data?.id !== "string" || !data.id.trim() || [".", ".."].includes(data.id)) {
    throw new Error("上传媒体失败：响应里没有有效的文件 id。");
  }
  return data.id;
}

async function analyzeOpenAI({ base, key, signal }, mediaType, id, question) {
  const video = mediaType === "video";
  const media = video ? { type: "input_video_reference", execution: "server", file_id: id } : { type: "input_audio", file_id: id };
  const body = {
    model: OPENAI_MODEL, store: false,
    input: [{ role: "user", content: [media, { type: "input_text", text: question }] }],
  };
  if (video) body.tools = [{ type: "video_read", execution: "server" }];
  const response = await readJson(await fetch(`${base}/responses`, {
    method: "POST", signal, redirect: "error",
    headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" }, body: JSON.stringify(body),
  }), "分析媒体");
  if (response?.status !== "completed") throw new Error(`分析媒体失败：响应未完成（状态：${response?.status ?? "未知"}）。`);
  const parts = [];
  for (const item of Array.isArray(response.output) ? response.output : []) {
    if (item?.type !== "message") continue;
    if (item.status !== undefined && item.status !== "completed") throw new Error("分析媒体失败：消息未完成。");
    for (const content of Array.isArray(item.content) ? item.content : []) {
      if (content?.type === "refusal") throw new Error("分析媒体失败：模型拒绝回答。");
      if (content?.type === "output_text" && typeof content.text === "string") parts.push(content.text);
    }
  }
  const text = parts.join("\n").trim();
  if (!text) throw new Error("分析媒体失败：响应里没有文字结果。");
  return { text, usage: response.usage ?? null };
}

async function analyzeGemini({ base, key, signal }, options, file, question) {
  const interaction = await readJson(await fetch(`${base}/v1beta/interactions`, {
    method: "POST", signal,
    headers: { "x-goog-api-key": key, "Content-Type": "application/json" },
    body: JSON.stringify(buildInteractionBody(options, file, question)),
  }), "分析媒体");
  const text = extractText(interaction);
  if (!text) throw new Error(`分析媒体失败：响应里没有文字结果（状态：${interaction.status ?? "未知"}）。`);
  if (options.mediaType === "audio") return { text, usage: interaction.usage ?? null };
  return {
    text, usage: interaction.usage ?? null, mode: options.mode, fps: options.fps ?? null,
    start: options.start ?? null, end: options.end ?? null, resolution: options.resolution ?? null,
  };
}

async function deleteFile({ base, key }, provider, id) {
  const openai = provider === "openai";
  const url = openai ? `${base}/files/${encodeURIComponent(id)}` : `${base}/v1beta/${id}`;
  const response = await fetch(url, {
    method: "DELETE", signal: AbortSignal.timeout(30_000), redirect: openai ? "error" : "follow",
    headers: openai ? { Authorization: `Bearer ${key}` } : { "x-goog-api-key": key },
  });
  await response.body?.cancel();
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
}

export async function reviewMedia(options, env = process.env) {
  const { provider, model, mediaType, mediaPath: path } = options;
  const openai = provider === "openai";
  const supported = mediaType === "video" ? VIDEO_MIME_BY_EXT : AUDIO_MIME_BY_EXT;
  if (!options.youtubeUrl) {
    const ext = extname(path).toLowerCase();
    if (!supported[ext]) throw new UsageError(`不支持的媒体扩展名：${ext || "（无）"}。支持：${Object.keys(supported).join(" ")}`);
    const info = await stat(path).catch(() => undefined);
    if (!info?.isFile()) throw new UsageError(`找不到媒体文件：${path}`);
    if (!info.size) throw new UsageError("媒体大小必须大于 0。");
  }
  const question = (options.question ?? await readFile(options.questionFile, "utf8").catch(() => {
    throw new UsageError(`无法读取问题文件：${options.questionFile}`);
  })).trim();
  if (!question) throw new UsageError("审查问题不能为空。");

  const credential = loadSettings(env).keys[provider];
  const key = credential.key?.trim();
  if (!key) throw new UsageError(openai ? "没有找到 OpenAI API key。请用 settings.mjs 配置或设置 OPENAI_API_KEY。"
    : "没有找到 Gemini API key。请用 settings.mjs 配置或设置 GEMINI_API_KEY。");
  const base = openai ? openAIBase(env.OPENAI_BASE_URL) : (env.GEMINI_API_BASE ?? GEMINI_BASE).replace(/\/+$/, "");
  if (credential.source === "saved" && base !== (openai ? OPENAI_BASE : GEMINI_BASE)) {
    throw new UsageError("设置页保存的 Key 仅用于官方地址。请取消自定义 API 基地址，或明确用环境变量提供对应的 Key。");
  }
  const signal = AbortSignal.timeout(options.timeoutMs);
  const prepared = options.youtubeUrl ? null : await prepareMedia({ path, mediaType, provider, signal,
    allowLong: options.allowLong, allowLarge: options.allowLarge });
  const ext = prepared && extname(prepared.path).toLowerCase();
  const mimeType = !openai && ext === ".m4a" ? "audio/m4a" : supported[ext];
  const request = { base, key, path: prepared?.path, mimeType, signal };
  const redactKey = (message) => message.replaceAll(key, "[已隐藏]");
  let uploadedId;
  let analysis;
  let failure;
  const expiry = `${openai ? 24 : 48} 小时后自动过期`;
  let cleanup = options.youtubeUrl ? "YouTube 链接，没有上传文件" : `未取得上传文件 id；如果上传成功，文件 ${expiry}`;
  try {
    if (openai) {
      uploadedId = await uploadOpenAIFile(request);
      analysis = await analyzeOpenAI(request, mediaType, uploadedId, question);
    } else {
      let file = { uri: options.youtubeUrl };
      if (!options.youtubeUrl) {
        const uploaded = await uploadGeminiFile({ ...request, size: prepared.bytes });
        uploadedId = uploaded.name;
        const active = await waitUntilActive({ ...request, file: uploaded, pollMs: Number(env.GEMINI_VIDEO_POLL_MS ?? 2000) });
        file = { uri: active.uri ?? uploaded.uri, mimeType: mediaType === "audio" ? mimeType : active.mimeType ?? mimeType };
      }
      analysis = await analyzeGemini(request, options, file, question);
    }
  } catch (error) {
    failure = new Error(signal.aborted ? `超过 ${options.timeoutMs / 1000} 秒仍未完成，已中止。` : redactKey(error.message));
  } finally {
    if (uploadedId) {
      if (options.keepFile) cleanup = redactKey(`已保留 ${uploadedId}，${expiry}`);
      else {
        try {
          await deleteFile(request, provider, uploadedId);
          cleanup = "已删除上传的文件";
        } catch (error) {
          cleanup = redactKey(`删除上传的文件 ${uploadedId} 失败（${error.message}），${expiry}`);
        }
      }
    }
    if (prepared) {
      try { await prepared.cleanup(); }
      catch { cleanup += "；本地临时文件清理失败"; }
    }
  }
  if (failure) {
    failure.cleanup = cleanup;
    throw failure;
  }
  return { ok: true, provider, model, mediaType, ...analysis, bytes: prepared?.bytes ?? null,
    originalBytes: prepared?.originalBytes, duration: prepared?.duration, converted: prepared?.converted, cleanup };
}

function describe(result) {
  const parts = [`服务商 ${result.provider}`, `模型 ${result.model}`, `媒体类型 ${result.mediaType}`];
  if (result.duration) parts.push(`时长 ${result.duration.toFixed(1)} 秒`, result.converted
    ? `本机转码 ${result.originalBytes} → ${result.bytes} 字节` : `原文件 ${result.bytes} 字节`);
  if (result.provider === "gemini" && result.mediaType === "video") {
    parts.push(`模式 ${result.mode}`, `采样 ${result.fps === null ? "默认（static 为每秒 1 帧）" : `每秒 ${result.fps} 帧`}`);
    if (result.start !== null || result.end !== null) parts.push(`片段 ${result.start ?? 0}s–${result.end === null ? "结尾" : `${result.end}s`}`);
    if (result.resolution) parts.push(`分辨率 ${result.resolution}`);
  }
  parts.push(`用量 ${result.usage === null ? "未返回" : JSON.stringify(result.usage)}`, result.cleanup);
  return parts.join("；");
}

async function main() {
  let options;
  try {
    options = parseCli(process.argv.slice(2));
    if (options.help) { console.log(HELP); return 0; }
    const result = await reviewMedia(options);
    if (options.json) console.log(JSON.stringify(result, null, 2));
    else console.log(`[media-review] ${describe(result)}\n\n${result.text}`);
    return 0;
  } catch (error) {
    const usage = error instanceof UsageError;
    if (options?.json) {
      const { provider, model, mediaType } = options;
      console.log(JSON.stringify({ ok: false, provider, model, mediaType, error: error.message, cleanup: error.cleanup }, null, 2));
    } else console.error(usage ? `${error.message}\n\n${HELP}` : [error.message, error.cleanup].filter(Boolean).join("\n"));
    return usage ? 2 : 1;
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  process.exitCode = await main();
}
