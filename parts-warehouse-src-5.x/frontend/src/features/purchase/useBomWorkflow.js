import { computed, nextTick, onBeforeUnmount, onDeactivated, ref, shallowRef, watch } from "vue"
import { openPath, post, upload } from "../../api.js"
import { applyWorkflowPlanToCart, flushCart, loadCart } from "../../services/cart.js"
import { newId } from "../../format.js"
import { money } from "../../market.js"
import { state, toast } from "../../state.js"

const QUOTE_BATCH_SIZE = 10
const originalChoices = () => ({codeChoices:[], excludeSubstitutions:[]})

const ruleKeys = ["includePublic", "allowTopup", "includeStudent", "includeNewcomer"]
function couponRules(result) {
  return {
    ...Object.fromEntries(ruleKeys.map(key => [key, !!result?.[key]])),
    excludeTopupCoupons:(result?.excludedTopupCoupons || []).map(String).sort(),
  }
}

function acceptedChoices(result) {
  return {
    codeChoices:(result.codeChoices || []).map(({line,model,code}) => ({line,model,code})),
    excludeSubstitutions:result.excludedSubstitutions || [],
  }
}

export function useBomWorkflow(emit, props) {
  const open = ref(false), pending = ref(""), error = ref(""), exportedDir = ref("")
  const workflow = shallowRef(null), heading = ref(null)
  const quoteProgress = ref(null), quoteResult = ref(null)
  const sourceMode = ref("cart"), selectedFile = shallowRef(null), sets = ref(1)
  const planKey = ref("conservative"), choiceError = ref("")
  // 券条件和逐券加量共用一份草稿。屏幕上的金额只取自已成功计算的 workflow。
  const rules = ref(couponRules())
  const ruleChanges = computed(() => {
    if (!workflow.value) return 0
    const applied = couponRules(workflow.value)
    const previous = new Set(applied.excludeTopupCoupons)
    const next = new Set(rules.value.excludeTopupCoupons)
    const changes = [...new Set([...previous, ...next])].filter(id => previous.has(id) !== next.has(id))
    return changes.length + ruleKeys.filter(k => applied[k] !== rules.value[k]).length
  })
  const editingRules = computed(() => ruleChanges.value > 0)
  // 只在服务端复算成功后收下本次选择。换套数或试券时仍可沿用，新文件及新清单不继承。
  let choices = originalChoices(), choiceVersion = null

  const plan = computed(() => workflow.value?.plans?.[planKey.value] || null)
  const catalogBatches = computed(() =>
    (plan.value?.batches || [])
      .map(b => ({ name: b.name, items: b.catalogLines || [] }))
      .filter(b => b.items.length > 0)
  )
  const stageCount = computed(() => catalogBatches.value.reduce((n,b) => n+b.items.length,0))
  const canApply = computed(() => sourceMode.value === "cart" && !!plan.value &&
    !!(plan.value.substitutions?.length || plan.value.qtyUpdates?.length || workflow.value?.codeChoices?.length))
  const substitutesChecked = ref(false), topupsChecked = ref(false)
  const topups = computed(() => {
    if (Array.isArray(plan.value?.topups)) return plan.value.topups
    // 较早的工作台只在批次行中记录加量。也要明确确认，不能把起购取整算成凑单。
    const lines = (plan.value?.batches || []).flatMap(b => b.lines || []).filter(ln => ln.extraQty > 0)
      .map(ln => ({...ln, before:ln.actual-ln.extraQty, after:ln.actual}))
    return lines.length ? [{brand:"旧版配单", lines}] : []
  })
  const needsTopupCheck = computed(() => !!topups.value.length && !topupsChecked.value)
  const needsSubstituteCheck = computed(() => !!plan.value?.substitutions.length && !substitutesChecked.value)
  const needsCheck = computed(() => editingRules.value || needsTopupCheck.value || needsSubstituteCheck.value)
  watch(plan, () => {
    substitutesChecked.value = false
    topupsChecked.value = false
    exportedDir.value = ""
  }, {flush:"sync"})
  const validSets = computed(() => Number.isInteger(sets.value) && sets.value >= 1 && sets.value <= 1000)
  const fingerprint = () => JSON.stringify([
    state.settings?.studio_dir, state.couponVersion,
    sourceMode.value === "file" ? [selectedFile.value?.name, sets.value] : state.cart,
  ])
  let serial = 0
  const snapshot = ref("")
  const outdated = computed(() => {
    if (!workflow.value) return false
    if (snapshot.value !== fingerprint()) return true
    if (sourceMode.value === "file") return !validSets.value
    return state.cartDirty || state.cartConflict || workflow.value.version !== state.cartVersion
  })
  const canQuickOptimize = computed(() => Array.isArray(plan.value?.topups) && !outdated.value
    && !workflow.value.staleCoupons && !editingRules.value
    && (!workflow.value.includePublic || !workflow.value.allowTopup ||
      (planKey.value === "conservative" && !!workflow.value.plans.balanced?.substitutions?.length)))

  function resetChoices() {
    choices = originalChoices()
    choiceVersion = null
    rules.value = couponRules()
  }

  function clearResult() {
    serial++
    pending.value = error.value = exportedDir.value = snapshot.value = ""
    choiceError.value = ""
    resetChoices()
    planKey.value = "conservative"
    quoteProgress.value = quoteResult.value = null
    workflow.value = null
  }
  function close() {
    open.value = false
    selectedFile.value = null
    clearResult()
  }
  watch(() => state.profileVersion, close, { flush:"sync" })
  // 首次连上工作台无需打断分析。切换项目库时立即停止后续请求，保留所选文件和套数。
  watch([() => state.settings?.studio_dir, () => props.studioConnection], ([dir, conn],[oldDir, oldConn]) => {
    if (!open.value || (dir === oldDir && (!oldConn || oldConn === conn))) return
    if (!["", "run", "live", "quoting", "lookup", "adjusting"].includes(pending.value)) return
    clearResult()
    error.value = "PartsStudio 连接已变化，请重新分析。"
  }, { flush:"sync" })
  onDeactivated(close)
  onBeforeUnmount(close)

  function openWith(mode) {
    if (open.value || props.disabled) return
    clearResult()
    sourceMode.value = mode === "file" ? "file" : (state.cart.length ? "cart" : "file")
    open.value = true
    if (sourceMode.value === "cart" && state.cart.length) {
      run()
    } else {
      nextTick(() => heading.value?.focus())
    }
  }

  function switchSource(mode) {
    if (pending.value || sourceMode.value === mode) return
    clearResult()
    sourceMode.value = mode
    if (mode === "cart" && state.cart.length) run()
  }

  // 换文件立即作废旧方案。同名文件内容也可能不同，不能依赖文件名复用结果。
  function chooseFiles(files) {
    if (pending.value || !files?.length) return
    switchSource("file")
    clearResult()
    selectedFile.value = null
    if (files.length !== 1) {
      error.value = "每次请选择一份 BOM 文件。"
      return
    }
    const file = files[0]
    if (!/\.(csv|tsv|xlsx|xlsm)$/i.test(file.name) || file.size > 10 * 1024 * 1024) {
      error.value = "请选择 10 MB 以内的 CSV、TSV、XLSX 或 XLSM 文件。"
      return
    }
    selectedFile.value = file
    if (validSets.value) run()
  }

  function fileFields(fetchLive, selected = choices) {
    return {
      sets:String(sets.value),
      fetchLive:fetchLive ? "1" : "0",
      ...Object.fromEntries(ruleKeys.map(key => [key, rules.value[key] ? "1" : "0"])),
      plan:planKey.value,
      codeChoices:JSON.stringify(selected.codeChoices),
      excludeSubstitutions:JSON.stringify(selected.excludeSubstitutions),
      excludeTopupCoupons:JSON.stringify(rules.value.excludeTopupCoupons),
    }
  }

  async function run({ fetchLive = false, feedback = null, change = null, applyRules = false } = {}) {
    if (pending.value || !open.value || (change && (!workflow.value || outdated.value))) return
    const file = sourceMode.value === "file" ? selectedFile.value : null
    if (sourceMode.value === "file" && (!file || !validSets.value)) return
    // 同一份文件的套数和用券条件可以同时改。过期的采购清单则必须先重新读取。
    if (applyRules && (!editingRules.value || (!file && outdated.value))) return
    if (editingRules.value && !applyRules && (file || !outdated.value)) return
    const id = ++serial
    // 联网后的自动复算沿用刚才的版本。清单已被别处改动时由服务端拒绝，交给用户重新读取。
    const adjusting = !!change || applyRules
    const reloadCart = !file && !feedback && !adjusting && !!snapshot.value
    pending.value = adjusting ? "adjusting" : fetchLive ? "live" : "run"
    error.value = choiceError.value = ""
    if (!adjusting) {
      quoteResult.value = feedback
      workflow.value = null
      exportedDir.value = ""
    }
    try {
      if (!file) {
        if (!await flushCart() || state.cartConflict || state.cartDirty)
          throw Error("采购清单尚未保存，请先回采购页核对。")
        if (id !== serial) return
        if (reloadCart && !await loadCart(true)) throw Error("暂时无法重新读取采购清单。")
        if (id !== serial) return
        if (choiceVersion !== null && state.cartVersion !== choiceVersion) {
          if (adjusting || feedback) throw Error("采购清单已变化，请重新运行。")
          resetChoices()
        }
      }
      const selected = change || choices
      const submitted = fingerprint()
      const res = file
        ? await upload("/api/market/workflow/file", { file }, fileFields(fetchLive, selected), { quiet:true })
        : await post("/api/market/workflow", {
            version:state.cartVersion, fetchLive, plan:planKey.value, ...rules.value, ...selected,
          }, { quiet:true })
      if (id !== serial) return
      choices = acceptedChoices(res.workflow)
      choiceVersion = file ? null : res.workflow.version
      snapshot.value = submitted
      rules.value = couponRules(res.workflow)
      workflow.value = res.workflow
    } catch (e) {
      if (id !== serial) return
      if (adjusting) choiceError.value = (outdated.value ? "本次更改未生效，已保留选择。" : "本次更改未生效，仍显示上次方案。") + e.message
      else error.value = e.message
    } finally {
      if (id === serial) {
        pending.value = ""
        if (!adjusting) nextTick(() => heading.value?.focus({preventScroll:true}))
      }
    }
  }

  async function lookupCode(row, code) {
    const wf = workflow.value
    if (!open.value || !wf?.quoteSource || pending.value || outdated.value || editingRules.value) return
    const original = wf.external.find(item => item.line === row.line && item.model === row.model && item.kind === row.kind)
    if (!original || !["no_code","invalid_code"].includes(original.kind)) return
    const id = ++serial
    pending.value = "lookup"
    choiceError.value = ""
    try {
      const result = await post("/api/market/workflow/lookup", {
        quoteSource:wf.quoteSource, model:original.model, qty:original.qty, ...(code ? {code} : {}),
      }, {quiet:true})
      if (id === serial && !outdated.value) return result
    } catch (e) {
      if (id === serial && !outdated.value) return {suggestions:[], warning:e.message}
    } finally {
      if (id === serial) pending.value = ""
    }
  }

  function chooseCode({line,model,code}) {
    const codeChoices = choices.codeChoices.filter(c => c.line !== line)
    if (code) codeChoices.push({line,model,code})
    // 替换偏好按编码生效。撤销某一行的补码时，同编码的其他原始行仍可能需要保留。
    return run({change:{...choices,codeChoices}})
  }

  function toggleSubstitution(code) {
    const excluded = new Set(choices.excludeSubstitutions)
    if (excluded.has(code)) excluded.delete(code)
    else excluded.add(code)
    return run({change:{...choices,excludeSubstitutions:[...excluded]}})
  }

  // 每次只发 C 编码和数量。已完成的批次由后端缓存，停止或失败后仍用这些结果离线复算。
  async function queryQuotes(refresh = false) {
    const wf = workflow.value
    if (!open.value || !wf || pending.value || outdated.value || editingRules.value) return
    if (!Array.isArray(wf.quoteRequests)) return run({ fetchLive:true })
    const items = refresh ? wf.refreshRequests : wf.quoteRequests
    if (!items?.length) return
    const id = ++serial
    pending.value = "quoting"
    error.value = exportedDir.value = ""
    quoteResult.value = null
    quoteProgress.value = {
      batch:1, batches:Math.ceil(items.length / QUOTE_BATCH_SIZE), total:items.length,
      queried:0, returned:0, stopping:false,
    }
    const job = quoteProgress.value
    const warnings = new Set()
    const current = () => id === serial && workflow.value === wf && !outdated.value
    try {
      for (let start = 0; start < items.length && current() && !job.stopping; start += QUOTE_BATCH_SIZE) {
        job.batch = start / QUOTE_BATCH_SIZE + 1
        const batch = items.slice(start, start + QUOTE_BATCH_SIZE).map(({code,qty}) => ({code,qty}))
        const result = await post("/api/market/workflow/quotes", {
          quoteSource:wf.quoteSource, items:batch, ...(refresh ? {force:true} : {}),
        }, {quiet:true})
        if (!current()) return
        // 另一窗口可能刚好查过其中几项。进度包含复用项，返回数量单列。
        job.queried += result.queried + (result.cached || 0)
        job.returned += result.returned
        if (result.warning) warnings.add(result.warning)
        if (refresh && result.returned < batch.length) warnings.add("未更新的商品沿用有效期内的原报价，请核对时间。")
        if (result.stop) {
          if (!result.warning) warnings.add("报价服务暂停查询，可稍后重试。")
          break
        }
      }
    } catch (e) {
      warnings.add(`第 ${job.batch} 批未完成，${e.message}`)
      if (refresh) warnings.add("未更新的商品沿用有效期内的原报价，请核对时间。")
    } finally {
      if (id === serial) {
        pending.value = ""
        quoteProgress.value = null
      }
    }
    if (current()) await run({feedback:{
      queried:job.queried, returned:job.returned, total:job.total,
      stopped:job.stopping, warning:[...warnings].join("；"),
    }})
  }

  function stopQuotes() {
    if (quoteProgress.value) quoteProgress.value.stopping = true
  }

  function toggleTopupCoupon(id) {
    if (pending.value || !rules.value.allowTopup) return
    const ids = new Set(rules.value.excludeTopupCoupons)
    const key = String(id)
    if (ids.has(key)) ids.delete(key)
    else ids.add(key)
    rules.value.excludeTopupCoupons = [...ids].sort()
  }

  function undoRules() {
    if (!pending.value) rules.value = couponRules(workflow.value)
  }
  async function quickOptimize() {
    if (pending.value || !open.value || !canQuickOptimize.value) return
    rules.value.includePublic = true
    rules.value.allowTopup = true
    if (editingRules.value) {
      const request = run({applyRules:true})
      const id = serial
      await request
      if (id !== serial || !workflow.value || editingRules.value || outdated.value) return
    }
    // 只预览同封装候选。需重新检查焊盘的扩展方案留给用户单独选择。
    planKey.value = workflow.value.plans.balanced?.substitutions?.length ? "balanced" : "conservative"
  }
  watch(rules, () => { choiceError.value = "" }, {deep:true, flush:"sync"})

  async function applyToCart() {
    if (!canApply.value || pending.value || outdated.value || needsCheck.value) return
    const p = plan.value
    const note = p.lineCount
      ? `${p.label}（${p.couponCount} 张券 · ${p.batchCount} 批，已核价 ${p.lineCount} 项小计 ${money(p.payCents)}，未含运费）`
      : "仅确认编码，暂无可核价的物料。"
    const id = ++serial
    pending.value = "apply"
    let ok
    try {
      ok = await applyWorkflowPlanToCart(p.substitutions, p.qtyUpdates, {
        note, codeChoices:choices.codeChoices, expectedVersion:workflow.value.version,
      })
    } finally {
      if (id === serial) pending.value = ""
    }
    if (ok && id === serial) {
      resetChoices()
      emit("applied")
      await run({ fetchLive: !!workflow.value?.fetchLive })
    }
  }

  // 保留套数和所用方案，长文件名只截取前段。
  function orderName(suffix, limit) {
    const file = workflow.value.sourceMode === "file"
    const title = file ? (workflow.value.filename || "BOM").replace(/\.[^.]+$/, "") : (props.planName || "TuangParts 智能配单")
    const ending = (file ? ` × ${workflow.value.sets}套` : "") + suffix
    return title.slice(0, Math.max(0, limit - ending.length)) + ending
  }

  async function saveAsReceiptOrder() {
    if (!plan.value?.lineCount || pending.value || outdated.value || needsCheck.value) return
    error.value = ""
    const id = ++serial
    pending.value = "save-order"
    try {
      const res = await post("/api/purchase/orders/save", {
        name: orderName(` · ${plan.value.label}`, 80),
        planLabel: plan.value.label,
        batches: plan.value.batches,
      }, { quiet: true })
      if (id !== serial) return
      close()
      toast("已保存，可按实际到货量入库")
      emit("savedOrder", res.order)
    } catch (e) {
      if (id !== serial) return
      error.value = e.message
    } finally {
      if (id === serial) pending.value = ""
    }
  }

  async function exportPlan() {
    if (!plan.value || pending.value || outdated.value || needsCheck.value) return
    error.value = ""
    const id = ++serial
    pending.value = "export"
    exportedDir.value = ""
    try {
      let res
      if (workflow.value.sourceMode === "file") {
        if (!selectedFile.value) throw Error("请重新选择 BOM 文件后再导出。")
        res = await upload("/api/market/workflow/file/export", { file: selectedFile.value }, {
          ...fileFields(workflow.value.fetchLive),
          digest: workflow.value.digest,
        }, { quiet: true })
      } else {
        res = await post("/api/market/workflow/export", {
          ...choices,
          version: workflow.value.version,
          digest: workflow.value.digest,
          fetchLive: !!workflow.value.fetchLive,
          ...rules.value,
          plan: planKey.value,
        }, { quiet: true })
      }
      if (id !== serial || outdated.value) return
      exportedDir.value = res.dir
      toast(`已导出 ${res.count} 个配单文件`)
      await openPath(res.dir)
    } catch (e) {
      if (id !== serial) return
      error.value = e.message
    } finally {
      if (id === serial) pending.value = ""
    }
  }

  async function stageToStudio() {
    if (!props.studioReady || !catalogBatches.value.length || pending.value || outdated.value || needsCheck.value) return
    const id = ++serial
    error.value = ""
    pending.value = "stage"
    try {
      const res = await post("/api/studio/stage-batches", {
        name: orderName("", 64),
        request_id: newId(),
        batches: catalogBatches.value,
      }, { quiet: true })
      if (id !== serial) return
      close()
      emit("staged", res)
      toast(`已在 PartsStudio 生成 ${res.batchCount} 批待确认方案`)
    } catch (e) {
      if (id !== serial) return
      error.value = e.message
    } finally {
      if (id === serial) pending.value = ""
    }
  }

  return {
    open, pending, error, exportedDir, workflow, heading, sourceMode, selectedFile, sets, validSets,
    planKey, rules, ruleChanges, editingRules, canQuickOptimize, undoRules, quickOptimize, plan, catalogBatches, outdated,
    substitutesChecked, needsCheck, canApply, stageCount, choiceError,
    topups, topupsChecked, needsTopupCheck, needsSubstituteCheck, toggleTopupCoupon,
    lookupCode, chooseCode, toggleSubstitution,
    queryQuotes, stopQuotes, quoteProgress, quoteResult,
    close, openWith, switchSource, chooseFiles, run, applyToCart, saveAsReceiptOrder,
    exportPlan, stageToStudio,
  }
}
