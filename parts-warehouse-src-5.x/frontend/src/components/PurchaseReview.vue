<script setup>
import { computed, ref } from "vue"
import { number } from "../flows.js"
import ReviewFile from "../features/purchase/review/ReviewFile.vue"
import ReviewPlan from "../features/purchase/review/ReviewPlan.vue"
import ReviewLines from "../features/purchase/review/ReviewLines.vue"
import { summarizeRows } from "../features/purchase/review/reviewSummary.js"
import { useReviewWorkbook } from "../features/purchase/review/useReviewWorkbook.js"

const {
  file, sheets, sheet, index, loading, error, pending, adjustmentError,
  clear, read, select, excluded, changed, undo, edit, recalculate,
} = useReviewWorkbook()
const picker = ref(null), lines = ref(null)
const summary = computed(() => sheet.value && summarizeRows(sheet.value))
</script>

<template>
  <section class="purchase-review" :aria-busy="loading">
    <ReviewFile ref="picker" :file="file" :loading="loading" :error="error" @read="read" @clear="clear"/>
    <template v-if="sheet">
      <div class="sheet-picker actions">
        <select v-if="sheets.length>1" :value="index" :disabled="pending" aria-label="切换工作表"
          @change="select($event.target.selectedIndex)">
          <option v-for="(s,i) in sheets" :key="i" :value="i">{{s.name}}</option>
        </select>
        <h2 v-else>{{sheet.name}}</h2>
        <small v-if="sheets.length>1">{{index+1}} / {{sheets.length}} 张表 · 各表独立计券</small>
        <span class="spacer"></span>
        <span>{{number(sheet.rowCount)}} 行 · 需求 {{number(sheet.requested)}} 件</span>
      </div>
      <div class="actions sheet-sources">
        <button v-if="summary.counts.external" class="link" @click="lines.show('external')">另计外购 {{summary.externalCost}}</button>
        <button v-if="summary.counts.stock" class="link" @click="lines.show('stock')">库存取用 {{number(sheet.stockQty)}} 件</button>
        <button v-if="sheet.pendingCount" class="link warn" @click="lines.show('pending')">待询 {{sheet.pendingCount}} 行</button>
        <button v-if="summary.warnings.size" class="link warn" @click="lines.show('issues')">需核对 {{summary.warnings.size}} 行</button>
      </div>
      <ReviewPlan :key="'plan-'+index" :sheet="sheet" :file="file" :pending="pending" :batches="summary.batches"
        :adjustment-error="adjustmentError" :excluded="excluded" :changed="changed" @adjust="edit"
        @apply="recalculate" @undo="undo" @batch="lines.show('mall',$event)"/>
      <ReviewLines ref="lines" :key="'lines-'+index" :rows="sheet.rows" :warnings="summary.warnings"
        :choices="summary.choices" @overview="picker.focusSummary()"/>
    </template>
  </section>
</template>

<style scoped>
.purchase-review {font-size:var(--fs-sm); font-variant-numeric:tabular-nums; line-height:1.65; margin-top:18px; overflow-wrap:anywhere}
.purchase-review :deep(h2),.purchase-review :deep(h3) {font-size:var(--fs-base); color:var(--text); margin:0}
.purchase-review :deep(p) {margin:7px 0; color:var(--text-2)}
.purchase-review :deep(small) {color:var(--text-2)}
.purchase-review :deep(summary) {cursor:pointer; color:var(--ink); font-weight:550}
.purchase-review :deep(.row-title h3 small) {margin-left:7px}
.sheet-picker {padding-top:14px; border-top:var(--bd)}
.sheet-picker select {width:min(300px,100%); text-overflow:ellipsis}
.sheet-sources {gap:6px 24px; margin-top:8px}
.sheet-sources .link {min-height:28px; white-space:normal}
@container purchase (max-width:530px){
 .sheet-sources {gap:4px 16px}
 .sheet-picker .spacer {display:none}
 .sheet-picker select {width:100%}
}
</style>
