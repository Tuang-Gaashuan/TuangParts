import { onBeforeUnmount, ref, watch } from "vue"
import { DESKTOP } from "../api.js"
import { accountState, workspace, needLogin, setProfile, toast } from "../state.js"
import { social, loadSocial } from "../services/sharing.js"

// 站主重连仍使用本机数据。好友需要先确认身份，再挂载独立仓库的页面。
export function useAccountRecovery(enterWarehouse, loadSettings) {
  const opening = ref(true), reconnecting = ref(false), restoreError = ref("")
  let retryTimer, retryDelay = 4000, pairedRun = 0, deviceRead = 0, disposed = false

  function stopReconnect() {
    retryDelay = 4000
    clearTimeout(retryTimer)
    reconnecting.value = false
    restoreError.value = ""
  }

  async function readDevice() {
    const profile = workspace.profileVersion, id = ++deviceRead
    try {
      const device = await social("device", {}, {quiet:true})
      if (disposed || profile !== workspace.profileVersion || id !== deviceRead) return
      workspace.device = device
      if (device.setup && DESKTOP && !accountState.user) syncPaired()
      return device
    } catch { return null }
  }

  function tryAgain() {
    if (reconnecting.value && !document.hidden) restore()
  }

  async function restore() {
    const profile = workspace.profileVersion, original = workspace.device
    const current = () => !disposed && profile === workspace.profileVersion && !accountState.user && !accountState.authOpen
    if (!current() || !original?.saved || workspace.resuming) return
    clearTimeout(retryTimer)
    workspace.resuming = true
    try {
      const result = await social("resume", {}, {quiet:true})
      if (!current()) return
      if (!!result.user.primary !== original.savedPrimary) throw Error("本机登录账号已更改，请重新选择仓库")
      stopReconnect()
      if (result.user.primary) {
        // 后台重连保留本机仓库的表单、清单与草稿。
        accountState.session = result.session
        accountState.user = result.user
        loadSocial(true).catch(() => {})
      } else {
        setProfile(result)
      }
    } catch (e) {
      if (!current()) return
      const device = await readDevice()
      if (!current()) return
      if (device && (!device.saved || device.savedPrimary !== original.savedPrimary)) {
        stopReconnect()
        if (opening.value) enterWarehouse()
        workspace.resuming = false
        needLogin("home")
        toast(e.message, "error")
        return
      }
      if (!reconnecting.value && !opening.value) toast("本机仓库可继续使用，联网后将自动重连。")
      reconnecting.value = true
      restoreError.value = e.message
      retryTimer = setTimeout(tryAgain, retryDelay)
      retryDelay = Math.min(60000, retryDelay * 2)
    } finally {
      workspace.resuming = false
    }
  }

  function chooseAnother(login) {
    if (workspace.resuming) return
    stopReconnect()
    enterWarehouse()
    if (login) needLogin("home")
  }

  async function start() {
    const profile = workspace.profileVersion
    const device = await readDevice()
    if (disposed || profile !== workspace.profileVersion) return
    if (!device?.saved || device.savedPrimary) enterWarehouse()
    else loadSettings()
    if (device?.saved) restore()
  }

  async function syncPaired() {
    if (!DESKTOP || !workspace.device?.setup || accountState.user) return
    const seq = ++pairedRun, device = workspace.device, profile = workspace.profileVersion
    const current = () => seq === pairedRun && device === workspace.device &&
      profile === workspace.profileVersion && !accountState.user
    try {
      const cloud = await social("paired_sync", {}, {quiet:true})
      if (current()) device.cloud = cloud
    } catch {
      if (current()) device.cloud = {...device.cloud, offline:true}
    }
  }

  watch(() => accountState.authOpen, opened => {
    if (!opened) tryAgain()
  })
  watch(() => workspace.device?.saved, saved => {
    if (saved === false) stopReconnect()
  })
  onBeforeUnmount(() => {
    disposed = true
    pairedRun++
    stopReconnect()
  })
  return { opening, reconnecting, restoreError, tryAgain, chooseAnother, start, syncPaired, readDevice, stopReconnect }
}
