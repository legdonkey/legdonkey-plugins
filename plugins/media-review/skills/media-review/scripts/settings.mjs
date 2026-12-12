import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { closeSync, lstatSync, mkdirSync, openSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { dirname, join, win32 } from "node:path";
import { pathToFileURL } from "node:url";

const LOOPBACK = "127.0.0.1";
const IDLE_MS = 30 * 60_000;
const MAX_BODY_BYTES = 20 * 1024;
const KEY_VARS = { gemini: "GEMINI_API_KEY", openai: "OPENAI_API_KEY" };
const PROVIDERS = Object.keys(KEY_VARS);
const GEMINI_MODELS = ["gemini-4-carbon", "gemini-4-neon"];
const ASSETS = {
  "/": [new URL("../assets/settings.html", import.meta.url), "text/html; charset=utf-8"],
  "/settings.js": [new URL("../assets/settings.js", import.meta.url), "text/javascript; charset=utf-8"],
};
const SECURITY_HEADERS = {
  "Cache-Control": "no-store",
  "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
  "Cross-Origin-Resource-Policy": "same-origin",
  "Referrer-Policy": "no-referrer",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
};

class SettingsError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

const homeOf = (env) => env.HOME || env.USERPROFILE;
const validKey = (key) => typeof key === "string" && key.length > 0 && key.length <= 4096 && !/[^!-~]/.test(key);
const hasOnly = (object, names) => object !== null && typeof object === "object" && !Array.isArray(object)
  && Object.keys(object).every((name) => names.includes(name));

function settingsFile(env) {
  const home = homeOf(env);
  return home ? join(home, ".config", "media-review", "settings.json") : undefined;
}

function readSaved(file) {
  if (!file) return {};
  try {
    const info = lstatSync(file, { throwIfNoEntry: false });
    if (!info) return {};
    if (info.isFile()) {
      const saved = JSON.parse(readFileSync(file, "utf8"));
      if (hasOnly(saved, ["provider", "geminiModel", "keys"])
        && (saved.geminiModel === undefined || GEMINI_MODELS.includes(saved.geminiModel))
        && (!Object.hasOwn(saved, "provider") || PROVIDERS.includes(saved.provider))
        && (!Object.hasOwn(saved, "keys") || (hasOnly(saved.keys, PROVIDERS) && Object.values(saved.keys).every(validKey)))) {
        return saved;
      }
    }
  } catch { /* 不传出文件路径、内容或解析错误原文。 */ }
  throw new SettingsError(500, "无法读取本机配置。请检查 settings.json 的格式和权限。");
}

function legacyGeminiKey(env) {
  const home = homeOf(env);
  const file = env.GEMINI_API_KEY_FILE ?? (home ? join(home, ".config", "gemini", "api-key.env") : undefined);
  if (!file) return undefined;
  try {
    return readFileSync(file, "utf8").match(/^\s*(?:export\s+)?GEMINI_API_KEY=["']?([^"'\s]+)["']?\s*$/m)?.[1];
  } catch { return undefined; }
}

function effectiveSettings(saved, env) {
  const keys = {};
  for (const provider of PROVIDERS) {
    const fromEnv = env[KEY_VARS[provider]];
    const fromSaved = saved.keys?.[provider];
    const fromLegacy = !fromEnv && !fromSaved && provider === "gemini" ? legacyGeminiKey(env) : undefined;
    keys[provider] = fromEnv ? { source: "env", key: fromEnv }
      : fromSaved ? { source: "saved", key: fromSaved }
      : fromLegacy ? { source: "legacy", key: fromLegacy }
      : { source: "none", key: null };
  }
  return { provider: saved.provider ?? "gemini", geminiModel: env.GEMINI_VIDEO_MODEL || saved.geminiModel || GEMINI_MODELS[0], keys };
}

export function loadSettings(env = process.env) {
  return effectiveSettings(readSaved(settingsFile(env)), env);
}

function saveSettings(changes, env) {
  if (!hasOnly(changes, ["provider", "geminiModel", "keys"]) || !PROVIDERS.includes(changes.provider) || !hasOnly(changes.keys, PROVIDERS)) {
    throw new SettingsError(400, "设置格式无效。请选择服务商并提供密钥设置。");
  }
  if (changes.geminiModel !== undefined) {
    if (!GEMINI_MODELS.includes(changes.geminiModel)) throw new SettingsError(400, "请选择 Gemini 4 Carbon 或 Neon。");
    if (env.GEMINI_VIDEO_MODEL) throw new SettingsError(409, "请先取消 GEMINI_VIDEO_MODEL 环境变量再切换 Gemini 模型。");
  }
  for (const [provider, key] of Object.entries(changes.keys)) {
    if (env[KEY_VARS[provider]]) throw new SettingsError(409, "环境变量管理的密钥不能修改或移除。");
    if (key !== null && !validKey(key)) {
      throw new SettingsError(400, "密钥必须包含 1 至 4096 个可见 ASCII 字符，不得包含空白。");
    }
  }

  const file = settingsFile(env);
  if (!file) throw new SettingsError(500, "找不到用户主目录，无法保存配置。");
  const previous = readSaved(file);
  const keys = previous.keys ?? {};
  for (const [provider, key] of Object.entries(changes.keys)) {
    if (key === null) delete keys[provider];
    else keys[provider] = key;
  }
  const saved = { provider: changes.provider, geminiModel: changes.geminiModel ?? previous.geminiModel, keys };
  const temporary = `${file}.${randomUUID()}.tmp`;
  mkdirSync(dirname(file), { recursive: true, mode: 0o700 });
  const fd = openSync(temporary, "wx", 0o600);
  try {
    try { writeFileSync(fd, `${JSON.stringify(saved)}\n`); } finally { closeSync(fd); }
    renameSync(temporary, file);
  } catch (error) {
    try { rmSync(temporary, { force: true }); } catch { /* 保留原写入错误。 */ }
    throw error;
  }
  return effectiveSettings(saved, env);
}

function maskedSettings({ provider, geminiModel, keys }) {
  for (const [id, { source, key }] of Object.entries(keys)) {
    keys[id] = { source, mask: key ? `••••${key.length > 8 ? key.slice(-4) : ""}` : "" };
  }
  return { provider, geminiModel, keys, geminiModelFromEnv: Boolean(process.env.GEMINI_VIDEO_MODEL) };
}

function singleHeader(req, name) {
  const values = req.headersDistinct[name];
  return values?.length === 1 ? values[0] : undefined;
}

async function readChanges(req) {
  const tooLarge = () => new SettingsError(413, "请求体过大。");
  if (Number(req.headers["content-length"]) > MAX_BODY_BYTES) throw tooLarge();
  const chunks = [];
  let length = 0;
  // 超出上限时保留连接，以便发送 413 响应后再关闭连接。
  for await (const chunk of req.iterator({ destroyOnReturn: false })) {
    length += chunk.length;
    if (length > MAX_BODY_BYTES) throw tooLarge();
    chunks.push(chunk);
  }
  try { return JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(Buffer.concat(chunks))); }
  catch { throw new SettingsError(400, "请求体不是有效的 JSON。"); }
}

