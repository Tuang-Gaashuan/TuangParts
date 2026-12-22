<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue"
import { DESKTOP, post, upload } from "../api.js"
import { native, shortMoney } from "../market.js"
import { state, toast } from "../state.js"
import Modal from "./Modal.vue"

const emit = defineEmits(["synced"])
const props = defineProps({prepare:Function, disabled:Boolean})
const firstMode = DESKTOP ? "connect" : "extension"
const mode = ref(firstMode), open = ref(false), picker = ref(null), textInput = ref(null), pasted = ref("")
const plan = ref(null), selected = ref([]), pending = ref(""), saving = ref(false), error = ref(""), notice = ref("")
const remember = ref(false), remembered = ref(null), loginError = ref("")
const busy = computed(() => !!pending.value)
const locked = computed(() => saving.value || pending.value === "connect" || pending.value === "forget")
const listenForDownload = computed(() => DESKTOP && open.value && mode.value === "extension" && !plan.value)
const primary = ref(null), heading = ref(null)
const labels = { public:"未标记", held:"已领", used:"已用", ignore:"已忽略" }
const changed = computed(() => plan.value?.rows.filter(r => r.status !== r.current) || [])
const archive = computed(() => plan.value?.snapshot.source === "archive")
const query = ref(""), visible = ref(40)
const found = computed(() => {
  const term = query.value.trim().toLowerCase()
  return term ? changed.value.filter(r => [r.id,r.name,r.brand].some(x => x?.toLowerCase().includes(term))) : changed.value
})
const skipped = computed(() => archive.value ? plan.value.snapshot.total - plan.value.rows.length - plan.value.unmatched.length : 0)
watch(query, () => { visible.value = 40 })
const endpoint = "/api/market/wallet"
const quiet = {quiet:true}
let token = 0, loginRequest = 0, after = 0, timer, picking = false
function clear() {
  clearTimeout(timer)
  token++
  loginRequest++
  plan.value = null
  selected.value = []
  query.value = ""
  visible.value = 40
  error.value = notice.value = pasted.value = pending.value = loginError.value = ""
  remember.value = picking = false
  remembered.value = null
  mode.value = firstMode
}
function close() {
  if (saving.value) return
  open.value = false
  clear()
}
function show() {
  const again = open.value
  clear()
  after = Date.now()
  open.value = true
  if (DESKTOP) refreshLogin()
  if (again) nextTick(() => heading.value?.focus())
}
// 登录设置可与选择文件同时读取，单独防止旧窗口的响应覆盖当前设置。
async function refreshLogin() {
  const id = ++loginRequest
  remembered.value = null
  loginError.value = ""
  try {
    const result = await native("wallet-state", {}, quiet)
    if (id === loginRequest) remembered.value = result.remembered
  } catch (e) {
    if (id === loginRequest) loginError.value = e.message
  }
}
async function forget() {
  if (busy.value || !remembered.value) return
  const id = ++token
  pending.value = "forget"
  error.value = notice.value = ""
  try {
    await native("wallet-forget", {}, quiet)
    if (id !== token) return
    remember.value = remembered.value = false
    notice.value = "已清除本仓库的商城登录，持券记录已保留。"
  } catch (e) {
    if (id === token) error.value = e.message
  } finally {
    if (id === token) pending.value = ""
  }
}
function website() {
  if (DESKTOP) native("wallet").catch(() => {})
  else window.open("https://member.szlcsc.com/member/couponList.html", "_blank", "noopener,noreferrer")
}
function switchInput(target) {
  if (busy.value) return
  token++
  clearTimeout(timer)
  mode.value = target
  error.value = notice.value = ""
  if (target === "extension") after = Date.now()
  if (target === "connect") refreshLogin()
  nextTick(() => (textInput.value || heading.value)?.focus())
}
function pick() {
  clearTimeout(timer)
  picking = true
  picker.value.click()
}
async function read(file, automatic = false, retry = false) {
  const source = file ? "file" : mode.value
  if (busy.value || !open.value || plan.value || picking || (source === "paste" && !pasted.value.trim())) return
  if ((automatic && !listenForDownload.value) || (source === "connect" && remembered.value === null)) return
  if (file && file.size > (/\.csv$/i.test(file.name) ? 2097152 : 262144)) {
    error.value = "请使用 256 KB 以内的券面 JSON 或 2 MB 以内的券包 CSV"
    return
  }
  clearTimeout(timer)
  const id = ++token
  pending.value = "read"
  error.value = notice.value = ""
  try {
    await props.prepare?.()
    if (id !== token) return
    let p
    if (source === "connect") {
      pending.value = "connect"
      try {
        p = await native("wallet-connect", {remember:remembered.value || remember.value}, quiet)
      } finally {
        // 关闭窗口也可能已经启用记住登录，取消读取不等于退出商城。
        if (id === token) await refreshLogin()
      }
      if (id !== token) return
      if (p.cancelled) { notice.value = "已取消读取，持券记录未变。"; return }
    } else if (file) p = await upload(endpoint, {file}, {}, quiet)
    else p = await post(endpoint, source === "paste" ? {text:pasted.value} : {after:automatic ? after : 0}, quiet)
    if (id !== token) return
    selected.value = p.rows.filter(r => r.selected).map(r => r.key)
    plan.value = p
    pasted.value = ""
    after = Math.max(after, p.snapshot.capturedAt)
    nextTick(() => heading.value?.focus())
  } catch (e) {
    if (id !== token) return
    if (!automatic || e.message.includes("刷新公开活动")) error.value = e.message
    else if (retry) timer = setTimeout(() => { if (id === token && !document.hidden) read(null,true) }, 1400)
  } finally {
    if (id === token) {
      pending.value = ""
      if (source === "connect" && !plan.value) nextTick(() => primary.value?.focus())
    }
  }
}
function choose(e) {
  picking = false
  const file = e.target.files[0]
  e.target.value = ""
  if (file) read(file)
}
function returned() {
  clearTimeout(timer)
  if (listenForDownload.value && !document.hidden && !busy.value && !picking) {
    timer = setTimeout(() => { if (!document.hidden) read(null,true,true) }, 400)
  }
}
function detach() {
  window.removeEventListener("focus", returned)
  document.removeEventListener("visibilitychange", returned)
  clearTimeout(timer)
}
watch(listenForDownload, active => {
  if (!active) return detach()
  window.addEventListener("focus", returned)
  document.addEventListener("visibilitychange", returned)
})
watch(() => state.profileVersion, close)
onBeforeUnmount(() => { clear(); detach() })

