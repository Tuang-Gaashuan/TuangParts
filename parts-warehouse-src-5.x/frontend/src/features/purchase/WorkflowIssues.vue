<script setup>
import { computed, ref, useId, watch } from "vue"
import { number } from "../../format.js"
import WorkflowCodeLookup from "./WorkflowCodeLookup.vue"

const props = defineProps({ rows:{type:Array, required:true}, lookup:Function, disabled:Boolean })
defineEmits(["choose"])
const panelId = useId()
const selection = ref(""), query = ref(""), expanded = ref(false)
const order = ["no_code","invalid_code","invalid_qty","mismatch","not_found","quote_error","unverified","reel_moq","short_stock","uncatalogued","low_stock"]
const canChoose = row => props.lookup && ["no_code","invalid_code"].includes(row.kind) && row.line && row.model
const priority = key => order.includes(key) ? order.indexOf(key) : order.length
const groups = computed(() => {
  const map = new Map()
  for (const row of props.rows) {
    if (!map.has(row.kind)) map.set(row.kind,{kind:row.kind, label:row.label, rows:[]})
    map.get(row.kind).rows.push(row)
  }
  return [...map.values()].sort((a,b) => priority(a.kind) - priority(b.kind))
})
const selected = computed(() => groups.value.find(group => group.kind === selection.value))
const matches = computed(() => {
  const keyword = query.value.trim().toLowerCase()
  const rows = selected.value?.rows || []
  return keyword ? rows.filter(row => [row.code,row.model,row.refs,row.note].join(" ").toLowerCase().includes(keyword)) : rows
})
const previewSize = 8
const visible = computed(() => expanded.value ? matches.value : matches.value.slice(0,previewSize))
watch(() => props.rows, () => {
  if (selected.value) {
    if (selected.value.rows.length > previewSize && matches.value.length) return
    query.value = ""
    expanded.value = false
    return
  }
  // 只有少数问题时可直接阅读。大清单默认只展示分组，保持下方的替代料和批次可达。
  selection.value = groups.value.length === 1 && props.rows.length <= 3 ? groups.value[0].kind : ""
  query.value = ""
  expanded.value = false
}, {immediate:true})
function toggle(kind) {
  selection.value = selection.value === kind ? "" : kind
  query.value = ""
  expanded.value = false
}
</script>

<template>
  <section class="wf-issues" aria-label="物料与库存提醒">
    <div class="wf-groups">
      <button v-for="group in groups" :key="group.kind" :aria-expanded="selection===group.kind" :aria-controls="panelId"
        :disabled="disabled" @click="toggle(group.kind)">
        {{group.label}} <b>{{number(group.rows.length)}}</b>
        <span v-if="group.rows.some(canChoose)">可补码</span>
      </button>
    </div>
    <div :id="panelId" v-show="selected" class="wf-results">
      <input v-if="selected?.rows.length > previewSize" v-model="query" type="search" :disabled="disabled" aria-label="筛选待核物料"
        placeholder="搜索本组编码、型号或位号" @input="expanded=false">
      <p v-if="selection==='low_stock'">低库存项已计入批次，请在下单前确认可售数量。</p>
      <p v-if="!matches.length" role="status">本组没有匹配项，请换个关键词。</p>
      <div v-for="(row,index) in visible" :key="[row.kind,row.line || index,row.code,row.model].join('|')" class="wf-issue">
        <div class="wf-issue-title">
          <div>
            <span v-if="canChoose(row)">第 {{row.line}} 行 · </span>
            <b>{{row.code || '无编码'}}</b> · {{row.model || '未填型号'}}
            <span v-if="row.refs && row.refs!==row.code">（{{row.refs}}）</span>
            <small>{{[row.brand,row.package,row.note].filter(Boolean).join(' · ')}}</small>
          </div>
          <span v-if="row.qty">× {{number(row.qty)}}</span>
        </div>
        <WorkflowCodeLookup v-if="canChoose(row)" :row="row" :lookup="lookup" :disabled="disabled" @choose="$emit('choose',$event)"/>
      </div>
      <button v-if="matches.length>previewSize" class="link" :aria-expanded="expanded" :disabled="disabled"
        @click="expanded=!expanded">{{expanded ? '收起明细' : '查看本组全部 '+number(matches.length)+' 项'}}</button>
    </div>
  </section>
</template>

<style scoped>
.wf-issues {padding-top:10px; margin-top:10px; border-top:var(--bd)}
.wf-groups {display:flex; flex-wrap:wrap; gap:6px}
.wf-groups button {display:inline-flex; align-items:center; gap:8px; min-height:30px; padding:4px 10px; background:var(--surface-2); border:var(--bd); border-radius:var(--r-sm); color:var(--text-2); font-size:var(--fs-xs)}
.wf-groups button b {font-family:var(--num); color:var(--text)}
.wf-groups button span {color:var(--ink)}
.wf-groups button:hover,.wf-groups button[aria-expanded=true] {background:var(--accent-soft); color:var(--ink); border-color:var(--accent-line)}
.wf-groups button[aria-expanded=true] {box-shadow:inset 0 0 0 1px var(--signal)}
.wf-results {margin:8px 0}
.wf-results input {margin:0 0 6px}
.wf-results p,.wf-issue small {font-size:var(--fs-xs); margin:4px 0; color:var(--text-2)}
.wf-issue {padding:8px 0}
.wf-issue-title {display:flex; gap:12px; align-items:baseline}
.wf-issue + .wf-issue {border-top:var(--separator)}
.wf-issue-title>div {min-width:0; flex:1}
.wf-issue small {display:block; margin:0}
</style>
