import { computed, onBeforeUnmount, ref, shallowRef } from "vue"
import { upload } from "../../../api.js"

function inputError(files) {
  if (files.length !== 1) return "一次请选择一份采购表。"
  const file = files[0]
  if (!/\.(csv|tsv|xlsx)$/i.test(file.name)) return "请选择 CSV、TSV 或 XLSX 格式的采购表。"
  if (file.size > 8 * 1024 * 1024) return "采购表超过 8 MB，请拆分工作簿后重试。"
  if (!file.size) return "采购表为空，请检查文件后重试。"
  return ""
}

async function review(file, fields = {}) {
  const result = await upload("/api/market/sheets", {file}, fields, {quiet:true})
  // 活动时间跟随各自的计算结果，重算单张表不能刷新其他表的时间。
  return (result.sheets || []).map(sheet => ({
    ...sheet, stale:result.stale, fetchedAt:result.fetchedAt,
  }))
}

export function useReviewWorkbook() {
  const file = shallowRef(null), sheets = shallowRef([])
  const index = ref(0), sheet = computed(() => sheets.value[index.value])
  const loading = ref(false), error = ref("")
  const pending = ref(false), adjustmentError = ref("")
  // 每张工作表独立保留尚未应用的券选择。换文件或切仓时整体丢弃。
  const drafts = ref({})
  const draft = computed(() => drafts.value[index.value])
  const excluded = computed(() => draft.value?.ids ?? sheet.value?.excludedIds ?? [])
  const changed = computed(() => {
    if (!sheet.value || !draft.value) return 0
    const prior = new Set(sheet.value.excludedIds), next = new Set(excluded.value)
    const count = [...new Set([...prior,...next])].filter(id => prior.has(id) !== next.has(id)).length
    // 回退被阻止时，原始购量未变。恢复原表仍须复核一次，清除服务端的阻止状态。
    return count + (draft.value.restore ? sheet.value.blockedIds.length : 0)
  })
  let revision = 0

  function clear() {
    revision++
    file.value = null
    sheets.value = []
    drafts.value = {}
    index.value = 0
    error.value = adjustmentError.value = ""
    pending.value = loading.value = false
  }

  // 用户手动发起的复核可在切页后完成。切仓会销毁页面，旧结果不再生效。
  onBeforeUnmount(clear)

  async function read(files) {
    if (!files?.length || loading.value) return
    clear()
    error.value = inputError(files)
    if (error.value) return
    const id = revision
    file.value = files[0]
    loading.value = true
    try {
      const result = await review(file.value)
      if (id !== revision) return
      if (!result.length) throw Error("没有可复核的工作表，请核对表头和数据行。")
      sheets.value = result
    } catch (e) {
      if (id !== revision) return
      file.value = null
      error.value = e.message
    } finally {
      if (id === revision) loading.value = false
    }
  }

  function select(target) {
    if (pending.value || index.value === target) return
    index.value = target
    adjustmentError.value = ""
  }

  function undo() {
    if (pending.value) return
    delete drafts.value[index.value]
    adjustmentError.value = ""
  }

  function edit(ids) {
    if (!sheet.value || pending.value) return
    adjustmentError.value = ""
    drafts.value[index.value] = {ids:[...new Set(ids)], restore:ids === null}
    if (!changed.value) delete drafts.value[index.value]
  }

  async function recalculate() {
    if (!changed.value || pending.value) return
    const id = ++revision, target = index.value, sheetName = sheet.value.name
    pending.value = true
    adjustmentError.value = ""
    try {
      const results = await review(file.value, {sheetName, excludedIds:JSON.stringify(excluded.value)})
      if (id !== revision) return
      const current = results.find(s => s.name === sheetName)
      if (!current) throw Error("重算结果与当前工作表不符，请重新选表。")
      sheets.value = sheets.value.map((s, i) => i === target ? current : s)
      delete drafts.value[target]
    } catch (e) {
      if (id === revision) adjustmentError.value = e.message + "。已保留上次结果。"
    } finally {
      if (id === revision) pending.value = false
    }
  }

  return {file, sheets, sheet, index, loading, error, pending, adjustmentError, clear, read, select,
    excluded, changed, undo, edit, recalculate}
}
