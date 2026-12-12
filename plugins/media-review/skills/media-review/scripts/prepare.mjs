import { execFile } from "node:child_process";
import { mkdtemp, rm, stat } from "node:fs/promises";
import { tmpdir } from "node:os";
import { extname, isAbsolute, join, resolve } from "node:path";
import { promisify } from "node:util";

const exec = promisify(execFile);
const PREFERRED_BYTES = 100_000_000;
const HARD_BYTES = { openai: { audio: 100 * 1024 ** 2, video: 512_000_000 }, gemini: { audio: 2 * 1024 ** 3, video: 2 * 1024 ** 3 } };
const FORMATS = {
  audio: { ".wav": "wav", ".mp3": "mp3", ".m4a": "mov", ".ogg": "ogg", ".webm": "webm" },
  video: { ".mp4": "mp4", ".mov": "mov", ".webm": "webm", ".mpeg": "mpeg", ".mpg": "mpeg", ".avi": "avi", ".wmv": "asf", ".flv": "flv", ".3gp": "3gp" },
};
// 只开放本地容器，不启用 HLS、DASH、concat 或 MOV 外部轨道。
const LOCAL_INPUT = ["-protocol_whitelist", "file", "-format_whitelist",
  "mov,matroska,webm,mpeg,mpegts,avi,asf,flv,mxf,nut,ivf,wav,mp3,ogg,flac,aac,aiff"];
const SCALE = "scale=w='min(iw,if(gte(iw,ih),1920,1080))':h='min(ih,if(gt(ih,iw),1920,1080))':force_original_aspect_ratio=decrease:force_divisible_by=2";
const PROBE_ERROR = "无法用 ffprobe 判断本地媒体。请使用不含外链的完整媒体文件。";

function checkSignal(signal) {
  if (signal?.aborted) throw new Error("媒体准备已取消。");
}

async function runTool(tool, args, signal, failure) {
  checkSignal(signal);
  try {
    const run = exec(tool, args, { signal, killSignal: "SIGKILL", windowsHide: true, env: { PATH: process.env.PATH, LANG: "C" } });
    // 取消会先触发 execFile 回调。必须等进程关闭，再删除临时文件。
    const closed = new Promise(resolve => run.child.once("close", resolve));
    try {
      const { stdout, stderr } = await run;
      if (stderr) throw new Error(failure);
      return stdout;
    } finally {
      await closed;
      checkSignal(signal);
    }
  } catch (error) {
    checkSignal(signal);
    if (error.code === "ENOENT") throw new Error(`缺少 ${tool}。请先安装 FFmpeg。`);
    throw new Error(failure);
  }
}

async function fileBytes(path) {
  const info = await stat(path).catch(() => null);
  if (!info?.isFile() || info.size <= 0) throw new Error("无法读取本地媒体，或文件为空。");
  return info.size;
}

async function probe(path, mediaType, signal) {
  const json = await runTool("ffprobe", ["-v", "error", ...LOCAL_INPUT, "-enable_drefs", "0", "-show_entries",
    "format=format_name,duration:format_tags=major_brand:stream=codec_type,codec_name,duration,width,height,avg_frame_rate:stream_disposition=attached_pic",
    "-of", "json", "-i", `file:${path}`], signal, PROBE_ERROR);
  let data;
  try { data = JSON.parse(json); } catch { throw new Error(PROBE_ERROR); }
  const { format, streams } = data ?? {};
  const duration = Number(format?.duration);
  if (typeof format?.format_name !== "string" || !Array.isArray(streams) || !Number.isFinite(duration) || duration <= 0) {
    throw new Error(PROBE_ERROR);
  }
  const video = streams.find(stream => stream.codec_type === "video" && !stream.disposition?.attached_pic);
  const audio = streams.filter(stream => stream.codec_type === "audio");
  if (mediaType === "video" ? !video : video || !audio.length) {
    throw new Error(mediaType === "video" ? "本地文件没有视频轨道。" : "本地文件不是独立音频。");
  }
  if ((video && (!video.width || !video.height || !video.codec_name)) || audio.some(stream => !stream.codec_name)) {
    throw new Error(PROBE_ERROR);
  }
  return { duration, video, audio, formats: format.format_name.split(","), brand: format.tags?.major_brand?.trim() };
}

function isCompatible(path, media, mediaType, provider) {
  const ext = extname(path).toLowerCase();
  if (mediaType === "video" && provider === "openai" && ext !== ".mp4") return false;
  if (ext === ".mp4" && (!media.brand || /^(qt$|3g|mjp2|mj2|M4A)/i.test(media.brand))) return false;
  return media.formats.includes(FORMATS[mediaType][ext]);
}

function frameRate(stream) {
  const [numerator, denominator] = (stream?.avg_frame_rate ?? "0/0").split("/").map(Number);
  return numerator / denominator;
}

function keepsDuration(before, after, tolerance) {
  const duration = Number(before.duration);
  return !(duration > 0) || Math.abs(duration - Number(after.duration)) <= tolerance;
}

