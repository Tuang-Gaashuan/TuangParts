<script setup>
// 设置：数据路径 / AI / 外观 / 数据管理 / 关于与更新。外观改动实时预览，「保存外观」才写盘，直接关闭则还原。
import { computed, reactive, ref, onMounted } from "vue";
import { get, post, upload, openPath } from "../api.js";
import { state, toast, ask, changed,setProfile } from "../state.js";
import { THEMES, ACCENTS, COMBOS, FONT_NAMES, HEADING_NAMES, applyLook, bgImage, hexToRgb, relLuminance } from "../theme.js";
import {flushCart} from "../flows.js";
import Modal from "./Modal.vue";
import WarehouseSource from "./WarehouseSource.vue";

const emit = defineEmits(["close", "saved"]);
const TABS = [["path", "数据路径", "folder"], ["ai", "AI 设置", "robot"], ["ui", "外观", "palette"], ["data", "数据管理", "database"], ["about", "关于与更新", "info"]];
const PRESETS = {
  deepseek: ["DeepSeek", "https://api.deepseek.com", "deepseek-chat"],
  glmflash: ["智谱 GLM-4-Flash", "https://open.bigmodel.cn/api/paas/v4", "glm-4-flash"],
  glm: ["智谱 GLM-4.7", "https://open.bigmodel.cn/api/paas/v4", "glm-4.7"],
  siliconflow: ["硅基流动 Qwen2.5-7B", "https://api.siliconflow.cn/v1", "Qwen/Qwen2.5-7B-Instruct"],
  qwen: ["通义千问 qwen-turbo", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-turbo"],
  openai: ["OpenAI gpt-4o-mini", "https://api.openai.com", "gpt-4o-mini"],
};
const LOOK_KEYS = ["theme", "accent", "font_size", "dark_strength", "font_family", "heading_font", "line_weight",
  "background", "bg_brightness", "bg_opacity", "card_opacity", "bg_fill"];

const tab = ref(state.settingsTab||"path");
state.settingsTab="path";
const s = computed(() => state.settings || {});
const report=ref(null);
const showLocal=ref(false), copyError=ref("");
const hasData=computed(()=>stat.value&&(stat.value.kinds||stat.value.uncat||stat.value.bom_lists||stat.value.has_activity));
const targetName=computed(()=>{
  const u=state.user;
  if(!u)return "游客仓库";
  const type=u.primary?"站主原仓库":u.remote?"个人仓库":"仅本机";
  return [type,"@"+u.handle,u.server,u.offline?"离线访问":""].filter(Boolean).join(" · ");
});
const point=ref(""), restore=ref(null);
const columns={rows:"库存行",unclassified:"未分类",boms:"BOM",holds:"预留项目",cart:"采购行",receipts:"实收行",ledger:"账本"};
async function savePoint(){
 if(!await flushCart())return;
 busy.value=true;
 try{
  const res=await post("/api/data/point",{});
  await loadStat();point.value=res.name;restore.value=null;
  toast("已创建并校验本机还原点");
 }catch{}finally{busy.value=false}
}
async function checkPoint(){
 if(!point.value||!await flushCart())return;
 busy.value=true;restore.value=null;
 try{restore.value=await post("/api/data/restore",{name:point.value})}
 catch{}finally{busy.value=false}
}
async function restorePoint(){
 if(!restore.value||!await flushCart())return;
 if(!await ask("确认用选定还原点替换当前仓库的业务文件？还原前会再保存一份。请核对实物和工作台收货进度，已有好友授权会按还原后的库存更新。",{okText:"确认还原",danger:true}))return;
 busy.value=true;
 try{
  const r=await post("/api/data/restore",{name:point.value,digest:restore.value.digest});
  if(r.restored){setProfile({session:state.session,user:state.user});toast("仓库已还原。操作前的文件保留在还原点中")}
 }catch{restore.value=null;loadStat()}finally{busy.value=false}
}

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
  if(!await flushCart())return;
  if(!await ask("保存后会切换当前仓库并清空未提交的表单。只改变今后读取的目录，原有文件保留在原处。"))return;
  if (await save({ data_dir: dataDir.value.trim() }, "数据路径已保存")) {setProfile();toast("数据目录已保存，已重新载入")};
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
  try { stat.value = await get("/api/data/stat"); if(!point.value)point.value=stat.value.points?.[0]?.name||""; } catch { /* 已提示 */ }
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
  showLocal.value=false;copyError.value="";
  const f = e.target.files[0];
  e.target.value = "";
  if(!f)return;
  busy.value=true;report.value=null;
  try{
    const r=await upload("/api/data/import",{file:f},{preview:"1"});
    report.value={...r,f};
  }catch{}finally{busy.value=false}
}
async function copyPreview(login){
  if(busy.value)return;
  const kind=login?"local-account":"guest";
  busy.value=true;report.value=null;copyError.value="";showLocal.value=!!login;
  try{
    const r=await post("/api/data/"+kind,{...login,preview:true},{quiet:true});
    const name=login?"仅本机 · @"+r.source.handle:"本机游客仓库";
    report.value={...r,f:{name},kind};
    showLocal.value=false;
  }catch(e){copyError.value=e.message;await loadStat();if(hasData.value)showLocal.value=false}finally{busy.value=false}
}
async function confirmPack(){
  if(busy.value||!report.value)return;
  const {f,digest,changes,kind}=report.value;
  const prompt=kind?"从「"+f.name+"」复制库存、未分类和 BOM 到「"+targetName.value+"」？原仓保留，两边独立变化，请只选一份作为日常仓库。":"导入「"+f.name+"」？同库位、同身份的 "+changes.length+" 行会按包内快照覆盖。包外物料会保留。";
  if(!await ask(prompt,{okText:kind?"确认复制":"确认导入"}))return;
  busy.value=true;
  try{
    const r=kind?await post("/api/data/"+kind,{digest},{quiet:true}):await upload("/api/data/import",{file:f},{digest});
    report.value=null;toast(r.message||"已导入");changed();loadStat();
  }catch(e){
    if(kind){report.value=null;copyError.value=e.message;loadStat()}
  }finally{busy.value=false}
}
const CLEAR = {
  records: ["清空账本", "账本归档到 data/backups 后清空，之前的操作不能再撤回。"],
  unclassified: ["清空未分类", "清空未分类表（记一笔账本，可撤回）。"],
  inventory: ["清空库存", "删除前备份库存表、未分类和账本。保留项目、采购、收货记录和设置。"],
  all: ["全部清空", "备份并清空当前仓库的库存、账本、项目、待补领、采购和收货记录。保留账号、设置、背景、备份与无关文件。"],
};
async function clearData(scope) {
  if(!await flushCart())return;
  const [title, desc] = CLEAR[scope];
  if (!await ask(`${title}？\n${desc}`, { okText: title, danger: true })) return;
  busy.value = true;
  try {
    const out=await post("/api/data/clear", { scope });
    if(["inventory","all"].includes(scope)){
      setProfile({session:state.session,user:state.user});toast(out.message);return;
    }
    toast(out.message);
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
      <div><span class="kicker">工作台</span><h3>设置</h3></div>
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
            <p v-if="state.user" class="notice">{{state.user.primary?"正在使用本机原仓库。更改数据目录会断开与此仓库的配对，请保留当前目录。":"当前账号仓库独立保存在本机。要变更根目录，请先退出账号。"}}</p>
            <label for="setDataDir">仓库根目录</label>
            <input id="setDataDir" :disabled="!!state.user" v-model="dataDir" type="text" placeholder="留空 = 使用程序目录下的 data/">
            <div class="file-hint">当前实际使用：{{ s.resolved_data_dir }}</div>
          </div>
          <div class="modal-actions"><button class="btn btn-blue" type="button" :disabled="busy||!!state.user" @click="saveDir">保存路径</button></div>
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
          <b class="copy-address">当前仓库 · {{targetName}}</b>
          <p v-if="stat" class="hint">{{ stat.subs }} 张表 · {{ stat.kinds }} 条库存 · 未分类 {{ stat.uncat }} · BOM 清单 {{ stat.bom_lists }} · 账本 {{ stat.ledger }} 条</p>
          <div class="data-clear-group">
            <div class="panel-title">库存与 BOM 数据包</div>
            <p class="hint">用于在 4.x、5.x 或不同本机仓库之间迁移。仅包含库存、未分类和 BOM，不含账号、共享记录、预留、收货及账本。完整备份需退出程序后另存整个数据目录。</p>
            <p v-if="state.user&&!state.user.primary&&hasData" class="hint">当前仓库已有数据。请先在原仓库导出数据包，回到这里导入并核对覆盖明细。</p>
            <div v-else-if="state.user&&!state.user.primary&&!report&&!showLocal" class="theme-actions">
              <button class="btn" :disabled="busy" @click="copyPreview()">从游客仓库复制</button>
              <button v-if="state.user.remote&&!state.user.offline" class="btn" :disabled="busy" @click="showLocal=true;report=null;copyError=''">从旧本机账号复制</button>
            </div>
            <WarehouseSource v-if="showLocal&&!hasData" :busy="busy" @preview="copyPreview" @cancel="showLocal=false;copyError=''"/>
            <p v-if="copyError" role="alert" class="bad">{{copyError}}</p>
            <div v-if="!showLocal&&!report" class="theme-actions">
              <button class="btn btn-blue" type="button" :disabled="busy" @click="exportPack"><svg class="ic" aria-hidden="true"><use href="#i-download" /></svg> 导出数据包</button>
              <label class="btn btn-ghost"><svg class="ic" aria-hidden="true"><use href="#i-upload" /></svg> 导入数据包<input type="file" :disabled="busy" accept=".zip" hidden @change="importPack"></label>
            </div>
            <div v-if="report" class="sheet">
              <b>导入预览 · {{report.f.name}}</b>
              <template v-if="report.kind">
                <p class="copy-address">复制到 {{targetName}}</p>
                <table class="copy-counts">
                  <thead><tr><th>仓库</th><th>库存行</th><th>未分类</th><th>BOM</th></tr></thead>
                  <tbody>
                    <tr><th>原仓库</th><td>{{report.source.kinds}}</td><td>{{report.source.uncat}}</td><td>{{report.source.bom_lists}}</td></tr>
                    <tr><th>当前仓库</th><td>{{report.target.kinds}}</td><td>{{report.target.uncat}}</td><td>{{report.target.bom_lists}}</td></tr>
                  </tbody>
                </table>
                <p>覆盖 {{report.changes.length}} 行。原仓库保留，后续互不联动。预览在 5 分钟内有效。</p>
                <p class="hint">不会复制账号、好友与共享记录、常备料阈值、项目预留与待补领、采购与收货、账本。复制后按当前账号的授权同步库存。</p>
                <p v-if="report.source.holds||report.source.shares" class="warn">原仓有 {{report.source.holds}} 个预留项目、{{report.source.shares}} 条共享箱记录。请重新核对预留，共享箱物料仍在原仓取回，避免重复领用。</p>
              </template>
              <p v-else>库存 {{report.items}} 行，覆盖变化 {{report.changes.length}} 行，新增 BOM {{report.bom_lists}} 份，同 ID 跳过 {{report.bom_lists_skipped}} 份。</p>
              <details v-if="report.changes.length" open><summary>覆盖明细</summary><div class="preview-list"><p v-for="(c,i) in report.changes" :key="i">{{c.sub}} · {{c.name}} · {{c.location||"无库位"}} · {{c.before}} → {{c.after}}</p></div></details>
              <details v-if="report.skipped.length"><summary>跳过的文件（{{report.skipped.length}}）</summary><div class="preview-list"><p v-for="s in report.skipped" :key="s">{{s}}</p></div></details>
              <div class="modal-actions"><button class="btn" :disabled="busy" @click="report=null">取消</button><button class="btn btn-blue" :disabled="busy" @click="confirmPack">{{report.kind?"复制到当前仓库":"导入当前仓库"}}</button></div>
            </div>
          </div>
          <div class="data-clear-group">
            <div class="panel-title">本机还原点</div>
            <p class="hint">保存当前仓库的库存、项目、预留、采购、收货与账本。账号、离线副本、好友服务和外部采购项目不随之回滚。请先同步共享记录，并取回共享箱中的剩余物料。</p>
            <div class="actions">
              <button class="btn" type="button" :disabled="busy" @click="savePoint">创建还原点</button>
              <template v-if="stat?.points?.length">
               <select v-model="point" class="grow" aria-label="选择还原点" @change="restore=null">
                <option v-for="o of stat.points" :key="o.name" :value="o.name">{{o.time}} · {{o.kind}} · {{Math.ceil(o.size/1024)}} KB</option>
               </select>
               <button class="btn" type="button" :disabled="busy" @click="checkPoint">预览还原</button>
              </template>
            </div>
            <div class="sheet" v-if="restore">
             <b>本次还原 · 当前 → 还原后</b>
             <div class="restore-stats"><span v-for="(title,k) in columns" :key="k">{{title}} <b>{{restore.before[k]}} → {{restore.after[k]}}</b></span></div>
             <p class="hint">还原会替换本仓库的受管文件，保留无关文件并关闭未保存的表单。实收进度与实物可能有差异，操作后请核对。</p>
             <div class="modal-actions"><button class="btn" @click="restore=null">取消</button><button class="btn btn-danger" :disabled="busy" @click="restorePoint">还原当前仓库</button></div>
            </div>
          </div>
          <div class="data-clear-group">
            <div class="panel-title">清理当前仓库</div>
            <div v-for="(v, k) in CLEAR" :key="k" class="dir-row">
              <button class="btn btn-danger btn-sm" type="button" :disabled="busy" @click="clearData(k)">{{ v[0] }}</button>
              <span class="file-hint">{{ v[1] }}</span>
            </div>
          </div>
        </div>

        <div v-else-if="tab === 'about'">
          <p class="hint">TuangParts {{ upd?.version }} · 本地改造版 · 运行形态 {{ { source: "源码", installed: "安装版", portable: "便携版" }[upd?.mode] || "—" }}</p>
          <div class="theme-actions"><button class="btn btn-ghost" type="button" @click="checkLatest"><svg class="ic" aria-hidden="true"><use href="#i-refresh" /></svg> 查看原版发布信息</button></div>
          <div v-if="latest" class="update-info">
            <template v-if="latest.checking">检查中…</template>
            <template v-else-if="latest.error">检查失败：{{ latest.error }}</template>
            <template v-else>原版发布版本 {{ latest.latest_version || "—" }} · 此分支含独立改动，请保留数据并单独安装原版。
              <div v-for="a in latest.assets || []" :key="a.url" class="update-path">{{ a.name }}：{{ a.url }}</div>
            </template>
          </div>
          <p v-if="upd?.folder_build" class="notice">这是 5.2 协作版。升级时请保留安装目录、数据路径和站主配对，使用配套安装包。</p>
          <div v-else-if="upd && upd.mode !== 'source'" class="input-field">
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
<style scoped>
.copy-address { overflow-wrap: anywhere; }
.copy-counts { width: 100%; border-collapse: collapse; font-size: var(--fs-sm); }
.copy-counts th, .copy-counts td { padding: 6px 3px; text-align: right; border-bottom: var(--separator); }
.copy-counts th:first-child { text-align: left; }
@media(max-width:640px) {
  .settings-rail { flex-shrink: 0; }
}
</style>
