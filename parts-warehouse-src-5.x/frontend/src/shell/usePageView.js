import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue"
import { route, workspace } from "../state.js"
import { pageNames } from "../state/navigation.js"
import { flushCart } from "../services/cart.js"

export function usePageView(mobile) {
  const pageView = ref()
  const topName = computed(() => pageNames.get(route.page))
  const pageScroll = new Map()
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)")
  let effect, generation = 0

  function stop() { effect?.cancel(); effect = null }
  reducedMotion.addEventListener("change", stop)
  onBeforeUnmount(() => {
    generation++
    stop()
    reducedMotion.removeEventListener("change", stop)
  })

  watch([() => route.page, () => workspace.profileVersion], async ([next, profile], [prev, oldProfile]) => {
    const id = ++generation
    mobile.value = false
    stop()
    if (profile !== oldProfile) pageScroll.clear()
    else {
      if (prev === "purchase") flushCart()
      if (prev !== "search") pageScroll.set(prev, window.scrollY)
    }
    await nextTick()
    if (id !== generation || next !== route.page || !pageView.value) return
    window.scrollTo({top:pageScroll.get(next) || 0, behavior:"instant"})
    if (reducedMotion.matches) return
    // 不保留 transform，避免过场结束后影响 sticky。
    effect = pageView.value.animate([
      {opacity:0.35, transform:"translateY(6px)"},
      {opacity:1, transform:"translateY(0)"},
    ], {duration:170, easing:"cubic-bezier(.22, 1, .36, 1)"})
  })
  return { pageView, topName }
}
