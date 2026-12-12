// 测试只读取临时用户目录中的模拟密钥，不打开浏览器或调用外部 API。
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { request } from "node:http";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { loadSettings } from "./settings.mjs";

const NONE = { source: "none", key: null };
const MASKED_NONE = { source: "none", mask: "" };
const LEGACY = "mock-legacy-1234";
const GEMINI = "mock-gemini-4567";
const OPENAI = "mock-openai-9012";

function temporaryHome(t) {
  const home = mkdtempSync(join(tmpdir(), "media-review-settings-"));
  t.after(() => rmSync(home, { recursive: true, force: true }));
  return home;
}

const settingsPath = (home) => join(home, ".config", "media-review", "settings.json");
function fixture(file, text) {
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, text);
}

async function startSettings(t, env, nodeOptions = []) {
  const cwd = fileURLToPath(new URL("../", import.meta.url));
  const child = spawn(process.execPath, [...nodeOptions, "scripts/settings.mjs", "--no-open"], { cwd, env });
  let stderr = "";
  child.stderr.setEncoding("utf8").on("data", (chunk) => { stderr += chunk; });
  const closed = new Promise((resolve) => child.once("close", resolve));
  const stop = () => { child.kill(); return closed; };
  const lines = createInterface({ input: child.stdout });
  const stdout = [];
  lines.on("line", (line) => stdout.push(line));
  t.after(async () => {
    await stop();
    assert.equal(stderr, "");
    assert.equal(stdout.length, 1);
  });
  const [origin] = await Promise.race([
    once(lines, "line"),
    closed.then(() => { throw new Error(`配置服务没有打印地址：${stderr}`); }),
  ]);
  assert.match(origin, /^http:\/\/127\.0\.0\.1:[1-9]\d*$/);
  return { origin, stop, closed };
}

function http(origin, path, { method = "GET", headers = {}, body } = {}) {
  return new Promise((resolve, reject) => {
    const req = request(`${origin}${path}`, { method, headers }, (res) => {
      res.setEncoding("utf8");
      let text = "";
      res.on("data", (chunk) => { text += chunk; });
      res.on("error", reject);
      res.on("end", () => resolve({ status: res.statusCode, headers: res.headers, text }));
    });
    req.on("error", reject);
    req.end(body);
  });
}

const MARKER = { "X-Media-Review": "1" };
const get = (origin) => http(origin, "/api/settings", { headers: MARKER });
const postHeaders = (origin) => ({ ...MARKER, Origin: origin, "Content-Type": "application/json" });
const post = (origin, changes) => http(origin, "/api/settings", {
  method: "POST", headers: postHeaders(origin), body: JSON.stringify(changes),
});

function securityHeaders(response) {
  assert.equal(response.headers["cache-control"], "no-store");
  assert.equal(response.headers["x-frame-options"], "DENY");
  assert.equal(response.headers["x-content-type-options"], "nosniff");
  assert.equal(response.headers["cross-origin-resource-policy"], "same-origin");
  assert.match(response.headers["content-security-policy"], /default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; .*frame-ancestors 'none'/);
  assert.ok(!Object.keys(response.headers).some((name) => name.startsWith("access-control-")));
}

function json(response, status = 200) {
  assert.equal(response.status, status, response.text);
  assert.match(response.headers["content-type"], /^application\/json\b/);
  securityHeaders(response);
  return JSON.parse(response.text);
}

function assertError(response, status, ...secrets) {
  const data = json(response, status);
  assert.deepEqual(Object.keys(data), ["error"]);
  assert.match(data.error, /[\u3400-\u9fff]/);
  for (const secret of secrets) assert.ok(!response.text.includes(secret));
}

