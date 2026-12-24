<script setup>
import { computed, nextTick, onBeforeUnmount, onDeactivated, ref, shallowRef, watch } from "vue"
import { openPath, post } from "../api.js"
import { applyTopupToCart, flushCart, loadCart, number } from "../flows.js"
import { money, purchaseTotals, topupRisk } from "../market.js"
import { go, state } from "../state.js"
import Modal from "./Modal.vue"

defineProps({ disabled:Boolean, compact:Boolean, highlight:Boolean })
const emit = defineEmits(["cartReloaded", "stageCovered"])
const open = ref(false), pending = ref(""), error = ref(""), exported = ref(0), exportedExcluded = ref(0)
const plan = shallowRef(null), assumed = ref(false), showAll = ref(false), heading = ref(null)
const quote = computed(() => assumed.value ? plan.value?.simulation : plan.value?.quote)
const scenario = computed(() => quote.value?.scenarios.find(s => s.dropPercent === quote.value.dropPercent))
const topups = computed(() => showAll.value ? quote.value?.topups : quote.value?.topups.slice(0,3))
const brandCombos = computed(() => quote.value?.brandCombos || [])
const isHighExtra = row => (row.extra || 0) >= 50 || ((row.requested || 0) > 0 && (row.extra || 0) >= row.requested * 3)
const sortedLines = computed(() => [...(quote.value?.lines || [])].sort((a, b) => (b.extra || 0) - (a.extra || 0)))
const products = computed(() => new Map(quote.value?.lines.map(row => [row.code,row])))
const totals = computed(() => purchaseTotals(quote.value?.lines))
const warnings = computed(() => quote.value?.lines.filter(x => x.review.length).length)
const held = computed(() => new Set(plan.value?.quote?.opportunities.filter(c => c.mark==="held").map(c => c.key)))
const changed = "清单或报价来源已变化，请重新核价。"
const fingerprint = () => JSON.stringify([state.cart,state.settings?.studio_dir])
let serial = 0, snapshot = ""
const matches = version => !state.cartDirty && !state.cartConflict &&
  version === state.cartVersion && snapshot === fingerprint()
const outdated = computed(() => !!plan.value && !matches(plan.value.version))
const reasons = computed(() => {
  const counts = new Map()
  for (const row of plan.value?.excluded || []) counts.set(row.error,(counts.get(row.error)||0)+1)
  return [...counts].sort((a,b) => b[1]-a[1])
})
function close() {
  serial++
  open.value = assumed.value = showAll.value = false
  pending.value = error.value = snapshot = ""
  plan.value = null
  exported.value = 0
  exportedExcluded.value = 0
}
watch(() => state.profileVersion, close)
onDeactivated(close)
onBeforeUnmount(close)

