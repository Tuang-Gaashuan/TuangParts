<script setup>
import { computed, nextTick, onBeforeUnmount, onDeactivated, ref, watch } from "vue"
import { post } from "../../api.js"
import { state, ask, toast } from "../../state.js"
import { markCart, flushCart } from "../../services/cart.js"
import { partText } from "../../format.js"
import MatchSource, { isCachedQuote } from "./MatchSource.vue"
import StudioBatch from "../../components/StudioBatch.vue"
import Modal from "../../components/Modal.vue"

const busy = defineModel("busy",{type:String})
const emit = defineEmits(["workflow"])
const match = ref(null), found = ref(null), batch = ref(false)
const hasCached = computed(() => match.value?.rows?.some(isCachedQuote))
const profile = state.profileVersion
let serial = 0, pending = false
const active = () => state.page === "purchase" && profile === state.profileVersion
const current = id => id === serial && active()
function close() {
  serial++
  if (pending) busy.value = ""
  pending = false
  match.value = found.value = null
  batch.value = false
}
onDeactivated(close)
onBeforeUnmount(close)
watch(() => state.profileVersion, close, {flush:"sync"})
defineExpose({lookup,tb,openBatch,close})

async function search(kind, query, apply, fail = e => toast(e.message, "error")) {
  if (busy.value || pending) return
  const id = ++serial
  pending = true
  busy.value = kind
  try {
    const data = await query()
    if (current(id)) apply(data)
  } catch (e) {
    if (current(id)) fail(e)
  } finally {
    if (id === serial) {
      pending = false
      busy.value = ""
    }
  }
}
function tb(it, open = false) {
  const keyword = [it.name,it.package,it.spec].filter(Boolean).join(" ")
  const path = open ? "/api/taobao/open" : "/api/taobao/search"
  return search("taobao", () => post(path, {keyword}, {quiet:true}), result => {
    if (!open) found.value = {it,...result}
  })
}
function lookup(it) {
  if (busy.value || pending || state.cartConflict) return
  if (!match.value) {
    serial++
    match.value = {it,q:it.code || it.name || "",snapshot:JSON.stringify(it)}
  }
  const target = match.value
  clearSearch()
  if (!target.q) return
  const q = target.q
  return search("search", () => post("/api/studio/match", {q,need:target.it}, {quiet:true}), result => {
    if (target !== match.value || q !== target.q) return
    target.rows = result.parts
    target.searched = true
  }, e => {
    if (target === match.value && q === target.q) target.error = e.message
  })
}
function clearSearch() {
  Object.assign(match.value, {rows:[], searched:false, error:""})
}
async function choose(p) {
  const id = serial, {it,snapshot} = match.value
  if (p.fit.rank === 2 || busy.value || state.cartConflict) return
  const note = isCachedQuote(p) ? "\n来自立创核价缓存，仅填入采购清单，工作台目录未收录。" : ""
  const desc = [p.brand,p.package,p.name||p.category].filter(Boolean).join(" · ")
  if (!await ask("确认用 "+p.code+" · "+p.model+" 匹配本行？\n"+desc+"\n"+p.fit.note+
    " · 起购 "+(p.minBuy??"未知")+" 件，预计配 "+(p.fit.planned??"未知")+" 件。请核对规格。"+note,
    {okText:"选用此料号"})) return
  if (!current(id) || it !== match.value?.it) return
  if (state.cartConflict || !state.cart.includes(it) || JSON.stringify(it) !== snapshot) {
    close()
    return toast("采购需求已变化，请重新匹配","error")
  }
  selectPart(it,p)
  close()
  markCart()
  await flushCart()
}
function selectPart(it,p) {
  it.code = p.code
  it.confirmedModel = p.model
  if (!it.name) it.name = p.model || p.code
  if (!it.package) it.package = p.package || ""
  if (!it.brand) it.brand = p.brand || ""
}
async function openBatch() {
  if (busy.value || pending || batch.value || state.cartConflict) return
  const id = ++serial
  if (await flushCart() && current(id) && !state.cartConflict) batch.value = true
}
// 先卸载匹配框，再打开配单，避免两个弹窗争抢焦点。未选行继续保留在当前清单。
async function finish(rows = [], workflow = false) {
  if (!active() || (!batch.value && !match.value) || busy.value || state.cartConflict || !state.cartReady) return
  for (const {i,part} of rows) selectPart(state.cart[i],part)
  close()
  const id = serial
  if (rows.length) {
    markCart()
    if (!await flushCart() || !current(id)) return
    if (!workflow) toast("已填入 "+rows.length+" 行料号，请复核采购清单")
  }
  if (!workflow) return
  await nextTick()
  if (current(id) && !busy.value && !state.cartConflict && state.cart.length) emit("workflow")
}
</script>

