import { computed } from "vue"
import { ApiError, get, post } from "../api.js"
import { studioState, workspace } from "../state/stores.js"

const directory = () => workspace.settings?.studio_dir || ""
const report = computed(() => studioState.report?.path === directory() ? studioState.report : null)
export const studio = computed(() => report.value?.data || null)
export const linkError = computed(() => report.value?.error || "")

// 设置页“测试连接”和采购页“重试”检查同一个目录，重叠请求只发一次。
let pending
export function checkStudio() {
  const path = directory(), profile = workspace.profileVersion
  if (pending?.profile === profile && pending.path === path) return pending.job
  const request = {path, profile}
  const current = () => pending === request && workspace.profileVersion === profile && directory() === path
  pending = request
  request.job = get("/api/studio/status", null, {quiet:true}).then(data => {
    if (!current()) throw new ApiError("工作台已切换，请重新检测")
    studioState.report = {path, data}
    return data
  }).catch(e => {
    if (current()) studioState.report = {path, error:e.message}
    throw e
  }).finally(() => {
    if (pending === request) pending = null
  })
  return request.job
}

export async function switchStudio(path) {
  // 只有保存成功才替换当前连接。直接采用服务器刚核实的结果，旧探测不能覆盖新目录。
  const data = await post("/api/studio/connect", {path}, {quiet:true})
  pending = null
  const saved = path ? data.home : ""
  workspace.settings = {...workspace.settings, studio_dir:saved}
  studioState.report = {path:saved, data}
  return data
}