test("loadSettings：空 HOME、USERPROFILE、旧密钥文件与来源优先级", (t) => {
  const home = temporaryHome(t);
  const legacy = join(home, ".config", "gemini", "api-key.env");
  fixture(legacy, `# 保留旧格式\n  export GEMINI_API_KEY='${LEGACY}'\r\n`);
  assert.deepEqual(loadSettings({ HOME: "" }), {
    provider: "gemini", geminiModel: "gemini-4-carbon", keys: { gemini: NONE, openai: NONE },
  });
  assert.deepEqual(loadSettings({ USERPROFILE: home }).keys.gemini, { source: "legacy", key: LEGACY });
  const custom = join(home, "custom.env");
  fixture(custom, 'GEMINI_API_KEY="mock-custom"\n');
  assert.deepEqual(loadSettings({ HOME: "", GEMINI_API_KEY_FILE: custom }).keys.gemini, { source: "legacy", key: "mock-custom" });
  assert.deepEqual(loadSettings({ HOME: home, GEMINI_API_KEY_FILE: join(home, "missing.env") }).keys.gemini, NONE);

  fixture(settingsPath(home), JSON.stringify({ provider: "openai", keys: { gemini: GEMINI, openai: OPENAI } }));
  assert.deepEqual(loadSettings({ HOME: home, GEMINI_API_KEY_FILE: custom }), {
    provider: "openai", geminiModel: "gemini-4-carbon",
    keys: { gemini: { source: "saved", key: GEMINI }, openai: { source: "saved", key: OPENAI } },
  });
  assert.deepEqual(loadSettings({ HOME: home, GEMINI_API_KEY: "mock-G", OPENAI_API_KEY: "mock-O", GEMINI_VIDEO_MODEL: "mock-model" }), {
    provider: "openai", geminiModel: "mock-model",
    keys: { gemini: { source: "env", key: "mock-G" }, openai: { source: "env", key: "mock-O" } },
  });
});

test("设置 API：Neon 和 Carbon 共用密钥，切换 Astra 后保留 Gemini 选择", async t => {
  const home = temporaryHome(t);
  const { origin, stop } = await startSettings(t, { HOME: home });
  const neon = { provider: "gemini", geminiModel: "gemini-4-neon", keys: { gemini: GEMINI } };
  assert.equal(json(await post(origin, neon)).geminiModel, neon.geminiModel);
  await post(origin, { provider: "openai", keys: {} });
  assert.equal(loadSettings({ HOME: home }).geminiModel, neon.geminiModel);
  const restored = json(await post(origin, { provider: "gemini", keys: {} }));
  assert.equal(restored.geminiModel, neon.geminiModel);
  assert.equal(restored.keys.gemini.mask, "••••4567");
  assertError(await post(origin, { ...neon, geminiModel: "invalid" }), 400);
  assert.equal(loadSettings({ HOME: home }).geminiModel, neon.geminiModel);
  await stop();
  const locked = await startSettings(t, { HOME: home, GEMINI_VIDEO_MODEL: "gemini-4-carbon" });
  assert.equal(json(await get(locked.origin)).geminiModel, "gemini-4-carbon");
  assertError(await post(locked.origin, neon), 409);
  assert.equal(loadSettings({ HOME: home }).geminiModel, neon.geminiModel);
});

