import { get, post } from "../../api.js"
import { ask, changed, go, toast } from "../../state.js"
import { appendCart, clone } from "../../flows.js"

// 仅确认后的保存、预留和领用会修改仓库。每次成功只发一次数据变更通知，核料由页面按需刷新。
export function useProjectActions(draft, allocation, projectName) {
  const { project, busy, active, locked, valid, dirty, saveError, payload, reset } = draft
  const { plan, calculating, calculate, issueReason, reserveReason, localCount, friendCount } = allocation

  async function reconcile(mode) {
    const text = mode === "sheet" ? "按 Excel 可见列更新项目，变更物料或匹配快照的行需重选库存。"
      : "用保存记录恢复项目表，放弃表格中的这些改动。"
    if (busy.value || !await ask(text, {okText:"确认并保存"}) || !active.value) return
    busy.value = true
    try {
      const { id, revision } = project
      await post("/api/boms/save", {id, revision, resolveExcel:mode})
      changed()
      const { item, hold } = await get("/api/boms/get", {id})
      reset({ ...item, items:hold?.items || item.items, copies:hold?.copies || item.copies, held:!!hold })
      toast("已核对项目表")
    } catch (e) { saveError.value = e.message }
    finally { busy.value = false }
  }

  async function save() {
    if (locked.value || busy.value || !valid.value) return
    if (!project.name.trim()) {
      projectName.value?.focus()
      return toast("请输入项目名称", "error")
    }
    busy.value = true
    saveError.value = ""
    try {
      const result = await post("/api/boms/save", payload())
      project.id = result.id
      project.revision = result.revision
      dirty.value = false
      changed()
      toast("已按单板用量保存项目 · " + project.copies + " 套")
    } catch (e) { saveError.value = e.message }
    finally { busy.value = false }
  }

  async function apply(action) {
    if (busy.value || action !== "release" && issueReason.value || action === "reserve" && reserveReason.value) return
    const labels = {reserve:"预留可用库存", release:"释放预留", issue:"整单出库", partial:"部分出库"}
    const qty = localCount.value
    const descriptions = {
      release:"其他项目将可以使用这些库存。", reserve:"预留 " + qty + " 件，库存总量不变。",
      issue:"将扣减 " + qty + " 件库存。",
      partial:"先扣减 " + qty + " 件，剩余 " + plan.value?.shortage + " 件保存在「BOM 项目 → 待补领」。"
    }
    const request = {...clone(payload()), digest:plan.value?.digest, action}
    const credit = friendCount.value && ["issue","partial"].includes(action)
      ? "\n好友已实领 " + friendCount.value + " 件，不重复扣本机库存。" : ""
    const text = (project.name || "临时需求") + " · " + labels[action] + "\n" + descriptions[action] + credit
    if (!await ask(text, {okText:labels[action]}) || !active.value) return
    if (request.digest !== plan.value?.digest || calculating.value) return toast("核料结果已更新，请重新确认", "error")
    busy.value = true
    try {
      const result = await post("/api/boms/action", request)
      changed()
      toast(result.message)
      if (action === "reserve" || action === "release") project.held = action === "reserve"
      else {
        reset()
        if (active.value) go("boms")
      }
    } catch { calculate() }
    finally { busy.value = false }
  }

  function toCart() {
    const current = plan.value
    if (!current || busy.value || calculating.value) return
    appendCart(current.results.flatMap((row,i) => row.missing ? [{
      ...row.item, code:row.supplierCode, qty:row.missing,
      batchId:current.batchId, rootIndex:current.rootIndices[i]
    }] : []), project.name)
  }

  return { reconcile, save, apply, toCart }
}