async function apply() {
  if (!selected.value.length || saving.value) return
  saving.value = true
  error.value = ""
  try {
    const {snapshot,digest} = plan.value
    const qualified = changed.value.filter(r => r.condition && selected.value.includes(r.key)).map(r => r.key)
    const result = await post(endpoint + "/apply", {snapshot,digest,keys:selected.value,qualified}, quiet)
    toast("已同步 " + result.count + " 张券")
    saving.value = false
    close()
    emit("synced")
  } catch(e) { error.value = e.message }
  finally { saving.value = false }
}
</script>

<template>
  <button class="btn" :disabled="disabled" @click="show">同步我的券</button>
  <Modal v-if="open" @close="!locked && close()">
    <h3 ref="heading" tabindex="-1" data-initial-focus class="wallet-title">{{ plan ? "核对持券变化" : "同步我的券" }}</h3>
    <div class="wallet">
      <template v-if="!plan">
        <template v-if="mode==='connect'">
          <p class="wallet-intro" role="status" aria-atomic="true">
            <template v-if="pending==='connect'">请在商城窗口点<span>「读取本页」</span>，关闭该窗口可取消。</template>
            <template v-else>在新窗口登录立创商城，<span>进入「我的优惠券」</span>后点<span>「读取本页」</span>。</template>
          </p>
          <div class="wallet-login">
            <template v-if="remembered">
              <span>此仓库已启用「记住登录」</span>
              <button class="link" :disabled="busy" @click="forget" title="仅清除独立窗口的登录，保留持券记录">{{pending==='forget'?'清除中…':'清除登录'}}</button>
            </template>
            <template v-else-if="loginError">
              <span class="warn" role="alert">{{loginError}}</span>
              <button class="link" :disabled="busy" @click="refreshLogin">重试获取登录设置</button>
            </template>
            <label v-else><input type="checkbox" v-model="remember" :disabled="busy || remembered===null">在此仓库记住登录</label>
          </div>
          <small>只核对本页品牌券，确认后才更新本机持券记录。</small>
          <div class="wallet-actions wallet-other">
            <button class="link" :disabled="busy" @click="switchInput('extension')">浏览器扩展</button>
            <button class="link" :disabled="busy" @click="pick">选择文件</button>
            <button class="link" :disabled="busy" @click="switchInput('paste')">粘贴券面</button>
          </div>
        </template>
        <template v-else>
          <p v-if="mode==='extension'">登录立创商城，在「我的优惠券」点击 TuangParts 扩展。{{ DESKTOP ? "切回这里会自动读取本页券面。" : "随后选择下载的 coupons-v1.json。" }}</p>
          <p v-else>在「我的优惠券」复制一张券的名称、金额、满减门槛和使用状态，粘贴到下方。请勿复制账号信息。</p>
          <div class="wallet-actions">
            <button :class="mode==='paste'?'link':'btn btn-blue'" :disabled="busy" @click="website">打开我的优惠券 <svg class="ic ic-sm"><use href="#i-external"/></svg></button>
            <button v-if="mode==='extension' && DESKTOP" class="btn" :disabled="busy" @click="read()">{{ busy ? "读取中…" : "读取下载" }}</button>
            <button v-if="mode==='extension'" class="link" :disabled="busy" @click="pick">选择文件</button>
            <button v-if="DESKTOP" class="link" :disabled="busy" @click="switchInput('connect')">返回商城连接</button>
            <button v-else-if="mode==='paste'" class="link" :disabled="busy" @click="switchInput('extension')">返回扩展读取</button>
          </div>
          <details v-if="mode==='extension'">
            <summary>首次安装或升级扩展</summary>
            <p>在 Chrome 或 Edge 的扩展管理里打开开发者模式，加载安装目录下的 <code>cart-extension</code> 文件夹。已有购物车扩展可点「重新加载」，确认新增的立创页面权限，再刷新官网。</p>
            <button class="link" v-if="DESKTOP" :disabled="busy" @click="native('cart-extension').catch(() => {})">打开扩展目录</button>
            <p>文件保存在下载目录的 TuangParts 子文件夹中，10 分钟有效。分多页时逐页核对。</p>
          </details>
          <button v-if="mode==='extension'" class="link" :disabled="busy" @click="switchInput('paste')">不用扩展，粘贴券面</button>
          <textarea v-else ref="textInput" v-model="pasted" rows="5" maxlength="60000" aria-label="券面文字"
            placeholder="粘贴包含「去使用」或「已使用」的完整券面" :readonly="busy" @input="error=''" @keydown.ctrl.enter.prevent="read()"></textarea>
          <small>仅读取品牌券，不保存账号信息。核对后才更新本机持券状态。</small>
        </template>
        <small v-if="mode!=='paste'">可选择扩展保存的 JSON 或历史券包 CSV。旧表需要手动确认仍可用的券。</small>
        <input hidden ref="picker" type="file" accept=".json,.csv" aria-label="选择券面文件" @change="choose" @cancel="picking=false">
        <small v-if="notice" role="status">{{notice}}</small>
      </template>
      <template v-else>
        <template v-if="archive">
          <p role="status">券包表共 {{plan.snapshot.total}} 行，匹配 {{plan.rows.length}} 张品牌券，{{changed.length}} 张待确认。</p>
          <small v-if="skipped">已跳过 {{skipped}} 行非品牌商品券、重复记录或资料不全的券。</small>
          <p v-if="changed.length" class="warn">历史记录可能已过时。请只勾选在商城确认仍可用的券。</p>
        </template>
        <p v-else role="status">{{ plan.snapshot.source==='paste'?'粘贴券面':'官网券面' }} · 北京时间 {{ new Date(plan.snapshot.capturedAt).toLocaleTimeString("zh-CN",{hour12:false,timeZone:'Asia/Shanghai'}) }} · {{ changed.length ? changed.length+' 张有变化' : plan.rows.length ? '本机记录已一致' : '未找到可同步的品牌券' }}</p>
        <div v-if="changed.length && (archive || changed.length>10)" class="wallet-search">
          <input v-model="query" type="search" aria-label="筛选优惠券" :placeholder="archive?'搜索品牌、券名或活动编号':'搜索品牌或券名'" :disabled="saving">
          <small role="status">{{found.length}} 张符合 · 已选 {{selected.length}} 张</small>
        </div>
        <div v-if="changed.length" class="wallet-items">
          <label v-for="row in found.slice(0,visible)" :key="row.key">
            <input v-model="selected" type="checkbox" :value="row.key" :disabled="saving">
            <span><b>{{row.name}}</b><small>满 {{shortMoney(row.threshold)}} 减 {{shortMoney(row.amount)}}</small>
              <small v-if="archive">活动 {{row.id}} · 有效至 {{row.end.slice(0,10)}}</small>
              <small v-if="row.condition" class="warn">勾选即确认符合{{ row.condition }}条件</small>
            </span>
            <span>{{ labels[row.current] }} → <b>{{labels[row.status]}}</b></span>
          </label>
          <button v-if="found.length>visible" class="link" @click="visible+=40">再显示 {{Math.min(40,found.length-visible)}} 张</button>
        </div>
        <details v-if="plan.unmatched.length">
          <summary>{{plan.unmatched.length}} 张未匹配，保持原状</summary>
          <small v-for="(item,i) in plan.unmatched" :key="i">{{ item.name }} · {{item.reason}}</small>
        </details>
        <small v-if="changed.length">只更新勾选项，其他页面的券不受影响。实际抵扣以结算为准。</small>
      </template>
      <p v-if="error" role="alert" class="warn">{{error}}</p>
    </div>
    <div class="modal-actions">
      <button v-if="plan" class="link" :disabled="saving" @click="show">重新读取</button>
      <button class="btn" :disabled="locked" @click="close">关闭</button>
      <button v-if="!plan && mode==='connect'" ref="primary" class="btn btn-blue" :aria-busy="busy" :disabled="busy || remembered===null" @click="read()">
        {{pending==='connect'?'等待商城窗口…':pending==='read'?'读取中…':'连接立创商城'}}
      </button>
      <button v-if="!plan && mode==='paste'" class="btn btn-blue" :disabled="busy||!pasted.trim()" @click="read()" title="Ctrl + Enter">{{busy?'识别中…':'识别券面'}}</button>
      <button v-if="plan && changed.length" class="btn btn-blue" :disabled="saving||!selected.length" @click="apply">{{saving?'同步中…':'确认同步 '+selected.length+' 张'}}</button>
    </div>
  </Modal>
