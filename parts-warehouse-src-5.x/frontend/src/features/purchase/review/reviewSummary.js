import { money } from "../../../market.js"

export const kinds = {mall:"商城采购", external:"另计外购", stock:"库存取用", pending:"待询"}

export function net(cents) {
  if (cents == null) return "待核实"
  return cents < 0 ? "多付 " + money(-cents) : cents > 0 ? "净省 " + money(cents) : "持平"
}

export function modelChanged(row) {
  return row.original && row.model && row.original.toLowerCase() !== row.model.toLowerCase()
}

// 同一原行可能同时有型号变化、表内问题和核价警告。汇总和明细共用一份去重结果。
export function summarizeRows(sheet) {
  const warnings = new Map(), batches = new Map(), counts = {}
  let missingPrice = false
  for (const row of sheet.rows) {
    counts[row.kind] = (counts[row.kind] || 0) + 1
    if (row.kind === "external" && !(row.amountCents > 0)) missingPrice = true
    // 导出确认逐批展示，用一次分组代替每个导出按钮重新遍历整张表。
    if (row.kind === "mall") {
      if (!batches.has(row.batch)) batches.set(row.batch, [])
      batches.get(row.batch).push(row)
    }
    const notes = new Set(row.issues)
    if (notes.size || modelChanged(row)) warnings.set(row.line, notes)
  }
  for (const item of sheet.issues || []) {
    if (!warnings.has(item.line)) warnings.set(item.line, new Set())
    warnings.get(item.line).add(item.error)
  }
  const tabs = [["all", "全部", sheet.rows.length]]
  for (const [kind, label] of Object.entries(kinds)) tabs.push([kind, label, counts[kind]])
  tabs.push(["issues", "需核对", warnings.size])
  const externalCost = !missingPrice ? money(sheet.externalCents)
    : sheet.externalCents ? "已知 " + money(sheet.externalCents) + " · 有缺价" : "待核价"
  return {warnings, counts, batches, externalCost, choices:tabs.filter(([, , count]) => count)}
}