<template>
  <StudioBatch v-if="batch" @close="close" @apply="finish"/>
  <Modal v-if="match" wide @close="close">
    <div class="row-title"><h3>匹配采购料号</h3><button class="iconbtn" @click="close" aria-label="关闭料号匹配">×</button></div>
    <p class="hint">需求 {{[match.it.name,partText(match.it),match.it.qty+" 件"].filter(Boolean).join(" · ")}}。仅查本机目录和核价缓存，价格与库存供参考。</p>
    <form class="actions lookup-form" @submit.prevent="lookup(match.it)">
      <input v-model.trim="match.q" required class="grow" placeholder="型号或 C 编码" aria-label="查找工作台物料" data-initial-focus @input="clearSearch">
      <button class="btn" :disabled="!!busy||!match.q">{{busy?"查询中…":"搜索"}}</button>
    </form>
    <div class="pick-list lookup-results" :aria-busy="!!busy">
      <button v-for="p in match.rows" :key="p.code" :disabled="p.fit.rank===2||!!busy||state.cartConflict" @click="choose(p)">
        <span><b>{{p.model}} · {{p.code}}</b><MatchSource :part="p"/>
        <small>{{[p.brand,p.package,p.name||p.category].filter(Boolean).join(' · ')}}</small>
        <small :class="p.fit.rank===0?'good':p.fit.rank===2?'bad':'warn'">{{p.fit.note}} · {{p.fit.planned==null?"无法估算":"预计配 "+p.fit.planned+" 件"}}</small></span>
        <span>起购 {{p.minBuy||"未知"}} · 倍数 {{p.quantityMultiple||"—"}}<small>库存 {{p.stock??"未知"}} · {{p.unit==null?"单价未知":"¥"+p.unit+" / 件"}}</small></span>
      </button>
    </div>
    <p v-if="match.error" role="alert" class="warn">{{match.error}}</p>
    <p v-else-if="match.searched&&!match.rows.length" role="status">本机未找到对应料号，可换用完整型号或 C 编码。</p>
    <div class="modal-actions lookup-foot">
      <small v-if="state.cartConflict" class="warn">采购清单已变化，请关闭后重新读取。</small>
      <small v-else-if="hasCached">库外料号可用于智能配单，无法直接提交到 PartsStudio。</small>
      <small v-else>在智能配单中可按清单型号补码、联网核价。</small>
      <button class="btn btn-sm" :disabled="!!busy||state.cartConflict" @click="finish([],true)">转到 BOM 智能配单</button>
    </div>
  </Modal>
  <Modal v-if="found" wide @close="close">
    <div class="row-title"><h3>淘宝比价 · {{found.it.name}}</h3><button class="iconbtn" @click="close" aria-label="关闭淘宝比价">×</button></div>
    <p class="hint">{{found.note}}</p><div class="line" v-for="(g,j) in found.items.slice(0,8)" :key="j"><b>¥{{g.price}}</b><span class="spacer">{{g.title}}<small>{{g.shop}} · {{g.sales}}</small></span></div>
    <p v-if="!found.items.length" class="blank">未找到商品</p>
    <div class="modal-actions"><button class="btn" @click="tb(found.it,true)">在淘宝打开</button></div>
  </Modal>
</template>

<style scoped>
.lookup-form {margin-bottom:12px}
.lookup-form input {flex:1 1 140px}
.lookup-results {overflow-wrap:anywhere; overscroll-behavior:contain}
.lookup-foot {align-items:center}
.lookup-foot small {flex:1 1 230px; overflow-wrap:anywhere}
@media (max-width:480px) {
  .lookup-foot button {flex:1 1 100%}
}
</style>
