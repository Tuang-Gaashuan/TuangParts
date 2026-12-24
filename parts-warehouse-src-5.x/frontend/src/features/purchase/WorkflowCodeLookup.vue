<script setup>
import { computed, ref } from "vue"
import { localTime } from "../../format.js"

const props = defineProps({ row:{type:Object, required:true}, lookup:Function, disabled:Boolean })
const emit = defineEmits(["choose"])
const input = ref(""), waiting = ref(""), result = ref(null)
const code = computed(() => input.value.trim().toUpperCase())
const valid = value => /^C[0-9]{3,12}$/.test(value)
const normalized = value => String(value || "").trim().toUpperCase()
const candidates = computed(() => {
  // 手填编码只有通过对应的核实请求才可选，不能沿用上一次搜索结论。
  const matching = new Map()
  const rows = code.value ? [] : props.row.suggestions || []
  for (const item of [...rows, ...(result.value?.suggestions || [])]) {
    if (!valid(item.code) || (code.value && item.code !== code.value)) continue
    if (normalized(item.model) !== normalized(props.row.model)) continue
    matching.set(item.code, item)
  }
  return [...matching.values()]
})

async function search(manual) {
  if (props.disabled || waiting.value || (manual && !valid(code.value))) return
  if (!manual) input.value = ""
  waiting.value = manual ? "code" : "model"
  result.value = null
  try {
    result.value = await props.lookup(props.row, code.value)
  } finally {
    waiting.value = ""
  }
}

function choose(item) {
  if (props.disabled || waiting.value || !candidates.value.includes(item)) return
  emit("choose", {line:props.row.line, model:props.row.model, code:item.code})
}
</script>

<template>
  <div class="wf-lookup">
    <form @submit.prevent="search(true)">
      <button type="button" class="btn btn-sm" :disabled="disabled" @click="search(false)">
        {{waiting==='model' ? '查找中…' : '按型号联网查找'}}
      </button>
      <input v-model="input" type="text" autocomplete="off" placeholder="手填 C 编码" :aria-label="'第 '+row.line+' 行立创编码'"
        :disabled="disabled" :aria-invalid="!!code && !valid(code)" @input="result=null">
      <button type="submit" class="btn btn-sm" :disabled="disabled || !valid(code)">
        {{waiting==='code' ? '核实中…' : '核实编码'}}
      </button>
    </form>
    <small v-if="code && !valid(code)" class="wf-warning">请输入 C 和 3 至 12 位数字。</small>
    <small v-else-if="result?.warning" role="status" class="wf-warning">{{result.warning}}</small>
    <small v-else-if="result && !candidates.length" role="status">未查到相同型号，请核对原型号与编码。</small>
    <small v-if="candidates.length">同型号候选，请核对品牌和封装。确认后仅用于本次预览。</small>
    <div v-for="item in candidates" :key="item.code" class="wf-candidate">
      <div>
        <b>{{item.model}}</b> · {{item.brand || '品牌未知'}} · {{item.package || '封装未知'}}
        <small>{{[item.source, localTime(Date.parse(item.quotedAt)/1000)].filter(Boolean).join(' · ')}}</small>
      </div>
      <button class="btn btn-sm" :disabled="disabled" @click="choose(item)">确认使用 {{item.code}}</button>
    </div>
  </div>
</template>

<style scoped>
.wf-lookup {margin-top:8px; padding-left:12px; border-left:2px solid var(--accent-line)}
.wf-lookup form,.wf-candidate {display:flex; flex-wrap:wrap; align-items:center; gap:6px 8px}
.wf-lookup input {flex:1 1 134px; min-width:0; max-width:200px; font-family:var(--font-mono)}
.wf-lookup small {display:block; font-size:var(--fs-xs); line-height:1.6; color:var(--text-2); margin-top:5px}
.wf-lookup .wf-warning {color:var(--warn)}
.wf-candidate {margin-top:6px; padding:9px 11px; border-radius:var(--r-sm); background:var(--surface-2)}
.wf-candidate>div {min-width:0; flex:1 1 190px}
.wf-candidate small {margin-top:1px}
@media (max-width:560px) {
  .wf-lookup {padding-left:8px}
  .wf-lookup form button:first-child {flex-basis:100%}
  .wf-lookup input {max-width:none; flex-basis:110px}
  .wf-candidate .btn {width:100%}
}
</style>
