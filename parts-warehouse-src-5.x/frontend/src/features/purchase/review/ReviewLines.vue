<script setup>
import { computed, nextTick, ref, watch } from "vue"
import { number } from "../../../flows.js"
import { money } from "../../../market.js"
import { kinds, modelChanged } from "./reviewSummary.js"

const props = defineProps({ rows:Array, warnings:Map, choices:Array })
const emit = defineEmits(["overview"])
const lines = ref(null), filter = ref("all"), batch = ref(""), search = ref("")
const pageSize = 30, limit = ref(pageSize)
const qty = n => n == null ? "—" : number(n)
const unit = value => value == null || value === "" ? "—" : "¥" + value

const filtered = computed(() => {
  const term = search.value.trim().toLowerCase()
  return props.rows.filter(r => {
    if (batch.value && (r.kind !== "mall" || r.batch !== batch.value)) return false
    if (filter.value === "issues") {
      if (!props.warnings.has(r.line)) return false
    } else if (filter.value !== "all" && r.kind !== filter.value) return false
    return !term || [r.model, r.original, r.brand, r.code, r.refs, r.couponId, r.batch, r.note]
      .join(" ").toLowerCase().includes(term)
  })
})

watch([search, batch, filter], () => { limit.value = pageSize })

function resetFilter() {
  filter.value = "all"
  batch.value = search.value = ""
  limit.value = pageSize
}

function show(kind, name = "") {
  resetFilter()
  filter.value = kind
  batch.value = name
  nextTick(() => {
    lines.value?.focus({preventScroll:true})
    lines.value?.scrollIntoView({block:"start"})
  })
}

defineExpose({show})
</script>

<template>
  <div ref="lines" tabindex="-1" class="lines">
    <div class="row-title">
      <h3>表内明细 <small role="status">{{filtered.length}} / {{rows.length}} 行</small></h3>
      <button class="link" @click="emit('overview')">返回汇总 ↑</button>
      <input type="search" v-model="search" aria-label="筛选采购表明细" placeholder="搜型号、编码、位号或券号">
    </div>
    <div class="actions line-filters">
      <button v-for="[id,label,count] in choices" :key="id" :aria-pressed="filter===id&&!batch" @click="filter=id;batch=''">{{label}} {{count}}</button>
      <button v-if="batch" class="link" @click="batch=''">{{batch}} ×</button>
    </div>
    <table class="sheet-lines" v-if="filtered.length">
      <thead><tr><th>原行 / 去向</th><th>拟用型号 / 编码</th><th>需求 → 购取</th><th>折后单价</th><th>行小计</th><th>核对事项</th></tr></thead>
      <tbody>
        <tr v-for="row in filtered.slice(0,limit)" :key="row.line" :class="{attention:warnings.has(row.line)}">
          <td>第 {{row.line}} 行<small>{{row.batch||kinds[row.kind]}}</small></td>
          <td><b>{{row.model||'型号待补'}}</b>
            <small>{{[row.code,row.brand,row.refs].filter(Boolean).join(' · ')}}</small>
            <small class="warn" v-if="modelChanged(row)">原厂号 {{row.original}} · 请核对</small>
          </td>
          <td data-caption="需求 → 购取">{{qty(row.requested)}} → {{qty(row.actual)}}
            <small v-if="row.kind==='mall'&&row.baseQty!=null">无券量 {{number(row.baseQty)}}</small>
            <small v-if="row.minimum||row.multiple">{{[row.minimum?'起购 '+number(row.minimum):'',row.multiple?'倍数 '+number(row.multiple):''].filter(Boolean).join(' · ')}}</small>
          </td>
          <td data-caption="折后单价">{{unit(row.unit)}}<small v-if="row.baseUnit!=null&&row.baseUnit!==row.unit">无券 {{unit(row.baseUnit)}}</small></td>
          <td data-caption="行小计">{{row.kind==='stock'?'—':row.amountCents?money(row.amountCents):'待核价'}}</td>
          <td>
            <small v-if="row.couponId">指定券号 {{row.couponId}}{{row.excluded?" · 已回退":""}}</small>
            <small v-if="row.stock!=null">可用 {{number(row.stock)}} 件</small>
            <small v-for="note in warnings.get(row.line)" :key="note" class="warn">{{note}}</small>
            <small v-if="row.note">{{row.note}}</small>
          </td>
        </tr>
      </tbody>
    </table>
    <p v-else>没有匹配的明细。<button class="link" @click="resetFilter">清除筛选</button></p>
    <button v-if="filtered.length>limit" class="link next" @click="limit+=pageSize">显示更多 · 还剩 {{filtered.length-limit}} 行</button>
  </div>
</template>

<style scoped>
.lines {margin-top:20px; scroll-margin-top:74px; outline:none}
.lines .row-title {justify-content:flex-start}
.lines .row-title input[type=search] {margin-left:auto; width:min(300px,100%)}
.line-filters {gap:5px 10px; margin:10px 0}
.line-filters button {min-height:28px; white-space:normal; overflow-wrap:anywhere; padding:4px 8px; color:var(--text-2); border-radius:6px}
.line-filters button:hover {background:var(--row-hover)}
.line-filters button[aria-pressed=true],.line-filters .link {color:var(--ink);background:var(--accent-soft)}
.sheet-lines {table-layout:fixed}
.sheet-lines :is(th,td) {white-space:normal; overflow-wrap:anywhere; padding:10px 9px}
.sheet-lines th {top:60px; position:sticky; z-index:1}
.sheet-lines th:first-child {width:12%}
.sheet-lines th:nth-child(2) {width:23%}
.sheet-lines th:last-child {width:27%}
.sheet-lines :is(td,th):nth-child(n+3):nth-child(-n+5) {text-align:right}
.sheet-lines tr:hover td {background:var(--row-hover)}
.sheet-lines .attention td:first-child {box-shadow:inset 3px 0 var(--warn)}
.next {margin:12px 0}
@container purchase (max-width:800px){
 .sheet-lines,.sheet-lines tbody {display:block}
 .sheet-lines thead {display:none}
 .sheet-lines tr {display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:8px; padding:12px; border-top:var(--separator)}
 .sheet-lines tr td {display:block; padding:0; border:0; min-width:0; text-align:left!important}
 .sheet-lines td:before {content:attr(data-caption); display:block; font-size:var(--fs-xs); color:var(--text-2)}
 .sheet-lines tr td:is(:first-child,:nth-child(2),:last-child) {grid-column:1/-1}
 .sheet-lines td:first-child small {display:inline; margin-left:10px}
 .sheet-lines .attention td:first-child {box-shadow:none}
 .sheet-lines .attention {box-shadow:inset 3px 0 var(--warn)}
 .sheet-lines td:empty {display:none}
}
@container purchase (max-width:530px){
 .lines .row-title input[type=search] {width:100%}
 .sheet-lines tr {padding-inline:10px; grid-template-columns:repeat(2,minmax(0,1fr))}
 .sheet-lines tr td:nth-child(3) {grid-column:1/-1}
}
@media(prefers-reduced-motion:no-preference){
 .line-filters button {transition:background-color .14s,border-color .14s}
}
</style>
