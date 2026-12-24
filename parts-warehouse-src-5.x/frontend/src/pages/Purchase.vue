<script setup>
import { computed, nextTick, onActivated, ref, watch } from "vue"
import { get } from "../api.js"
import { state, route, ui, toast } from "../state.js"
import { loadCart } from "../services/cart.js"
import { checkStudio, linkError, studio } from "../services/studio.js"
import { useActiveLoad } from "../composables/useActiveLoad.js"
import { useProposal } from "../features/purchase/proposal.js"
import { useReceiptOrders } from "../features/purchase/useReceiptOrders.js"
import CartEditor from "../features/purchase/CartEditor.vue"
import ProposalReview from "../features/purchase/ProposalReview.vue"
import PurchaseReview from "../components/PurchaseReview.vue"
import StagePreview from "../features/purchase/StagePreview.vue"
import StudioReceipts from "../features/purchase/StudioReceipts.vue"
import WorkflowReceipts from "../features/purchase/WorkflowReceipts.vue"

const tab = ref("cart"), receiveMode = ref("workflow"), name = ref("")
const status = ref(null), busy = ref("")
const project = ref(""), stage = ref(null), removed = ref(null), cartError = ref("")
const editor = ref(null), receipts = ref(null), studioGeneration = ref(0)
const profile = state.profileVersion
const active = () => state.profileVersion === profile && route.page === "purchase"
const net = computed(() => studio.value ? "已连接" : busy.value === "status" ? "连接中…" : "未连接")
const source = useReceiptOrders(busy)
const { orders } = source
const proposal = useProposal({busy, name, studio, active, onStage})
const { review, autoTopup } = proposal

function settings() {
  ui.settingsTab = "studio"
  ui.settingsOpen = true
}
function resetStudio() {
  studioGeneration.value++
  proposal.reset()
  editor.value?.closeLookup()
  stage.value = null
  project.value = ""
  if (tab.value === "stage") tab.value = "cart"
}
function onStage(result, estimate = null) {
  stage.value = {...result,estimate}
  project.value = result.project
  studioGeneration.value++
  if (active()) tab.value = "stage"
}
function onSavedOrder(order) {
  source.saved(order)
  receiveMode.value = "workflow"
  tab.value = "receive"
}
async function uploadBom() {
  tab.value = "cart"
  await nextTick()
  if (active()) editor.value?.openFile()
}
async function readCart(reload = false) {
  cartError.value = ""
  if (!await loadCart(reload)) cartError.value = "采购清单读取失败，请重试。"
}
watch(() => state.cart, () => { removed.value = null })

// 同目录重连保留草稿。短暂断线时记住原连接，恢复到另一个项目库才清理旧方案。
let lastConnection = studio.value?.connection
watch([() => state.settings?.studio_dir, () => studio.value?.connection], ([path, id], [old]) => {
  if (state.profileVersion !== profile) return
  const moved = old !== undefined && old !== path
  if (moved || (lastConnection && id && lastConnection !== id)) resetStudio()
  if (id || moved) lastConnection = id
  if (moved && active() && !studio.value) Promise.resolve(connecting).then(() => connect())
})
let connecting
function connect() {
  if (connecting) return connecting
  if (busy.value || !active()) return
  busy.value = "status"
  connecting = checkStudio().catch(() => { /* 连接提示由 linkError 显示。 */ }).finally(() => {
    busy.value = ""
    connecting = null
  })
  return connecting
}
useActiveLoad([], async (_, previous, current) => {
  try {
    const result = await get("/api/taobao/status", null, {quiet:true})
    if (current()) status.value = result
  } catch { return false }
}, {enabled: () => tab.value === "cart"})

