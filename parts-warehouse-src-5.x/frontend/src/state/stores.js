import { reactive } from "vue"

// 设备和两种版本号属于应用实例，切仓时仍要保留，以便拒绝旧仓库的异步回包。
export const workspace = reactive({
  device: null, resuming: false, profileBusy: false,
  profileVersion: 0, dataVersion: 0, lowCount: 0, settings: null,
})
export function changed() {
  workspace.dataVersion++
}

// 各模块使用同一份初始值定义和重置逻辑，避免切仓时遗漏新增字段。
const resets = []
function profileStore(defaults) {
  const store = reactive(defaults())
  resets.push(() => Object.assign(store, defaults()))
  return store
}
export const accountState = profileStore(() => ({
  session: "", user: null, authOpen: false, authJoin: false, authReturn: "",
}))
export const sharing = profileStore(() => ({
  inbox: null, sharedOffer: null, socialFailed: "",
}))
export const cartState = profileStore(() => ({
  cart: [], cartVersion: 0, cartReady: false, cartDirty: false, cartBusy: false, cartConflict: false,
}))
// 设置与采购共用最近一次连接结果。项目列表只保留在当前仓库会话中。
export const studioState = profileStore(() => ({ report: null }))
export const marketState = profileStore(() => ({
  marketCount: 0, marketNotice: null, couponVersion: 0,
}))
export const ui = profileStore(() => ({
  recentOpen: false, settingsOpen: false, settingsTab: "path", toast: null, confirm: null,
}))

// 只收纳跨页定位与交接参数。当前页的筛选、草稿、弹窗、网络状态归页面实例所有。
export const route = profileStore(() => ({
  page: "home",
  group: "", groupRoute: 0, sub: "", targetKey: null, itemJump: 0, q: "", stockScope: "both",
  friendsTab: "find", friendsQuery: "", friendSource: "", shareItem: null,
  borrowItem: null, borrowBinding: null,
  marketJump: 0, marketTab: "matches", intakeTab: "", bom: null, restockTarget: null,
  cartLabel: "", stageCovered: null, openWorkflow: false, purchaseTab: "",
}))

export function resetStores(account) {
  workspace.profileVersion++
  workspace.settings = null
  workspace.lowCount = 0
  for (const reset of resets) reset()
  accountState.session = account.session || ""
  accountState.user = account.user || null
  changed()
}
