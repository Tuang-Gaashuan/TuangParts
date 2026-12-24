import { onDeactivated, ref } from "vue"
import { post } from "../../api.js"
import { applyTopupToCart, flushCart, newId, quantity } from "../../flows.js"
import { money } from "../../market.js"
import { state, toast } from "../../state.js"

export const codeOK = it => /^C\d{3,12}$/.test(it.code || "")
export const readyRow = it => quantity(it.qty) && codeOK(it)
const normalize = code => String(code || "").trim().toUpperCase()

// 整单、分批已核项、补量后的复核共用同一条校验路径。核价不会提交方案。
export function useProposal({ busy, name, studio, active, onStage }) {
  const review = ref(null), autoTopup = ref(false)
  let generation = 0, signature = "", requestId = ""
  function close() {
    generation++
    if (busy.value === "review") busy.value = ""
    review.value = null
  }
  onDeactivated(close)

  async function reviewCart(codes) {
    if (busy.value || !active() || !studio.value) return
    const selected = codes && new Set(codes.map(normalize).filter(Boolean))
    const id = ++generation
    const current = () => id === generation && active()
    busy.value = "review"
    try {
      if (!await flushCart() || !current()) return
      const rows = selected ? state.cart.filter(it => selected.has(normalize(it.code))) : state.cart
      if (!rows.length) return toast("清单中未找到可提交的料号","error")
      if (rows.some(it => !readyRow(it))) return toast("所选行存在无效编码或数量，请先核对","error")
      const snapshot = JSON.stringify(state.cart)
      const items = rows.map(({code, qty, name, package:pkg, brand, spec}) =>
        ({code, qty, name, package:pkg, brand, spec}))
      const payload = {name:name.value.trim() || "TuangParts 缺料", items}
      const result = await post("/api/studio/review", payload, {quiet:true})
      if (!current()) return
      if (snapshot !== JSON.stringify(state.cart)) return toast("核对期间清单已更改，请重新提交","error")
      review.value = {...result, payload, snapshot}
    } catch (e) {
      if (current()) toast(e.message,"error")
    } finally { if (id === generation) busy.value = "" }
  }
  function coveredOnly() {
    const r = review.value
    if (!r || busy.value) return
    const missing = new Set((r.missingCodes || []).map(normalize))
    const codes = r.payload.items.map(x => x.code).filter(c => !missing.has(normalize(c)))
    close()
    return reviewCart(codes)
  }
  async function topup(tip) {
    const r = review.value
    if (!tip?.changes?.length || !r || busy.value) return
    const codes = r.payload.items.map(x => x.code)
    const subset = codes.length < state.cart.length
    const note = tip.note || tip.coupon + " · 预计净省 " + money(tip.reduceCents)
    if (!await applyTopupToCart(tip.changes, {note}) || review.value !== r || !active()) return
    close()
    return reviewCart(subset ? codes : undefined)
  }
  async function submit() {
    const r = review.value
    if (!r || r.blocked || busy.value || !active()) return
    if (r.snapshot !== JSON.stringify(state.cart) || state.cartConflict) {
      close()
      return toast("采购清单已变化，请重新核对。","error")
    }
    const input = {...r.payload, autoTopup:autoTopup.value}
    const next = JSON.stringify(input)
    if (!requestId || signature !== next) {
      requestId = newId()
      signature = next
    }
    const connection = studio.value?.connection
    busy.value = "stage"
    try {
      const result = await post("/api/studio/stage", {...input, digest:r.digest, request_id:requestId})
      requestId = ""
      if (studio.value?.connection !== connection)
        return toast("方案已发到切换前的工作台，请在原项目库确认")
      onStage(result, r.quote?.complete ? r.quote : null)
      toast("方案已提交至 PartsStudio，等待你确认")
    } catch { /* 失败保留请求编号，重试不会创建两份相同方案。 */ }
    finally { close(); busy.value = "" }
  }

  function reset() {
    close()
    requestId = signature = ""
  }
  return {review, autoTopup, reviewCart, coveredOnly, topup, submit, close, reset}
}
