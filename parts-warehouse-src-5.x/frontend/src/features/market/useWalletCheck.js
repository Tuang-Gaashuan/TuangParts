import { computed, onActivated, onBeforeUnmount, onDeactivated, ref, shallowRef, watch } from "vue"
import { DESKTOP } from "../../api.js"
import { native } from "../../market.js"
import { state } from "../../state.js"
import { changes, missing, needsReview, pages, partial } from "./walletReview.js"

const quiet = {quiet:true}
const throttle = 15 * 60_000
export const previewTTL = 10 * 60_000

// 同一个仓库只允许一次自动检查。切页不重开商城，只暂停本页的进度查询。
export function useWalletCheck(open) {
  const profile = state.profileVersion
  const checking = ref(false), checked = shallowRef(null)
  const progress = shallowRef(null), stopping = ref(false), stopError = ref(false)
  let lastCheck = 0, checkRequest = 0, checkExpiry, progressTimer
  let active = true, probing = false, polling = false, disabledAt = 0
  const inMarket = () => active && state.page === "market" && state.profileVersion === profile
  const visible = () => inMarket() && !document.hidden && !open.value
  const expiresAt = p => (p.snapshot?.capturedAt || lastCheck) + previewTTL

  const status = computed(() => {
    if (checking.value) {
      if (stopping.value) return "正在停止检查…"
      if (stopError.value) return "停止失败，请重试"
      const p = progress.value
      return p?.running ? "已读 " + pages(p) + " 页 · 已识别 " + p.matched + " 张" : "正在检查…"
    }
    const p = checked.value
    if (!p) return ""
    if (p.loginRequired) return "请重新登录立创商城"
    if (p.failed) return "自动检查未完成"
    if (p.cancelled) return "已停止检查，持券未变"
    const n = changes(p).length
    const absent = missing(p.scan).length
    if (absent) return (n ? n+" 张待确认 · " : "") + absent + " 张已领券本次未见"
    if (n) return n+" 张待确认"+(partial(p.scan) ? " · 仅读取了部分页面" : "")
    if (needsReview(p)) return "有未核实的券，请复核"
    return p.empty ? "暂无可同步的品牌券" : "本机记录已一致"
  })
  const checkAction = computed(() => {
    if (checking.value) return progress.value && !stopping.value ? "停止" : ""
    if (checked.value?.cancelled) return ""
    if (checked.value?.loginRequired) return "重新登录"
    if (checked.value?.failed) return "手动同步"
    return changes(checked.value).length ? "核对变化" : "查看详情"
  })
  function resetProgress() {
    clearTimeout(progressTimer)
    progress.value = null
    stopping.value = stopError.value = false
  }
  function invalidate() {
    checkRequest++
    probing = polling = false
    disabledAt = 0
    clearTimeout(checkExpiry)
    resetProgress()
    checked.value = null
    checking.value = false
  }

  function scheduleProgress() {
    clearTimeout(progressTimer)
    if (!checking.value || stopping.value || polling || !visible()) return
    const id = checkRequest
    progressTimer = setTimeout(() => poll(id), 2000)
  }
  async function poll(id) {
    if (id !== checkRequest || !checking.value || stopping.value || !visible()) return
    polling = true
    if (!progress.value) progress.value = {}
    try {
      const p = await native("wallet-progress", {}, quiet)
      if (id === checkRequest && checking.value && visible()) progress.value = p
    } catch { /* 进度不可用时仍可停止，不影响最终预览。 */ }
    finally {
      if (id === checkRequest) {
        polling = false
        scheduleProgress()
      }
    }
  }
  async function stopCheck() {
    if (!checking.value || stopping.value) return
    const id = checkRequest
    stopping.value = true
    stopError.value = false
    try {
      const result = await native("wallet-stop", {}, quiet)
      if (id === checkRequest && checking.value && result.stopped) return
    } catch { /* 保留停止入口以便重试。 */ }
    if (id === checkRequest && checking.value) {
      stopping.value = false
      stopError.value = true
    }
  }
  async function check() {
    if (!DESKTOP || !visible() || checking.value || probing ||
        Date.now() - Math.max(lastCheck, disabledAt) < throttle) return
    const id = ++checkRequest
    probing = true
    try {
      const prefs = await native("wallet-state", {}, quiet)
      if (id !== checkRequest || !visible()) return
      if (!prefs.remembered || !prefs.automatic) {
        disabledAt = Date.now()
        return
      }
      lastCheck = Date.now()
      checking.value = true
      const result = await native("wallet-auto", {}, quiet)
      if (id !== checkRequest || expiresAt(result) <= Date.now()) return
      checked.value = result
    } catch {
      if (id === checkRequest && checking.value) checked.value = {failed:true}
    } finally {
      if (id === checkRequest) {
        probing = polling = false
        resetProgress()
        checking.value = false
        // 敏感预览即使在后台也限时清除。此定时器只清内存，不重连也不轮询。
        const p = checked.value
        if (p) checkExpiry = setTimeout(invalidate, p.cancelled ? 4500 : expiresAt(p)-Date.now())
      }
    }
  }

  function resume() {
    if (checked.value && expiresAt(checked.value) <= Date.now()) invalidate()
    scheduleProgress()
  }
  function pause() {
    active = false
    document.removeEventListener("visibilitychange", resume)
    clearTimeout(progressTimer)
  }
  watch([open, checking, stopping], scheduleProgress)
  onActivated(() => {
    active = true
    document.addEventListener("visibilitychange", resume)
    resume()
  })
  onDeactivated(pause)
  onBeforeUnmount(() => {
    pause()
    invalidate()
  })
  return {check, checking, checked, status, checkAction, invalidate, stopCheck, expiresAt}
}