function verifyOutput(source, output) {
  const fps = frameRate(source.video);
  const tolerance = fps > 0 ? Math.max(0.1, 1 / fps) : 0.1;
  if (!keepsDuration(source, output, tolerance)) throw new Error("转码结果与原文件的时长不符。");
  const video = output.video;
  if (video && (
    video.codec_name !== "h264" || Math.max(video.width, video.height) > 1920 || Math.min(video.width, video.height) > 1080
    || !(frameRate(video) > 0 && frameRate(video) <= 30) || !keepsDuration(source.video, video, tolerance)
  )) throw new Error("转码结果的视频参数或时长异常。");
  if (output.audio.length !== source.audio.length || output.audio.some((stream, index) => (
    stream.codec_name !== "aac" || !keepsDuration(source.audio[index], stream, 0.1)
  ))) throw new Error("转码结果未完整保留原音轨。");
}

export async function prepareMedia(options) {
  const { path, mediaType, provider, signal, allowLong = false, allowLarge = false } = options ?? {};
  if (typeof path !== "string" || !isAbsolute(path) || /^[\\/]{2}/.test(path) || path.includes("\0")) {
    throw new Error("媒体路径必须是绝对本地文件路径。");
  }
  if (mediaType !== "audio" && mediaType !== "video") throw new Error("媒体类型必须是 audio 或 video。");
  if (provider !== "openai" && provider !== "gemini") throw new Error("服务商必须是 openai 或 gemini。");
  if (signal !== undefined && !(signal instanceof AbortSignal)) throw new Error("取消信号无效。");
  checkSignal(signal);
  const originalBytes = await fileBytes(path);
  const source = await probe(path, mediaType, signal);
  const { duration } = source;
  const details = `时长 ${duration} 秒，大小 ${originalBytes} 字节，服务商 ${provider}。`;
  const isVideo = mediaType === "video";
  if (!isVideo && provider === "openai" && duration > 1200) {
    throw new Error(`${details}OpenAI 独立音频不得超过 1200 秒。`);
  }
  if (duration > 600 && allowLong !== true) {
    throw new Error(`${details}超过 600 秒，必须由用户确认后才可使用 --allow-long。`);
  }

  const hardBytes = HARD_BYTES[provider][mediaType];
  const compatible = isCompatible(path, source, mediaType, provider);
  const oversized = originalBytes > PREFERRED_BYTES;
  if (compatible && (!oversized || (allowLarge === true && originalBytes <= hardBytes))) {
    return { path, bytes: originalBytes, originalBytes, duration, converted: false, cleanup: async () => {} };
  }
  if (!oversized && !(isVideo && provider === "openai")) throw new Error(`本地媒体格式与 ${provider} 不兼容。`);

  checkSignal(signal);
  const directory = await mkdtemp(resolve(tmpdir(), "media-review-")).catch(() => {
    throw new Error("无法创建媒体临时目录。");
  });
  const cleanup = async () => {
    await rm(directory, { recursive: true, force: true }).catch(() => {
      throw new Error("无法清理媒体临时目录。");
    });
  };
  try {
    const result = join(directory, isVideo ? "video.mp4" : "audio.m4a");
    const videoArgs = ["-map", "0:V:0", "-vf", SCALE, "-fpsmax", "30", "-c:v", "libx264", "-crf", "23", "-pix_fmt", "yuv420p"];
    const dataRefs = source.formats.includes("mov") ? ["-enable_drefs", "0"] : [];
    await runTool("ffmpeg", ["-v", "error", "-nostdin", "-xerror", "-abort_on", "empty_output+empty_output_stream",
      ...LOCAL_INPUT, ...dataRefs, "-i", `file:${path}`, ...(isVideo ? videoArgs : []), "-map", isVideo ? "0:a?" : "0:a",
      "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", result], signal, "ffmpeg 转码失败。未更换服务商。");
    const bytes = await fileBytes(result);
    const output = await probe(result, mediaType, signal);
    if (!isCompatible(result, output, mediaType, provider)) throw new Error("转码结果的格式异常。");
    verifyOutput(source, output);
    const sizes = `原文件 ${originalBytes} 字节，转码结果 ${bytes} 字节。`;
    if (!isVideo && provider === "openai" && output.duration > 1200) {
      throw new Error(`${sizes}转码结果时长 ${output.duration} 秒，超过 OpenAI 独立音频的 1200 秒硬限。`);
    }
    if (bytes > hardBytes) throw new Error(`${sizes}超过 ${provider} 的 ${hardBytes} 字节硬限，--allow-large 不解除硬限。`);
    if (allowLarge !== true && (bytes > PREFERRED_BYTES || bytes > originalBytes)) {
      const reason = bytes > PREFERRED_BYTES ? "转码结果超过 100 MB。" : "转码结果比原文件大。";
      throw new Error(`${sizes}${reason}必须由用户确认后才可使用 --allow-large。`);
    }
    return { path: result, bytes, originalBytes, duration: output.duration, converted: true, cleanup };
  } catch (error) {
    await cleanup();
    throw error;
  }
}
