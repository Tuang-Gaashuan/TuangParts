import { computed, ref, shallowRef, toRef, watch } from "vue"
import { get, post } from "../api.js"
import { useActiveLoad } from "../composables/useActiveLoad.js"
import { go, needLogin, state, toast, findFriend, openShared } from "../state.js"

// 旧版 Excel 可能保留 “1,000 件” 的原始文本。与后端 parse_qty 保持一致。
export function pieces(it) {
  const match = String(it.qty ?? "").replaceAll(",", "").match(/^\s*(\d+)/)
  return match ? Number(match[1]) : 0
}

export const available = it => Math.max(0, pieces(it) - (it.held || 0))
export const needed = it => it.lowKey ? it.unlistedQty : 1

// 主动核对某行时清除旧筛选。普通导航仍保留用户离开时的视图。
export const restockTarget = toRef(state, "restockTarget")
export function openRestock(it) {
  go("lowstock", {restockTarget: {profile:state.profileVersion, name:it.name, lowKey:it.lowKey,
    mode:it.unlistedQty ? "pending" : it.gap ? "covered" : "pinned"}})
}

export function issueText(it) {
  return it.issueCount ? `近 90 天领用 ${it.issueCount} 笔 · ${it.usedQty} 件` : ""
}

// 合并库存只对缺料提出建议。逐行共用一次分配，自动核料不会发起申请或扣减。
export function useCoverage(lines) {
  const results = ref({})
  const version = computed(() => state.inbox?.sharedVersion)
  const matched = shallowRef(null)
  const coverage = computed(() => matched.value?.rows === lines.value &&
    matched.value?.version === version.value && state.inbox?.sharedCount ? results.value : {})
  useActiveLoad([lines, version, () => state.inbox?.sharedCount], async ([rows, stamp, count], _, current) => {
    if (!count || !rows.length || rows.length>3000) return
    const needs = rows.map(({item,qty})=>({name:item.name,package:item.package,spec:item.spec,brand:item.brand,code:item.code,qty}))
    try {
      const data = await post("/api/social/match_local", {needs,combined:true}, {quiet:true})
      if (!current()) return
      results.value = Object.fromEntries(rows.map(({index},i)=>[index,data.results[i]]))
      matched.value = {rows,version:stamp}
    } catch { return false }
  }, {delay:65})
  function choose(index,item,qty,binding=null) {
    const row=coverage.value[index]
    if(row?.item) return openShared(row.item,row.available,binding)
    return findFriend(item,qty,binding)
  }
  return {results:coverage,choose}
}

export function shareStock(it) {
  if (!state.user) return needLogin()
  if (state.user.offline || state.inbox?.offline) return toast("请先连接好友服务", "error")
  go("friends", { friendsTab: "mine", shareItem: it })
}

// 预览和全库搜索使用同一个请求生命周期。输入一变就撤下旧结果，
// 取消定时器后仍可能收到上一轮请求的响应，因此只接收当前轮次的数据。
export function useStockSearch(query, limit, scope=computed(()=>"both")) {
  const result = ref(null)
  const pending = ref(false)
  const error = ref("")
  const more = computed(() => result.value && result.value.items.length < result.value.total)
  let generation = 0

  async function run() {
    if (!query.value || pending.value || (result.value && !more.value)) return
    const id = generation
    const previous = result.value?.items || []
    pending.value = true
    error.value = ""
    try {
      const next = await get("/api/search", { q: query.value, offset: previous.length, limit, scope:scope.value }, { quiet: true })
      if (id !== generation) return
      result.value = { ...next, items: previous.concat(next.items) }
    } catch (e) {
      if (id === generation) error.value = e.message
    } finally {
      if (id === generation) pending.value = false
    }
  }

  watch(() => query.value ? [query.value, state.dataVersion, state.inbox?.sharedVersion, scope.value] : null,
    (key, old, cleanup) => {
      const q = key?.[0]
      result.value = null
      pending.value = false
      error.value = ""
      if (!q) return
      const timer = setTimeout(run, old !== undefined && q !== old?.[0] ? 80 : 0)
      cleanup(() => {
        clearTimeout(timer)
        generation++
      })
    }, { immediate: true })

  return { result, error, pending, more, run }
}

export function focusSearchResult(last = false) {
  const rows = document.querySelectorAll(".workspace-search-result")
  rows[last ? rows.length - 1 : 0]?.focus()
}
