<script setup>
import { computed } from "vue"
import { number } from "../../../flows.js"
import { money } from "../../../market.js"
import { net } from "./reviewSummary.js"
import CouponDraftActions from "../CouponDraftActions.vue"

const props = defineProps({
  sheet:Object, quote:Object, details:Array, heldIds:Set, pending:Boolean, adjustmentError:String,
  excluded:Array, changed:Number,
})
const emit = defineEmits(["adjust", "apply", "undo"])
const status = {held:"已领抵扣", simulated:"假设领券", excluded:"已回退", unavailable:"未抵扣"}
const firstLoss = computed(() => props.quote.scenarios.find(s => s.lost.length))
const reverses = computed(() => props.quote.scenarios.find(s => s.lost.length && s.netSavingCents < 0))

const coupons = computed(() => {
  const excluded = new Set(props.excluded), applied = new Set(props.sheet.excludedIds), blocked = new Set(props.sheet.blockedIds)
  const low = new Set(props.quote.lighter?.ids)
  return props.details.map(c => ({
    ...c, active:!excluded.has(c.id), modified:excluded.has(c.id) !== applied.has(c.id),
    blocked:blocked.has(c.id), low:low.has(c.id),
  }))
})
const unclaimed = computed(() => coupons.value.filter(c => !props.heldIds.has(c.id)))

function difference(cents) {
  if (cents == null) return "差额待核实"
  return cents > 0 ? "多付 " + money(cents) : cents < 0 ? "少付 " + money(-cents) : "金额持平"
}

function toggle(coupon) {
  const ids = props.excluded
  emit("adjust", coupon.active ? [...ids, coupon.id] : ids.filter(id => id !== coupon.id))
}
</script>

<template>
  <section v-if="coupons.length" class="coupon-plan" :aria-busy="pending">
    <div class="actions">
      <b>拟用券与购量</b>
      <small>可一次调整多张券。应用后，取消勾选的券按无券量复核。</small>
      <button class="link" :disabled="pending||!unclaimed.some(c=>c.active)" @click="emit('adjust',[...excluded,...unclaimed.map(c=>c.id)])">仅保留可抵的已领券</button>
      <button class="link" v-if="excluded.length || sheet.blockedIds.length" :disabled="pending" @click="emit('adjust',null)">恢复原表</button>
    </div>
    <div class="coupon-list">
      <label v-for="c in coupons" :key="c.id" :class="{warn:c.blocked,low:c.low,changed:c.modified}">
        <input type="checkbox" :checked="c.active" :disabled="pending" :aria-label="'拟用券 '+c.id"
          :aria-description="[c.brand,c.modified?'待计算':status[c.status],c.extraQty==null?'增购量未知':'多购 '+number(c.extraQty)+' 件',net(c.netSavingCents)].join('，')" @change="toggle(c)">
        <span><strong>{{c.brand}}</strong> <span class="coupon-state">#{{c.id}} · {{c.modified ? (c.active?'待恢复':'待取消') : c.blocked?'未回退':status[c.status]}}</span>
          <small>{{c.modified?'上次计算 · ':c.active?'':'原方案 · '}}{{c.extraQty==null?'增购量未知':c.extraQty?'多购 '+number(c.extraQty)+' 件':'未增购'}}
            <template v-if="c.status!=='unavailable'&&c.netSavingCents!=null"> · {{net(c.netSavingCents)}}</template>
            <template v-else-if="c.status==='unavailable'&&c.active&&c.extraQty"> · 未计优惠</template>
          </small>
        </span>
      </label>
    </div>
    <div class="lighter actions" v-if="quote.lighter">
      <span>{{quote.lighter.ids.length}} 张券每张净省不超过 ¥1。取消后少买 <b>{{number(quote.lighter.fewer)}} 件</b>，{{difference(quote.lighter.deltaCents)}}。<span v-if="quote.lighter.checkShipping" class="warn">回退后需另核运费。</span></span>
      <button class="link" :disabled="pending || quote.lighter.ids.every(id=>excluded.includes(id))" @click="emit('adjust',[...excluded,...quote.lighter.ids])">取消小额凑单</button>
    </div>
    <CouponDraftActions v-if="changed" :count="changed" :pending="pending" :error="adjustmentError"
      @apply="emit('apply')" @undo="emit('undo')"/>
    <p v-if="sheet.blockedIds.length" role="alert" class="warn">券号 {{sheet.blockedIds.join('、')}} 的无券量、单价或库存待核，回退金额未知。已保留这些券的原方案，请查看需核对行。</p>
    <p v-if="sheet.excludedIds.length" role="status" class="delta">已取消 {{sheet.excludedIds.length}} 张 · {{sheet.changedQty?'比原表'+(sheet.changedQty>0?'少购 ':'多购 ')+number(Math.abs(sheet.changedQty))+' 件':'购量不变'}} · 按已领券比较，{{difference(sheet.heldPayChangeCents)}}<template v-if="sheet.payChangeCents!==sheet.heldPayChangeCents"> · 假设指定券可领，{{difference(sheet.payChangeCents)}}</template></p>
  </section>
  <details v-if="quote.scenarios.length" class="price-drops" :class="{loss:firstLoss}">
    <summary>
      <template v-if="reverses">再降 {{reverses.dropPercent}}% 会少用 {{reverses.lost.length}} 张券，较同降幅无券量多付 {{money(-reverses.netSavingCents)}}</template>
      <template v-else-if="firstLoss">再降 {{firstLoss.dropPercent}}% 会少用 {{firstLoss.lost.length}} 张券，预计券后 {{money(firstLoss.payCents)}}
        <template v-if="firstLoss.payCents>quote.payCents">，反而多付 {{money(firstLoss.payCents-quote.payCents)}}</template>
      </template>
      <template v-else>降价模拟{{quote.discountCents?' · 未发现失券':''}}</template>
    </summary>
    <div v-for="s in quote.scenarios" :key="s.dropPercent">
      <b>降 {{s.dropPercent}}%</b><span>券后 {{money(s.payCents)}}</span>
      <span v-if="s.netSavingCents!=null" :class="{warn:s.netSavingCents<0}">较同降幅无券量{{net(s.netSavingCents)}}</span>
      <span v-if="s.lost.length" class="warn">{{s.lost.map(c=>(c.brand||'券')+' '+c.id+' 差 '+money(c.gapCents)).join('、')}}</span>
      <small v-else>未失券</small>
      <div class="rollback" v-if="s.rollbackIds?.length">
        <span>按此降幅，回退 {{s.rollbackIds.length}} 张失券的增购量可少买 {{number(s.rollbackQty)}} 件，再省 {{money(s.rollbackSavingCents)}}。</span>
        <button class="link" :disabled="pending"
          :aria-label="'按降价 '+s.dropPercent+'% 的失券情况回退增购量'"
          @click="emit('adjust',[...excluded,...s.rollbackIds])">回退增购量</button>
        <small>只调整数量，汇总仍按表内单价计算。</small>
      </div>
    </div>
  </details>
