// 公共入口。模块初始化与切仓只依赖状态和导航，不依赖 API 或页面组件。
import { reactive, toRefs } from "vue"
import { accountState, cartState, marketState, route, sharing, ui, workspace, resetStores } from "./state/stores.js"
import { clearFeedback } from "./state/ui.js"
import { go } from "./state/navigation.js"

export { accountState, cartState, marketState, route, sharing, ui, workspace, changed } from "./state/stores.js"
export { ask, answer, toast, uiGet, uiSet } from "./state/ui.js"
export { go, needLogin, inventory, locate, openShared, findFriend } from "./state/navigation.js"

export function setProfile(account = {}, dest = "home") {
  clearFeedback()
  resetStores(account)
  go(dest)
}

export const state = reactive({
  ...toRefs(accountState), ...toRefs(cartState), ...toRefs(marketState),
  ...toRefs(route), ...toRefs(sharing), ...toRefs(ui), ...toRefs(workspace),
})
