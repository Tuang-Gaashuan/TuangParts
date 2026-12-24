import { computed, ref, watch, onDeactivated } from "vue"
import { state, toast, findFriend } from "../../state.js"
import { post } from "../../api.js"
import { clone, loadSocial } from "../../flows.js"
import { useCoverage } from "../../components/stock.js"

export function useFriendCoverage(draft, allocation) {
  const { busy, active, dirty, project, payload } = draft
  const { plan, shortage } = allocation
  const borrowReport = ref(null)
  const lines = computed(() => (plan.value?.results || []).flatMap((row,index) =>
    row.missing ? [{index, item:row.item, qty:row.missing}] : []))
  const { results:coverage, choose } = useCoverage(lines)
  let generation = 0
  function dismiss() {
    generation++
    borrowReport.value = null
  }
  onDeactivated(dismiss)
  watch(plan, dismiss)

  function binding(i) {
    if (!plan.value || i < 0 || project.id && dirty.value) return null
    return { ...clone(payload()), digest:plan.value.digest, rowIndex:i }
  }
  function useFriend(i) {
    choose(i, project.rows[i].item, plan.value.results[i].missing, binding(i))
  }

  async function checkFriends() {
    if (!active.value || busy.value || !state.user || !shortage.value.length) return
    const needs = shortage.value.map(({item, missing}) => ({
      name:item.name, code:item.code || "", package:item.package || "",
      spec:item.spec || "", brand:item.brand || "", qty:missing
    }))
    const signature = plan.value.digest, version = state.dataVersion, id = ++generation
    const current = () => active.value && generation === id && version === state.dataVersion && signature === plan.value?.digest
    busy.value = true
    try {
      if (!state.user.offline) await loadSocial()
      if (!current()) return
      const info = await post("/api/social/match_local", {needs})
      if (current()) borrowReport.value = {...info, needs, signature}
    } catch { /* 由请求层提示。 */ }
    finally { busy.value = false }
  }
  function openOffer(i) {
    const report = borrowReport.value
    dismiss()
    if (!report || report.signature !== plan.value?.digest) return toast("需求已变更，请重新核料", "error")
    const row = plan.value.results.indexOf(shortage.value[i])
    findFriend(report.needs[i], report.results[i].available || report.needs[i].qty, binding(row))
  }
  return { coverage, borrowReport, checkFriends, openOffer, useFriend, dismiss }
}
