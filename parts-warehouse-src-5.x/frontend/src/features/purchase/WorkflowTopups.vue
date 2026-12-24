<script setup>
import { computed } from "vue"
import { number } from "../../format.js"
import { money } from "../../market.js"

const props = defineProps({
  topups:{type:Array, required:true}, excluded:{type:Array, default:() => []}, disabled:Boolean,
  draft:{type:Array, required:true}, editing:Boolean,
})
const checked = defineModel({type:Boolean, required:true})
const emit = defineEmits(["toggle"])
const extra = computed(() => props.topups.reduce((sum, group) =>
  group.lines.reduce((n, line) => n + line.extraQty, sum), 0))
const cost = computed(() => props.topups.reduce((sum,g) => sum+g.extraCostCents, 0))
const saving = computed(() => props.topups.reduce((sum,g) => sum+g.netSaveCents, 0))
const skipped = computed(() => new Set(props.draft))
const small = computed(() => props.topups
  .filter(g => g.couponId && g.netSaveCents > 0 && g.netSaveCents <= 100)
  .map(g => String(g.couponId)))

function setSkipped(ids, skip) {
  for (const id of ids) if (skipped.value.has(String(id)) !== skip) emit("toggle",id)
}
</script>

<template>
  <section class="wf-topups" aria-label="凑单加量">
    <h4 v-if="topups.length">凑单多买 {{number(extra)}} 件
      <span v-if="Number.isFinite(cost) && Number.isFinite(saving)"> · 加购 {{money(cost)}} · 用券后预计净省 {{money(saving)}}</span>
    </h4>
    <p v-else-if="!excluded.length" class="wf-empty" role="status">按当前可用券和报价，无需额外凑单。</p>
    <div v-if="small.length > 1" class="wf-topup-head wf-bulk">
      <span>{{small.length}} 张券每张净省不超过 ¥1</span>
      <button class="link" :disabled="disabled || small.every(id => skipped.has(id))"
        @click="setSkipped(small,true)">排除小额凑单</button>
    </div>
    <div v-for="group in topups" :key="group.couponId || group.brand" class="wf-topup"
      :class="{changed:skipped.has(String(group.couponId))}">
      <div class="wf-topup-head">
        <b>{{group.brand}}<template v-if="group.couponId"> · 券 {{group.couponId}}</template></b>
        <template v-if="group.couponId">
          <span class="tag" :class="group.mark === 'held' ? 'green' : 'amber'">{{group.mark === 'held' ? '已领' : '未领试算'}}</span>
          <span v-if="skipped.has(String(group.couponId))" class="wf-risk">待排除</span>
          <button class="btn btn-sm" :disabled="disabled" :title="'券 '+group.couponId"
            @click="$emit('toggle',group.couponId)">{{skipped.has(String(group.couponId)) ? "撤销排除" : "排除凑单"}}</button>
        </template>
      </div>
      <div class="wf-topup-row" v-for="line in group.lines" :key="line.code">
        <span>{{line.code}} · {{line.model}}</span>
        <span>需求 {{number(line.requested)}} · 不凑单 {{number(line.before)}} → 实购 {{number(line.after)}}
          <b>多买 {{number(line.extraQty)}} 件</b></span>
      </div>
      <div v-if="group.couponId" class="wf-topup-balance">
        <span>加购成本 {{money(group.extraCostCents)}}</span>
        <span>与该品牌不凑单相比，{{group.mark === 'held' ? '用券后' : '领券后预计'}}<b
          :class="group.netSaveCents > 0 ? 'wf-saving' : 'wf-risk'">{{group.netSaveCents >= 0 ? '净省' : '多付'}} {{money(Math.abs(group.netSaveCents))}}</b></span>
      </div>
      <p v-else class="wf-risk">旧版方案缺少加购成本和净省明细，请先核对批次和券额。</p>
      <p v-if="group.couponId && group.mark !== 'held'" class="wf-risk">尚未确认领到这张券。若未领到或无法抵扣，仍需额外支付 {{money(group.extraCostCents)}} 的加购货款。</p>
    </div>
    <label v-if="topups.length" class="wf-topup-confirm">
      <input type="checkbox" v-model="checked" :disabled="disabled || editing">
      <span>我已核对凑单加量，同意多买 {{number(extra)}} 件</span>
    </label>
    <div v-if="excluded.length > 1" class="wf-topup-head wf-bulk">
      <span>已排除 {{excluded.length}} 张券的凑单</span>
      <button class="link" :disabled="disabled || excluded.every(id => !skipped.has(String(id)))"
        @click="setSkipped(excluded,false)">全部恢复凑单</button>
    </div>
    <div v-for="id in excluded" :key="id" class="wf-excluded">
      <span>券 {{id}} · {{skipped.has(String(id)) ? "不为此券加量" : "待恢复凑单"}}</span>
      <button class="btn btn-sm" :disabled="disabled" :title="'券 '+id"
        @click="$emit('toggle',id)">{{skipped.has(String(id)) ? "恢复凑单" : "撤销恢复"}}</button>
    </div>
  </section>
</template>

<style scoped>
.wf-topups {margin-top:10px}
.wf-topups h4 {font-size:var(--fs-sm); margin:0 0 6px}
.wf-topup {padding:9px 12px; background:var(--surface-2); border-radius:var(--r-sm); margin:6px 0}
.wf-topup.changed {box-shadow:inset 3px 0 var(--warn)}
.wf-topup-head,.wf-topup-row,.wf-topup-balance,.wf-excluded {display:flex; align-items:center; flex-wrap:wrap; gap:4px 12px}
.wf-topup-head button,.wf-excluded button {margin-left:auto}
.wf-bulk {min-height:32px; font-size:var(--fs-xs); color:var(--text-2)}
.wf-topup-head b,.wf-topup-row span,.wf-excluded span {min-width:0}
.wf-topup-row,.wf-topup-balance {justify-content:space-between; margin-top:6px}
.wf-topup-row,.wf-empty {font-size:var(--fs-xs); color:var(--text-2)}
.wf-topup-row b {color:var(--text); margin-left:6px; white-space:nowrap}
.wf-topup-balance {border-top:var(--separator); padding-top:6px}
.wf-saving {color:var(--positive)}
.wf-risk {color:var(--warn)}
.wf-topups p {margin:4px 0 0; font-size:var(--fs-xs)}
.wf-topup-confirm {display:inline-flex; align-items:center; gap:6px; margin:4px 0; font-weight:550; color:var(--ink); cursor:pointer}
.wf-excluded {padding:6px 0; border-top:var(--separator); color:var(--text-2)}
@media (max-width:560px) {
  .wf-topup {padding:8px}
  .wf-topup-row span:first-child {flex-basis:100%}
  .wf-topup-row + .wf-topup-row {padding-top:6px; border-top:var(--separator)}
}
</style>
