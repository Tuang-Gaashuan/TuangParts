import { computed, reactive, ref, shallowRef } from "vue"
import { get, post } from "../../api.js"
import { newId, quantity } from "../../flows.js"
import { ask, changed, toast, workspace } from "../../state.js"
import { useActiveLoad } from "../../composables/useActiveLoad.js"

// 草稿跟随当前仓库的单号和明细 ID。刷新保留本次实收，使用新的已收数。
export function useReceiptOrders(busy) {
  const orders = shallowRef([])
  const selected = ref("")
  const drafts = reactive(new Map())
  const failure = ref(""), loading = ref(false)
  const checking = shallowRef(null)
  const order = computed(() => orders.value.find(o => o.id === selected.value))
  const rows = computed(() => drafts.get(selected.value)?.rows || [])
  const incoming = computed(() => rows.value.filter(r => Number(r.qty) > 0))
  const count = computed(() => incoming.value.reduce((n,r) => n + Number(r.qty), 0))
  const remaining = computed(() => rows.value.reduce((n,r) => n + Math.max(0, r.planned-r.received), 0))
  const extra = computed(() => incoming.value.reduce((n,r) => n + Math.max(0,Number(r.qty)-Math.max(0,r.planned-r.received)), 0))

  function select(id) {
    selected.value = id
    failure.value = ""
    if (!order.value || drafts.has(id)) return
    drafts.set(id, {
      request: newId(),
      rows: order.value.items.map(item => ({
        ...item, received:item.received || 0, sub:item.sub || "未分类", qty:0, location:"", manual:false,
      })),
    })
  }
  function reconcile(list, target) {
    orders.value = list
    const byId = new Map(list.map(o => [o.id,o]))
    for (const [id,draft] of drafts) {
      const saved = byId.get(id)
      if (!saved) { drafts.delete(id); continue }
      const items = new Map(saved.items.map(item => [item.id,item]))
      for (const row of draft.rows) {
        const item = items.get(row.id)
        if (!item) continue
        row.received = item.received || 0
        if (!row.manual) row.sub = item.sub || "未分类"
      }
    }
    select(byId.has(target) ? target : list[0]?.id || "")
  }
  let revision = 0
  const reload = useActiveLoad([() => workspace.dataVersion], async (_, previous, current) => {
    const id = ++revision
    loading.value = true
    failure.value = ""
    const pending = checking.value
    try {
      const query = pending ? {request_id:pending.request} : null
      const result = await get("/api/purchase/orders", query, {quiet:true})
      if (!current() || id !== revision) return false
      if (pending && result.recorded) drafts.delete(pending.id)
      reconcile(result.orders || [], selected.value)
      if (pending) {
        checking.value = null
        if (result.recorded) {
          changed()
          toast("已核对收货记录，本次实收已入库，无需再次提交")
        } else {
          failure.value = pending.message + "。请核对已收数和保留的输入。"
        }
      }
    } catch (e) {
      if (current() && id === revision) failure.value = e.message
      return false
    } finally { if (current() && id === revision) loading.value = false }
  })
  function saved(item) {
    if (!item?.id) return reload()
    revision++
    loading.value = false
    reconcile([item, ...orders.value.filter(o => o.id !== item.id)],item.id)
    if (checking.value) reload()
  }
  function fill() {
    for (const r of rows.value) r.qty = Math.max(0,r.planned-r.received)
  }
  async function receive() {
    if (busy.value || !order.value || loading.value || checking.value) return
    if (rows.value.some(r => r.qty !== 0 && (!quantity(r.qty) || r.qty > 10000000)))
      return toast("实际入库数量请填写 0 到 10,000,000 之间的整数","error")
    const id = selected.value
    const request = drafts.get(id).request
    const items = incoming.value.map(({id,qty,sub,location,received}) => ({id,qty:Number(qty),sub,location,received}))
    const prompt = "确认按实际数量入库 " + items.length + " 项，共 " + count.value + " 件？\n" +
      (extra.value ? "其中 " + extra.value + " 件超出计划未收数，请核对后再入库。" : "只登记本次实收，未到货的部分可稍后继续登记。")
    if (!items.length || !await ask(prompt,{okText:"确认实收入库"}) || selected.value !== id || busy.value || loading.value) return
    busy.value = "wf-receive"
    failure.value = ""
    try {
      const result = await post("/api/purchase/orders/receive",
        {order_id:id, request_id:request, items}, {quiet:true})
      drafts.delete(id)
      reconcile(orders.value.map(o => o.id === id ? result.order : o), id)
      changed()
      toast("已入库 " + result.count + " 项，共 " + result.totalQty + " 件")
    } catch (e) {
      // 请求可能已成功但响应丢失。只读核对同一凭证，绝不自动重发入库。
      checking.value = {id, request, message:e.message}
      reload()
    }
    finally { busy.value = "" }
  }
  async function remove() {
    if (busy.value || loading.value || checking.value || !order.value) return
    const id = selected.value
    if (!await ask("移除待收货单「"+order.value.name+"」？已入库记录保留不变。",{danger:true,okText:"移除"})) return
    busy.value = "wf-del"
    try {
      await post("/api/purchase/orders/delete", {order_id:id}, {quiet:true})
      reconcile(orders.value.filter(o => o.id !== id),selected.value)
      toast("已移除待收货单")
    } catch (e) { failure.value = e.message }
    finally { busy.value = "" }
  }
  return {orders, selected, order, rows, count, remaining, extra, incoming, failure, loading, checking, reload, select, saved, fill, receive, remove}
}
