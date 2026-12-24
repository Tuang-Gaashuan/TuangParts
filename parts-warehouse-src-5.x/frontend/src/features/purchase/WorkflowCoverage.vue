<script setup>
import { computed, ref, watch } from "vue"
import { localTime, number } from "../../format.js"

const props = defineProps({
  workflow:{type:Object, required:true}, progress:Object, result:Object, disabled:Boolean,
})
defineEmits(["query", "stop"])

// 旧版只有离线和库外待查数量，不用可配行数冒充已识别的原始需求数。
const batched = computed(() => Array.isArray(props.workflow.quoteRequests))
const count = computed(() => batched.value ? props.workflow.quoteRequests.length : props.workflow.uncataloguedCount)
const canRefresh = computed(() => batched.value && props.workflow.refreshRequests?.length > 0)
const status = ref(null)
watch(() => props.progress, job => {
  if (job) status.value?.focus({preventScroll:true})
}, {flush:"post"})
</script>

<template>
  <section class="wf-coverage" :class="{ actionable:count || progress }" aria-label="物料识别与报价">
    <div class="wf-overview">
      <div class="wf-summary">
        <div>
          <b v-if="workflow.lookupCount">已识别 {{number(workflow.matchedCount)}} / {{number(workflow.lookupCount)}} 组</b>
          <span>PartsStudio 目录 {{number(workflow.catalogCount ?? workflow.offlineCount)}} 项</span>
          <span v-if="workflow.liveCount">立创报价 {{number(workflow.liveCount)}} 项</span>
        </div>
        <small v-if="workflow.cachedCount">
          已复用 {{number(workflow.cachedCount)}} 项报价<span v-if="workflow.quotedAt">，最早查于 {{localTime(workflow.quotedAt)}}</span>，缓存 24 小时。
        </small>
        <small v-if="count && !progress">通过 PartsStudio 向立创查询，仅发送 C 编码和需求数量。</small>
      </div>
      <div v-if="!progress && (count || canRefresh)" class="wf-quote-actions">
        <button v-if="canRefresh" :class="count ? 'link' : 'btn btn-sm'" :disabled="disabled"
          @click="$emit('query',true)">更新已有报价</button>
        <button v-if="count" class="btn btn-sm btn-blue wf-live-btn" :disabled="disabled"
          @click="$emit('query',false)">{{batched ? '联网核价' : '获取库外实时报价'}}（{{number(count)}} 项）</button>
      </div>
    </div>
    <div v-if="progress" class="wf-progress">
      <div ref="status" tabindex="-1" role="status" aria-live="polite" aria-atomic="true">
        <b>{{ progress.stopping ? '本批完成后停止' : '正在向立创核价' }}</b>
        · 第 {{progress.batch}} / {{progress.batches}} 批 · 已查 {{progress.queried}} / {{progress.total}} 项
        <progress aria-label="联网核价进度" :value="progress.queried" :max="progress.total"></progress>
      </div>
      <button v-if="progress.batch < progress.batches" class="btn btn-sm" :disabled="progress.stopping"
        @click="$emit('stop')">{{progress.stopping ? '正在停止…' : '停止查询'}}</button>
    </div>
    <div v-else-if="result" class="wf-result" role="status">
      {{result.stopped ? '已停止，' : ''}}已查 {{result.queried}} / {{result.total}} 项，返回 {{result.returned}} 项资料。
      <span v-if="result.warning">{{result.warning}}</span>
    </div>
  </section>
</template>

<style scoped>
.wf-coverage {margin:0 0 12px; color:var(--text-2)}
.wf-coverage.actionable {background:var(--accent-soft); border-radius:var(--r-sm); padding:10px 12px}
.wf-overview,.wf-summary>div,.wf-quote-actions,.wf-progress {display:flex; align-items:center; flex-wrap:wrap; gap:4px 12px}
.wf-overview,.wf-progress {justify-content:space-between; row-gap:8px}
.wf-coverage b {color:var(--text); font-weight:600}
.wf-summary,.wf-progress>div {min-width:0; flex:1 1 290px}
.wf-coverage small,.wf-result {display:block; font-size:var(--fs-xs); line-height:1.6}
.wf-quote-actions {margin-left:auto; justify-content:flex-end}
.wf-progress,.wf-result {margin-top:8px}
.wf-result span {color:var(--warn)}
.wf-progress progress {display:block; width:100%; height:6px; margin:6px 0 0; border:none; border-radius:4px; overflow:hidden; accent-color:var(--signal)}
.wf-progress progress::-webkit-progress-bar {background:var(--surface)}
.wf-progress progress::-webkit-progress-value {background:var(--signal)}
@media (max-width:560px) {
  .wf-overview {align-items:stretch}
  .wf-quote-actions {margin:0; width:100%}
  .wf-quote-actions .btn {flex:1 1 auto}
  .wf-progress button {margin-left:auto}
}
</style>
