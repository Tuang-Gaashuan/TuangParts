<script setup>
import { number } from "../../flows.js"
const props = defineProps({
  plan:Object, remaining:String, pid:String, held:Boolean, total:Number, localCount:Number,
  friendCount:Number, substituteRows:Array, busy:Boolean, calculating:Boolean
})
defineEmits(["review"])
const share = n => props.total ? 100*n/props.total + "%" : "0%"
</script>

<template>
  <div class="plan-progress" role="status">
    <div class="plan-totals">
      <b>{{remaining?"待补领":'需求'}} {{number(total)}} 件</b>
      <span class="plan-local">本机可配 {{number(localCount)}} 件</span>
      <span v-if="friendCount" class="plan-friend">好友实领 {{number(friendCount)}} 件</span>
      <span :class="plan.shortage?'warn':'good'">{{plan.shortage?'缺 '+plan.missing_rows+' 行 · '+plan.shortage+' 件':'全部齐料'}}</span>
      <button v-if="substituteRows.length" class="link" :disabled="busy||calculating" @click="$emit('review',substituteRows[0])">{{substituteRows.length}} 行可核对替代料 →</button>
      <small v-if="pid&&!held&&plan.savedCopies!==plan.copies">按 {{plan.copies}} 套试算，项目保存值为 {{plan.savedCopies}} 套</small>
      <span class="spacer"></span>
      <small v-if="plan.batchId" class="batch-ref" :title="plan.batchId">批次 {{plan.batchId.slice(-6)}}</small>
    </div>
    <div class="plan-track" aria-hidden="true"><span :style="{width:share(localCount)}"></span><span :style="{width:share(friendCount)}"></span></div>
  </div>
</template>
