import { computed, nextTick, onActivated, onBeforeUnmount, onDeactivated, ref, shallowRef } from "vue"
import { post } from "../../api.js"
import { useActiveLoad } from "../../composables/useActiveLoad.js"
import { loadCart, flushCart, number } from "../../flows.js"
import { acceptMarketBoard } from "../../market.js"
import { state, toast } from "../../state.js"
import { useMarketQuote } from "./useMarketQuote.js"

const hour = 3600_000

// 公开活动 6 小时检查一次，24 小时失效。按下一次真正影响列表的时间唤醒。
function nextChange(board) {
  const time = Date.parse(board.now), fetched = Date.parse(board.fetchedAt)
  const dates = [fetched + 24*hour, Date.parse(board.prefs.muteUntil)]
  if (board.prefs.mode !== "off") {
    dates.push(board.problem ? time + 15*60_000 : fetched + 6*hour)
  }
  for (const coupon of board.coupons) {
    const end = Date.parse(coupon.end)
    dates.push(end + 1000, end - 48*hour)
  }
  return Math.min(...dates.filter(d => d > time))
}

export function useMarketBoard(wallet) {
  const profile = state.profileVersion
  const board = shallowRef(null), failure = ref("")
  const reading = ref(false), saving = ref(false)
  const busy = computed(() => reading.value || saving.value)
  const active = computed(() => board.value?.prefs.mode !== "off")
  const muted = computed(() => Date.parse(board.value?.prefs.muteUntil) > Date.now())
  const hasCoded = computed(() => state.cart.some(c => /^C\d{3,12}$/i.test(c.code || "")))
  let timer, request = 0, mounted = true, checkOnEntry = false, due = Infinity
  const inMarket = () => mounted && state.profileVersion === profile && state.page === "market"
  const estimate = useMarketQuote(inMarket)

  function schedule() {
    clearTimeout(timer)
    if (!inMarket() || document.hidden || !Number.isFinite(due)) return
    const ms = Math.min(2147483647, Math.max(due-Date.now()+100, 500))
    timer = setTimeout(wake, ms)
  }
  function wake() {
    clearTimeout(timer)
    if (!inMarket() || document.hidden) return
    if (due > Date.now()) return schedule()
    if (busy.value || estimate.checking.value) timer = setTimeout(wake, 3000)
    else reload()
  }
  function checkWallet() {
    if (!inMarket() || !checkOnEntry || busy.value || failure.value) return
    checkOnEntry = false
    if (board.value?.fetchedAt && !board.value.stale) wallet.value?.check()
  }

  async function load(refresh = "cache", autoQuote = true, current = inMarket) {
    if (!current()) return false
    const id = ++request
    const valid = () => id === request && current()
    reading.value = true
    failure.value = ""
    try {
      if (!state.cartReady && !await loadCart()) throw Error("无法读取采购清单，请重新读取。")
      if (!valid()) return false
      if (!await flushCart()) throw Error("采购清单未保存，请先回到采购页处理。")
      if (!valid()) return false
      const data = await post("/api/market/read", {refresh}, {quiet:true})
      if (!valid()) return false
      const changed = data.fetchedAt !== board.value?.fetchedAt || data.stale !== board.value?.stale
      if (changed && !wallet.value?.checking) wallet.value?.invalidate()
      board.value = data
      acceptMarketBoard(data, changed || refresh === "force")
      due = nextChange(data)
      schedule()
      if (autoQuote || changed) {
        estimate.invalidate()
        if (hasCoded.value) estimate.price()
      }
      if (refresh === "force" && !data.problem) toast("已更新 " + number(data.coupons.length) + " 张有效期内的公开券")
      return true
    } catch (e) {
      if (valid()) failure.value = e.message
      return false
    } finally {
      if (id === request) {
        reading.value = false
        if (current()) checkWallet()
      }
    }
  }

  // 失活时取消 watch 依赖，重入仅在数据、清单、报价源或时效变化后补读。
  const reload = useActiveLoad([
    () => state.cartVersion, () => state.settings?.studio_dir, () => state.dataVersion
  ], ([version, studio], previous, current) => {
    if (version !== previous[0] || studio !== previous[1]) estimate.invalidate(true)
    return load("auto", true, current)
  }, {enabled:() => !saving.value})

  onActivated(async () => {
    mounted = true
    checkOnEntry = true
    document.addEventListener("visibilitychange", wake)
    await nextTick()
    if (!inMarket() || busy.value) return
    if (due <= Date.now() || failure.value || estimate.issue.value) return reload()
    schedule()
    checkWallet()
  })
  function pause() {
    mounted = false
    document.removeEventListener("visibilitychange", wake)
    clearTimeout(timer)
    request++
    if (reading.value || estimate.loading.value) {
      reading.value = false
      estimate.invalidate()
      reload()
    }
  }
  onDeactivated(pause)
  onBeforeUnmount(pause)

  async function prepareWallet() {
    if (!board.value?.fetchedAt || board.value.stale) await load("force", false)
    if (!board.value?.fetchedAt || board.value.stale) throw Error("暂时无法刷新公开活动，请联网后重试")
  }

  async function save(fields) {
    if (!inMarket() || busy.value) return false
    saving.value = true
    try {
      const {prefs} = await post("/api/market/preferences", fields)
      if (prefs.mode === "off" || fields.mute) state.marketNotice = null
      if ("mark" in fields) {
        state.couponVersion++
        estimate.invalidate()
        if (!wallet.value?.checking) wallet.value?.invalidate()
      }
      if (!inMarket()) reload()
      else await load(fields.mode && fields.mode !== "off" ? "auto" : "cache", "mark" in fields)
      return true
    } catch {
      return false
    } finally {
      saving.value = false
    }
  }
  return {board,busy,active,muted,hasCoded,failure,estimate,load,reload,save,prepareWallet}
}
