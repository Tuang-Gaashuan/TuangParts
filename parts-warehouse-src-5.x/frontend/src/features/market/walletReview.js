// 官网、扩展和历史表共用的核对规则。仅返回建议，写入始终等用户确认。
export const changes = p => p?.rows?.filter(r => r.status !== r.current) || []
export const partial = s => !!(s?.partial || (s?.totalPages && s.pages < s.totalPages))
export const missing = s => partial(s) ? [] : s?.missing || []
export const pages = s => s?.totalPages ? s.pages + "/" + s.totalPages : s?.pages || 0
export const needsReview = p => !!(partial(p?.scan) || p?.scan?.skipped || p?.unmatched?.length || missing(p?.scan).length)
export const kind = row => row.condition ? "condition" :
  row.current === "public" && row.status === "held" ? "regular" : "state"

export function suggested(plan) {
  if (plan.snapshot?.source === "archive") return []
  return changes(plan).filter(r => r.selected && kind(r) === "regular").map(r => r.key)
}

export function initialSelection(plan) {
  const rows = changes(plan)
  const [single] = rows
  if (rows.length === 1 && plan.snapshot?.source !== "archive" && single.selected && !single.condition &&
      single.current === "held" && single.status === "used") return new Set([single.key])
  return new Set(suggested(plan))
}
