<script setup>
// 设置：数据路径 / AI / 外观 / 数据管理 / 关于与更新。外观改动实时预览，「保存外观」才写盘，直接关闭则还原。
import { computed, reactive, ref, onMounted } from "vue";
import { get, post, upload, openPath } from "../api.js";
import { state, toast, ask, changed } from "../state.js";
import { THEMES, ACCENTS, COMBOS, FONT_NAMES, HEADING_NAMES, applyLook, bgImage, hexToRgb, relLuminance } from "../theme.js";
import Modal from "./Modal.vue";

const emit = defineEmits(["close", "saved"]);
const TABS = [["path", "数据路径", "folder"], ["ai", "AI 设置", "robot"], ["ui", "外观", "palette"], ["data", "数据管理", "database"], ["about", "关于与更新", "info"]];
const PRESETS = {
  deepseek: ["DeepSeek（便宜）", "https://api.deepseek.com", "deepseek-chat"],
  glmflash: ["智谱 GLM-4-Flash（免费）", "https://open.bigmodel.cn/api/paas/v4", "glm-4-flash"],
  glm: ["智谱 GLM-4.7", "https://open.bigmodel.cn/api/paas/v4", "glm-4.7"],
  siliconflow: ["硅基流动 Qwen2.5-7B（注册送额度）", "https://api.siliconflow.cn/v1", "Qwen/Qwen2.5-7B-Instruct"],
  qwen: ["通义千问 qwen-turbo（有免费额度）", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-turbo"],
  openai: ["OpenAI gpt-4o-mini", "https://api.openai.com", "gpt-4o-mini"],
};
const LOOK_KEYS = ["theme", "accent", "font_size", "dark_strength", "font_family", "heading_font", "line_weight",
  "background", "bg_brightness", "bg_opacity", "card_opacity", "bg_fill"];

const tab = ref("path");
const s = computed(() => state.settings || {});
const dataDir = ref(s.value.data_dir || "");
const ai = reactive({ provider: "online", base_url: "", model: "", ...(s.value.ai || {}), api_key: "" });
const aiMsg = ref("");
const ollama = ref(null);
const look = reactive(Object.fromEntries(LOOK_KEYS.map((k) => [k, s.value[k]])));
let lastLight = look.theme !== "dark" ? look.theme : "light-blue";
const stat = ref(null);
const upd = ref(null);
const latest = ref(null);
const updPath = ref("");
const busy = ref(false);

const preview = () => applyLook({ ...s.value, ...look });
const lookDirty = computed(() => LOOK_KEYS.some((k) => String(look[k] ?? "") !== String(s.value[k] ?? "")));

function chipStyle(c) {
  const bg = THEMES[c.theme][0];
  const fg = relLuminance(...hexToRgb(bg)) > 0.5 ? "#20262a" : "#e7ecee";
  return { "--chip-bg": bg, "--chip-ac": c.accent || THEMES[c.theme][1], "--chip-fg": fg };
}
function combo(c) {
  look.theme = c.theme;
  look.accent = c.accent;
  if (c.theme !== "dark") lastLight = c.theme;
  preview();
}
function mode(dark) {
  look.theme = dark ? "dark" : lastLight;
  preview();
}

async function save(patch, msg) {
  busy.value = true;
  try {
    state.settings = (await post("/api/settings", patch)).settings;
    toast(msg);
    emit("saved");
    return true;
  } catch { return false; } finally { busy.value = false; }
}

async function saveDir() {
  if (await save({ data_dir: dataDir.value.trim() }, "数据路径已保存")) changed();
}

function preset(e) {
  const p = PRESETS[e.target.value];
  if (p) [ai.base_url, ai.model] = [p[1], p[2]];
  e.target.value = "";
}
function aiPatch() {
  const patch = { provider: ai.provider, base_url: ai.base_url.trim(), model: ai.model.trim() };
  if (ai.api_key.trim()) patch.api_key = ai.api_key.trim();   // 没填 = 不改原来的 Key
  return { ai: patch };
}
async function saveAI() {
  if (await save(aiPatch(), "AI 配置已保存")) ai.api_key = "";
}
async function clearKey() {
  if (await ask("清除已保存的 API Key？", { okText: "清除", danger: true })) save({ ai: { api_key: "" } }, "API Key 已清除");
}
async function testAI() {
  if (!await save(aiPatch(), "AI 配置已保存")) return;
  ai.api_key = "";
  aiMsg.value = "测试中…";
  try { aiMsg.value = "✓ 连接成功：" + (await post("/api/settings/ai/test", {}, { quiet: true })).reply; } catch (e) { aiMsg.value = "✗ " + e.message; }
}
async function loadOllama() {
  try { ollama.value = await get("/api/settings/ai/ollama-models"); } catch { ollama.value = null; }
}

async function saveLook() {
  await save({ ...look }, "外观已保存");
}
async function uploadBg(e) {
  const f = e.target.files[0];
  e.target.value = "";
  if (!f) return;
  try {
    const r = await upload("/api/settings/background", { file: f });
    look.background = r.background;
    state.settings = { ...s.value, background: r.background };
    preview();
    toast("背景图已上传");
  } catch { /* 已提示 */ }
}
function clearBg() {
  look.background = "";
  preview();
}

async function loadStat() {
  try { stat.value = await get("/api/data/stat"); } catch { /* 已提示 */ }
}
async function exportPack() {
  busy.value = true;
  try {
    const r = await post("/api/data/export", {});
    toast("数据包已导出");
    if (r.path) openPath(r.path);
  } catch { /* 已提示 */ } finally { busy.value = false; }
}
async function importPack(e) {
  const f = e.target.files[0];
  e.target.value = "";
  if (!f || !await ask(`导入数据包「${f.name}」？导入作为一笔操作记账本，可整笔撤回。`, { okText: "导入" })) return;
  busy.value = true;
  try {
    const r = await upload("/api/data/import", { file: f });
    toast(r.message || "导入完成");
    changed();
    loadStat();
  } catch { /* 已提示 */ } finally { busy.value = false; }
}
const CLEAR = {
  records: ["清空账本", "账本归档到 data/backups 后清空，之前的操作不能再撤回。"],
  unclassified: ["清空未分类", "清空未分类表（记一笔账本，可撤回）。"],
  inventory: ["清空库存", "所有库存表、未分类和账本打包备份到 data/backups 后删除；BOM 清单、采购清单、设置保留。"],
  all: ["全部清空", "除设置、背景图、导出和备份外的所有数据打包备份后删除。"],
};
async function clearData(scope) {
  const [title, desc] = CLEAR[scope];
  if (!await ask(`${title}？\n${desc}`, { okText: title, danger: true })) return;
  busy.value = true;
  try {
    toast((await post("/api/data/clear", { scope })).message);
    changed();
    loadStat();
  } catch { /* 已提示 */ } finally { busy.value = false; }
}

async function checkLatest() {
  latest.value = { checking: true };
  try { latest.value = await get("/api/update/latest", null, { quiet: true }); } catch (e) { latest.value = { error: e.message }; }
}
async function applyUpdate() {
  if (!updPath.value.trim() || !await ask("用这个文件更新？程序会退出完成替换。", { okText: "更新" })) return;
  try { toast((await post("/api/update/apply", { path: updPath.value })).message); } catch { /* 已提示 */ }
}

function close() {
  if (lookDirty.value) applyLook(s.value);   // 没保存的外观预览还原
  emit("close");
}

onMounted(async () => {
  loadStat();
  try { upd.value = await get("/api/update", null, { quiet: true }); } catch { /* 忽略 */ }
  if (ai.provider === "ollama") loadOllama();
});
</script>

<template>
  <Modal wide @close="close">
    <div class="settings-head">
      <div><span class="kicker">Preferences</span><h3>设置</h3></div>
      <button class="icon-btn" type="button" aria-label="关闭设置" @click="close"><svg class="ic" aria-hidden="true"><use href="#i-x" /></svg></button>
    </div>
    <div class="settings-body">
      <nav class="settings-rail" aria-label="设置分类">
        <button v-for="[id, label, icon] in TABS" :key="id" type="button" class="tab2" :class="{ active: tab === id }" @click="tab = id">
          <svg class="ic" aria-hidden="true"><use :href="'#i-' + icon" /></svg>{{ label }}
        </button>
      </nav>

      <div class="settings-panes">
        <div v-if="tab === 'path'">
          <div class="input-field">
            <label for="setDataDir">元器件数据保存路径</label>
            <input id="setDataDir" v-model="dataDir" type="text" placeholder="留空 = 使用程序目录下的 data/">
            <div class="file-hint">当前实际使用：{{ s.resolved_data_dir }}</div>
          </div>
          <div class="modal-actions"><button class="btn btn-blue" type="button" :disabled="busy" @click="saveDir">保存路径</button></div>
        </div>

        <div v-else-if="tab === 'ai'">
          <p class="hint">AI 解析 / AI 填入需要大模型接口：在线 API（DeepSeek、智谱等 OpenAI 兼容接口），或本机 Ollama（免费、离线）。</p>
          <div class="input-field">
            <label for="aiProvider">AI 服务</label>
            <select id="aiProvider" v-model="ai.provider" @change="ai.provider === 'ollama' && loadOllama()">
              <option value="online">在线 API（DeepSeek / 智谱 GLM / OpenAI）</option>
              <option value="ollama">本地离线（Ollama）</option>
            </select>
          </div>
          <template v-if="ai.provider === 'online'">
            <div class="input-field">
              <label for="aiPreset">常用模板</label>
              <select id="aiPreset" @change="preset"><option value="">— 选择模板快速填充 —</option><option v-for="(p, k) in PRESETS" :key="k" :value="k">{{ p[0] }}</option></select>
            </div>
            <div class="input-field"><label for="aiUrl">接口地址 (Base URL)</label><input id="aiUrl" v-model="ai.base_url" type="text" placeholder="https://api.deepseek.com"></div>
            <div class="input-field">
              <label for="aiKey">API Key</label>
              <input id="aiKey" v-model="ai.api_key" type="password" autocomplete="off" :placeholder="s.ai?.api_key_set ? '已保存（留空 = 不修改）' : 'sk-…'">
              <div class="file-hint">{{ s.ai?.api_key_set ? "已保存 Key。" : "还没有保存 Key。" }}<button v-if="s.ai?.api_key_set" class="btn btn-mini btn-ghost" type="button" @click="clearKey">清除 Key</button></div>
            </div>
          </template>
          <div v-else class="input-field">
            <label for="ollamaModel">本地模型（Ollama 已安装）</label>
            <div class="dir-row">
              <select id="ollamaModel" v-model="ai.model" style="flex:1">
                <option v-if="!ollama?.models?.length" :value="ai.model">{{ ai.model || "— 未检测到 —" }}</option>
                <option v-for="m in ollama?.models || []" :key="m.name" :value="m.name">{{ m.name }}</option>
              </select>
              <button class="btn btn-ghost" type="button" @click="loadOllama"><svg class="ic" aria-hidden="true"><use href="#i-refresh" /></svg> 刷新</button>
            </div>
            <div class="file-hint">{{ ollama ? (ollama.running ? `检测到 ${ollama.models.length} 个模型` : ollama.error) : "检测中…" }}</div>
          </div>
          <div class="input-field"><label for="aiModel">模型名</label><input id="aiModel" v-model="ai.model" type="text" placeholder="deepseek-chat"></div>
          <div class="modal-actions">
            <button class="btn btn-ghost" type="button" :disabled="busy" @click="testAI"><svg class="ic" aria-hidden="true"><use href="#i-plug" /></svg> 保存并测试</button>
            <button class="btn btn-blue" type="button" :disabled="busy" @click="saveAI">保存 AI 配置</button>
          </div>
          <div class="ai-status">{{ aiMsg }}</div>
        </div>

        <div v-else-if="tab === 'ui'">
          <div class="input-field">
            <label>外观组合（底色系 × 主体色）</label>
            <div class="combo-grid">
              <button v-for="c in COMBOS" :key="c.id" type="button" class="combo-card" :class="{ active: look.theme === c.theme && (look.accent || '') === c.accent }"
                      :title="c.name" @click="combo(c)">
                <i class="combo-chip" :style="chipStyle(c)"></i><span class="combo-name">{{ c.name }}</span>
              </button>
            </div>
          </div>
          <div class="input-field">
            <label>明暗模式</label>
            <div class="mode-seg">
              <button type="button" :class="{ active: look.theme !== 'dark' }" @click="mode(false)">浅色</button>
              <button type="button" :class="{ active: look.theme === 'dark' }" @click="mode(true)">深色</button>
            </div>
          </div>
          <div class="input-field">
            <label>主体色（微调）</label>
            <div class="accent-grid">
              <button v-for="[hex, name] in ACCENTS" :key="name" type="button" class="accent-dot" :class="{ active: (look.accent || '') === hex, 'is-auto': !hex }"
                      :style="hex ? { '--dot': hex } : null" :title="name" @click="look.accent = hex; preview()"><i></i><b>{{ name }}</b></button>
            </div>
            <div class="accent-tail">
              <input type="color" :value="look.accent || '#3fbf7f'" aria-label="自定义主体色" @input="look.accent = $event.target.value; preview()">
              <span class="file-hint">「跟随主题」用当前底色系自带的强调色。</span>
            </div>
          </div>
          <div class="appearance-grid">
            <div class="input-field"><label>界面字号 {{ look.font_size }}%</label><input v-model.number="look.font_size" type="range" min="80" max="130" @input="preview"></div>
            <div class="input-field"><label>背景深色强度 {{ look.dark_strength }}%</label><input v-model.number="look.dark_strength" type="range" min="0" max="100" @input="preview"></div>
            <div class="input-field"><label>界面字体（正文）</label><select v-model="look.font_family" @change="preview"><option v-for="[k, n] in FONT_NAMES" :key="k" :value="k">{{ n }}</option></select></div>
            <div class="input-field"><label>标题字体</label><select v-model="look.heading_font" @change="preview"><option v-for="[k, n] in HEADING_NAMES" :key="k" :value="k">{{ n }}</option></select></div>
            <div class="input-field"><label>线框粗细</label><select v-model.number="look.line_weight" @change="preview"><option :value="1">细 1px</option><option :value="1.5">标准 1.5px</option><option :value="2">粗 2px</option></select></div>
          </div>
          <div class="input-field">
            <label>背景图片（可选）</label>
            <input type="file" accept=".png,.jpg,.jpeg,.webp,.bmp" @change="uploadBg">
          </div>
          <template v-if="look.background">
            <div class="bg-preview"><img :src="bgImage(look.background)" alt="背景图预览"></div>
            <div class="slider-group">
              <div class="slider-row">
                <span class="slider-label">图片填充</span>
                <select v-model="look.bg_fill" @change="preview">
                  <option value="cover">铺满（裁剪超出部分）</option><option value="contain">完整显示（四周留边）</option>
                  <option value="stretch">拉伸填满</option><option value="repeat">平铺重复</option><option value="original">原始尺寸居中</option>
                </select>
              </div>
              <div class="slider-row"><span class="slider-label">图片亮度</span><input v-model.number="look.bg_brightness" type="range" min="30" max="200" @input="preview"><span class="slider-val">{{ look.bg_brightness }}%</span></div>
              <div class="slider-row"><span class="slider-label">图片透明度</span><input v-model.number="look.bg_opacity" type="range" min="0" max="100" @input="preview"><span class="slider-val">{{ look.bg_opacity }}%</span></div>
              <div class="slider-row"><span class="slider-label">卡片透明度</span><input v-model.number="look.card_opacity" type="range" min="0" max="100" @input="preview"><span class="slider-val">{{ look.card_opacity }}%</span></div>
            </div>
          </template>
          <div class="theme-actions">
            <button v-if="look.background" class="btn btn-ghost" type="button" @click="clearBg"><svg class="ic" aria-hidden="true"><use href="#i-trash" /></svg> 去掉背景图</button>
            <button class="btn btn-blue" type="button" :disabled="busy || !lookDirty" @click="saveLook"><svg class="ic" aria-hidden="true"><use href="#i-save" /></svg> 保存外观</button>
          </div>
        </div>

        <div v-else-if="tab === 'data'">
          <p v-if="stat" class="hint">数据目录 {{ stat.data_dir }}：{{ stat.subs }} 张表 · {{ stat.kinds }} 种元件 · 未分类 {{ stat.uncat }} · BOM 清单 {{ stat.bom_lists }} · 账本 {{ stat.ledger }} 条</p>
          <div class="data-clear-group">
            <div class="panel-title">数据包</div>
            <div class="theme-actions">
              <button class="btn btn-blue" type="button" :disabled="busy" @click="exportPack"><svg class="ic" aria-hidden="true"><use href="#i-download" /></svg> 导出数据包</button>
              <label class="btn btn-ghost"><svg class="ic" aria-hidden="true"><use href="#i-upload" /></svg> 导入数据包<input type="file" accept=".zip" hidden @change="importPack"></label>
            </div>
          </div>
          <div class="data-clear-group">
            <div class="panel-title">清空（都会先打包备份到 data/backups）</div>
            <div v-for="(v, k) in CLEAR" :key="k" class="dir-row">
              <button class="btn btn-danger btn-sm" type="button" :disabled="busy" @click="clearData(k)">{{ v[0] }}</button>
              <span class="file-hint">{{ v[1] }}</span>
            </div>
          </div>
        </div>

        <div v-else-if="tab === 'about'">
          <p class="hint">TuangParts {{ upd?.version }} · 本地元器件仓库 · 运行形态：{{ { source: "源码", installed: "安装版", portable: "便携版" }[upd?.mode] || "—" }}</p>
          <div class="theme-actions"><button class="btn btn-ghost" type="button" @click="checkLatest"><svg class="ic" aria-hidden="true"><use href="#i-refresh" /></svg> 检查新版本</button></div>
          <div v-if="latest" class="update-info">
            <template v-if="latest.checking">检查中…</template>
            <template v-else-if="latest.error">检查失败：{{ latest.error }}</template>
            <template v-else>最新版 {{ latest.latest_version || "—" }}{{ latest.has_update ? "，可以更新" : "，已是最新" }}
              <div v-for="a in latest.assets || []" :key="a.url" class="update-path">{{ a.name }}：{{ a.url }}</div>
            </template>
          </div>
          <div v-if="upd && upd.mode !== 'source'" class="input-field">
            <label for="updPath">用下载好的新版文件更新（{{ upd.mode === "installed" ? "Setup 安装包" : "TuangParts.exe" }} 的完整路径）</label>
            <div class="dir-row">
              <input id="updPath" v-model="updPath" type="text" placeholder="D:\Downloads\TuangParts-Setup.exe">
              <button class="btn btn-blue" type="button" @click="applyUpdate">更新</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </Modal>
</template>