async function price() {
  if (pending.value) return
  const id = ++serial
  pending.value = "price"
  error.value = ""
  exported.value = 0
  exportedExcluded.value = 0
  plan.value = null
  assumed.value = showAll.value = false
  try {
    if (!await flushCart() || state.cartConflict || state.cartDirty)
      throw Error("采购清单尚未保存，请先回采购页核对。")
    if (id !== serial) return
    // 重试时同步另一窗口已经保存的版本，不覆盖本页尚未保存的输入。
    const previous = state.cartVersion
    if (open.value && !await loadCart(true)) throw Error("暂时无法重新读取采购清单。")
    if (id !== serial) return
    open.value = true
    const version = state.cartVersion
    snapshot = fingerprint()
    const result = await post("/api/market/batch", {version}, {quiet:true})
    if (id !== serial) return
    if (result.plan.version !== version || !matches(version)) throw Error(changed)
    plan.value = result.plan
    if (previous !== version) emit("cartReloaded")
  } catch (e) {
    if (id !== serial) return
    open.value = true
    error.value = e.message
  } finally {
    if (id === serial) {
      pending.value = ""
      nextTick(() => heading.value?.focus())
    }
  }
}
async function exportBatch() {
  if (pending.value || outdated.value || !plan.value?.quote?.lines.length) return
  const id = ++serial
  pending.value = "export"
  exported.value = 0
  try {
    // 只提交已核批次的标识。模拟领券和凑单量均不改动实购物料。
    const {version,digest} = plan.value
    const result = await post("/api/market/batch/export", {version,digest}, {quiet:true})
    if (id !== serial || outdated.value) return
    exported.value = result.count
    await openPath(result.path)
  } catch (e) {
    if (id !== serial) return
    plan.value = null
    error.value = e.message
  } finally {
    if (id === serial) pending.value = ""
  }
}
async function adoptTopup(x) {
  if (pending.value || outdated.value) return
  const ok = await applyTopupToCart(
    [{ code: x.code, actual: x.actual, extraQty: x.extraQty, model: products.value.get(x.code)?.model }],
    { note: `预计净省 ${money(x.reduceCents)}，采纳后将重新核价。` }
  )
  if (ok) {
    emit("cartReloaded")
    await price()
  }
}
async function adoptCombo(combo) {
  if (pending.value || outdated.value || !combo?.changes?.length) return
  const ok = await applyTopupToCart(
    combo.changes,
    { note: `${combo.coupon} · 预计净省 ${money(combo.reduceCents)}` }
  )
  if (ok) {
    emit("cartReloaded")
    await price()
  }
}
async function exportExcluded() {
  if (pending.value || outdated.value || !plan.value?.exportableExcludedCount) return
  const id = ++serial
  pending.value = "export-excluded"
  exportedExcluded.value = 0
  try {
    const {version,digest} = plan.value
    const result = await post("/api/market/batch/export-excluded", {version,digest}, {quiet:true})
    if (id !== serial || outdated.value) return
    exportedExcluded.value = result.count
    await openPath(result.path)
  } catch (e) {
    if (id !== serial) return
    error.value = e.message
  } finally {
    if (id === serial) pending.value = ""
  }
}
function submitCovered() {
  if (pending.value || outdated.value || !plan.value?.quote?.lines?.length) return
  const codes = plan.value.coveredCodes?.length
    ? [...plan.value.coveredCodes]
    : plan.value.quote.lines.map(x => x.code)
  close()
  if (state.page === "purchase") emit("stageCovered", codes)
  else {
    go("purchase", {stageCovered:codes})
  }
}
</script>

