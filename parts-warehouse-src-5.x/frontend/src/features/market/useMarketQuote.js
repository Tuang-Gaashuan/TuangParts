import { computed, ref, shallowRef } from "vue"
import { post } from "../../api.js"
import { flushCart } from "../../flows.js"
import { state } from "../../state.js"

// 手填价跟随清单版本。切页可保留已核小计，清单变化时不能沿用旧金额。
export function useMarketQuote(inMarket) {
  const result = shallowRef(null), entered = shallowRef(null)
  const checking = ref(false), loading = ref(false), issue = ref("")
  const quote = computed(() => result.value && !state.cartDirty && !state.cartConflict &&
    result.value.version === state.cartVersion ? result.value : null)
  const sourceLabel = computed(() => quote.value?.capturedAt
    ? "购物车核价 · " + new Date(quote.value.capturedAt).toLocaleTimeString("zh-CN", {hour12:false})
    : ({entered:"已填全部券前小计", mixed:"手填与历史混合", history:"历史报价"})[quote.value?.priceSource])
  let request = 0

  function invalidate(clearInput = false) {
    request++
    loading.value = checking.value = false
    result.value = null
    issue.value = ""
    if (clearInput) entered.value = null
  }

  function keepPrice(q) {
    if (!inMarket() || q.version !== state.cartVersion) return
    result.value = q
    entered.value = {
      version:q.version, capturedAt:q.capturedAt, dropPercent:q.dropPercent,
      observed:q.lines.filter(x => x.entered).map(x => ({
        code:x.code, qty:x.actual, amountCents:x.amountCents, excluded:x.excluded
      }))
    }
  }

  async function price() {
    if (!inMarket() || loading.value) return
    const id = ++request
    const current = () => id === request && inMarket()
    issue.value = ""
    loading.value = true
    try {
      if (!await flushCart()) throw Error("采购清单尚未保存，请先回到采购页处理。")
      if (!current()) return
      const version = state.cartVersion
      const input = entered.value?.version === version ? entered.value : {version}
      const data = await post("/api/market/estimate", input, {quiet:true})
      if (current() && state.cartVersion === version) {
        result.value = {...data.quote, version, capturedAt:input.capturedAt}
      }
    } catch (e) {
      if (current()) {
        result.value = null
        issue.value = e.message
      }
    } finally {
      if (current()) loading.value = false
    }
  }

  function resetInput() {
    entered.value = null
    return price()
  }
  return {quote, entered, sourceLabel, checking, loading, issue, invalidate, keepPrice, price, resetInput}
}