test("设置 API：保存、替换、保留、移除、掩码与文件权限", { timeout: 10_000 }, async (t) => {
  const home = temporaryHome(t);
  const file = settingsPath(home);
  fixture(join(home, ".config", "gemini", "api-key.env"), `GEMINI_API_KEY=${LEGACY}\n`);
  const { origin, stop } = await startSettings(t, { HOME: home });
  assert.deepEqual(json(await get(origin)), {
    provider: "gemini", geminiModel: "gemini-4-carbon", geminiModelFromEnv: false,
    keys: { gemini: { source: "legacy", mask: "••••1234" }, openai: MASKED_NONE },
  });
  const saved = { provider: "openai", keys: { gemini: GEMINI, openai: OPENAI } };
  assert.deepEqual(json(await post(origin, saved)), {
    provider: "openai", geminiModel: "gemini-4-carbon", geminiModelFromEnv: false,
    keys: { gemini: { source: "saved", mask: "••••4567" }, openai: { source: "saved", mask: "••••9012" } },
  });
  assert.deepEqual(JSON.parse(readFileSync(file, "utf8")), saved);
  const firstFile = statSync(file);
  if (process.platform !== "win32") {
    assert.equal(firstFile.mode & 0o777, 0o600);
    assert.equal(statSync(dirname(file)).mode & 0o777, 0o700);
  }
  const replacement = '\\"'.repeat(2048);
  const update = json(await post(origin, { provider: "gemini", keys: { openai: replacement } }));
  assert.equal(update.keys.gemini.mask, "••••4567");
  assert.equal(update.keys.openai.mask, `••••${replacement.slice(-4)}`);
  assert.deepEqual(JSON.parse(readFileSync(file, "utf8")), { provider: "gemini", keys: { gemini: GEMINI, openai: replacement } });
  if (process.platform !== "win32") {
    const updatedFile = statSync(file);
    assert.equal(updatedFile.mode & 0o777, 0o600);
    assert.notEqual(updatedFile.ino, firstFile.ino);
  }
  assert.deepEqual(readdirSync(dirname(file)), ["settings.json"]);
  await stop();

  const restarted = await startSettings(t, { HOME: home, OPENAI_API_KEY: "short", GEMINI_VIDEO_MODEL: "mock-model" });
  assert.deepEqual(json(await get(restarted.origin)), {
    provider: "gemini", geminiModel: "mock-model", geminiModelFromEnv: true,
    keys: { gemini: { source: "saved", mask: "••••4567" }, openai: { source: "env", mask: "••••" } },
  });
  for (const key of [null, "mock-replacement"]) {
    assertError(await post(restarted.origin, { provider: "openai", keys: { gemini: null, openai: key } }), 409, replacement, "short");
    assert.deepEqual(JSON.parse(readFileSync(file, "utf8")), { provider: "gemini", keys: { gemini: GEMINI, openai: replacement } });
  }
  const removed = json(await post(restarted.origin, { provider: "openai", keys: { gemini: null } }));
  assert.equal(removed.provider, "openai");
  assert.deepEqual(removed.keys.gemini, { source: "legacy", mask: "••••1234" });
  assert.equal(loadSettings({ HOME: home }).keys.openai.key, replacement);
  await restarted.stop();

  const unlocked = await startSettings(t, { HOME: home });
  assert.deepEqual(json(await post(unlocked.origin, { provider: "openai", keys: { openai: null } })).keys.openai, MASKED_NONE);
  assert.deepEqual(JSON.parse(readFileSync(file, "utf8")), { provider: "openai", keys: {} });
});

test("设置 API：无效请求不落盘，坏文件不覆盖，不返回密钥", { timeout: 10_000 }, async (t) => {
  const home = temporaryHome(t);
  const file = settingsPath(home);
  const { origin } = await startSettings(t, { HOME: home });
  for (const key of ["", "has space", "line\n", "不安全", "\u007f", "a".repeat(4097), 123]) {
    assertError(await post(origin, { provider: "gemini", keys: { gemini: key } }), 400);
  }
  for (const changes of [null, { provider: "wrong", keys: {} }, { provider: "gemini" }, { provider: "gemini", keys: [] }, JSON.parse('{"provider":"gemini","keys":{"__proto__":"mock-secret"}}')]) {
    assertError(await post(origin, changes), 400, "mock-secret");
  }
  const badJSON = '{"keys":{"gemini":"mock-broken-key"}';
  assertError(await http(origin, "/api/settings", { method: "POST", headers: postHeaders(origin), body: badJSON }), 400, "mock-broken-key");
  const badUtf8 = Buffer.from([0x22, 0xc0, 0xaf, 0x22]);
  const invalidEncoding = await http(origin, "/api/settings", { method: "POST", headers: postHeaders(origin), body: badUtf8 });
  assertError(invalidEncoding, 400);
  assert.match(JSON.parse(invalidEncoding.text).error, /不是有效的 JSON/);
  assert.throws(() => statSync(file), { code: "ENOENT" });
  for (const badFile of [badJSON, '{"provider":"mock-broken-key"}', '{"keys":{"gemini":"mock-broken-key "}}']) {
    fixture(file, badFile);
    assert.throws(() => loadSettings({ HOME: home }), (error) => {
      assert.match(error.message, /无法读取本机配置/);
      assert.ok(!error.message.includes("mock-broken-key"));
      assert.ok(!error.message.includes(home));
      return true;
    });
    assertError(await get(origin), 500, "mock-broken-key", home);
    assertError(await post(origin, { provider: "gemini", keys: { gemini: GEMINI } }), 500, GEMINI, home);
    assert.equal(readFileSync(file, "utf8"), badFile);
  }
  rmSync(file);
  mkdirSync(file);
  assertError(await post(origin, { provider: "gemini", keys: {} }), 500, home);
  assert.ok(statSync(file).isDirectory());
});

