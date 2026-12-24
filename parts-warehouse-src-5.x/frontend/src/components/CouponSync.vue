<script setup>
import { computed, nextTick, onActivated, onBeforeUnmount, onDeactivated, ref, shallowRef, watch } from "vue"
import { DESKTOP, post, upload } from "../api.js"
import { native } from "../market.js"
import { state, toast } from "../state.js"
import { changes, initialSelection, missing } from "../features/market/walletReview.js"
import { previewTTL, useWalletCheck } from "../features/market/useWalletCheck.js"
import WalletReview from "../features/market/WalletReview.vue"
import Modal from "./Modal.vue"

const emit = defineEmits(["synced"])
const props = defineProps({prepare:Function, disabled:Boolean})
const firstMode = DESKTOP ? "connect" : "extension"
const mode = ref(firstMode), open = ref(false), picker = ref(null), textInput = ref(null), pasted = ref("")
const plan = shallowRef(null), selected = shallowRef(new Set()), pending = ref(""), saving = ref(false), error = ref(""), notice = ref("")
const remember = ref(false), remembered = ref(null), automatic = ref(false), loginError = ref("")
const retain = computed(() => !!remembered.value || remember.value)
const busy = computed(() => !!pending.value)
const locked = computed(() => saving.value || ["connect","forget","automatic"].includes(pending.value))
const listenForDownload = computed(() => DESKTOP && open.value && mode.value === "extension" && !plan.value)
const primary = ref(null), heading = ref(null), body = ref(null)
const changed = computed(() => changes(plan.value))
const scan = computed(() => plan.value?.scan)
const expanded = computed(() => (plan.value?.rows?.length || 0) + missing(scan.value).length > 10)
const endpoint = "/api/market/wallet"
const quiet = {quiet:true}
let token = 0, loginRequest = 0, after = 0, timer, picking = false, expiry
let previewExpiresAt = 0
const {check, checking, checked, status, checkAction, invalidate, stopCheck, expiresAt} = useWalletCheck(open)

function inspect() {
  if (checking.value) return stopCheck()
  const p = checked.value
  if (!p || p.cancelled || open.value) return
  if (p.loginRequired || p.failed) return show(true)
  if (expiresAt(p) <= Date.now()) { invalidate(); return show() }
  clear()
  open.value = true
  preview(p)
}
defineExpose({check, checking, status, checkAction, inspect, invalidate})

