<script setup>
import { computed, ref, watch } from "vue"
import { number, stamp } from "../../../flows.js"
import { money } from "../../../market.js"
import SheetExport from "../../../components/SheetExport.vue"
import CouponAdjustments from "./CouponAdjustments.vue"
import { net } from "./reviewSummary.js"

const props = defineProps({ sheet:Object, file:File, batches:Map, pending:Boolean, adjustmentError:String,
  excluded:Array, changed:Number })
const emit = defineEmits(["adjust", "batch", "apply", "undo"])
const labels = {quote:"只算已领券", simulation:"假设领到指定公开券"}
const mode = ref("quote")
const quote = computed(() => props.sheet[mode.value])
const options = computed(() => props.sheet.simulation ? ["quote", "simulation"] : ["quote"])
const details = computed(() =>
  (mode.value === "quote" ? props.sheet.heldCouponDetails : props.sheet.couponDetails) || [])
const heldIds = computed(() => new Set(props.sheet.quote.batches.flatMap(b => b.applied.map(c => c.id))))
const actual = computed(() => quote.value.batches.reduce((sum, b) => sum + b.actual, 0))
const priced = computed(() => quote.value.subtotalCents > 0)
const budget = q => priced.value || props.sheet.externalCents ? money(q.payCents + props.sheet.externalCents) : "待核价"

// 回退未领券后，原来的模拟方案可能已不存在。
watch(() => props.sheet.simulation, simulation => {
  if (!simulation) mode.value = "quote"
})
</script>

<template>
  <p class="notice" v-if="sheet.stale&&details.length">本机活动记录过期或不可用。请在「立创领券」刷新后重新选表复核。</p>
  <section class="plan" v-if="quote?.batches.length||details.length">
    <div class="row-title">
      <h3>商城采购 <small><template v-if="changed">上次计算 · </template>{{quote.batches.length}} 批 · 拟购 {{number(actual)}} 件</small></h3>
      <span v-if="quote.extraQty" class="warn">比无券量多购 {{number(quote.extraQty)}} 件</span>
    </div>
    <p v-if="quote.complete===false" class="warn">金额未核全。缺价行不计入，部分异常行仅计表内金额，未参与抵扣。</p>
    <div class="comparison" role="group" aria-label="选择核价方案">
      <button v-for="key in options" :key="key" :aria-pressed="mode===key" :aria-label="labels[key]"
        :aria-description="(priced?'券后 '+money(sheet[key].payCents):'待核价')+'，'+net(sheet[key].netSavingCents)+'，含外购已知合计 '+budget(sheet[key])"
        :disabled="options.length===1" @click="mode=key">
        <span class="method">{{labels[key]}}</span>
        <span><small>折后小计</small>{{priced?money(sheet[key].subtotalCents):'—'}}</span>
        <span><small>券抵扣</small>{{priced?money(sheet[key].discountCents):'—'}}</span>
        <span class="pay"><small>{{quote.complete?'预计券后':'已知部分券后'}}</small><b>{{priced?money(sheet[key].payCents):'待核价'}}</b></span>
        <span :class="{warn:sheet[key].netSavingCents<0,good:sheet[key].netSavingCents>0}">
          <small>相比无券量</small>{{net(sheet[key].netSavingCents)}}
        </span>
        <span class="budget"><small>含外购已知合计</small>{{budget(sheet[key])}}</span>
      </button>
    </div>
    <p v-if="mode==='simulation'" class="warn" role="status">假设已领到表中指定的公开券。领取资格和余量尚未核实，未修改持券记录。</p>
    <p v-if="quote.baseCents==null" class="warn">缺少可核实的无券报价，无法判断凑量后能否省钱。</p>
    <p v-else-if="quote.complete">按无券量采购需 {{money(quote.baseCents)}}。<template v-if="quote.extraCents&&quote.extraQty">按表内拟购量计算，券前支出{{quote.extraCents<0?'减少':'增加'}} {{money(Math.abs(quote.extraCents))}}。</template></p>
    <small>合计包含外购已知金额，不含运费、库存取用和待询项。{{sheet.fetchedAt?'活动记录 '+stamp(sheet.fetchedAt)+'，持券变化后请重新选表。':''}}</small>
    <p v-if="!quote.withinBindingLimit" class="warn">超出绑定订单批次上限，请另核运费。</p>
    <p v-else-if="quote.complete&&!quote.reachesShippingAmount" class="warn">单批均未达到免邮金额条件，请另核运费。</p>
    <CouponAdjustments :sheet="sheet" :quote="quote" :details="details" :held-ids="heldIds"
      :pending="pending" :adjustment-error="adjustmentError" :excluded="excluded" :changed="changed"
      @adjust="emit('adjust',$event)" @apply="emit('apply')" @undo="emit('undo')"/>
    <div class="row-title batch-heading"><h3>分批核对</h3><span>{{labels[mode]}}</span></div>
    <section v-for="b in quote.batches" :key="b.name" class="batch">
      <div class="batch-summary">
        <button class="link" @click="emit('batch',b.name)">{{b.name}} · {{b.rowCount}} 行 ↘</button>
        <span>{{number(b.actual)}} 件</span>
        <span>折后 {{b.subtotalCents?money(b.subtotalCents):'—'}}</span><span>抵扣 {{b.subtotalCents?money(b.discountCents):'—'}}</span>
        <b>券后 {{b.subtotalCents?money(b.payCents):'待核价'}}</b>
      </div>
      <small v-for="c in b.applied" :key="c.id" class="applied">
        {{c.brand}} · 券号 {{c.id}}<span class="warn" v-if="mode==='simulation'&&!heldIds.has(c.id)"> · 待领取</span>
        · 计券 {{money(c.subtotalCents)}} / 满 {{money(c.thresholdCents)}} · 抵扣 {{money(c.savingCents)}}
      </small>
      <small v-for="(text,i) in b.warnings" :key="i" class="warn">{{text}}</small>
      <SheetExport :sheet="sheet" :batch="b" :batch-rows="batches.get(b.name)" :file="file" :disabled="pending || !!changed"/>
    </section>
  </section>
  <p v-else class="notice">本表没有可核价的商城商品。请查看下方去向和待核事项。</p>
