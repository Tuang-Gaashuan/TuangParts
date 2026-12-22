<script setup>
import { computed, reactive, ref, onMounted, watch } from "vue";
import { DESKTOP, get, post, upload, openPath } from "../api.js";
import { state, toast, ask, changed, setProfile } from "../state.js";
import { updateState } from "../appUpdater.js";
import { flushCart } from "../flows.js";
import Modal from "./Modal.vue";
import WarehouseSource from "./WarehouseSource.vue";
import SettingsAppearance from "./SettingsAppearance.vue";
import SettingsAi from "./SettingsAi.vue";
import StudioSettings from "./StudioSettings.vue";
import UpdateSettings from "./UpdateSettings.vue";
import "../styles/preferences.css";

const emit = defineEmits(["close", "saved"]);
const TABS = [
  ["path", "数据路径", "folder"], ["data", "数据管理", "database"], ["ui", "外观", "palette"],
  ["ai", "AI 设置", "robot"], ["studio", "PartsStudio", "cpu"], ["about", "关于与更新", "info"],
];
const tab = ref(TABS.some(([id]) => state.settingsTab === id) ? state.settingsTab : "path");
state.settingsTab = "path";
const current = computed(() => TABS.find(([id]) => id === tab.value));
const s = computed(() => state.settings);
const busy = ref(false);
const stat = ref(null);
const statError = ref("");
const packFile = ref();
const dataDir = ref(s.value?.data_dir || "");
const dirty = reactive({ai:false, ui:false, studio:false});
const dirDirty = computed(() => dataDir.value.trim() !== (s.value?.data_dir || ""));
const modified = id => id === "path" ? dirDirty.value : dirty[id];
const visited = reactive(new Set([tab.value]));
watch(tab, id => visited.add(id));
watch(s, (next, previous) => { if (!previous && next) dataDir.value = next.data_dir || ""; });

function navigate(event) {
  const options = [...event.currentTarget.querySelectorAll("button")];
  const i = options.indexOf(event.target);
  if (i < 0 || event.altKey || event.ctrlKey || event.metaKey) return;
  const n = options.length;
  const move = { ArrowDown:1, ArrowRight:1, ArrowUp:-1, ArrowLeft:-1, Home:-i, End:n-i-1 }[event.key];
  if (move == null) return;
  event.preventDefault();
  const next = (i + move + n) % n;
  tab.value = TABS[next][0];
  options[next].focus();
}

async function chooseDir() {
  try {
    const value = await window.pywebview.api.choose_dir();
    if (value) dataDir.value = value;
  } catch { toast("没有打开文件夹选择器，可以直接输入路径", "error"); }
}

async function saveDir() {
  if (busy.value || state.user || !await flushCart()) return;
  const text = "保存后将重新载入仓库并关闭未提交的表单。原目录中的文件不会移动。";
  if (!await ask(text, {okText:"保存并载入"})) return;
  busy.value = true;
  try {
    await post("/api/settings", { data_dir:dataDir.value.trim() });
    setProfile();
    toast("数据目录已保存，已重新载入");
  } catch {} finally { busy.value = false; }
}

async function close() {
  if (busy.value) return;
  if ((dirDirty.value || dirty.ai || dirty.studio) && !await ask("关闭后会放弃尚未保存的设置。", {okText:"放弃更改"})) return;
  emit("close");
}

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