function clear() {
  clearTimeout(timer)
  clearTimeout(expiry)
  token++
  loginRequest++
  plan.value = null
  selected.value = new Set()
  error.value = notice.value = pasted.value = pending.value = loginError.value = ""
  remember.value = automatic.value = picking = false
  remembered.value = null
  mode.value = firstMode
}
function close() {
  if (saving.value) return
  open.value = false
  clear()
}
function focusTop() {
  nextTick(() => {
    if (body.value) body.value.scrollTop = 0
    const target = textInput.value || heading.value
    target?.focus()
  })
}
async function show(quick = false) {
  if (busy.value || saving.value) return
  const again = open.value
  clear()
  const id = token
  after = Date.now()
  open.value = true
  if (again) focusTop()
  if (!DESKTOP) return
  await refreshLogin()
  if (quick && id === token && remembered.value !== null && !checking.value) read()
}
// 登录设置可与选择文件同时读取，单独防止旧窗口的响应覆盖当前设置。
async function refreshLogin() {
  const id = ++loginRequest
  remembered.value = null
  loginError.value = ""
  try {
    const result = await native("wallet-state", {}, quiet)
    if (id === loginRequest) {
      remembered.value = result.remembered
      automatic.value = !!(result.remembered && result.automatic)
    }
  } catch (e) {
    if (id === loginRequest) loginError.value = e.message
  }
}
async function toggleAutomatic(event) {
  const enabled = event.target.checked
  if (!remembered.value) { automatic.value = enabled; return }
  event.target.checked = automatic.value
  if (busy.value || checking.value) return
  const id = ++token
  pending.value = "automatic"
  error.value = notice.value = ""
  try {
    const result = await native("wallet-automatic", {automatic:enabled}, quiet)
    if (id !== token) return
    automatic.value = result.automatic
    invalidate()
  } catch (e) {
    if (id === token) error.value = e.message
  } finally {
    if (id === token) pending.value = ""
  }
}
async function forget() {
  if (busy.value || checking.value || !remembered.value) return
  const id = ++token
  pending.value = "forget"
  error.value = notice.value = ""
  try {
    await native("wallet-forget", {}, quiet)
    if (id !== token) return
    invalidate()
    remember.value = remembered.value = automatic.value = false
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
  focusTop()
}
function showFallback(target) {
  if (saving.value) return
  clear()
  mode.value = target
  if (target === "extension") after = Date.now()
  focusTop()
}
function pick() {
  token++
  clearTimeout(timer)
  picking = true
  picker.value.click()
}
function preview(p) {
  previewExpiresAt = p === checked.value ? expiresAt(p) : (p.snapshot?.capturedAt || Date.now()) + previewTTL
  plan.value = p
  selected.value = initialSelection(p)
  pasted.value = ""
  if (p.snapshot?.capturedAt) after = Math.max(after, p.snapshot.capturedAt)
  expiry = setTimeout(expirePreview, previewExpiresAt - Date.now())
  focusTop()
}
// 最小化或休眠恢复后补核时间，过期预览不能提交。
function checkAge() {
  if (plan.value && previewExpiresAt <= Date.now()) expirePreview()
}
function expirePreview() {
  if (!plan.value || saving.value) return
  clearTimeout(expiry)
  plan.value = null
  selected.value = new Set()
  error.value = ""
  notice.value = "预览已超过 10 分钟，请重新读取。持券记录未变。"
  if (DESKTOP && mode.value === "connect" && state.page === "market") refreshLogin()
  focusTop()
}
async function read(file, autoDownload = false, retry = false) {
  const source = file ? "file" : mode.value
  if (state.page !== "market" || busy.value || !open.value || plan.value || picking || (source === "paste" && !pasted.value.trim())) return
  if ((autoDownload && !listenForDownload.value) || (source === "connect" && (remembered.value === null || checking.value))) return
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
      invalidate()
      pending.value = "connect"
      try {
        const options = {remember:retain.value}
        if (retain.value) options.automatic = automatic.value
        p = await native("wallet-connect", options, quiet)
      } finally {
        // 关闭窗口也可能已经启用记住登录，取消读取不等于退出商城。
        if (id === token && state.page === "market" && (!p || p.cancelled || p.loginRequired)) await refreshLogin()
      }
      if (id !== token) return
      if (p.cancelled) { notice.value = "已取消读取，持券记录未变。"; return }
      if (p.loginRequired) { notice.value = "请在商城窗口重新登录。持券记录未变。"; return }
    } else if (file) p = await upload(endpoint, {file}, {}, quiet)
    else p = await post(endpoint, source === "paste" ? {text:pasted.value} : {after:autoDownload ? after : 0}, quiet)
    if (id !== token) return
    preview(p)
  } catch (e) {
    if (id !== token) return
    if (!autoDownload || e.message.includes("刷新公开活动")) error.value = e.message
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
onActivated(() => {
  document.addEventListener("visibilitychange", checkAge)
  checkAge()
})
function pause() {
  document.removeEventListener("visibilitychange", checkAge)
  detach()
}
onDeactivated(pause)
onBeforeUnmount(() => {
  pause()
  clear()
})

async function apply() {
  if (!selected.value.size || saving.value || !plan.value) return
  if (previewExpiresAt <= Date.now()) return expirePreview()
  const id = ++token
  saving.value = true
  error.value = ""
  try {
    const {snapshot,digest} = plan.value
    const qualified = changed.value.filter(r => r.condition && selected.value.has(r.key)).map(r => r.key)
    const result = await post(endpoint + "/apply", {snapshot,digest,keys:[...selected.value],qualified}, quiet)
    if (id !== token) return
    invalidate()
    toast("已同步 " + result.count + " 张券")
    saving.value = false
    close()
    emit("synced")
  } catch(e) { if (id === token) error.value = e.message }
  finally { saving.value = false }
}
</script>

<template>
  <div v-if="DESKTOP" class="wallet-entry" role="group" aria-label="个人券">
    <button class="btn" :disabled="disabled || checking" title="打开立创官方扫码页，首次使用临时登录" @click="!open && show(true)">同步我的券</button>
    <button class="btn" :disabled="disabled" aria-label="登录与导入" title="管理商城登录、自动检查或导入券面" @click="!open && show()">
      <svg class="ic" aria-hidden="true"><use href="#i-sliders"/></svg><span>登录与导入</span>
    </button>
  </div>
  <button v-else class="btn" :disabled="disabled" @click="show()">同步我的券</button>
  <Modal v-if="open" @close="!locked && close()">
    <h3 ref="heading" tabindex="-1" data-initial-focus class="wallet-title" :class="{'wallet-wide':expanded,'wallet-long':changed.length>10}">{{ plan ? (changed.length ? "核对持券变化" : "个人券核对结果") : "同步我的券" }}</h3>
    <div class="wallet" ref="body">
      <template v-if="!plan">
        <template v-if="mode==='connect'">
          <p class="wallet-intro" role="status" aria-atomic="true">
            <template v-if="pending==='connect'">请在立创官方页面扫码。登录后自动翻页读取，返回这里核对。关闭该窗口可取消。</template>
            <template v-else-if="checking">正在后台检查个人券，请稍候。</template>
            <template v-else-if="!loginError && remembered===null">正在读取本仓库的登录设置…</template>
            <template v-else>在立创官方页面扫码登录后，自动逐页读取<span>「我的优惠券」</span>。你确认后才会更新持券记录。</template>
          </p>
          <div v-if="pending!=='connect'" class="wallet-login">
            <div v-if="remembered" class="wallet-login-row">
              <span>此仓库已启用「记住登录」</span>
              <button class="link" :disabled="busy||checking" @click="forget" title="同时关闭自动检查，保留持券记录">{{pending==='forget'?'清除中…':'清除登录'}}</button>
            </div>
            <div v-else-if="loginError" class="wallet-login-row">
              <span class="warn" role="alert">{{loginError}}</span>
              <button class="link" :disabled="busy" @click="refreshLogin">重试获取登录设置</button>
            </div>
            <label v-else><input type="checkbox" v-model="remember" :disabled="busy || remembered===null" @change="!remember && (automatic=false)">在此仓库记住登录</label>
            <label v-if="retain"><input type="checkbox" :checked="automatic" :disabled="busy||checking" @change="toggleAutomatic">进入立创领券时自动检查</label>
            <small v-if="retain">{{remembered ? "过期后需重新登录。" : "仅在此电脑保留登录。"}}{{automatic ? "自动检查只提示变化。" : ""}}</small>
          </div>
          <small>仅核对品牌券。刷新公开活动不会改变个人持券；已领券在公开领券中心抢完下架后，本机仍会保留至截止日。</small>
          <div class="wallet-actions wallet-other" v-show="pending!=='connect'">
            <button class="link" :disabled="busy" @click="switchInput('extension')">浏览器扩展</button>
            <button class="link" :disabled="busy" @click="pick">选择文件</button>
            <button class="link" :disabled="busy" @click="switchInput('paste')">粘贴券面</button>
          </div>
        </template>
        <template v-else>
          <p v-if="mode==='extension'">登录立创商城，在「我的优惠券」点击 TuangParts 扩展。{{ DESKTOP ? "单页切回这里会自动读取；多页时翻第 1、2、3 页依次点扩展里的「累计本页并合并保存」，全部翻完后再切回这里一次读取并核对，不用每翻一页就来回切窗口。" : "随后选择下载的 coupons-v1.json；多页时翻页依次点扩展里的「累计本页并合并保存」，最后选择合并后的 JSON。" }}</p>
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
            <p>文件保存在下载目录的 TuangParts 子文件夹中，10 分钟有效。多页支持在扩展内合并暂存，全部翻完后一次核对，也可逐页读取。</p>
          </details>
          <button v-if="mode==='extension'" class="link" :disabled="busy" @click="switchInput('paste')">不用扩展，粘贴券面</button>
          <textarea v-else ref="textInput" v-model="pasted" rows="5" maxlength="60000" aria-label="券面文字"
            placeholder="粘贴包含「去使用」或「已使用」的完整券面" :readonly="busy" @input="error=''" @keydown.ctrl.enter.prevent="read()"></textarea>
          <small>仅读取品牌券，不保存账号信息。核对后才更新本机持券状态。</small>
        </template>
        <small v-if="mode!=='paste' && pending!=='connect'" class="wallet-formats">支持扩展保存的 JSON 和历史券包 CSV。</small>
        <input hidden ref="picker" type="file" accept=".json,.csv" aria-label="选择券面文件" @change="choose" @cancel="picking=false">
        <p v-if="notice" role="status">{{notice}}</p>
      </template>
      <WalletReview v-else :plan="plan" :saving="saving" :connected="mode==='connect'"
        v-model:selected="selected" @fallback="showFallback"/>
      <p v-if="error" role="alert" class="warn">{{error}}</p>
    </div>
    <div class="modal-actions">
      <button v-if="plan" class="link" :disabled="saving" @click="show(!!scan)">重新读取</button>
      <button class="btn" :disabled="locked" @click="close">关闭</button>
      <button v-if="!plan && mode==='connect'" ref="primary" class="btn btn-blue" :aria-busy="busy" :disabled="busy || checking || remembered===null" @click="read()">
        {{pending==='connect'?'等待商城窗口…':pending==='read'?'读取中…':remembered?'重新同步':'连接立创商城'}}
      </button>
      <button v-if="!plan && mode==='paste'" class="btn btn-blue" :disabled="busy||!pasted.trim()" @click="read()" title="Ctrl + Enter">{{busy?'识别中…':'识别券面'}}</button>
      <button v-if="plan && changed.length" class="btn btn-blue" :disabled="saving||!selected.size" @click="apply">{{saving?'同步中…':'确认同步 '+selected.size+' 张'}}</button>
    </div>
  </Modal>
</template>

<style scoped>
.wallet-entry {display:flex; min-width:0}
.wallet-entry .btn:first-child {flex:1; border-end-end-radius:0; border-start-end-radius:0; padding-inline:12px}
.wallet-entry .btn:last-child {border-start-start-radius:0; border-end-start-radius:0; border-inline-start:0; padding-inline:9px}
.wallet-entry .btn:focus-visible {z-index:1}
.wallet-title:focus {outline:none}
:global(.modal:has(> .wallet-title)) {display:flex; flex-direction:column}
:global(.modal:has(> .wallet-wide)) {width:min(710px,95vw)}
:global(.modal:has(> .wallet-long)) {height:min(765px,90dvh)}
.wallet-long + .wallet {flex:1; gap:10px; scrollbar-gutter:stable; padding-right:10px}
.wallet-long ~ .modal-actions {margin-top:14px}
.wallet {display:grid; grid-auto-rows:max-content; gap:14px; overflow:auto; min-height:0; padding:4px; margin:-4px;
  line-height:1.65; font-size:var(--fs-sm); font-weight:400; overflow-wrap:anywhere; overscroll-behavior:contain}
.wallet :deep(p) {margin:0}
.wallet-intro {text-wrap:balance; font-size:var(--fs-base)}
.wallet-intro span {white-space:nowrap}
.wallet :deep(.link) {justify-self:start; min-height:26px}
.wallet textarea {width:100%; resize:vertical}
.wallet :deep(details) {color:var(--text-2); border-block:var(--bd); padding-block:10px}
.wallet :deep(details > p) {margin:8px 0; font-size:var(--fs-xs)}
.wallet :deep(summary) {cursor:pointer}
.wallet :deep(small) {display:block; color:var(--text-2); font-size:var(--fs-xs)}
.wallet :deep(small.warn),.wallet :deep(.warn) {color:var(--warn)}
.wallet :deep(.wallet-actions),.wallet-login-row,.wallet-login label {display:flex; align-items:center; flex-wrap:wrap; gap:6px 14px}
.wallet-login {display:grid; gap:6px}
.wallet-login-row {justify-content:space-between; min-height:26px}
.wallet-login label {gap:8px; cursor:pointer; min-height:26px}
.wallet-login input {margin:0}
.wallet-other {border-top:var(--separator); padding-top:10px; gap:4px 16px}
.wallet-formats {margin-top:-8px}
@media(max-width:499px) {
 .wallet-long + .wallet {padding-right:4px; scrollbar-gutter:auto}
}
@media(max-width:1080px) { .wallet-entry .btn:last-child span {display:none} }
@media(max-width:390px) { .wallet-entry .btn:first-child {padding-inline:3px} }
</style>
