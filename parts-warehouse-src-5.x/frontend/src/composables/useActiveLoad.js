import { inject, provide, onActivated, onBeforeUnmount, onDeactivated, ref, toValue, watch } from "vue"
import { route, workspace } from "../state/stores.js"

const loadOwner = Symbol("loadOwner")

// 只用于缓存页的读操作。离开时解除对业务数据的依赖，取消防抖并丢弃在途结果。
// 返回时用最近一次完成的输入判断是否需要补读。只传稳定的 ref / getter，
// 在每次 await 后用 current() 验证结果，读取失败返回 false 可在下次进入时重试。
export function useActiveLoad(sources, load, { enabled = true, delay = 0 } = {}) {
  // 缓存页失活期间，延后挂载的货架和明细仍属于原页面与原仓库。
  const owner = inject(loadOwner, null) || {page:route.page, profile:workspace.profileVersion}
  provide(loadOwner, owner)
  const active = ref(true)
  const retry = ref(0)
  let completed = null
  let lastValues = []

  onActivated(() => { active.value = true })
  onDeactivated(() => { active.value = false })
  onBeforeUnmount(() => { active.value = false })
  const visible = () => active.value && workspace.profileVersion === owner.profile &&
    route.page === owner.page && toValue(enabled)

  watch(() => visible() ? [retry.value, ...sources.map(toValue)] : null, (key, _, cleanup) => {
    if (!key || completed?.every((v, i) => Object.is(v, key[i]))) return
    const values = key.slice(1)
    const previous = lastValues
    lastValues = values
    // 即使又切回上个条件，也不能复用中途已经被清空的结果。
    completed = null
    let cancelled = false, timer
    // 同一轮微任务中，数据可能已改变而 watch 的清理尚未执行。
    const current = () => !cancelled && visible() && key[0] === retry.value &&
      sources.every((source, i) => Object.is(toValue(source), values[i]))
    cleanup(() => { cancelled = true; clearTimeout(timer) })
    async function run() {
      if (!current()) return
      const ok = await load(values, previous, current)
      if (ok !== false && current()) completed = key
    }
    const ms = typeof delay === "function" ? delay(values, previous) : delay
    if (ms > 0) timer = setTimeout(run, ms)
    else return run()
  }, { immediate:true })

  return () => { retry.value++ }
}