function sendJson(res, status, payload) {
  res.writeHead(status, { "Content-Type": "application/json; charset=utf-8" });
  res.end(JSON.stringify(payload));
}

async function handleRequest(req, res, host) {
  for (const [name, value] of Object.entries(SECURITY_HEADERS)) res.setHeader(name, value);
  try {
    if (singleHeader(req, "host") !== host) throw new SettingsError(403, "主机不匹配。");
    if (Object.hasOwn(ASSETS, req.url) && req.method === "GET") {
      const [file, type] = ASSETS[req.url];
      const body = readFileSync(file);
      res.writeHead(200, { "Content-Type": type });
      return res.end(body);
    }
    if (req.url !== "/api/settings") throw new SettingsError(404, "没有这个页面。");
    if (req.method !== "GET" && req.method !== "POST") throw new SettingsError(405, "不支持此请求方法。");
    if (singleHeader(req, "x-media-review") !== "1") throw new SettingsError(403, "缺少设置页请求标记。");
    if (req.method === "POST") {
      if (singleHeader(req, "origin") !== `http://${host}`) throw new SettingsError(403, "来源不匹配。");
      const type = singleHeader(req, "content-type") ?? "";
      if (!/^application\/json(?:\s*;\s*charset\s*=\s*(?:utf-8|"utf-8"))?$/i.test(type)) {
        throw new SettingsError(415, "请求必须使用 application/json。");
      }
    }
    const settings = req.method === "POST" ? saveSettings(await readChanges(req), process.env) : loadSettings();
    sendJson(res, 200, maskedSettings(settings));
  } catch (error) {
    if (res.destroyed) return;
    if (!req.complete) res.setHeader("Connection", "close");
    const expected = error instanceof SettingsError;
    sendJson(res, expected ? error.status : 500, { error: expected ? error.message : "本机设置服务出错。" });
  }
}

function openBrowser(url) {
  const [command, args] = process.platform === "darwin" ? ["/usr/bin/open", [url]]
    : process.platform === "win32" ? [win32.join(process.env.SystemRoot || "C:\\Windows", "System32", "rundll32.exe"), ["url.dll,FileProtocolHandler", url]]
    : ["xdg-open", [url]];
  const warn = () => console.error("无法自动打开浏览器。请手动打开上方地址。");
  const child = spawn(command, args, { stdio: "ignore", windowsHide: true });
  child.once("error", warn);
  child.once("exit", (code) => { if (code !== 0) warn(); });
  child.unref();
}

function main(argv) {
  if (argv.length && (argv.length !== 1 || argv[0] !== "--no-open")) {
    console.error("用法：node scripts/settings.mjs [--no-open]");
    process.exitCode = 2;
    return;
  }
  const server = createServer((req, res) => {
    idle.refresh();
    void handleRequest(req, res, `${LOOPBACK}:${server.address().port}`);
  });
  const idle = setTimeout(() => {
    server.close();
    server.closeAllConnections();
  }, IDLE_MS).unref();
  server.once("close", () => clearTimeout(idle));
  server.once("error", () => {
    console.error("无法启动本机设置服务。");
    process.exitCode = 1;
  });
  server.listen(0, LOOPBACK, () => {
    const url = `http://${LOOPBACK}:${server.address().port}`;
    console.log(url);
    if (!argv.length) openBrowser(url);
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2));
}
