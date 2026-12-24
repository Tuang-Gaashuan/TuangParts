import { nextTick, onBeforeUnmount, onMounted, watch } from "vue"
import { workspace, route, sharing, accountState, cartState } from "../state.js"
import { get } from "../api.js"
import { loadSocial, pollSocial, expireSocial, resetSocial } from "../services/sharing.js"
import { loadCart } from "../services/cart.js"
import { refreshLowBadge } from "../services/restock.js"
import { resetMarket, checkMarket } from "../market.js"
import { useAccountRecovery } from "./useAccountRecovery.js"
import { applyLook } from "../theme.js"

// 应用级任务只在根组件注册一次。页面数据读取由各页的 useActiveLoad 管理。
export function useWarehouse() {
  let settingsRequest = 0
  async function loadSettings() {
    const id = ++settingsRequest
    try {
      const { settings } = await get("/api/settings")
      if (id !== settingsRequest) return
      workspace.settings = settings
      applyLook(settings)
    } catch { /* 无法读取时保留当前外观。 */ }
  }
  const {
    opening, reconnecting, restoreError, tryAgain, chooseAnother, start, syncPaired, readDevice, stopReconnect,
  } = useAccountRecovery(enterWarehouse, loadSettings)

  let shareTimer, marketTimer
  function enterWarehouse() {
    opening.value = false
    clearTimeout(shareTimer)
    clearTimeout(marketTimer)
    resetMarket()
    resetSocial()
    checkMarket(true)
    refreshLowBadge()
    loadSettings()
    loadCart()
    if (accountState.user) loadSocial(true).catch(()=>{})
  }
  watch(() => workspace.profileVersion, () => {
    stopReconnect()
    readDevice()
    enterWarehouse()
  })

  function scheduleMarket() {
    clearTimeout(marketTimer)
    if (route.page === "market") return
    marketTimer = setTimeout(() => {
      if (route.page === "market") return
      checkMarket(true)
    }, 3500)
  }
  watch(() => route.page, page => {
    if (page === "market") clearTimeout(marketTimer)
  })
  watch([() => workspace.profileVersion, () => workspace.dataVersion, () => cartState.cartVersion, () => cartState.cartReady],
    ([profile, data, , ready], [oldProfile, oldData, , wasReady]) => {
      if (opening.value || profile !== oldProfile) return
      // 载入已有清单不会修改仓库。首次角标与打开仓库时的接口均读取同一份已保存数据。
      if (ready && !wasReady && data === oldData) return
      // 同一轮购物清单和库存变更合并刷新。补货详情的默认结果可直接提供角标。
      nextTick(refreshLowBadge)
      scheduleMarket()
      if (data === oldData) return
      clearTimeout(shareTimer)
      if (accountState.user && !accountState.user.offline && sharing.inbox?.catalog?.local) {
        shareTimer = setTimeout(() => {
          if (workspace.profileVersion === profile) loadSocial(true).catch(()=>{})
        },350)
      } else if (!accountState.user && workspace.device?.setup && workspace.device.cloud?.enabled) {
        shareTimer = setTimeout(syncPaired,350)
      }
    })

  let interval, cloudInterval, cloudTicks = 0
  function visible() {
    if (document.hidden) return
    tryAgain()
    if (opening.value) return
    expireSocial()
    checkMarket()
    if (accountState.user && !accountState.user.offline) loadSocial(true).catch(()=>{})
  }
  function pollCloud() {
    if (opening.value) return
    cloudTicks++
    if (document.hidden && cloudTicks % 4) return
    if (accountState.user) pollSocial()
    else if (workspace.device?.setup && cloudTicks % 4 === 0) syncPaired()
  }
  onMounted(() => {
    start()
    window.addEventListener("online",tryAgain)
    window.addEventListener("focus",visible)
    document.addEventListener("visibilitychange",visible)
    interval = setInterval(()=>{if(!opening.value)checkMarket()},60000)
    cloudInterval = setInterval(pollCloud,8000)
  })
  onBeforeUnmount(() => {
    resetSocial()
    resetMarket()
    settingsRequest++
    clearTimeout(shareTimer)
    clearTimeout(marketTimer)
    clearInterval(interval)
    clearInterval(cloudInterval)
    window.removeEventListener("online",tryAgain)
    window.removeEventListener("focus",visible)
    document.removeEventListener("visibilitychange",visible)
  })
  return { opening, reconnecting, restoreError, tryAgain, chooseAnother, loadSettings }
}