</template>

<style scoped>
.plan {margin-top:20px}
.comparison {margin:12px 0; border-block:var(--bd)}
.comparison button {width:100%; display:grid; gap:7px 14px; align-items:center; grid-template-columns:1.5fr repeat(5,minmax(0,1fr)); padding:12px 16px; text-align:right;
  font-size:var(--fs-base); font-weight:600; font-variant-numeric:tabular-nums}
.comparison button+button {border-top:var(--separator)}
.comparison .method {text-align:left; font-size:var(--fs-sm)}
.comparison button:enabled .method::before {content:""; display:inline-block; height:13px; width:13px; border:var(--bd); border-radius:50%; margin:0 8px -2px 0}
.comparison button[aria-pressed=true] .method::before {border:4px solid var(--signal)}
.comparison button[aria-pressed=true] {background:var(--accent-soft)}
.comparison button:enabled:hover {box-shadow:inset 3px 0 var(--signal)}
.comparison button:disabled {opacity:1; cursor:default}
.comparison small,.batch small {display:block}
.pay b {font:650 calc(21px * var(--scale))/1.4 var(--num);color:var(--ink)}
.batch-heading {margin-top:16px; color:var(--text-2); border-bottom:var(--bd); padding-block:6px}
.batch {padding:10px 0; border-bottom:var(--separator)}
.batch-summary {display:grid; align-items:baseline; grid-template-columns:minmax(0,1.6fr) repeat(4,minmax(0,1fr)); text-align:right; gap:5px 18px}
.batch-summary .link {white-space:normal; overflow-wrap:anywhere}
.batch small {margin-top:4px}
.batch .batch-output {margin-top:8px}
@container purchase (max-width:800px){
 .comparison button {grid-template-columns:repeat(5,minmax(0,1fr)); padding:12px; gap:5px 12px; text-align:left}
 .comparison .method {grid-column:1/-1}
 .batch-summary {grid-template-columns:repeat(2,minmax(0,1fr)); gap:3px 12px; font-size:var(--fs-xs)}
 .batch-summary .link {grid-column:1/-1}
 .batch-summary>:nth-child(even) {text-align:left}
 .batch-summary>b {font-size:var(--fs-base)}
}
@container purchase (max-width:530px){
 .comparison button {grid-template-columns:repeat(2,minmax(0,1fr))}
 .comparison button span:nth-child(odd):not(.method) {text-align:right}
 .comparison .budget {grid-column:1/-1; display:flex; justify-content:space-between; align-items:center; padding-top:6px; border-top:var(--bd)}
}
@media(prefers-reduced-motion:no-preference){
 .comparison button {transition:background-color .14s,border-color .14s}
}
</style>
