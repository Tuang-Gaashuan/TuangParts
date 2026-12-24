import { computed, ref, shallowRef, watch } from "vue"
import { post } from "../../api.js"
import { state, toast } from "../../state.js"
import { useActiveLoad } from "../../composables/useActiveLoad.js"

// 同一草稿编辑版本 + 库存版本只读一次。离开页面时中止接收迟到结果，写操作仍由业务层收尾。
export function useOutboundPlan(draft) {
  const { active, project, busy, switching, valid, typing, version, payload, dirty } = draft
  const snapshot = shallowRef(null)
  const loading = ref(false), onlyMissing = ref(false), onlyCandidates = ref(false)
  const substitute = ref(null)
  const enabled = computed(() => active.value && !busy.value && !switching.value && !state.bom && !typing.value && valid.value)
  const calculating = computed(() => enabled.value && loading.value)
  const currentPlan = computed(() => snapshot.value?.version === version.value ? snapshot.value : null)
  const plan = computed(() => currentPlan.value?.result || null)
  const planError = computed(() => currentPlan.value?.error || "")
  const result = i => plan.value?.results[i]
  const shortage = computed(() => plan.value?.results.filter(r => r.missing) || [])
  const friendCount = computed(() => plan.value?.results.reduce((n,r) => n + r.friendQty, 0) || 0)
  const localCount = computed(() => plan.value?.lines.reduce((n,r) => n + r.qty, 0) || 0)
  const total = computed(() => plan.value?.results.reduce((n,r) => n + r.need, 0) || 0)
  function canCompare(row, i) {
    const selected = row?.selected
    return selected?.supplements?.length || (!selected?.none && !selected?.approved
      && !result(i)?.review && result(i)?.alternatives?.length)
  }
  const substituteRows = computed(() => (plan.value?.results || []).flatMap((r,i) =>
    r.alternatives.length && canCompare(project.rows[i], i) ? [i] : []))
  const reviewable = computed(() => (plan.value?.results || []).filter((_,i) => canCompare(project.rows[i], i)).length)

  const calculate = useActiveLoad([version, () => state.dataVersion], async ([requested], _, current) => {
    loading.value = true
    try {
      const result = await post("/api/boms/plan", payload(), {quiet:true})
      if (!current() || version.value !== requested) return false
      snapshot.value = {version:requested, result}
      if (!result.shortage) onlyMissing.value = false
      if (!reviewable.value) onlyCandidates.value = false
    } catch (e) {
      if (current()) {
        snapshot.value = {version:requested, error:e.message}
        onlyMissing.value = false
        onlyCandidates.value = false
      }
      return false
    } finally { if (current()) loading.value = false }
  }, { enabled })

  watch(plan, () => {
    if (substitute.value) {
      substitute.value = null
      if (active.value) toast("核料结果已更新，请重新核对替代料")
    }
  })
  watch(() => project.draftId, () => {
    onlyMissing.value = false
    onlyCandidates.value = false
  })

  const issueReason = computed(() => {
    if (!valid.value) return "请先修正标记的需求"
    if (!plan.value || calculating.value) return "请先完成核料"
    if (project.id && dirty.value) return "请先更新项目，再预留或出库"
    if (!localCount.value && !friendCount.value) return substituteRows.value.length
      ? "确认可用的替代料后再领用，未确认的数量仍计入缺口" : "暂无可领物料，可更换库位、找好友或加入采购"
    return ""
  })
  const reserveReason = computed(() => !project.id ? "保存项目后可预留库存" : dirty.value ? "请先更新项目"
    : !localCount.value ? "预留需要可分配的本机库存" : "")
  return {
    plan, result, calculate, calculating, planError, shortage, friendCount, localCount, total,
    onlyMissing, onlyCandidates, substitute, canCompare, substituteRows, reviewable, issueReason, reserveReason
  }
}