</template>

<style scoped>
.coupon-plan,.price-drops {margin-top:16px}
.coupon-plan {padding:12px 16px; border-radius:8px; background:var(--surface-2)}
.coupon-plan .link:first-of-type {margin-left:auto}
.coupon-list {display:grid; grid-template-columns:repeat(auto-fit,minmax(min(244px,100%),1fr)); gap:6px 16px; margin-top:10px}
.coupon-list small {display:block; font-variant-numeric:tabular-nums}
.coupon-list strong {font-weight:600}
.coupon-list .coupon-state {display:inline-block; color:var(--text-2); font-weight:400; font-size:var(--fs-xs)}
.coupon-list label {display:flex; gap:8px; align-items:flex-start; cursor:pointer; padding:5px 4px; border-radius:6px; min-height:28px; white-space:normal}
.coupon-list input {flex-shrink:0; margin-top:3px}
.coupon-list label:hover {background:var(--row-hover)}
.coupon-list label.changed {background:var(--accent-soft)}
.coupon-list label.changed .coupon-state {color:var(--ink)}
.coupon-plan .coupon-draft {border-top:var(--separator); margin-top:10px; padding-top:10px}
.coupon-list label:has(:disabled) {cursor:progress}
.coupon-list label:not(:has(:checked)) {color:var(--text-2)}
.coupon-list label.low small {color:var(--warn)}
.lighter {margin-top:10px; border-top:var(--separator); padding:10px 4px 0}
.lighter span {min-width:0}
.lighter .link {flex-shrink:0}
.coupon-plan .delta {font-weight:600; color:var(--ink); margin-bottom:0}
.price-drops.loss summary {color:var(--warn)}
.price-drops>div {display:flex; flex-wrap:wrap; gap:4px 20px; padding:5px 0}
.price-drops>div b {min-width:4em}
.rollback {width:100%; display:flex; flex-wrap:wrap; align-items:baseline; gap:4px 12px; padding:5px 0}
@container purchase (max-width:530px){
 .coupon-plan {padding-inline:10px}
 .coupon-plan .link:first-of-type {margin:0}
}
</style>