async function loadStat() {
  statError.value = "";
  try {
    stat.value = await get("/api/data/stat");
    if (!point.value) point.value = stat.value.points?.[0]?.name || "";
  } catch (e) { statError.value = e.message; }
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

onMounted(loadStat);
</script>

<template>
  <Modal wide @close="close">
    <div class="preferences">
      <header class="preference-header">
        <h3><svg class="ic" aria-hidden="true"><use href="#i-sliders"/></svg>设置</h3>
        <h2 id="preference-title">{{current[1]}}</h2>
        <button class="iconbtn" aria-label="关闭设置" title="关闭设置 (Esc)" :disabled="busy" @click="close">
          <svg class="ic" aria-hidden="true"><use href="#i-x"/></svg>
        </button>
      </header>
      <nav aria-label="设置分类" class="preference-nav" @keydown="navigate">
        <button v-for="[id, label, icon] in TABS" :key="id" :aria-current="tab===id?'page':undefined"
          :aria-description="modified(id)?'尚未保存':id==='about'&&updateState.available?'有新版本可用':undefined"
          :disabled="busy" @click="tab=id">
          <svg class="ic" aria-hidden="true"><use :href="'#i-'+icon"/></svg>
          <span>{{label}}</span>
          <i v-if="modified(id)||id==='about'&&updateState.available" aria-hidden="true"/>
        </button>
      </nav>
      <div class="preference-content" role="region" aria-labelledby="preference-title">
        <div v-if="!s" class="preference-scroll">
          <p class="hint" role="status">正在读取设置…</p>
          <button class="link" @click="emit('saved')">重新读取</button>
        </div>
        <template v-else>
          <div v-show="tab==='path'" class="preference-page">
            <div class="preference-scroll">
              <section class="preference-section">
                <div class="preference-row">
                  <div>
                    <h4>{{targetName}}</h4>
                    <p class="hint">当前使用的文件夹</p>
                  </div>
                  <button v-if="DESKTOP" class="btn btn-sm" @click="openPath(s.resolved_data_dir)">
                    <svg class="ic" aria-hidden="true"><use href="#i-folder"/></svg> 打开文件夹
                  </button>
                </div>
                <code class="preference-path">{{s.resolved_data_dir}}</code>
                <p class="hint" v-if="stat">{{stat.kinds}} 条库存 · {{stat.uncat}} 条未分类 · {{stat.bom_lists}} 份 BOM · {{stat.ledger}} 条账本</p>
              </section>
              <section class="preference-section">
                <div class="input-field">
                  <label for="setDataDir">仓库根目录</label>
                  <div class="actions">
                    <input id="setDataDir" class="grow" :disabled="busy||!!state.user" v-model="dataDir" type="text" spellcheck="false"
                      placeholder="留空使用默认 data 文件夹" aria-describedby="dir-help">
                    <button class="btn" v-if="DESKTOP&&!state.user" :disabled="busy" @click="chooseDir">选择文件夹</button>
                  </div>
                  <p id="dir-help" class="file-hint" v-if="state.user">{{state.user.primary?"当前为已配对的站主仓库。更改目录会断开配对，请保留此目录。":"当前账号使用独立仓库。退出账号后可变更根目录。"}}</p>
                  <p id="dir-help" class="file-hint" v-else>更改路径只切换读取位置，原文件会保留在原目录。</p>
                </div>
              </section>
              <section class="preference-section">
                <div class="preference-row">
                  <div><h4>迁移与备份</h4><p class="hint">跨仓库导入库存和 BOM，或创建本机还原点。</p></div>
                  <button class="link" @click="tab='data'">管理数据 <svg class="ic" aria-hidden="true"><use href="#i-arrow-right"/></svg></button>
                </div>
              </section>
            </div>
            <footer class="preference-footer" v-if="!state.user">
              <button v-if="dirDirty" class="btn btn-ghost" :disabled="busy" @click="dataDir=s.data_dir||''">撤销修改</button>
              <span class="spacer"></span>
              <button class="btn btn-blue" :disabled="busy" @click="saveDir">保存路径</button>
            </footer>
          </div>
          <div v-show="tab==='data'" class="preference-scroll">
            <section class="preference-section">
              <h4>当前仓库 · {{targetName}}</h4>
              <p v-if="stat" class="hint">{{ stat.subs }} 张表 · {{ stat.kinds }} 条库存 · 未分类 {{ stat.uncat }} · BOM 清单 {{ stat.bom_lists }} · 账本 {{ stat.ledger }} 条</p>
              <p v-else-if="statError" role="alert" class="bad">{{statError}} <button class="link" @click="loadStat">重试</button></p>
            </section>
            <section class="preference-section">
              <h4>库存与 BOM 数据包</h4>
              <p class="hint">在 4.x、5.x 或不同仓库间迁移库存、未分类和 BOM。导入前可核对变更。</p>
              <p v-if="state.user&&!state.user.primary&&hasData" class="hint">当前仓库已有数据。请先在原仓库导出数据包，回到这里导入并核对覆盖明细。</p>
              <div v-else-if="state.user&&!state.user.primary&&!report&&!showLocal" class="actions">
                <button class="btn" :disabled="busy" @click="copyPreview()">从游客仓库复制</button>
                <button v-if="state.user.remote&&!state.user.offline" class="btn" :disabled="busy" @click="showLocal=true;report=null;copyError=''">从旧本机账号复制</button>
              </div>
              <WarehouseSource v-if="showLocal&&!hasData" :busy="busy" @preview="copyPreview" @cancel="showLocal=false;copyError=''"/>
              <p v-if="copyError" role="alert" class="bad">{{copyError}}</p>
              <div v-if="!showLocal&&!report" class="actions">
                <button class="btn btn-blue" type="button" :disabled="busy" @click="exportPack"><svg class="ic" aria-hidden="true"><use href="#i-download" /></svg> 导出数据包</button>
                <button class="btn" :disabled="busy" @click="packFile.click()"><svg class="ic" aria-hidden="true"><use href="#i-upload" /></svg> 导入数据包</button>
                <input ref="packFile" type="file" accept=".zip" hidden @change="importPack">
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
              <p class="file-hint">数据包不含账号、共享记录、预留、收货及账本。完整备份需退出程序后另存整个数据目录。</p>
            </section>
            <section class="preference-section">
              <h4>本机还原点</h4>
              <p class="hint">还原库存、项目、预留、采购、收货与账本。账号、离线副本、好友服务和外部采购项目保持原样。</p>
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
               <p class="hint">请先同步共享记录，并取回共享箱中的剩余物料。</p>
               <div class="restore-stats"><span v-for="(title,k) in columns" :key="k">{{title}} <b>{{restore.before[k]}} → {{restore.after[k]}}</b></span></div>
               <p class="hint">还原会替换本仓库的受管文件，保留无关文件并关闭未保存的表单。实收进度与实物可能有差异，操作后请核对。</p>
               <div class="modal-actions"><button class="btn" @click="restore=null">取消</button><button class="btn btn-danger" :disabled="busy" @click="restorePoint">还原当前仓库</button></div>
              </div>
            </section>

            <details class="preference-section cleanup">
              <summary>清理当前仓库</summary>
              <div v-for="([label, hint], key) in CLEAR" :key="key" class="preference-row">
                <p class="hint">{{hint}}</p>
                <button class="btn btn-danger btn-sm" :disabled="busy" @click="clearData(key)">{{ label }}</button>
              </div>
            </details>
          </div>
          <div v-if="visited.has('ui')" v-show="tab==='ui'" class="preference-page">
            <SettingsAppearance :active="tab==='ui'" v-model:busy="busy" @dirty="dirty.ui=$event"/>
          </div>
          <div v-if="visited.has('ai')" v-show="tab==='ai'" class="preference-page">
            <SettingsAi v-model:busy="busy" @dirty="dirty.ai=$event"/>
          </div>
          <div v-if="visited.has('studio')" v-show="tab==='studio'" class="preference-scroll">
            <StudioSettings v-model:busy="busy" @dirty="dirty.studio=$event" @saved="emit('saved')"/>
          </div>
          <div v-if="visited.has('about')" v-show="tab==='about'" class="preference-scroll">
            <UpdateSettings v-model:busy="busy"/>
          </div>
        </template>
      </div>
    </div>
  </Modal>
</template>
