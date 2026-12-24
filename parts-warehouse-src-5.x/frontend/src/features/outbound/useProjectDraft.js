import { computed, reactive, ref, shallowRef, watch, onActivated } from "vue"
import { state, ask } from "../../state.js"
import { clone, newId, quantity } from "../../flows.js"

function projectData(b = {}) {
  return {
    id:b.id || "", revision:b.revision || "", draftId:newId(), name:b.name || "",
    source:b.source || "手工录入", copies:b.copies || 1, remaining:b.remaining || "",
    rows:clone(b.items || []), held:!!b.held, conflicts:b.excelConflicts || []
  }
}

function appendPrompt(rows, added) {
  const refs = list => list.flatMap(r => String(r.item.refs || "").toUpperCase().split(/[,，、;；\s]+/).filter(Boolean))
  const existing = new Set(refs(rows))
  const overlap = refs(added).filter(pos => existing.has(pos))
  const warning = overlap.length ? "\n有 " + overlap.length + " 个位号已存在（" + overlap.slice(0,4).join("、")
    + " 等），追加后将重复计量。增加板数可改「计划套数」。" : ""
  return "把解析出的 " + added.length + " 行追加到当前项目？" + warning
}

function importNote(res, count) {
  return [
    res.bomSheet && "工作表「" + res.bomSheet + "」", "已加入 " + count + " 行",
    res.fromQuote && "已采用原板型号和位号，未带入采购替代件和凑单量",
    res.mergedBoardRows && "已合并 " + res.mergedBoardRows + " 行跨板采购，同一位号只计一次",
    res.countedRefs && "按位号计入 " + res.countedRefs + " 件",
    res.dropped_nc && "已略过 " + res.dropped_nc + " 行不装配项"
  ].filter(Boolean).join(" · ")
}

export function useProjectDraft() {
  const profile = state.profileVersion
  const active = computed(() => state.page === "outbound" && state.profileVersion === profile)
  const project = reactive(projectData())
  const busy = ref(false), switching = ref(false), dirty = ref(false)
  const showInput = ref(true), note = ref(""), editing = ref(null), saveError = ref("")
  const pendingImport = shallowRef(null)
  const inspect = shallowRef(null)
  const version = ref(0), typing = ref(false)
  const locked = computed(() => project.held || !!project.remaining || !!project.conflicts.length)
  const invalidIndex = computed(() => project.rows.findIndex(r => !quantity(r.item.qty) || !String(r.item.name || "").trim()))
  const valid = computed(() => !project.conflicts.length && !!project.rows.length && quantity(project.copies) && invalidIndex.value < 0)

  function payload() {
    const { id, draftId, revision, name, source, copies, rows, remaining } = project
    return { id, draftId, revision, name:name.trim(), source, copies, items:rows, remaining }
  }

  // 每次修改均使旧核料结果失效。数量输入等到 change 才计算，套数试算不修改保存值。
  function modified(mark = true, input = false) {
    version.value++
    typing.value = input
    if (mark) dirty.value = true
    saveError.value = ""
    inspect.value = null
  }
  function finishInput() { typing.value = false }
  onActivated(finishInput)

  function reset(b = {}) {
    Object.assign(project, projectData(b))
    modified(false)
    dirty.value = false
    showInput.value = !project.rows.length
    editing.value = null
    pendingImport.value = null
    note.value = ""
    inspect.value = b.inspect || null
  }

  async function open(b, text) {
    if (switching.value || busy.value) return
    switching.value = true
    try {
      if (dirty.value && !await ask(text)) return
      if (active.value) reset(b)
    } finally { switching.value = false }
  }
  function fresh() { return open({}, "清空当前未保存的编辑，新建一份需求？") }

  watch(() => active.value && !busy.value && !switching.value && state.bom, b => {
    if (!b) return
    state.bom = null
    open(b, "打开其他项目会放弃未保存的需求编辑。继续？")
  }, { immediate:true })

  // 文件解析可以在其他页面完成。只在回到原草稿后询问是否追加，不在后台开弹窗或核料。
  function parsed(res, kind) {
    pendingImport.value = { res, kind, draftId:project.draftId }
  }
  watch(() => active.value && !busy.value && !switching.value && !state.bom && pendingImport.value, async input => {
    if (!input) return
    pendingImport.value = null
    if (locked.value || input.draftId !== project.draftId) return
    const { res, kind } = input
    const added = (res.items || []).map(item => ({
      item:{ ...item, qty:item.inferred_qty ? "" : item.qty }, selected:{}
    }))
    if (project.rows.length && !await ask(appendPrompt(project.rows, added))) return
    if (!active.value || input.draftId !== project.draftId) return
    project.rows.push(...added)
    showInput.value = false
    project.source = kind === "excel" ? "表格 / 文件" : "文本"
    note.value = importNote(res, added.length)
    modified()
  })

  function edit(i = -1) { editing.value = { i, original:project.rows[i]?.item } }
  function saveEdit(item) {
    const { i } = editing.value
    const row = { item, selected:{} }
    if (i >= 0) project.rows[i] = row
    else project.rows.push(row)
    editing.value = null
    showInput.value = false
    modified()
  }
  function remove(i) {
    project.rows.splice(i, 1)
    if (!project.rows.length) showInput.value = true
    modified()
  }
  return {
    active, project, busy, switching, dirty, showInput, note, editing, saveError, inspect, version, typing,
    locked, invalidIndex, valid, payload, modified, finishInput, reset, fresh, parsed, edit, saveEdit, remove
  }
}