test("设置服务：回环地址、静态资源、严格 Host 和同源 POST", { timeout: 10_000 }, async (t) => {
  const home = temporaryHome(t);
  const { origin } = await startSettings(t, { HOME: home });
  const host = new URL(origin).host;
  for (const [url, name, type] of [["/", "settings.html", /^text\/html\b/], ["/settings.js", "settings.js", /^text\/javascript\b/]]) {
    const response = await http(origin, url);
    assert.equal(response.status, 200);
    assert.match(response.headers["content-type"], type);
    assert.equal(response.text, readFileSync(new URL(`../assets/${name}`, import.meta.url), "utf8"));
    securityHeaders(response);
  }
  assertError(await http(origin, "/", { headers: { Host: "localhost" } }), 403);
  assertError(await http(origin, "/scripts/review-media.mjs"), 404);
  assertError(await http(origin, "/settings.js?other"), 404);
  assertError(await http(origin, "/api/settings"), 403);
  assertError(await http(origin, "/api/settings", { headers: { ...MARKER, Host: "local.invalid" } }), 403);
  assertError(await http(origin, "/api/settings", { headers: ["Host", host, "Host", "local.invalid", "X-Media-Review", "1"] }), 403);
  assertError(await http(origin, "/api/settings", { method: "OPTIONS", headers: { Origin: "https://local.invalid", "Access-Control-Request-Method": "POST" } }), 405);

  const body = JSON.stringify({ provider: "openai", keys: { gemini: GEMINI } });
  const submit = (headers, data = body) => http(origin, "/api/settings", { method: "POST", headers, body: data });
  const headers = postHeaders(origin);
  for (const Origin of [undefined, "null", "https://local.invalid", `https://${host}`, `${origin}/`, "http://127.0.0.1"]) {
    const input = { ...headers, Origin };
    if (Origin === undefined) delete input.Origin;
    assertError(await submit(input), 403, GEMINI);
  }
  assertError(await submit(["Host", host, "X-Media-Review", "1", "Origin", origin, "Origin", "https://local.invalid", "Content-Type", "application/json"]), 403, GEMINI);
  assertError(await submit({ Origin: origin, "Content-Type": "application/json" }), 403, GEMINI);
  assertError(await submit({ ...headers, "Content-Type": "text/plain" }), 415, GEMINI);
  const large = "x".repeat(21 * 1024);
  assertError(await submit({ ...headers, "Content-Length": large.length }, large), 413);
  assertError(await submit({ ...headers, "Transfer-Encoding": "chunked" }, large), 413);
  assert.throws(() => statSync(settingsPath(home)), { code: "ENOENT" });
  assert.equal(json(await submit({ ...headers, "Content-Type": "application/json; charset=UTF-8" })).provider, "openai");
});

test("设置服务：空闲 30 分钟后关闭", { timeout: 10_000 }, async (t) => {
  const shortenIdleTimer = `
    const set = globalThis.setTimeout;
    globalThis.setTimeout = (callback, ms, ...args) => set(callback, ms === 30 * 60_000 ? 100 : ms, ...args);
  `;
  const { closed } = await startSettings(t, { HOME: "" }, ["--import", `data:text/javascript,${encodeURIComponent(shortenIdleTimer)}`]);
  assert.equal(await closed, 0);
});