function takeLabel() {
  if (!active() || !route.cartLabel) return
  name.value = route.cartLabel
  route.cartLabel = ""
  tab.value = "cart"
}
async function reviewCovered(codes) {
  if (!codes?.length || !active()) return
  if (!studio.value) await connect()
  if (!active() || tab.value !== "cart") return
  if (!studio.value) return toast("请先连接 PartsStudio 后再提交已核项","error")
  return proposal.reviewCart(codes)
}
function takeCovered() {
  if (!active() || busy.value || !route.stageCovered?.length || !state.cartReady) return
  const codes = route.stageCovered
  route.stageCovered = null
  tab.value = "cart"
  reviewCovered(codes)
}
async function takeWorkflow() {
  if (!active() || busy.value || !route.openWorkflow || !state.cartReady) return
  route.openWorkflow = false
  tab.value = "cart"
  await nextTick()
  if (active()) editor.value?.openCart()
}
function takePurchaseTab() {
  if (!active() || !route.purchaseTab) return
  const next = route.purchaseTab
  route.purchaseTab = ""
  if (["cart", "sheets", "receive"].includes(next)) tab.value = next
}
watch(() => route.cartLabel, takeLabel)
watch([() => route.stageCovered, busy], takeCovered)
watch([() => route.openWorkflow, () => state.cartReady, busy], takeWorkflow)
watch(() => route.purchaseTab, takePurchaseTab)
onActivated(async () => {
  takePurchaseTab()
  takeLabel()
  await readCart()
  if (!active()) return
  if (!studio.value) await connect()
  takeCovered()
  await takeWorkflow()
  receipts.value?.refreshPending()
})
const studioVisible = computed(() => tab.value === "receive" && receiveMode.value === "studio")
watch(studioVisible, async visible => {
  if (!visible || !active()) return
  await connect()
  receipts.value?.refreshPending()
})
// 切走时使尚未返回的试算失效，已确认提交的写操作仍需完成。
watch(tab, (_, previous) => {
  if (previous !== "cart") return
  proposal.close()
  editor.value?.closeLookup()
}, {flush:"sync"})
</script>
<template>
<section class="purchase-page">
  <div class="page-title">
    <div><h1>采购与收货</h1><p>{{tab==='sheets'?'导入立创导出的实价报价表，按真实折后单价二轮核对掉券风险与补差，无需连接 PartsStudio。':tab==='receive'?'采购到货后按实际数量分批入库，自动记账本并支持撤回。':'整理待买料号，用「智能配单」0 Token 初算平替与分批用券；导入立创后可到「采购表复核」按真实折后价补差。'}}</p></div>
    <button v-if="tab!=='sheets'" class="btn" @click="settings" title="工作台连接设置" :disabled="!!busy">
      <span :class="['live-dot',{muted:!studio}]"></span>PartsStudio · {{net}}<template v-if="studio?.release?.build"> · b{{studio.release.build}}</template>
      <svg class="ic ic-sm"><use href="#i-sliders"/></svg>
    </button>
  </div>
  <div v-if="tab!=='sheets'&&linkError&&busy!=='status'" class="notice">{{linkError}} <button class="link" @click="settings">设置连接</button> <button class="link" @click="connect()">重试</button></div>
  <div v-else-if="tab!=='sheets'&&studio?.catalogMismatch" class="notice">当前商品库与安装包所附版本不同，请核对更新记录。 <button class="link" @click="settings">查看版本</button></div>
  <div class="tabbar" role="group" aria-label="采购视图">
    <button :class="{current:tab==='cart'}" :aria-pressed="tab==='cart'" @click="tab='cart'">采购清单 <em>{{state.cart.length}}</em></button>
    <button :class="{current:tab==='sheets'}" :aria-pressed="tab==='sheets'" @click="tab='sheets'">采购表复核</button>
    <button v-if="stage" :class="{current:tab==='stage'}" :aria-pressed="tab==='stage'" @click="tab='stage'">方案预览</button>
    <button :class="{current:tab==='receive'}" :aria-pressed="tab==='receive'" aria-label="收货入库" @click="tab='receive'">收货入库 <em v-if="orders.length">{{orders.length}}</em></button>
  </div>
  <PurchaseReview v-show="tab==='sheets'"/>
  <CartEditor v-if="tab==='cart'" ref="editor" v-model:busy="busy" v-model:name="name" v-model:removed="removed"
    :studio="studio" :status="status" :cart-error="cartError" @reload="readCart(true)"
    @review="proposal.reviewCart()" @covered="reviewCovered" @staged="onStage" @saved-order="onSavedOrder"/>
  <StagePreview v-if="tab==='stage'&&stage" :stage="stage" :studio="studio"/>
  <div v-if="tab==='receive'" class="mode-seg receipt-sources" role="group" aria-label="收货来源">
    <button :class="{active:receiveMode==='workflow'}" :aria-pressed="receiveMode==='workflow'" @click="receiveMode='workflow'">智能配单实收 ({{orders.length}})</button>
    <button :class="{active:receiveMode==='studio'}" :aria-pressed="receiveMode==='studio'" @click="receiveMode='studio'">PartsStudio 项目收货</button>
  </div>
  <WorkflowReceipts v-if="tab==='receive' && receiveMode==='workflow'" :source="source" :busy="busy" @upload="uploadBom"/>
  <StudioReceipts ref="receipts" :key="studioGeneration" :active="studioVisible" :studio="studio"
    v-model:busy="busy" v-model:project="project" @connect="connect()"/>
  <ProposalReview v-if="review" v-model="review" v-model:auto-topup="autoTopup" :busy="busy" @close="proposal.close"
    @submit="proposal.submit" @covered="proposal.coveredOnly" @topup="proposal.topup"/>
</section>
</template>
<style scoped>
.receipt-sources { margin-bottom:12px; max-width:100%; flex-wrap:wrap }
</style>
