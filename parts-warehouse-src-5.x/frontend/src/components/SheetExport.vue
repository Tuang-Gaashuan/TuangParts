<script setup>
import { computed, onBeforeUnmount, ref, watch } from "vue"
import { openPath, upload } from "../api.js"
import { ask } from "../state.js"
import { number } from "../flows.js"

const props = defineProps({ sheet:Object, batch:Object, batchRows:Array, file:File, disabled:Boolean })
const output = ref(null)
const busy = ref(false), error = ref(""), saved = ref("")
const lines = computed(() => props.batchRows ??
  props.sheet.rows.filter(r => r.kind === "mall" && r.batch === props.batch.name))
const reason = computed(() => {
  if (props.sheet.blockedIds?.length) return "请先处理未回退的券"
  if (props.batch.complete === false || lines.value.some(r => r.issues?.length)) return "请先核对本批异常行"
  if (lines.value.length > 100) return "请拆分至每批 100 行以内"
  return ""
})
const blocked = computed(() => !props.file || !props.sheet.digest || !!reason.value)
let generation = 0
watch([() => props.sheet.digest, () => props.batch.name, () => props.file], () => {
  generation++
  busy.value = false
  error.value = saved.value = ""
})
onBeforeUnmount(() => { generation++ })

// 离开整页会被 KeepAlive 移出文档，切换采购子页则由 v-show 隐藏。
function visible() {
  return !document.hidden && output.value?.getClientRects().length
}

async function save() {
  if (busy.value || props.disabled || blocked.value) return
  const {sheet, batch, file} = props
  const id = ++generation
  const actual = lines.value.reduce((n, row) => n + row.actual, 0)
  const extra = lines.value.reduce((n, row) => n + Math.max(0, row.actual - (row.baseQty ?? row.actual)), 0)
  const bulk = lines.value.filter(r => r.actual >= 100 && r.actual >= 10 * Math.max(1, r.requested))
  const notes = [
    sheet.name + " · " + batch.name + "，共 " + lines.value.length + " 种、" + number(actual) + " 件。",
    extra ? "比无券量多 " + number(extra) + " 件。请确认持券和增购量。" : "",
    bulk.length ? bulk.length + " 行实购量达到需求的 10 倍以上，请核对起订量。" : "",
    "仅保存两列 XLSX。请复核替料、库存及实际结算价，文件不会自动上传。"
  ].filter(Boolean).join("\n")
  busy.value = true
  error.value = ""
  try {
    if (!await ask(notes, {okText:"保存拟购量"}) || id !== generation || props.disabled || !visible()) return
    const result = await upload("/api/market/sheets/export", {file}, {
      sheetName:sheet.name, batchName:batch.name, digest:sheet.digest,
      excludedIds:JSON.stringify(sheet.excludedIds || [])
    }, {quiet:true})
    if (id === generation) {
      saved.value = result.path
      if (visible()) await openPath(result.path)
    }
  } catch (e) {
    if (id === generation) error.value = e.message
  } finally {
    if (id === generation) busy.value = false
  }
}
</script>

<template>
  <div class="batch-output" ref="output">
    <button class="btn btn-sm" :disabled="disabled || busy || blocked" @click="save"
      :aria-label="'导出本批数量 · ' + batch.name">{{busy ? '核对中…' : '导出本批数量'}}</button>
    <span v-if="error" role="alert" class="warn">{{error}}</span>
    <span v-else-if="reason" class="warn">{{reason}}</span>
    <span v-else-if="saved" role="status" :title="saved">已保存 {{lines.length}} 行</span>
  </div>
</template>

<style scoped>
.batch-output{display:flex;align-items:center;flex-wrap:wrap;gap:6px 10px;min-width:0}
.batch-output span{font-size:12px;overflow-wrap:anywhere}
</style>
