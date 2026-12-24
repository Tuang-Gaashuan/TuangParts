import { computed, ref } from "vue"
import { state, ask, toast, changed } from "../../state.js"
import { social, loadSocial } from "../../flows.js"
import { shareActions } from "../../shareTerms.js"

// 页面不再单独轮询。账号级刷新由 flows 合并，写入和预览共用一个操作锁。
export function useFriendActions(active, error, onSuccess) {
  const working = ref(false)
  const refreshing = ref(false)
  const busy = computed(() => working.value || refreshing.value)
  const profile = state.profileVersion

  async function refresh(force = false) {
    if (!active.value || !state.user || refreshing.value) return
    refreshing.value = true
    try { await loadSocial(true, force === true) }
    catch { /* loadSocial 将当前账号的连接错误显示在页首。 */ }
    finally { refreshing.value = false }
  }

  async function run(action, payload, success, confirmText = "", onError) {
    if (!active.value || busy.value || !state.user?.id) return
    if (error.value && action !== "retry") return toast("连接恢复后请先刷新核对", "error")
    if (confirmText && !await ask(confirmText, {
      okText: shareActions[action] || "确认", danger: ["remove", "reject", "cancel"].includes(action)
    })) return
    if (!active.value || busy.value || profile !== state.profileVersion) return

    working.value = true
    try {
      const result = await social(action, payload, { quiet: action === "add" })
      if (profile !== state.profileVersion) return
      if (result.credited || ["direct", "publish", "withdraw", "retry"].includes(action)) changed()
      const settled = result.state === "completed"
      const message = result.credited ? "已领用 " + payload.qty + " 件，已计入本次备料"
        : settled ? "已确认收到，本次共享完成" : success
      toast(result.message || message, result.pending || result.credited === false ? "error" : "info")
      onSuccess(action, result)
      await refresh()
      return result
    } catch (e) {
      if (profile === state.profileVersion) {
        onError?.(e.message)
        await refresh()
      }
    } finally { working.value = false }
  }

  async function previewDirect(loan) {
    if (busy.value || !active.value || error.value) return
    working.value = true
    try { return await social("direct_preview", { id: loan.id, mode: loan.mode || "loan" }) }
    catch { await refresh() }
    finally { working.value = false }
  }

  return { busy, refresh, run, previewDirect }
}
