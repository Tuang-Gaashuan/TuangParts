<script setup>
import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from "vue"
import { DESKTOP, post } from "../api.js"
import { money, native } from "../market.js"

const props = defineProps({ busy: Boolean, capturedAt: Number, subtotal: Number, automatic: Boolean })
const emit = defineEmits(["read", "snapshot"])
const help = ref(false)
const picker = ref(null)
const time = computed(() => new Date(props.capturedAt).toLocaleTimeString("zh-CN", { hour12: false }))
const expired = ref(false)
let timer, expiry, pending = 0, since = Date.now()
let active = false
function checkAge(t) {
  clearTimeout(expiry)
  expired.value = false
  if (!active || !t) return
  since = Math.max(since, t)
  const remaining = t + 600000 - Date.now()
  if (remaining <= 0) expired.value = true
  else expiry = setTimeout(() => { expired.value = true }, remaining)
}
watch(() => props.capturedAt, checkAge)

// 仅核价窗口打开时，在切回桌面后查看新文件。保留手填金额和上次的核价结果。
function cancelRead() {
  clearTimeout(timer)
  pending++
}
function onReturn() {
  cancelRead()
  if (!active || !DESKTOP || document.hidden || !props.automatic || props.busy) return
  const token = pending
  const read = async retry => {
    if (token !== pending || document.hidden || !props.automatic || props.busy) return
    const data = await post("/api/market/cart", {}, { quiet: true }).catch(() => null)
    if (token !== pending || document.hidden || !props.automatic || props.busy) return
    if (data?.capturedAt > since) {
      since = data.capturedAt
      emit("snapshot", data)
    } else if (retry) timer = setTimeout(() => read(false), 1300)
  }
  timer = setTimeout(() => read(true), 400)
}
watch(() => [props.automatic, props.busy], cancelRead)
function resume() {
  if (active) return
  active = true
  checkAge(props.capturedAt)
  if (!DESKTOP) return
  window.addEventListener("focus", onReturn)
  document.addEventListener("visibilitychange", onReturn)
}
function pause() {
  active = false
  cancelRead()
  clearTimeout(expiry)
  window.removeEventListener("focus", onReturn)
  document.removeEventListener("visibilitychange", onReturn)
}
onMounted(resume)
onActivated(resume)
onDeactivated(pause)
onBeforeUnmount(pause)

function openCart() {
  if (DESKTOP) native("cart").catch(() => {})
  else window.open("https://cart.szlcsc.com/cart/display.html", "_blank", "noopener,noreferrer")
}

function choose(event) {
  const file = event.target.files[0]
  event.target.value = ""
  if (file) emit("read", file)
}
</script>

<template>
  <section class="cart-reader" aria-label="立创购物车">
    <div class="cart-toolbar">
      <button class="btn btn-sm btn-blue" :disabled="busy" @click="DESKTOP ? emit('read') : picker.click()">
        <svg class="ic" aria-hidden="true"><use href="#i-refresh"/></svg>读取购物车
      </button>
      <button v-if="DESKTOP" class="link" :disabled="busy" @click="picker.click()">选择文件</button>
      <button class="link" :disabled="busy" @click="openCart">打开购物车</button>
      <button class="link" :aria-expanded="help" @click="help = !help">{{ help ? "收起说明" : "首次使用" }}</button>
      <input type="file" ref="picker" accept=".json" hidden @change="choose" aria-label="选择购物车文件">
    </div>
    <small v-if="expired" class="warn" role="status">本次核价已超过 10 分钟，请重新点击购物车扩展核实。</small>
    <small v-else-if="capturedAt" class="read-time" role="status">已对齐整批 · {{ time }} 读取 · 券前 {{ money(subtotal) }}</small>
    <small v-else>在购物车勾选同一批商品，点一次 TuangParts 扩展。{{ DESKTOP ? (automatic ? "切回此窗口后自动核价。" : "点「读取购物车」替换已填金额。") : "再选择下载的 cart-v1.json。" }}</small>
    <ol v-if="help">
      <li>打开 Chrome 或 Edge 的「管理扩展程序」，开启开发者模式，点「加载已解压的扩展程序」。</li>
      <li>选择安装目录下的 <code>cart-extension</code> 文件夹。
        <button v-if="DESKTOP" class="link" @click="native('cart-extension').catch(() => {})">打开扩展目录</button>
      </li>
      <li>首次加载后刷新购物车。勾好商品，等折扣算完，再点扩展图标。</li>
      <li>文件保存在下载目录 <code>TuangParts/cart-v1.json</code>，10 分钟有效。读取会替换本批小计，保留「不计券」选择。</li>
    </ol>
  </section>
</template>

<style scoped>
.cart-reader { margin-bottom: 16px; padding-bottom: 14px; border-bottom: var(--bd) }
.cart-toolbar { display: flex; align-items: center; flex-wrap: wrap; gap: 7px 14px; margin-bottom: 7px }
.cart-toolbar .link { font-size: var(--fs-xs) }
.cart-reader .read-time { color: var(--positive) }
.cart-reader ol { font-size: var(--fs-xs); padding-left: 1.35em; margin: 10px 0 0; color: var(--text-2) }
.cart-reader li + li { margin-top: 4px }
</style>
