<script setup>
import {computed, onMounted, ref, watch} from "vue"
import {DESKTOP, get, post} from "../api.js"
import {state, ask, toast} from "../state.js"
import {native} from "../market.js"
import {number} from "../flows.js"

const emit = defineEmits(["saved", "dirty"])
const busy = defineModel("busy", {type:Boolean, default:false})
const info = ref(), result = ref(), error = ref(""), probing = ref(false)
const saved = computed(() => state.settings?.studio_dir || "")
const path = ref(saved.value)
const dirty = computed(() => path.value.trim() !== saved.value)
const target = computed(() => path.value.trim()
  ? info.value?.candidates.find(c => c.home.toLowerCase() === path.value.trim().toLowerCase())
  : info.value?.automatic)
const desktop = computed(() => target.value?.release.kind === "desktop")
const release = computed(() => target.value?.release)
const alternatives = computed(() => (info.value?.candidates || []).filter(c => c.home !== target.value?.home))
const label = r => [r?.kind === "desktop" ? "安装版" : "便携版",r?.version,r?.build ? "b"+r.build : ""].filter(Boolean).join(" · ")
const source = {custom:"手动选择", installed:"Windows 已安装", environment:"环境变量", hint:"旧版配置"}
watch(dirty, value => emit("dirty", value))
watch(path, () => { result.value = null; error.value = "" })
async function detect() {
  probing.value = true
  error.value = ""
  try { info.value = await get("/api/studio/discover", null, {quiet:true}) }
  catch(e) { error.value = e.message }
  finally { probing.value = false }
}
onMounted(detect)
async function browse() {
  try {
    const p = await window.pywebview.api.choose_dir()
    if (p) path.value = p
  } catch { error.value = "无法打开文件夹选择器，请输入完整路径" }
}
async function connect() {
  if (busy.value || probing.value) return
  const destination = target.value?.home || path.value.trim()
  if (dirty.value && !await ask("确认连接此电脑上的 PartsStudio？将启动该目录随附的工作台接口。切换会关闭当前配单预览和收货单，两个版本的项目库各自保留。\n"+destination, {okText:"连接并保存"})) return
  busy.value = true
  error.value = ""
  result.value = null
  try {
    const change = dirty.value
    const data = change
      ? await post("/api/studio/connect", {path:path.value.trim()}, {quiet:true})
      : await get("/api/studio/status", null, {quiet:true})
    if (change) {
      state.settings = {...state.settings, studio_dir:path.value.trim()?data.home:""}
      path.value = state.settings.studio_dir
      emit("saved")
      await detect()
      toast("已切换 PartsStudio，原项目库保留在原目录")
    }
    result.value = data
  } catch (e) { error.value = e.message }
  finally { busy.value = false }
}
</script>

<template>
  <section class="preference-section">
    <div class="preference-row">
      <div><h4>{{ target ? label(release) : '本机工作台' }}</h4>
        <p class="hint" v-if="target">{{ path.trim()?'手动选择':source[target.source] }}{{release.date?' · '+release.date:''}}{{dirty?' · 待连接':''}}</p>
        <p class="hint" v-else-if="!error">{{ probing?'正在查找…':path.trim()?'连接成功后才会更新设置。':info?.problem||'没有找到本机安装。' }}</p>
      </div>
      <button class="link" :disabled="busy||probing" @click="detect">重新检测</button>
    </div>
    <div class="input-field" v-if="DESKTOP">
      <div class="studio-label">
        <label for="studio-home">软件目录</label>
        <button v-if="path" class="link" :disabled="busy" @click="path=''">自动查找</button>
      </div>
      <div class="actions">
        <input id="studio-home" class="grow" v-model="path" :disabled="busy" :title="path||info?.automatic?.home"
          :placeholder="info?.automatic?.home||'自动查找已安装的工作台'" spellcheck="false">
        <button class="btn" :disabled="busy" @click="browse"><svg class="ic" aria-hidden="true"><use href="#i-folder"/></svg> 浏览</button>
      </div>
    </div>
    <code class="preference-path" v-else-if="target">{{target.home}}</code>
    <p class="hint" v-if="target">项目库位置 <span class="studio-path">{{target.dataDir}}</span></p>
    <div class="actions">
      <button class="btn btn-blue" @click="connect" :disabled="busy||probing||(!path.trim()&&!target)">
        {{ busy ? "正在连接…" : dirty ? "连接并保存" : "测试连接" }}
      </button>
      <button class="btn" v-if="DESKTOP&&desktop&&!dirty" :disabled="busy" @click="native('studio-window').catch(()=>{})">打开工作台</button>
      <button v-if="dirty" class="link" :disabled="busy" @click="path=saved">撤销修改</button>
    </div>
    <p v-if="error" role="alert" class="bad studio-feedback"><svg class="ic" aria-hidden="true"><use href="#i-alert"/></svg>{{error}}</p>
    <template v-else-if="result">
      <p role="status" class="good studio-feedback"><svg class="ic" aria-hidden="true"><use href="#i-check"/></svg>已连接 · {{ number(result.catalog.parts) }} 款商品 · {{result.catalog.brands}} 个品牌 · {{result.projects.length}} 个项目</p>
      <p class="hint">最近历史报价 {{ result.lastQuote?.slice(0,10)||"日期未知" }}。BOM 折后估价与普通项目的阶梯价可能不同。实际价格和库存以结算为准。</p>
      <p v-if="result.catalogMismatch" class="warn">当前商品库与安装包所附版本不同，请核对商品库更新记录。</p>
    </template>
    <p class="hint" v-else>采购和核价时会复用已运行的工作台，未运行时自动在后台启动。首次准备商品库可能需要约 1 分钟。</p>
  </section>
  <section v-if="alternatives.length && DESKTOP" class="preference-section">
    <h4>其他可用版本</h4>
    <p class="hint">安装版与便携版的项目库相互独立。切换只改变连接位置，不会搬动数据。</p>
    <div class="preference-row studio-alternative" v-for="c in alternatives" :key="c.home">
      <div><b>{{label(c.release)}}</b><p class="file-hint">{{c.home}}</p></div>
      <button class="btn btn-sm" :disabled="busy" @click="path=c.home">选择</button>
    </div>
  </section>
  <p class="hint studio-desktop" v-if="!DESKTOP">如需切换软件目录，请在桌面版进行。</p>
</template>
<style scoped>
.studio-label { display:flex; align-items:center; justify-content:space-between; gap:8px; }
.studio-label label { margin:0 }
.studio-path { overflow-wrap:anywhere; color:var(--text); margin-inline-start:5px; user-select:all }
#studio-home { text-overflow:ellipsis; min-width:0; flex:1 1 0 }
.studio-feedback { display:flex; gap:6px; align-items:baseline; font-variant-numeric:tabular-nums }
.studio-feedback .ic { flex:none; align-self:flex-start; margin-top:2px; --ic:16px }
.studio-alternative { flex-wrap:nowrap }
.preferences .studio-desktop { margin-top:12px }
@media(max-width:675px) {
  .studio-path { display:block; margin:1px 0 0 }
  .studio-alternative { align-items:flex-start }
}
</style>