<template>
  <button class="btn" :class="{'btn-sm':compact,'btn-blue':highlight}" :disabled="disabled||!state.cartReady||state.cartConflict"
    :aria-busy="!open&&!!pending" @click="price">{{!open&&pending?'保存中…':'分开核价'}}</button>
  <Modal v-if="open" wide @close="pending!=='export'&&pending!=='export-excluded'&&close()">
    <header class="batch-head">
      <h3 tabindex="-1" ref="heading" data-initial-focus>分开核价</h3>
      <span v-if="plan&&!outdated">已核 {{number(plan.selectedRows)}} / {{number(plan.rowCount)}} 行
        <span v-if="plan.excluded.length"> · {{number(plan.excluded.length)}} 行待核，未计入金额</span>
      </span>
    </header>
    <div class="batch-body" :aria-busy="pending==='price'">
      <p v-if="pending==='price'" role="status">正在核对编码、起购量和历史报价…</p>
      <p v-else-if="error||outdated" role="alert" class="warn">{{error||changed}}</p>
      <template v-else-if="plan">
        <template v-if="quote">
          <div v-if="plan.simulation" class="mode-seg batch-mode" role="group" aria-label="用券方式">
            <button v-for="value in [false,true]" :key="String(value)" :class="{active:assumed===value}"
              :aria-pressed="assumed===value" :disabled="!!pending" @click="assumed=value;showAll=false">{{value?'假设领到公开券':'只算已领券'}}</button>
          </div>
          <dl class="batch-sums" aria-live="polite" aria-atomic="true">
            <div><dt>已核商品小计</dt><dd>{{money(quote.subtotalCents)}}</dd></div>
            <div><dt>{{assumed?'模拟抵扣':'已领抵扣'}} · {{quote.applied.length}} 张</dt><dd>{{money(quote.discountCents)}}</dd></div>
            <div><dt>{{assumed?'假设券后':'预计券后'}}</dt><dd>{{money(quote.payCents)}}</dd></div>
          </dl>
          <p class="batch-volume">
            已核需求 <b>{{number(totals.requested)}}</b> 件 · 实购 <b>{{number(totals.actual)}}</b> 件
            <span v-if="totals.extra" class="warn">按起购量和倍数多购 {{number(totals.extra)}} 件</span>
          </p>
          <p class="warn" v-if="assumed">公开券的领取资格和余量尚未核实，模拟不会更改持券记录。</p>
          <p class="warn" v-if="quote.staleCoupons">活动记录已过期或不可用，暂未抵扣。请在立创领券页刷新活动。</p>
          <p v-else-if="!assumed&&!quote.applied.length" class="hint">本批暂无符合条件的已领券。可在「立创领券」核实持券状态。</p>
          <small>按本批历史报价估算，未含运费。{{quote.reachesShippingAmount?'已达':'未达'}} {{money(quote.shippingThresholdCents)}} 免邮金额条件，资格以商城为准。</small>
          <section v-if="quote.applied.length" class="batch-section">
            <h4>{{assumed?'模拟用券':'本批用券'}}</h4>
            <div class="batch-row" v-for="c in quote.applied" :key="c.key">
              <div>{{c.name||c.brand}} <span class="warn" v-if="assumed&&!held.has(c.key)">待领取</span>
                <small>计券 {{money(c.subtotalCents)}} · 门槛 {{money(c.thresholdCents)}}
                  <span class="batch-margin" :class="{warn:!c.marginCents}"> · {{c.marginCents?'超出 '+money(c.marginCents):'刚好达标，降价可能失券'}}</span>
                </small>
              </div>
              <b class="good">−{{money(c.savingCents)}}</b>
            </div>
            <p v-if="scenario?.lost.length" class="warn">再降 {{scenario.dropPercent}}% 会少用 {{scenario.lost.length}} 张原券，券后预计 {{money(scenario.payCents)}}。</p>
            <small v-for="c in scenario?.lost" :key="c.key">{{c.name}} · {{c.reason}}{{c.gapCents?'，差 '+money(c.gapCents):''}}</small>
          </section>
          <p v-if="scenario?.shippingAtRisk" class="warn">再降 {{scenario.dropPercent}}% 将不满足免邮金额条件。</p>
          <section class="batch-section" v-if="topups.length||brandCombos.length">
            <h4>凑单建议 <small>每项单独比较，节省金额不能相加</small></h4>
            <div v-for="x in topups" :key="x.key+x.code" class="batch-row">
              <div>
                <b>{{x.code}} · 加 {{number(x.extraQty)}} 件</b>，共 {{number(x.actual)}} 件
                <small>{{[products.get(x.code)?.model,x.kind==='tier'?'进入更低单价阶梯':x.coupon].filter(Boolean).join(' · ')}}
                  <span v-if="assumed&&x.kind!=='tier'&&!held.has(x.key)" class="warn"> · 待领取</span>
                </small>
                <small>{{x.addCents<0?'商品小计减少':'增支'}} {{money(Math.abs(x.addCents))}} · 券后 {{money(x.payCents)}}
                  <span v-if="x.kind!=='tier'"> · {{x.marginCents?'超门槛 '+money(x.marginCents):'刚好达标'}}</span>
                </small>
                <small class="warn" v-if="x.priceRisk||x.simulatedGapCents">{{topupRisk(x,quote.dropPercent)}}</small>
                <small class="warn" v-if="x.lost?.length">少用 {{x.lost.length}} 张原券，已计入比较。</small>
                <small class="warn" v-if="x.shippingAtRisk">加量后低于免邮金额条件，请比较运费。</small>
              </div>
              <div class="batch-row-side">
                <b class="good">净省 {{money(x.reduceCents)}}</b>
                <button v-if="!assumed" class="btn btn-sm" :disabled="!!pending||outdated" @click="adoptTopup(x)">采纳到清单</button>
              </div>
            </div>
            <div v-for="combo in brandCombos" :key="'combo-'+combo.key" class="batch-row batch-combo">
              <div>
                <b>{{combo.brand}} 联合凑单 · {{combo.changes.length}} 行共加 {{number(combo.extraQty)}} 件</b>
                <small>{{combo.coupon}} · 增支 {{money(combo.addCents)}} · 券后 {{money(combo.payCents)}} · {{combo.marginCents?'超门槛 '+money(combo.marginCents):'刚好达标'}}</small>
                <small class="warn" v-if="combo.shippingAtRisk">加量后低于免邮金额条件，请比较运费。</small>
                <details class="combo-details">
                  <summary>查看 {{combo.changes.length}} 行补量明细</summary>
                  <div class="combo-line" v-for="ch in combo.changes" :key="ch.code">
                    <span>{{ch.code}}</span>
                    <span>{{number(ch.before)}} → <b>{{number(ch.actual)}}</b> (+{{number(ch.extraQty)}})</span>
                  </div>
                </details>
              </div>
              <div class="batch-row-side">
                <b class="good">净省 {{money(combo.reduceCents)}}</b>
                <button v-if="!assumed" class="btn btn-sm btn-blue" :disabled="!!pending||outdated" @click="adoptCombo(combo)">采纳组合补量</button>
              </div>
            </div>
            <button v-if="quote.topups.length>3" class="link" :aria-expanded="showAll" @click="showAll=!showAll">{{showAll?'收起建议':'查看全部 '+quote.topups.length+' 项'}}</button>
          </section>
          <details class="batch-section">
            <summary>已核商品 · {{number(quote.lines.length)}} 种料号，实购 {{number(totals.actual)}} 件<span v-if="warnings" class="warn"> · {{warnings}} 项需复核</span></summary>
            <div class="batch-row" v-for="row in sortedLines" :key="row.code">
              <div><b>{{row.code}}</b> · {{row.model}} <span v-if="isHighExtra(row)" class="tag amber high-extra">高起购溢购</span>
                <small>{{[row.brand,row.package,row.bomEstimate?'BOM 折后估价':'历史报价',row.quotedAt?.slice(0,10)].filter(Boolean).join(' · ')}}</small>
                <small>需求 {{number(row.requested)}} · 起购 {{number(row.minimum)}} · 倍数 {{number(row.multiple)}}</small>
                <small class="warn" v-if="row.review.length">{{row.review.join('、')}}</small>
              </div>
              <div><b>{{money(row.amountCents)}}</b><small>实购 {{number(row.actual)}} 件</small><small v-if="row.extra" class="warn">多购 {{number(row.extra)}} 件</small></div>
            </div>
          </details>
        </template>
        <p v-else role="status">没有可单独核价的商品。请核对下方原因，补齐采购清单后再试。</p>
        <details v-if="plan.excluded.length" class="batch-section">
          <summary>未计入 · {{number(plan.excluded.length)}} 行待核</summary>
          <p class="batch-reasons"><span v-for="[reason,count] in reasons" :key="reason">{{reason}} × {{count}}</span></p>
          <div class="batch-row" v-for="row in plan.excluded" :key="row.line">
            <div>第 {{row.line}} 行 · {{row.name||row.code||'未填型号'}}<small>{{row.error}}</small></div>
            <div>{{row.code||'未填编码'}}<small>需求 {{row.qty??'—'}}</small></div>
          </div>
        </details>
      </template>
    </div>
    <div class="modal-actions batch-foot">
      <small v-if="plan?.quote&&!outdated">仅导出已核项的基础实购量。两列 Excel 可供立创复核，未含凑单量，未下单。<span v-if="exported" role="status">已导出 {{exported}} 种料号。</span><span v-if="exportedExcluded" role="status">已导出库外直购 {{exportedExcluded}} 种料号。</span></small>
      <button class="btn" :disabled="pending==='export'||pending==='export-excluded'" @click="close">关闭</button>
      <button class="btn" v-if="plan?.exportableExcludedCount>0&&!outdated" :disabled="!!pending" @click="exportExcluded">{{pending==='export-excluded'?'正在导出…':'导出库外直购 ('+plan.exportableExcludedCount+')'}}</button>
      <button class="btn" v-if="plan?.quote?.lines?.length&&!outdated" :disabled="!!pending" @click="submitCovered">仅提交已核项至 PartsStudio</button>
      <button class="btn btn-blue" v-if="error||outdated||plan&&!quote" :disabled="!!pending||state.cartConflict" @click="price">重新核价</button>
      <button class="btn btn-blue" v-else-if="plan?.quote" :disabled="!!pending" @click="exportBatch">{{pending==='export'?'正在导出…':'导出已核项'}}</button>
    </div>
  </Modal>