</template>

<style scoped>
.wallet-title:focus {outline:none}
:global(.modal:has(> .wallet-title)) {display:flex; flex-direction:column}
.wallet {display:grid; grid-auto-rows:max-content; gap:14px; overflow:auto; min-height:0; padding:4px; margin:-4px;
  line-height:1.65; font-size:var(--fs-sm); font-weight:400; overflow-wrap:anywhere}
.wallet p {margin:0}
.wallet-intro {text-wrap:balance; font-size:var(--fs-base)}
.wallet-intro span {white-space:nowrap}
.wallet .link {justify-self:start; min-height:26px}
.wallet textarea {width:100%; resize:vertical}
.wallet-search {display:flex; flex-wrap:wrap; gap:4px 12px; align-items:center; position:sticky; top:-4px;
  padding:6px 0; background:var(--surface); z-index:1}
.wallet-search input {min-width:0; flex:1 1 210px}
.wallet details {color:var(--text-2); border-block:var(--bd); padding-block:10px}
.wallet details > p {margin:8px 0; font-size:var(--fs-xs)}
.wallet summary {cursor:pointer}
.wallet small {display:block; color:var(--text-2); font-size:var(--fs-xs)}
.wallet small.warn,.wallet .warn {color:var(--warn)}
.wallet-actions,.wallet-login,.wallet-login label {display:flex; align-items:center; flex-wrap:wrap; gap:6px 14px}
.wallet-login {justify-content:space-between; min-height:26px}
.wallet-login label {gap:8px; cursor:pointer}
.wallet-login input {margin:0}
.wallet-other {border-top:var(--separator); padding-top:10px; gap:4px 16px}
.wallet-items label {display:grid; grid-template-columns:auto minmax(0,1fr) auto; align-items:center; gap:10px; padding:11px 0; cursor:pointer; border-bottom:var(--bd)}
.wallet-items label > span:last-child {font-size:var(--fs-xs)}
@media(max-width:470px) { .wallet-items label {grid-template-columns:auto minmax(0,1fr)} .wallet-items label > span:last-child {grid-column:2} }
</style>
