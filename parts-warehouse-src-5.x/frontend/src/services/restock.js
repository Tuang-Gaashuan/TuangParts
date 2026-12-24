import { get } from "../api.js"
import { cartState, workspace } from "../state.js"

const revision = () => [workspace.profileVersion, workspace.dataVersion, cartState.cartVersion].join("/")
let badgeSource

// 只有默认口径的详情能同时给出侧栏数量。暂停、常备或自定义阈值不覆盖默认角标。
export function readRestock(params) {
  const key = revision()
  const result = get("/api/lowstock", params, {quiet:true})
  if (!params || (!params.pinned && !params.paused && params.scope === "default" &&
      params.threshold === 10 && params.chipThreshold === 2)) {
    const source = {key}
    badgeSource = source
    result.then(({pending}) => {
      if (key === revision() && badgeSource === source) workspace.lowCount = pending
    }, () => { if (badgeSource === source) badgeSource = null })
  }
  return result
}
export function refreshLowBadge() {
  if (badgeSource?.key !== revision()) readRestock(null)
}