</template>

<style scoped>
:global(.modal.modal-lg:has(> .batch-head)) {display:flex; flex-direction:column; width:min(770px,95vw); max-height:calc(100dvh - 24px)}
.batch-head,.batch-foot,.batch-row,.batch-section h4,.batch-reasons {display:flex; align-items:center; gap:6px 16px; flex-wrap:wrap}
.batch-head {justify-content:space-between; margin-bottom:16px; color:var(--text-2); font-size:var(--fs-sm)}
.batch-head h3 {margin:0; outline:none; color:var(--text)}
.batch-body {overflow:auto; min-height:0; overscroll-behavior:contain; margin:-4px; padding:4px; overflow-wrap:anywhere;
  font-size:var(--fs-sm); line-height:1.65; font-variant-numeric:tabular-nums}
.batch-body p {margin:4px 0}
.batch-body small,.batch-foot small {display:block; color:var(--text-2); line-height:1.65}
.batch-mode {display:inline-flex; flex-wrap:wrap; gap:3px; max-width:100%; margin-bottom:12px}
.batch-mode button {min-height:32px}
.batch-sums {display:flex; gap:12px 32px; align-items:baseline; flex-wrap:wrap; margin:0 0 8px}
.batch-sums > div:last-child {margin-left:auto; text-align:right}
.batch-sums dt {color:var(--text-2)}
.batch-sums dd {font:600 calc(20px * var(--scale))/1.35 var(--num); margin:2px 0 0}
.batch-sums > div:last-child dd {font-size:calc(26px * var(--scale)); color:var(--ink)}
.batch-volume span {display:inline-block; margin-inline-start:6px}
.batch-body .warn {color:var(--warn)}
.batch-row .good {color:var(--positive)}
.batch-margin {display:inline-block}
.batch-section {padding-top:12px; margin-top:14px; border-top:var(--bd)}
.batch-section h4 {margin:0 0 4px; font-size:var(--fs-base)}
.batch-section summary {cursor:pointer; color:var(--ink); font-weight:550}
.batch-row {justify-content:space-between; align-items:baseline; padding:8px 0}
.batch-row+.batch-row {border-top:var(--separator)}
.batch-row>div:first-child {flex:1 1 175px; min-width:0}
.batch-row>:last-child {margin-left:auto; text-align:right}
.batch-row-side {display:flex; flex-direction:column; align-items:flex-end; gap:6px}
.combo-details {margin-top:6px; font-size:var(--fs-xs); color:var(--text-2)}
.combo-details summary {cursor:pointer; color:var(--ink); font-weight:500}
.combo-line {display:flex; justify-content:space-between; gap:12px; padding:3px 0; border-top:var(--separator)}
.high-extra {margin-left:6px; font-size:var(--fs-xs); vertical-align:middle}
.batch-reasons {color:var(--text-2); font-size:var(--fs-xs)}
.batch-foot {border-top:var(--bd); padding-top:14px; flex-shrink:0}
.batch-foot small {flex:1 1 280px}
.batch-foot [role=status] {color:var(--positive); display:block}
@media(max-width:540px){
  :global(.modal.modal-lg:has(> .batch-head)) {padding:16px}
  .batch-head {margin-bottom:10px}
  .batch-sums {gap:6px 16px}
  .batch-sums > div:last-child {flex:1 1 100%; display:flex; align-items:baseline; justify-content:space-between; text-align:left}
  .batch-sums dd {font-size:calc(17px * var(--scale))}
  .batch-row {column-gap:10px}
  .batch-foot small {flex-basis:100%}
  .batch-foot.modal-actions {margin-top:12px; padding-top:10px}
}
</style>
