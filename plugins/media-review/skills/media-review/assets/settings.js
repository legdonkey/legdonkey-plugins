const form = document.querySelector('form');
const fields = form.querySelector('fieldset');
const save = document.querySelector('#save');
const statusLine = document.querySelector('#status');
const entries = {};
let saved;
const modes = document.querySelectorAll('[data-mode]');
function theme(mode) {
  document.documentElement.dataset.theme = mode;
  for (const button of modes) button.setAttribute('aria-pressed', String(button.dataset.mode === mode));
}
theme(localStorage.getItem('appearance') || 'system');
for (const button of modes) button.onclick = () => {
  theme(button.dataset.mode);
  localStorage.setItem('appearance', button.dataset.mode);
};

function report(message, error = false) {
  statusLine.textContent = message;
  statusLine.dataset.error = String(error);
}

function selectedProvider() {
  return form.elements.model.value === 'gpt-6.3-astra' ? 'openai' : 'gemini';
}

function update() {
  const provider = selectedProvider();
  document.querySelector('#special-route').textContent = provider === 'openai' ? '确认后用 Google' : 'Google';
  document.querySelector('#route').textContent = provider === 'openai' ? 'OpenAI' : 'Google';
  const dirty = form.elements.model.value !== saved.selection || Object.values(entries).some(({input, removing}) => input.value || removing);
  save.disabled = !dirty;
  report(dirty ? '有未保存的更改' : '');
}

function showKey(id) {
  const {input, note, remove, removing} = entries[id];
  const {source, mask} = saved.keys[id];
  const label = {env: '环境变量', saved: '本机设置', legacy: '原 Gemini 配置文件'}[source];
  input.disabled = source === 'env' || removing;
  input.placeholder = removing ? '保存后移除' : source === 'env' ? '由环境变量管理' : label ? '粘贴新密钥以替换' : '粘贴 API Key';
  note.classList.toggle('configured', Boolean(label) && !removing);
  note.textContent = removing ? '将移除本机保存的密钥' : label ? `${label} · ${mask}` : '未配置';
  remove.hidden = source !== 'saved';
  remove.textContent = removing ? '撤销移除' : '移除';
}

for (const [id, name, url] of [
  ['gemini', 'Google Gemini', 'https://aistudio.google.com/apikey'],
  ['openai', 'OpenAI', 'https://platform.openai.com/api-keys'],
]) {
  const row = document.querySelector('#entry').content.firstElementChild.cloneNode(true);
  const input = row.querySelector('input');
  const label = row.querySelector('label');
  const note = row.querySelector('.note');
  const remove = row.querySelector('button');
  const link = row.querySelector('a');
  input.id = label.htmlFor = id;
  note.id = `${id}-info`;
  input.setAttribute('aria-describedby', note.id);
  label.textContent = `${name} API Key`;
  link.href = url;
  link.setAttribute('aria-label', `获取 ${name} API Key`);
  entries[id] = {input, note, remove};
  remove.onclick = () => {
    entries[id].removing = !entries[id].removing;
    showKey(id);
    update();
  };
  document.querySelector('#keys').append(row);
}

async function settings(changes) {
  const response = await fetch('/api/settings', {
    method: changes ? 'POST' : 'GET',
    headers: {'X-Media-Review': '1', 'Content-Type': 'application/json'},
    body: JSON.stringify(changes),
  });
  const data = await response.json();
  if (!response.ok) return report(data.error || '配置服务出错，请重新打开设置页。', true);
  saved = data;
  document.querySelector('#carbon').hidden = document.querySelector('#neon').hidden = saved.geminiModelFromEnv;
  document.querySelector('#envModel').hidden = !saved.geminiModelFromEnv;
  document.querySelector('#envModel code').textContent = saved.geminiModel;
  const googleChoice = saved.geminiModelFromEnv ? 'env' : saved.geminiModel;
  saved.selection = saved.provider === 'openai' ? 'gpt-6.3-astra' : googleChoice;
  form.elements.model.value = saved.selection;
  for (const [id, entry] of Object.entries(entries)) {
    entry.input.value = '';
    entry.removing = false;
    showKey(id);
  }
  fields.disabled = false;
  update();
  if (changes) report('已保存，下次审查生效');
}
form.oninput = update;
form.onsubmit = async event => {
  event.preventDefault();
  if (save.disabled) return;
  const keys = {};
  for (const [id, {input, removing}] of Object.entries(entries)) {
    if (removing) keys[id] = null;
    else if (input.value) keys[id] = input.value.trim();
  }
  const provider = selectedProvider();
  const changes = {provider, keys};
  if (provider === 'gemini' && !saved.geminiModelFromEnv) changes.geminiModel = form.elements.model.value;
  save.disabled = fields.disabled = true;
  report('正在保存…');
  try {
    await settings(changes);
  } catch {
    report('无法连接本机服务，请重新打开设置页。', true);
  } finally {
    if (fields.disabled) save.disabled = fields.disabled = false;
  }
};
window.onbeforeunload = event => {
  if (!save.disabled) event.preventDefault();
};
settings().catch(() => report('读取失败，请重新打开设置页。', true));
