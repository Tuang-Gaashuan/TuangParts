import { accountState, marketState, route, sharing, workspace } from "./stores.js"
import { toast } from "./ui.js"

// 桌面与浏览器共用内存导航。页面组件由 shell 注册，导航和业务模块不导入 Vue 页面。
export const navigation = [
  ["仓库", [
    ["home", "工作台", "workspace"], ["browse", "元件库存", "grid"],
    ["intake", "入库", "box-in"], ["lowstock", "补货提醒", "alert"], ["ledger", "出入账本", "receipt"],
  ]],
  ["项目", [
    ["boms", "BOM 项目", "folder"], ["outbound", "核料出库", "box-out"],
    ["purchase", "采购与收货", "cart"], ["market", "立创领券", "ticket"], ["assistant", "备料助手", "spark"],
  ]],
  ["协作与资料", [["friends", "好友共享", "people"], ["brands", "品牌库", "tag"]]],
]
export const pageNames = new Map([...navigation.flatMap(([,items]) => items), ["search", "全库搜索"]])
const params = {
  browse: ["sub", "group", "groupRoute", "targetKey"],
  search: ["q", "stockScope"],
  intake: ["intakeTab"],
  outbound: ["bom"],
  lowstock: ["restockTarget"],
  market: ["marketTab", "marketJump"],
  friends: ["friendSource", "friendsTab", "friendsQuery", "borrowItem", "borrowBinding", "shareItem"],
  purchase: ["cartLabel", "stageCovered", "openWorkflow", "purchaseTab"],
}

export function go(page, extra = {}) {
  if (!pageNames.has(page)) return false
  for (const key of params[page] || []) {
    if (Object.hasOwn(extra, key)) route[key] = extra[key]
  }
  if (page === "browse" && extra.targetKey) route.itemJump++
  if (page === "market") marketState.marketNotice = null
  route.page = page
  return true
}

// 侧栏返回已打开的页面时保留现场。明确的定位请求才重选目标。
export function visit(page) {
  if (page === "friends" && route.page === page) {
    go(page, {friendsTab:"find", friendsQuery:"", borrowItem:null, borrowBinding:null, friendSource:""})
  } else go(page)
}
export function needLogin(dest = "friends", join = false) {
  if (workspace.resuming) return toast("正在连接共享站，请稍候")
  accountState.authJoin = !!join && !accountState.user?.remote
  accountState.authOpen = true
  accountState.authReturn = dest
}
export function findFriend(item, qty = 1, binding = null) {
  if (!accountState.user) return needLogin()
  go("friends", {
    friendSource: route.page, friendsTab:"find", friendsQuery:item.name || item.code || "",
    borrowBinding:binding,
    borrowItem:{name:item.name,brand:item.brand,package:item.package,spec:item.spec,code:item.code,qty},
  })
}
export function inventory(group = "") {
  go("browse", {sub:"", group, groupRoute:route.groupRoute+1, targetKey:null})
}
export function locate(item) {
  if (item.friend) return openShared(item)
  go("browse", {sub:item.sub, targetKey:JSON.stringify(item.key)})
}
export function openShared(item, qty = 1, binding = null) {
  if (accountState.session && item.friend) sharing.sharedOffer = {...item, initial:qty, binding}
}
